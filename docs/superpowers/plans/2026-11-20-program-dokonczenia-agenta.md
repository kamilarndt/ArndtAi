# ArndtAi — program dokończenia agenta wg dokumentacji (spec 00–09)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development
> lub executing-plans. To jest plan nadrzędny (program): każda partia P1–P7 dostaje
> przy dispatchu własny szczegółowy plan TDD (kroki checkbox) pisany z tego dokumentu
> i specu. Kryteria akceptacji poniżej są wiążące.

**Goal:** Dokończyć ArndtAi do stanu, w którym Kamil może go używać jako pełnoprawnego
agenta-companiona do WSZYSTKICH zadań opisanych w dokumentacji (spec 00–09, NEXT.md,
docs/specs/), bez luk względem specu poza formalnymi odstępstwami (ADR).

**Architecture:** Rdzeń Rust (pętla z bramkami, perimetr MCP, SQLite WAL, transkrypty
JSONL v2) zostaje; dostawiamy brakujące warstwy: stany oczekiwania i kolejkę zgód,
pamięć Pro/Ultra z generowaniem (now.md, konsolidacja w tle), osobowość jako karta
z parserem, proaktywność z kolejką workerów i YAML, self-improvement o pełnym zakresie
z holdout/canary, web UI do akceptacji Fazy C (inspector, stats, streaming).
REA (rozbiórki wzorców) nadrabiamy równolegle przez szukacza.

**Tech Stack:** Rust 2021 (serde_json, rusqlite bundled, ratatui, crossterm, font8x8;
jedna nowa mała zależność dopuszczalna: serde_yaml dla spec 06), Python stdlib
(serve.py, verify.py), curl jako transport providera (streaming SSE już działa w TUI).

**Spec:** `craft-anything-input/00-09*.md`, `NEXT.md`, `docs/specs/*.md`,
`docs/audits/spec-gap-2026-11-19.md` (79 wymagań), `docs/contracts/*.md`.
Poprzedni plan z tej daty (`2026-11-20-dokonczenie-agenta.md`) = zapis historyczny,
zadania G27–G30 wykonane.

## Global Constraints (verbatim z repo AGENTS.md i specu)

- Nie zmieniaj formatów zamrożonych bez nowej wersji (`docs/contracts/mcp.md`, `events.md`).
- Jedno źródło prawdy o stanie: SQLite `.agent/state.db`; `notifications.log` to eksport.
- Idempotencja per `(session_id, step_id)`; ten sam `step_id` z innymi argumentami = błąd klienta.
- At-most-once po crashu: `proposed` bez wyniku → `abandoned`, bez powtórzenia efektu; nie „naprawiać" retry.
- Sekret nigdy w `argv`; nagłówki do pliku 0600 przez `curl --config`.
- Sprzątanie: `mv` do `~/archive/`, nie `rm -rf`; nie usuwać `audyty/` ani `craft-anything-input/`.
- Dowód przed twierdzeniem: `cargo test` przechodzi + wpis GATES z exit code i hashem.
- Nie otwierać `.env`, kluczy, `~/.ssh`; testy providera na `--provider mock`.
- Kod produkcyjny wyłącznie w `app/`; bez nowych ciężkich zależności (NEXT.md:20).
- Single-writer: ADR-001 z nowelizacją 2026-11-19 (perimetr pisze tylko `steps`).
- REA przed większym mechanizmem (spec 07) — dług retroaktywny domyka P6.
- Frontend nie omija bramek ani sandboxu — wszystko przez rdzeń (09:99).

## Stan zweryfikowany na żywo (2026-11-20, budy — nie z dokumentów)

- `cargo test`: 264 unit + 29 integration, exit 0. `make verify`: 5/5, exit 0. `demo`: 47/47.
- Przebieg mock + `--resume`: krok 3 dopisany do tej samej sesji, plik i baza sprawdzone.
- Streaming tokenów do TUI: ZAIMPLEMENTOWANY (commit 4e730f5, `provider.rs` on_delta/Channel,
  `x-opencode-session`, retry bez strumienia). Brak wpisu GATES dla streamingu.
