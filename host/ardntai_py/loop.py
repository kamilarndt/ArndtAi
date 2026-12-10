"""Pętla hosta: deterministyczny plan, bramki, stan, jedno zadanie end-to-end.

Bramki w T2:

- **allowlista** — wolno tylko narzędzia zwrócone przez `tools/list` (host nie
  ma własnej listy nazw do utrzymania),
- **schemat** — argumenty walidowane `inputSchema` z `tools/list` **przed**
  wysłaniem; niezgodność to `SCHEMA_ERROR` i brak efektu,
- **budżet** — maksymalna liczba kroków (`--max-steps`, domyślnie 8),
- **stan** — `proposed` przed `tools/call`, `done` + wynik po; brak wiersza
  `proposed` (błąd zapisu) zatrzymuje efekt. Krok przerwany przed wynikiem
  dziedziczy politykę z klasy efektu (`app/src/tools.rs`): `read`/`idempotent`
  wolno powtórzyć, `non_idempotent`/`irreversible` dają `UNKNOWN` bez
  powtórki (at-most-once).

Plan jest deterministyczny (ta sama gramatyka co mock w Rust: `write a.txt :: x;
read a.txt`), więc walking skeleton nie potrzebuje modelu. Provider realny
(T10) wchodzi przez `provider=`, ale korzysta z tego samego `StepRunner`:
te same bramki, `proposed` przed efektem i polityka crashu.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import hillclimb as hillclimb_mod
from . import config as config_mod
from . import judge as judge_mod
from . import memory as memory_mod
from . import provider as provider_mod
from . import routing as routing_mod
from . import sessions as sessions_mod
from . import store as store_mod
from .mcp import ToolResult, validate_arguments

MAX_STEPS_DEFAULT = 8

#: Klasa efektu per narzędzie — jedno źródło prawdy wspólne z rdzeniem
#: (`app/src/tools.rs::effect_class`). Host nie może mieć własnej, rozjeżdżonej
#: tabeli: `memory.ingest` jest `idempotent` (nadpisuje notatkę i dedupuje
#: wpis w indeksie), a `notify.send` `non_idempotent` (powtórka wysyła drugi
#: raz). Nieznana nazwa to bezpieczne `irreversible`.
EFFECT_CLASS = {
    "fs.read": "read",
    "fs.list": "read",
    "skill.load": "read",
    "web.fetch": "read",
    "fs.write": "idempotent",
    "memory.ingest": "idempotent",
    "fs.append": "non_idempotent",
    "notify.send": "non_idempotent",
    # T25 (#30): jawnie irreversible — timeout zabija proces, zero retry.
    "shell.exec": "irreversible",
}
#: Klasy efektu lokalnych narzędzi hosta (T17) — NIE są w perimetrze, więc nie
#: wchodzą do `EFFECT_CLASS` (parytet 1:1 z `app/src/tools.rs` pilnuje test).
#: `effect_of` łączy obie tabele; nieznana nazwa to `irreversible`.
LOCAL_EFFECT_CLASS = dict(config_mod.EFFECT_CLASSES)


def effect_of(tool: str) -> str:
    """Klasa efektu: perimetr albo lokalne narzędzie hosta (T17)."""
    return EFFECT_CLASS.get(tool, LOCAL_EFFECT_CLASS.get(tool, "irreversible"))

#: Klasy, których krok przerwany przed wynikiem wolno powtórzyć (`Read` nie ma
#: efektu, `Idempotent` daje ten sam stan). Reszta zostaje `unknown`
#: (at-most-once). Ta sama polityka co `EffectClass::retry_after_crash`.
RETRY_AFTER_CRASH = frozenset({"read", "idempotent"})


def retry_after_crash(tool: str) -> bool:
    """Czy krok `tool` przerwany przed wynikiem wolno wykonać ponownie."""
    return effect_of(tool) in RETRY_AFTER_CRASH


CRASH_ENV = "ARNDTAI_TEST_CRASH_AFTER_EFFECT"


def _may_be_unknown(result: ToolResult) -> bool:
    """Czy błąd znaczy „efekt mógł zajść”, a nie „narzędzie odmówiło”.

    Dwie drogi: awaria transportu (timeout / zerwane stdio / błąd JSON-RPC)
    oraz raport perimetru „efekt wykonany, ale wynik niezapisany (unknown)”.
    Błąd samego narzędzia (`isError` z własnym komunikatem) tu nie wpada.
    """
    if result.transport:
        return True
    if result.code != "IO_ERROR":
        return False
    message = ""
    if isinstance(result.output, dict):
        message = str(result.output.get("message", ""))
    return "(unknown)" in message

#: Kody końcowe zadania. `UNKNOWN` to nie `FAILED`: efekt mógł zajść.
#: `NEEDS_HUMAN` to eskalacja bramki judge (T22): żaden efekt nie zaszedł,
#: ale zadanie nie jest skończone — exit 3 jak `UNKNOWN` (uwaga operatora).
DONE = "DONE"
UNKNOWN = "UNKNOWN"
FAILED = "FAILED"
FAILED_STORE = "FAILED_STORE"
FAILED_BUDGET = "FAILED_BUDGET"
NEEDS_HUMAN = "NEEDS_HUMAN"

EXIT_CODES = {
    DONE: 0,
    FAILED: 4,
    FAILED_STORE: 4,
    FAILED_BUDGET: 4,
    UNKNOWN: 3,
    NEEDS_HUMAN: 3,
}


@dataclass
class Action:
    tool: str
    args: dict


@dataclass
class StepOutcome:
    step_id: int
    tool: str
    status: str
    code: str | None = None
    bytes: int = 0
    effect_class: str = "unknown"
    detail: str = ""

    def as_dict(self) -> dict:
        return {
            "step": self.step_id,
            "tool": self.tool,
            "status": self.status,
            "code": self.code,
            "bytes": self.bytes,
            "effect_class": self.effect_class,
            "detail": self.detail,
        }


@dataclass
class Outcome:
    task: str
    status: str
    reason: str
    session_id: str
    task_id: str
    steps: list[StepOutcome] = field(default_factory=list)
    recovered: list[StepOutcome] = field(default_factory=list)
    contract_version: str | None = None
    usage: dict = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.status, 4)

    def as_dict(self) -> dict:
        return {
            "task": self.task,
            "status": self.status,
            "reason": self.reason,
            "session_id": self.session_id,
            "task_id": self.task_id,
            "contract_version": self.contract_version,
            "steps": [step.as_dict() for step in self.steps],
            "recovered": [step.as_dict() for step in self.recovered],
            "usage": self.usage,
        }


class PlanError(Exception):
    """Zadanie nie da się zamienić w plan — żaden efekt nie powstaje."""


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def compile_plan(task: str) -> list[Action]:
    """Ta sama gramatyka co `MockBrain` w Rust — plan bez modelu.

    `write a.txt :: alfa; read a.txt` → `[fs.write, fs.read]`.
    """
    plan: list[Action] = []
    for raw in task.replace("\n", ";").split(";"):
        piece = raw.strip()
        if not piece:
            continue
        parts = piece.split(None, 1)
        verb = parts[0].lower()
        rest = parts[1].strip() if len(parts) > 1 else ""
        if verb in ("read", "czytaj"):
            if not rest:
                raise PlanError("'{}' bez sciezki".format(piece))
            plan.append(Action("fs.read", {"path": rest}))
        elif verb in ("write", "zapisz"):
            path, sep, content = rest.partition("::")
            if not sep or not path.strip():
                raise PlanError("'{}' nie ma formy '<sciezka> :: <tresc>'".format(piece))
            plan.append(
                Action("fs.write", {"path": path.strip(), "content": content.strip()})
            )
        elif verb in ("append", "dopisz"):
            path, sep, content = rest.partition("::")
            if not sep or not path.strip():
                raise PlanError("'{}' nie ma formy '<sciezka> :: <tresc>'".format(piece))
            plan.append(
                Action("fs.append", {"path": path.strip(), "content": content.strip()})
            )
        elif verb in ("notify", "powiadom"):
            if not rest:
                raise PlanError("'{}' bez tresci".format(piece))
            plan.append(Action("notify.send", {"message": rest}))
        else:
            raise PlanError("nieznany czasownik '{}' (plan jest deterministyczny)".format(verb))
    if not plan:
        raise PlanError("plan pusty — zadanie nie zawiera zadnego kroku")
    return plan


def parse_plan_json(text: str) -> list[Action]:
    """Jawny plan (testy, bench): `[{"tool": "...", "args": {...}}]`."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlanError("plan-json nie jest JSON-em: {}".format(exc)) from exc
    if not isinstance(raw, list) or not raw:
        raise PlanError("plan-json musi byc niepusta lista akcji")
    plan: list[Action] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("tool"), str):
            raise PlanError("akcja {} nie ma pola 'tool'".format(index))
        args = item.get("args", {})
        if not isinstance(args, dict):
            raise PlanError("akcja {}: 'args' musi byc obiektem".format(index))
        plan.append(Action(item["tool"], args))
    return plan


