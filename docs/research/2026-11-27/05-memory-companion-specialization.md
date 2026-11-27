# Pamięć, companion, specjalizacja — ocena na chłodno

Data: 2026-11-27. Źródła pierwotne; data dostępu do wszystkich: 2026-11-27.
Rozróżnienie „producent twierdzi" / „zmierzone niezależnie" jest w tekście,
a czego nie sprawdzono — powiedziane wprost.

## Werdykt

Z trzech potrzeb **realna jest pamięć, potem wąska specjalizacja, a companion
tylko w części — tej, która jest pamięcią i stabilnością persony.** Decyduje
mierzalność: pamięć i specjalizacja mają testy deterministyczne (czy fakt
wrócił, czy nie zmyślił, ile tokenów kosztował, czy routing trafił), a „jakość
relacji" nie ma uzgodnionego benchmarku.

Ciężka infrastruktura nie jest potrzebna. Sygnał z rynku jest przeciwny:
**Letta — firma, która zaczęła od MemGPT i bloków pamięci — trzyma dziś pamięć
agenta w repozytorium git plików Markdown** i pisze, że MemFS „nie zawiera
domyślnie indeksu semantycznego ani wektorowego; agenci znajdują pamięć
w plikach Markdown zwykłymi narzędziami do plików"
(docs.letta.com/concepts/memfs). Anthropic mówi to samo: `CLAUDE.md` wchodzi
z góry, resztę agent dociąga „just in time" przez glob/grep, by uniknąć
starego indeksu. ArndtAi jest więc bliżej stanu sztuki, niż mu się wydaje —
brakuje mu nie wektorów, a **dyscypliny budżetu i proweniencji**.

Przerostem przy n=1 są: format kart jako format wymiany, graf temporalny klasy
Zep i A2A — żadne nie rozwiązuje problemu, którego ArndtAi nie ma.

## Karty postaci: co robi robotę, co jest ozdobą

Specyfikacje: CCv2 (malfoyslastname/character-card-spec-v2, `spec_v2.md`)
i CCv3 (kwaroran/character-card-spec-v3, `SPEC_V3.md`). V1 to sześć pól:
`name, description, personality, scenario, first_mes, mes_example`. V2 dodaje
`system_prompt`, `post_history_instructions`, `alternate_greetings`,
`character_book`, `tags`, `creator`, `character_version`, `extensions`. V3 jest
nadzbiorem: `assets`, `nickname`, `group_only_greetings`, `source`, daty, CHARX
i osadzanie w PNG, dekoratory `@@…` oraz makra `{{char}}`, `{{user}}`,
`{{random:}}`.

Co realnie zmienia rozmowę:

- `description`, `personality`, `scenario` — wchodzą do **każdego** promptu.
  SillyTavern nazywa je „permanent tokens" i ostrzega, że definicja zjadająca
  ponad połowę kontekstu odbiera modelowi „pamięć" (docs.sillytavern.app).
- `mes_example` i `first_mes` — ustalają rejestr i długość odpowiedzi; ST
  pisze, że model łapie styl z pierwszą wiadomością skuteczniej niż z instrukcji.
- `system_prompt` / `post_history_instructions` — rama i „ukotwienie" persony
  przy końcu kontekstu; V2 wymaga, by nadpisywały ustawienia globalne.
- `character_book` — **jedyny naprawdę nowatorski mechanizm**: warunkowe
  wstrzykiwanie wpisów po słowach kluczowych, z `scan_depth`, `token_budget`,
  `priority`, `insertion_order`, `constant`, `selective`+`secondary_keys`.
  To ręcznie zbudowany retrieval z budżetem i eviction.

Ozdobą poza czatem są metadane (`tags`, `creator`, `character_version` — spec
zakazuje ich w promptach), warianty powitań, `assets`/CHARX, daty i większość
dekoratorów.

Poza SillyTavern format żyje w tej samej niszy: V2 opisuje pola jako „agnai: …",
V3 oznacza je jako „ST, Risu Compatibility", a RisuAI deklaruje lorebook.
**Nie zweryfikowałem** użycia CCv2/CCv3 w frameworku agentowym — dowody dotyczą
klientów roleplay.

Wniosek: nie pisać parsera kart (racja w `docs/re/character-cards.md`), ale
ukraść **semantykę** `character_book`: blok zawsze-w-kontekście + bloki
wyzwalane słowami + twardy `token_budget` z kolejnością wyrzucania.

