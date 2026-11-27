# 01 — Krajobraz agentów: co istnieje i co pokrywa potrzeby ArndtAi

17 projektów (19 nazw; AutoGen/AG2 i LangChain/LangGraph łączone).
**[W]** zweryfikowane, **[T]** producent, **[?]** niezweryfikowane.

## Werdykt

Żaden nie pokrywa 80% potrzeb w jednym produkcie: najlepsze zamykają trzy z czterech.
„Kompan z pamięcią i osobowością” to Letta Code i Hermes Agent; „gwarancja po crashu” to Agno
(`max_attempts=1`) i LangGraph (checkpointer), ale bez osobowości i TUI. Budowanie runtime
nie ma sensu — sens ma wąski „rdzeń zaufania” (at-most-once, audyt, Pass^k) pod pythonowym loopem.
Unikalne w ArndtAi jest *połączenie*: lokalne binarium + krokowe SQLite + bramki default-deny + Pass^k
z rollbackiem; osobno każdy już istnieje.

## Tabela 1 — runtime, trwałość, uprawnienia

| Projekt | Runtime | Local-first | Po crashu | Bramki / zgody |
|---|---|---|---|---|
| **Letta Code** (ex-MemGPT) | TS/Node | tak, **Cloud domyślny** **[W]** | bloki + MemFS (git); recovery **[?]** | permissions, auto-allow/deny, hooks **[W]** |
| **LangGraph** | Python, JS | tak | checkpointer (SQLite/Postgres), resume od super-step; efekt w węźle może się powtórzyć **[W]** | `interrupt`/HITL, edycja stanu; brak kolejki **[W]** |
| **PydanticAI** + Harness | Python | tak | durable execution, historia; bez deklaracji at-most-once **[W]** | tool approval, guardrails **[W]** |
| **OpenAI Agents SDK** | Python, TS | tak | Sessions (SQLite/Redis/Postgres/Mongo), wznowienie; historia, nie efekty **[W]** | `interruptions` + approve, guardrails **[W]** |
| **smolagents** | Python | tak | brak checkpointu; `agent.memory` = wiadomości biegu **[W]** | brak; sandbox E2B/Docker **[W]** |
| **Agno** | Python | tak / AgentOS | **durable queue**: job przed `202`, lease+heartbeat, `max_attempts=1` → run fails visibly, bez powtórki; brak ledżera efektów **[W]** | approvals, HITL continuations, RBAC **[W]** |
| **CrewAI** | Python | tak | checkpointing + pamięć **[T]** | human input, guardrails **[T]** |
| **AG2** (AutoGen) | Python | tak | brak durable; `MemoryStream` **[T]** | `hitl_hook` **[W]** |
| **Google ADK** | Python (+4) | tak; Vertex opcjonalnie | session/memory services, wznawialne workflow **[W]** | tool confirmation (HITL) **[W]** |
| **Semantic Kernel** → **MAF** | C#, Python, Java | tak | wątki/sesje; brak rejestru kroków **[T]** | filtry, approve **[T]** |
| **OpenHands** | Python + TS | tak / Docker | konwersacje trwałe, sandbox; brak step-ledżera **[T]** | confirmation mode, analyzer **[T]** |
| **OpenCode** | TS/Bun | tak | sesje lokalne, resume; SIGKILL w tool call **[?]** | `allow`/`ask`/`deny` per akcja i zasób **[W]** |
| **Claude Code** + SDK | TS, Python SDK | lokalne wykonanie, model w chmurze | sesje, resume, checkpointy/rewind; nie transakcyjny ledżer **[T]** | permission modes, allow/deny rules, hooks **[W]** |
| **Hermes Agent** | Python | tak | `state.db` WAL, session recovery, checkpointy **[W]**; at-most-once per krok **[?]** | `smart`/`manual`/`off`, blocklist, deny rules, fail-closed **[W]** |
| **OpenClaw** | TS/Node | tak (gateway) | stan wersjonowany, migracje **[W]**; at-most-once **[?]** | **policy as code**, approval bindings, pairing; sandbox **off default** **[W]** |
| **Kilo Code** | TS | tak (IDE/CLI) | historia, checkpointy **[T]** | prompty + `--auto`, deny rules **[W]** |
| **pi** | TS/Node | tak | `pi-durable` **[T]** | brak; „containerize or sandbox” **[W]** |

## Tabela 2 — pamięć, osobowość, specjalizacja, UI, dojrzałość