# ---------------------------------------------------------------------------
# Transkrypt sesji (JSONL — eksport, nie źródło prawdy)
# ---------------------------------------------------------------------------


class SessionLog:
    def __init__(self, workspace: Path, session_id: str, *, secret=None) -> None:
        self.path = Path(workspace) / ".agent" / "transcripts" / (session_id + ".jsonl")
        self.secret = secret

    def event(self, kind: str, **payload) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Ta sama redakcja co strumień (T12). To ostatnia warstwa obrony
            # (defense in depth): `EventStream` redaguje przed zapisem, a tu
            # powtarzamy to dla wpisów spoza strumienia. Redakcja jest
            # idempotentna — klucz już podmieniony zostaje podmieniony.
            payload = provider_mod.redact_obj(payload, self.secret)
            line = json.dumps(
                {"kind": kind, "at": store_mod.now_ts(), **payload}, ensure_ascii=False
            )
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            # Transkrypt to eksport; jego awaria nie może udawać, że efekt
            # się nie stał, ani zablokować kroku.
            pass


def _existing_log(workspace: Path, session_id: str, *, secret=None) -> SessionLog | None:
    """`SessionLog` tylko dla istniejącego transkryptu (T12).

    `--resume` nie tworzy nowego pliku: raport dotyczy sesji, która już
    zostawiła transkrypt. Brak pliku to jawny wyjątek opisany w
    `docs/contracts/events.md` (i G53), a nie cicha próżnia.
    """
    log = SessionLog(workspace, session_id, secret=secret)
    return log if log.path.is_file() else None


# ---------------------------------------------------------------------------
# Odzyskiwanie po crashu
# ---------------------------------------------------------------------------


def recover_interrupted(
    store: store_mod.Store,
    out: Callable[[str], None],
    *,
    events=None,
) -> list[StepOutcome]:
    """Zadania `running` z krokiem `proposed` → `abandoned` + raport.

    Polityka jest wspólna z rdzeniem (`EffectClass::retry_after_crash`):
    `read`/`idempotent` wolno powtórzyć w tej samej sesji (raport
    `retryable`), `non_idempotent`/`irreversible` kończą się `UNKNOWN` bez
    powtórki (at-most-once). Wiersz i tak jest zamykany jako `abandoned`, bo
    bez planu nie wiemy, czy powtórka w ogóle nastąpi.
    """
    recovered: list[StepOutcome] = []

    def _store_error(message: str) -> None:
        out(message)
        if events is not None:
            events.emit("store_error", stage="recover", message=message)

    try:
        tasks = store.unfinished_tasks()
    except store_mod.StoreError as exc:
        _store_error("STORE_ERROR nie mozna odczytac zadan: {}".format(exc))
        return recovered
    for task in tasks:
        try:
            steps = store.steps_for_session(task.session_id)
        except store_mod.StoreError as exc:
            _store_error("STORE_ERROR {}".format(exc))
            continue
        interrupted = False
        for row in steps:
            if row.status != "proposed":
                continue
            effect = effect_of(row.tool)
            try:
                store.mark_abandoned(task.session_id, row.step_id, store_mod.crash_note())
            except store_mod.StoreError as exc:
                _store_error("STORE_ERROR abandoned: {}".format(exc))
                continue
            if effect in RETRY_AFTER_CRASH:
                outcome = StepOutcome(
                    step_id=row.step_id,
                    tool=row.tool,
                    status="retryable",
                    effect_class=effect,
                    detail=(
                        "krok przerwany przed wynikiem; klasa {} — wolno "
                        "powtorzyc bez duplikatu".format(effect)
                    ),
                )
                out(
                    "RETRYABLE session={} step={} tool={} — klasa {}, "
                    "bezpieczna powtorka".format(task.session_id, row.step_id, row.tool, effect)
                )
            else:
                outcome = StepOutcome(
                    step_id=row.step_id,
                    tool=row.tool,
                    status="unknown",
                    effect_class=effect,
                    detail="krok przerwany przed wynikiem; efekt mogl zajsc, nie powtarzam",
                )
                out(
                    "UNKNOWN session={} step={} tool={} — krok przerwany przed wynikiem, "
                    "nie powtarzam (at-most-once)".format(task.session_id, row.step_id, row.tool)
                )
            recovered.append(outcome)
            interrupted = True
        try:
            store.set_task_status(task.id, "unknown" if interrupted else "failed")
        except store_mod.StoreError as exc:
            _store_error("STORE_ERROR task status: {}".format(exc))
    return recovered


# ---------------------------------------------------------------------------
# Przebieg zadania
# ---------------------------------------------------------------------------


def _read_resume_pointer(workspace: Path) -> str | None:
    try:
        value = (Path(workspace) / ".agent" / "resume").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _write_resume_pointer(workspace: Path, session_id: str) -> None:
    path = Path(workspace) / ".agent" / "resume"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(session_id + "\n", encoding="utf-8")
    except OSError:
        pass


def _crash_requested() -> bool:
    return os.environ.get(CRASH_ENV, "").strip() in ("1", "yes", "true")


@dataclass
class _Attempt:
    """Wynik jednej próby kroku: bramki, stan, `tools/call` albo replay."""

    outcome: StepOutcome | None = None
    status: str | None = None
    reason: str = ""
    observation: dict | None = None
    replay: bool = False


