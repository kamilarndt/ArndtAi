"""CLI hosta: `python3 host/run.py -w <ws> "write a.txt :: alfa; read a.txt"`.

Kody wyjścia:

- 0 — `DONE` (wszystkie kroki wykonane i zapisane),
- 3 — `UNKNOWN` (efekt mógł zajść; host nie powtarza) albo `NEEDS_HUMAN`
  (bramka judge: pewność poniżej progu, krok nie wykonany, exit 3 jak
  `UNKNOWN` — uwaga operatora, zero efektu),
- 4 — `FAILED`, `FAILED_STORE` albo `FAILED_BUDGET` (efekt nie zaszedł lub krok był błędem),
- 2 — błąd użycia, planu, profilu, pamięci albo providera (brak klucza,
  401/403; żaden efekt nie powstał).

Tryby pracy (T8a):

- jedno zadanie z argv (domyślnie, `--once` jawnie),
- `--stdin-tasks`: linia = zadanie; **wszystkie linie to jedna sesja**
  (ten sam `id`, jeden transkrypt, kroki dalej, historia z poprzednich tur)
  w tym samym workspace i z tym samym perimetrem; po każdym zadaniu
  `summary` (świadoma zmiana T8c — wcześniej każda linia miała nowe `id`),
- `--json-events`: stdout wyłącznie eventy kontraktu v3
  (`docs/contracts/events.md`), logi postępu na stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import events as events_mod
from . import consolidate as consolidate_mod
from . import hillclimb as hillclimb_mod
from . import init_templates as init_mod
from . import loop as loop_mod
from . import memory as memory_mod
from . import observe as observe_mod
from . import notify as notify_mod
from . import persona as persona_mod
from . import proactive as proactive_mod
from . import profiles as profiles_mod
from . import routing as routing_mod
from . import triggers as triggers_mod
from . import provider as provider_mod
from . import review as review_mod
from . import sessions as sessions_mod
from . import schedules as schedules_mod
from . import web as web_mod
from .mcp import McpClient, McpError
from .store import StoreError


def normalize_argv(argv: list[str]) -> list[str]:
    """`--resume <id>` → `--session <id>`; samo `--resume` zostaje recovery.

    Identyfikator sesji hosta zaczyna się od `s-`, więc zadanie zaczynające
    się od litery nie zostanie wzięte za sesję — stara składnia `--resume`
    bez argumentu działa dalej.
    """
    out: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--resume" and index + 1 < len(argv):
            candidate = argv[index + 1]
            if candidate.startswith("s-"):
                out.extend(["--session", candidate])
                index += 2
                continue
        out.append(token)
        index += 1
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ardntai-py",
        description="Walking skeleton hosta ArndtAI: plan + bramki + stan + trust core po MCP.",
    )
    parser.add_argument("-w", "--workspace", default=".", help="katalog roboczy zadania")
    parser.add_argument(
        "--bin",
        default=None,
        help="binarka trust core (domyslnie ARNDTAI_BIN albo app/target/debug/ardntai)",
    )
    parser.add_argument(
        "--max-steps", type=int, default=loop_mod.MAX_STEPS_DEFAULT, help="budzet krokow"
    )
    parser.add_argument(
        "--provider",
        choices=("mock", "openai"),
        default="mock",
        help="mock = plan deterministyczny (domyslnie); openai = realny model",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="raportuj przerwana sesje z .agent/resume (bez powtarzania efektu);"
        " `--resume <id>` to alias `--session <id>`",
    )
    parser.add_argument(
        "--session",
        default=None,
        metavar="ID",
        help="kontynuuj TE SAMA sesje (ten sam id, kolejna tura, kroki dalej)",
    )
    parser.add_argument(
        "--list-sessions",
        action="store_true",
        help="wypisz sesje hosta (id, zadanie, status, kroki, narzedzia);"
        " niczego nie tworzy",
    )
    parser.add_argument(
        "--json-sessions",
        action="store_true",
        help="jak --list-sessions, ale JSON (format czytany przez TUI)",
    )
    parser.add_argument(
        "--since-checkin",
        action="store_true",
        help="raport „praca przede mna” od .agent/last_checkin;"
        " zdarzenia/decyzje/wyniki + licznik tla; niczego nie tworzy",
    )
    parser.add_argument(
        "--checkin",
        action="store_true",
        help="przesun pointer .agent/last_checkin na teraz (jawne pokwitowanie)",
    )
    parser.add_argument(
        "--observe",
        default=None,
        metavar="ID",
        help="inspektor sesji (T29): metryki + os czasu + anomalie;"
        " tylko odczyt, nieznana sesja = exit 2",
    )
    parser.add_argument(
        "--observe-workspace",
        action="store_true",
        help="inspektor workspace (T29): agregat + lista sesji ze statusami;"
        " tylko odczyt",
    )
    prof = parser.add_mutually_exclusive_group()
    prof.add_argument(
        "--profile",
        default=None,
        help="profil agenta: profiles/<nazwa>.json w workspace (albo przyklady z repo)",
    )
    prof.add_argument(
        "--profile-file",
        default=None,
        help="jawna sciezka do pliku profilu JSON",
    )
    parser.add_argument(
        "--show-context",
        action="store_true",
        help="drukuj sekcje pamieci i licznik tokenow (bez wywolywania narzedzi)",
    )
    parser.add_argument(
        "--memory-budget",
        type=int,
        default=None,
        help="budzet pamieci w tokenach (domyslnie {})".format(
            memory_mod.DEFAULT_BUDGET_TOKENS
        ),
    )
    person = parser.add_mutually_exclusive_group()
    person.add_argument(
        "--persona",
        default=None,
        help="nazwa/sciezka karty w personality/ (wzgledem workspace albo repo)",
    )
    person.add_argument(
        "--persona-file",
        default=None,
        help="zaufane wejscie: jawna sciezka do karty JSON (bez containment)",
    )
    parser.add_argument(
        "--persona-budget",
        type=int,
        default=persona_mod.DEFAULT_BUDGET_TOKENS,
        help="budzet persony w tokenach (domyslnie {})".format(
            persona_mod.DEFAULT_BUDGET_TOKENS
        ),
    )
    parser.add_argument(
        "--routing-file",
        default=None,
        metavar="PLIK",
        help="zaufane wejscie: jawna sciezka do routing.json (bez containment);"
        " domyslnie <ws>/.agent/routing.json, brak pliku = dzisiejsze zachowanie",
    )
    parser.add_argument(
        "--budget-tokens",
        type=int,
        default=None,
        metavar="N",
        help="budzet sesji w tokenach (przebicie = FAILED_BUDGET ze wpisem);"
        " wazniejsze niz budget_tokens z routing.json",
    )
    parser.add_argument(
        "--judge-threshold",
        type=float,
        default=None,
        help="prog pewnosci bramki judge 0-1 (domyslnie {} albo judge.json / {})".format(
            loop_mod.judge_mod.DEFAULT_THRESHOLD, loop_mod.judge_mod.ENV_VAR
        ),
    )
    parser.add_argument(
        "--plan-json",
        default=None,
        help="jawny plan: [{\"tool\": \"fs.read\", \"args\": {...}}] (testy, bench)",
    )
    parser.add_argument(
        "--json", action="store_true", help="raport JSON zamiast linii tekstu"
    )
    parser.add_argument(
        "--json-events",
        action="store_true",
        help="stdout: jedna linia JSON {at,kind,data} na event; logi na stderr",
    )
    parser.add_argument(
        "--stdin-tasks",
        action="store_true",
        help="czytaj zadania liniami ze stdin i wykonuj po kolei; wszystkie linie"
        " to JEDNA sesja (kroki dalej, wspolna historia)",
    )
    parser.add_argument(
        "--tick",
        action="store_true",
        help="jeden przebieg regul proaktywnych z policies/ (dry-run);"
        " bez zadania i bez --once",
    )
    parser.add_argument(
        "--events",
        action="store_true",
        help="jeden przebieg zrodel zdarzen (inbox + watch): dry-run"
        " (co by odpalilo) albo z --run odpalenie sesji; bez demona",
    )
    parser.add_argument(
        "--watch",
        default=None,
        metavar="PLIK",
        help="z --events: plik logu do skanowania od zapisanego offsetu",
    )
    parser.add_argument(
        "--match",
        default=None,
        metavar="REGEX",
        help="z --events i --watch: regex wybierajacy linie-zdarzenia",
    )
    parser.add_argument(
        "--review-list",
        action="store_true",
        help="wypisz kolejke review (.agent/review.jsonl); nic nie wykonuje",
    )
    parser.add_argument(
        "--review-propose",
        default=None,
        metavar="JSON",
        help="dopisz propozycje do kolejki review:"
        " {\"tool\": ..., \"args\": {...}, \"expect\": {...}?,"
        " \"session\"?: ..., \"source\"?: ...}",
    )
    parser.add_argument(
        "--review-accept",
        default=None,
        metavar="ID",
        help="zaakceptuj propozycje i wykonaj: apply -> verify -> save",
    )
    parser.add_argument(
        "--review-reject",
        default=None,
        metavar="ID",
        help="odrzuc propozycje (brak efektu, wpis w transkrypcie)",
    )
    parser.add_argument(
        "--review-reason",
        default="",
        help=" powod decyzji (accept/reject), zapisany w kolejce i transkrypcie",
    )
    parser.add_argument(
        "--schedule-add",
        default=None,
        metavar="NAZWA",
        help="dodaj harmonogram: --schedule-add nazwa --every 3600|--at 08:00"
        " -- zadanie (zadanie `--tick` wola tick zamiast planu)",
    )
    parser.add_argument(
        "--schedule-list",
        action="store_true",
        help="wypisz harmonogramy; niczego nie tworzy (brak bazy = pusto)",
    )
    parser.add_argument(
        "--schedule-rm",
        default=None,
        metavar="NAZWA",
        help="usun harmonogram",
    )
    parser.add_argument(
        "--schedule-on",
        default=None,
        metavar="NAZWA",
        help="wlacz harmonogram",
    )
    parser.add_argument(
        "--schedule-off",
        default=None,
        metavar="NAZWA",
        help="wylacz harmonogram; `all` wylacza wszystkie i zatrzymuje --serve",
    )
    parser.add_argument(
        "--every",
        default=None,
        metavar="SEKUNDY",
        help="z --schedule-add: co ile sekund (>= 1)",
    )
    parser.add_argument(
        "--at",
        default=None,
        metavar="HH:MM",
        help="z --schedule-add: o ktorej lokalnie, raz dziennie",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="petla foreground: co 30 s odpala nalezne wpisy przez run_task;"
        " STOP (.agent/STOP) albo wylaczenie wszystkich konczy",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="z --tick: uruchom akcje trafionych regul jako sesje worker-*",
    )
    parser.add_argument(
        "--consolidate",
        action="store_true",
        help="auto-konsolidacja pamieci (T28): rollup transkryptow do"
        " memory/facts.md + archiwizacja sesji starszych niz --keep",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=None,
        metavar="N",
        help="z --consolidate: ile najnowszych sesji zostaje"
        " w .agent/transcripts (domyslnie 50)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="z --consolidate: pokaz co by dopisal/zarchiwizowal (liczby"
        " `fakty`/`archiwum` to kandydaci), zero zapisow",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="jedno zadanie z argv i wyjdz; nie czyta stdin (domyslne)",
    )
    parser.add_argument(
        "--criterion",
        action="append",
        default=None,
        metavar="SPEC",
        help="jawne kryterium progu (T23): file_contains:<sciezka>:<tekst> |"
        " file_matches:<sciezka>:<regex> | all(<spec>;...) | any(<spec>;...);"
        " wiele flag laczy sie koniunkcja; bez kryterium jedna proba",
    )
    parser.add_argument(
        "--init",
        nargs="?",
        const="",
        default=None,
        metavar="SZABLON",
        help="szablon startowy (T19): kopiuje templates/<SZABLON>/ do"
        " workspace bez nadpisywania; samo --init --list wypisuje dostepne",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="z --init: wypisz dostepne szablony (tylko z --init)",
    )
    parser.add_argument(
        "--notify-drain",
        action="store_true",
        help="dostarcz powiadomienia z .agent/outbox/notifications.log"
        " wybranym --backend (log/desktop/mail/all); idempotentny rerun",
    )
    parser.add_argument(
        "--backend",
        default="log",
        choices=("log", "desktop", "mail", "all"),
        help="z --notify-drain: ktorym kanalem dostarczyc (domyslnie log)",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=None,
        metavar="N",
        help="maks. liczba prob hill-climb (domyslnie 3); bez --criterion bez efektu",
    )
    parser.add_argument("--quiet", action="store_true", help="bez linii postepu (zostaje raport koncowy)")
    parser.add_argument("task", nargs="*", help="zadanie (gramatyka planu offline)")
    return parser


def _run_events(workspace, scan, decisions, watch_path, args, now, state) -> int:
    """Efekty `--events --run` (lock już wzięty, worker wykluczony).

    SUPPRESS dotyczy spawnów — kwarantanna złych plików do `failed/`
    idzie dalej (zły plik i tak nigdy nie odpala). Offset watcha awansuje
    zawsze, gdy nie ma suppress (także przy samych skipach), więc drugi
    skan nie powtarza zużytych linii.
    """
    # Kwarantanna z automatu: zły JSON / symlink / brak `task` nigdy nie
    # odpala, więc sprzątanie nie czeka na bramkę limitu.
    triggers_mod.consume_bad_files(workspace, scan.bad_files)
    suppressed = [d for d in decisions if d.verdict == "suppress"]
    for decision in decisions:
        if decision.verdict == "skip":
            print(
                "SKIP {} {}".format(
                    decision.candidate.source, decision.reason
                )
            )
            triggers_mod.append_log(
                workspace,
                source=decision.candidate.source,
                decision="skip",
                reason=decision.reason,
                digest=triggers_mod.event_hash(
                    decision.candidate.task, decision.candidate.payload
                ),
            )
    for truncated in scan.truncated:
        print("SKIP watch:{} truncated (ogon 1 MB)".format(truncated.name))
        triggers_mod.append_log(
            workspace,
            source="watch:{}".format(truncated.name),
            decision="skip",
            reason="truncated (ogon 1 MB)",
        )
    if suppressed:
        for decision in suppressed:
            print(
                "SUPPRESS {} {}".format(
                    decision.candidate.source, decision.reason
                )
            )
            triggers_mod.append_log(
                workspace,
                source=decision.candidate.source,
                decision="suppress",
                reason=decision.reason,
                digest=triggers_mod.event_hash(
                    decision.candidate.task, decision.candidate.payload
                ),
            )
        # Suppress to zero spawnów: offset stoi, pliki inboxu zostają —
        # kolejna minuta decyduje od nowa.
        return 0
    # Linie zużyte (fire/skip/zły plan/truncated) nie wracają w drugim skanie.
    if watch_path is not None:
        triggers_mod.advance_watch_offset(workspace, watch_path)
    fired = [d for d in decisions if d.verdict == "fire"]
    if not fired:
        if not scan.bad_files and not scan.truncated:
            print("brak zdarzen")
        return 0
    try:
        client = McpClient.spawn(workspace, Path(args.bin) if args.bin else None)
    except McpError as exc:
        message = "{}: {}".format(exc.code, exc.message)
        print("FAILED {}".format(message), file=sys.stderr)
        return 4
    exit_code = 0
    try:
        for decision in fired:
            candidate = decision.candidate
            digest = triggers_mod.event_hash(candidate.task, candidate.payload)
            try:
                plan = loop_mod.compile_plan(candidate.task)
            except loop_mod.PlanError as exc:
                print(
                    "SKIP {} zly plan: {}".format(candidate.source, exc),
                    file=sys.stderr,
                )
                triggers_mod.consume_candidate(workspace, candidate, digest)
                triggers_mod.append_log(
                    workspace, source=candidate.source, decision="skip",
                    reason="zly plan: {}".format(exc), digest=digest,
                )
                continue
            session_id = "event-{}-{}".format(digest[:8], now)
            try:
                outcome = loop_mod.run_task(
                    candidate.task,
                    workspace,
                    client=client,
                    plan=plan,
                    max_steps=args.max_steps,
                    out=lambda line: print(line, flush=True),
                    session_id=session_id,
                    trigger=triggers_mod.trigger_entry(candidate),
                )
            except (loop_mod.PlanError, StoreError, McpError) as exc:
                print("FAILED {}: {}".format(candidate.source, exc), file=sys.stderr)
                exit_code = 4
                continue
            triggers_mod.consume_candidate(workspace, candidate, digest)
            state = triggers_mod.mark_fired(state, digest, now)
            try:
                triggers_mod._save_state(workspace, state)
            except OSError as exc:
                print("FAILED events: nie zapisano stanu: {}".format(exc),
                      file=sys.stderr)
                exit_code = 4
            triggers_mod.append_log(
                workspace, source=candidate.source, decision="fire",
                session=session_id, digest=digest,
            )
            print("FIRE {} session={}".format(candidate.source, session_id))
            if outcome.exit_code != 0:
                exit_code = outcome.exit_code
    finally:
        client.shutdown()
    return exit_code
def _run_review(args, workspace: Path) -> int:
    """Tryb kolejki review (T21): lista / propozycja / accept / reject."""
    from .store import Store

    def show(entry: dict) -> None:
        if args.json:
            print(json.dumps(entry, ensure_ascii=False))
        else:
            for line in review_mod.render_lines([entry]):
                print(line)

    if args.review_list:
        try:
            entries = review_mod.load_entries(workspace)
        except review_mod.ReviewError as exc:
            print("FAILED review: {}".format(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(entries, ensure_ascii=False))
        else:
            for line in review_mod.render_lines(entries):
                print(line)
            if not entries:
                print("kolejka review pusta")
        return 0

    if args.review_propose is not None:
        try:
            data = json.loads(args.review_propose)
        except json.JSONDecodeError as exc:
            print("FAILED review: zly JSON: {}".format(exc), file=sys.stderr)
            return 2
        if not isinstance(data, dict):
            print("FAILED review: propozycja musi byc obiektem", file=sys.stderr)
            return 2
        import secrets as _secrets

        session = data.get("session") or ("s-" + _secrets.token_hex(8))
        try:
            entry = review_mod.propose(
                workspace,
                str(session),
                str(data.get("task") or session),
                data.get("tool"),
                data.get("args"),
                expect=data.get("expect"),
                source=str(data.get("source") or "manual"),
            )
        except review_mod.ReviewError as exc:
            print("FAILED review: {}".format(exc), file=sys.stderr)
            return 2
        show(entry)
        return 0

    if args.review_reject:
        try:
            entries = review_mod.load_entries(workspace)
            entry = review_mod.find(entries, args.review_reject)
            if entry is None:
                raise review_mod.ReviewError(
                    "kolejka review: nieznane id {!r}".format(args.review_reject)
                )
            log = loop_mod.SessionLog(
                workspace, str(entry.get("session_id") or "s-review"),
                secret=review_mod._review_secret(),
            )
            entry = review_mod.reject_with_note(
                workspace, args.review_reject, args.review_reason, log
            )
        except review_mod.ReviewError as exc:
            print("FAILED review: {}".format(exc), file=sys.stderr)
            return 2
        show(entry)
        return 0

    # --review-accept: jedyny tryb z efektem — potrzebny perimetr.
    # Polityka PRZED spawnem: zły konfig to exit 2 bez żadnych efektów.
    try:
        # Ta sama polityka co zwykła tura — z jawnym plikiem, gdy podano
        # `--routing-file` (zaufane wejście, jak `--persona-file`).
        policy = routing_mod.load_policy(workspace, explicit=args.routing_file)
    except routing_mod.RoutingError as exc:
        print("FAILED routing: {}".format(exc), file=sys.stderr)
        return 2
    try:
        client = McpClient.spawn(workspace, Path(args.bin) if args.bin else None)
    except McpError as exc:
        print("FAILED {}: {}".format(exc.code, exc.message), file=sys.stderr)
        return 4
    try:
        store = Store.for_workspace(workspace)
        result = review_mod.accept_and_run(
            workspace,
            args.review_accept,
            client=client,
            store=store,
            out=lambda line: None if args.json else print(line, flush=True),
            reason=args.review_reason,
            routing=policy,
        )
    except review_mod.ReviewError as exc:
        print("FAILED review: {}".format(exc), file=sys.stderr)
        return 2
    finally:
        client.shutdown()
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            "REVIEW {} status={} {}".format(
                result["id"], result["status"], result["reason"]
            )
        )
    if result["status"] == review_mod.DONE:
        return 0
    return 4


def _run_schedule(args, workspace: Path, task: str) -> int:
    """Tryby harmonogramu (T15): add / list / rm / on / off."""
    if args.schedule_list:
        entries = schedules_mod.list_schedules(workspace)
        if args.json:
            print(
                json.dumps(
                    [
                        {
                            "name": entry.name,
                            "kind": entry.kind,
                            "spec": entry.spec,
                            "task": entry.task,
                            "profile": entry.profile,
                            "enabled": entry.enabled,
                            "last_run": entry.last_run,
                        }
                        for entry in entries
                    ],
                    ensure_ascii=False,
                )
            )
        else:
            for line in schedules_mod.render_lines(entries):
                print(line)
            if not entries:
                print("brak harmonogramow")
        return 0

    if args.schedule_add:
        if not task.strip():
            print(
                "FAILED schedule: --schedule-add wymaga zadania po `--`",
                file=sys.stderr,
            )
            return 2
        try:
            kind, spec = schedules_mod.parse_spec(args.every, args.at)
            entry = schedules_mod.add_schedule(
                workspace,
                args.schedule_add,
                kind,
                spec,
                task.strip(),
                profile=args.profile,
            )
        except schedules_mod.ScheduleError as exc:
            print("FAILED schedule: {}".format(exc), file=sys.stderr)
            return 2
        if args.json:
            print(
                json.dumps(
                    {
                        "name": entry.name,
                        "kind": entry.kind,
                        "spec": entry.spec,
                        "task": entry.task,
                        "profile": entry.profile,
                        "enabled": entry.enabled,
                        "last_run": entry.last_run,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print("SCHED-ADD {} {}:{}".format(entry.name, entry.kind, entry.spec))
        return 0

    if args.schedule_rm:
        if task.strip():
            print(
                "FAILED schedule: --schedule-rm nie przyjmuje zadania",
                file=sys.stderr,
            )
            return 2
        try:
            schedules_mod.remove_schedule(workspace, args.schedule_rm)
        except schedules_mod.ScheduleError as exc:
            print("FAILED schedule: {}".format(exc), file=sys.stderr)
            return 2
        print("SCHED-RM {}".format(args.schedule_rm))
        return 0

    target = args.schedule_on or args.schedule_off
    if task.strip():
        print(
            "FAILED schedule: --schedule-on/off nie przyjmuje zadania",
            file=sys.stderr,
        )
        return 2
    try:
        changed = schedules_mod.set_enabled(
            workspace, target, args.schedule_on is not None
        )
    except schedules_mod.ScheduleError as exc:
        print("FAILED schedule: {}".format(exc), file=sys.stderr)
        return 2
    print(
        "SCHED-{} {} ({})".format(
            "ON" if args.schedule_on is not None else "OFF", target, changed
        )
    )
    return 0


def _run_consolidate(args, workspace: Path) -> int:
    """Tryb auto-konsolidacji (T28): fakty + cap archiwum, exit 0 takze pusto."""
    keep = consolidate_mod.DEFAULT_KEEP if args.keep is None else args.keep
    if keep < 0:
        print("FAILED consolidate: --keep nie moze byc ujemne", file=sys.stderr)
        return 2
    try:
        summary = consolidate_mod.consolidate_all(
            workspace, keep=keep, dry_run=args.dry_run
        )
    except ValueError as exc:
        print("FAILED consolidate: {}".format(exc), file=sys.stderr)
        return 2
    if summary.get("skipped"):
        print(
            "SKIP consolidate: locked (.agent/consolidate.lock, zero zapisow)"
        )
        return 0
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    else:
        prefix = "DRY-RUN " if args.dry_run else ""
        print(
            "{}konsolidacja: sesje={} fakty={} archiwum={} (keep={})".format(
                prefix,
                summary["sessions"],
                summary["facts"],
                len(summary["archived"]),
                keep,
            )
        )
        for session_id in summary["archived"]:
            print("{}archiwum: {}".format(prefix, session_id))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    argv = normalize_argv(list(argv) if argv is not None else sys.argv[1:])
    args = parser.parse_args(argv)

    # Szablon startowy (T19): osobny tryb jak `--tick` — kopia plikow,
    # zero stanu (`.agent` nie powstaje), zero efektow perimetru.
    if args.init is not None or args.list:
        if args.init is None:
            parser.error("--list dziala tylko z --init")
        if args.init and args.list:
            parser.error("--init <szablon> i --list wykluczaja sie")
        if not args.init and not args.list:
            parser.error("podaj szablon (--init <nazwa>) albo --init --list")
        task = " ".join(args.task).strip()
        if task:
            parser.error("--init nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--tick", args.tick),
            ("--events", args.events),
            ("--watch", args.watch is not None),
            ("--match", args.match is not None),
            ("--review-list", args.review_list),
            ("--review-propose", args.review_propose is not None),
            ("--review-accept", bool(args.review_accept)),
            ("--review-reject", bool(args.review_reject)),
            ("--review-reason", bool(args.review_reason)),
            ("--run", args.run),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
            ("--profile", bool(args.profile)),
            ("--profile-file", bool(args.profile_file)),
            ("--persona", bool(args.persona)),
            ("--persona-file", bool(args.persona_file)),
            ("--since-checkin", args.since_checkin),
            ("--checkin", args.checkin),
            ("--list-sessions", args.list_sessions),
            ("--json-sessions", args.json_sessions),
        ):
            if given:
                parser.error("--init nie laczy sie z {}".format(flag))
        if args.list:
            names = init_mod.list_templates()
            if args.json:
                print(json.dumps(names, ensure_ascii=False))
            else:
                for name in names:
                    print(name)
                if not names:
                    print("brak szablonow")
            return 0
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        try:
            copied = init_mod.init_workspace(args.init, workspace)
        except init_mod.InitError as exc:
            print("FAILED init: {}".format(exc), file=sys.stderr)
            return 2
        if args.json:
            print(
                json.dumps(
                    [
                        {"path": item.rel, "status": item.status}
                        for item in copied
                    ],
                    ensure_ascii=False,
                )
            )
        else:
            for item in copied:
                if item.status == "copied":
                    print("COPY {}".format(item.rel))
                elif item.status == "skipped-symlink":
                    print("SKIP {} (symlink, nie sledzimy)".format(item.rel))
                else:
                    print("SKIP {} (istnieje)".format(item.rel))
            if not copied:
                print("szablon {}: brak plikow".format(args.init))
        return 0

    # Lista sesji to operacja tylko do odczytu: bez eventów, bez `.agent`,
    # bez walidacji zadania. `--json-sessions` jest aliasem TUI.
    if args.list_sessions or args.json_sessions:
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        rows = sessions_mod.list_sessions(workspace)
        if args.json or args.json_sessions:
            print(
                json.dumps(
                    [
                        {
                            key: row.get(key)
                            for key in (
                                "id",
                                "task",
                                "started_at",
                                "status",
                                "steps",
                                "tool_calls",
                                "denied",
                                "turns",
                                "last_at",
                            )
                        }
                        for row in rows
                    ],
                    ensure_ascii=False,
                )
            )
        else:
            for line in sessions_mod.render_lines(rows):
                print(line)
        return 0

    # Inspektor obserwowalności (T29): czysty odczyt wobec sesji i bazy
    # (`.agent` nie powstaje na świeżym workspace; tryb read-only także
    # wobec żywego — zero `mkdir`, zero `INSERT`). Nie łączy się z niczym,
    # co planuje, wykonuje albo przesuwa stan.
    if args.observe is not None or args.observe_workspace:
        if args.observe and args.observe_workspace:
            parser.error("--observe i --observe-workspace wykluczaja sie")
        task = " ".join(args.task).strip()
        if task:
            parser.error("--observe/--observe-workspace nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--tick", args.tick),
            ("--events", args.events),
            ("--watch", args.watch is not None),
            ("--match", args.match is not None),
            ("--review-list", args.review_list),
            ("--review-propose", args.review_propose is not None),
            ("--review-accept", bool(args.review_accept)),
            ("--review-reject", bool(args.review_reject)),
            ("--review-reason", bool(args.review_reason)),
            ("--run", args.run),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
            ("--profile", bool(args.profile)),
            ("--profile-file", bool(args.profile_file)),
            ("--persona", bool(args.persona)),
            ("--persona-file", bool(args.persona_file)),
            ("--since-checkin", args.since_checkin),
            ("--checkin", args.checkin),
            ("--list-sessions", args.list_sessions),
            ("--json-sessions", args.json_sessions),
            ("--init", args.init is not None),
            ("--list", args.list),
        ):
            if given:
                parser.error("--observe/--observe-workspace nie laczy sie z {}".format(flag))
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        if args.observe_workspace:
            payload = observe_mod.summarize_workspace(workspace)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False))
            else:
                for line in observe_mod.render_workspace_lines(payload):
                    print(line)
            return 0
        try:
            payload = observe_mod.summarize_session(workspace, args.observe)
        except observe_mod.ObserveError as exc:
            print("FAILED session: {}".format(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            for line in observe_mod.render_session_lines(payload):
                print(line)
        return 0

    # Raport „praca przede mna" (T24): tylko odczyt wobec sesji (pointer to
    # zwykly plik ze znacznikiem czasu, nie sesja). `--checkin` to jawne
    # pokwitowanie — jedyny zapis to sam pointer.
    if args.since_checkin or args.checkin:
        from . import checkin as checkin_mod

        task = " ".join(args.task).strip()
        if task:
            parser.error("--since-checkin/--checkin nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--tick", args.tick),
            ("--run", args.run),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
        ):
            if given:
                parser.error("--since-checkin/--checkin nie laczy sie z {}".format(flag))
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        if args.since_checkin:
            payload = checkin_mod.report(workspace)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False))
            else:
                for line in checkin_mod.render_text(payload):
                    print(line)
        if args.checkin:
            stamp = checkin_mod.write_pointer(workspace)
            if args.json:
                print(json.dumps({"checkin": stamp}, ensure_ascii=False))
            else:
                print("checkin: {}".format(stamp))
        return 0

    task = " ".join(args.task).strip()

    if args.consolidate or args.keep is not None or args.dry_run:
        # Konsolidacja to osobny tryb (jak `--tick`): bez zadania, bez
        # perimetru, bez strumienia eventow. `--dry-run`/`--keep` tylko z nim.
        if not args.consolidate:
            parser.error("--keep/--dry-run dziala tylko z --consolidate")
        if task:
            parser.error("--consolidate nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--tick", args.tick),
            ("--events", args.events),
            ("--run", args.run),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
            ("--list-sessions", args.list_sessions),
            ("--json-sessions", args.json_sessions),
            ("--since-checkin", args.since_checkin),
            ("--checkin", args.checkin),
            ("--review-list", args.review_list),
            ("--review-propose", args.review_propose is not None),
            ("--review-accept", args.review_accept),
            ("--review-reject", args.review_reject),
        ):
            if given:
                parser.error("--consolidate nie laczy sie z {}".format(flag))
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        return _run_consolidate(args, workspace)

    if args.run and not args.tick and not args.events:
        parser.error("--run dziala tylko razem z --tick")
    review_mode = bool(
        args.review_list
        or args.review_propose is not None
        or args.review_accept
        or args.review_reject
    )
    if args.notify_drain or args.backend != "log":
        # Drain powiadomien (T26): osobny tryb jak `--tick`/review — nie
        # planuje zadania, nie startuje perimetru ani strumienia eventow.
        # `--backend` bez `--notify-drain` to blad uzycia (exit 2).
        if not args.notify_drain:
            parser.error("--backend dziala tylko z --notify-drain")
        if task:
            parser.error("--notify-drain nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--tick", args.tick),
            ("--events", args.events),
            ("--review-list", args.review_list),
            ("--review-propose", args.review_propose is not None),
            ("--review-accept", args.review_accept),
            ("--review-reject", args.review_reject),
            ("--since-checkin", args.since_checkin),
            ("--checkin", args.checkin),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
        ):
            if given:
                parser.error("--notify-drain nie laczy sie z {}".format(flag))
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        wanted = (
            list(notify_mod.ALL_BACKENDS)
            if args.backend == "all"
            else [args.backend]
        )
        try:
            summary = notify_mod.drain(workspace, wanted)
        except notify_mod.NotifyConfigError as exc:
            print("FAILED notify: {}".format(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(summary, ensure_ascii=False))
        return 0
    if review_mode:
        # Kolejka review to osobny tryb: jak `--tick`, nie planuje zadania
        # i nie startuje strumienia eventow. `--json` przelacza raport na JSON.
        if task:
            parser.error("flagi --review-* nie przyjmuja zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--tick", args.tick),
        ):
            if given:
                parser.error("flagi --review-* nie lacza sie z {}".format(flag))
        if args.review_accept and args.review_reject:
            parser.error("--review-accept i --review-reject wykluczaja sie")
        if args.review_reason and not (args.review_accept or args.review_reject):
            parser.error("--review-reason dziala tylko z --review-accept/--review-reject")
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        return _run_review(args, workspace)
    if args.tick:
        # Tick jest osobnym trybem: nie planuje zadania, nie tworzy strumienia
        # eventow i nie dotyka providera. Wszystko, co sugeruje zadanie,
        # jest bledem uzycia (exit 2), zanim powstanie jakikolwiek stan.
        if task:
            parser.error("--tick nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--events", args.events),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json", args.json),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
        ):
            if given:
                parser.error("--tick nie laczy sie z {}".format(flag))
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        try:
            result = proactive_mod.tick(
                workspace, run=args.run, provider=args.provider
            )
        except proactive_mod.PolicyError as exc:
            print("FAILED policies: {}".format(exc), file=sys.stderr)
            return 2
        return result.exit_code

    if args.events:
        # Zdarzenia zamiast człowieka (T20): inbox + watch, jeden przebieg.
        if task:
            parser.error("--events nie przyjmuje zadania w argv")
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--tick", args.tick),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json", args.json),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--list-sessions", args.list_sessions),
            ("--json-sessions", args.json_sessions),
            ("--profile", bool(args.profile)),
            ("--profile-file", bool(args.profile_file)),
            ("--persona", bool(args.persona)),
            ("--persona-file", bool(args.persona_file)),
        ):
            if given:
                parser.error("--events nie laczy sie z {}".format(flag))
        if (args.watch is None) != (args.match is None):
            parser.error("--watch i --match musza isc razem")
        if args.provider != "mock":
            parser.error("--events dziala tylko z --provider mock")
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        watch_path = None
        if args.watch is not None:
            # Containment: watch poza workspace to blad uzycia (exit 2),
            # zanim cokolwiek zostanie odczytane.
            try:
                watch_path = triggers_mod.resolve_watch(workspace, args.watch)
            except ValueError as exc:
                print("FAILED events: {}".format(exc), file=sys.stderr)
                return 2
            if not watch_path.is_file():
                print("blad: watch nie istnieje: {}".format(args.watch), file=sys.stderr)
                return 2
        if not triggers_mod.has_sources(workspace, watch=args.watch):
            print("brak zrodel (inbox ani watch)")
            return 0
        try:
            scan = triggers_mod.collect(
                workspace, watch=watch_path, match=args.match
            )
        except ValueError as exc:
            print("FAILED events: {}".format(exc), file=sys.stderr)
            return 2
        import time as _time

        now = int(_time.time())
        state = triggers_mod.load_state(workspace)
        decisions = triggers_mod.decide(scan.candidates, state, now)

        def _report_truncated() -> None:
            for truncated in scan.truncated:
                print(
                    "SKIP watch:{} truncated (ogon 1 MB)".format(truncated.name)
                )

        if not args.run:
            # Dry-run: tylko wydruk, zero zapisu (nawet `.agent` nie powstaje;
            # licznik limitu tez nie rosnie, wiec powtorka daje ten sam wynik).
            for path, reason in scan.bad_files:
                print("BAD {} {}".format(path.name, reason))
            _report_truncated()
            if not decisions and not scan.bad_files and not scan.truncated:
                print("brak zdarzen")
            for decision in decisions:
                if decision.verdict == "fire":
                    print(
                        "HIT {} task={!r}".format(
                            decision.candidate.source, decision.candidate.task
                        )
                    )
                elif decision.verdict == "suppress":
                    print(
                        "SUPPRESS {} {}".format(
                            decision.candidate.source, decision.reason
                        )
                    )
                else:
                    print(
                        "SKIP {} {}".format(
                            decision.candidate.source, decision.reason
                        )
                    )
            return 0
        # --run: odpalenie sesji. Worker nie odpala kolejnych zdarzen.
        if os.environ.get(proactive_mod.WORKER_ENV) == "1":
            print("events: pominiete (worker, zero spawnow)")
            return 0
        # Lock wspolbieznych przebiegow (jak proactive.lock w T13a): drugi
        # `--events --run` widzi `locked` i konczy z zerem spawnow.
        if not triggers_mod.acquire_lock(workspace):
            print("events: locked (.agent/events.lock, zero spawnow)")
            return 0
        try:
            return _run_events(
                workspace, scan, decisions, watch_path, args, now, state
            )
        finally:
            triggers_mod.release_lock(workspace)

    schedule_mode = bool(
        args.schedule_add
        or args.schedule_list
        or args.schedule_rm
        or args.schedule_on
        or args.schedule_off
    )
    if schedule_mode or args.serve:
        # Scheduler to osobny tryb: jak tick/review, nie planuje zadania
        # z argv (poza `--schedule-add`, gdzie task idzie po `--`).
        for flag, given in (
            ("--stdin-tasks", args.stdin_tasks),
            ("--resume", args.resume),
            ("--session", bool(args.session)),
            ("--plan-json", bool(args.plan_json)),
            ("--show-context", args.show_context),
            ("--json-events", args.json_events),
            ("--once", args.once),
            ("--tick", args.tick),
            ("--events", args.events),
            ("--run", args.run),
            ("--criterion", bool(args.criterion)),
            ("--max-attempts", args.max_attempts is not None),
            ("--since-checkin", args.since_checkin),
            ("--checkin", args.checkin),
        ):
            if given:
                parser.error(
                    "flagi --schedule-*/--serve nie lacza sie z {}".format(flag)
                )
        review_bits = (
            args.review_list,
            args.review_propose,
            args.review_accept,
            args.review_reject,
        )
        if any(review_bits):
            parser.error("flagi --schedule-*/--serve nie lacza sie z --review-*")
        if schedule_mode and args.serve:
            parser.error("--serve nie laczy sie z flagami --schedule-*")
        if args.serve and (args.every is not None or args.at is not None):
            parser.error("--every/--at wymagaja --schedule-add")
        workspace = Path(args.workspace).resolve()
        if not workspace.is_dir():
            print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
            return 2
        if schedule_mode:
            if args.every is not None or args.at is not None:
                if not args.schedule_add:
                    parser.error("--every/--at wymagaja --schedule-add")
            return _run_schedule(args, workspace, task)
        # --serve: petla foreground; zadania trzymaja harmonogramy.
        if task:
            parser.error("--serve nie przyjmuje zadania w argv")
        if os.environ.get(proactive_mod.WORKER_ENV) == "1":
            print("scheduler: pominiety (worker, zero spawnow)")
            return 0
        return schedules_mod.serve_forever(
            workspace,
            provider=args.provider,
            max_steps=args.max_steps,
            bin_path=Path(args.bin) if args.bin else None,
            out=lambda line: (
                None
                if args.quiet
                else print(line, flush=True)
            ),
        )

    if not task and not args.resume and not args.show_context and not args.stdin_tasks:
        parser.error("podaj zadanie, --stdin-tasks albo --resume")
    if args.stdin_tasks and task:
        parser.error("--stdin-tasks czyta zadania ze stdin; nie podawaj zadania w argv")
    if args.stdin_tasks and args.resume:
        parser.error("--stdin-tasks nie laczy sie z --resume")
    if args.resume and args.session:
        parser.error(
            "--resume (raport przerwanej sesji) nie laczy sie z --session <id>"
        )
    if args.json_events and args.json:
        parser.error("--json i --json-events wykluczaja sie (oba pisza raport na stdout)")
    if args.json_events and args.show_context:
        parser.error("--json-events nie laczy sie z --show-context")
    if args.once and args.stdin_tasks:
        parser.error("--once i --stdin-tasks wykluczaja sie")

    # Strumien eventow powstaje PRZED walidacja workspace: nawet blad startu
    # musi byc czytelny dla klienta (error + summary), a nie pusty stdout.
    events = events_mod.EventStream(
        (lambda line: print(line, flush=True)) if args.json_events else None
    )

    workspace = Path(args.workspace).resolve()
    if not workspace.is_dir():
        message = "workspace nie istnieje: {}".format(workspace)
        print("blad: {}".format(message), file=sys.stderr)
        events.failure(message)
        return 2

    # Kryterium progu (T23): jawne w zadaniu, nigdy zgadywane. Parsowanie jest
    # bez efektow (tylko skladnia + kompilacja regexu); ocena czyta pliki
    # workspace po kazdej probie. Bez `--criterion` jedna proba jak dawniej.
    if args.max_attempts is not None and args.max_attempts < 1:
        message = "criterion: --max-attempts musi byc >= 1"
        print("FAILED {}".format(message), file=sys.stderr)
        events.failure(message)
        return 2
    max_attempts = args.max_attempts if args.max_attempts is not None else 3
    criterion = None
    if args.criterion:
        try:
            criterion = hillclimb_mod.parse_criteria(args.criterion, workspace)
        except hillclimb_mod.CriterionError as exc:
            message = "criterion: {}".format(exc)
            print("FAILED {}".format(message), file=sys.stderr)
            events.failure(message)
            return 2

    # Kontynuacja sesji: nieznane `id` to błąd użycia (exit 2), zero efektu.
    # Historię odtwarzamy na starcie i po każdej turze (`load_history`), bo
    # transkrypt jest jedynym źródłem kontekstu dla kolejnej linii stdin.
    session_id = args.session
    history = None
    # Worker (T13a) dostaje `--session worker-<regula>-<epoch>` od `tick`.
    # Ta sesja jeszcze nie istnieje i nie ma historii — tworzymy ja pod tym
    # `id`, ale tylko gdy proces jest oznaczony przez rodzica jako worker.
    # Zwykly `--session` z literowka nadal konczy sie bledem uzycia.
    worker_new_session = False
    worker_env = os.environ.get(proactive_mod.WORKER_ENV) == "1"
    if worker_env and not session_id:
        message = "worker: wymagane --session {}".format(
            proactive_mod.WORKER_SESSION_PREFIX
        )
        print("FAILED session: {}".format(message), file=sys.stderr)
        events.failure("session: {}".format(message))
        return 2
    if session_id:
        # W env workera wolno uzyc tylko id z prefiksem `worker-`: to nie
        # furtka do tworzenia dowolnych sesji pod cudzym id.
        if worker_env and not session_id.startswith(
            proactive_mod.WORKER_SESSION_PREFIX
        ):
            message = "worker: session musi zaczynac sie od {}".format(
                proactive_mod.WORKER_SESSION_PREFIX
            )
            print("FAILED session: {}".format(message), file=sys.stderr)
            events.failure("session: {}".format(message))
            return 2
        if not sessions_mod.session_exists(workspace, session_id):
            if worker_env:
                worker_new_session = True
            else:
                message = "nieznana sesja: {}".format(session_id)
                print("FAILED session: {}".format(message), file=sys.stderr)
                events.failure("session: {}".format(message))
                return 2
        else:
            history = sessions_mod.load_history(workspace, session_id)
            if not args.json_events:
                print(
                    "RESUME session={} history={}".format(session_id, len(history)),
                    file=sys.stderr,
                    flush=True,
                )

    def emit(line: str) -> None:
        if not args.quiet:
            # W trybie eventow stdout jest zarezerwowany na JSON; logi na stderr.
            print(line, file=sys.stderr if args.json_events else sys.stdout, flush=True)

    if criterion is not None:
        emit("CRITERION {} max_attempts={}".format(criterion.name, max_attempts))

    try:
        if args.profile_file:
            profile = profiles_mod.load_profile(Path(args.profile_file))
        elif args.profile:
            profile = profiles_mod.load_profile_by_name(args.profile, workspace)
        else:
            profile = None
    except profiles_mod.ProfileError as exc:
        print("FAILED profile: {}".format(exc), file=sys.stderr)
        events.failure("profile: {}".format(exc))
        return 2
    if profile is not None:
        emit(
            "PROFILE {} tools={} memory={}".format(
                profile.name, ",".join(profile.tools), profile.memory
            )
        )

    # Routing T18: brak pliku = dzisiejsze zachowanie; zły plik = exit 2.
    try:
        policy = routing_mod.load_policy(
            workspace, explicit=args.routing_file, profile=profile
        )
    except routing_mod.RoutingError as exc:
        print("FAILED routing: {}".format(exc), file=sys.stderr)
        events.failure("routing: {}".format(exc))
        return 2
    if args.budget_tokens is not None and args.budget_tokens < 1:
        message = "routing: --budget-tokens musi byc >= 1"
        print("FAILED {}".format(message), file=sys.stderr)
        events.failure(message)
        return 2

    # Karta persony (T6). `--persona` jest zawierana w personality/;
    # `--persona-file` to zaufane wejscie. Domyslna karta pochodzi z repo,
    # zeby agent nie przepisal sobie persony plikiem w workspace.
    card = None
    card_path = None
    try:
        if args.persona_file:
            card_path = Path(args.persona_file)
            card = persona_mod.load_card(card_path)
        elif args.persona:
            card_path = persona_mod.resolve_card_path(args.persona, workspace)
            card = persona_mod.load_card(card_path)
        else:
            card_path = persona_mod.default_card_path()
            if card_path is not None:
                card = persona_mod.load_card(card_path)
    except persona_mod.CardError as exc:
        print("FAILED persona: {}".format(exc), file=sys.stderr)
        events.failure("persona: {}".format(exc))
        return 2

    # Dowod pamieci bez zadnego efektu: sekcje + licznik tokenow. Zadna
    # binarka nie jest potrzebna, bo plan deterministyczny nic nie wola.
    if args.show_context:
        level = profile.memory if profile is not None else "lite"
        budget = (
            args.memory_budget
            if args.memory_budget is not None
            else memory_mod.DEFAULT_BUDGET_TOKENS
        )
        try:
            sections = memory_mod.context_sections(
                task, workspace, level=level, budget=budget
            )
        except memory_mod.MemoryError as exc:
            print("FAILED memory: {}".format(exc), file=sys.stderr)
            return 2
        used = sum(section.tokens for section in sections)
        print(
            "CONTEXT level={} budget={} used={} sections={}".format(
                level, budget, used, len(sections)
            )
        )
        for section in sections:
            print(
                "SECTION {} priority={} tokens={}".format(
                    section.name, section.priority, section.tokens
                )
            )
            print(section.text)
        if card is None:
            print("PERSONA none")
        else:
            try:
                persona_sections = card.sections(
                    task,
                    args.persona_budget,
                )
            except persona_mod.CardError as exc:
                print("FAILED persona: {}".format(exc), file=sys.stderr)
                return 2
            persona_used = sum(section.tokens for section in persona_sections)
            print(
                "PERSONA card={} budget={} used={} sections={}".format(
                    card_path, args.persona_budget, persona_used, len(persona_sections)
                )
            )
            for section in persona_sections:
                print(
                    "PERSONA_SECTION {} priority={} tokens={}".format(
                        section.name, section.priority, section.tokens
                    )
                )
                print(section.text)
        show_route = routing_mod.resolve_for_task(
            policy, task, None, critical=bool(args.criterion)
        )
        show_budget = (
            args.budget_tokens
            if args.budget_tokens is not None
            else policy.budget_tokens
        )
        print(
            "ROUTING kind={} provider={} model={} reason={}".format(
                show_route.kind, show_route.provider, show_route.model,
                show_route.reason,
            )
        )
        print(
            "USAGE tokens=0 cost=0.0 budget={} model={}".format(
                show_budget if show_budget is not None else "none",
                show_route.model,
            )
        )
        return 0

    if args.provider == "openai" and args.plan_json:
        print(
            "FAILED plan: --plan-json nie laczy sie z --provider openai",
            file=sys.stderr,
        )
        return 2

    chat_provider = None
    provider_secret = None
    if args.provider == "openai" and not args.resume:
        try:
            config = provider_mod.ProviderConfig.from_env()
        except provider_mod.ProviderConfigError as exc:
            print("FAILED provider: {}".format(exc), file=sys.stderr)
            events.failure("provider: {}".format(exc))
            return 2
        # Klucz nie moze trafic do env dziecka (perimetr MCP). Auth file i tak
        # nie jest w env; zmienna z kluczem jest usuwana tu i w mcp.py.
        provider_secret = config.api_key
        events.secret = provider_secret
        os.environ.pop(provider_mod.ENV_KEY, None)
        chat_provider = provider_mod.ChatProvider(config)
        chat_provider.profile = profile
        emit("PROVIDER openai model={} base={}".format(config.model, config.base_url))

    # Fallback T18: tańszy provider na błąd primary (RAZ retry, potem FAILED).
    # Mock nigdy nie wymaga klucza ani sieci — zawsze dostępny offline.
    fallback_provider = None
    if chat_provider is not None and policy.fallback is not None:
        try:
            fallback_provider = routing_mod.build_provider(policy.fallback)
        except provider_mod.ProviderConfigError as exc:
            message = "routing: fallback: {}".format(exc)
            print("FAILED {}".format(message), file=sys.stderr)
            events.failure(message)
            return 2
        emit(
            "FALLBACK provider={} model={}".format(
                policy.fallback.get("provider", "mock"),
                policy.fallback.get("model", "mock"),
            )
        )

    if card is not None and not args.stdin_tasks:
        try:
            persona_sections = card.sections(
                task,
                args.persona_budget,
            )
        except persona_mod.CardError as exc:
            print("FAILED persona: {}".format(exc), file=sys.stderr)
            events.failure("persona: {}".format(exc))
            return 2
        emit(
            "PERSONA card={} sections={} tokens={}".format(
                card_path,
                len(persona_sections),
                sum(section.tokens for section in persona_sections),
            )
        )

    try:
        plan = loop_mod.parse_plan_json(args.plan_json) if args.plan_json else None
    except loop_mod.PlanError as exc:
        print("FAILED plan: {}".format(exc), file=sys.stderr)
        events.failure("plan: {}".format(exc))
        return 2

    # W trybie jednego zadania plan powstaje PRZED startem perimetru: zly plan
    # nie tworzy `.agent/state.db`. W trybie stdin linia jest walidowana po
    # kolei, bo zadania przychodza w trakcie pracy.
    if (
        plan is None
        and not args.resume
        and chat_provider is None
        and not args.stdin_tasks
    ):
        try:
            plan = loop_mod.compile_plan(task)
        except loop_mod.PlanError as exc:
            print("FAILED plan: {}".format(exc), file=sys.stderr)
            events.failure("plan: {}".format(exc))
            return 2
        # T27: plan z web.fetch wymaga poprawnego `.agent/web.json` PRZED
        # startem perimetru (zly JSON/ksztalt to exit 2, brak pliku to legalna
        # "siec zamknieta" — perimetr odmowi krokiem DENIED).
        try:
            web_mod.ensure_config_for_plan(workspace, plan)
        except web_mod.WebConfigError as exc:
            print("FAILED web: {}".format(exc), file=sys.stderr)
            events.failure("web: {}".format(exc))
            return 2

    try:
        client = McpClient.spawn(workspace, Path(args.bin) if args.bin else None)
    except McpError as exc:
        message = "{}: {}".format(exc.code, exc.message)
        print("FAILED {}".format(message), file=sys.stderr)
        events.failure(message)
        return 4

    def task_lines():
        """Zadania w kolejnosci: argv (jedno) albo linie stdin (na zywo)."""
        if not args.stdin_tasks:
            yield task
            return
        for raw in sys.stdin:
            text = raw.strip()
            if text:
                yield text

    exit_code = 0
    executed = 0
    current_session = session_id
    current_history = history
    # Pierwsza linia stdin z jawnym `--session` kontynuuje istniejącą sesję;
    # kolejne linie zawsze kontynuują sesję założoną przez pierwszą.
    continue_session = session_id is not None and not worker_new_session
    try:
        # Stdin jest czytany leniwie: zadanie startuje po swojej linii, bez
        # czekania na EOF. Kazde zadanie konczy sie `summary` (T8a).
        for current in task_lines():
            executed += 1
            # T12: transkrypt jest związany z sesją poprzedniego zadania;
            # odłącz go, zanim walidacja planu mogłaby dopisać błąd do
            # cudzego pliku.
            events.unbind_transcript()
            task_plan = plan
            if task_plan is None and not args.resume and chat_provider is None:
                try:
                    task_plan = loop_mod.compile_plan(current)
                except loop_mod.PlanError as exc:
                    print("FAILED plan: {}".format(exc), file=sys.stderr)
                    events.failure("plan: {}".format(exc))
                    exit_code = 2
                    continue
            # T27: jak wyzej, dla planow z argv i stdin (w tym --plan-json).
            try:
                web_mod.ensure_config_for_plan(workspace, task_plan)
            except web_mod.WebConfigError as exc:
                print("FAILED web: {}".format(exc), file=sys.stderr)
                events.failure("web: {}".format(exc))
                exit_code = 2
                continue

            events.start_task()
            try:
                task_route = routing_mod.resolve_for_task(
                    policy, current, task_plan,
                    critical=criterion is not None,
                )
                if (
                    chat_provider is not None
                    and task_route.provider == "openai"
                    and task_route.model
                    and getattr(getattr(chat_provider, "config", None), "model", None)
                    and chat_provider.config.model != task_route.model
                ):
                    from dataclasses import replace as _replace

                    chat_provider.config = _replace(
                        chat_provider.config, model=task_route.model
                    )
                    emit("ROUTING kind={} model={}".format(
                        task_route.kind, task_route.model))
                outcome = loop_mod.run_task(
                    current,
                    workspace,
                    client=client,
                    plan=task_plan,
                    max_steps=args.max_steps,
                    resume=args.resume,
                    profile=profile,
                    provider=chat_provider,
                    card=card,
                    memory_level=profile.memory if profile is not None else "lite",
                    memory_budget=(
                        args.memory_budget
                        if args.memory_budget is not None
                        else memory_mod.DEFAULT_BUDGET_TOKENS
                    ),
                    persona_budget=args.persona_budget,
                    out=emit,
                    events=events,
                    session_id=current_session,
                    history=current_history,
                    continue_session=continue_session,
                    judge_threshold=args.judge_threshold,
                    criterion=criterion,
                    max_attempts=max_attempts,
                    routing=policy,
                    budget_tokens=args.budget_tokens,
                    route=task_route,
                    fallback_provider=fallback_provider,
                )
            except loop_mod.PlanError as exc:
                print("FAILED plan: {}".format(exc), file=sys.stderr)
                events.failure("plan: {}".format(exc))
                return 2
            except provider_mod.ProviderAuthError as exc:
                message = provider_mod.redact(str(exc), provider_secret)
                print("FAILED provider: {}".format(message), file=sys.stderr)
                # Pętla mogła już zapisać `error` w transkrypcie przed
                # `task_end`; wtedy zostaje tylko `summary` (T12).
                events.failure(
                    "provider: {}".format(message),
                    emit_error=not getattr(exc, "host_error_emitted", False),
                )
                return 2
            except StoreError as exc:
                message = "FAILED_STORE {}".format(exc)
                print(message, file=sys.stderr)
                events.failure(message, "FAILED_STORE")
                return 4
            except McpError as exc:
                message = "{}: {}".format(exc.code, exc.message)
                print("FAILED {}".format(message), file=sys.stderr)
                events.failure(message)
                return 4

            events.summary(outcome)
            if args.json and not args.json_events:
                print(json.dumps(outcome.as_dict(), ensure_ascii=False, indent=2))
            if outcome.exit_code != 0:
                exit_code = outcome.exit_code
            # Jedno okno TUI = jedna sesja: kolejna linia stdin kontynuuje
            # tę samą sesję (kroki dalej, jeden transkrypt), a nie tworzy
            # nowej z nowym `id`. Historia jest odtwarzana po KAŻDEJ turze,
            # więc druga linia widzi kontekst pierwszej (T8c review).
            current_session = outcome.session_id
            current_history = sessions_mod.load_history(workspace, current_session)
            continue_session = True

        if args.stdin_tasks and executed == 0:
            print("FAILED plan: brak zadan na stdin", file=sys.stderr)
            events.failure("plan: brak zadan na stdin")
            return 2
    finally:
        client.shutdown()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