Jest też twardy powód, by nie ufać samej treści persony: w self-chatach dryf
instrukcji pojawia się w ciągu ośmiu tur (arXiv 2402.10962, COLM 2024), a uwagę
tłumaczy attention decay. Kotwica przy końcu kontekstu jest więc tańsza niż
dłuższy opis postaci.

## Pamięć: systemy i co naprawdę mierzą

| system | mechanizm | co mierzy / czym się chwali | status dowodu |
|---|---|---|---|
| MemGPT / Letta | tiery i przerwania; dziś MemFS: git + Markdown, katalogi z `MEMORY.md` poza kontekstem, „dreaming" w tle | paper: document QA i multi-session chat; produkt: brak publicznych liczb | paper recenzowany (arXiv 2310.08560); produkt — dokumentacja |
| Mem0 | ekstrakcja→konsolidacja→retrieval; wariant grafowy | LoCoMo: +26% vs OpenAI (LLM-sędzia), graf +2%, −91% p95 latencji, −90% tokenów | **producent**; sędzia nienazwany |
| Zep / Graphiti | bi-temporalny graf wiedzy, ważność krawędzi w czasie | DMR 94,8% vs 93,4% (MemGPT), LongMemEval do +18,5% acc, −90% latencji | **producent** (arXiv 2501.13956) |
| LangMem | semantyczna/epizodyczna/proceduralna, optymalizator promptu, namespace per user | brak liczb; pozycjonowanie „najpierw typ pamięci, potem implementacja" | dokumentacja/blog |
| Redis Agent Memory | dwa tiery (sesja + długoterminowa), ekstrakcja w tle, wektory + filtry | własny harness LongMemEval na wspólnym modelu odpowiedzi | **producent**; OSS serwer deprecated |