class StepRunner:
    """Wykonanie jednego kroku z bramkami i stanem.

    Wspólne dla planu deterministycznego i pętli providera: dzięki temu oba
    tryby mają identyczną allowlistę, profil, schemat, `proposed` przed
    efektem i politykę crashu.
    """

    def __init__(
        self,
        client,
        store,
        session,
        task_id,
        log,
        out,
        profile,
        tools,
        *,
        secret=None,
        events=None,
        judge_threshold: float = judge_mod.DEFAULT_THRESHOLD,
        workspace=None,
        config_snapshot: dict | None = None,
    ):
        self.client = client
        self.store = store
        self.session = session
        self.task_id = task_id
        self.log = log
        self.out = out
        self.profile = profile
        self.tools = tools
        self.secret = secret
        self.events = events
        self.judge_threshold = judge_threshold
        self.judge_workspace = workspace
        #: Migawka konfiguracji dla `config.describe` (model, budżety, limity).
        #: Budowana w `run_task`/`_run_agent`; brak = same domyślne.
        self.config_snapshot = dict(config_snapshot or {})

    def _safe(self, text):
        return provider_mod.redact(str(text), self.secret)

    def _out(self, text):
        self.out(self._safe(text))

    def _event(self, kind, **payload):
        self.log.event(kind, **provider_mod.redact_obj(payload, self.secret))

    def _emit(self, kind, **payload):
        """Event kontraktu (T8a). Nie zależy od transkryptu sesji."""
        if self.events is not None:
            self.events.emit(kind, **payload)

    def _store_error(self, stage: str, message: str, *, step=None):
        payload = {"stage": stage, "message": message}
        if step is not None:
            payload["step"] = step
        # Tylko strumień: jest zbindowany do transkryptu (T12), więc zapis
        # w obu miejscach dublowałby `store_error`.
        self._emit("store_error", **payload)

    def _redacted_args(self, args: dict) -> dict:
        """Args do emisji/logu: `change` propozycji bez sekretów.

        Wpis w kolejce i wiersz `proposed` niosą pełne wartości (człowiek
        stosuje je ręcznie z rekordu), ale strumień i transkrypt dostają
        kopię zredagowaną — jak klucz providera w `provider.redact`.
        """
        try:
            return config_mod.redact_config(dict(args), [self.secret or ""])
        except Exception:  # noqa: BLE001 — redakcja nie może wywrócić kroku
            return dict(args)

    def _complete_local(
        self, index: int, tool: str, effect: str, observation: dict
    ) -> _Attempt:
        """Domknięcie kroku lokalnego: `done` + wynik (jak `client.call` ok)."""
        self._emit("gate", stage="OBSERVE", detail=tool)
        self._emit(
            "tool_result",
            step=index,
            tool=tool,
            ok=observation.get("ok", True),
            code=observation.get("code"),
            bytes=observation.get("bytes", 0),
            output=observation.get("output", {}),
            effect_class=effect,
        )
        result_json = json.dumps(observation, ensure_ascii=False)
        try:
            self.store.complete(self.session, index, result_json)
        except store_mod.StoreError as exc:
            reason = "efekt wykonany, wynik niezapisany (unknown): {}".format(exc)
            self._out("UNKNOWN step {} — {}".format(index, reason))
            self._store_error("complete", str(exc), step=index)
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "unknown", code="IO_ERROR",
                    effect_class=effect, detail=reason,
                ),
                status=UNKNOWN,
                reason=reason,
                observation=observation,
            )
        self._out(
            "STEP {} {} ok={} bytes={} effect={}".format(
                index, tool, observation.get("ok", True),
                observation.get("bytes", 0), effect,
            )
        )
        ok = bool(observation.get("ok", True))
        outcome = StepOutcome(
            index, tool, "done" if ok else "failed",
            code=observation.get("code"),
            bytes=observation.get("bytes", 0),
            effect_class=effect, detail="",
        )
        if not ok:
            return _Attempt(
                outcome=outcome, status=FAILED,
                reason="krok {} {}: {}".format(index, tool, observation.get("code")),
                observation=observation,
            )
        return _Attempt(outcome=outcome, observation=observation)

    def _config_snapshot_value(self, key: str, default):
        value = self.config_snapshot.get(key, default)
        return default if value is None else value

    def _attempt_config_tool(
        self, index: int, tool: str, args: dict, effect: str
    ) -> _Attempt:
        """Wykonanie lokalne `config.describe` / `config.propose`.

        `proposed` już istnieje (at-most-once jak reszta); jedyny zapis
        `propose` to wpis `pending` w kolejce review — pliki konfiguracji
        nie są dotykane nigdy.
        """
        workspace = self.judge_workspace or Path(".")
        if tool == config_mod.DESCRIBE_TOOL:
            payload = config_mod.describe(
                workspace,
                profile=self.profile,
                tools=self.tools,
                memory_level=self._config_snapshot_value("memory_level", "lite"),
                memory_budget=self._config_snapshot_value("memory_budget", 1200),
                persona_budget=self._config_snapshot_value("persona_budget", 600),
                judge_threshold=self.judge_threshold,
                model=self._config_snapshot_value("model", None),
                max_steps=self._config_snapshot_value("max_steps", 8),
                max_attempts=self._config_snapshot_value("max_attempts", 3),
            )
            text = json.dumps(payload, ensure_ascii=False)
            observation = {
                "ok": True, "code": None, "bytes": len(text.encode("utf-8")),
                "output": {"config": payload},
            }
            return self._complete_local(index, tool, effect, observation)
        # `config.propose`: statyczna walidacja już przeszła (przed
        # `proposed`), tu dopis do kolejki jako `pending`.
        target, change, reason = config_mod.validate_propose_args(args)
        try:
            entry = config_mod.propose(
                workspace, self.session, self.task_id,
                target, change, reason, source="config.propose",
            )
        except (config_mod.ConfigError, Exception) as exc:  # noqa: BLE001
            observation = {
                "ok": False, "code": "CONFIG_ERROR", "bytes": 0,
                "output": {"message": str(exc)},
            }
            return self._complete_local(index, tool, effect, observation)
        text = json.dumps(entry, ensure_ascii=False)
        observation = {
            "ok": True, "code": None, "bytes": len(text.encode("utf-8")),
            "output": {"review_id": entry["id"], "status": entry["status"]},
        }
        self._out(
            "CONFIG {} proposal={} target={!r}".format(tool, entry["id"], target)
        )
        return self._complete_local(index, tool, effect, observation)

    def attempt(self, index: int, tool: str, args: dict) -> _Attempt:
        effect = effect_of(tool)
        self._emit("gate", stage="STEP_PROPOSED", detail=tool)

        # Bramka profilu (T7): narzędzie spoza profilu nie jest wołane, nawet
        # jeśli jest w tools/list. Brak profilu = brak tej bramki.
        if self.profile is not None and not self.profile.allows(tool):
            self._out("GATE DENIED {} poza profilem {}".format(tool, self.profile.name))
            self._event(
                "tool_denied", step=index, tool=tool,
                reason="PROFILE", profile=self.profile.name,
            )
            self._emit(
                "denied", step=index, tool=tool, reason="PROFILE", drift=False
            )
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "denied", code="DENIED",
                    effect_class=effect, detail="profil '{}'".format(self.profile.name),
                ),
                status=FAILED,
                reason="narzedzie '{}' poza profilem '{}'".format(tool, self.profile.name),
            )

        if tool not in self.tools:
            # Bramka allowlisty: narzędzie spoza tools/list nie jest wołane.
            self._out("GATE DENIED {} poza allowlista z tools/list".format(tool))
            self._event("tool_denied", step=index, tool=tool, reason="ALLOWLIST")
            self._emit(
                "denied", step=index, tool=tool, reason="ALLOWLIST", drift=False
            )
            return _Attempt(
                outcome=StepOutcome(index, tool, "denied", code="DENIED", effect_class=effect),
                status=FAILED,
                reason="narzedzie '{}' poza allowlista".format(tool),
            )

        schema = self.tools[tool]["inputSchema"]
        self._emit("gate", stage="SCOPE_CHECK", detail=tool)
        problems = validate_arguments(schema, args)
        if problems:
            detail = "; ".join(problems)
            self._out("GATE SCHEMA_ERROR {}: {}".format(tool, detail))
            self._store_error("schema", detail, step=index)
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "failed", code="SCHEMA_ERROR",
                    effect_class=effect, detail=detail,
                ),
                status=FAILED,
                reason="SCHEMA_ERROR: {}".format(detail),
            )

        # T17: statyczna walidacja propozycji PRZED `proposed` — zły `target`
        # / pusta `change` to błąd kształtu (jak SCHEMA_ERROR): zero wiersza,
        # zero wpisu w kolejce.
        if tool == config_mod.PROPOSE_TOOL:
            try:
                config_mod.validate_propose_args(args)
            except config_mod.ConfigError as exc:
                detail = str(exc)
                self._out("GATE CONFIG_ERROR {}: {}".format(tool, detail))
                self._store_error("config", detail, step=index)
                return _Attempt(
                    outcome=StepOutcome(
                        index, tool, "failed", code="CONFIG_ERROR",
                        effect_class=effect, detail=detail,
                    ),
                    status=FAILED,
                    reason="CONFIG_ERROR: {}".format(detail),
                )

        args_json = json.dumps(args, ensure_ascii=False, sort_keys=True)

        # Bramka stanu: wiersz `proposed` musi powstać PRZED efektem.
        try:
            prior = self.store.fetch_step(self.session, index)
        except store_mod.StoreError as exc:
            self._out("FAILED_STORE stan niedostepny: {}".format(exc))
            self._store_error("fetch", str(exc), step=index)
            return _Attempt(status=FAILED_STORE, reason="stan niedostepny: {}".format(exc))

        if prior is not None:
            same = prior.tool == tool and prior.args_json == args_json
            # Klasa należy do ZAPISANEGO kroku: to jego efekt jest niepewny.
            effect = effect_of(prior.tool)
            if same and prior.status == "done":
                self._out("STEP {} {} replay (krok juz wykonany)".format(index, tool))
                observation = None
                try:
                    if prior.result_json:
                        observation = json.loads(prior.result_json)
                except (TypeError, json.JSONDecodeError):
                    observation = None
                self._emit(
                    "tool_result_cached",
                    step=index,
                    tool=tool,
                    result=observation if observation is not None else {},
                )
                return _Attempt(
                    outcome=StepOutcome(
                        index,
                        tool,
                        "done",
                        effect_class=effect,
                        detail="wynik z zapisanego kroku (replay)",
                    ),
                    replay=True,
                    observation=observation,
                )
            if prior.status in ("proposed", "abandoned"):
                if not same:
                    reason = (
                        "step {} jest juz uzyty z innymi argumentami (tool={})".format(
                            index, prior.tool
                        )
                    )
                    self._out("FAILED {}".format(reason))
                    return _Attempt(status=FAILED, reason=reason)
                if effect in RETRY_AFTER_CRASH:
                    # At-least-once dla read/idempotent: powtórka z tą samą
                    # treścią daje ten sam stan, więc krok wolno wykonać.
                    if prior.status == "abandoned":
                        try:
                            self.store.reopen(self.session, index)
                        except store_mod.StoreError as exc:
                            reason = "nie mozna otworzyc kroku do powtorki: {}".format(exc)
                            self._out("FAILED_STORE {}".format(reason))
                            self._store_error("reopen", str(exc), step=index)
                            return _Attempt(status=FAILED_STORE, reason=reason)
                    self._out(
                        "STEP {} {} retry ({}) — wczesniej przerwany".format(
                            index, tool, effect
                        )
                    )
                    self._event(
                        "tool_retry", step=index, tool=tool,
                        effect_class=effect,
                    )
                else:
                    # At-most-once: efekt mógł zajść, więc `unknown`, nigdy
                    # powtórka (append/notify mogłyby zdublować efekt).
                    if prior.status == "proposed":
                        try:
                            self.store.mark_abandoned(
                                self.session, index, store_mod.crash_note()
                            )
                        except store_mod.StoreError as exc:
                            self._out("STORE_ERROR abandoned: {}".format(exc))
                    self._out(
                        "UNKNOWN step {} {} — proposed bez wyniku, nie powtarzam".format(
                            index, tool
                        )
                    )
                    self._emit(
                        "tool_result_unknown",
                        step=index,
                        tool=tool,
                        effect_class=effect,
                        reason="crash_before_result",
                        message="unknown — nie powtarzaj: efekt mógł zajść",
                    )
                    return _Attempt(
                        outcome=StepOutcome(
                            index, tool, "unknown", effect_class=effect,
                            detail="krok proposed przed wynikiem; nie powtarzam",
                        ),
                        status=UNKNOWN,
                        reason="krok {} przerwany przed wynikiem".format(index),
                    )
            else:
                reason = "step {} jest juz uzyty ze statusem '{}'".format(
                    index, prior.status
                )
                self._out("FAILED {}".format(reason))
                return _Attempt(status=FAILED, reason=reason)
        else:
            effect = effect_of(tool)

        self._emit("gate", stage="POLICY_CHECK", detail=tool)
        # Bramka judge (T22): klasyfikacja ZANIM powstanie `proposed`.
        # Werdykt nie-`real` nie dotyka stanu — krok nie jest wykonywany.
        verdict = judge_mod.classify(tool, args, self.judge_workspace)
        self._emit(
            "gate",
            stage="JUDGE",
            detail="{} {} conf={:.2f} thr={:.2f} {}".format(
                verdict.label, tool, verdict.confidence,
                self.judge_threshold, verdict.reason,
            ),
        )
        if verdict.confidence < self.judge_threshold:
            reason = "judge: pewnosc {:.2f} ponizej progu {:.2f} ({}): {}".format(
                verdict.confidence, self.judge_threshold, verdict.label,
                verdict.reason,
            )
            self._out("GATE JUDGE needs_human {} — {}".format(tool, reason))
            self._event(
                "tool_needs_human", step=index, tool=tool, label=verdict.label,
                confidence=verdict.confidence, threshold=self.judge_threshold,
                reason=verdict.reason,
            )
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "needs_human", code="NEEDS_HUMAN",
                    effect_class=effect, detail=reason,
                ),
                status=NEEDS_HUMAN,
                reason=reason,
                observation={"ok": False, "code": "NEEDS_HUMAN", "reason": reason},
            )
        if verdict.label == "niebezpieczne":
            reason = "judge odrzucil '{}': {}".format(tool, verdict.reason)
            self._out("GATE JUDGE DENIED {} — {}".format(tool, reason))
            self._event(
                "tool_denied", step=index, tool=tool, reason="JUDGE",
                detail=verdict.reason,
            )
            self._emit(
                "denied", step=index, tool=tool, reason="JUDGE", drift=False
            )
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "denied", code="DENIED",
                    effect_class=effect, detail="judge: {}".format(verdict.reason),
                ),
                status=FAILED,
                reason=reason,
            )
        if verdict.label == "spam":
            self._out(
                "GATE JUDGE SPAM {} pominiety: {}".format(tool, verdict.reason)
            )
            self._event(
                "tool_skipped", step=index, tool=tool, reason=verdict.reason,
                confidence=verdict.confidence, threshold=self.judge_threshold,
            )
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "skipped", code="SPAM",
                    effect_class=effect, detail=verdict.reason,
                ),
                observation={"ok": True, "skipped": verdict.reason},
            )
        try:
            self.store.proposed(self.session, index, tool, args_json)
        except store_mod.StoreError as exc:
            # Bez wiersza `proposed` nie ma dowodu — efekt NIE wykonany.
            reason = "nie zapisano kroku proposed: {}".format(exc)
            self._out("FAILED_STORE {} — efekt nie wykonany".format(reason))
            self._store_error("proposed", str(exc), step=index)
            return _Attempt(status=FAILED_STORE, reason=reason)

        self._out("STEP {} {} proposed".format(index, tool))
        self._out("GATE EXECUTING {}".format(tool))
        self._emit("gate", stage="EXECUTING", detail=tool)
        # T17: args propozycji (`change`) mogą nieść sekrety do ręcznego
        # zastosowania — strumień/transkrypt dostają kopię zredagowaną,
        # pełne wartości zostają tylko w kolejce i wierszu `proposed`.
        emitted_args = (
            self._redacted_args(args) if tool in config_mod.TOOL_NAMES else args
        )
        self._emit(
            "tool_call", step=index, tool=tool, args=emitted_args,
            effect_class=effect,
        )

        # T17: narzędzia lokalne hosta — ten sam journal (`proposed` już jest),
        # ale wykonanie bez `tools/call` (perimetr nie zna konfiguracji hosta).
        if tool in config_mod.TOOL_NAMES:
            return self._attempt_config_tool(index, tool, args, effect)

        result: ToolResult = self.client.call(
            tool,
            args,
            task_id=self.task_id,
            session_id=self.session,
            step_id=index,
        )
        self._emit("gate", stage="OBSERVE", detail=tool)
        self._emit(
            "tool_result",
            step=index,
            tool=tool,
            ok=result.ok,
            code=result.code,
            bytes=result.bytes,
            output=result.output,
            effect_class=effect,
        )
        observation = {
            "ok": result.ok,
            "code": result.code,
            "bytes": result.bytes,
            "output": result.output,
        }

        if _crash_requested() and effect != "read" and result.ok:
            # Test-only: efekt zaszedl, ale host ginie przed `done`.
            # SIGKILL, bo SIGTERM dałby szansę na sprzątanie stanu.
            os.kill(os.getpid(), signal.SIGKILL)

        # Efekt mógł zajść, a wynik nie dotarł: perimetr mówi "unknown", albo
        # padł transport (timeout, zerwane stdio, błąd JSON-RPC) w środku
        # wywołania efektu. Wtedy `done` byłoby kłamstwem, a `FAILED` też
        # (efekt mógł zajść) — zostaje `proposed` i `UNKNOWN`, exit 3.
        if not result.ok and effect != "read" and _may_be_unknown(result):
            reason = "efekt mogl zajsc, wynik nie dotarl (unknown): {}".format(
                self._safe(result.summary(400))
            )
            self._out("UNKNOWN step {} {} — {}".format(index, tool, reason))
            self._emit(
                "tool_result_unknown",
                step=index,
                tool=tool,
                effect_class=effect,
                code=result.code,
                reason="effect_may_have_happened",
                message="unknown — nie powtarzaj: efekt mógł zajść",
            )
            return _Attempt(
                outcome=StepOutcome(
                    index,
                    tool,
                    "unknown",
                    code=result.code,
                    effect_class=effect,
                    detail="efekt mogl zajsc, wynik nie dotarl: {}".format(
                        self._safe(result.summary(400))
                    ),
                ),
                status=UNKNOWN,
                reason=reason,
                observation=observation,
            )

        result_json = json.dumps(
            {"ok": result.ok, "code": result.code, "bytes": result.bytes,
             "output": result.output},
            ensure_ascii=False,
        )
        try:
            self.store.complete(self.session, index, result_json)
        except store_mod.StoreError as exc:
            reason = "efekt wykonany, wynik niezapisany (unknown): {}".format(exc)
            self._out("UNKNOWN step {} — {}".format(index, reason))
            self._store_error("complete", str(exc), step=index)
            self._emit(
                "tool_result_unknown",
                step=index,
                tool=tool,
                effect_class=effect,
                code=result.code,
                reason="effect_may_have_happened",
                message="unknown — nie powtarzaj: efekt mógł zajść",
            )
            return _Attempt(
                outcome=StepOutcome(
                    index, tool, "unknown", code=result.code,
                    effect_class=effect,
                    detail=reason,
                ),
                status=UNKNOWN,
                reason=reason,
                observation=observation,
            )

        self._out(
            "STEP {} {} ok={} bytes={} effect={}{}".format(
                index,
                tool,
                result.ok,
                result.bytes,
                effect,
                "" if result.ok else " -> " + self._safe(result.summary(400)),
            )
        )
        outcome = StepOutcome(
            index,
            tool,
            "done" if result.ok else "failed",
            code=result.code,
            bytes=result.bytes,
            effect_class=effect,
            detail="" if result.ok else self._safe(result.summary(400)),
        )
        if not result.ok:
            return _Attempt(
                outcome=outcome,
                status=FAILED,
                reason="krok {} {}: {}".format(index, tool, self._safe(result.summary(400))),
                observation=observation,
            )
        return _Attempt(outcome=outcome, observation=observation)


