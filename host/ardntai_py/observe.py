"""Obserwowalność zachowań agenta (T29, #34): inspektor read-only.

Ten moduł NIGDY nie pisze stanu: żadnych `mkdir`, żadnych `INSERT`, żadnych
pointerów. Otwiera bazę wyłącznie w `mode=ro` (jak `sessions._db_sessions`),
a transkrypt czyta jak zwykły plik. Dzięki temu `--observe` na świeżym
workspace nie zostawia `.agent`, a na żywym nic nie rusza.

Trzy źródła prawdy, każde z inną rolą:

- eventy strumienia (`--json-events`) i transkryptu (te same `kindy`, T12) —
  oś czasu: kolejność i przyczynowość `step → gate → efekt`,
- wiersze SQLite (`sessions`/`steps`/`tasks`) — stan: co jest `proposed`,
  co `done`, co wisi,
- kolejki pomocnicze (`.agent/review.jsonl`, `trigger_inbox.jsonl`,
  `policies.log`) — sygnały tła, nie kroki.

Anomalie są first-class: `summarize_session` zwraca je jawnie jako listę
`{code, detail, step?}`, a CLI drukuje je przed metrykami. Kody:

- `missing_stop_check` — transkrypt bez terminalnego gate `STOP_CHECK`
  (sesja przerwana albo w toku; inspektor nie zgaduje, tylko zgłasza),
- `tool_call_without_response` — `tool_call` kroku bez żadnej odpowiedzi
  (`tool_result` / `tool_result_unknown` / `tool_result_cached` / `denied`),
- `proposed_without_done` — wiersz `steps` wisi w `proposed`/`abandoned`
  (efekt mógł zajść, wynik nie dotarł).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from urllib.parse import quote

from . import sessions as sessions_mod

#: Wersja kształtu raportu JSON (`--observe --json`, `--observe-workspace
#: --json`). Podbijana przy każdej niekompatybilnej zmianie pól —
#: konsument czyta `v` zamiast zgadywać (jak `v` w `--since-checkin`).
REPORT_VERSION = 1

#: Odpowiedzi zamykające `tool_call` kroku (strumień i wpisy bogatsze T12).
RESPONSE_KINDS = frozenset(
    {
        "tool_result",
        "tool_result_unknown",
        "tool_result_cached",
        "denied",
        "tool_denied",
        "tool_skipped",
    }
)

#: Statusy kroków, które wiszą bez wyniku.
HANGING_STEP_STATUS = frozenset({"proposed", "abandoned"})


class ObserveError(Exception):
    """Nieznana sesja albo nieczytelny stan; zero efektu (exit 2 w CLI)."""


def _db_steps(workspace: Path, session_id: str) -> list[dict]:
    """Wiersze `steps` sesji, read-only; pusto, gdy bazy nie ma."""
    path = Path(workspace) / sessions_mod.STATE_DB
    if not path.is_file():
        return []
    try:
        conn = sqlite3.connect(
            "file:{}?mode=ro".format(quote(str(path))), uri=True, timeout=1.0
        )
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT step_id, tool, status, result_json FROM steps"
            " WHERE session_id=? ORDER BY step_id",
            (session_id,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [
        {
            "step": int(step_id),
            "tool": str(tool or ""),
            "status": str(status or ""),
            "has_result": bool(result_json),
        }
        for step_id, tool, status, result_json in rows
    ]


def _db_tasks(workspace: Path, session_id: str) -> list[dict]:
    """Tury (`tasks`) sesji, read-only; pusto, gdy bazy nie ma."""
    path = Path(workspace) / sessions_mod.STATE_DB
    if not path.is_file():
        return []
    try:
        conn = sqlite3.connect(
            "file:{}?mode=ro".format(quote(str(path))), uri=True, timeout=1.0
        )
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT id, text, status FROM tasks WHERE session_id=? ORDER BY created_at, id",
            (session_id,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [
        {"id": str(task_id), "task": str(text or ""), "status": str(status or "")}
        for task_id, text, status in rows
    ]


def _short_summary(kind: str, data: dict) -> str:
    """Jednolinijkowy skrót wpisu do osi czasu."""
    tool = str(data.get("tool") or "")
    if kind == "task_start":
        return "start: {}".format(str(data.get("task") or "")[:80])
    if kind == "task_end":
        return "{} {}".format(data.get("status"), str(data.get("reason") or "")[:80]).strip()
    if kind == "gate":
        return "gate {} {}".format(data.get("stage"), data.get("detail") or "").strip()
    if kind == "thought":
        return "mysl: {}".format(str(data.get("thought") or "")[:80])
    if kind == "provider_decision":
        calls = data.get("calls")
        if isinstance(calls, list) and calls:
            names = ", ".join(str(call.get("name") or "") for call in calls)
            return "decyzja: {}".format(names)
        return "decyzja: {} finish={}".format(tool, data.get("finish"))
    if kind == "tool_call":
        return "wywolanie {} ({})".format(tool, data.get("effect_class") or "?")
    if kind == "tool_result":
        return "wynik {} ok={} code={}".format(tool, data.get("ok"), data.get("code"))
    if kind in ("tool_result_unknown", "tool_result_cached"):
        return "{} {} ({})".format(kind, tool, data.get("reason") or "")
    if kind in ("denied", "tool_denied"):
        return "odmowa {} ({})".format(tool, data.get("reason"))
    if kind == "tool_skipped":
        return "spam pominiety: {}".format(data.get("reason") or "")
    if kind == "tool_needs_human":
        return "NEEDS_HUMAN {} ({})".format(tool, data.get("reason") or "")
    if kind == "tool_retry":
        return "retry {} ({})".format(tool, data.get("effect_class") or "")
    if kind == "hillclimb_attempt":
        return "proba {}/{} score={} passed={}".format(
            data.get("attempt"), "", data.get("score"), data.get("passed")
        )
    if kind == "trigger":
        return "trigger {} ({})".format(data.get("source"), data.get("decision"))
    if kind == "review_decision":
        return "review {} -> {}".format(data.get("id"), data.get("decision"))
    if kind == "review_result":
        return "review {} status={}".format(data.get("id"), data.get("status"))
    if kind in ("store_error", "error", "provider_error"):
        return "blad [{}]: {}".format(data.get("stage") or data.get("code") or "", data.get("message") or "")[:120]
    return kind


def summarize_session(workspace: Path, session_id: str) -> dict:
    """Metryki + oś czasu + anomalie jednej sesji. Tylko odczyt.

    `ObserveError`, gdy sesja nie istnieje ani w bazie, ani w transkrypcie.
    """
    workspace = Path(workspace)
    events = sessions_mod.read_events(sessions_mod.transcript_path(workspace, session_id))
    db_steps = _db_steps(workspace, session_id)
    db_tasks = _db_tasks(workspace, session_id)
    if not events and not db_steps and not db_tasks:
        raise ObserveError("nieznana sesja: {}".format(session_id))

    metrics = {
        "decisions": 0,
        "tool_calls": 0,
        "denied": 0,
        "needs_human": 0,
        "spam": 0,
        "unknown": 0,
        "retries": 0,
        "trigger": 0,
        "hillclimb_attempts": 0,
        "review_decisions": 0,
        "tokens": 0,
        "cost": 0,
    }
    timeline: list[dict] = []
    first_at: int | None = None
    last_at = 0
    status = "RUNNING"
    task = ""
    answered: dict[int, bool] = {}
    pending_calls: list[int] = []
    usage_total: dict = {}
    for event in events:
        kind = event.get("kind") or ""
        data = event.get("data") or {}
        at = event.get("at")
        if isinstance(at, int):
            last_at = max(last_at, at)
            if first_at is None:
                first_at = at
        step = data.get("step")
        step_no = step if isinstance(step, int) else None
        if kind in ("provider_decision", "thought"):
            metrics["decisions"] += 1
        elif kind == "tool_call":
            metrics["tool_calls"] += 1
            if step_no is not None:
                pending_calls.append(step_no)
        elif kind in RESPONSE_KINDS:
            if step_no is not None:
                answered[step_no] = True
            # `denied` liczy odmowy raz: wpis strumieniowy `denied` i bogatszy
            # `tool_denied` (T12) opisują tę samą odmowę, więc licznik rośnie
            # tylko na `denied` (spójnie z `sessions.list_sessions`).
            if kind == "denied":
                metrics["denied"] += 1
            elif kind == "tool_result_unknown":
                metrics["unknown"] += 1
            elif kind == "tool_skipped":
                metrics["spam"] += 1
        if kind == "tool_needs_human":
            metrics["needs_human"] += 1
        elif kind in ("tool_retry", "tool_result_cached"):
            metrics["retries"] += 1
        elif kind == "trigger":
            metrics["trigger"] += 1
        elif kind == "hillclimb_attempt":
            metrics["hillclimb_attempts"] += 1
        elif kind in ("review_decision", "review_result"):
            metrics["review_decisions"] += 1
        if kind == "task_start" and not task:
            task = str(data.get("task") or data.get("text") or "")
        if kind == "task_end":
            status = sessions_mod._normalize_status(data.get("status"))
            usage = data.get("usage")
            if isinstance(usage, dict):
                usage_total = dict(usage)
        if kind == "provider_decision":
            usage = data.get("usage")
            if isinstance(usage, dict) and not usage_total:
                for key, value in usage.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        usage_total[key] = usage_total.get(key, 0) + value
        timeline.append(
            {
                "at": at if isinstance(at, int) else 0,
                "kind": kind,
                "step": step_no,
                "summary": _short_summary(kind, data),
            }
        )
    if not usage_total:
        usage_total = {}
    metrics["tokens"] = int(
        usage_total.get("total_tokens")
        or (usage_total.get("prompt_tokens", 0) + usage_total.get("completion_tokens", 0))
        or 0
    )
    cost = usage_total.get("cost", 0)
    metrics["cost"] = cost if isinstance(cost, (int, float)) else 0

    anomalies: list[dict] = []
    stages = {
        str((event.get("data") or {}).get("stage"))
        for event in events
        if event.get("kind") == "gate"
    }
    if events and "STOP_CHECK" not in stages:
        anomalies.append(
            {
                "code": "missing_stop_check",
                "detail": "transkrypt bez terminalnego gate STOP_CHECK"
                " (sesja przerwana albo w toku)",
            }
        )
    for step_no in pending_calls:
        if not answered.get(step_no):
            anomalies.append(
                {
                    "code": "tool_call_without_response",
                    "step": step_no,
                    "detail": "tool_call kroku {} bez odpowiedzi w transkrypcie".format(
                        step_no
                    ),
                }
            )
    for row in db_steps:
        if row["status"] in HANGING_STEP_STATUS:
            anomalies.append(
                {
                    "code": "proposed_without_done",
                    "step": row["step"],
                    "detail": "wiersz steps kroku {} wisi w '{}'"
                    " (efekt mogl zajsc)".format(row["step"], row["status"]),
                }
            )
    if len(db_tasks) > 1:
        multi = [item for item in db_tasks if item["status"].lower() == "running"]
        if multi:
            anomalies.append(
                {
                    "code": "unfinished_turn",
                    "detail": "{} tur w stanie running (przerwana wielotura)".format(
                        len(multi)
                    ),
                }
            )
    return {
        "v": REPORT_VERSION,
        "session_id": session_id,
        "task": task,
        "status": status,
        "metrics": metrics,
        "duration_s": max(0, last_at - (first_at or last_at)),
        "steps": db_steps,
        "turns": db_tasks,
        "timeline": timeline,
        "anomalies": anomalies,
    }


def summarize_workspace(workspace: Path) -> dict:
    """Agregat workspace: metryki + lista sesji ze statusami. Tylko odczyt."""
    workspace = Path(workspace)
    rows = sessions_mod.list_sessions(workspace)
    sessions: list[dict] = []
    totals = {
        "decisions": 0,
        "tool_calls": 0,
        "denied": 0,
        "unknown": 0,
        "needs_human": 0,
        "spam": 0,
        "tokens": 0,
    }
    by_status: dict[str, int] = {}
    with_anomalies = 0
    for row in rows:
        try:
            summary = summarize_session(workspace, str(row.get("id")))
        except ObserveError:
            summary = None
        codes: list[str] = []
        if summary is not None:
            codes = [item["code"] for item in summary["anomalies"]]
            for key in totals:
                totals[key] += int(summary["metrics"].get(key, 0) or 0)
        status = str(row.get("status") or "RUNNING")
        by_status[status] = by_status.get(status, 0) + 1
        if codes:
            with_anomalies += 1
        sessions.append(
            {
                "id": str(row.get("id")),
                "task": str(row.get("task") or ""),
                "status": status,
                "steps": int(row.get("steps") or 0),
                "tool_calls": int(row.get("tool_calls") or 0),
                "denied": int(row.get("denied") or 0),
                "turns": int(row.get("turns") or 0),
                "anomalies": codes,
            }
        )
    return {
        "v": REPORT_VERSION,
        "workspace": str(workspace),
        "sessions": len(sessions),
        "by_status": by_status,
        "totals": totals,
        "sessions_with_anomalies": with_anomalies,
        "sessions_list": sessions,
    }


def render_session_lines(summary: dict) -> list[str]:
    """Czytelny raport sesji: anomalie ZAWSZE pierwsze (to sedno inspektora)."""
    metrics = summary["metrics"]
    lines = [
        "SESJA {} status={}".format(summary["session_id"], summary["status"]),
        "zadanie: {}".format(summary["task"][:100]),
        "decyzje={} narzedzia={} odmowy={} NEEDS_HUMAN={} SPAM={} UNKNOWN={}"
        " retry={} tokeny={} koszt={} czas={}s".format(
            metrics["decisions"],
            metrics["tool_calls"],
            metrics["denied"],
            metrics["needs_human"],
            metrics["spam"],
            metrics["unknown"],
            metrics["retries"],
            metrics["tokens"],
            metrics["cost"],
            summary["duration_s"],
        ),
    ]
    anomalies = summary.get("anomalies") or []
    if anomalies:
        lines.append("ANOMALIE {}:".format(len(anomalies)))
        for item in anomalies:
            step = " krok={}".format(item["step"]) if "step" in item else ""
            lines.append("- {}{}: {}".format(item["code"], step, item["detail"]))
    else:
        lines.append("ANOMALIE: brak")
    lines.append("OS CZASU ({} wpisow):".format(len(summary["timeline"])))
    for entry in summary["timeline"]:
        step = " k{}".format(entry["step"]) if entry["step"] is not None else ""
        lines.append("  @{} {}{}: {}".format(entry["at"], entry["kind"], step, entry["summary"]))
    return lines


def render_workspace_lines(summary: dict) -> list[str]:
    """Czytelny agregat workspace."""
    lines = [
        "WORKSPACE {} sesje={} z_anomaliami={}".format(
            summary["workspace"], summary["sessions"], summary["sessions_with_anomalies"]
        ),
        "statusy: {}".format(
            ", ".join(
                "{}={}".format(status, count)
                for status, count in sorted(summary["by_status"].items())
            )
            or "brak"
        ),
        "razem: {}".format(
            ", ".join(
                "{}={}".format(key, value)
                for key, value in summary["totals"].items()
            )
        ),
    ]
    for row in summary["sessions_list"]:
        flag = " [!{}]".format(",".join(row["anomalies"])) if row["anomalies"] else ""
        lines.append(
            "- {id} {status} kroki={steps} narzedzia={tool_calls}{flag} {task}".format(
                flag=flag, **row
            )
        )
    return lines
