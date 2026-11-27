# 00 — Synteza researchu: czym zbudować agenta i czy to realne

Data: 2026-11-27. Wejście: pięć niezależnych researchów w tym katalogu (01–05),
dokumentacja repo (`craft-anything-input/00-OVERVIEW.md` z historii, ADR-004,
`docs/STATUS.md`, `GATES.md`) i pomiary na tej maszynie. Liczby kosztów są
szacunkami, nie pomiarami — oznaczone.

## Pytanie

Właściciel chce agenta, który: (1) jest companionem z pamięcią i osobowością,
(2) jest bardziej konfigurowalny niż dzisiejszy ArndtAi, (3) pozwala definiować
wyspecjalizowane agenty do specjalistycznych zadań, (4) ma rdzeń w Pythonie,
a Rust rozszerza go o to, czego sam Python nie daje. Pytanie badawcze: czy to
realne, czym to zbudować i co zrobić najpierw.

## Werdykt w dziesięciu punktach

1. **Cel jest realny, ale nie w wersji „wszystko na raz".** Realne są: pamięć,
   wąska specjalizacja (profile), stabilność persony, niezawodność wykonania.
   „Platforma do dowolnych specjalistycznych agentów" dla jednego użytkownika
   to nadal platforma — i tego nie uzasadnia żaden dzisiejszy dowód użycia.
2. **At-most-once nie jest cechą Rusta.** To protokół `proposed → efekt → done`
   + transakcyjny SQLite. Research 02 potwierdził eksperymentem, że semantyka
   przenosi się do Pythona 1:1 (SIGKILL po efekcie, przed `done` → `proposed`
   przeżywa, wznowienie → `abandoned`, brak duplikatu).
3. **Architektura „Python core + Rust perimeter" jest sensowna jako Python
   host + osobny proces Rusta po MCP/stdio — nie jako PyO3.** Ocena 7/10.
   PyO3 odrzucone: crash Rusta zabija hosta, wheels per platforma, GIL,
   debugowanie jednoprocesowe, niszowy mostek async.
4. **Sandbox ścieżek w Pythonie staje się doradczy.** Granica bezpieczeństwa
   musi być jądrowa: Landlock (zawsze) + bwrap (tylko przy exec). „Rust vs
   Python" nie jest granicą bezpieczeństwa — granicą jest proces i jądro.
5. **Żaden z 17 zbadanych systemów nie pokrywa 80% potrzeb.** Najbliżej:
   Hermes Agent (pętla, pamięć, `SOUL.md`, skille, subagenty, zgody fail-closed),
   Agno (durable queue, `max_attempts=1`), Letta Code (tożsamość i pamięć).
6. **Unikalne w ArndtAi jest połączenie**, nie pojedyncza funkcja: lokalne
   binarium + krokowy SQLite + bramki default-deny + Pass^k z rollbackiem.
   Osobno każdy element istnieje gdzie indziej.
7. **Pamięć: wygrywa dyscyplina, nie wektory.** Letta (firma od MemGPT) trzyma
   dziś pamięć w gitowym MemFS z Markdownów bez domyślnego indeksu wektorowego;
   Anthropic promuje just-in-time retrieval. ArndtAi brakuje selekcji, budżetu,
   proweniencji i supersede — nie embeddera.
8. **Companion: realne są cztery pola karty + `character_book`.** `description`,
   `personality`, `scenario`, `mes_example`/`first_mes` wchodzą do każdego
   promptu; `character_book` daje warunkowy retrieval z budżetem. `tags`,
   `creator`, CHARX i dekoratory to ozdoba. Format żyje poza SillyTavern głównie
   w klientach roleplay — użycia w frameworkach agentowych nie zweryfikowano.
9. **Specjalizacja: profile i `SKILL.md` wystarczą.** SKILL.md jest otwartym
   standardem (OpenCode, Claude Code, Kilo używają Markdown+frontmatter);
   A2A jest zbędne przy n=1; MCP to granica narzędzi, nie agentów.
10. **Największe ryzyko jest w zakresie, nie w technologii.** Zbudowanie
    platformy specjalistycznych agentów dla jednej osoby to koszt bez dowodu
    użycia. Wąski „rdzeń zaufania" + pamięć + 3–5 profili ma dowód i jest tani.

## Co jest zbudowane, a co unikalne