| Projekt | Pamięć (ewaluacja) | Osobowość / rola | Specjalizacja | Rozszerzalność | UI | Dystrybucja | ★ / release |
|---|---|---|---|---|---|---|---|
| Letta Code | bloki, dreaming, MemFS; **brak gate'a pamięci** **[W]** | tożsamość + samomodyfikacja **[W]** | subagenty **[W]** | skills, hooks, MCP **[W]** | CLI/TUI, web | npm, uv | 3,9k; v0.34.72 |
| LangGraph | checkpointer + Store; LangSmith eval **[W]** | brak first-class | subgrafy, supervisor | tools, MCP | Studio/Server | pip, npm | 45,5k; cli 0.4.44 |
| PydanticAI | memory; **Pydantic Evals** **[W]** | instrukcje/profil | sub-agents, `Coder` | capabilities, MCP | Pax TUI | pip/uv | 21,4k; v2.76.0 |
| OpenAI SDK | historia + kompakcja **[W]** | instrukcje | handoffs, agents-as-tools | MCP | brak (REPL) | pip, npm | 30,9k; v0.26.0 |
| smolagents | tylko w biegu **[W]** | instrukcje | managed agents | Hub, MCP | Gradio | pip | 30,6k; v1.26.0 |
| Agno | sessions + memories + knowledge **[W]** | nazwa/rola/instrukcje | teams, workflows | tools, MCP, API | AgentOS web | pip | 43,3k; v3.2.1 |
| CrewAI | short/long/entity **[T]** | **role/goal/backstory** **[W]** | crews, delegacja | tools, MCP/A2A | AMP cloud | pip | 61,3k; 1.15.45 |
| AG2 | MemoryStream + knowledge **[W]** | system message | group-chat | MCP, middleware | playground | pip | 5,1k; v1.3.4 (AutoGen: **archived**, 62k) |
| Google ADK | session + Memory Bank; **`adk eval`** **[W]** | instrukcje; Agent Config | hierarchie, Task API | MCP, OpenAPI | ADK Web | pip | 22,4k; v2.15.1 |
| Sem. Kernel | vector connectors **[T]** | persona | agents + processes | plugins, MCP/A2A | brak | NuGet, pip | 28,8k; **→ MAF 1.0** |
| OpenHands | condenser + mikroagenci **[T]** | mikroagenci | delegacja | MCP, skills | web | Docker, npm | 94,5k; v1.46.0 |
| OpenCode | AGENTS.md + historia **[W]** | **markdown: prompt, model, permissions** **[W]** | primary/subagent/all | MCP, skills, plugins | TUI, desktop, web | npm, brew | 229,6k; v1.19.6 |
| Claude Code | CLAUDE.md + `memory` subagenta **[W]** | subagent markdown **[W]** | subagenty, teams, background | plugins, skills, MCP, hooks **[W]** | TUI, IDE, web | native, npm | 157,3k; v2.1.332 |
| Hermes | MEMORY/USER.md, FTS5, Honcho, curator **[W]** | **SOUL.md** **[W]** | profile, `delegate_task` **[W]** | skills, plugins, MCP **[W]** | CLI, TUI, desktop, web, 21 kanałów | curl, Docker, Nix | 266,6k; v0.23.4 |
| OpenClaw | memory + dreaming + provenance **[W]** | profil agenta **[T]** | subagenty; Claude/Codex jako pluginy **[W]** | ~150 entrypoints, skills, MCP, A2A **[W]** | Control UI, TUI | npm, curl | 395,4k; 2026.11.10 |
| Kilo Code | memory bank **[T]** | custom modes | tryby, marketplace | agenci, skills, MCP, plugins | VS Code, JetBrains, CLI | marketplace | 28,1k; v7.8.40; licencja **[?]** |
| pi | sesja + kompakcja **[T]** | prompt/pakiety | **brak subagentów** **[W]** | extensions, skills, packages **[W]** | TUI, RPC, SDK | npm, curl | 124,3k; push 27.11 |

## Trzy najlepsze dopasowania

**1. Hermes Agent — 3,5/4.** Jako jedyny ma naraz: TUI, pamięć (`MEMORY.md`/`USER.md`, FTS5, streszczenia),
osobowość `SOUL.md`, skille `SKILL.md`, subagentów `delegate_task`, proaktywność (cron, heartbeats)
i zgody (`smart/manual/off`, blocklista, deny rules, fail-closed). Jest pythonowy (potrzeba nr 4).
Brak krokowego at-most-once i eval gate'a pamięci. **[W]** docs, **[?]** crash.

**2. Letta Code — najlepsza tożsamość.** Bloki pamięci przepisywane przez agenta, dreaming, MemFS w gicie,
permissions, subagenty, skills, crony. Jedyny, w którym „kompan, który ewoluuje” jest produktem.
Minusy: Cloud domyślny, TypeScript, brak recovery i eval.

**3. Agno — najlepsze gwarancje.** Durable queue mówi wprost: job przed `202`, lease+heartbeat,
`max_attempts=1` → „crashed run fails visibly, never re-executes”, fencowanie prób, idempotency keys.
Nie jest kompanem: brak SOUL-a i TUI, pamięć platformowa.

## Czego nikt nie pokrywa

