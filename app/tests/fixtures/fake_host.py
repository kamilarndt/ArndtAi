#!/usr/bin/env python3
"""Atrapa hosta dla testów T8b (TUI jako klient hosta).

Czyta zadania liniami ze stdin, ale nie spawnuje perimetru ani modelu.
Na start emituje cztery kindy kontraktu v3, a na każde zadanie odsyła je
jako `task` i zamyka turę `summary`. Sześć kindów razem:
`store`, `thought`, `tool_call`, `tool_result`, `task`, `summary`.

Bez żadnego zadania kończy się `error` + `summary` (exit 2), tak jak host
przy pustym stdin. Argumenty (`-w`, `--provider`, ...) są akceptowane
i ignorowane — test sprawdza tylko protokół.
"""

from __future__ import annotations

import json
import os
import sys


def emit(kind: str, **data: object) -> None:
    sys.stdout.write(json.dumps({"at": 0, "kind": kind, "data": data}) + "\n")
    sys.stdout.flush()


def main() -> int:
    # T24: zepsuty stdout (test odpornosci TUI na zly JSON hosta).
    if os.environ.get("ARNDTAI_FAKE_BAD_JSON") == "1":
        sys.stdout.write("to nie jest json {\n")
        sys.stdout.flush()
        return 0
    # T8c: lista sesji hosta — JSON czytany przez TUI, bez pętli i bez stanu.
    if "--list-sessions" in sys.argv[1:]:
        rows = [
            {
                "id": "s-t8c-new",
                "task": "write a.txt :: alfa",
                "started_at": 20,
                "status": "DONE",
                "steps": 2,
                "tool_calls": 2,
                "denied": 0,
                "turns": 1,
                "last_at": 20,
            },
            {
                "id": "s-t8c-old",
                "task": "read brak.txt",
                "started_at": 10,
                "status": "FAILED",
                "steps": 1,
                "tool_calls": 1,
                "denied": 0,
                "turns": 1,
                "last_at": 10,
            },
        ]
        sys.stdout.write(json.dumps(rows, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0

    # T24: raport „praca przede mna" — staly JSON czytany przez TUI.
    if "--since-checkin" in sys.argv[1:]:
        report = {
            "v": 1,
            "pointer": "2026-12-10T15:00:00+00:00",
            "pointer_invalid": False,
            "first_checkin": False,
            "since": 1796914800,
            "now": 1796918400,
            "events": [
                {
                    "at": 1796918400,
                    "session": "s-t8c-new",
                    "kind": "task_end",
                    "summary": "koniec: DONE",
                },
                {
                    "at": 1796918400,
                    "session": "s-t8c-new",
                    "kind": "tool_call",
                    "summary": "wywolanie: fs.write a.txt",
                },
            ],
            "total_events": 2,
            "truncated": False,
            "background": {"ticks": 1, "workers": 1, "events": 0, "total": 2},
        }
        sys.stdout.write(json.dumps(report, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0
    if "--checkin" in sys.argv[1:]:
        sys.stdout.write("checkin: 2026-12-10T15:00:00+00:00\n")
        sys.stdout.flush()
        return 0

    # Nie-UTF8 bajt na stderr: pompa w kliencie musi go zdekodować lossy
    # i czytać dalej, a nie zatrzymać się na pierwszym błędzie dekodowania.
    sys.stderr.buffer.write(b"atrapa: \xff log startowy\n")
    sys.stderr.flush()
    emit("store", path="fake", journal_mode="wal", busy_timeout=5000)
    emit("thought", step=1, thought="atrapa: pisze alfa")
    emit(
        "tool_call",
        step=1,
        tool="fs.write",
        args={"path": "a.txt", "content": "alfa"},
        effect_class="idempotent",
    )
    emit(
        "tool_result",
        step=1,
        tool="fs.write",
        ok=True,
        code="",
        bytes=4,
        output="ok",
        effect_class="idempotent",
    )

    executed = 0
    for raw in sys.stdin:
        task = raw.strip()
        if not task:
            continue
        executed += 1
        emit("task", text=task)
        emit(
            "summary",
            status="DONE",
            host_status="DONE",
            steps=1,
            tool_calls=1,
            denied=0,
            drift=0,
            reason="atrapa",
        )

    if executed == 0:
        emit("error", message="atrapa: brak zadan na stdin")
        emit(
            "summary",
            status="FAILED_ERROR",
            host_status="FAILED",
            steps=0,
            tool_calls=0,
            denied=0,
            drift=0,
            reason="brak zadan na stdin",
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
