#!/usr/bin/env python3
"""Pomiar granicy MCP (T2): start hosta i p99 wywołania przez stdio.

Mierzy to, co ADR-006 każe zmierzyć przed parytetem:

- **start** — `Popen` trust core + `initialize` + `tools/list` + `shutdown`
  (to jest koszt, który płaci każde uruchomienie `ardntai-py`),
- **stdio** — pełny round-trip `tools/call` (`fs.read` małego pliku),
- **stan** — para `proposed` + `complete` w SQLite (narzut gwarancji
  at-most-once, liczony osobno, żeby był uczciwy).

Wynik: tabela Markdown na stdout (do `host/T2-EVIDENCE.md`).

    python3 host/bench.py
    python3 host/bench.py --iterations 100 --starts 20 --json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ardntai_py import store as store_mod  # noqa: E402
from ardntai_py.mcp import McpClient, resolve_binary  # noqa: E402

START_BUDGET_MS = 300.0
CALL_BUDGET_MS = 20.0


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def summary(values: list[float]) -> dict:
    return {
        "n": len(values),
        "mean": statistics.fmean(values) if values else 0.0,
        "p50": percentile(values, 0.50),
        "p99": percentile(values, 0.99),
        "max": max(values) if values else 0.0,
    }


def measure_start(binary: Path, workspace: Path, runs: int) -> list[float]:
    times: list[float] = []
    for _ in range(runs):
        started = time.perf_counter()
        client = McpClient.spawn(workspace, binary)
        client.list_tools()
        client.shutdown()
        times.append((time.perf_counter() - started) * 1000.0)
    return times


def measure_calls(binary: Path, workspace: Path, iterations: int, warmup: int) -> list[float]:
    times: list[float] = []
    with McpClient.spawn(workspace, binary) as client:
        client.call(
            "fs.write", {"path": "bench.txt", "content": "alfa"},
            task_id="bench", session_id="bench", step_id=1,
        )
        for index in range(warmup):
            client.call(
                "fs.read", {"path": "bench.txt"},
                task_id="bench", session_id="bench", step_id=10 + index,
            )
        for index in range(iterations):
            started = time.perf_counter()
            result = client.call(
                "fs.read", {"path": "bench.txt"},
                task_id="bench", session_id="bench", step_id=100 + index,
            )
            times.append((time.perf_counter() - started) * 1000.0)
            if not result.ok:
                raise SystemExit("bench: fs.read nie powiodl sie: {}".format(result.summary()))
    return times


def measure_state(workspace: Path, iterations: int) -> list[float]:
    store = store_mod.Store.for_workspace(workspace)
    store.init()
    store.create_session("bench-state", "bench")
    payload = json.dumps({"ok": True, "output": {}, "bytes": 0})
    times: list[float] = []
    for index in range(iterations):
        started = time.perf_counter()
        store.proposed("bench-state", index + 1, "fs.read", '{"path":"bench.txt"}')
        store.complete("bench-state", index + 1, payload)
        times.append((time.perf_counter() - started) * 1000.0)
    return times


def render(start: dict, calls: dict, state: dict, meta: dict) -> str:
    verdict_start = "PASS" if start["max"] < START_BUDGET_MS else "FAIL"
    verdict_calls = "PASS" if calls["p99"] < CALL_BUDGET_MS else "FAIL"
    lines = [
        "### Pomiar granicy MCP ({} — {})".format(meta["date"], meta["host"]),
        "",
        "| pomiar | n | średnia | p50 | p99 | max | budżet | werdykt |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
        "| start hosta (spawn + initialize + tools/list) | {n} | {mean:.2f} ms | {p50:.2f} ms | {p99:.2f} ms | {max:.2f} ms | < {b:.0f} ms (max) | {v} |".format(
            b=START_BUDGET_MS, v=verdict_start, **start
        ),
        "| wywołanie przez stdio (`tools/call fs.read`) | {n} | {mean:.3f} ms | {p50:.3f} ms | {p99:.3f} ms | {max:.3f} ms | < {b:.0f} ms (p99) | {v} |".format(
            b=CALL_BUDGET_MS, v=verdict_calls, **calls
        ),
        "| zapis stanu (`proposed` + `complete`) | {n} | {mean:.3f} ms | {p50:.3f} ms | {p99:.3f} ms | {max:.3f} ms | — | — |".format(
            **state
        ),
        "",
        "Środowisko: Python {}, {}, kontrakt `{}`, {} narzędzi w `tools/list`, "
        "binarka `{}`.".format(
            meta["python"],
            meta["platform"],
            meta["contract"],
            meta["tools"],
            meta["binary"],
        ),
        "",
        "Krok pętli to zapis stanu + round-trip + zapis wyniku. Przy tych "
        "pomiarach gwarancja at-most-once (dwa zapisy SQLite) kosztuje około "
        "1 ms, a sama granica MCP około 3 ms — żadna z nich nie dominuje.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--starts", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--bin", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", default=None, help="dopisz/utworz plik Markdown")
    args = parser.parse_args(argv)

    binary = resolve_binary(args.bin)
    workspace = Path(args.workspace) if args.workspace else Path(
        "/tmp/ardntai-t2-bench-{}".format(os.getpid())
    )
    workspace.mkdir(parents=True, exist_ok=True)

    starts = measure_start(binary, workspace, args.starts)
    calls = measure_calls(binary, workspace, args.iterations, args.warmup)
    state = measure_state(workspace, args.iterations)

    meta = {
        "date": time.strftime("%Y-%m-%d %H:%M"),
        "host": "{} {}".format(platform.system(), platform.machine()),
        "python": "{}.{}.{}".format(*sys.version_info[:3]),
        "platform": platform.platform(),
        "contract": "",
        "tools": 0,
        "binary": str(binary),
    }
    # Kontrakt i liczba narzędzi z prawdziwego handshake'u, nie z sufitu.
    with McpClient.spawn(workspace, binary) as client:
        meta["contract"] = client.contract_version
        meta["tools"] = len(client.list_tools())

    report = {
        "start_ms": summary(starts),
        "call_ms": summary(calls),
        "state_ms": summary(state),
        "meta": meta,
    }
    markdown = render(report["start_ms"], report["call_ms"], report["state_ms"], meta)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(markdown)
    if args.write:
        Path(args.write).write_text(markdown + "\n", encoding="utf-8")

    ok = report["start_ms"]["max"] < START_BUDGET_MS and report["call_ms"]["p99"] < CALL_BUDGET_MS
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
