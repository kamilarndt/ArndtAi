"""CLI hosta: `python3 host/run.py -w <ws> "write a.txt :: alfa; read a.txt"`.

Kody wyjścia:

- 0 — `DONE` (wszystkie kroki wykonane i zapisane),
- 3 — `UNKNOWN` (efekt mógł zajść; host nie powtarza),
- 4 — `FAILED`, `FAILED_STORE` albo `FAILED_BUDGET` (efekt nie zaszedł lub krok był błędem),
- 2 — błąd użycia albo planu (żaden efekt nie powstał).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import loop as loop_mod
from .mcp import McpClient, McpError
from .store import StoreError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ardntai-py",
        description="Walking skeleton hosta ArndtAI: plan + bramki + stan + trust core po MCP.",
    )
    parser.add_argument("-w", "--workspace", default=".", help="katalog roboczy zadania")
    parser.add_argument(
        "--bin",
        default=None,
        help="binarka trust core (domyslnie ARNDTAI_BIN albo app/target/debug/ardntai)",
    )
    parser.add_argument(
        "--max-steps", type=int, default=loop_mod.MAX_STEPS_DEFAULT, help="budzet krokow"
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="raportuj przerwana sesje z .agent/resume (bez powtarzania efektu)",
    )
    parser.add_argument(
        "--plan-json",
        default=None,
        help="jawny plan: [{\"tool\": \"fs.read\", \"args\": {...}}] (testy, bench)",
    )
    parser.add_argument(
        "--json", action="store_true", help="raport JSON zamiast linii tekstu"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="bez linii postepu (zostaje raport koncowy)"
    )
    parser.add_argument("task", nargs="*", help="zadanie (gramatyka planu offline)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    task = " ".join(args.task).strip()
    if not task and not args.resume:
        parser.error("podaj zadanie albo --resume")

    lines: list[str] = []

    def emit(line: str) -> None:
        lines.append(line)
        if not args.quiet:
            print(line, flush=True)

    workspace = Path(args.workspace).resolve()
    if not workspace.is_dir():
        print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
        return 2

    try:
        plan = loop_mod.parse_plan_json(args.plan_json) if args.plan_json else None
    except loop_mod.PlanError as exc:
        print("FAILED plan: {}".format(exc), file=sys.stderr)
        return 2

    if plan is None and not args.resume:
        try:
            plan = loop_mod.compile_plan(task)
        except loop_mod.PlanError as exc:
            print("FAILED plan: {}".format(exc), file=sys.stderr)
            return 2

    try:
        client = McpClient.spawn(workspace, Path(args.bin) if args.bin else None)
    except McpError as exc:
        print("FAILED {}: {}".format(exc.code, exc.message), file=sys.stderr)
        return 4

    try:
        outcome = loop_mod.run_task(
            task,
            workspace,
            client=client,
            plan=plan,
            max_steps=args.max_steps,
            resume=args.resume,
            out=emit,
        )
    except loop_mod.PlanError as exc:
        print("FAILED plan: {}".format(exc), file=sys.stderr)
        return 2
    except StoreError as exc:
        print("FAILED_STORE {}".format(exc), file=sys.stderr)
        return 4
    finally:
        client.shutdown()

    if args.json:
        print(json.dumps(outcome.as_dict(), ensure_ascii=False, indent=2))
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