| benchmark | co mierzy | pułapka |
|---|---|---|
| LoCoMo (arXiv 2402.17753) | QA, streszczenia, dialog po ~300 turach / 9k tokenów / do 35 sesji | paper: 50 rozmów; publiczny release: **10** (Mem0: „10 extended conversations, ~26000 tokens each"); przy 200k kontekstu całość mieści się w promptcie, więc nie odróżnia pamięci od długiego kontekstu; oryginał: F1/ROUGE, vendorzy: własny sędzia |
| LongMemEval (arXiv 2410.10813, ICLR 2025) | 500 pytań: ekstrakcja, rozumowanie wielosesyjne, czas, aktualizacje, **abstencja** | najlepszy z trójki, bo karze zmyślanie; nadal LLM-sędzia (zgodność z ludźmi deklarowana przez autorów) |
| MemBench (arXiv 2506.21605, ACL Findings 2025) | skuteczność, wydajność, pojemność; uczestnictwo vs obserwacja; fakty vs refleksje | świeży, mało niezależnych replikacji |

**Liczby nie są porównywalne.** Różnią się podzbiór danych, model odpowiadający,
prompt sędziego i sam sędzia. Mem0 mówi tylko „a separate, more capable LLM";
reanalizy trzecich stron pokazują spadek z ~0,76 do ~0,48 pod innym graderem
(mnemoverse.com, kanał komercyjny — hipoteza, nie pomiar). Reguła: liczby
vendorów wybierają kandydatów do testu, nie architekturę.

## Second brain: czytać, nie duplikować

PARA (Forte Labs, 2023-02-24) porządkuje po **aktywności** (Projects, Areas,
Resources, Archives); dla agenta liczy się jedno: katalog mówi, co jest żywe.
Zettelkasten (zettelkasten.de/introduction) jest odwrotnością: atomowość, adres,
link z **wyjaśnieniem, dlaczego** istnieje. Dla notatek człowieka dobre, dla
automatycznego ingestu złe — agent nie ma „dlaczego".

Rekomendacja: agent **czyta vault przez system plików**, z indeksem typu
`MEMORY.md` i grepem — jak Letta i Claude Code. Własny rozbudowany indeks to
duplikat, który się rozjeżdża. Ingest tylko na żądanie, do **własnego**
namespace (`.agent-memory/inbox/`), nigdy przez edycję notatek człowieka.

Ryzyko jest mierzalne. AgentPoison (arXiv 2407.12784, NeurIPS 2024): przy
**<0,1%** zatrutych wpisów w pamięci/RAG atak osiąga **>80%** skuteczności,
psując <1% zachowań benign. Dlatego każdy wpis potrzebuje źródła (sesja, data)
i możliwości wycofania, a treść z sieci nie wchodzi bez adnotacji „nieufne".
`facts.md` jest dziś płaski i bez proweniencji.

## Specjalizacja: standardy, które się przyjęły

- **SKILL.md** — od 2025-10-16 u Anthropic, potem otwarty standard
  (agentskills.io/specification). Wymagane `name` (≤64, małe litery/myślniki,
  zgodne z nazwą katalogu) i `description` (≤1024); opcjonalne `license`,
  `compatibility`, `metadata`, `allowed-tools`. Progressive disclosure:
  metadane ~100 tokenów, treść <5000, zasoby na żądanie. **To jest standard.**
- **Profile agentów**: Claude Code — Markdown + frontmatter (`name`,
  `description` wymagane; `tools`, `model`, `permissionMode`, `mcpServers`,
  `isolation`), własne okno kontekstu, ostrzeżenie przy >15k tokenów opisów.
  OpenCode — `.opencode/agents/*.md`, `mode: primary|subagent|all`, uprawnienia,
  `steps`. Kilo — tryby (architect/code/debug/ask/orchestrator), model i `steps`
  per tryb.
- **MCP** — granica **narzędzi**, nie agentów: JSON-RPC 2.0, resources/prompts/
  tools (spec 2025-06-18), bez routingu między agentami.
- **A2A** — v1.0.0, Agent Card, task lifecycle, „opaque execution"; w 2026
  dołączył do Agentic AI Foundation. Sensowny między organizacjami, nie wewnątrz
  jednego procesu.

Przyjęły się: Markdown z frontmatterem (wszystkie trzy klienty), progresywne
ładowanie skilli, zawężanie uprawnień per profil. Martwe w praktyce: własne
formaty profili, „persony" jako specjalizacja, agenty-menedżerowie przy jednym
użytkowniku. Uwaga: `skills.rs` czyta `when` jako **pole top-level** — to
rozszerzenie poza spec; przeniesienie go do `description` da przenośność.

## Ewaluacja: co jest dowodem, a co teatrem

`pass^k` pochodzi z τ-bench (arXiv 2406.12045) i mierzy **niezawodność**, nie
jakość: GPT-4o miał pass^8 <25% w retail, mimo <50% skuteczności na zadanie.

Stan ArndtAi: `eval.rs` uruchamia przypadki z `evals/cases/` (zadanie, pliki,
oczekiwane fragmenty artefaktów) na providerze **mock**; w repo są **3**.
To dowodzi, że pętla, bramki i zapis działają — nie że agent jest dobry.
Pass^k na trzech próbach to teatr i statystycznie: 0 błędów w 3 próbach daje
95% górną granicę odsetka błędów ≈63% (reguła trzech).

Tanie i wiarygodne testy:

1. **Sonda pamięci** — 20 faktów w 5 sesjach, potem 20 pytań: 10 obecnych,
   5 „nie ma takiego faktu" (abstencja), 5 po aktualizacji. Recall, precyzja,
   abstencja — bez sędziego.
2. **Budżet kontekstu** — tokeny pamięci wstrzykniętej na zadanie, przed/po.
3. **Routing** — 30 zadań → czy wybrany skill/profil jest właściwy; macierz pomyłek.
4. **Dryf persony** — 10 skryptów po 20 tur, adherence na turze 2 i 20 według
   stałej rubryki i **dwóch** sędziów, wynik jako różnica A/B (kotwica vs bez).
5. **Regresje artefaktów** — istniejący `expect` jest dobry; potrzeba więcej
   przypadków z realnych transkryptów.

Czego nie robić: jednego LLM-sędziego na absolutnej skali, testów stylu bez
pary porównawczej, „benchmarku" z 3 przypadków.

## Co budować pierwsze (≤2 tygodnie)

**Tydzień 1 — pamięć z budżetem i proweniencją.** Zamiast całych
`facts.md`/`episodes.md`: (a) `profile.md` zawsze w kontekście, twardy limit;
(b) reszta przez FTS5 + świeżość + `priority`, z budżetem tokenów i jawnym
„co wypadło"; (c) każdy fakt z `source_session`, `date`, `confidence`;
(d) aktualizacja zamiast duplikatu (supersede). Dowód: sonda pamięci + pomiar
tokenów przed/po.

**Tydzień 2 — kotwica persony i namespace relacji.** `personality/base.md`
zostaje, dochodzi 5-linijkowa kotwica co N tur i przy kompakcji (odpowiednik
`post_history_instructions`); fakty o relacji idą do namespace `osoba:`, nie
zmieszane z projektowymi. Dowód: test dryfu A/B oraz 5 realnych rozmów, w których
agent sam odwołuje się do wcześniejszego faktu.

**Specjalizacja — po tym i minimalnie.** Bez runtime'u subagentów: 2–3 skille
zgodne ze spec (`when` w `description`) i jeden profil read-only z `deny` na
edycję. Zatrzymać tylko te, które wygrywają test routingu.

Czego **nie** budować teraz: grafowej pamięci temporalnej, embeddingów, importu
kart, A2A, własnego serwera pamięci. Każde wymaga infrastruktury lub modelu
i benchmarku droższego niż problem przy n=1.

## Źródła

Data dostępu do wszystkich: 2026-11-27.

- Character Card V2, `spec_v2.md` — github.com/malfoyslastname/character-card-spec-v2
- Character Card V3, `SPEC_V3.md` — github.com/kwaroran/character-card-spec-v3
- SillyTavern, Character Design — docs.sillytavern.app/usage/core-concepts/characterdesign
- RisuAI README — github.com/kwaroran/RisuAI
- MemGPT — arxiv.org/abs/2310.08560
- Letta MemFS — docs.letta.com/concepts/memfs; Memory & dreaming — docs.letta.com/configuration/memory
- Mem0 — arxiv.org/abs/2504.19413 (HTML v1: podzbiór 10 rozmów, sędzia nienazwany)
- Zep — arxiv.org/abs/2501.13956
- LangMem SDK — blog.langchain.com/langmem-sdk-launch
- Redis Agent Memory Server — github.com/redis/agent-memory-server
- LoCoMo — arxiv.org/abs/2402.17753
- LongMemEval — arxiv.org/abs/2410.10813
- MemBench — arxiv.org/abs/2506.21605; aclanthology.org/2025.findings-acl.989
- Reanalizy LoCoMo (trzecie strony, komercyjne) — mnemoverse.com/docs/technology/benchmarks/locomo, sentra.app/articles/longmemeval-benchmark
- AgentPoison — arxiv.org/abs/2407.12784
- Persona drift — arxiv.org/abs/2402.10962 (COLM 2024)
- Agent Skills — agentskills.io/specification; Anthropic engineering, 2025-10-16
- Claude Code subagents — code.claude.com/docs/en/sub-agents
- OpenCode agents — opencode.ai/docs/agents
- Kilo Code modes — kilo.ai/docs, plik `.kilocodemodes`
- MCP — modelcontextprotocol.io/specification/2025-06-18
- A2A — a2a-protocol.org/latest/specification (v1.0.0)
- τ-bench — arxiv.org/abs/2406.12045
- PARA — fortelabs.com/blog/para; Zettelkasten — zettelkasten.de/introduction
- Anthropic, Effective context engineering for AI agents, 2025-09-29

## Streszczenie (10 zdań)

1. Najpierw pamięć, potem wąska specjalizacja; companion to funkcja pamięci i stabilności persony, nie osobny produkt.
2. Karty realnie kształtują rozmowę czterema polami (description, personality, scenario, first_mes/mes_example) i jednym mechanizmem — `character_book`, ręcznym retrievalem z budżetem.
3. Tagi, autor, wersja, assety, CHARX i większość dekoratorów to ozdoba lub UX czatu; format żyje poza SillyTavern tylko w klientach roleplay.
4. Zamiast parsera kart trzeba przejąć semantykę: blok zawsze w kontekście, bloki wyzwalane słowami, eviction po priorytecie.
5. Rynek zbiegł się na plikach i wyszukiwaniu: Letta porzuciła bloki na rzecz gitowego MemFS bez indeksu wektorowego, a Anthropic promuje just-in-time retrieval.
6. Wyniki LoCoMo/LongMemEval nie są porównywalne — inne podzbiory (10 vs 50 rozmów), sędziowie i modele; służą do selekcji, nie do decyzji.
7. Second brain trzeba czytać przez system plików, nie duplikować indeksu; własne zapisy idą do osobnego namespace, bo <0,1% zatrutych wpisów daje >80% skuteczności ataku.
8. Specjalizacja ma standard: SKILL.md z `name`/`description` i progresywnym ładowaniem; profile Markdown+frontmatter przyjęły się w Claude Code, OpenCode i Kilo, a A2A jest zbędne w jednym procesie.
9. Obecna bramka ArndtAi (3 przypadki, mock, dopasowanie fragmentów) dowodzi działania pętli, nie jakości; pass^k na trzech próbach daje 95% górną granicę błędu ≈63%.
10. Dowód w dwa tygodnie: budżetowana pamięć z proweniencją i supersede, potem kotwica persony i namespace relacji — mierzone sondą 20 faktów, licznikiem tokenów i testem dryfu A/B.
