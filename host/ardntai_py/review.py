"""Kolejka review: ask → apply → verify → save (T21, #26).

Semantyka z filmu 52JX83rGPLc [00:05:48]: po decyzji człowieka pipeline sam
wykonuje i weryfikuje: ask (propozycja czeka w kolejce) → apply (po `accept`
runner wykonuje zaplanowane akcje tymi samymi bramkami co normalna tura) →
verify (ponowny odczyt / zgodność z oczekiwaniem) → save (wynik w transkrypcie
sesji + status w kolejce).

To jest **minimalna** kolejka, przejęta z zakresu #21/T16 (jawny overlap do
rozliczenia przy merge — patrz G63): kroki proponowane przez tick
(`proactive`, polityka z `"review": true`) albo trigger event lądują w
`.agent/review.jsonl` ze statusem `pending`; komendy je akceptują albo
odrzucają. Odrzucenie = brak efektu + wpis w transkrypcie.

Bezpieczeństwo:

- `accept` wykonuje TYLKO to, co jest w propozycji (jedno wywołanie
  `StepRunner.attempt`, te same bramki: profil, allowlista, schemat,
  `proposed` przed efektem). Model nie dopisuje kroków po drodze, bo w ogóle
  nie bierze udziału — propozycja to zamrożony `{tool, args}`.
- Weryfikacja niezaliczona to status `failed_verify` i zero ponowień
  automatycznych (fail-closed, jak reszta hosta).
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Callable

from . import loop as loop_mod
from . import store as store_mod

REVIEW_FILE = Path(".agent") / "review.jsonl"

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


def _path(workspace: Path) -> Path:
    return Path(workspace) / REVIEW_FILE


def load_entries(workspace: Path) -> list[dict]:
    """Wszystkie wpisy w kolejności dopisania. Brak pliku = pusta kolejka."""
    path = _path(workspace)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise ReviewError("kolejka review: nie mozna odczytac: {}".format(exc)) from exc
    entries: list[dict] = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ReviewError(
                "kolejka review: zly JSON w linii {}: {}".format(number, exc)
            ) from exc
        if not isinstance(entry, dict) or not entry.get("id"):
            raise ReviewError(
                "kolejka review: zly ksztalt wpisu w linii {}".format(number)
            )
        entries.append(entry)
    return entries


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
    """Dopisz propozycję jako `pending`. Walidacja kształtu, zero efektu."""
    if not isinstance(tool, str) or not tool.strip():
        raise ReviewError("propozycja: puste `tool`")
    if not isinstance(args, dict):
        raise ReviewError("propozycja: `args` musi byc obiektem")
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
        args=entry["args"],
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
    log = loop_mod.SessionLog(workspace, session_id)
    log.event(
        "review_decision",
        review_id=entry["id"],
        decision="accepted",
        tool=entry["tool"],
        args=entry["args"],
        reason=entry["reason"],
    )
    step_id = store.max_step_id(session_id) + 1
    tools = client.list_tools()
    runner = loop_mod.StepRunner(
        client, store, session_id, task_id, log, emit, profile, tools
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