1. **At-most-once po SIGKILL na poziomie efektu, dowiedzione testem.** Tylko Agno deklaruje równoważną
   semantykę — i przyznaje: „does not keep a side-effect ledger”. Nikt nie łączy tego z lokalnym binarium.
2. **Bramki + kolejka zgód + ślad decyzji** (`proposed → denied → executed`). Claude Code/OpenCode mają
   polityki, Hermes zgody, Agno approvals — żaden nie ma tego jako kontraktu pierwszej klasy.
3. **Ewaluacja pamięci długoterminowej.** ADK, Pydantic Evals i LangSmith mierzą zadania, nie prawdziwość
   pamięci. Letta bada temat, ale nie ma gate'a.
4. **Osobowość + specjalizacja + proaktywność + lokalność bez chmury.** Letta idzie w chmurę, Hermes nie ma
   gwarancji transakcyjnych, OpenClaw nie jest kompanem. Nikt nie ma też kontraktu przekazania
   kompan → wykonawca (budżet, zgody, dowód).

## Co to znaczy dla ArndtAi

1. **Nie buduj pamięci od nowa.** Skopiuj model: bloki + dreaming (Letta) albo MEMORY/USER + FTS5 (Hermes).
   `lite/pro/ultra` to dobra taksonomia, ale `graph.md` nikt nie generuje — deklaracja, nie pamięć.
2. **Nie buduj zgód od nowa.** Dwa tryby (`always-approve`/`ask`) vs `allow/ask/deny` per akcja i zasób
   w OpenCode/Claude Code. Tydzień pracy, a domyka „większą konfigurowalność”.
3. **Postaw na zaufanie.** Skoro pamięć i osobowość są w Hermesie/Letce, wartość ArndtAi to wykonawca,
   któremu udowodnisz brak powtórzenia efektu: SIGKILL na wszystkich narzędziach, ledżer efektów, audyt.
4. **Python core + Rust perimeter bez przepisywania.** Perimetr mówi line-delimited JSON-RPC
   (`docs/contracts/mcp.md`) — wystaw go jako serwer MCP, a pythonowy loop (PydanticAI lub `AIAgent`
   Hermesa) jako klienta. ADR-004 nowelizuj, nie łam.
5. **Specjalizacja to standard.** `SKILL.md` = agentskills.io; agenci = markdown z frontmatterem;
   subagenty jak w OpenCode: świeży kontekst, własne permissions, raport do rodzica.

## Czego nie zweryfikowano

- **Nie uruchamiałem żadnego systemu.** Ocena z docs/kodu, nie benchmark.
- **SIGKILL** w Letcie, OpenCode, Claude Code, Hermesie, OpenClaw, pi — docs milczą; nie testowałem.
- **Letta lokalnie bez chmury** (`letta backend local`) — nie sprawdziłem, co zostaje z remote computers.
- **Gwiazdki** Hermesa (266k) i OpenClaw (395k): nie weryfikowałem, czy nie są kampanią.
- **Pamięć ewaluowana**: nie znalazłem produktu mierzącego jej jakość — brak wyniku to wynik.
- **AutoGen**: `archived: true` potwierdzone; AG2 jest kontynuacją niezależną, nie oficjalną.

## Źródła (dostęp 2026-11-27)

GitHub API (`gh api`) dla 19 repo: gwiazdki, `pushed_at`, `archived`, licencje, release.

- Letta: https://github.com/letta-ai/letta-code ; LangGraph: https://docs.langchain.com/oss/python/langgraph/durable-execution
- PydanticAI: https://github.com/pydantic/pydantic-ai ; OpenAI SDK: https://openai.github.io/openai-agents-python/sessions/
- smolagents: https://github.com/huggingface/smolagents ; Agno: https://docs.agno.com/agent-os/background-execution/durable-queue
- CrewAI: https://github.com/crewAIInc/crewAI ; AG2: https://github.com/ag2ai/ag2 ; AutoGen: https://github.com/microsoft/autogen
- ADK: https://github.com/google/adk-python ; Semantic Kernel: https://github.com/microsoft/semantic-kernel
- OpenHands: https://github.com/OpenHands/OpenHands ; OpenCode: https://opencode.ai/docs/agents/
- Claude Code: https://code.claude.com/docs/en/sub-agents ; SDK: https://github.com/anthropics/claude-agent-sdk-python
- Hermes: https://hermes-agent.nousresearch.com/docs/user-guide/security ; https://github.com/NousResearch/hermes-agent
- OpenClaw: https://docs.openclaw.ai/start/why-openclaw ; Kilo: https://github.com/Kilo-Org/kilocode ; pi: https://github.com/earendil-works/pi

ArndtAi (lokalnie): `app/src` — 23 569 linii, 263 atrybuty testowe; `GATES.md` G1–G18;
`app/src/eval.rs` (`pass_k`, `gate_policy`, rollback); `app/src/proactive.rs` (default-deny).