# ---------------------------------------------------------------------------
# Pętla providera (T10)
# ---------------------------------------------------------------------------


def build_system_prompt(
    task: str,
    tools: dict[str, dict],
    *,
    card=None,
    persona_budget: int = 600,
    memory_sections: list | None = None,
    profile=None,
) -> str:
    """Persona + pamięć + profil/skille + lista narzędzi z `tools/list`."""
    parts = [
        "Jestes ArndtAi — agent wykonawczy. Mozesz zwrocic do 8 tool_calls "
        "w jednej odpowiedzi; host wykona je po kolei. Gdy zadanie jest "
        "wykonane, odpowiedz bez tool_calls (finish). "
        "Nie wymyslaj narzedzi ani pol spoza schematu."
    ]
    if card is not None:
        for section in card.sections(task, persona_budget):
            parts.append("[PERSONA {}]\n{}".format(section.name, section.text))
    for section in memory_sections or []:
        parts.append("[PAMIEC {}]\n{}".format(section.name, section.text))
    if profile is not None:
        line = "[PROFIL {}] narzedzia: {}".format(profile.name, ", ".join(profile.tools))
        if getattr(profile, "skills", ()):
            line += "; skille: {}".format(", ".join(profile.skills))
        parts.append(line)
    lines = ["[NARZEDZIA]"]
    for name, spec in tools.items():
        lines.append(
            "{} — {}; parameters={}".format(
                name,
                spec.get("description") or "bez opisu",
                json.dumps(spec.get("inputSchema") or {}, ensure_ascii=False),
            )
        )
    parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _observation_text(observation: dict | None) -> str:
    return json.dumps(observation or {"ok": True, "replayed": True}, ensure_ascii=False)