| element | stan w ArndtAi | czy unikalny |
|---|---|---|
| krokowe at-most-once + SIGKILL | działa, 3 testy | rzadkie; Agno ma zbliżone, ale bez ledżera efektów |
| bramki default-deny + 3 odmowy → STALLED | działa | spotykane (OpenCode, Claude Code), rzadko z licznikiem |
| Pass^k + rollback reguł | działa, 3 przypadki | rzadkie; ale na mocku dowodzi pętli, nie jakości |
| pamięć plikowa + FTS5 | działa | standard (Letta MemFS, Hermes MEMORY.md) |
| skille `SKILL.md` | działa | standard (Anthropic Agent Skills) |
| proaktywność `policies/*.json` | działa | spotykane (Hermes cron, OpenClaw automations) |
| TUI + web na kontrakcie eventów | działa | rzadkie połączenie dla lokalnego agenta |
| sandbox ścieżek | działa jako higiena | **nie jest sandboxem** — brak Landlock/bwrap |
| eval jakości | 3 przypadki na mocku | **teatr** w obecnej skali (pass^k przy 3 próbach) |

## Ocena pierwotnych potrzeb (z `00-OVERVIEW.md`)

| potrzeba | realna? | czego wymaga | pokrycie rynku | wniosek |
|---|---|---|---|---|
| companion personality | **częściowo** | 4 pola + `character_book` + kotwica persony co N tur | Letta, Hermes | budować wąsko, bez CHARX |
| pamięć Lite/Pro/Ultra + projektowa | **tak** | selekcja, budżet tokenów, `source`/`data`/`confidence`, supersede, namespace | Letta, Hermes, Mem0 | to pierwszy dowód wartości |
| pętla z bramkami | **tak, jest** | poprawić semantykę `unknown` i kolejność bramek | Agno, OpenCode | przenieść 1:1 z testami |
| proaktywność default-deny | **tak, jest** | kolejka workerów, `max_parallel`, YAML/JSON | Hermes cron, OpenClaw | zostawić, dodać kolejkę |
| self-improvement | **tak, wąsko** | propozycje + eval gate; bez auto-apply | brak dobrego odpowiednika | zostawić deklaratywnie |
| skille | **tak, jest** | zgodność z otwartym standardem, bez `when` top-level | Anthropic, OpenCode | dopiąć format |
| pluginy in-process + MCP | **nie teraz** | API, rejestr, bramki, test ominięcia | brak | MCP wystarcza |
| second brain | **tak, wąsko** | ingest jawny, proweniencja, brak auto-przyjmowania | Obsidian, Letta | zostawić |
| specjalizacja (nowa) | **tak, tanio** | profile: narzędzia + skille + pamięć + polityki | OpenCode, Claude Code, Kilo | zrobić na konfiguracji, nie na kodzie |

## Cztery warianty architektury

| wariant | co to jest | koszt (szacunek) | ryzyko | odwracalność |
|---|---|---|---|---|
| **A. Rust core + Python tools** | rdzeń bez zmian; nowe narzędzia jako serwery MCP w Pythonie | 1–2 tyg. | małe; nie daje „specjalistycznych agentów" jako bytów | pełna |
| **B. Python host + Rust trust core** | Python: pętla, polityki, konfiguracja, pamięć, profile; Rust: osobny proces MCP + sandbox + narzędzia; SQLite pisze Python | skeleton 3–5 dni; rdzeń 4–8 tyg. | średnie: dwa runtime'y, granica, sandbox doradczy bez Landlock | wysoka (stary rdzeń zostaje) |
| **C. Pełny port rdzenia do Pythona** | jak B, ale dodatkowo TUI/markdown/sandbox przechodzą do Pythona | 8–14 tyg. | wysokie: utrata przewagi sandboxa, przepisanie 20k linii, brak post-mortemu takiej migracji | niska |
| **D. Cudza pętla + ArndtAi jako trust core** | Hermes/PydanticAI jako loop; ArndtAi wystawiony jako serwer MCP z at-most-once i audytem | 1–2 tyg. prototyp | zależność od upstreamu; Hermes nie ma krokowego at-most-once | wysoka, ale oddaje kontrolę |

Rekomendacja: **B**, z D jako planem awaryjnym, jeśli walking skeleton nie dowiedzie
latencji i stabilności w tygodniu. C nie jest rekomendowane: płaci pełną cenę
przepisania, a jedyną rzeczą, której Python nie daje, jest jądrowy sandbox —
który i tak trzeba dodać osobno.

