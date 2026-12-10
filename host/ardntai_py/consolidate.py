"""Auto-konsolidacja pamieci (T28, #33): transkrypty -> fakty + cap archiwum.

Transkrypty rosna w nieskonczonosc, wiec ten modul robi dwie rzeczy —
wylacznie deterministycznie (stdlib, zero sieci i modelu):

1. `rollup(workspace, session_id)` czyta transkrypt sesji i wyciaga
   kandydatow na fakty:
   - `task_end` ze statusem `DONE` i niepustym `reason` (jawne ustalenie),
   - `tool_denied` (odmowa: narzedzie + powod),
   - `tool_result` z `ok == False` (blad: narzedzie + kod),
   - `provider_error` (blad providera: kod + komunikat).
   Kazdy tekst kandydata przechodzi PRZED zapisem przez ten sam filtr
   redakcji co strumien i transkrypt (`provider.redact`: klucz API
   i naglowki `Bearer …` → `[REDACTED]`), wiec sekret z `output` nigdy
   nie laduje w `memory/facts.md`. Fakty ida przez `memory.add_fact`
   (supersede po kluczu, zrodlo `session:<id>`).

2. `consolidate_all(workspace, keep=50)` robi rollup kazdej sesji, a sesje
   starsze niz `keep` (po `last_at`) przenosi do
   `.agent/archive/<id>.jsonl` + wiersz w `.agent/archive/index.jsonl`.
   `state.db` jest nietkniete (SQLite zostaje zrodlem sesji dla
   `--list-sessions`); archiwum jest czytelne dla `--session` (fallback
   w `sessions.resolve_transcript`).

Idempotencja: klucz faktu zawiera `session_id` + hash ZREDAGOWANEJ tresci,
wiec drugi rollup tej samej sesji nie dubluje faktow (`memory.supersede`
zostawia starszy przy identycznym tekscie).

Wspolbieznosc: zapis `facts.md` i indexu jest pod `fcntl.flock`
(`.agent/consolidate.lock`, `LOCK_EX|LOCK_NB`); drugi proces dostaje
`{"skipped": True}` i konczy `SKIP` bez zapisu, zamiast mieszac linie.
Dry-run nie bierze locka i niczego nie tworzy (czysty odczyt), ale liczy
`added` jak zapis — tyle faktow by dopisal.

`dry_run=True` niczego nie zapisuje: ani `memory/facts.md`, ani archiwum,
ani indexu, ani locka.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import memory as memory_mod
from . import provider as provider_mod
from . import sessions as sessions_mod

#: Domyslny cap sesji widocznych w `.agent/transcripts`.
DEFAULT_KEEP = 50

#: Katalog archiwum wzgledem workspace.
ARCHIVE_DIR = Path(".agent") / "archive"

#: Index archiwum (jeden JSON na linie).
INDEX_NAME = "index.jsonl"

#: Lock wspolbieznych konsolidacji (flock, nie pid-file: drugi proces ma
#: SKIP dostac od razu, a nie zgadywac po pidzie).
LOCK_FILE = Path(".agent") / "consolidate.lock"

#: Maks. dlugosc tekstu faktu (deterministyczne ciecie, bez zgadywania).
MAX_FACT_TEXT = 280

#: Maks. dlugosc reason w fakcie: esencja z pol strukturalnych, nie kopia.
REASON_MAX = 500


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _event_date(at: object) -> str:
    try:
        stamp = int(at)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        stamp = 0
    if stamp <= 0:
        stamp = int(time.time())
    return datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%d")


def _short(text: str, limit: int = MAX_FACT_TEXT) -> str:
    return " ".join(str(text).split())[:limit].strip()


def _clean(text: str, secret: str | None = None, limit: int = REASON_MAX) -> str:
    """Skrot + ten sam filtr redakcji co strumien/transkrypt (T12)."""
    return _short(provider_mod.redact(text, secret), limit)


def archive_dir(workspace: Path) -> Path:
    return Path(workspace) / ARCHIVE_DIR


def archive_path(workspace: Path, session_id: str) -> Path:
    return archive_dir(workspace) / (session_id + ".jsonl")


def index_path(workspace: Path) -> Path:
    return archive_dir(workspace) / INDEX_NAME


def extract_facts(
    events: list[dict], session_id: str, *, secret: str | None = None
) -> list[memory_mod.Fact]:
    """Deterministyczni kandydaci na fakty z transkryptu (bez I/O).

    `secret=None` znaczy: filtr probuje wziac klucz z konfiguracji jak
    w strumieniu; tekst i hash klucza liczone sa PO redakcji, wiec sekret
    nie przecieka ani do `facts.md`, ani do klucza.
    """
    facts: list[memory_mod.Fact] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("kind")
        data = event.get("data") or {}
        if not isinstance(data, dict):
            continue
        date = _event_date(event.get("at"))
        if kind == "task_end":
            status = str(data.get("status") or "").strip().upper()
            reason = _clean(data.get("reason") or "", secret)
            if status == "DONE" and reason:
                facts.append(
                    memory_mod.Fact(
                        key="sesja:{}:done:{}".format(session_id, _digest(reason)),
                        text="Ustalenie ({}): {}".format(session_id, reason),
                        source_session="session:{}".format(session_id),
                        date=date,
                        confidence=0.9,
                    )
                )
        elif kind == "tool_denied":
            tool = str(data.get("tool") or "").strip() or "nieznane"
            reason = _clean(data.get("reason") or "", secret)
            if not reason:
                continue
            facts.append(
                memory_mod.Fact(
                    key="sesja:{}:denied:{}:{}".format(
                        session_id, tool, _digest(tool + "\x00" + reason)
                    ),
                    text="Odmowa {}: {}".format(tool, reason),
                    source_session="session:{}".format(session_id),
                    date=date,
                    confidence=0.8,
                )
            )
        elif kind == "tool_result":
            if data.get("ok"):
                continue
            # Strukturalnie: NIGDY z surowego `output` (tam moga byc sekrety
            # o nieznanym ksztalcie). Output zostaje w transkrypcie (audyt);
            # fakt to esencja: narzedzie + kod + krok.
            tool = str(data.get("tool") or "").strip() or "nieznane"
            code = str(data.get("code") or "").strip() or "FAILED"
            step = data.get("step")
            step_tag = "krok{}".format(step) if isinstance(step, int) else "krok?"
            facts.append(
                memory_mod.Fact(
                    key="sesja:{}:failed:{}:{}:{}".format(
                        session_id, tool, code, step_tag
                    ),
                    text="Blad {} ({}) [{}]".format(tool, code, step_tag),
                    source_session="session:{}".format(session_id),
                    date=date,
                    confidence=0.7,
                )
            )
        elif kind == "provider_error":
            code = str(data.get("code") or "").strip() or "FAILED"
            message = _clean(data.get("message") or "", secret)
            if not message:
                continue
            facts.append(
                memory_mod.Fact(
                    key="sesja:{}:failed:provider:{}:{}".format(
                        session_id, code, _digest(code + "\x00" + message)
                    ),
                    text="Blad providera ({}): {}".format(code, message),
                    source_session="session:{}".format(session_id),
                    date=date,
                    confidence=0.7,
                )
            )
    return facts


def _try_lock(workspace: Path) -> int | None:
    """`fcntl.flock` non-blocking; `None` = drugi proces trzyma locka."""
    path = Path(workspace) / LOCK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        return None
    return descriptor


def _unlock(descriptor: int) -> None:
    try:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _new_keys(workspace: Path, facts: list[memory_mod.Fact]) -> int:
    before = {fact.key for fact in memory_mod.load_facts(workspace)}
    return sum(1 for fact in facts if fact.key not in before)


def _rollup_inner(
    workspace: Path, session_id: str, *, dry_run: bool = False
) -> dict:
    """Rollup bez locka (wywolujacy trzyma lock albo to dry-run)."""
    events = sessions_mod.read_session_events(workspace, session_id)
    facts = extract_facts(events, session_id)
    if dry_run:
        # Podglad: liczymy ile by dopisal, ale nic nie dotykamy.
        return {
            "session": session_id,
            "facts": [fact.as_dict() for fact in facts],
            "added": _new_keys(workspace, facts),
            "skipped": False,
        }
    if not facts:
        return {"session": session_id, "facts": [], "added": 0, "skipped": False}
    added = _new_keys(workspace, facts)
    for fact in facts:
        memory_mod.add_fact(workspace, fact)
    return {
        "session": session_id,
        "facts": [fact.as_dict() for fact in facts],
        "added": added,
        "skipped": False,
    }


def rollup(
    workspace: Path | str, session_id: str, *, dry_run: bool = False
) -> dict:
    """Wyciaga fakty z jednej sesji; bez transkryptu zwraca pusto (exit 0).

    Zwraca `{"session": id, "facts": [...], "added": N, "skipped": bool}`;
    `added` liczy fakty o nowych kluczach (takze w dry-run — tyle by
    dopisal), supersede bez nowego klucza to 0. Zajety lock to
    `{"skipped": True}` bez zadnego zapisu.
    """
    workspace = Path(workspace)
    if dry_run:
        return _rollup_inner(workspace, session_id, dry_run=True)
    descriptor = _try_lock(workspace)
    if descriptor is None:
        return {"session": session_id, "facts": [], "added": 0, "skipped": True}
    try:
        return _rollup_inner(workspace, session_id)
    finally:
        _unlock(descriptor)


def consolidate_all(
    workspace: Path | str, *, keep: int = DEFAULT_KEEP, dry_run: bool = False
) -> dict:
    """Rollup wszystkich sesji + archiwizacja nadwyzki ponad `keep`.

    Kolejnosc jest swiadoma: najpierw fakty (takze z sesji, ktore zaraz
    trafia do archiwum), potem przeniesienie plikow. `state.db` nie jest
    dotykane — archiwizacja rusza tylko pliki `.jsonl` i index. Zajety
    lock to `{"skipped": True}`: zero zapisow, zero archiwizacji.
    """
    if keep < 0:
        raise ValueError("keep nie moze byc ujemne: {!r}".format(keep))
    workspace = Path(workspace)
    rows = sessions_mod.list_sessions(workspace)
    summary: dict = {
        "sessions": len(rows),
        "keep": keep,
        "facts": 0,
        "archived": [],
        "dry_run": dry_run,
        "skipped": False,
    }
    if dry_run:
        for row in rows:
            result = _rollup_inner(workspace, str(row.get("id")), dry_run=True)
            summary["facts"] += int(result["added"])
        summary["archived"] = [
            str(row.get("id")) for row in (rows[keep:] if keep < len(rows) else [])
        ]
        return summary
    descriptor = _try_lock(workspace)
    if descriptor is None:
        summary["skipped"] = True
        return summary
    try:
        for row in rows:
            result = _rollup_inner(workspace, str(row.get("id")))
            summary["facts"] += int(result["added"])
        overflow = rows[keep:] if keep < len(rows) else []
        for row in overflow:
            session_id = str(row.get("id"))
            moved = _archive_session(workspace, session_id, row)
            if moved:
                summary["archived"].append(session_id)
        return summary
    finally:
        _unlock(descriptor)


def _archive_session(workspace: Path, session_id: str, row: dict) -> bool:
    """Przenosi transkrypt do archiwum + wiersz w indexie; `False` = brak pliku."""
    source = sessions_mod.transcript_path(workspace, session_id)
    if not source.is_file():
        return False  # sesja tylko z bazy albo juz zarchiwizowana
    target = archive_path(workspace, session_id)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        target.write_bytes(data)
        source.unlink()
    except OSError:
        return False
    entry = {
        "id": session_id,
        "task": str(row.get("task") or ""),
        "status": str(row.get("status") or ""),
        "last_at": int(row.get("last_at") or 0),
        "archived_at": int(time.time()),
    }
    try:
        with open(index_path(workspace), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        return False
    return True
