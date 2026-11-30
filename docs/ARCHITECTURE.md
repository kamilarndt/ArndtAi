# Architektura — ArndtAi

Opis budowy zmierzony **2026-11-28** (rustc/cargo 1.99.1, Linuks x86_64).
Plik opisuje **stan faktyczny kodu**, nie plan. Decyzje i odstępstwa:
`docs/architecture/adr/`, `docs/re/README.md`. Kierunek po ADR-006:
`docs/architecture/adr/ADR-006-python-host-rust-trust-core.md`.

## 1. Proces i transporty

Jeden binarny plik `ardntai` (`app/src/main.rs`) ma dwa tryby pracy:

- **rdzeń** — `ardntai run "zadanie"` (domyślnie także bez słowa `run`): pętla
  decyzyjna, bramki, składanie kontekstu, zapis stanu;
- **perimetr** — `ardntai mcp`: serwer MCP po stdio (JSON-RPC 2.0), jedyny
  wykonawca narzędzi z `tools::NAMES`.

Rdzeń domyślnie spawnuje perimetr (`--mcp`); `--no-mcp` wykonuje narzędzia
w procesie. Oba warianty wołają ten sam `tools::call`, więc walidacja i sandbox
są wspólne. Komendy pomocnicze: `demo`, `tools`, `skills`, `status`, `tick`,
`consolidate`, `ingest`, `improve`, `eval`, `tui`, `--screenshot <plik.png>`.

Dwa interfejsy użytkownika:

- **TUI** (`app/src/tui.rs`, ratatui) — dziś prowadzi rdzeń w tym samym procesie;
- **web** (`app/web/`) — statyczna strona czyta transkrypty JSONL, a sterowanie
  zadaniami idzie przez `app/web/serve.py` (Python, stdlib), który uruchamia
  binarkę jako proces potomny. Rdzeń nie ma zależności HTTP.

## 2. Pętla decyzyjna (`app/src/agent.rs`)

Jedno przejście = jeden krok:

```
budżet (max_steps) → decyzja modelu (Brain::next)
  → allowlista → scope guard (tools::resolve) → detektor dryfu (okno 4 wywołań)
  → proposed (SQLite) → wykonanie (MCP albo in-process)
  → done + result_json (+ outbox w tej samej transakcji dla notify.send)
  → observe → stop_check
```

- Stany emitowane jako eventy: `RECEIVED`, `PLANNING`, `STEP_PROPOSED`,
  `POLICY_CHECK`, `SCOPE_CHECK`, `EXECUTING`, `OBSERVE`, `STOP_CHECK`, `DONE`,
  `FAILED_*` (`docs/contracts/events.md`).
- Trzy odmowy z rzędu → `FAILED_STALLED`; wyczerpany budżet → `FAILED_BUDGET`.
- Bramki: **allowlista**, **scope guard**, **dryf** (odcisk `tool+args`
  powtórzony w oknie 4 wywołań, w tym wzorzec A,B,A,B) oraz **budżet** sprawdzany
  na początku kroku. ADR-002 opisuje M0 jako dwie bramki; kod ma trzy plus
  budżet — różnica jest zapisana w `docs/STATUS.md`.
- Strumień odpowiedzi modelu jest przekazywany do TUI przez `provider::Delta`
  (`agent.rs:424`); pętla nadal dostaje jedną kompletną decyzję na krok.

## 3. Stan trwały (`app/src/store.rs`)

SQLite `.agent/state.db`, `PRAGMA journal_mode=WAL`, `busy_timeout=5000`:

| tabela | rola |
|---|---|
| `sessions` | `id`, `task`, `started_at` — jedna sesja = jeden plik JSONL |
| `steps` | `(session_id, step_id)` PK; `status` ∈ `proposed`/`done`/`abandoned` |
| `outbox` | payload powiadomienia, unikalny per krok (`outbox_step_once`) |

Reguły: `proposed` **przed** efektem, `done` **po** nim; wznowienie czyta `done`
i nie wykonuje ponownie; `proposed` po crashu → `abandoned` (at-most-once).
Przy transporcie MCP kroki zapisuje serwer perimetru na tym samym `state.db`
(rdzeń nie dubluje `proposed`).

Transkrypty: `.agent/sessions/<id>.jsonl` — log eventów, nie źródło prawdy.
Wskaźnik wznowienia: `.agent/resume` (`--resume`). Jeden writer na workspace
blokuje `.agent/run.lock` (pid); drugi przebieg kończy się exit 2 i
`FAILED_LOCKED`.

## 4. Perimetr MCP (`app/src/mcp.rs`)

