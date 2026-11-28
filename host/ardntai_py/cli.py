"""CLI hosta: `python3 host/run.py -w <ws> "write a.txt :: alfa; read a.txt"`.

Kody wyjścia:

- 0 — `DONE` (wszystkie kroki wykonane i zapisane),
- 3 — `UNKNOWN` (efekt mógł zajść; host nie powtarza),
- 4 — `FAILED`, `FAILED_STORE` albo `FAILED_BUDGET` (efekt nie zaszedł lub krok był błędem),
- 2 — błąd użycia, planu, profilu, pamięci albo providera (brak klucza,
  401/403; żaden efekt nie powstał).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import loop as loop_mod
from . import memory as memory_mod
from . import persona as persona_mod
from . import profiles as profiles_mod
from . import provider as provider_mod
from .mcp import McpClient, McpError
from .store import StoreError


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
        help="raportuj przerwana sesje z .agent/resume (bez powtarzania efektu)",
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
        "--plan-json",
        default=None,
        help="jawny plan: [{\"tool\": \"fs.read\", \"args\": {...}}] (testy, bench)",
    )
    parser.add_argument(
        "--json", action="store_true", help="raport JSON zamiast linii tekstu"
    )
    parser.add_argument(
        "--quiet", action="store_true", help="bez linii postepu (zostaje raport koncowy)"
    )
    parser.add_argument("task", nargs="*", help="zadanie (gramatyka planu offline)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    task = " ".join(args.task).strip()
    if not task and not args.resume and not args.show_context:
        parser.error("podaj zadanie albo --resume")

    workspace = Path(args.workspace).resolve()
    if not workspace.is_dir():
        print("blad: workspace nie istnieje: {}".format(workspace), file=sys.stderr)
        return 2

    try:
        if args.profile_file:
            profile = profiles_mod.load_profile(Path(args.profile_file))
        elif args.profile:
            profile = profiles_mod.load_profile_by_name(args.profile, workspace)
        else:
            profile = None
    except profiles_mod.ProfileError as exc:
        print("FAILED profile: {}".format(exc), file=sys.stderr)
        return 2
    if profile is not None:
        print(
            "PROFILE {} tools={} memory={}".format(
                profile.name, ",".join(profile.tools), profile.memory
            ),
            flush=True,
        )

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
        return 0

    lines: list[str] = []

    def emit(line: str) -> None:
        lines.append(line)
        if not args.quiet:
            print(line, flush=True)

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
            return 2
        # Klucz nie moze trafic do env dziecka (perimetr MCP). Auth file i tak
        # nie jest w env; zmienna z kluczem jest usuwana tu i w mcp.py.
        provider_secret = config.api_key
        os.environ.pop(provider_mod.ENV_KEY, None)
        chat_provider = provider_mod.ChatProvider(config)
        chat_provider.profile = profile
        emit("PROVIDER openai model={} base={}".format(config.model, config.base_url))

    if card is not None:
        try:
            persona_sections = card.sections(
                task,
                args.persona_budget,
            )
        except persona_mod.CardError as exc:
            print("FAILED persona: {}".format(exc), file=sys.stderr)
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
        return 2

    if plan is None and not args.resume and chat_provider is None:
        try:
            plan = loop_mod.compile_plan(task)
        except loop_mod.PlanError as exc:
            print("FAILED plan: {}".format(exc), file=sys.stderr)
            return 2

    try:
        client = McpClient.spawn(workspace, Path(args.bin) if args.bin else None)
    except McpError as exc:
        print("FAILED {}: {}".format(exc.code, exc.message), file=sys.stderr)
        return 4

    try:
        outcome = loop_mod.run_task(
            task,
            workspace,
            client=client,
            plan=plan,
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
        )
    except loop_mod.PlanError as exc:
        print("FAILED plan: {}".format(exc), file=sys.stderr)
        return 2
    except provider_mod.ProviderAuthError as exc:
        print(
            "FAILED provider: {}".format(
                provider_mod.redact(str(exc), provider_secret)
            ),
            file=sys.stderr,
        )
        return 2
    except StoreError as exc:
        print("FAILED_STORE {}".format(exc), file=sys.stderr)
        return 4
    finally:
        client.shutdown()

    if args.json:
        print(json.dumps(outcome.as_dict(), ensure_ascii=False, indent=2))
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