- Kontrakt eventów v2 z `gate`: DONE (G18), web renderuje `gate` (app.js:30).
- Web sterowanie: `serve.py` POST /api/run, /api/stop (G19). README twierdzi „tylko odczyt" — nieaktualne.
- ADR-001 nowelizacja (single-writer exception): DONE. personality/base.md i skills/przyklad: istnieją.
- Grep = 0 (potwierdzone braki): `WAITING_APPROVAL`, `WAITING_PERIPHERY`, `now.md`,
  `holdout`, `canary`, `mes_example`/`character_book`/`lorebook` (parser karty),
  `usage`/`token` w app.js (stats web), auto-trigger konsolidacji w tui/agent.
- Kolejność bramek: POLICY_CHECK przed SCOPE_CHECK (agent.rs:477,480) — spec 05:4 odwrotnie.
- `proposed`/`complete` to dwie transakcje (store.rs:337,432) — spec „jedno przejście = jedna
  transakcja"; scalenie ŁAMIE at-most-once, właściwa naprawa to ADR (write-ahead).
- MCP client: `list_tools` pobiera tylko nazwy; walidacja używa lokalnego `input_schema`
  (wspólne źródło z serwerem) — A15 częściowo.
- policies: JSON nie YAML (świadomy komentarz proactive.rs:5); worker zajęty → log „zajete",
  BEZ kolejki (proactive.rs:356); nazwa sesji `worker-<name>-*` nie `worker-<task_id>`.
- improve: proponuje TYLKO reguły policies (improve.rs:103) — spec 06 wymaga też
  personality/base.md, skills/, opisów narzędzi.
- eval: Pass^k + auto-rollback DONE; holdout i canary BRAK; tylko 3 przypadki.
- consolidate: komenda ręczna, klastry tematyczne bez modelu; spec 02 Ultra wymaga
  konsolidacji W TLE (graf, schematy, intencje, tożsamość).
- REA: 5 notatek (grok-build, tui-parity, hyatlas-memory, character-cards + README);
  BRAK: deepseek-harness (mandat web UI!), Hermes, OpenClaw, Kilo Code, pi, dsh pełny kod;
  Hello Minds zamknięte (udokumentować niedostępność).