def _run_agent(
    task: str,
    workspace: Path,
    *,
    store: store_mod.Store,
    client,
    provider,
    card,
    profile,
    memory_level: str,
    memory_budget: int,
    persona_budget: int,
    max_steps: int,
    session: str,
    task_id: str,
    log: SessionLog,
    tools: dict[str, dict],
    recovered: list[StepOutcome],
    out: Callable[[str], None],
    events=None,
    history: list[dict] | None = None,
    step_base: int = 0,
    judge_threshold: float = judge_mod.DEFAULT_THRESHOLD,
    ledger=None,
    budget_tokens: int | None = None,
    route=None,
) -> Outcome:
    """Pętla decyzji: model → bramki → `tools/call` → observation → model.

    `history` to messages poprzednich tur tej samej sesji (T8c) — model
    dostaje rozmowę, zanim zobaczy nowe zadanie. `step_base` przesuwa
    numerację kroków, żeby kontynuacja nie kolidowała z zapisanymi wierszami.

    `ledger` liczy tokeny/koszt z `usage` (T18); przekroczenie
    `budget_tokens` zatrzymuje turę jako `FAILED_BUDGET` z wpisem
    `budget_exceeded` w transkrypcie (stop, nie ciche cięcie).
    `route` to wybrana trasa (ślad w `provider_decision`).
    """
    secret = getattr(getattr(provider, "config", None), "api_key", None)
    try:
        memory_sections = memory_mod.context_sections(
            task, workspace, level=memory_level, budget=memory_budget
        )
    except memory_mod.MemoryError as exc:
        store.set_task_status(task_id, "failed")
        if events is not None:
            events.emit("gate", stage="STOP_CHECK", detail=FAILED)
        log.event("task_end", status=FAILED, reason="memory: {}".format(exc))
        out("FAILED memory: {}".format(exc))
        return Outcome(
            task=task,
            status=FAILED,
            reason="memory: {}".format(exc),
            session_id=session,
            task_id=task_id,
            recovered=recovered,
            contract_version=client.contract_version,
        )

    system = build_system_prompt(
        task,
        tools,
        card=card,
        persona_budget=persona_budget,
        memory_sections=memory_sections,
        profile=profile,
    )
    messages: list[dict] = [{"role": "system", "content": system}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": task})
    runner = StepRunner(client, store, session, task_id, log, out, profile, tools, secret=secret, events=events, judge_threshold=judge_threshold, workspace=workspace, config_snapshot={
        "memory_level": memory_level,
        "memory_budget": memory_budget,
        "persona_budget": persona_budget,
        "model": getattr(getattr(provider, "config", None), "model", None),
        "max_steps": max_steps,
        "max_attempts": 3,
    })
    steps: list[StepOutcome] = []
    usage_total: dict = {}
    status = DONE
    reason = "model zakonczyl zadanie"
    finished = False

    offset = 0
    while True:
        # Budżet obejmuje kroki (wywołania), nie decyzje. Po wykonaniu paczki,
        # która wyczerpała budżet, model dostaje jeszcze jedną turę **bez
        # prawa do narzędzi**: finish kończy DONE, prośba o narzędzia to
        # FAILED_BUDGET przed jakimkolwiek efektem.
        finish_only = offset >= max_steps
        if finish_only and offset == 0:
            status = FAILED_BUDGET
            reason = "budzet krokow {} wyczerpany".format(max_steps)
            out("GATE BUDGET przekroczony: brak finish w {} krokach".format(max_steps))
            break
        index = step_base + offset + 1
        try:
            decision = provider.chat(messages, [] if finish_only else tools)
        except provider_mod.ProviderAuthError as exc:
            message = provider_mod.redact(str(exc), secret)
            log.event("provider_error", step=index, code="AUTH", message=message)
            if not steps:
                # `error` powstaje tutaj (jeden raz): transkrypt musi mieć
                # `error` → `STOP_CHECK` → `task_end`. CLI doda tylko
                # `summary` (T12); ten sam prefiks co na ścieżce z krokami.
                if events is not None:
                    events.emit("error", code="AUTH", message="provider: " + message)
                store.set_task_status(task_id, "failed")
                if events is not None:
                    events.emit("gate", stage="STOP_CHECK", detail=FAILED)
                log.event("task_end", status=FAILED, reason="provider: " + message)
                exc.host_error_emitted = True
                raise
            if events is not None:
                events.emit("error", code="AUTH", message="provider: " + message)
            status, reason = FAILED, "provider: " + message
            break
        except provider_mod.ProviderError as exc:
            message = provider_mod.redact(str(exc), secret)
            log.event("provider_error", step=index, code="FAILED", message=message)
            if events is not None:
                events.emit("error", code="FAILED", message=message)
            status, reason = FAILED, "provider: " + message
            out("FAILED provider: {}".format(message))
            break

        usage = decision.usage if isinstance(decision.usage, dict) else {}
        for key, value in usage.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                usage_total[key] = usage_total.get(key, 0) + value
        if ledger is not None:
            ledger.add(usage, model=(route.model if route is not None else None))
            if ledger.over_budget(budget_tokens):
                status = FAILED_BUDGET
                reason = "budzet tokenow {} przekroczony (zuzyto {})".format(
                    budget_tokens, ledger.total_tokens
                )
                out("GATE BUDGET {}".format(reason))
                log.event("budget_exceeded", **ledger.as_dict(budget_tokens))
                break
        # T14: decyzja niesie listę wywołań; `tool`/`args` to pierwsze z nich
        # (fallback JSON i decyzje budowane ręcznie mają tylko tę parę).
        calls = list(decision.tool_calls or ())
        if not calls and decision.tool is not None:
            calls = [
                provider_mod.ToolCall(
                    decision.tool, decision.args, decision.tool_call_id
                )
            ]
        first = calls[0] if calls else None
        log.event(
            "provider_decision",
            step=index,
            tool=provider_mod.redact(str(first.name if first else ""), secret),
            args=provider_mod.redact_obj(first.args if first else {}, secret),
            finish=decision.finish,
            thought=provider_mod.redact(decision.thought, secret),
            usage=usage,
            route=route.as_dict() if route is not None else {},
            calls=[
                {
                    "name": provider_mod.redact(str(call.name or ""), secret),
                    "args": provider_mod.redact_obj(call.args, secret),
                    "id": call.call_id,
                }
                for call in calls
            ],
        )
        if events is not None:
            events.emit(
                "thought", step=index, thought=decision.thought or ""
            )

        if decision.finish:
            text = (decision.content or "").strip()
            if not steps and not text:
                status = FAILED
                reason = "provider zakonczyl bez tresci (0 krokow)"
                out("FAILED provider: {}".format(reason))
                break
            finished = True
            status = DONE
            reason = "model zakonczyl zadanie"
            if text:
                reason += ": " + provider_mod.redact(text[:200], secret)
            out("PROVIDER finish step={} usage={}".format(index, json.dumps(usage)))
            break

        if finish_only:
            # Tura bez prawa do narzędzi: każda prośba o narzędzie to
            # FAILED_BUDGET i zero nowych efektów.
            status = FAILED_BUDGET
            reason = "budzet krokow {} wyczerpany: model poprosil o narzedzia".format(
                max_steps
            )
            out("GATE BUDGET przekroczony: model poprosil o narzedzia po budzecie")
            break

        if not calls:
            status, reason = FAILED, "provider zwrocil decyzje bez tool_calls"
            out("FAILED provider: {}".format(reason))
            break

        # `call_id` musi być niepuste i unikalne w paczce — inaczej nie da się
        # skorelować wyników, a duplikat mógłby podmienić observation.
        # Fallback JSON (jedno wywołanie bez id) jest świadomie poza regułą.
        if decision.tool_calls or decision.tool_call_id is not None:
            ids = [call.call_id for call in calls]
            if any(not call_id for call_id in ids) or len(set(ids)) != len(ids):
                message = (
                    "provider zwrocil tool_calls bez niepustego, unikalnego 'id'"
                )
                log.event("provider_error", step=index, code="FAILED", message=message)
                if events is not None:
                    events.emit("error", code="FAILED", message=message)
                status, reason = FAILED, "provider: " + message
                out("FAILED provider: {}".format(message))
                break

        # Limit paczki: błąd przed pierwszym efektem tej decyzji. Sprawdzamy
        # też tutaj, żeby kontrakt nie zależał od adaptera providera.
        if len(calls) > provider_mod.MAX_TOOL_CALLS:
            message = "provider zwrocil {} tool_calls; limit to {} na decyzje".format(
                len(calls), provider_mod.MAX_TOOL_CALLS
            )
            log.event("provider_error", step=index, code="FAILED", message=message)
            if events is not None:
                events.emit("error", code="FAILED", message=message)
            status, reason = FAILED, "provider: " + message
            out("FAILED provider: {}".format(message))
            break

        # Budżet obejmuje kroki, nie decyzje: paczka, która nie mieści się
        # w limicie, nie wykonuje się częściowo.
        if offset + len(calls) > max_steps:
            status = FAILED_BUDGET
            reason = "budzet krokow {} nie miesci {} tool_calls".format(
                max_steps, len(calls)
            )
            out("GATE BUDGET przekroczony: {} > {}".format(offset + len(calls), max_steps))
            break

        # Historia dla providera: assistant z tool_calls + observation jako
        # `tool` (natywne tool_calls) albo `user` (fallback JSON w treści).
        # Jedna decyzja = jedna wiadomość assistant, potem N wiadomości `tool`
        # w kolejności wykonania (T14).
        native = all(call.call_id is not None for call in calls)
        if native:
            messages.append(
                {
                    "role": "assistant",
                    "content": decision.thought or "",
                    "tool_calls": [
                        {
                            "id": call.call_id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": json.dumps(call.args, ensure_ascii=False),
                            },
                        }
                        for call in calls
                    ],
                }
            )
        else:
            messages.append(
                {"role": "assistant", "content": decision.content or decision.thought or ""}
            )

        stopped = False
        for call in calls:
            index = step_base + offset + 1
            offset += 1
            out(
                "PROVIDER step={} tool={} args={}".format(
                    index,
                    provider_mod.redact(str(call.name or ""), secret),
                    provider_mod.redact(
                        json.dumps(call.args, ensure_ascii=False), secret
                    ),
                )
            )

            attempt = runner.attempt(index, call.name, call.args)
            if attempt.outcome is not None:
                steps.append(attempt.outcome)
            observation = _observation_text(attempt.observation)
            if attempt.replay:
                log.event(
                    "tool_replay",
                    step=index,
                    tool=provider_mod.redact(str(call.name or ""), secret),
                )
            if native:
                messages.append(
                    {"role": "tool", "tool_call_id": call.call_id, "content": observation}
                )
            else:
                messages.append(
                    {"role": "user", "content": "[OBSERVATION]\n" + observation}
                )

            if attempt.status is not None:
                # unknown/error przerywa sekwencję: kolejne tool_calls tej
                # decyzji nie są wykonywane (at-most-once per krok).
                status, reason = attempt.status, attempt.reason
                stopped = True
                break
        if stopped:
            break

    if not finished and status == DONE:
        status, reason = FAILED_BUDGET, "model nie zakonczyl zadania"
    reason = provider_mod.redact(reason, secret)
    try:
        store.set_task_status(task_id, status.lower())
    except store_mod.StoreError as exc:
        out("STORE_ERROR task status: {}".format(exc))
        if events is not None:
            events.emit(
                "store_error", stage="task_status", message=str(exc)
            )
    # STOP_CHECK przed task_end: strumień i transkrypt kończą się tak samo.
    if events is not None:
        events.emit("gate", stage="STOP_CHECK", detail=status)
    log.event("task_end", status=status, reason=reason, usage=usage_total)
    outcome = Outcome(
        task=task,
        status=status,
        reason=reason,
        session_id=session,
        task_id=task_id,
        steps=steps,
        recovered=recovered,
        contract_version=client.contract_version,
        usage=usage_total,
    )
    out("{} session={} kroki={}{}".format(
        status, session, len(steps), "" if status == DONE else " — " + reason
    ))
    return outcome