Metody: `initialize`, `notifications/initialized`, `ping`, `tools/list`,
`tools/call`, `shutdown`. Koperta `tools/call` wymaga `task_id`, `session_id`,
`step_id`; ten sam `step_id` z innymi argumentami jest odrzucany, a retry zwraca
zapisany wynik (zero drugiego efektu). Kontrakt: `docs/contracts/mcp.md`
(`CONTRACT_VERSION = "0.2"`). Klient (T1) po `initialize` pobiera `tools/list`
i trzyma `inputSchema` per narzędzie: brak listy, pusty schemat albo schemat bez
`type: object` to jawny błąd startu perimetru, a argumenty niezgodne ze schematem
dostają `SCHEMA_ERROR` **przed** wysłaniem `tools/call`. ADR-006 zostawia ten
serwer jako trust core w osobnym procesie; do czasu rozszerzenia protokołu
klient Pythona pinuje tryb legacy.

## 5. Narzędzia i sandbox (`app/src/tools.rs`, `app/src/sandbox.rs`)

Siedem narzędzi (`NAMES`, `tools.rs:25`):

| narzędzie | rola | mutuje |
|---|---|---|
| `fs.read` | czyta plik tekstowy, limit 4 MB | nie |
| `fs.list` | listuje katalog, max 1000 wpisów, sortowane po nazwie | nie |
| `fs.write` | tworzy plik atomowo, limit 1 MB | tak |
| `fs.append` | dopisuje do pliku | tak |
| `notify.send` | wiersz w `outbox` + eksport | tak |
| `skill.load` | czyta `SKILL.md` z odkrytych skilli (8 KB) | nie |
| `memory.ingest` | kopiuje tekst do second brain | tak |

Schematy argumentów: `app/src/schema.rs` (walidacja przed dotknięciem dysku).
`tools::is_mutating` liczy tylko narzędzia zmieniające stan — detektor dryfu
pomija odczyty.

- Ścieżki tylko względne; `..` i ścieżki bezwzględne odrzucane.
- Cel jest canonicalizowany i porównywany z korzeniem **oraz** z `.agent` —
  alias/symlink do `.agent` jest odrzucany.
- `fs.write`: atomowo (`create_new` + `O_NOFOLLOW` + `rename`).
- `notify.send`: wiersz w `outbox` w transakcji kroku + eksport do
  `.agent/outbox/notifications.log` (eksport, nie źródło).

**Sandbox jądra (T4, `app/src/sandbox.rs`).** Walidacja ścieżek w `tools.rs` to
higiena wejścia, nie granica bezpieczeństwa. Przed pierwszym wywołaniem
narzędzia `ardntai mcp` nakłada Landlock na własny proces: workspace jest
jedynym drzewem read/write, reszta systemu jest poza zasięgiem nawet dla kodu,
który ominął walidację. Ruleset musi być `FullyEnforced` + `no_new_privs`;
częściowe wymuszenie to błąd, nie cichy sandbox. Jadro bez Landlocka kończy
probe kodem 77, a `mcp` odmawia startu zamiast udawać sandbox; workspace `/`,
`$HOME`, katalogi systemowe i ich poddrzewa są odrzucane kodem 2 przed
nałożeniem reguły.

## 6. Kontekst i pamięć (`app/src/context.rs`)

Prefiks systemowy = `personality/base.md` + wybrane pliki pamięci projektu.
Poziomy:

| poziom | pliki |
|---|---|
| `lite` | `memory/project.md` (także `.agent-memory/`, `.agent/memory/`) |
| `pro` | + `facts.md`, `episodes.md` |
| `ultra` | + `graph.md` |

Brak plików nie jest błędem — prefiks powstaje z tego, co istnieje. FTS5 po
transkryptach obsługuje wyszukiwanie; `consolidate` buduje `graph.md`,
`vault`/`memory.ingest` prowadzą second brain, a `improve`/`eval` domykają
pętlę uczenia (opisy w `docs/STATUS.md`).

## 7. Provider i streaming (`app/src/provider.rs`)

- `mock` — deterministyczny plan offline, bez sieci; używany przez `demo` i testy.
- `anthropic` / `openai` — przez `curl`, klucz z `ANTHROPIC_API_KEY` /
  `OPENAI_API_KEY`, opcjonalnie `ARNDTAI_API_KEY`, `ARNDTAI_MODEL`,
  `ARNDTAI_BASE_URL`.
- Żądanie idzie z `"stream": true`; `http_stream` czyta SSE i woła `on_delta`
  (TUI renderuje tekst w miejscu). Błąd strumienia → **jedna** próba ponowna
  z `"stream": false`; dopiero jej błąd kończy krok.
- Nagłówki z kluczem trafiają do pliku `0600` podawanego curlowi przez
  `--config`; w `argv` zostaje tylko nazwa pliku. Każde wywołanie zaczyna się
  od `curl -q`, więc `~/.curlrc` nie wstrzyknie proxy ani `--insecure`.

## 8. Web i sterowanie (`app/web/`)

- `index.html` + `app.js` + `markdown.js` + `style.css` — bez frameworka i bez
  build-stepu. Strona czyta `.agent/sessions/*.jsonl` (13 typów eventów), ma
  filtr, szukanie i tail po pełnych liniach.