- Docs nieaktualne: ARCHITECTURE.md („Trzy narzędzia" :68, „34 testy + 4" :116),
  STATUS.md (sprzeczności: nagłówek „zostaje web UI" vs przekreślone pozycje; ADR-004
  „Proposed" vs Accepted; tabela pamięci „konsolidacja brak" vs G27), README („bez CI
  po stronie GitHuba" vs działający Actions; „(v0.1)" przy 1.0.0; demo 39 w sekcji
  Uruchomienie vs 47), BIG-PICTURE („brak repo git, 984 MB" vs 45 commitów),
  web/README („v1", „Tylko odczyt"), ADR-002 („dwie bramki" vs 4).

## Decyzje czekające na Kamila (architektura/zakres — GO właściciela)

**D1. ZAAKCEPTOWANE 2026-11-20 (Kamil): zostać przy MCP i nowelizować spec (ADR).**
In-process łamie sandbox, MCP daje rozszerzenia bez dziury w bezpieczeństwie — partia P8
odpada. ADR + wpisy w STATUS/ARCHITECTURE idą do P7.

**D2. ZAAKCEPTOWANE 2026-11-20 (Kamil): TAK, dostarczanie powiadomień na zewnątrz.**
Mały konsument outbox (ntfy/webhook/pulpit), `delivered` w tabeli outbox, at-most-once
zachowane, pisarz = rdzeń; domyślnie kanał `file` (zero zewnętrznych wywołań). Szacunek
+1 dzień — partia P1b.

## Decyzje wewnątrz planu (odwracalne, udokumentowane ADR — nie wymagają GO)

- **D3.** Backend web: formalizacja `serve.py` jako HTTP backend (ADR); spec 09:71 mówi
  „axum lub podobny" — serwer Python stdlib obok rdzenia spełnia intencję, rdzeń nietknięty.
  Axum w binarce = opcja późniejsza, gdy będzie potrzeba jednego pliku.
- **D4.** policies: dodać loader YAML (serde_yaml), akceptować `.yaml` i `.json`
  (spec 06:6 mówi `*.yaml` — implementujemy, nie odstępstwo).
- **D5.** `WAITING_APPROVAL`: pełna implementacja (realne użycie: kolejka zgód dla
  workerów i trybu ask). `WAITING_PERIPHERY`: minimalny stan + wznowienie albo ADR
  „zarezerwowane do async perimetru" — wybór PM-a z testem, nie cisza.
- **D6.** A03 (jedna transakcja na przejście): nowelizacja ADR-002 opisująca write-ahead
  z dwóch transakcji jako świadomy wzorzec recovery (scalenie łamie at-most-once).

---

## Task P1: Pętla i kontrakt — domknięcie spec 05 (A01, A02, A03, A15, D05)

**Files:**
- Modify: `app/src/agent.rs:477-480` (kolejność bramek), `app/src/store.rs` (stan WAITING),
  `app/src/mcp.rs:483-500` (list_tools ze schematami + walidacja), `app/src/main.rs` (approve/deny),
  `app/src/proactive.rs` (worker pauzuje do WAITING_APPROVAL zamiast blokować)
- Modify: `app/web/serve.py` + `app/web/app.js` (POST /api/approve, przycisk zgody)
- Create: nowelizacja `docs/architecture/adr/ADR-002-gates-and-recovery.md` (4 bramki, write-ahead),
  wpis `--no-mcp` jako wyjątek diagnostyczny w `docs/ARCHITECTURE.md`
- Test: `app/src/agent.rs` (mod tests), `app/tests/cli.rs`

**Interfaces:**
- Produces: `Store::set_waiting(session_id, step_id, kind: WaitingKind)`,
  `WaitingKind::{Approval, Periphery}`; CLI `ardntai approve <session> <step>` / `deny ...`;
  event `waiting` w JSONL (events.md v3, przyrostowo, konsument v2 czyta bez błędu).
- Consumes: istniejące `proposed`/`complete`/`mark_abandoned` (store.rs) — bez zmian semantyki.

- [ ] Test: kolejność `gate` w JSONL = SCOPE_CHECK przed POLICY_CHECK (dziś odwrotnie).
- [ ] Test: worker w trybie ask → stan WAITING_APPROVAL w bazie, proces NIE blokuje stdin;
      `approve` → krok wykonany raz, `deny` → denied; crash w WAITING → resume nie powtarza efektu.
- [ ] Test: MCP client waliduje argumenty względem schematu z odpowiedzi tools/list;
      rozjazd schematu → SCHEMA_ERROR przed wykonaniem.
- [ ] Implementacja + `cargo test` zielone (264+29+nowe), demo 47/47, `make verify` exit 0.
- [ ] events.md v3 (przyrostowo), nowelizacja ADR-002, wpis GATES (G32) z exit+hash.
- [ ] Commit.

## Task P1b: Dostarczanie powiadomień na zewnątrz (D2, zaakceptowane 2026-11-20)

**Files:**
- Modify: `app/src/store.rs` (outbox: `delivered_at` + `attempts`, oznaczenie w transakcji),
      `app/src/main.rs` (`ardntai deliver`, `tick --deliver`), `app/src/settings.rs` (kanał + URL),
      `docs/contracts/events.md` v3 (event `delivered`)
- Test: `app/src/store.rs`, `app/tests/cli.rs`

**Interfaces:**
- Produces: `Store::next_undelivered(workspace) -> Option<OutboxRow>`;
      `deliver::send(row, channel, url)` przez `curl --config` (0600, sekret nigdy w argv);
      efekt: `delivered_at` w tej samej transakcji co zapis spróby; dostarczone nigdy
      nie dostarcza ponownie (at-most-once); błąd sieci → zostaje undelivered, `attempts+1`,
      kolejna próba w kolejnym `deliver`/`tick --deliver` z cooldown (bez spamu).
- Kanały: `file` (domyślny, dotychczasowe zachowanie — zero zewnętrznych wywołań),
      `ntfy` (ntfy.sh/<topic>), `webhook` (URL), `desktop` (log + opcjonalnie notify-send).

- [ ] Test: outbox → deliver ustawia `delivered_at` dokładnie raz; drugie deliver nie woła
      transportu (zamockowany licznik); błąd sieci zostawia undelivered z `attempts+1` i logiem.
- [ ] Test: sekret/URL tylko w configu 0600, nigdy w argv ani w logach; kanał `file` = zero wywołań.
- [ ] Test: demo i `make verify` bez zewnętrznych wywołań (domyślny kanał file).
- [ ] `make verify` exit 0, wpis GATES z exit+hash, commit.

## Task P2: Pamięć Pro/Ultra — generowanie, nie tylko czytanie (B02, B03, B06, B05)

**Files:**
- Modify: `app/src/context.rs:144-160` (now.md + budżet), `app/src/consolidate.rs`
  (schematy/intencje/tożsamość), `app/src/agent.rs` (trigger konsolidacji po DONE na ultra),
  `app/src/tui.rs` (to samo w tle)
- Create: `app/src/now.rs` (generator now.md) albo sekcja w context.rs
- Test: `app/src/consolidate.rs`, `app/src/context.rs`, `app/tests/cli.rs`

**Interfaces:**
- Produces: `now::render(workspace) -> String` (bieżące zadanie, ostatni wynik, otwarte wątki);
  `consolidate::run(workspace, model: Option<&Provider>)` — sekcje graph/schematy/intencje/tożsamość,
  deterministyczny fallback bez modelu; trigger `after_done_ultra()` w agent.rs.
- Consumes: facts.md/episodes.md (stan P0), vault index (B05 — zweryfikować odczyt na ultra).

- [ ] Test: now.md powstaje/aktualizuje się po przebiegu pro/ultra i trafia do prefiksu.
- [ ] Test: DONE na ultra uruchamia konsolidację w tle dokładnie raz; graph.md ma sekcje
      schematy/intencje/tożsamość; pusty magazyn nie tworzy plików.
- [ ] Test: budżet wstrzykiwania pamięci — limit tokenów per sekcja, priorytet
      now > facts > episodes > FTS; przepełnienie ucina wg priorytetu, nie po cichu.
- [ ] Live: przebieg ultra bez ręcznego `consolidate` → graf zaktualizowany (transkrypt jako dowód).
- [ ] `make verify` exit 0, GATES G33, commit.

## Task P3: Osobowość companiona jako karta (C01, C03, C04; spec 00:8 priorytet v1)

**Files:**
- Create: `app/src/personality.rs` (parser karty Markdown+YAML, pola V2)
- Modify: `personality/base.md` (karta companiona: description, personality, scenario,
      first_mes, mes_example, character_book + zachowane zasady wykonawcy),
      `app/src/context.rs:59-107` (składanie prefiksu z pól karty)
- Test: `app/src/personality.rs`, `scripts/live_test.py` (scenariusz companiona)

**Interfaces:**
- Consumes: REA `docs/re/character-cards.md` (Character Card V2 — pola i semantyka).
- Produces: `personality::Card::parse(text) -> Result<Card, Error>`;
  `Card::prompt_sections(task, recent_turns, budget) -> Vec<Section>` — character_book
  wpisy odpalane słowami kluczowymi z zadania/ostatnich tur, budżet tokenów,
  user facts z pamięci (P2).

- [ ] Test: każde pole karty (description/personality/scenario/first_mes/mes_example)
      trafia do promptu we właściwej sekcji; błędny YAML → czytelny błąd, nie panic.
- [ ] Test: character_book — wpis triggered słowem kluczowym wchodzi, nietraffiony nie wchodzi;
      przepełnienie budżetu ucina wg priorytetu (nigdy nie kasuje description).
- [ ] Test: base.md repo jest kartą z wszystkimi polami spec 03:8-14 (nie 5-liniowym defaultem).
- [ ] Live (scripts/live_test.py, nowy scenariusz): agent pamięta epizod z poprzedniej sesji,
      dyskutuje pomysł (nie tylko wykonuje), przynosi własne odkrycie z tick/notes.
- [ ] `make verify` exit 0, GATES G34, commit.

## Task P4: Proaktywność i self-improvement — pełny spec 06 (E03, E04, E06, E07)

**Files:**
- Modify: `app/src/proactive.rs` (YAML, kolejka workerów, max_parallel, worker-<task_id>),
      `app/src/improve.rs` (diffy dla personality/skills/opisów narzędzi),
      `app/src/eval.rs` (holdout, canary), `app/Cargo.toml` (serde_yaml)
- Create: `evals/holdout/*.json`, rozszerzenie `evals/cases/*.json` do reprezentatywnego
      zestawu (pamięć, companion, proaktywność, odmowy, recovery)
- Test: `app/src/proactive.rs`, `app/src/eval.rs`, `app/src/improve.rs`, `app/tests/cli.rs`

**Interfaces:**
- Produces: `proactive::Queue` (pending w tabeli tasks; tick --run podejmuje gdy lock wolny;
      `max_parallel` z config, default 1); `eval::holdout_split(cases) -> (train, holdout)`;
      `eval::canary(rule, pct)` — staged rollout shadow→canary→active z auto-rollback (istniejący).
- Consumes: P1 WAITING_APPROVAL (worker pyta o zgodę przez kolejkę, nie blokuje).

- [ ] Test: reguła `.yaml` ładuje się i działa identycznie jak `.json`; shadow_days default 14.
- [ ] Test: dwa tick --run przy zajętym locku → drugi task trafia do kolejki i startuje
      po zwolnieniu (dokładnie raz); max_parallel respektowany; nazwa sesji worker-<task_id>.
- [ ] Test: improve proponuje diff personality/base.md, skills/*/SKILL.md i opisów narzędzi
      (nie tylko policies); --apply zapisuje propozycje, nie zmienia artefaktów.
- [ ] Test: holdout disjoint z train; canary rollback przywraca snapshot policies gdy
      holdout/canary padnie; brak przypadków odrzuca zmianę.
- [ ] End-to-end: improve --gate na propozycji zmiany personality → eval → rollback/accept z dowodem.
- [ ] `make verify` exit 0, GATES G35, commit.

## Task P5: Web UI — akceptacja Fazy C wg spec 09:63-77 (F04, F06, F07, F10, F11)

**Files:**
- Modify: `app/web/app.js` (inspector kroku, stats), `app/web/style.css` (styl DeepSeek-like),
      `app/web/serve.py` (SSE/stream deltas do web), `app/src/provider.rs` (delta sink → serwer,
      mechanizm istnieje: set_delta_sink)
- Create: ADR (D3: serve.py jako formalny web backend)
- Test: `app/web/fixture_events.py` (rozszerzenie o gate/waiting/usage), QA w przeglądarce

**Interfaces:**
- Consumes: events v3 (P1), streaming providera (istniejący), usage z summary.
- Produces: panel kroku (tool_call + tool_result + gate po step_id), stats (tokeny z usage,
  czas z timestampów, liczniki bramek), `/api/stream` (SSE) albo tail deltas w JSONL.

- [ ] Test(fixture): 12+ kind (gate, waiting, usage) renderuje się bez błędu konsoli.
- [ ] QA przeglądarka (Chromium + Firefox, Orca browser na tym worktree — wymóg briefingu):
      rozmowa przez POST /api/run, kroki/bramki/stats na żywo, inspector po kliknięciu
      pokazuje input/output/błąd/argumenty, streaming widoczny w trakcie odpowiedzi.
- [ ] Zrzuty `app/shots/faza-c-*.png` (lista, sesja, inspector, stats, stream) + hash w GATES.
- [ ] `cargo test` exit 0 (rdzeń nietknięty poza delta sink), `make verify`, GATES G36, commit.

## Task P6: Dług REA — rozbiórki wymagane przez spec 07 (G01, G02, D06, E09) — DELEGACJA szukacz

**Zakres:** publiczne źródła: deepseek-harness (web/trajectory/ledger — mandat Fazy C!),
dsh-superagent-prototype (pełny kod: trigger/eval/single-writer), Hermes Agent (learning
loop/skills/memory/cron), OpenClaw (gateway/channels), Kilo Code (modes/marketplace),
pi (minimal core/extensions). Hello Minds: zamknięte → udokumentować niedostępność
w docs/re/README.md (bez zgadywania wnętrzności).

- [ ] Notatki w `docs/re/` z lokalizatorami i „wzięte/odrzucone" (własnymi słowami, nie kod 1:1).
- [ ] Tabela porównawcza: wzorzec vs nasza implementacja → lista korekt (wejście do P1–P5;
      jeśli rozbiórka ujawni lukę specu, dopisać task do tego planu, nie cisza).
- [ ] Raport szukacza z URL-ami źródeł; docs/re/README.md zaktualizowany (stan DONE/CZĘŚĆ/BRAK).

## Task P7: Dokumenty, dowody, porządek (G08–G11, A24, hygiene)

**Files:**
- Modify: `docs/ARCHITECTURE.md` (6 narzędzi, 264+29 testów, LOC, streaming, serve.py),
      `docs/STATUS.md` (jeden prawdziwy przebieg, sprzeczności usunięte, otwarte = ten plan),
      `README.md` (web sterowanie+stream, CI aktywne, wersja spójna, demo 47),
      `BIG-PICTURE.md` (świeży census, git istnieje), `app/web/README.md` (v2/v3, sterowanie),
      `GATES.md` (wpis streaming — zaimplementowany bez bramki; automatyzacja dowodów G13/G14/G16/G17),
      `app/src/main.rs` (demo: nazwać 5 scenariuszy „golden" — A24)
- Hygiene (repo AGENTS.md r.6: `mv` do `~/archive/`): `build-activity.log`, `inbox/`,
      `investigation.cany/`, `capture/` → `~/archive/arndtai-2026-11-20/`; zostać mają
      `audyty/`, `craft-anything-input/`, `app/shots/`, `checks/` (dowody), `docs/`.

- [ ] Liczby w docs = liczby z kodu (grep/wc, nie pamięć); STATUS bez sprzeczności.
- [ ] `make verify` exit 0; GATES kompletne (każda bramka z exit+hash albo jawny status ręczny).
- [ ] Świeży BIG-PICTURE (census.sh działa — git jest).
- [ ] Commit porządkowy (hook pre-commit = make verify pilnuje).

---

## Review Focus (5 klas błędów, które spec implikuje, a testy muszą je ćwieczyć)

1. Crash w stanie WAITING_APPROVAL → resume nie powtarza zatwierdzonego efektu (P1).
2. Wyścig dwóch ticków o lock workera → kolejka podejmuje task dokładnie raz (P4).
3. Przepełnienie budżetu kontekstu (lorebook + facts + episodes + FTS) → ucięcie
   wg priorytetu, nigdy ciche zgubienie now.md/description (P2/P3).
4. Rozłączenie SSE w środku strumienia → retry bez strumienia, repair JSON nietknięty (P5).
5. Canary reguły padnie na żywych policies → auto-rollback przywraca snapshot,
   brak stanu pośredniego (P4).

## Kolejność i wykonanie

P1 → P2 → P3 → P4 → P5 (zależności interfejsów), P6 RÓWNOLEGLE (szukacz, delegate_task),
P7 na końcu (docs opisują stan finalny). Wykonawca: project-manager przez plugin Orca
(`orca-delegate.sh --mode attach`); każda partia = osobny dispatch ze szczegółowym planem
TDD pisanym z tego dokumentu. Odbiór każdej partii: `make verify` exit 0 + wpis GATES
z exit+hash + commit; P5 dodatkowo QA w Orca browser ze zrzutami (wymóg briefingu).
Szacunek (nie pomiar): ~13–16 dni agentskich sekwencyjnie, ~8–10 z P6 równolegle;
D1=ściśle wg specu dokłada P8 (+3–5 dni), D2 dokłada ~1 dzień.

## Definicja „skończone" (pełnoprawny agent wg dokumentacji)

Wszystkie 79 wymagań spec-gap: DONE albo formalne odstępstwo ADR zaakceptowane przez
Kamila; scenariusz companiona na żywym modelu przechodzi (pamięta relację, dyskutuje,
przynosi odkrycia); akceptacja Fazy C w przeglądarce przechodzi; proaktywność z kolejką
zgód działa bez nadzoru; `make verify` zielone; dokumenty prawdziwe (liczby = kod).