## Semantyka efektów — decyzja niezależna od języka

Dziś `abandoned` mówi modelowi „ok=false", czyli „nie udało się", gdy prawda
brzmi „nie wiadomo" (`agent.rs:655-661`). Rekomendacja researchu 02:

- trzy wyniki: `done` / `failed` / `unknown`;
- `effect_class` per narzędzie: read → ponów zawsze; idempotentny (write pełnej
  treści, `os.replace`) → at-least-once; nieidempotentny (`append`, `notify.send`,
  shell) → at-most-once + jawne `unknown`; sieciowy → at-least-once + klucz
  idempotencji w outboxie.

To zmiana kontraktu eventów (nowa wersja), więc wymaga ADR, nie łatki.

## Plan dwóch tygodni (dowód, nie wiara)

**Tor 1 — walking skeleton (3–5 dni):** Pythonowy host woła perimetr Rusta po
MCP/stdio; jedno zadanie `write/read/notify`; jeden writer SQLite; testy SIGKILL
przeniesione; pomiar p99 wywołania przez stdio (cel <20 ms) i startu (<300 ms).
Dowód: 10/10 transkryptów, `abandoned` bez duplikatu.

**Tor 2 — pamięć i persona (5 dni, równolegle, osobny agent):** `profile.md`
zawsze w kontekście; reszta przez FTS5 + świeżość + priorytet z budżetem;
każdy fakt z `source_session`/`data`/`confidence`; aktualizacja zamiast duplikatu;
kotwica persony co N tur. Dowód: sonda 20 faktów, licznik tokenów, test dryfu A/B.

**Tor 3 — bezpieczeństwo (2–3 dni, niezależny):** Landlock w perimetrze; bwrap
dla przyszłego shella; `-q` w `curl_argv`; hash `argv` w zgodach. Dowód: testy
odmowy poza workspace i odczytu `~/.ssh`.

## Decyzje do podjęcia (rekomendacje)

- **D1. Architektura:** B (Python host + Rust trust core).
- **D2. Własna pętla czy cudza:** własna minimalna pętla Pythona nad MCP,
  wzorce brane z Hermesa; nie adoptować Hermesa jako runtime, bo brak mu
  krokowego at-most-once i audytu.
- **D3. Co zostaje w Rust:** perimetr MCP, sandbox (Landlock/bwrap), narzędzia
  plikowe, render markdown/TUI; SQLite i pętla w Pythonie.
- **D4. Semantyka:** trzy wyniki + `effect_class`; nowa wersja kontraktu eventów.
- **D5. Zakres companiona:** cztery pola + `character_book`; bez CHARX, `tags`,
  A2A i grafu temporalnego.
- **D6. Pierwszy dowód:** skeleton + pamięć równolegle; nie „pełny spec".
- **D7. Specjalizacja:** profile jako konfiguracja (tools + skills + memory +
  policies), 3–5 profili na start; bez osobnych procesów do czasu, gdy profile
  zaczną się kłócić o workspace.

## Czego nie zweryfikowano

- Brak rzetelnego publicznego post-mortemu migracji rdzenia Rust→Python.
- Nie uruchamiano Letty, Hermesa, Agno, OpenCode, Claude Code — porównanie
  opiera się na dokumentacji i kodzie, nie na pomiarze zachowania po SIGKILL.
- LoCoMo (10 rozmów po ~26k tokenów) nie odróżnia pamięci od długiego kontekstu;
  liczby vendorów nie są porównywalne.
- Brak dostępu do paywalli, X/Discord/Reddit przez API i prywatnych repo.
- Narzut gVisor/wasmtime, nsjail na tej maszynie, CVE firejail, różnice spec MCP
  2025-11 vs 2026-07 — poza zakresem.

## Pliki źródłowe

- `01-landscape.md` — 17 systemów, dwie tabele, źródła.
- `02-durability.md` — mechanizmy trwałości, eksperyment Python/SQLite, semantyka.
- `03-hybrid-architecture.md` — granica procesów, MCP, SQLite, pakowanie, migracje.
- `04-security-sandbox.md` — Landlock/bwrap pomiary, zagrożenia MCP, zgody, sekrety.
- `05-memory-companion-specialization.md` — karty, pamięć, benchmarki, specjalizacja.
