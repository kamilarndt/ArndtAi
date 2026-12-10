"""Kolejka review: ask → apply → verify → save (T21, #26).

Semantyka z filmu 52JX83rGPLc [00:05:48]: po decyzji człowieka pipeline sam
wykonuje i weryfikuje: ask (propozycja czeka w kolejce) → apply (po `accept`
runner wykonuje zaplanowane akcje tymi samymi bramkami co normalna tura) →
verify (ponowny odczyt / zgodność z oczekiwaniem) → save (wynik w transkrypcie
sesji + status w kolejce).

To jest **minimalna** kolejka, przejęta z zakresu #21/T16 (jawny overlap do
rozliczenia przy merge — patrz G63): kroki proponowane przez tick
(`proactive`, polityka z `"review": true`) lądują w
`.agent/review.jsonl` ze statusem `pending`; komendy je akceptują albo
odrzucają. Odrzucenie = brak efektu + wpis w transkrypcie.

Walidacja jest dwupoziomowa:

- `propose` (fail-closed przy zapisie): narzędzie musi być w allowliście
  (`loop.EFFECT_CLASS`, parytet 1:1 z `app/src/tools.rs::NAMES`), a `path`
  w args nie może być bezwzględny ani zawierać `..` / `.agent` (parytet
  z `tools::resolve`). Nieznane narzędzie albo traversal to `ReviewError`
  (CLI: exit 2) i zero wpisu w kolejce.
- pełna walidacja schematu (`inputSchema` z `tools/list`) jest dopiero przy
  `accept`, w `StepRunner.attempt` — te same bramki co normalna tura.

Bezpieczeństwo:

- `accept` wykonuje TYLKO to, co jest w propozycji (jedno wywołanie
  `StepRunner.attempt`). Model nie dopisuje kroków po drodze, bo w ogóle
  nie bierze udziału — propozycja to zamrożony `{tool, args}`.
- Weryfikacja niezaliczona to status `failed_verify` i zero ponowień
  automatycznych (fail-closed, jak reszta hosta).
- Zepsute wiersze kolejki nie blokują całości: `load_entries` odkłada je do
  `.agent/review.bad` (quarantine) i czyta resztę.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path, PurePosixPath
from typing import Callable

from . import loop as loop_mod
from . import config as config_mod
from . import provider as provider_mod
from . import store as store_mod

REVIEW_FILE = Path(".agent") / "review.jsonl"
QUARANTINE_FILE = Path(".agent") / "review.bad"

#: Statusy wpisu. `accepted` to stan przejściowy (decyzja bez wyniku) —
#: po wykonaniu wpis kończy jako `done`, `failed_verify` albo `failed`.
PENDING = "pending"
ACCEPTED = "accepted"
REJECTED = "rejected"
DONE = "done"
FAILED_VERIFY = "failed_verify"
FAILED = "failed"

TERMINAL = frozenset({REJECTED, DONE, FAILED_VERIFY, FAILED})


class ReviewError(Exception):
    """Błąd kolejki (nieznane id, zły stan, zepsuty plik); zero efektu."""


#: Allowlista narzędzi przy zapisie — te same klucze co `loop.EFFECT_CLASS`
#: (parytet 1:1 z `app/src/tools.rs::NAMES`, pilnowany testem w
#: `test_gates.py`) plus lokalne `config.*` hosta (T17, klasy
#: w `config.EFFECT_CLASSES`). Pełna walidacja schematu jest przy `accept`.
ALLOWED_TOOLS = frozenset(loop_mod.EFFECT_CLASS) | frozenset(config_mod.TOOL_NAMES)


def _bad_path(value: str) -> str | None:
    """Traversal albo ucieczka z workspace (parytet z `tools::resolve`).

    `None` = ścieżka do przyjęcia; w przeciwnym razie powód odrzucenia.
    """
    if not value.strip():
        return "pusta sciezka"
    parsed = PurePosixPath(value)
    if parsed.is_absolute():
        return "sciezka bezwzgledna jest zabroniona"
    if ".." in parsed.parts:
        return "sciezka zawiera '..'"
    if ".agent" in parsed.parts:
        return "katalog .agent jest zarezerwowany"
    return None


def _path(workspace: Path) -> Path:
    return Path(workspace) / REVIEW_FILE


def _review_secret() -> str | None:
    """Klucz providera z env do redakcji transkryptu (jak `run_task`).

    Ścieżka review nie widzi providera, więc bierze klucz wprost ze
    zmiennej — `SessionLog.event` redaguje nim każdy wpis (T12).
    """
    key = os.environ.get(provider_mod.ENV_KEY, "").strip()
    return key or None


def _redacted_args(args, secret: str | None) -> dict:
    """Args do transkryptu: ten sam filtr nazw kluczy co w turze.

    Klucz providera łapie `SessionLog.event`, ale canary w `change`
    propozycji (np. klucz API pod `api_key`) wymaga redakcji po nazwie
    klucza — jak `_redacted_args` w `StepRunner`. Pełne wartości zostają
    tylko w kolejce i wierszu `proposed`, żeby człowiek mógł je zastosować.
    """
    try:
        return config_mod.redact_config(dict(args or {}), [secret] if secret else [])
    except Exception:  # noqa: BLE001 — redakcja nie może wywrócić decyzji
        return dict(args or {})


def load_entries(workspace: Path) -> list[dict]:
    """Wszystkie wpisy w kolejności dopisania. Brak pliku = pusta kolejka.

    Pojedyncze zepsute wiersze (zły JSON albo zły kształt) nie blokują
    całości: trafiają do `.agent/review.bad` (quarantine, dopisywane) i są
    pomijane. Nieczytelny plik to nadal `ReviewError` (fail-closed).
    """
    path = _path(workspace)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise ReviewError("kolejka review: nie mozna odczytac: {}".format(exc)) from exc
    entries: list[dict] = []
    quarantined: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            quarantined.append(line)
            continue
        if not isinstance(entry, dict) or not entry.get("id"):
            quarantined.append(line)
            continue
        entries.append(entry)
    if quarantined:
        _quarantine(workspace, quarantined)
    return entries


def _quarantine(workspace: Path, lines: list[str]) -> None:
    """Dopisz nowe zepsute wiersze; istniejące już w pliku pomijamy."""
    path = Path(workspace) / QUARANTINE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            seen = set(path.read_text(encoding="utf-8").splitlines())
        except FileNotFoundError:
            seen = set()
        with open(path, "a", encoding="utf-8") as handle:
            for line in lines:
                if line not in seen:
                    handle.write(line + "\n")
                    seen.add(line)
    except OSError as exc:
        raise ReviewError(
            "kolejka review: nie mozna odizolowac zepsutych wierszy: {}".format(exc)
        ) from exc


def _save(workspace: Path, entries: list[dict]) -> None:
    path = _path(workspace)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        temporary.replace(path)
    except OSError as exc:
        raise ReviewError("kolejka review: nie mozna zapisac: {}".format(exc)) from exc


def pending_duplicates(entries: list[dict], tool: str, args: dict, source: str) -> list[dict]:
    """Wpisy `pending` z tym samym `{tool, args, source}` — anty-spam ticka."""
    needle = json.dumps(args, ensure_ascii=False, sort_keys=True)
    return [
        entry
        for entry in entries
        if entry.get("status") == PENDING
        and entry.get("tool") == tool
        and json.dumps(entry.get("args") or {}, ensure_ascii=False, sort_keys=True) == needle
        and entry.get("source") == source
    ]


def propose(
    workspace: Path,
    session_id: str,
    task_id: str,
    tool: str,
    args: dict,
    *,
    expect: dict | None = None,
    source: str = "manual",
) -> dict:
    """Dopisz propozycję jako `pending`. Walidacja kształtu, zero efektu.

    Fail-closed przy zapisie: narzędzie spoza allowlisty albo `path`
    z traversalem/ucieczką to `ReviewError` i brak wpisu w kolejce.
    """
    if not isinstance(tool, str) or not tool.strip():
        raise ReviewError("propozycja: puste `tool`")
    if tool.strip() not in ALLOWED_TOOLS:
        raise ReviewError(
            "propozycja: narzedzie {!r} poza allowlista ({})".format(
                tool.strip(), ", ".join(sorted(ALLOWED_TOOLS))
            )
        )
    if not isinstance(args, dict):
        raise ReviewError("propozycja: `args` musi byc obiektem")
    raw_path = args.get("path")
    if raw_path is not None:
        if not isinstance(raw_path, str):
            raise ReviewError("propozycja: `path` musi byc tekstem")
        problem = _bad_path(raw_path)
        if problem is not None:
            raise ReviewError("propozycja: zly `path`: {}".format(problem))
    # Parytet z T21: `target` (config.propose) walidowany jak `path` —
    # leksykalnie tu, a `resolve()` przeciwko symlinkom przy zapisie
    # (`config._contained_target` w `config.propose`).
    raw_target = args.get("target")
    if raw_target is not None:
        if not isinstance(raw_target, str):
            raise ReviewError("propozycja: `target` musi byc tekstem")
        problem = _bad_path(raw_target)
        if problem is not None:
            raise ReviewError("propozycja: zly `target`: {}".format(problem))
    if expect is not None and not isinstance(expect, dict):
        raise ReviewError("propozycja: `expect` musi byc obiektem albo null")
    entry = {
        "id": "r-" + secrets.token_hex(4),
        "session_id": session_id,
        "task_id": task_id,
        "tool": tool.strip(),
        "args": args,
        "expect": expect,
        "status": PENDING,
        "reason": "",
        "source": source,
        "created_at": store_mod.now_ts(),
        "decided_at": None,
    }
    entries = load_entries(workspace)
    entries.append(entry)
    _save(workspace, entries)
    return entry


def find(entries: list[dict], entry_id: str) -> dict | None:
    for entry in entries:
        if entry.get("id") == entry_id:
            return entry
    return None


def decide(workspace: Path, entry_id: str, accept: bool, reason: str = "") -> dict:
    """`pending` → `accepted` / `rejected`. Odrzucenie nie ma efektu.

    Nieznane id albo wpis już rozstrzygnięty to `ReviewError` — decyzja
    musi być jawna i jednorazowa.
    """
    entries = load_entries(workspace)
    entry = find(entries, entry_id)
    if entry is None:
        raise ReviewError("kolejka review: nieznane id {!r}".format(entry_id))
    if entry.get("status") != PENDING:
        raise ReviewError(
            "kolejka review: wpis {} ma status {!r}, nie `pending`".format(
                entry_id, entry.get("status")
            )
        )
    entry["status"] = ACCEPTED if accept else REJECTED
    entry["reason"] = reason or ("zaakceptowane" if accept else "odrzucone przez operatora")
    entry["decided_at"] = store_mod.now_ts()
    _save(workspace, entries)
    return entry


def reject_with_note(
    workspace: Path,
    entry_id: str,
    reason: str,
    log: loop_mod.SessionLog,
) -> dict:
    """Odrzucenie + wpis w transkrypcie sesji (save po stronie odmowy)."""
    entry = decide(workspace, entry_id, False, reason)
    log.event(
        "review_decision",
        review_id=entry["id"],
        decision="rejected",
        tool=entry["tool"],
        args=_redacted_args(entry.get("args"), log.secret),
        reason=entry["reason"],
    )
    return entry


def _verify(
    client,
    tool: str,
    args: dict,
    expect: dict | None,
    observation: dict | None,
    *,
    session_id: str,
    task_id: str,
) -> tuple[bool, str]:
    """Ponowny odczyt i zgodność z oczekiwaniem z propozycji.

    Bez `expect`: weryfikacja to sam wynik kroku (`ok`). Z `expect.path`:
    świeży `fs.read` (surowy `client.call`, NIE wiersz `steps` — verify nie
    dopisuje kroków) i porównanie `contains` / `equals` z treścią.
    """
    if expect is None:
        if observation is not None and observation.get("ok"):
            return True, "krok wykonany, wynik ok"
        return False, "krok nie zwrocil wyniku ok"
    path = expect.get("path")
    if not isinstance(path, str) or not path:
        return False, "expect bez `path`: nie wiadomo, co odczytac"
    try:
        result = client.call(
            "fs.read", {"path": path},
            task_id=task_id, session_id=session_id, step_id=0,
        )
    except Exception as exc:  # noqa: BLE001 — odczyt weryfikacyjny nie moze wyrzucic
        return False, "odczyt weryfikacyjny nieudany: {}".format(exc)
    if not result.ok:
        return False, "odczyt weryfikacyjny nieudany: {}".format(result.summary(200))
    content = ""
    if isinstance(result.output, dict):
        content = str(result.output.get("content", ""))
    if "equals" in expect and expect["equals"] is not None:
        wanted = str(expect["equals"])
        if content == wanted:
            return True, "tresc zgodna z expect.equals ({} B)".format(len(content))
        return False, "tresc niezgodna z expect.equals"
    if "contains" in expect and expect["contains"] is not None:
        needle = str(expect["contains"])
        if needle in content:
            return True, "tresc zawiera oczekiwany fragment"
        return False, "tresc nie zawiera oczekiwanego fragmentu"
    return False, "expect musi miec `contains` albo `equals`"


def accept_and_run(
    workspace: Path,
    entry_id: str,
    *,
    client,
    store: store_mod.Store | None = None,
    profile=None,
    out: Callable[[str], None] | None = None,
    reason: str = "",
    routing=None,
) -> dict:
    """ask → apply → verify → save w jednym wywołaniu.

    Decyzja (`accepted`), potem JEDEN krok `StepRunner.attempt` z zamrożonym
    `{tool, args}` z propozycji (te same bramki co normalna tura), potem
    `verify`, potem status `done` / `failed_verify` / `failed` i wpis
    w transkrypcie sesji. Bez ponowień: `failed_verify` kończy pipeline.
    """
    emit = out or (lambda line: None)
    entries = load_entries(workspace)
    entry = find(entries, entry_id)
    if entry is None:
        raise ReviewError("kolejka review: nieznane id {!r}".format(entry_id))
    if entry.get("status") != PENDING:
        raise ReviewError(
            "kolejka review: wpis {} ma status {!r}, nie `pending`".format(
                entry_id, entry.get("status")
            )
        )
    entry["status"] = ACCEPTED
    entry["reason"] = reason or "zaakceptowane"
    entry["decided_at"] = store_mod.now_ts()
    _save(workspace, entries)

    workspace = Path(workspace).resolve()
    store = store or store_mod.Store.for_workspace(workspace)
    store.init()
    session_id = str(entry.get("session_id") or "s-review")
    task_id = str(entry.get("task_id") or session_id)
    store.create_session(session_id, "review {}".format(entry["id"]))
    store.create_task(task_id, session_id, "review {}".format(entry["id"]), "running")
    secret = _review_secret()
    log = loop_mod.SessionLog(workspace, session_id, secret=secret)
    from . import routing as routing_mod

    policy = routing if routing is not None else routing_mod.RoutingPolicy()
    accept_route = policy.route_for("critical")
    log.event(
        "review_decision",
        review_id=entry["id"],
        decision="accepted",
        tool=entry["tool"],
        args=_redacted_args(entry.get("args"), secret),
        reason=entry["reason"],
        route=accept_route.as_dict(),
    )
    # T17: wpis `config.propose` nie ma efektu maszynowego — accept WERYFIKUJE,
    # czy człowiek zastosował zmianę ręcznie w pliku. Maszyna nigdy nie pisze
    # plików konfiguracji (perimetr nie jest nawet wołany).
    if entry["tool"] == config_mod.PROPOSE_TOOL:
        ok, detail = config_mod.verify_manual_apply(workspace, entry)

        def _finish_config(status: str, reason: str) -> dict:
            entries_now = load_entries(workspace)
            current = find(entries_now, entry_id)
            if current is not None:
                current["status"] = status
                current["reason"] = reason
                current["verify"] = detail
                _save(workspace, entries_now)
            try:
                store.set_task_status(
                    task_id, "done" if status == DONE else "failed"
                )
            except store_mod.StoreError:
                pass
            log.event(
                "review_result",
                review_id=entry_id,
                status=status,
                reason=reason,
                verify=detail,
            )
            emit("REVIEW {} {} {}".format(entry_id, status, reason))
            return {"id": entry_id, "status": status, "reason": reason,
                    "verify": detail}

        if ok:
            return _finish_config(
                DONE, "zweryfikowane: czlowiek zastosowal zmiane recznie: " + detail
            )
        return _finish_config(FAILED_VERIFY, "weryfikacja niezaliczona: " + detail)
    step_id = store.max_step_id(session_id) + 1
    tools = client.list_tools()
    runner = loop_mod.StepRunner(
        client, store, session_id, task_id, log, emit, profile, tools,
        secret=secret,
    )
    attempt = runner.attempt(step_id, entry["tool"], dict(entry["args"]))

    def _finish(status: str, reason: str, verify_detail: str = "") -> dict:
        entries_now = load_entries(workspace)
        current = find(entries_now, entry_id)
        if current is not None:
            current["status"] = status
            current["reason"] = reason
            if verify_detail:
                current["verify"] = verify_detail
            _save(workspace, entries_now)
        try:
            store.set_task_status(task_id, "done" if status == DONE else "failed")
        except store_mod.StoreError:
            pass
        log.event(
            "review_result",
            review_id=entry_id,
            status=status,
            reason=reason,
            verify=verify_detail,
            step=step_id,
        )
        emit("REVIEW {} {} {}".format(entry_id, status, reason))
        return {"id": entry_id, "status": status, "reason": reason,
                "step": step_id, "verify": verify_detail}

    if attempt.status is not None:
        # Bramka zatrzymała krok (DENIED / SCHEMA_ERROR / FAILED / UNKNOWN):
        # efekt nie zaszedł (albo jest niepewny), weryfikacja bez sensu.
        return _finish(FAILED, attempt.reason)

    ok, detail = _verify(
        client, entry["tool"], dict(entry["args"]), entry.get("expect"),
        attempt.observation,
        session_id=session_id, task_id=task_id,
    )
    if not ok:
        return _finish(FAILED_VERIFY, "weryfikacja niezaliczona: " + detail, detail)
    return _finish(DONE, "wykonane i zweryfikowane: " + detail, detail)


def render_lines(entries: list[dict]) -> list[str]:
    """Jedna linia na wpis — do TUI i `--review-list`."""
    lines = []
    for entry in entries:
        lines.append(
            "{} {} {} {} <- {}".format(
                entry.get("id"),
                entry.get("status"),
                entry.get("tool"),
                json.dumps(entry.get("args") or {}, ensure_ascii=False),
                entry.get("source"),
            )
        )
    return lines
