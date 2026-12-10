"""Zdarzenia zamiast człowieka: file-drop inbox i log-stream watcher (T20, #25).

Film 52JX83rGPLc [00:04:22]: agent startowany zdarzeniem, nie człowiekiem.
Ten moduł zamienia zdarzenia na sesje hosta — jeden przebieg, bez demona:

- **inbox**: pliki `.agent/inbox/*.json` (`{"task": "...", "source": "..."}`)
  zamieniane na sesje; po przetworzeniu plik ląduje w `.agent/inbox/done/`
  (nie jest kasowany); zły JSON albo brak `task` → `.agent/inbox/failed/`
  + wpis w `.agent/events.log`, exit bez crashu,
- **watch**: `--watch <plik> --match <regex>` — linia pasująca do regexu to
  zadanie z payloadem tej linii; jeden przebieg skanuje od zapisanego
  offsetu (`.agent/watch.offset`), bez demona,
- każde **odpalone** zdarzenie zostawia w transkrypcie swojej sesji wpis
  `trigger` (`source`, `payload` po redakcji, `decision: "fire"`); zdarzenia
  pominięte (`skip`/`suppress`) trafiają do `.agent/events.log`,
- **strażnik anty-pętli**: dedupe po hashu `sha256(task + "\\0" + payload)`
  (okno 10 minut) i limit 20 zdarzeń/min na workspace; przekroczenie limitu
  → `SUPPRESS` + wpis, zero spawnów w tym przebiegu (SUPPRESS dotyczy
  spawnów — kwarantanna złych plików do `failed/` idzie dalej),
- **containment**: `--watch` musi leżeć w workspace (po `resolve()`), symlink
  w inboxie jest odrzucany do `failed/`; jeden skan czyta max 1 MB ogona
  pliku (reszta → `SKIP truncated`); regex max 200 znaków (ReDoS);
- **lock**: `--run` bierze `.agent/events.lock` (`O_CREAT|O_EXCL` + pid, jak
  `proactive.lock`); drugi przebieg widzi `locked` i kończy z zerem spawnów.

Stan: `.agent/events.json` (`seen: {hash: at}`, `fired: [at, ...]`).
Dry-run (`--events` bez `--run`) niczego nie zapisuje: nie rusza inboxu,
offsetu ani stanu i nie tworzy `.agent`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import provider as provider_mod

INBOX_DIR = Path(".agent/inbox")
INBOX_DONE = "done"
INBOX_FAILED = "failed"
OFFSET_FILE = Path(".agent/watch.offset")
STATE_FILE = Path(".agent/events.json")
LOG_FILE = Path(".agent/events.log")
LOCK_FILE = Path(".agent/events.lock")

#: Okno deduplikacji (ten sam task+payload nie odpala drugi raz).
DEDUP_WINDOW = 600
#: Okno i limit strażnika tempa (zdarzenia na workspace).
RATE_WINDOW = 60
RATE_MAX = 20
#: Jeden skan czyta najwyżej tyle bajtów ogona pliku (cap rozmiaru).
MAX_SCAN_BYTES = 1_048_576
#: Limit długości regexu `--match` (ReDoS: krótki wzorzec + krótkie linie
#: z logu nie dają katastrofalnego backtrackingu w praktyce).
MAX_PATTERN_LEN = 200


@dataclass(frozen=True)
class Candidate:
    """Jedno zdarzenie kandydujące do sesji."""

    source: str
    task: str
    payload: str
    origin: Path


@dataclass
class Decision:
    candidate: Candidate
    verdict: str  # "fire" | "skip" | "suppress"
    reason: str = ""


@dataclass
class ScanResult:
    candidates: list[Candidate] = field(default_factory=list)
    bad_files: list[tuple[Path, str]] = field(default_factory=list)
    #: Watche, których skan ucięto do ogona (`MAX_SCAN_BYTES`).
    truncated: list[Path] = field(default_factory=list)


def event_hash(task: str, payload: str) -> str:
    """Stabilny hash zdarzenia: `sha256(task + NUL + payload)`."""
    digest = hashlib.sha256()
    digest.update(task.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(payload.encode("utf-8"))
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Źródła
# ---------------------------------------------------------------------------


def _read_inbox(workspace: Path, result: ScanResult) -> None:
    directory = Path(workspace) / INBOX_DIR
    if not directory.is_dir():
        return
    try:
        files = sorted(
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix == ".json"
        )
    except OSError:
        return
    for path in files:
        # Symlink w inboxie to furtka do odczytu spoza workspace (np. link
        # do /etc/hostname jako `task`): odrzucamy do `failed/`, nie czytamy.
        if path.is_symlink():
            result.bad_files.append((path, "symlink odrzucony (event musi byc plikiem)"))
            continue
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            result.bad_files.append((path, "nie mozna odczytac: {}".format(exc)))
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            result.bad_files.append((path, "zly JSON: {}".format(exc)))
            continue
        if not isinstance(data, dict):
            result.bad_files.append((path, "zdarzenie musi byc obiektem JSON"))
            continue
        task = data.get("task")
        if not isinstance(task, str) or not task.strip():
            result.bad_files.append((path, "`task` musi byc niepustym tekstem"))
            continue
        task = task.strip()
        result.candidates.append(
            Candidate(
                source="inbox:{}".format(path.name),
                task=task,
                payload=task,
                origin=path,
            )
        )


def _read_offset(workspace: Path, watch: Path) -> int:
    path = Path(workspace) / OFFSET_FILE
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    if data.get("path") != str(watch):
        return 0
    offset = data.get("offset")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        return 0
    return offset


def resolve_watch(workspace: Path, watch: Path | str) -> Path:
    """Containment watcha: ścieżka po `resolve()` musi leżeć w workspace.

    Poza workspace → `ValueError` (CLI: exit 2), zero odczytu — payload
    spoza workspace nigdy nie trafia do sesji ani logu.
    """
    root = Path(workspace).resolve()
    target = (Path(watch) if Path(watch).is_absolute() else root / watch).resolve()
    try:
        inside = target.is_relative_to(root)
    except (OSError, ValueError):
        inside = False
    if not inside:
        raise ValueError(
            "--watch musi lezec w workspace: {}".format(watch)
        )
    return target


def _read_watch(
    workspace: Path, watch: Path, pattern: "re.Pattern[str]", result: ScanResult
) -> None:
    try:
        size = watch.stat().st_size
    except OSError:
        return
    offset = _read_offset(workspace, watch)
    if offset > size:
        offset = 0
    # Cap rozmiaru: jeden skan czyta max 1 MB ogona (seek od końca).
    # Większy przyrost → `SKIP truncated`, bez wczytywania całości.
    if size - offset > MAX_SCAN_BYTES:
        offset = size - MAX_SCAN_BYTES
        result.truncated.append(watch)
    try:
        with open(watch, "rb") as handle:
            handle.seek(offset)
            data = handle.read(MAX_SCAN_BYTES + 1)
    except OSError:
        return
    for line in data.decode("utf-8", errors="replace").splitlines():
        # NUL-e to szum (m.in. ogon pliku sparse po ucięciu capem) — linia
        # planu ich nie niesie, a `compile_plan` by je odrzucil.
        text = line.replace("\x00", "").strip()
        if not text:
            continue
        if pattern.search(text):
            result.candidates.append(
                Candidate(
                    source="watch:{}".format(watch.name),
                    task=text,
                    payload=text,
                    origin=watch,
                )
            )


def compile_pattern(match: str) -> "re.Pattern[str]":
    """Regex `--match` z limitem długości (ReDoS) i czytelnym błędem."""
    if len(match) > MAX_PATTERN_LEN:
        raise ValueError(
            "regex --match dluzszy niz {} znakow".format(MAX_PATTERN_LEN)
        )
    try:
        return re.compile(match)
    except re.error as exc:
        raise ValueError("zly regex --match: {}".format(exc)) from exc


def collect(
    workspace: Path, *, watch: Path | None = None, match: str | None = None
) -> ScanResult:
    """Czyta źródła bez żadnych efektów ubocznych (dry-run safe)."""
    result = ScanResult()
    _read_inbox(workspace, result)
    if watch is not None and match is not None:
        pattern = compile_pattern(match)
        _read_watch(Path(workspace).resolve(), resolve_watch(workspace, watch), pattern, result)
    return result


def has_sources(workspace: Path, *, watch: Path | None) -> bool:
    """Czy w ogóle są źródła (inbox albo watch)."""
    if watch is not None:
        return True
    return (Path(workspace) / INBOX_DIR).is_dir()


# ---------------------------------------------------------------------------
# Stan: dedupe + strażnik tempa
# ---------------------------------------------------------------------------


def load_state(workspace: Path) -> dict:
    path = Path(workspace) / STATE_FILE
    if not path.is_file():
        return {"seen": {}, "fired": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return {"seen": {}, "fired": []}
    if not isinstance(data, dict):
        return {"seen": {}, "fired": []}
    seen = data.get("seen")
    fired = data.get("fired")
    if not isinstance(seen, dict):
        seen = {}
    if not isinstance(fired, list):
        fired = []
    return {"seen": seen, "fired": fired}


def _save_state(workspace: Path, state: dict) -> None:
    path = Path(workspace) / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )
    os.replace(temporary, path)


def prune(state: dict, now: int) -> dict:
    seen = {
        key: at
        for key, at in state.get("seen", {}).items()
        if isinstance(at, int) and not isinstance(at, bool) and 0 <= now - at < DEDUP_WINDOW
    }
    fired = [
        at
        for at in state.get("fired", [])
        if isinstance(at, int) and not isinstance(at, bool) and 0 <= now - at < RATE_WINDOW
    ]
    return {"seen": seen, "fired": fired}


def decide(candidates: list[Candidate], state: dict, now: int) -> list[Decision]:
    """Dedupe (10 min), potem limit 20/min na cały batch.

    Limit jest na poziomie przebiegu: gdy świeżych zdarzeń jest więcej niż
    wolnego budżetu, cały batch dostaje `suppress` i nic nie odpala (zero
    spawnów) — zamiast cichego odpalenia pierwszych N i zgubienia reszty.
    """
    state = prune(state, now)
    seen = state["seen"]
    decisions: list[Decision] = []
    fresh: list[Decision] = []
    for candidate in candidates:
        digest = event_hash(candidate.task, candidate.payload)
        if digest in seen:
            decisions.append(Decision(candidate, "skip", "duplikat (10 min)"))
        else:
            decision = Decision(candidate, "fire", "")
            decisions.append(decision)
            fresh.append(decision)
    budget = RATE_MAX - len(state["fired"])
    if fresh and len(fresh) > budget:
        for decision in fresh:
            decision.verdict = "suppress"
            decision.reason = "limit 20/min (wolne: {})".format(max(budget, 0))
    return decisions


# ---------------------------------------------------------------------------
# Efekty (--run)
# ---------------------------------------------------------------------------


def append_log(
    workspace: Path,
    *,
    source: str,
    decision: str,
    reason: str = "",
    digest: str = "",
    session: str = "",
) -> None:
    path = Path(workspace) / LOG_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "at": int(time.time()),
                        "source": source,
                        "hash": digest,
                        "decision": decision,
                        "reason": reason,
                        "session": session,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        pass


def _move_inbox_file(path: Path, workspace: Path, target: str) -> None:
    directory = Path(workspace) / INBOX_DIR / target
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / path.name
    try:
        os.replace(path, destination)
    except OSError:
        pass


def consume_bad_files(workspace: Path, bad_files: list[tuple[Path, str]]) -> None:
    """Zły JSON → `failed/` + wpis w logu, bez crashu."""
    for path, reason in bad_files:
        _move_inbox_file(path, workspace, INBOX_FAILED)
        append_log(
            workspace, source="inbox:{}".format(path.name), decision="skip",
            reason=reason,
        )


def consume_candidate(workspace: Path, candidate: Candidate, digest: str) -> None:
    """Zużyj kandydata po odpaleniu: inbox → `done/` (watch: nic do ruszenia)."""
    if candidate.source.startswith("inbox:"):
        _move_inbox_file(candidate.origin, workspace, INBOX_DONE)


def advance_watch_offset(workspace: Path, watch: Path) -> None:
    try:
        size = Path(watch).stat().st_size
    except OSError:
        return
    path = Path(workspace) / OFFSET_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"path": str(Path(watch).resolve()), "offset": size},
                ensure_ascii=False,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def mark_fired(state: dict, digest: str, now: int) -> dict:
    state = prune(state, now)
    state["seen"][digest] = now
    state["fired"].append(now)
    return state


# ---------------------------------------------------------------------------
# Lock współbieżnych przebiegów (`--run`)
# ---------------------------------------------------------------------------


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _lock_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def acquire_lock(workspace: Path) -> bool:
    """`O_CREAT|O_EXCL` + pid (jak `proactive.lock`). Drugi przebieg: `False`.

    Martwy lock po crashu jest usuwany raz; `.agent` powstaje dopiero tutaj,
    więc dry-run (bez locka) nadal niczego nie tworzy.
    """
    path = Path(workspace) / LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            descriptor = os.open(
                path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
            )
        except FileExistsError:
            if _pid_alive(_lock_pid(path)):
                return False
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        return True
    return False


def release_lock(workspace: Path) -> None:
    try:
        (Path(workspace) / LOCK_FILE).unlink()
    except OSError:
        pass


def trigger_entry(candidate: Candidate, *, secret: str | None = None) -> dict:
    """Wpis `trigger` do transkryptu sesji: źródło, payload po redakcji, decyzja."""
    return {
        "source": candidate.source,
        "payload": provider_mod.redact(candidate.payload, secret),
        "decision": "fire",
    }
