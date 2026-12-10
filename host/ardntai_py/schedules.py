"""Wbudowany scheduler hosta: tick bez zewnętrznego crona (T15, #20).

Harmonogramy żyją w SQLite (`.agent/state.db`, tabele `schedules`
i `schedule_runs`) — to samo at-most-once co reszta hosta, zero nowych
zależności, zero sieci.

Semantyka:

- wpis: `name`, `kind` (`every`/`at`), `spec` (`every: <sekundy>` albo
  `at: <HH:MM>` lokalnie), `task`, opcjonalny `profile`, `enabled`,
  `last_run` (epoch ostatniego odpalenia, `0` = nigdy);
- `every`: należny, gdy `now - last_run >= sekundy` (pierwsze odpalenie
  od razu po starcie pętli);
- `at`: należny, gdy dzisiejsze `HH:MM` (czas lokalny) już minęło, a
  `last_run` jest starsze niż to dzisiejsze wystąpienie — czyli max
  jedno odpalenie dziennie;
- każdy wpis daje max 1 sesję na okno (po odpaleniu `last_run = now`);
- limit globalny: max 10 odpaleń/h (`schedule_runs`, trwale, anti-loop
  jak T20); przekroczenie tłumi cały batch, bez spawnów;
- kill-switch: plik `.agent/STOP` albo wyłączenie wszystkich wpisów
  (`--schedule-off all`) kończy `--serve` z exit 0;
- task `--tick` nie idzie przez `run_task`, tylko woła
  `proactive.tick --run` (te same reguły, cooldown, lock).

Odczyty (`list`) nie tworzą `.agent`: brak bazy znaczy pusta lista.
Zapisy walidują wszystko PRZED pierwszym dotknięciem dysku — zły spec
to exit 2 i zero zapisu.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

AGENT = Path(".agent")
DB_NAME = "state.db"
STOP_FILE = AGENT / "STOP"
SCHEDULES_TABLE = "schedules"
RUNS_TABLE = "schedule_runs"

SCHEDULE_SCHEMA = """
CREATE TABLE IF NOT EXISTS schedules(
    name TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    spec TEXT NOT NULL,
    task TEXT NOT NULL,
    profile TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS schedule_runs(
    at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS schedule_runs_at ON schedule_runs(at);
"""

SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
AT_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")

MAX_RUNS_PER_HOUR = 10
HOUR_SECONDS = 3600
POLL_SECONDS = 30
RESERVED_NAMES = ("all",)


class ScheduleError(Exception):
    """Zły spec, nieznana nazwa albo duplikat; wołający daje exit 2."""


@dataclass(frozen=True)
class Schedule:
    name: str
    kind: str  # "every" | "at"
    spec: str
    task: str
    profile: str | None
    enabled: bool
    last_run: int


# ---------------------------------------------------------------------------
# Spec
# ---------------------------------------------------------------------------


def parse_spec(
    every: str | None, at: str | None
) -> tuple[str, str]:
    """`(kind, spec)` albo `ScheduleError`. Oba/żadne to też błąd."""
    if every is not None and at is not None:
        raise ScheduleError("--every i --at wykluczaja sie")
    if every is None and at is None:
        raise ScheduleError("wymagane --every <sekundy> albo --at <HH:MM>")
    if every is not None:
        try:
            seconds = int(str(every).strip())
        except (ValueError, AttributeError) as exc:
            raise ScheduleError(
                "--every musi byc liczba sekund, nie {!r}".format(every)
            ) from exc
        if seconds < 1:
            raise ScheduleError("--every musi byc >= 1 (sekundy)")
        return ("every", str(seconds))
    text = str(at).strip()
    if not AT_RE.match(text):
        raise ScheduleError(
            "--at musi byc HH:MM (00:00-23:59), nie {!r}".format(at)
        )
    return ("at", text)


def check_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned or not SAFE_NAME.match(cleaned):
        raise ScheduleError(
            "nazwa musi pasowac do [A-Za-z0-9._-], nie {!r}".format(name)
        )
    if cleaned in RESERVED_NAMES:
        raise ScheduleError("nazwa {!r} jest zarezerwowana".format(cleaned))
    return cleaned


def check_task(task: str) -> str:
    cleaned = (task or "").strip()
    if not cleaned:
        raise ScheduleError("zadanie nie moze byc puste (po `--`)")
    return cleaned


# ---------------------------------------------------------------------------
# Dostęp do bazy (odczyt nie tworzy `.agent`)
# ---------------------------------------------------------------------------


def _db_path(workspace: Path) -> Path:
    return Path(workspace) / AGENT / DB_NAME


def _connect_readonly(workspace: Path) -> sqlite3.Connection | None:
    """`None` = brak bazy = brak harmonogramów (zero tworzenia plików)."""
    path = _db_path(workspace)
    if not path.is_file():
        return None
    try:
        return sqlite3.connect(
            "file:{}?mode=ro".format(path), uri=True, timeout=5.0
        )
    except sqlite3.Error:
        return None


def _connect_write(workspace: Path) -> sqlite3.Connection:
    path = _db_path(workspace)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None)
    except sqlite3.Error as exc:
        raise ScheduleError("sqlite open: {}".format(exc)) from exc
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.executescript(SCHEDULE_SCHEMA)
    except sqlite3.Error as exc:
        conn.close()
        raise ScheduleError("sqlite schema: {}".format(exc)) from exc
    return conn


def _row_to_schedule(row: tuple) -> Schedule:
    name, kind, spec, task, profile, enabled, last_run = row
    return Schedule(
        name=name,
        kind=kind,
        spec=spec,
        task=task,
        profile=profile,
        enabled=bool(enabled),
        last_run=int(last_run or 0),
    )


def list_schedules(workspace: Path) -> list[Schedule]:
    """Wszystkie wpisy po nazwie; brak bazy = `[]`, bez tworzenia `.agent`."""
    conn = _connect_readonly(workspace)
    if conn is None:
        return []
    try:
        try:
            rows = conn.execute(
                "SELECT name, kind, spec, task, profile, enabled, last_run"
                " FROM schedules ORDER BY name"
            ).fetchall()
        except sqlite3.Error:
            # Tabela jeszcze nie istnieje (baza sprzed T15) = pusto.
            return []
        return [_row_to_schedule(row) for row in rows]
    finally:
        conn.close()


def get_schedule(workspace: Path, name: str) -> Schedule | None:
    for entry in list_schedules(workspace):
        if entry.name == name:
            return entry
    return None


def add_schedule(
    workspace: Path,
    name: str,
    kind: str,
    spec: str,
    task: str,
    profile: str | None = None,
) -> Schedule:
    """Walidacja w całości PRZED zapisem; duplikat to błąd, nie nadpisanie."""
    name = check_name(name)
    if kind not in ("every", "at"):
        raise ScheduleError("nieznany kind {!r}".format(kind))
    task = check_task(task)
    if profile is not None:
        from . import profiles as profiles_mod

        try:
            profiles_mod.load_profile_by_name(profile, Path(workspace))
        except profiles_mod.ProfileError as exc:
            raise ScheduleError("profil {!r}: {}".format(profile, exc)) from exc
    if get_schedule(workspace, name) is not None:
        raise ScheduleError("harmonogram {!r} juz istnieje".format(name))
    entry = Schedule(
        name=name,
        kind=kind,
        spec=spec,
        task=task,
        profile=profile,
        enabled=True,
        last_run=0,
    )
    conn = _connect_write(workspace)
    try:
        try:
            conn.execute(
                "INSERT INTO schedules(name, kind, spec, task, profile,"
                " enabled, last_run) VALUES(?, ?, ?, ?, ?, 1, 0)",
                (entry.name, entry.kind, entry.spec, entry.task, entry.profile),
            )
        except sqlite3.Error as exc:
            raise ScheduleError("sqlite insert: {}".format(exc)) from exc
    finally:
        conn.close()
    return entry


def remove_schedule(workspace: Path, name: str) -> None:
    name = check_name(name)
    if get_schedule(workspace, name) is None:
        raise ScheduleError("nieznany harmonogram {!r}".format(name))
    conn = _connect_write(workspace)
    try:
        try:
            conn.execute("DELETE FROM schedules WHERE name=?", (name,))
        except sqlite3.Error as exc:
            raise ScheduleError("sqlite delete: {}".format(exc)) from exc
    finally:
        conn.close()


def set_enabled(workspace: Path, name: str, enabled: bool) -> int:
    """Zwraca liczbę zmienionych wpisów; `all` znaczy wszystkie.

    Walidacja (read-only, bez tworzenia `.agent`) jest PRZED zapisem —
    nieznana nazwa na świeżym workspace to błąd bez żadnego pliku.
    """
    if name == "all":
        if not list_schedules(workspace):
            raise ScheduleError("brak harmonogramow (nie ma czego wylaczyc)")
    else:
        cleaned = check_name(name)
        if get_schedule(workspace, cleaned) is None:
            raise ScheduleError("nieznany harmonogram {!r}".format(name))
        name = cleaned
    conn = _connect_write(workspace)
    try:
        try:
            if name == "all":
                cursor = conn.execute(
                    "UPDATE schedules SET enabled=?", (1 if enabled else 0,)
                )
                return cursor.rowcount
            conn.execute(
                "UPDATE schedules SET enabled=? WHERE name=?",
                (1 if enabled else 0, name),
            )
        except sqlite3.Error as exc:
            raise ScheduleError("sqlite update: {}".format(exc)) from exc
        return 1
    finally:
        conn.close()


def render_lines(entries: list[Schedule]) -> list[str]:
    lines = []
    for entry in entries:
        lines.append(
            "{} {}:{} task={!r} profile={} {} last_run={}".format(
                entry.name,
                entry.kind,
                entry.spec,
                entry.task,
                entry.profile or "-",
                "on" if entry.enabled else "off",
                entry.last_run,
            )
        )
    return lines


# ---------------------------------------------------------------------------
# Należność (czysty czas, wstrzykiwany zegar w testach)
# ---------------------------------------------------------------------------


def _local_today_occurrence(now: int, spec: str) -> int:
    """Epoch dzisiejszego `HH:MM` w czasie lokalnym."""
    match = AT_RE.match(spec)
    assert match is not None
    hour, minute = int(match.group(1)), int(match.group(2))
    local = time.localtime(now)
    occurrence = time.mktime(
        (
            local.tm_year,
            local.tm_mon,
            local.tm_mday,
            hour,
            minute,
            0,
            local.tm_wday,
            local.tm_yday,
            local.tm_isdst,
        )
    )
    return int(occurrence)


def is_due(entry: Schedule, now: int) -> bool:
    """Czy wpis jest należny o `now` (bez efektów ubocznych)."""
    if not entry.enabled:
        return False
    if entry.kind == "every":
        try:
            seconds = int(entry.spec)
        except ValueError:
            return False
        return now - entry.last_run >= seconds
    if entry.kind == "at":
        if not AT_RE.match(entry.spec):
            return False
        return now >= _local_today_occurrence(now, entry.spec) and (
            entry.last_run < _local_today_occurrence(now, entry.spec)
        )
    return False


def due_schedules(
    workspace: Path, now: int
) -> tuple[list[Schedule], list[Schedule]]:
    """`(due, skipped)`: należne i wyłączone/nie-należne (do raportu)."""
    due: list[Schedule] = []
    skipped: list[Schedule] = []
    for entry in list_schedules(workspace):
        (due if is_due(entry, now) else skipped).append(entry)
    return due, skipped


# ---------------------------------------------------------------------------
# Limit odpaleń (trwały, jak T20)
# ---------------------------------------------------------------------------


def _prune_runs(conn: sqlite3.Connection, now: int) -> int:
    try:
        conn.execute(
            "DELETE FROM schedule_runs WHERE at <= ?", (now - HOUR_SECONDS,)
        )
        row = conn.execute("SELECT COUNT(*) FROM schedule_runs").fetchone()
    except sqlite3.Error as exc:
        raise ScheduleError("sqlite runs: {}".format(exc)) from exc
    return int(row[0]) if row else 0


def runs_in_last_hour(workspace: Path, now: int) -> int:
    conn = _connect_readonly(workspace)
    if conn is None:
        return 0
    try:
        try:
            row = conn.execute(
                "SELECT COUNT(*) FROM schedule_runs WHERE at > ?",
                (now - HOUR_SECONDS,),
            ).fetchone()
        except sqlite3.Error:
            return 0
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _record_run(conn: sqlite3.Connection, now: int) -> None:
    try:
        conn.execute("INSERT INTO schedule_runs(at) VALUES(?)", (now,))
    except sqlite3.Error as exc:
        raise ScheduleError("sqlite runs: {}".format(exc)) from exc


# ---------------------------------------------------------------------------
# Lock batcha (jeden serve naraz — jak `proactive.lock` / `events.lock`)
# ---------------------------------------------------------------------------

LOCK_FILE = AGENT / "schedules.lock"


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
    """`O_CREAT|O_EXCL` + pid. Martwy lock po crashu usuwany raz."""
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


def mark_fired(workspace: Path, name: str, now: int) -> None:
    """`last_run = now` + wpis w `schedule_runs` (jedna sesja na okno)."""
    conn = _connect_write(workspace)
    try:
        try:
            conn.execute(
                "UPDATE schedules SET last_run=? WHERE name=?", (now, name)
            )
            _record_run(conn, now)
            _prune_runs(conn, now)
        except sqlite3.Error as exc:
            raise ScheduleError("sqlite fired: {}".format(exc)) from exc
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Odpalanie i pętla `--serve`
# ---------------------------------------------------------------------------


def stop_requested(workspace: Path) -> bool:
    """Kill-switch: plik `.agent/STOP` kończy pętlę (exit 0)."""
    try:
        return (Path(workspace) / STOP_FILE).is_file()
    except OSError:
        return False


def _fire_entry(
    entry: Schedule,
    workspace: Path,
    *,
    client,
    provider: str,
    max_steps: int,
    now: int,
    out: Callable[[str], None],
) -> int:
    """Jedno odpalenie przez ten sam `run_task` (bramki, journal).

    Zwraca exit code; task `--tick` woła `proactive.tick --run` zamiast
    planu. `last_run` jest zapisywane PRZED efektem (jedna sesja na okno:
    crash nie odpala drugi raz w tym samym oknie).
    """
    from . import loop as loop_mod
    from . import proactive as proactive_mod

    session_id = "sched-{}-{}-{}".format(entry.name, now, os.getpid())
    mark_fired(workspace, entry.name, now)
    if entry.task.strip() == "--tick":
        try:
            result = proactive_mod.tick(
                Path(workspace), now=now, run=True, provider=provider
            )
        except proactive_mod.PolicyError as exc:
            out("FAILED schedule {}: policies: {}".format(entry.name, exc))
            return 2
        out(
            "SCHED-FIRE {} session=tick exit={}".format(
                entry.name, result.exit_code
            )
        )
        return result.exit_code
    try:
        plan = loop_mod.compile_plan(entry.task)
    except loop_mod.PlanError as exc:
        out("FAILED schedule {}: zly plan: {}".format(entry.name, exc))
        return 2
    profile = None
    if entry.profile:
        from . import profiles as profiles_mod

        try:
            profile = profiles_mod.load_profile_by_name(
                entry.profile, Path(workspace)
            )
        except profiles_mod.ProfileError as exc:
            out("FAILED schedule {}: profil: {}".format(entry.name, exc))
            return 2
    try:
        outcome = loop_mod.run_task(
            entry.task,
            Path(workspace),
            client=client,
            plan=plan,
            max_steps=max_steps,
            out=out,
            session_id=session_id,
            profile=profile,
            trigger={
                "source": "schedule:{}".format(entry.name),
                "task": entry.task,
                "decision": "fire",
            },
        )
    except Exception as exc:  # noqa: BLE001 — odpalenie nie kładzie pętli
        out("FAILED schedule {}: {}".format(entry.name, exc))
        return 4
    out(
        "SCHED-FIRE {} session={} exit={}".format(
            entry.name, session_id, outcome.exit_code
        )
    )
    return outcome.exit_code


def serve_once(
    workspace: Path,
    now: int,
    *,
    run_fn: Callable[[Schedule, int], int] | None = None,
    client=None,
    provider: str = "mock",
    max_steps: int = 30,
    out: Callable[[str], None] | None = None,
) -> tuple[list[str], list[str]]:
    """Jedna iteracja pętli: `(fired, suppressed)`.

    `run_fn(entry, now)` jest wstrzykiwane w testach; `None` znaczy
    prawdziwe odpalenie przez `_fire_entry` (potrzebuje `client` albo
    odpala tylko wpisy `--tick`).

    Cały batch biegnie pod `.agent/schedules.lock` (check limitu +
    `mark_fired` + odpalenia): drugi równoległy serve widzi `locked`
    i kończy iterację z zerem spawnów. Lock nie przerywa odpalenia
    w środku — pętla sprawdza STOP między batchami, nie w `run_task`.
    """
    from . import loop as loop_mod

    emit = out or (lambda line: print(line, flush=True))
    due, _skipped = due_schedules(workspace, now)
    if not due:
        return ([], [])
    if not acquire_lock(workspace):
        emit("scheduler: locked (.agent/schedules.lock, zero spawnow)")
        return ([], [])
    try:
        return _serve_due(
            workspace,
            now,
            due,
            run_fn=run_fn,
            client=client,
            provider=provider,
            max_steps=max_steps or loop_mod.MAX_STEPS_DEFAULT,
            emit=emit,
        )
    finally:
        release_lock(workspace)


def _serve_due(
    workspace: Path,
    now: int,
    due: list[Schedule],
    *,
    run_fn: Callable[[Schedule, int], int] | None,
    client,
    provider: str,
    max_steps: int,
    emit: Callable[[str], None],
) -> tuple[list[str], list[str]]:
    """Batch pod lockiem: limit 10/h, potem odpalenia po kolei."""
    if runs_in_last_hour(workspace, now) >= MAX_RUNS_PER_HOUR:
        for entry in due:
            emit(
                "SUPPRESS {} limit {}/h (anti-loop)".format(
                    entry.name, MAX_RUNS_PER_HOUR
                )
            )
        return ([], [entry.name for entry in due])
    fired: list[str] = []
    suppressed: list[str] = []
    for entry in due:
        # Limit liczony na bieżąco: batch większy niż reszta budżetu tnie
        # ogon, zamiast przekraczać 10/h.
        if runs_in_last_hour(workspace, now) >= MAX_RUNS_PER_HOUR:
            emit(
                "SUPPRESS {} limit {}/h (anti-loop)".format(
                    entry.name, MAX_RUNS_PER_HOUR
                )
            )
            suppressed.append(entry.name)
            continue
        if run_fn is not None:
            mark_fired(workspace, entry.name, now)
            code = run_fn(entry, now)
            emit(
                "SCHED-FIRE {} session=test exit={}".format(entry.name, code)
            )
        else:
            if client is None and entry.task.strip() != "--tick":
                emit("FAILED schedule {}: brak perimetru".format(entry.name))
                suppressed.append(entry.name)
                continue
            code = _fire_entry(
                entry,
                workspace,
                client=client,
                provider=provider,
                max_steps=max_steps or loop_mod.MAX_STEPS_DEFAULT,
                now=now,
                out=emit,
            )
        fired.append(entry.name)
    return (fired, suppressed)


def serve_forever(
    workspace: Path,
    *,
    provider: str = "mock",
    max_steps: int = 30,
    poll_seconds: int = POLL_SECONDS,
    bin_path: Path | None = None,
    now_fn: Callable[[], int] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
    max_iterations: int | None = None,
    run_fn: Callable[[Schedule, int], int] | None = None,
    out: Callable[[str], None] | None = None,
) -> int:
    """Pętla foreground: poll co `poll_seconds`, odpalenie należnych.

    `max_iterations` istnieje dla testów (bez czekania, z wstrzykniętym
    zegarem); produkcyjnie `None` = w nieskończoność, do STOP/off-all.
    """
    from . import loop as loop_mod
    from . import proactive as proactive_mod
    from .mcp import McpClient

    emit = out or (lambda line: print(line, flush=True))
    tick = now_fn or (lambda: int(time.time()))
    sleep = sleep_fn or time.sleep
    if provider not in proactive_mod.PROVIDERS:
        emit("FAILED schedule: nieznany provider {!r}".format(provider))
        return 2

    client = None
    exit_code = 0
    iteration = 0
    try:
        while True:
            if stop_requested(workspace):
                emit("scheduler: STOP (.agent/STOP) — koniec")
                break
            entries = list_schedules(workspace)
            if entries and not any(entry.enabled for entry in entries):
                emit("scheduler: wszystkie harmonogramy off — koniec")
                break
            now = int(tick())
            due, _skipped = due_schedules(workspace, now)
            if due and client is None and run_fn is None:
                needs_client = any(
                    entry.task.strip() != "--tick" for entry in due
                )
                if needs_client:
                    try:
                        client = McpClient.spawn(workspace, bin_path)
                    except Exception as exc:
                        emit("FAILED schedule: {}".format(exc))
                        exit_code = 4
                        break
            fired, _suppressed = serve_once(
                workspace,
                now,
                run_fn=run_fn,
                client=client,
                provider=provider,
                max_steps=max_steps or loop_mod.MAX_STEPS_DEFAULT,
                out=emit,
            )
            iteration += 1
            if max_iterations is not None and iteration >= max_iterations:
                break
            sleep(poll_seconds)
    finally:
        if client is not None:
            client.shutdown()
    return exit_code
