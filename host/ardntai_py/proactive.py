"""Proaktywność hosta: reguły lokalne, default-deny (T13a, #17).

Ten moduł przenosi semantykę `app/src/proactive.rs` do hosta Pythona:

- aktywne reguły: `policies/*.json` w workspace (jak w starym rdzeniu),
- przykład reguły: `host/examples/policies/` w repo — świeży workspace go
  nie ma, więc nie jest aktywny;
- log przebiegów: `.agent/policies.log` (ten sam format linii JSON co Rust:
  `{"at", "policy", "effect", "shadow"}`),
- cooldown: `.agent/proactive.json` (`rules.<name>.last_run`),
- worker: `.agent/workers/<sesja>.log`.

Zasady, które muszą być prawdziwe naraz:

1. **Default-deny** — brak plików polityk znaczy zero akcji i **zero
   `.agent`**. Świeży workspace nie dostaje stanu od samego `tick`.
2. **Fail-closed** — zły JSON, nieznane `when` albo puste `action` to błąd
   (CLI: exit 2) *przed* jakimkolwiek wyzwalaczem; żadna inna reguła w tym
   przebiegu nie działa.
3. **Cooldown per reguła** — liczony tylko od faktycznego uruchomienia
   workera (`tick --run`). Dry-run nic nie zapisuje, więc podgląd nie zjada
   okna. Błąd spawnu też nie zapisuje cooldownu (następny tick może
   spróbować ponownie).
4. **Cisza** — `quiet_hours: [od, do)` w godzinach lokalnych; `start == end`
   jest błędem, a okno przez północ (`[22, 6)`) jest sumą dwóch przedziałów.
5. **Bez rekurencji** — `ARNDTAI_WORKER=1` kończy `tick` natychmiast
   (exit 0, zero spawnów), zanim ktokolwiek dotknie polityk.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import profiles as profiles_mod
from . import review as review_mod
from . import sessions as sessions_mod

AGENT = Path(".agent")
POLICY_DIR = Path("policies")
STATE_FILE = AGENT / "proactive.json"
LOG_FILE = AGENT / "policies.log"
WORKERS_DIR = AGENT / "workers"
TRANSCRIPTS = AGENT / "transcripts"
TRIGGER_INBOX = AGENT / "trigger_inbox.jsonl"
LOCK_FILE = AGENT / "proactive.lock"
WORKER_ENV = "ARNDTAI_WORKER"
WORKER_SESSION_PREFIX = "worker-"
PROVIDERS = ("mock", "openai")
DAY_SECONDS = 86_400

WHEN = ("session_failed", "denied", "idle_hours")
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


class PolicyError(Exception):
    """Reguła albo stan nie przechodzi walidacji; zero akcji."""


@dataclass(frozen=True)
class Policy:
    name: str
    when: str
    threshold: int
    cooldown_hours: int
    quiet_hours: tuple[int, int] | None
    action: str
    note: str
    profile: str | None
    path: Path
    shadow_days: int = 0
    max_per_day: int = 0
    #: `True` = trafienie nie spawnowuje workera, tylko kolejkuje propozycje
    #: do `.agent/review.jsonl` (T21, #26 — minimalna kolejka z #21/T16).
    review: bool = False


@dataclass
class Signals:
    """Wyzwalacze czytane bez modelu i bez sieci."""

    last_status: str = "brak"
    denied: int = 0
    idle_hours: int = 0
    has_state: bool = False


@dataclass
class TickResult:
    hits: list[Policy] = field(default_factory=list)
    suppressed: list[tuple[str, str]] = field(default_factory=list)
    fired: list[tuple[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 2 if self.errors else 0


# ---------------------------------------------------------------------------
# Walidacja reguł
# ---------------------------------------------------------------------------


def _int_field(data: dict, key: str, default: int, *, minimum: int, path: Path) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise PolicyError(
            "{}: `{}` musi byc liczba >= {}".format(path.name, key, minimum)
        )
    return value


def _normalize_name(value: str, path: Path) -> str:
    name = value.strip()
    if not name or not SAFE_NAME.match(name):
        raise PolicyError(
            "{}: `name` musi byc niepusty i pasowac do [A-Za-z0-9._-]".format(path.name)
        )
    return name


def _parse_policy(path: Path) -> Policy:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PolicyError("{}: nie mozna odczytac: {}".format(path.name, exc)) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PolicyError("{}: zly JSON: {}".format(path.name, exc)) from exc
    if not isinstance(data, dict):
        raise PolicyError("{}: reguła musi byc obiektem JSON".format(path.name))

    when = data.get("when")
    if when not in WHEN:
        raise PolicyError(
            "{}: nieznane `when` {!r} (dozwolone: {})".format(
                path.name, when, ", ".join(WHEN)
            )
        )

    action = data.get("action")
    if not isinstance(action, str) or not action.strip():
        raise PolicyError("{}: `action` nie moze byc puste".format(path.name))

    name = _normalize_name(str(data.get("name") or path.stem), path)
    threshold = _int_field(data, "threshold", 1, minimum=1, path=path)
    cooldown = _int_field(data, "cooldown_hours", 1, minimum=1, path=path)

    quiet: tuple[int, int] | None = None
    raw_quiet = data.get("quiet_hours")
    if raw_quiet is not None:
        if (
            not isinstance(raw_quiet, list)
            or len(raw_quiet) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in raw_quiet)
        ):
            raise PolicyError(
                "{}: `quiet_hours` musi byc lista [od, do]".format(path.name)
            )
        start, end = raw_quiet
        if not (0 <= start <= 23 and 0 <= end <= 24) or start == end:
            raise PolicyError(
                "{}: `quiet_hours` musi byc [od, do) w zakresie 0..23 / 0..24"
                " i od != do".format(path.name)
            )
        quiet = (start, end)

    profile = data.get("profile")
    if profile is not None:
        if not isinstance(profile, str) or not SAFE_NAME.match(profile.strip()):
            raise PolicyError(
                "{}: `profile` musi byc nazwa [A-Za-z0-9._-]".format(path.name)
            )
        profile = profile.strip()

    shadow_days = _int_field(data, "shadow_days", 0, minimum=0, path=path)
    max_per_day = _int_field(data, "max_per_day", 0, minimum=0, path=path)

    review = data.get("review", False)
    if not isinstance(review, bool):
        raise PolicyError(
            "{}: `review` musi byc true/false".format(path.name)
        )

    note = data.get("note")
    if not isinstance(note, str):
        note = ""

    return Policy(
        name=name,
        when=when,
        threshold=threshold,
        cooldown_hours=cooldown,
        quiet_hours=quiet,
        action=action.strip(),
        note=note,
        profile=profile,
        path=path,
        shadow_days=shadow_days,
        max_per_day=max_per_day,
        review=review,
    )


def load_policies(workspace: Path) -> list[Policy]:
    """Reguły z `policies/*.json`; brak katalogu = default-deny.

    Kolejność jest stała (nazwa pliku), a każdy błąd zatrzymuje cały przebieg:
    reguła, której nie rozumiemy, nie może zostać po cichu pominięta.
    """
    directory = Path(workspace) / POLICY_DIR
    if not directory.is_dir():
        return []
    try:
        files = sorted(
            path
            for path in directory.iterdir()
            if path.is_file() and path.suffix == ".json"
        )
    except OSError as exc:
        raise PolicyError("policies: nie mozna odczytac katalogu: {}".format(exc)) from exc
    if not files:
        return []
    policies = [_parse_policy(path) for path in files]
    names = [policy.name for policy in policies]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise PolicyError(
            "policies: zduplikowane nazwy: {}".format(", ".join(duplicates))
        )
    # Profil jest czescia perimetru workera: nieistniejacy albo zepsuty plik
    # to blad przed spawnem, nie cichy `FAILED profile` w tle.
    for policy in policies:
        if not policy.profile:
            continue
        try:
            profiles_mod.load_profile_by_name(policy.profile, workspace)
        except profiles_mod.ProfileError as exc:
            raise PolicyError(
                "{}: profil {!r}: {}".format(policy.name, policy.profile, exc)
            ) from exc
    return policies


# ---------------------------------------------------------------------------
# Sygnały
# ---------------------------------------------------------------------------


def _newest_transcript(workspace: Path) -> Path | None:
    directory = Path(workspace) / TRANSCRIPTS
    if not directory.is_dir():
        return None
    try:
        # Sesje `worker-*` nie sa sygnalem dla kolejnych regul: inaczej worker
        # z FAILED napedzalby petle worker -> worker.
        paths = [
            path
            for path in directory.glob("*.jsonl")
            if path.is_file() and not path.stem.startswith(WORKER_SESSION_PREFIX)
        ]
    except OSError:
        return None
    if not paths:
        return None
    try:
        return max(paths, key=lambda path: (path.stat().st_mtime, path.name))
    except OSError:
        return None


def _denied_key(at, tool, reason) -> tuple:
    return (at, tool, reason)


def _denied_in_inbox(workspace: Path) -> set[tuple]:
    """Klucze odmow z inboxu; te sama odmowa w transkrypcie nie liczy sie dwa razy."""
    path = Path(workspace) / TRIGGER_INBOX
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    keys: set[tuple] = set()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("kind") == "denied":
            keys.add(
                _denied_key(
                    event.get("at"), event.get("tool"), event.get("reason")
                )
            )
    return keys


def signals(workspace: Path, now: int | None = None) -> Signals:
    """`session_failed`, `denied`, `idle_hours` z transkryptu i inboxu.

    `idle_hours` liczy się od mtime **najnowszego** transkryptu. Brak
    transkryptów to brak stanu — żaden wyzwalacz nie strzela, nawet gdy sam
    `trigger_inbox` istnieje.
    """
    moment = int(time.time() if now is None else now)
    latest = _newest_transcript(workspace)
    if latest is None:
        return Signals()

    result = Signals(has_state=True)
    try:
        mtime = latest.stat().st_mtime
    except OSError:
        mtime = 0
    if mtime and mtime <= moment:
        result.idle_hours = int((moment - mtime) // 3600)

    status = "brak"
    denied: set[tuple] = set()
    for event in sessions_mod.read_events(latest):
        kind = event.get("kind")
        data = event.get("data") or {}
        if kind == "denied":
            denied.add(
                _denied_key(
                    event.get("at"), data.get("tool"), data.get("reason")
                )
            )
        if kind in ("task_end", "summary"):
            value = data.get("status")
            if isinstance(value, str) and value:
                status = value
    result.last_status = status
    result.denied = len(denied | _denied_in_inbox(workspace))
    return result


def matches(policy: Policy, signal: Signals) -> bool:
    if not signal.has_state:
        return False
    if policy.when == "session_failed":
        return signal.last_status.startswith("FAILED")
    if policy.when == "denied":
        return signal.denied >= max(policy.threshold, 1)
    if policy.when == "idle_hours":
        return signal.idle_hours >= max(policy.threshold, 1)
    return False


def in_quiet_hours(hour: int, start: int, end: int) -> bool:
    """Czy godzina `hour` wpada w okno `[start, end)`; `[22, 6)` przechodzi północ."""
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


# ---------------------------------------------------------------------------
# Cooldown i log
# ---------------------------------------------------------------------------


def load_state(workspace: Path) -> dict:
    path = Path(workspace) / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        # Uszkodzony stan nie może udawać „brak cooldownu”: to powtórzyłoby
        # akcję. Fail-closed, jak przy regułach.
        raise PolicyError("proactive.json: zly stan: {}".format(exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("rules", {}), dict):
        raise PolicyError("proactive.json: zly ksztalt stanu")
    return data


def _save_state(workspace: Path, state: dict) -> None:
    path = Path(workspace) / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8"
    )
    os.replace(temporary, path)


def in_cooldown(state: dict, policy: Policy, now: int) -> bool:
    entry = (state.get("rules") or {}).get(policy.name) or {}
    last = entry.get("last_run")
    if isinstance(last, bool) or not isinstance(last, int):
        return False
    window = policy.cooldown_hours * 3600
    age = now - last
    # Znacznik z przyszłości traktujemy jak aktywny cooldown (fail-closed).
    return age < window


def append_log(workspace: Path, now: int, policy: str, effect: str, *, shadow: bool = False) -> None:
    """Linia zgodna z formatem Rusta: `{at, policy, effect, shadow}`."""
    path = Path(workspace) / LOG_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "at": int(now),
                        "policy": policy,
                        "effect": effect,
                        "shadow": bool(shadow),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    except OSError:
        # Log jest eksportem; jego awaria nie może udawać, że akcja nie
        # zaszła, ani zablokować kolejnych reguł.
        pass


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


def worker_command(
    workspace: Path,
    policy: Policy,
    session_id: str,
    provider: str,
    *,
    python: str | None = None,
    run_py: Path | None = None,
) -> list[str]:
    """Argv workera; `--session worker-<name>-<epoch>` i ten sam provider."""
    entry = run_py or (Path(__file__).resolve().parents[1] / "run.py")
    argv = [
        python or sys.executable,
        str(entry),
        "-w",
        str(workspace),
        "--once",
        "--provider",
        provider,
        "--session",
        session_id,
    ]
    if policy.profile:
        argv.extend(["--profile", policy.profile])
    # `--` konczy opcje: action zaczynajace sie od `-` jest zadaniem, nie
    # flaga hosta (np. `--stdin-tasks` nie przelaczy trybu).
    argv.extend(["--", policy.action])
    return argv


def worker_environment(base: dict | None = None) -> dict:
    env = dict(os.environ if base is None else base)
    env[WORKER_ENV] = "1"
    return env


def spawn_worker(
    workspace: Path,
    policy: Policy,
    session_id: str,
    provider: str,
    *,
    python: str | None = None,
    run_py: Path | None = None,
) -> subprocess.Popen:
    """Startuje hosta w nowej sesji i **nie czeka** na wynik."""
    log_path = Path(workspace) / WORKERS_DIR / (session_id + ".log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    argv = worker_command(
        workspace, policy, session_id, provider, python=python, run_py=run_py
    )
    # Log workera moze zawierac tresc zadania: nowy plik od razu 0600,
    # a istniejacy dostaje ten tryb jawnie (open nie zmienia uprawnien).
    fd = os.open(log_path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.chmod(log_path, 0o600)
    except OSError:
        pass
    with os.fdopen(fd, "ab") as log:
        return subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=worker_environment(),
            start_new_session=True,
            close_fds=True,
        )


# ---------------------------------------------------------------------------
# Jeden przebieg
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
    """`O_CREAT|O_EXCL` + pid. Stary lock po crashu jest usuwany raz."""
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


def _queue_review(
    workspace: Path,
    policy: Policy,
    moment: int,
    state: dict,
    rules: dict,
    runs: list[int],
    emit: Callable[[str], None],
    result: TickResult,
) -> TickResult:
    """Trafienie polityki `review`: akcja do kolejki zamiast workera (T21).

    `action` kompiluje się tą samą gramatyką co plan deterministyczny; każdy
    krok to osobna propozycja ze źródłem `tick:<reguła>`. Identyczne wpisy
    `pending` nie dublują kolejki. Cooldown i budżet uwagi liczą się jak przy
    spawnie — reguła nie kolejkuje w kółko tego samego.
    """
    from . import loop as loop_mod

    try:
        plan = loop_mod.compile_plan(policy.action)
    except loop_mod.PlanError as exc:
        message = "{}: akcja nie kompiluje sie do planu: {}".format(policy.name, exc)
        result.errors.append(message)
        emit("FAILED " + message)
        append_log(workspace, moment, policy.name, "review: blad planu")
        return result
    try:
        existing = review_mod.load_entries(workspace)
    except review_mod.ReviewError as exc:
        message = "{}: {}".format(policy.name, exc)
        result.errors.append(message)
        emit("FAILED " + message)
        return result
    queued = 0
    source = "tick:{}".format(policy.name)
    session_id = "review-{}-{}".format(policy.name, moment)
    for index, action in enumerate(plan, start=1):
        if review_mod.pending_duplicates(existing, action.tool, action.args, source):
            continue
        try:
            entry = review_mod.propose(
                workspace, session_id, session_id, action.tool, action.args,
                source=source,
            )
        except review_mod.ReviewError as exc:
            message = "{}: {}".format(policy.name, exc)
            result.errors.append(message)
            emit("FAILED " + message)
            return result
        existing.append(entry)
        queued += 1
    runs.append(moment)
    runs = [value for value in runs if 0 <= moment - value < DAY_SECONDS]
    rules[policy.name] = {
        "last_run": moment,
        "session": session_id,
        "when": policy.when,
    }
    state["runs"] = runs
    try:
        _save_state(workspace, state)
    except OSError as exc:
        message = "{}: nie zapisano cooldownu: {}".format(policy.name, exc)
        result.errors.append(message)
        emit("FAILED " + message)
    append_log(workspace, moment, policy.name, "review: kolejka +{}".format(queued))
    emit(
        "REVIEW-QUEUE {} propozycji={} sesja={}".format(
            policy.name, queued, session_id
        )
    )
    return result


def _run_policies(
    workspace: Path,
    policies: list[Policy],
    moment: int,
    *,
    run: bool,
    provider: str,
    spawn: Callable[[Policy, str], object] | None,
    emit: Callable[[str], None],
    result: TickResult,
) -> TickResult:
    signal = signals(workspace, moment)
    state = load_state(workspace) if (Path(workspace) / STATE_FILE).is_file() else {}
    rules = state.setdefault("rules", {})
    raw_runs = state.get("runs", [])
    runs = (
        [
            value
            for value in raw_runs
            if isinstance(value, int)
            and not isinstance(value, bool)
            and 0 <= moment - value < DAY_SECONDS
        ]
        if isinstance(raw_runs, list)
        else []
    )
    # Budzet uwagi jest globalny, jak w Rust: najnizszy `max_per_day` wyznacza
    # limit odpalen w oknie 24 h. Brak pola = brak limitu.
    budget = min(
        (policy.max_per_day for policy in policies if policy.max_per_day > 0),
        default=0,
    )
    hour = time.localtime(moment).tm_hour

    for policy in policies:
        if not matches(policy, signal):
            continue
        if in_cooldown(state, policy, moment):
            result.suppressed.append((policy.name, "cooldown"))
            emit("SUPPRESS {} cooldown ({}h)".format(policy.name, policy.cooldown_hours))
            continue
        if policy.shadow_days > 0:
            try:
                created = policy.path.stat().st_mtime
            except OSError:
                created = 0
            if created > 0 and moment - created < policy.shadow_days * DAY_SECONDS:
                result.suppressed.append((policy.name, "shadow"))
                emit("SUPPRESS {} shadow ({}d od pliku)".format(policy.name, policy.shadow_days))
                if run:
                    append_log(workspace, moment, policy.name, "shadow", shadow=True)
                continue
        if policy.quiet_hours and in_quiet_hours(hour, *policy.quiet_hours):
            result.suppressed.append((policy.name, "cisza"))
            emit("SUPPRESS {} cisza {:02d}:00".format(policy.name, hour))
            if run:
                append_log(workspace, moment, policy.name, "cisza — wstrzymane")
            continue
        if budget > 0 and len(runs) >= budget:
            result.suppressed.append((policy.name, "budzet"))
            emit("SUPPRESS {} budzet {} odpalen/24h".format(policy.name, budget))
            if run:
                append_log(workspace, moment, policy.name, "budzet uwagi — wstrzymane")
            continue
        result.hits.append(policy)

    if not result.hits:
        if not result.suppressed:
            emit("tick: brak trafien")
        # Dry-run nie zostawia stanu; `--run` zostawia slad, ze sprawdzil.
        if run:
            append_log(workspace, moment, "-", "brak trafien")
        return result

    if not run:
        for policy in result.hits:
            emit(
                "HIT {} when={} action={!r}{}".format(
                    policy.name, policy.when, policy.action,
                    " review: do kolejki" if policy.review else "",
                )
            )
        return result

    for policy in result.hits:
        if policy.review:
            _queue_review(
                workspace, policy, moment, state, rules, runs, emit, result
            )
            continue
        # pid w sesji: dwa rownolegle ticki nie moga trafic w ten sam plik.
        session_id = "worker-{}-{}-{}".format(policy.name, moment, os.getpid())
        try:
            if spawn is None:
                process = spawn_worker(workspace, policy, session_id, provider)
                pid = getattr(process, "pid", None)
                # Spawn != start: natychmiastowy exit != 0 (np. zle action)
                # nie jest udanym uruchomieniem i nie zapisuje cooldownu.
                code = None
                try:
                    code = process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    code = None
                if code is not None and code != 0:
                    message = "{}: worker zakonczyl sie kodem {}".format(
                        policy.name, code
                    )
                    result.errors.append(message)
                    emit("FAILED " + message)
                    append_log(
                        workspace, moment, policy.name, "worker: blad exit {}".format(code)
                    )
                    continue
            else:
                pid = spawn(policy, session_id)
        except OSError as exc:
            message = "{}: blad spawnu: {}".format(policy.name, exc)
            result.errors.append(message)
            emit("FAILED " + message)
            append_log(workspace, moment, policy.name, "worker: blad {}".format(exc))
            # Bez wpisu cooldownu: nastepny tick moze sprobowac ponownie.
            continue
        result.fired.append((policy.name, session_id))
        runs.append(moment)
        runs = [value for value in runs if 0 <= moment - value < DAY_SECONDS]
        rules[policy.name] = {
            "last_run": moment,
            "session": session_id,
            "when": policy.when,
        }
        state["runs"] = runs
        try:
            _save_state(workspace, state)
        except OSError as exc:
            message = "{}: nie zapisano cooldownu: {}".format(policy.name, exc)
            result.errors.append(message)
            emit("FAILED " + message)
        append_log(workspace, moment, policy.name, "worker: start {}".format(session_id))
        emit(
            "FIRE {} sesja={} pid={} log={}".format(
                policy.name,
                session_id,
                pid if pid is not None else "-",
                WORKERS_DIR / (session_id + ".log"),
            )
        )

    return result


def tick(
    workspace: Path,
    *,
    now: int | None = None,
    run: bool = False,
    provider: str = "mock",
    spawn: Callable[[Policy, str], object] | None = None,
    out: Callable[[str], None] | None = None,
) -> TickResult:
    """Jeden przebieg. `run=False` to dry-run: tylko wydruk, zero zapisu.

    `spawn` jest wstrzykiwany w testach; domyslnie startuje prawdziwego
    workera. `spawn` zwraca cokolwiek (np. pid) albo rzuca `OSError`.
    """
    emit = out or (lambda line: print(line, flush=True))
    moment = int(time.time() if now is None else now)

    # Bez rekurencji: worker nie moze wywolac kolejnego ticka.
    if os.environ.get(WORKER_ENV) == "1":
        emit("tick: pominiety ({}=1, zero spawnow)".format(WORKER_ENV))
        return TickResult()

    if provider not in PROVIDERS:
        raise PolicyError(
            "provider {!r} nieznany (dozwolone: {})".format(
                provider, ", ".join(PROVIDERS)
            )
        )

    result = TickResult()
    policies = load_policies(workspace)
    if not policies:
        emit("tick: brak polityk — default-deny (zero akcji)")
        return result

    if not run:
        return _run_policies(
            workspace,
            policies,
            moment,
            run=False,
            provider=provider,
            spawn=spawn,
            emit=emit,
            result=result,
        )

    if not acquire_lock(workspace):
        emit("tick: locked (.agent/proactive.lock, zero spawnow)")
        return result
    try:
        return _run_policies(
            workspace,
            policies,
            moment,
            run=True,
            provider=provider,
            spawn=spawn,
            emit=emit,
            result=result,
        )
    finally:
        release_lock(workspace)
