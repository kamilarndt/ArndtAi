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
read a.txt`), więc walking skeleton nie potrzebuje modelu. Provider jest poza
zakresem T2.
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
    "skill.load": "read",
    "fs.write": "idempotent",
    "memory.ingest": "idempotent",
    "fs.append": "non_idempotent",
    "notify.send": "non_idempotent",
}

#: Klasy, których krok przerwany przed wynikiem wolno powtórzyć (`Read` nie ma
#: efektu, `Idempotent` daje ten sam stan). Reszta zostaje `unknown`
#: (at-most-once). Ta sama polityka co `EffectClass::retry_after_crash`.
RETRY_AFTER_CRASH = frozenset({"read", "idempotent"})


def retry_after_crash(tool: str) -> bool:
    """Czy krok `tool` przerwany przed wynikiem wolno wykonać ponownie."""
    return EFFECT_CLASS.get(tool, "irreversible") in RETRY_AFTER_CRASH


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
DONE = "DONE"
UNKNOWN = "UNKNOWN"
FAILED = "FAILED"
FAILED_STORE = "FAILED_STORE"
FAILED_BUDGET = "FAILED_BUDGET"

EXIT_CODES = {
    DONE: 0,
    FAILED: 4,
    FAILED_STORE: 4,
    FAILED_BUDGET: 4,
    UNKNOWN: 3,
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
    def __init__(self, workspace: Path, session_id: str) -> None:
        self.path = Path(workspace) / ".agent" / "transcripts" / (session_id + ".jsonl")

    def event(self, kind: str, **payload) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(
                {"kind": kind, "at": store_mod.now_ts(), **payload}, ensure_ascii=False
            )
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            # Transkrypt to eksport; jego awaria nie może udawać, że efekt
            # się nie stał, ani zablokować kroku.
            pass


# ---------------------------------------------------------------------------
# Odzyskiwanie po crashu
# ---------------------------------------------------------------------------


def recover_interrupted(store: store_mod.Store, out: Callable[[str], None]) -> list[StepOutcome]:
    """Zadania `running` z krokiem `proposed` → `abandoned` + raport.

    Polityka jest wspólna z rdzeniem (`EffectClass::retry_after_crash`):
    `read`/`idempotent` wolno powtórzyć w tej samej sesji (raport
    `retryable`), `non_idempotent`/`irreversible` kończą się `UNKNOWN` bez
    powtórki (at-most-once). Wiersz i tak jest zamykany jako `abandoned`, bo
    bez planu nie wiemy, czy powtórka w ogóle nastąpi.
    """
    recovered: list[StepOutcome] = []
    try:
        tasks = store.unfinished_tasks()
    except store_mod.StoreError as exc:
        out("STORE_ERROR nie mozna odczytac zadan: {}".format(exc))
        return recovered
    for task in tasks:
        try:
            steps = store.steps_for_session(task.session_id)
        except store_mod.StoreError as exc:
            out("STORE_ERROR {}".format(exc))
            continue
        interrupted = False
        for row in steps:
            if row.status != "proposed":
                continue
            effect = EFFECT_CLASS.get(row.tool, "irreversible")
            try:
                store.mark_abandoned(task.session_id, row.step_id, store_mod.crash_note())
            except store_mod.StoreError as exc:
                out("STORE_ERROR abandoned: {}".format(exc))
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
            out("STORE_ERROR task status: {}".format(exc))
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
    out: Callable[[str], None] = print,
) -> Outcome:
    """Wykonuje zadanie. Wołający odpowiada za `client.shutdown()`.

    `profile` (opcjonalny `profiles.Profile`) jest bramką przed `tools/call`:
    narzędzie spoza profilu daje `DENIED` i nie jest wołane. `None` znaczy
    zachowanie sprzed T7 — decyduje wyłącznie `tools/list`.
    """
    workspace = Path(workspace).resolve()
    store = store or store_mod.Store.for_workspace(workspace)
    store.init()

    recovered = recover_interrupted(store, out)

    if resume:
        pointer = _read_resume_pointer(workspace)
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
        return outcome

    session = session_id or "s-" + secrets.token_hex(8)
    task_id = session
    log = SessionLog(workspace, session)
    store.create_session(session, task)
    store.create_task(task_id, session, task, "running")
    _write_resume_pointer(workspace, session)
    log.event("task_start", task=task)

    tools = client.list_tools()
    out("SESSION {}".format(session))
    out("GATE allowlist: {} narzedzi z tools/list".format(len(tools)))
    if not tools:
        store.set_task_status(task_id, "failed")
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

    if plan is None:
        plan = compile_plan(task)
    plan = list(plan)

    steps: list[StepOutcome] = []
    status = DONE
    reason = "wszystkie kroki zakonczone"

    for index, action in enumerate(plan, start=1):
        if index > max_steps:
            status = FAILED_BUDGET
            reason = "budzet krokow {} wyczerpany".format(max_steps)
            out("GATE BUDGET przekroczony: {} > {}".format(index, max_steps))
            break

        effect = EFFECT_CLASS.get(action.tool, "irreversible")

        # Bramka profilu (T7): narzędzie spoza profilu nie jest wołane, nawet
        # jeśli jest w tools/list. Brak profilu = brak tej bramki.
        if profile is not None and not profile.allows(action.tool):
            steps.append(
                StepOutcome(
                    index, action.tool, "denied", code="DENIED",
                    effect_class=effect, detail="profil '{}'".format(profile.name),
                )
            )
            status = FAILED
            reason = "narzedzie '{}' poza profilem '{}'".format(action.tool, profile.name)
            out("GATE DENIED {} poza profilem {}".format(action.tool, profile.name))
            log.event(
                "tool_denied", step=index, tool=action.tool,
                reason="PROFILE", profile=profile.name,
            )
            break

        if action.tool not in tools:
            # Bramka allowlisty: narzędzie spoza tools/list nie jest wołane.
            steps.append(
                StepOutcome(index, action.tool, "denied", code="DENIED", effect_class=effect)
            )
            status, reason = FAILED, "narzedzie '{}' poza allowlista".format(action.tool)
            out("GATE DENIED {} poza allowlista z tools/list".format(action.tool))
            log.event("tool_denied", step=index, tool=action.tool, reason="ALLOWLIST")
            break

        schema = tools[action.tool]["inputSchema"]
        problems = validate_arguments(schema, action.args)
        if problems:
            detail = "; ".join(problems)
            steps.append(
                StepOutcome(
                    index, action.tool, "failed", code="SCHEMA_ERROR",
                    effect_class=effect, detail=detail,
                )
            )
            status, reason = FAILED, "SCHEMA_ERROR: {}".format(detail)
            out("GATE SCHEMA_ERROR {}: {}".format(action.tool, detail))
            log.event("store_error", step=index, stage="schema", message=detail)
            break

        args_json = json.dumps(action.args, ensure_ascii=False, sort_keys=True)

        # Bramka stanu: wiersz `proposed` musi powstać PRZED efektem.
        try:
            prior = store.fetch_step(session, index)
        except store_mod.StoreError as exc:
            status, reason = FAILED_STORE, "stan niedostepny: {}".format(exc)
            out("FAILED_STORE {}".format(reason))
            log.event("store_error", step=index, stage="fetch", message=str(exc))
            break

        if prior is not None:
            same = prior.tool == action.tool and prior.args_json == args_json
            # Klasa należy do ZAPISANEGO kroku: to jego efekt jest niepewny.
            effect = EFFECT_CLASS.get(prior.tool, "irreversible")
            if same and prior.status == "done":
                steps.append(
                    StepOutcome(
                        index, action.tool, "done", effect_class=effect,
                        detail="wynik z zapisanego kroku (replay)",
                    )
                )
                out("STEP {} {} replay (krok juz wykonany)".format(index, action.tool))
                continue
            if prior.status in ("proposed", "abandoned"):
                if not same:
                    status, reason = FAILED, (
                        "step {} jest juz uzyty z innymi argumentami (tool={})".format(
                            index, prior.tool
                        )
                    )
                    out("FAILED {}".format(reason))
                    break
                if effect in RETRY_AFTER_CRASH:
                    # At-least-once dla read/idempotent: powtórka z tą samą
                    # treścią daje ten sam stan, więc krok wolno wykonać.
                    if prior.status == "abandoned":
                        try:
                            store.reopen(session, index)
                        except store_mod.StoreError as exc:
                            status, reason = FAILED_STORE, (
                                "nie mozna otworzyc kroku do powtorki: {}".format(exc)
                            )
                            out("FAILED_STORE {}".format(reason))
                            log.event(
                                "store_error", step=index, stage="reopen",
                                message=str(exc),
                            )
                            break
                    out(
                        "STEP {} {} retry ({}) — wczesniej przerwany".format(
                            index, action.tool, effect
                        )
                    )
                    log.event(
                        "tool_retry", step=index, tool=action.tool,
                        effect_class=effect,
                    )
                else:
                    # At-most-once: efekt mógł zajść, więc `unknown`, nigdy
                    # powtórka (append/notify mogłyby zdublować efekt).
                    if prior.status == "proposed":
                        try:
                            store.mark_abandoned(session, index, store_mod.crash_note())
                        except store_mod.StoreError as exc:
                            out("STORE_ERROR abandoned: {}".format(exc))
                    steps.append(
                        StepOutcome(
                            index, action.tool, "unknown", effect_class=effect,
                            detail="krok proposed przed wynikiem; nie powtarzam",
                        )
                    )
                    status, reason = UNKNOWN, (
                        "krok {} przerwany przed wynikiem".format(index)
                    )
                    out(
                        "UNKNOWN step {} {} — proposed bez wyniku, nie powtarzam".format(
                            index, action.tool
                        )
                    )
                    log.event("tool_result_skipped", step=index, tool=action.tool,
                              reason="crash_before_result")
                    break
            else:
                status, reason = FAILED, "step {} jest juz uzyty ze statusem '{}'".format(
                    index, prior.status
                )
                out("FAILED {}".format(reason))
                break
        else:
            effect = EFFECT_CLASS.get(action.tool, "irreversible")

        try:
            store.proposed(session, index, action.tool, args_json)
        except store_mod.StoreError as exc:
            # Bez wiersza `proposed` nie ma dowodu — efekt NIE wykonany.
            status, reason = FAILED_STORE, "nie zapisano kroku proposed: {}".format(exc)
            out("FAILED_STORE {} — efekt nie wykonany".format(reason))
            log.event("store_error", step=index, stage="proposed", message=str(exc))
            break

        out("STEP {} {} proposed".format(index, action.tool))
        out("GATE EXECUTING {}".format(action.tool))
        log.event("tool_call", step=index, tool=action.tool, args=action.args)

        result: ToolResult = client.call(
            action.tool,
            action.args,
            task_id=task_id,
            session_id=session,
            step_id=index,
        )
        log.event(
            "tool_result",
            step=index,
            tool=action.tool,
            ok=result.ok,
            code=result.code,
            bytes=result.bytes,
            output=result.output,
        )

        if _crash_requested() and effect != "read" and result.ok:
            # Test-only: efekt zaszedl, ale host ginie przed `done`.
            # SIGKILL, bo SIGTERM dałby szansę na sprzątanie stanu.
            os.kill(os.getpid(), signal.SIGKILL)

        # Efekt mógł zajść, a wynik nie dotarł: perimetr mówi "unknown", albo
        # padł transport (timeout, zerwane stdio, błąd JSON-RPC) w środku
        # wywołania efektu. Wtedy `done` byłoby kłamstwem, a `FAILED` też
        # (efekt mógł zajść) — zostaje `proposed` i `UNKNOWN`, exit 3.
        if not result.ok and effect != "read" and _may_be_unknown(result):
            steps.append(
                StepOutcome(
                    index,
                    action.tool,
                    "unknown",
                    code=result.code,
                    effect_class=effect,
                    detail="efekt mogl zajsc, wynik nie dotarl: {}".format(
                        result.summary(400)
                    ),
                )
            )
            status = UNKNOWN
            reason = "efekt mogl zajsc, wynik nie dotarl (unknown): {}".format(
                result.summary(400)
            )
            out("UNKNOWN step {} {} — {}".format(index, action.tool, reason))
            log.event(
                "tool_result_unknown",
                step=index,
                tool=action.tool,
                code=result.code,
                transport=result.transport,
            )
            break

        result_json = json.dumps(
            {"ok": result.ok, "code": result.code, "bytes": result.bytes,
             "output": result.output},
            ensure_ascii=False,
        )
        try:
            store.complete(session, index, result_json)
        except store_mod.StoreError as exc:
            steps.append(
                StepOutcome(
                    index, action.tool, "unknown", code=result.code,
                    effect_class=effect,
                    detail="efekt wykonany, wynik niezapisany (unknown): {}".format(exc),
                )
            )
            status, reason = UNKNOWN, "efekt wykonany, wynik niezapisany (unknown): {}".format(exc)
            out("UNKNOWN step {} — {}".format(index, reason))
            log.event("store_error", step=index, stage="complete", message=str(exc))
            break

        steps.append(
            StepOutcome(
                index,
                action.tool,
                "done" if result.ok else "failed",
                code=result.code,
                bytes=result.bytes,
                effect_class=effect,
                detail="" if result.ok else result.summary(400),
            )
        )
        out(
            "STEP {} {} ok={} bytes={} effect={}{}".format(
                index,
                action.tool,
                result.ok,
                result.bytes,
                effect,
                "" if result.ok else " -> " + result.summary(400),
            )
        )
        if not result.ok:
            status, reason = FAILED, "krok {} {}: {}".format(
                index, action.tool, result.summary(400)
            )
            break

    final_status = status
    try:
        store.set_task_status(task_id, final_status.lower())
    except store_mod.StoreError as exc:
        out("STORE_ERROR task status: {}".format(exc))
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