- `serve.py` (stdlib) — `GET /api/sessions`, `GET /api/sessions/<id>?since=N`,
  `GET /api/status`, `POST /api/run`, `POST /api/stop`; serwuje też pliki
  `app/web/` i transkrypty z obsługą `Range`. Bind wyłącznie `127.0.0.1`,
  jedno zadanie naraz (409), zadanie nie jest ścieżką.

## 9. TUI (`app/src/tui.rs`)

Ratatui: powitanie, rozmowa, lista i modal sesji, `/model`, `/settings`,
`/skills`, `/skill`, `/copy`, `/export`, `/clear`, `/quit`, `/resume`,
wyszukiwanie, markdown z podświetlaniem. Dziś TUI jest hostem rdzenia w tym
samym procesie. Po ADR-006 TUI zostaje w Rust i **staje się klientem kontraktu
eventów** hosta Python; przełączenie następuje po parytecie pętli i pamięci,
a brak regresji pilnuje bramka G37.

## 10. Mapa modułów (pomiar `wc -l`, 2026-11-28)

| plik | linie | odpowiedzialność |
|---|---:|---|
| `app/src/main.rs` | 1434 | CLI, komendy, `demo`, `--screenshot` |
| `app/src/agent.rs` | 2259 | pętla, bramki, wznowienie, delta do TUI |
| `app/src/provider.rs` | 1956 | mock + Anthropic/OpenAI, SSE, fallback |
| `app/src/tui.rs` | 8344 | ekrany, komendy, markdown, tryb `--host` |
| `app/src/welcome.rs` | 1553 | ekran powitalny i pomoc |
| `app/src/markdown.rs` | 1185 | render markdownu w TUI |
| `app/src/tools.rs` | 1715 | 7 narzędzi, walidacja ścieżek, zapis atomowy |
| `app/src/store.rs` | 1266 | SQLite, transakcje, outbox, FTS |
| `app/src/sessions.rs` | 830 | lista i odczyt sesji/transkryptów |
| `app/src/shot.rs` | 809 | zrzut PNG |
| `app/src/mcp.rs` | 1636 | serwer i klient MCP, walidacja schematów |
| `app/src/proactive.rs` | 606 | `tick`, reguły, budżet uwagi |
| `app/src/models.rs` | 562 | katalog modeli, ceny, limity |
| `app/src/skills.rs` | 556 | odkrywanie i ładowanie `SKILL.md` |
| `app/src/settings.rs` | 441 | `.agent/config`, env > plik > domyślna |
| `app/src/context.rs` | 355 | prefiks, pamięć, sesja/eventy |
| `app/src/host_client.rs` | 395 | spawn hosta, JSONL ze stdout, stdin zadań, shutdown |
| `app/src/eval.rs` | 320 | Pass^k, holdout, rollback |
| `app/src/sandbox.rs` | 305 | Landlock, granica jądra, probe |
| `app/src/commands.rs` | 241 | komendy TUI |
| `app/src/improve.rs` | 195 | propozycje reguł z odmów |
| `app/src/theme.rs` | 169 | paleta `groknight` |
| `app/src/clock.rs` | 169 | czas, strefy, sformatowane daty |
| `app/src/schema.rs` | 152 | walidacja JSON Schema |
| `app/src/consolidate.rs` | 146 | graf pamięci z faktów/epizodów |
| `app/src/vault.rs` | 114 | second brain, `index.md` |
| `app/src/clipboard.rs` | 108 | OSC 52 |

Razem **27 plików**, 27 821 linii. Web (`app/web/`) i skrypty (`scripts/`) są
poza tą sumą.

## 11. Testy i bramka

- `cargo test` = **309 testów jednostkowych** (w modułach) + **43 integracyjnych**
  (`app/tests/cli.rs`), zmierzone 2026-11-28.
- `cargo run -- demo` = **47/47 sprawdzeń** end-to-end na realnych artefaktach
  (pętla, scope, allowlista, MCP, kontrakt, dryf, pamięć, tick, eval).
- `make verify` uruchamia 5 checków z `scripts/verify.py` (build, testy, demo,
  security, durability) i porównuje hashe drzewa; dodatkowo `check_docs.py`
  pilnuje 7 plików dokumentacji (README, AGENTS, BIG-PICTURE, ARCHITECTURE,
  STATUS, mapa docs, parity TUI), żeby nie wróciły do starych liczb.
- `make lint` = `cargo fmt --check` + `cargo clippy --all-targets -D warnings`;
  oba są zielone (T9b). `make verify-full` (= `verify` + `lint`) przechodzi
  lokalnie i jest wywoływany przez CI, które instaluje komponenty przez
  `dtolnay/rust-toolchain`. `lint` **nie** jest częścią `verify`, żeby
  pre-commit nie wymagał komponentów; przy ich braku kończy się niezerowo.