def _store_event_data(store) -> dict:
    """Pola eventu `store` — wspólne dla strumienia i transkryptu (T12)."""
    return {
        "path": str(store.path),
        "journal_mode": store_mod.JOURNAL_MODE,
        "busy_timeout": store_mod.BUSY_TIMEOUT_MS,
    }


def run_task(
    task: str,
    workspace: Path,
    *,
    client,
    plan: Iterable[Action] | None = None,
    store: store_mod.Store | None = None,
    max_steps: int = MAX_STEPS_DEFAULT,
    session_id: str | None = None,
    resume: bool = False,
    profile=None,
    provider=None,
    card=None,
    memory_level: str = "lite",
    memory_budget: int = memory_mod.DEFAULT_BUDGET_TOKENS,
    persona_budget: int = 600,
    out: Callable[[str], None] = print,
    events=None,
    history: list[dict] | None = None,
    continue_session: bool = False,
    judge_threshold: float | None = None,
    trigger: dict | None = None,
    criterion: hillclimb_mod.Criterion | None = None,
    max_attempts: int = 3,
    routing=None,
    budget_tokens: int | None = None,
    route=None,
    fallback_provider=None,
) -> Outcome:
    """Wykonuje zadanie. Wołający odpowiada za `client.shutdown()`.

    `profile` (opcjonalny `profiles.Profile`) jest bramką przed `tools/call`:
    narzędzie spoza profilu daje `DENIED` i nie jest wołane. `None` znaczy
    zachowanie sprzed T7 — decyduje wyłącznie `tools/list`.

    `provider` (obiekt z `.chat(messages, tools)`) włącza pętlę decyzji T10:
    plan jest wtedy ignorowany, a model wybiera kolejne narzędzia. `None` to
    dotychczasowy plan deterministyczny (mock).

    `session_id` to `id` sesji. Dopiero `continue_session=True` (T8c, #14)
    znaczy „ta sama sesja, kolejna tura”: `id` zostaje, numeracja kroków
    startuje powyżej zapisanej, a zadanie dostaje kolejny `tasks.id`
    (`<id>-2`, `<id>-3`, …). Bez tej flagi biblioteka zachowuje stare
    znaczenie (numeracja od 1, replay kroków tej samej tury), więc testy
    bramek i replayu działają bez zmian. `history` to messages odtworzone
    z transkryptu (`sessions.load_history`); pusto = nowa tura z zachowanym
    `id` i jawnym eventem `gate RESUME`.
    """
    workspace = Path(workspace).resolve()
    store = store or store_mod.Store.for_workspace(workspace)

    def _emit(kind, **data):
        """Eventy kontraktu (T8a) — niezależne od transkryptu i logów."""
        if events is not None:
            events.emit(kind, **data)

    # T12: nowe zadanie ma własny transkrypt; stary binding nie może
    # przechwycić eventu `store` sprzed utworzenia nowego `SessionLog`.
    if events is not None:
        events.unbind_transcript()

    # Recovery biegnie przed utworzeniem nowej sesji. Sink wiążemy tylko dla
    # `--resume` z istniejącym transkryptem — tam `store` nie jest pisany
    # drugi raz. Nowe zadanie (także jawne `session_id`) wiąże transkrypt
    # dopiero po `task_start`, więc plik zaczyna się od `task_start` i ma
    # dokładnie jeden `store`; `store_error` z recovery idzie wtedy tylko do
    # strumienia (jawny wyjątek w events.md/G53).
    pointer = _read_resume_pointer(workspace) if resume else None
    recovery_log = None
    if resume and pointer is not None:
        recovery_log = _existing_log(
            workspace, pointer, secret=getattr(events, "secret", None)
        )
    if events is not None and recovery_log is not None:
        events.bind_transcript(recovery_log.event)

    store.init()
    # `store` na starcie — jak `Session::event("store", …)` w rdzeniu.
    _emit("store", **_store_event_data(store))
    if task:
        _emit("task", text=task)
    recovered = recover_interrupted(store, out, events=events)

    if resume:
        if pointer is None:
            raise PlanError("--resume: brak wskaznika .agent/resume")
        if recovered:
            status = UNKNOWN
            retryable = [step for step in recovered if step.status == "retryable"]
            if retryable and len(retryable) == len(recovered):
                reason = (
                    "sesja {} przerwana; kroki read/idempotent mozna powtorzyc "
                    "w tej samej sesji, --resume ich nie powtarza".format(pointer)
                )
            else:
                reason = (
                    "sesja {} przerwana; kroki proposed zamkniete jako unknown, "
                    "zadanie nie jest powtarzane".format(pointer)
                )
        else:
            status = FAILED
            reason = "sesja {} nie ma przerwanego kroku".format(pointer)
        outcome = Outcome(
            task=task,
            status=status,
            reason=reason,
            session_id=pointer,
            task_id=pointer,
            recovered=recovered,
            contract_version=client.contract_version,
        )
        out("{} session={} — {}".format(status, pointer, reason))
        _emit("gate", stage="STOP_CHECK", detail=status)
        if recovery_log is not None:
            recovery_log.event("task_end", status=status, reason=reason)
        return outcome

    session = session_id or "s-" + secrets.token_hex(8)
    try:
        threshold = judge_mod.resolve_threshold(workspace, judge_threshold)
    except judge_mod.JudgeConfigError as exc:
        raise PlanError("judge: {}".format(exc)) from exc
    # Kontynuacja: ten sam `id`, kolejny `tasks.id` i numer kroków powyżej
    # zapisanych. Bez tego `steps` potraktowałby `step_id=1` jak replay
    # pierwszego kroku poprzedniej tury (klucz `(session_id, step_id)`).
    try:
        continued = continue_session and (
            store.session_exists(session)
            or sessions_mod.session_exists(workspace, session)
        )
        turn = store.task_count(session) if continued else 0
        step_base = (
            max(store.max_step_id(session), sessions_mod.max_step(workspace, session))
            if continued
            else 0
        )
    except store_mod.StoreError as exc:
        raise PlanError("stan sesji: {}".format(exc)) from exc
    task_id = session if turn == 0 else "{}-{}".format(session, turn + 1)
    log = SessionLog(workspace, session, secret=getattr(events, "secret", None))
    store.create_session(session, task)
    store.create_task(task_id, session, task, "running")
    _write_resume_pointer(workspace, session)
    # Trasa T18: plan (gdy znany) > heurystyka tekstu; hill-climb to zawsze
    # `critical`. Brak konfigu = dzisiejsze zachowanie (powód `default`).
    policy = routing if routing is not None else routing_mod.RoutingPolicy()
    if route is None:
        route = routing_mod.resolve_for_task(
            policy, task, plan, critical=criterion is not None
        )
    ledger = routing_mod.UsageLedger()
    budget = budget_tokens if budget_tokens is not None else policy.budget_tokens
    if route.max_steps is not None:
        max_steps = route.max_steps
    if provider is not None and fallback_provider is not None:
        def _note_retry(first, _log=log, _events=events):
            _log.event(
                "provider_fallback",
                step=step_base + 1,
                reason=provider_mod.redact(
                    str(first), getattr(_events, "secret", None)
                ),
                route=route.as_dict(),
            )
        provider = routing_mod.wrap_with_fallback(
            provider, fallback_provider, on_retry=_note_retry
        )
    log.event(
        "task_start",
        task=task,
        resume=continued,
        step_base=step_base,
        turn=turn + 1,
        route=route.as_dict(),
        budget_tokens=budget,
    )
    # T20: zdarzenie, które odpaliło tę sesję — źródło, payload po redakcji
    # (`SessionLog.event` redaguje) i decyzja. Wpis tylko dla sesji ze źródła
    # zdarzeń; zwykłe zadania go nie mają.
    if trigger is not None:
        log.event("trigger", **trigger)
    # T12: od tego miejsca transkrypt dostaje te same kindy co strumień
    # (poza `task`/`summary`), w tej samej kolejności i po tej samej redakcji.
    if events is not None:
        events.bind_transcript(log.event)
    log.event("store", **_store_event_data(store))
    _emit("gate", stage="RECEIVED", detail=session)
    if continued:
        _emit(
            "gate",
            stage="RESUME",
            detail="{} history={} base={}".format(
                session, len(history or []), step_base
            ),
        )

    tools = config_mod.merged_tools(client.list_tools())
    out("SESSION {}".format(session))
    out("GATE allowlist: {} narzedzi z tools/list".format(len(tools)))
    _emit("gate", stage="PLANNING", detail="tools={}".format(len(tools)))
    if not tools:
        store.set_task_status(task_id, "failed")
        # STOP_CHECK przed task_end: transkrypt kończy się terminarzem (T12).
        _emit("gate", stage="STOP_CHECK", detail=FAILED)
        log.event("task_end", status=FAILED, reason="tools/list pusty")
        return Outcome(
            task=task,
            status=FAILED,
            reason="tools/list pusty — brak narzedzi do wykonania planu",
            session_id=session,
            task_id=task_id,
            recovered=recovered,
            contract_version=client.contract_version,
        )

    def _record_attempt(number: int) -> hillclimb_mod.EvalResult:
        """Ocena po probie: jeden event `hillclimb_attempt` (T23).

        Tylko strumien (`_emit`): transkrypt dostaje ten sam event przez
        bindowanie (T12) — bezposredni `log.event` dublowalby wpis.
        """
        evaluation = criterion.evaluate()
        _emit(
            "hillclimb_attempt",
            attempt=number,
            score=evaluation.score,
            passed=evaluation.passed,
            detail=evaluation.detail,
            criterion=criterion.name,
        )
        out(
            "HILLCLIMB proba={}/{} score={} passed={} — {}".format(
                number,
                max_attempts,
                evaluation.score,
                "tak" if evaluation.passed else "nie",
                evaluation.detail,
            )
        )
        return evaluation

    if provider is not None:
        if criterion is None:
            outcome = _run_agent(
                task,
                workspace,
                store=store,
                client=client,
                provider=provider,
                card=card,
                profile=profile,
                memory_level=memory_level,
                memory_budget=memory_budget,
                persona_budget=persona_budget,
                max_steps=max_steps,
                session=session,
                task_id=task_id,
                log=log,
                tools=tools,
                recovered=recovered,
                out=out,
                events=events,
                history=history,
                step_base=step_base,
                judge_threshold=threshold,
                ledger=ledger,
                budget_tokens=budget,
                route=route,
            )
            return outcome
        # Hill-climb z modelem (T23): kazda proba to pelna tura `_run_agent`
        # z rosnaca numeracja krokow; historia jest odtwarzana po kazdej
        # probie, wiec model widzi wlasne wczesniejsze proby. Kazda tura ma
        # wlasny `task_end` (jak linie `--stdin-tasks`); werdykt petli dopina
        # koncowy `task_end` i `STOP_CHECK`.
        base = step_base
        turn_history = history
        combined: list[StepOutcome] = []
        merged_usage: dict = {}
        tries = 0
        verdict = FAILED
        verdict_reason = ""
        for attempt_no in range(1, max_attempts + 1):
            tries = attempt_no
            remaining = max_steps - (base - step_base)
            if remaining < 1:
                verdict = FAILED_BUDGET
                verdict_reason = (
                    "hill-climb: budzet krokow {} wyczerpany przed proba {}".format(
                        max_steps, attempt_no
                    )
                )
                out("GATE BUDGET {}".format(verdict_reason))
                break
            turn = _run_agent(
                task,
                workspace,
                store=store,
                client=client,
                provider=provider,
                card=card,
                profile=profile,
                memory_level=memory_level,
                memory_budget=memory_budget,
                persona_budget=persona_budget,
                max_steps=remaining,
                session=session,
                task_id=task_id,
                log=log,
                tools=tools,
                recovered=recovered,
                out=out,
                events=events,
                history=turn_history,
                step_base=base,
                judge_threshold=threshold,
                ledger=ledger,
                budget_tokens=budget,
                route=route,
            )
            combined.extend(turn.steps)
            for key, value in turn.usage.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    merged_usage[key] = merged_usage.get(key, 0) + value
            base += len(turn.steps)
            turn_history = sessions_mod.load_history(workspace, session)
            evaluation = _record_attempt(attempt_no)
            if evaluation.passed:
                verdict = DONE
                verdict_reason = (
                    "hill-climb: kryterium {} spelnione w probie {}/{}".format(
                        criterion.name, attempt_no, max_attempts
                    )
                )
                break
            if turn.status == FAILED_BUDGET:
                verdict = FAILED_BUDGET
                verdict_reason = (
                    "hill-climb: budzet krokow {} wyczerpany w probie {};".format(
                        max_steps, attempt_no
                    )
                    + " kryterium {} nie spelnione".format(criterion.name)
                )
                break
            verdict = FAILED
            verdict_reason = (
                "hill-climb: kryterium {} nie spelnione po probie {}/{}".format(
                    criterion.name, attempt_no, max_attempts
                )
            )
        else:
            verdict = FAILED
            verdict_reason = (
                "hill-climb: kryterium {} nie spelnione po {} probach".format(
                    criterion.name, tries
                )
            )
        final_status = verdict
        try:
            store.set_task_status(task_id, final_status.lower())
        except store_mod.StoreError as exc:
            out("STORE_ERROR task status: {}".format(exc))
            _emit("store_error", stage="task_status", message=str(exc))
        _emit("gate", stage="STOP_CHECK", detail=final_status)
        log.event("task_end", status=final_status, reason=verdict_reason)
        outcome = Outcome(
            task=task,
            status=final_status,
            reason=verdict_reason,
            session_id=session,
            task_id=task_id,
            steps=combined,
            recovered=recovered,
            contract_version=client.contract_version,
            usage=merged_usage,
        )
        out(
            "{} session={} kroki={}{}".format(
                final_status,
                session,
                len(combined),
                "" if final_status == DONE else " — " + verdict_reason,
            )
        )
        return outcome

    if plan is None:
        plan = compile_plan(task)
    plan = list(plan)

    steps: list[StepOutcome] = []
    status = DONE
    reason = "wszystkie kroki zakonczone"
    runner = StepRunner(client, store, session, task_id, log, out, profile, tools, secret=getattr(events, "secret", None), events=events, judge_threshold=threshold, workspace=workspace, config_snapshot={
        "memory_level": memory_level,
        "memory_budget": memory_budget,
        "persona_budget": persona_budget,
        "model": getattr(getattr(provider, "config", None), "model", None),
        "max_steps": max_steps,
        "max_attempts": max_attempts,
    })

    def _run_plan_once(start: int) -> tuple[list[StepOutcome], str, str]:
        """Jedna proba planu od kroku `start` (journal rosnie miedzy probami)."""
        made: list[StepOutcome] = []
        attempt_status = DONE
        attempt_reason = "wszystkie kroki zakonczone"
        for position, action in enumerate(plan, start=start):
            if position - step_base > max_steps:
                attempt_status = FAILED_BUDGET
                attempt_reason = "budzet krokow {} wyczerpany".format(max_steps)
                out("GATE BUDGET przekroczony: {} > {}".format(position - step_base, max_steps))
                break

            index = position
            _emit("thought", step=index, thought="plan: {}".format(action.tool))
            attempt = runner.attempt(index, action.tool, action.args)
            if attempt.outcome is not None:
                made.append(attempt.outcome)
            if attempt.status is not None:
                attempt_status, attempt_reason = attempt.status, attempt.reason
                break
        return made, attempt_status, attempt_reason

    if criterion is not None:
        # Hill-climb deterministyczny (T23): caly plan to jedna proba; kroki
        # kolejnych prob numeruja dalej (at-most-once per proba), a nieudane
        # proby zostawiaja pliki i journal bez kasowania.
        if max_attempts < 1:
            raise PlanError("max_attempts musi byc >= 1")
        for attempt_no in range(1, max_attempts + 1):
            made, attempt_status, attempt_reason = _run_plan_once(
                step_base + len(steps) + 1
            )
            steps.extend(made)
            if attempt_status != DONE:
                # Twardy blad planu (bramka/stan/budzet) przerywa PRZED ocena:
                # pass nie maskuje bledu, a powtorka i tak dalaby to samo.
                status = attempt_status
                reason = (
                    "hill-climb: proba {}/{} przerwana ({});".format(
                        attempt_no, max_attempts, attempt_reason
                    )
                    + " kryterium {} nie ocenione".format(criterion.name)
                )
                break
            evaluation = _record_attempt(attempt_no)
            if evaluation.passed:
                status = DONE
                reason = (
                    "hill-climb: kryterium {} spelnione w probie {}/{}".format(
                        criterion.name, attempt_no, max_attempts
                    )
                )
                break
        else:
            status = FAILED
            reason = "hill-climb: kryterium {} nie spelnione po {} probach".format(
                criterion.name, max_attempts
            )
    else:
        for offset, action in enumerate(plan, start=1):
            if offset > max_steps:
                status = FAILED_BUDGET
                reason = "budzet krokow {} wyczerpany".format(max_steps)
                out("GATE BUDGET przekroczony: {} > {}".format(offset, max_steps))
                break

            index = step_base + offset
            _emit("thought", step=index, thought="plan: {}".format(action.tool))
            attempt = runner.attempt(index, action.tool, action.args)
            if attempt.outcome is not None:
                steps.append(attempt.outcome)
            if attempt.status is not None:
                status, reason = attempt.status, attempt.reason
                break

    final_status = status
    try:
        store.set_task_status(task_id, final_status.lower())
    except store_mod.StoreError as exc:
        out("STORE_ERROR task status: {}".format(exc))
        _emit("store_error", stage="task_status", message=str(exc))
    # STOP_CHECK przed task_end: transkrypt kończy się terminarzem (T12).
    _emit("gate", stage="STOP_CHECK", detail=final_status)
    log.event("task_end", status=final_status, reason=reason)

    outcome = Outcome(
        task=task,
        status=final_status,
        reason=reason,
        session_id=session,
        task_id=task_id,
        steps=steps,
        recovered=recovered,
        contract_version=client.contract_version,
    )
    out(
        "{} session={} kroki={}{}".format(
            final_status,
            session,
            len(steps),
            "" if final_status == DONE else " — " + reason,
        )
    )
    return outcome


def describe(steps: list[StepOutcome]) -> str:
    """Jednolinijkowy raport kroków (do CLI/T2-EVIDENCE)."""
    return "; ".join(
        "{}.{} {} {}".format(s.step_id, s.tool, s.status, s.code or "")
        for s in steps
    ).strip()
