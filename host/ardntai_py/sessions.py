"""Lista sesji hosta i historia do wznowienia (T8c, #14).

Źródłem prawdy jest `.agent/state.db` (tabele `sessions`, `steps`, `tasks`),
a transkrypt `.agent/transcripts/<session>.jsonl` jest eksportem. Ten moduł
tylko czyta: `list_sessions` otwiera bazę w trybie `mode=ro` i nie tworzy
`.agent`, więc `--list-sessions` nie zostawia stanu.

Liczniki na liście są rozdzielone, bo inaczej rozmowa bez narzędzi wygląda
jak `DONE` z zerem kroków:

- `steps` / „kroki” — liczba decyzji (`thought`; w pętli providera jedna na
  `provider_decision`, w planie jedna na krok),
- `tool_calls` / „narzędzia” — liczba wywołań narzędzi (`tool_call`).

`load_history` składa z transkryptu messages providera (`task_start`,
`provider_decision`, `tool_result`), żeby wznowiona tura miała kontekst
rozmowy. Brak transkryptu to pusta historia, nie błąd — wywołujący zachowuje
`id` sesji i robi nową turę.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

TRANSCRIPTS = Path(".agent") / "transcripts"
STATE_DB = Path(".agent") / "state.db"

#: Id transkryptu drenu powiadomien (T26, wlasciciel: `notify.py`).
DRAIN_SESSION_ID = "notify-drain"

#: Sesje systemowe: techniczne transkrypty bez zadania uzytkownika.
#: `--list-sessions` je pomija (nie sa rozmowami do wznowienia); `--resume`
#: i historia ich nie tykaja, bo nikt ich nie wznawia po id.
SYSTEM_SESSIONS = frozenset({DRAIN_SESSION_ID})
#: Archiwum zimnych sesji (T28): `.agent/archive/<id>.jsonl` + `index.jsonl`.
#: `state.db` zostaje nietkniete — archiwum jest czytelne dla `--session`
#: przez fallback w `resolve_transcript`.
ARCHIVE = Path(".agent") / "archive"


# ---------------------------------------------------------------------------
# Odczyt transkryptu
# ---------------------------------------------------------------------------


def transcript_path(workspace: Path, session_id: str) -> Path:
    return Path(workspace) / TRANSCRIPTS / (session_id + ".jsonl")


def archive_path(workspace: Path, session_id: str) -> Path:
    return Path(workspace) / ARCHIVE / (session_id + ".jsonl")


def resolve_transcript(workspace: Path, session_id: str) -> Path | None:
    """Transkrypt sesji: najpierw `.agent/transcripts`, potem archiwum T28."""
    live = transcript_path(workspace, session_id)
    if live.is_file():
        return live
    cold = archive_path(workspace, session_id)
    if cold.is_file():
        return cold
    return None


def read_session_events(workspace: Path, session_id: str) -> list[dict]:
    """Eventy sesji z transkryptu albo archiwum; brak pliku to pusta lista."""
    path = resolve_transcript(workspace, session_id)
    if path is None:
        return []
    return read_events(path)


def read_events(path: Path) -> list[dict]:
    """Linie JSON transkryptu; uszkodzona linia jest pomijana, nie wysadza listy."""
    events: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(value, dict):
                    continue
                # Transkrypt hosta (SessionLog) pisze pola płasko
                # (`{"kind":…,"at":…,"task":…}`), a kontrakt eventów ma
                # `data`. Normalizujemy do jednego kształtu w pamięci.
                if not isinstance(value.get("data"), dict):
                    value = {
                        "kind": value.get("kind", ""),
                        "at": value.get("at", 0),
                        "data": {
                            key: item
                            for key, item in value.items()
                            if key not in ("kind", "at")
                        },
                    }
                events.append(value)
    except OSError:
        return []
    return events


def session_exists(workspace: Path, session_id: str) -> bool:
    """Czy sesja istnieje w bazie, transkrypcie albo archiwum; niczego nie tworzy."""
    if resolve_transcript(workspace, session_id) is not None:
        return True
    rows = _db_sessions(workspace)
    return session_id in rows


def max_step(workspace: Path, session_id: str) -> int:
    """Najwyższy numer kroku w `steps` i w transkrypcie.

    Kontynuacja musi zacząć się powyżej niego, bo `steps` ma klucz
    `(session_id, step_id)` i `INSERT OR IGNORE` potraktowałby powtórzony
    numer jak replay zapisanego kroku.
    """
    highest = 0
    path = resolve_transcript(workspace, session_id)
    if path is not None:
        for event in read_events(path):
            data = event.get("data") or {}
            step = data.get("step")
            if isinstance(step, int) and step > highest:
                highest = step
    db_rows = _db_sessions(workspace)
    row = db_rows.get(session_id)
    if row is not None:
        highest = max(highest, int(row.get("max_step") or 0))
    return highest


# ---------------------------------------------------------------------------
# Lista sesji
# ---------------------------------------------------------------------------


def _db_sessions(workspace: Path) -> dict[str, dict]:
    """Sesje z bazy read-only; pusto, gdy bazy nie ma albo jest uszkodzona.

    `mode=ro` jest istotne: `--list-sessions` na świeżym workspace nie może
    utworzyć `.agent/state.db` ani katalogu.
    """
    path = Path(workspace) / STATE_DB
    if not path.is_file():
        return {}
    try:
        conn = sqlite3.connect(
            "file:{}?mode=ro".format(quote(str(path))), uri=True, timeout=1.0
        )
    except sqlite3.Error:
        return {}
    sessions: dict[str, dict] = {}
    try:
        rows = conn.execute(
            "SELECT id, task, created_at FROM sessions ORDER BY id"
        ).fetchall()
        for session_id, task, created_at in rows:
            sessions[session_id] = {
                "id": session_id,
                "task": task or "",
                "started_at": int(created_at or 0),
                "last_at": int(created_at or 0),
                "status": "RUNNING",
                "steps": 0,
                "tool_calls": 0,
                "denied": 0,
                "turns": 0,
                "max_step": 0,
            }
        for session_id, count, last_at, max_step in conn.execute(
            "SELECT session_id, COUNT(*), MAX(created_at), MAX(step_id)"
            " FROM steps GROUP BY session_id"
        ).fetchall():
            row = sessions.get(session_id)
            if row is None:
                continue
            row["tool_calls"] = int(count or 0)
            row["steps"] = int(count or 0)
            row["max_step"] = int(max_step or 0)
            row["last_at"] = max(row["last_at"], int(last_at or 0))
        for session_id, status, created_at in conn.execute(
            "SELECT session_id, status, created_at FROM tasks"
            " ORDER BY created_at, id"
        ).fetchall():
            row = sessions.get(session_id)
            if row is None:
                continue
            row["turns"] = int(row["turns"]) + 1
            row["last_at"] = max(row["last_at"], int(created_at or 0))
            row["status"] = _normalize_status(status)
    except sqlite3.Error:
        # Brak tabeli albo baza w trakcie migracji: lista z samych
        # transkryptów i tak jest użyteczna.
        return sessions
    finally:
        conn.close()
    return sessions


def _normalize_status(status: str | None) -> str:
    value = (status or "").strip().upper()
    if not value:
        return "RUNNING"
    if value == "DONE":
        return "DONE"
    if value == "UNKNOWN":
        return "UNKNOWN"
    if value == "RUNNING":
        return "RUNNING"
    return value if value.startswith("FAILED") else "FAILED"


def _transcript_row(workspace: Path, path: Path) -> dict | None:
    session_id = path.stem
    events = read_events(path)
    if not events:
        return None
    task = ""
    started_at = None
    last_at = 0
    decisions = 0
    tool_calls = 0
    denied = 0
    turns = 0
    status = "RUNNING"
    for event in events:
        kind = event.get("kind")
        data = event.get("data") or {}
        at = event.get("at")
        if isinstance(at, int):
            last_at = max(last_at, at)
            if started_at is None:
                started_at = at
        if kind == "task_start":
            turns += 1
            if not task:
                task = str(data.get("task") or data.get("text") or "")
        elif kind == "provider_decision":
            decisions += 1
        elif kind == "thought":
            decisions += 1
        elif kind == "tool_call":
            tool_calls += 1
        elif kind == "denied":
            denied += 1
        elif kind == "task_end":
            status = _normalize_status(data.get("status"))
    # Plan deterministyczny nie zapisuje `provider_decision` ani `thought`
    # do transkryptu — decyzją jest tam zaplanowane działanie, więc kroki
    # liczymy z `tool_call`. Pętla modelu ma jawne decyzje (także `finish`).
    steps = decisions if decisions else tool_calls
    return {
        "id": session_id,
        "task": task,
        "started_at": int(started_at or 0),
        "last_at": int(last_at),
        "status": status,
        "steps": steps,
        "tool_calls": tool_calls,
        "denied": denied,
        "turns": turns,
    }


def list_sessions(workspace: Path) -> list[dict]:
    """Sesje hosta od najnowszej; bez tworzenia stanu i bez wyjątków.

    Sesje systemowe (`SYSTEM_SESSIONS`, np. transkrypt drenu powiadomien)
    sa pomijane: to techniczne logi bez zadania, nie rozmowy do wznowienia.
    """
    workspace = Path(workspace)
    db = _db_sessions(workspace)
    rows: dict[str, dict] = dict(db)
    rows = {key: row for key, row in rows.items() if key not in SYSTEM_SESSIONS}
    directory = workspace / TRANSCRIPTS
    if directory.is_dir():
        try:
            paths = sorted(directory.glob("*.jsonl"))
        except OSError:
            paths = []
        for path in paths:
            if path.stem in SYSTEM_SESSIONS:
                continue
            row = _transcript_row(workspace, path)
            if row is None:
                continue
            base = rows.get(row["id"])
            if base is not None:
                # Transkrypt jest eksportem zadania: uzupełnia to, czego baza
                # nie liczy (decyzje), ale nie nadpisuje tekstu zadania
                # z pierwszej tury.
                row["task"] = base.get("task") or row["task"]
                starts = [
                    value
                    for value in (
                        int(base.get("started_at") or 0),
                        int(row.get("started_at") or 0),
                    )
                    if value > 0
                ]
                if starts:
                    row["started_at"] = min(starts)
                row["last_at"] = max(int(base.get("last_at") or 0), int(row["last_at"]))
            rows[row["id"]] = row
    listed = list(rows.values())
    for row in listed:
        row.pop("max_step", None)
    listed.sort(key=lambda row: (-int(row.get("last_at") or 0), str(row.get("id"))))
    for row in listed:
        for field in ("started_at", "last_at", "steps", "tool_calls", "denied", "turns"):
            row[field] = int(row.get(field) or 0)
        row["task"] = str(row.get("task") or "")
        row["status"] = _normalize_status(row.get("status"))
    return listed


# ---------------------------------------------------------------------------
# Historia rozmowy
# ---------------------------------------------------------------------------


def _observation_body(data: dict) -> str:
    payload = {
        key: data.get(key)
        for key in ("ok", "code", "bytes", "output", "reason", "message")
        if data.get(key) is not None
    }
    return json.dumps(payload, ensure_ascii=False)


def _observation(data: dict) -> str:
    return "[OBSERVATION]\n" + _observation_body(data)


def _close_tool_calls(messages: list[dict]) -> list[dict]:
    """Każde `tool_call_id` z assistant musi mieć odpowiedź `role: tool`.

    Po crashu w środku paczki transkrypt ma assistant z dwoma wywołaniami i
    tylko pierwszy wynik; OpenAI-compatible odrzuca taką historię błędem 400
    „tool_call_ids did not have response messages”. Brakujące odpowiedzi
    dostają syntetyczny `{"ok": false, "code": "INTERRUPTED"}`, zgodny ze
    stanem `abandoned`, w kolejności wywołań. Istniejące odpowiedzi nie są
    duplikowane.
    """
    result: list[dict] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        result.append(message)
        calls = message.get("tool_calls") if message.get("role") == "assistant" else None
        if not calls:
            index += 1
            continue
        answered: set[str] = set()
        cursor = index + 1
        while cursor < len(messages) and messages[cursor].get("role") == "tool":
            answered.add(str(messages[cursor].get("tool_call_id") or ""))
            result.append(messages[cursor])
            cursor += 1
        for call in calls:
            call_id = str(call.get("id") or "")
            if call_id and call_id not in answered:
                result.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(
                            {"ok": False, "code": "INTERRUPTED"}, ensure_ascii=False
                        ),
                    }
                )
        index = cursor
    return result


def load_history(workspace: Path, session_id: str, *, max_messages: int = 80) -> list[dict]:
    """Messages providera odtworzone z transkryptu (bez `system`).

    Odtwarzamy oba tryby: `provider_decision` (pętla modelu) i samo
    `tool_call` (plan deterministyczny). Gdy transkrypt nie ma historii,
    zwracamy pustą listę — nowa tura z zachowanym `id` jest poprawna.
    """
    events = read_session_events(workspace, session_id)
    if not events:
        return []
    provider_mode = any(event.get("kind") == "provider_decision" for event in events)
    messages: list[dict] = []
    pending_calls: list[str] = []
    for event in events:
        kind = event.get("kind")
        data = event.get("data") or {}
        if kind == "task_start":
            # Nowa tura: ewentualne nieskorelowane wywołania z przerwanej
            # poprzedniej tury nie mogą przejąć wyników tej tury.
            pending_calls.clear()
            text = str(data.get("task") or data.get("text") or "").strip()
            if text:
                messages.append({"role": "user", "content": text})
        elif kind == "provider_decision":
            thought = str(data.get("thought") or "").strip()
            wire_calls: list[dict] = []
            raw_calls = data.get("calls")
            if isinstance(raw_calls, list):
                for call in raw_calls:
                    if not isinstance(call, dict):
                        continue
                    call_id = str(call.get("id") or "").strip()
                    name = str(call.get("name") or "").strip()
                    if not call_id or not name:
                        continue
                    wire_calls.append(
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(
                                    call.get("args") or {}, ensure_ascii=False
                                ),
                            },
                        }
                    )
                    pending_calls.append(call_id)
            if wire_calls:
                messages.append(
                    {"role": "assistant", "content": thought, "tool_calls": wire_calls}
                )
            else:
                tool = str(data.get("tool") or "").strip()
                if not thought and tool:
                    thought = json.dumps(
                        {"tool": tool, "args": data.get("args") or {}}, ensure_ascii=False
                    )
                if thought:
                    messages.append({"role": "assistant", "content": thought})
        elif kind == "tool_call" and not provider_mode:
            tool = str(data.get("tool") or "")
            messages.append(
                {
                    "role": "assistant",
                    "content": json.dumps(
                        {"tool": tool, "args": data.get("args") or {}},
                        ensure_ascii=False,
                    ),
                }
            )
        elif kind in (
            "tool_result",
            "tool_result_cached",
            "tool_result_unknown",
        ):
            if provider_mode and pending_calls:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": pending_calls.pop(0),
                        "content": _observation_body(data),
                    }
                )
            else:
                messages.append({"role": "user", "content": _observation(data)})
    messages = _close_tool_calls(messages)
    if len(messages) > max_messages:
        messages = messages[-max_messages:]
        # Historia ma zaczynać się od usera; samotny assistant/tool na
        # początku okna jest bezużyteczny dla modelu.
        while messages and messages[0].get("role") != "user":
            messages.pop(0)
    return messages


def render_lines(rows: Iterable[dict]) -> list[str]:
    """Linie dla `--list-sessions` bez `--json` (czytelne, nie parsowalne)."""
    lines: list[str] = []
    for row in rows:
        lines.append(
            "{id}  {status:<12}  kroki {steps} · narzedzia {tools}  {task}".format(
                id=row.get("id"),
                status=row.get("status"),
                steps=row.get("steps"),
                tools=row.get("tool_calls"),
                task=str(row.get("task") or "")[:70],
            )
        )
    return lines
