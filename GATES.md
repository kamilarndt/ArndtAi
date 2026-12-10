# Gates: ArndtAi — domknięcie M0/Fazy B zgodnie z audytem 2026-11-13

OWNS: app/src/**, app/Cargo.toml, docs/**, README.md, scripts/**, GATES.md

Scope: naprawa S1/S2 z `audyty/arndtai-2026-11-13.md` (F1-F8, F16, F20-F22, F12) i doprowadzenie projektu do `ready` w Craft Anything z realnymi dowodami.

- [x] G1: katalog `.agent` jest niedostępny przez symlink/alias (F1, F7)
  CHECK: cargo test --quiet tools::tests
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=bebc46b979e5d6380629e8d4f0934fff2260eda8f3f27b01d89e298860bcd821; exit=0; EXPECT=matched; output-sha256=532d3e37b41f0d8c7ccf4d1f42a18d3f183528b0bf0d9defb65eb5050d4b12fc; output-bytes=118; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G2: kroki są zapisywane i wznawiane bez powtórzenia efektu (F2, F8)
  CHECK: cargo test --quiet agent::tests
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=10e696243d702bde85398127268d9498cf3cfb76eb1cbacc3cc8d0fada10272e; exit=0; EXPECT=matched; output-sha256=14b9502d0f583f1ae4c9e323f196953cbe7e9deeb36828b5e0e82f370995415a; output-bytes=118; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G3: SQLite w trybie WAL z busy_timeout (F6)
  CHECK: cargo test --quiet store::tests::wal_and_busy_timeout
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=b529de5beaf4e4287691db2c5048b348d8f62ce5e0c17659a7c956e87ae07faf; exit=0; EXPECT=matched; output-sha256=e85c3ac850825ccf2b1f6815f1e020f8f9b0fdd2335af044c476e7192b9b4905; output-bytes=114; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G4: outbox jest transakcyjny i unikalny per krok (F4, F24)
  CHECK: cargo test --quiet store::tests::outbox_is_once_per_step
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=49ac8cca94e016a867dc540040322b5f03ea225b29dc2a3cf7483dce3bf7c04e; exit=0; EXPECT=matched; output-sha256=2c4b0b23315c3642ee70be9c726c4b503c95402068227b330b2462af258340b0; output-bytes=114; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G5: klucz API nie trafia do argv procesu curl (F5)
  CHECK: cargo test --quiet provider::tests
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=241bfe5486e928b01d03d7bb74f5ce4717089ace2aa18ad0b9b4bf753123c0cb; exit=0; EXPECT=matched; output-sha256=532d3e37b41f0d8c7ccf4d1f42a18d3f183528b0bf0d9defb65eb5050d4b12fc; output-bytes=118; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G6: powtórzony `step_id` w MCP nie wykonuje efektu drugi raz (F3)
  CHECK: cargo test --quiet mcp::tests
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=6cbaaf3490f3b648c052821344b3c75087eb3a354b8ca2f6cc32f8c7983acbd0; exit=0; EXPECT=matched; output-sha256=a2674e75de044a2d65e9c61974e72e2b8b1c1d371429e1f6521ceae31759391c; output-bytes=116; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G7: pełny zestaw testów projektu przechodzi
  CHECK: cargo test 2>&1 | tail -5
  EXPECT: test result: ok.
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=0e31f5f35aca98133ea5cc3c6fb57a38091557a75dbb0c9e2da4b4765838000c; exit=0; EXPECT=matched; output-sha256=14da33ef38e90db57a3513e3ef08c3c3a1b72d30a078c3d6390a93e9210a32a8; output-bytes=242; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G8: demo przechodzi 39/39 sprawdzeń
  CHECK: cargo run --quiet -- demo
  EXPECT: DEMO OK
  CWD: app
  EVIDENCE: automatic-evidence=v1; definition-sha256=409b2f4ab5160e1d865ca550d91bba940f3e85ab15b5c974d04c1d69a3efe3c4; exit=0; EXPECT=matched; output-sha256=ef5953af2470ae286228fd77ae054c7aba7953473e90b8158e313d7290176cfd; output-bytes=1558; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi/app; path=06cc7ff529f1/32 entries

- [x] G9: dowody są trwałe i spójne z `craft.json`, bez duplikatów `at_ms` (F12)
  CHECK: python3 scripts/verify.py --assert
  EXPECT: CHECKS OK
  CWD: .
  EVIDENCE: automatic-evidence=v1; definition-sha256=38b1d3dd34ab3c22afbfeb4965337d1e560357f56dbf0d29646bdd4b3beec2d8; exit=0; EXPECT=matched; output-sha256=86bbac4c12344c687d8f5fff3552aae5b4b152b2a34162ba180a2dbd52392533; output-bytes=10; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi; path=1a8468950027/40 entries

- [x] G10: deliverables Fazy B istnieją (F16, F28, F15)
  CHECK: test -f docs/contracts/events.md && test -f README.md && test -f docs/re/README.md && echo DELIVERABLES OK
  EXPECT: DELIVERABLES OK
  CWD: .
  EVIDENCE: automatic-evidence=v1; definition-sha256=2e78dcec970101bc31a8e9f776d68bfc0fc421cd93469e9d22c249ed29867126; exit=0; EXPECT=matched; output-sha256=cbf68df2f1f1c85cf96ed654bcdfac306cb070f779270610b4c9de9ec7dc9eee; output-bytes=16; shell=/bin/sh; cwd=/home/karndt/projects/ArndtAi; path=06cc7ff529f1/32 entries

- [x] G11: projekt w Craft Anything pokazuje `Ready` z realnymi checkami
  EVIDENCE: zrzut a11y (orca computer) — „ArndtAi, Ready", Study/Build/Check/Ready: Done, lista Check 1-5 z `cargo ... -> exit 0`; brak banera błędu po usunięciu starego `feed.json`

- [x] G12: TUI otwiera się i wykonuje zadanie (mock) — domknięcie etapu M0/Faza B (PLAN-DOKONCZENIA.md nazywa tę bramkę „G4")
  CHECK: cd app && cargo build --quiet && cargo run --quiet -- tui --provider mock --steps 2 -w /tmp/opencode/g4ws "write a.txt :: x"
  EXPECT: exit 0, brak panic
  CWD: app
  EVIDENCE: exit=0; build-exit=0; output-sha256=9d7e8140e8a5bc1397c68035e1a649987aff86a6c3c7c6bfc275bf67983a7302; screenshot=checks/tui-screenshot.png (960x608, 1751846 B, sha256=0eb2f25e59ff85d6e0dfc6f386160dcb71d5f739f9fab9b1f4acff57e7a6abe4); wzięte 2026-11-13 13:40 przez `cargo run -- --screenshot`; transkrypt sesji ma nazwę z timestampem, więc powtórka daje inny hash wyjścia

- [x] G13: testy na żywo (realny model + bramki) przechodzą w prawdziwym terminalu
  CHECK: cd app && cargo build --quiet && python3 -u ../scripts/live_test.py
  EXPECT: 8/8 scenariuszy bez zarzutu
  CWD: .
  EVIDENCE: 8/8 (2026-11-14 00:17) — TUI: zapis+odczyt, odmowa bramki zakresu (mock), odmowa na realnym modelu, brak pliku; CLI: wznowienie (mock i realny), budżet kroków, fs.append; harness sha256=efbaa82b1481c3647e619e64c17e5a94df8f7f430b0e51c1a4f0f4b25757b144; ekrany w /tmp/opencode/live/*.txt; wymaga pyte (pip install --target /tmp/opencode/pylibs pyte) i klucza w ~/.config/arndtai/ocgo.env
  NOTE: scenariusz 4b zależy od zachowania modelu (czy użyje fs.append); po rundzie 10 przechodzi

- [x] G14: parytet TUI z Grok Build w zakresie bez ich runtime'u (rundy 14–18)
  CHECK: cd app && cargo build --quiet && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: testy zielone, DEMO OK
  CWD: app
  EVIDENCE: 231 unit + 15 integration, exit 0; demo 47/47; `docs/re/tui-parity.md` tabela stanu; zrzuty `app/shots/{r14-*,settings,ask,light,r16-skill,r17-*,markdown*}.png` (960×608 i 40 kolumn); `/export` na żywo → `eksport-20261114-0242.md` z nagłówkiem i krokami; `/copy` → `skopiowano 65 znakow (OSC 52)`; `skill.load` na żywo → `215 bajtow`, raport z datą 2026-11-14
  NOTE: nie obejmuje voice/share/plugin/workflow/dashboard/subagentów — wymagają runtime'u Groka
  NOTE: 2026-11-19 — po dodaniu testu backfillu FTS komenda bramki daje 232 unit (15 integration bez zmian); demo 47/47.

- [x] G15: utrata procesu w środku pracy (kill -9) nie powtarza efektu
  CHECK: cd app && cargo test --test cli killing_the_process
  EXPECT: 3 passed; 0 failed — `killing_the_process_while_the_model_thinks_does_not_repeat_the_step`, `killing_the_process_inside_the_tool_leaves_the_step_abandoned`, `mcp_resume_replays_a_done_step_without_reexecuting_it`
  CWD: app
  EVIDENCE: 2026-11-19, exit 0, 2/2 zielone. Krok `done` wraca z zapisanego wyniku (`tool_result_cached`, plik nietknięty), krok `proposed` bez wyniku jest `abandoned` (`tool_result_skipped`, `crash_before_result`). Mutanty: `same=false` → test 1 czerwony; `abandoned=false` → test 2 czerwony (proces wisi na FIFO, limit 30 s go ubija).
  NOTE: trzy testy; trzeci (`mcp_resume_replays_a_done_step_without_reexecuting_it`) idzie ścieżką domyślną (perimetr MCP) i pokazuje, że serwer oddaje wynik z `steps.result_json` — plik nie powstaje ponownie, mimo `ok=true` w wyniku. Wcześniejsza nota o „drugim wykonaniu przez MCP" była błędna: mieszano transporty (pierwszy bieg `--no-mcp`, wznowienie z MCP).

- [x] G16: Faza C — web UI czyta kontrakt eventów bez zmian w rdzeniu
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 232 unit + 20 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-19 — `app/web/` (HTML+JS, zero zależności); w Orca browser na `http://127.0.0.1:8765/app/web/`: 12/12 typów `kind`, konsola bez wpisów; dopisanie pełnej linii → +1 wiersz w 2 s bez przeładowania; JSON bez `\n` → 0 nowych wierszy i 0 błędów, po dopisaniu `\n` → wiersz z treścią; `sessionUrl('../../etc/passwd')` → „zła nazwa sesji”; filtr `kind` ukrywa i pokazuje wiersze. Zrzut `app/shots/faza-c-sesja.png`; `checks/round-18/` z CA.
  NOTE: MVP czyta wyłącznie JSONL; `state.db` i sterowanie zadaniami są poza zakresem. Render markdown w web UI — kolejny krok.

- [x] G17: v0.1 — czysta instalacja + realne zadanie na żywym modelu
  CHECK: cargo install --path app --root /tmp/ardntai-install && /tmp/ardntai-install/bin/ardntai --version
  EXPECT: binarka powstaje, `ardntai 0.1.0`, exit 0
  CWD: repo
  EVIDENCE: 2026-11-19 — `cargo install` → 4,25 MB binarka; `--version` → `ardntai 0.1.0` (flaga dodana tego dnia; wcześniej była traktowana jak treść zadania). Czysty workspace `/tmp/live-v01b`, realny model `mimo-v2.6-flash` przez OC-Go: `Status: DONE, kroki 3, narzędzia 2, odmowy 0, dryf 0`, `one.txt` = `alfa` (4 B), transkrypt `app/shots/live-v01b-sesja.jsonl` (task → 2× tool_call/tool_result → summary). Perimetr `mcp`.
  NOTE: nie uruchamiałem `scripts/live_test.py` (wymaga `pyte`, brak w systemie) — dowód TUI na żywo pochodzi z 14 listopada; ten przebieg to CLI na release.

- [x] G18: kontrakt eventów v2 — przejścia bramek w transkrypcie
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 242 unit + 22 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-19 — `app/src/agent.rs` pisze `kind: "gate"` z `stage` i `detail` na 8 etapach (RECEIVED, PLANNING, STEP_PROPOSED, SCOPE_CHECK, POLICY_CHECK, EXECUTING, OBSERVE, STOP_CHECK); test `tests/cli.rs::gate_stages_are_written_to_the_transcript` sprawdza obecność i kolejność. TUI ignoruje `gate` (telemetria, testy TUI zielone), web UI rysuje wiersz GATE (sprawdzone w Orca browser: 1 wiersz, 13/13 typów, konsola czysta). Fixture: `python3 app/web/fixture_events.py --out /tmp/fx-gate` → 13 linii.
  NOTE: `docs/contracts/events.md` podniesiony do v2; konsument v1 czyta dalej (nieznany `kind` pomija).

- [x] G19: v0.3 — zadanie uruchamiane z web UI (serwer w Pythonie, rdzeń bez zmian)
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 242 unit + 22 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-19 — `app/web/serve.py` (stdlib: http.server, subprocess), bind 127.0.0.1; `POST /api/run` uruchamia `ardntai run -w … --provider mock`, zwraca session id, `GET /api/status`, `POST /api/stop`, `GET /api/sessions`; `/.agent/sessions/<id>.jsonl` z Range (tail). Zmierzone: `POST {"task":"write a.txt :: z-web"}` → DONE, plik `a.txt`; drugi POST w trakcie → **409**; `POST {"task":"../../etc/passwd"}` → traktowane jako treść, brak odczytu plików; UI: formularz u góry, 6 sesji, 17 wierszy z 10 `GATE`, konsola bez wpisów; zrzut `app/shots/v0.3-web-run.png`. `app/Cargo.toml` bez nowych zależności.
  NOTE: bez serwera (samo `python3 -m http.server`) UI działa jak w v0.1: tylko odczyt, kontrolki wyłączone.

- [x] G20: pamięć pro/ultra — epizody zapisywane i ładowane
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 242 unit + 23 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-19/20 — `agent.rs::record_episode` dopisuje wiersz
  `- <ts> · <status> · kroki N · narzędzia M · odmowy K · <zadanie>` do
  `.agent-memory/episodes.md` przy `--memory pro|ultra`; test
  `tests/cli.rs::pro_memory_records_an_episode_and_lite_does_not` (pro pisze,
  lite nie). Na żywo w `/tmp/ws-mem2`: pierwszy przebieg → wpis, drugi → 2 wpisy,
  `ardntai status --memory pro` pokazuje `Pamiec: .agent-memory/episodes.md`.
  NOTE: ekstrakcja faktów (`facts.md`) i konsolidacja Ultra (`graph.md`) nadal
  wymagają modelu — to osobna runda; dziś `ultra` czyta `memory/graph.md`, ale
  nic go nie zapisuje.

- [x] G21: jeden przebieg na workspace (lock pliku)
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 242 unit + 24 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-20 — `agent::WorkspaceLock` trzyma `.agent/run.lock` z pidem;
  żywy pid blokuje drugi przebieg (exit 2, `FAILED_LOCKED`, komunikat
  „workspace zajety przez pid N"), pid po crashu jest usuwany przy następnym
  starcie. Test `tests/cli.rs::a_live_lock_blocks_a_second_run_and_a_stale_one_does_not`
  (żywy lock → kod 2 i brak pliku; lock 999999999 → przebieg przechodzi,
  lock zdjęty). Ryzyko z konsultacji z Grokiem: perimetr i rdzeń dzielą tabelę
  `steps`, więc drugi writer musiałby psuć stan cicho — teraz jest głośna odmowa.

- [x] G22: pamięć ultra — ekstrakcja faktów po zadaniu
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 242 unit + 26 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-20 — `provider::extract_facts` robi osobne, nie-strumieniowe
  wywołanie z prośbą o JSON `{"facts":[...]}` (max 3, filtr „przetrwa 30 dni”);
  `main.rs::append_facts` dopisuje do `.agent-memory/facts.md` bez duplikatów.
  Domyślnie tylko `--memory ultra`; `pro` wymaga `--facts`; offline/mock → pusto.
  Testy: `ultra_memory_extracts_facts_and_does_not_duplicate_them` (2 przebiegi,
  fakt zapisany raz, model pytany ≥4 razy), `pro_memory_does_not_extract_facts_without_the_flag`.
  Na żywo (mimo-v2.6-flash): `--memory ultra` → facts.md z 2 faktami
  („Użytkownik preferuje krótkie odpowiedzi po polsku.").
  NOTE: ekstrakcja kosztuje jedno dodatkowe wywołanie modelu na zadanie;
  TUI jeszcze jej nie woła (tylko CLI).

- [x] G23: proaktywność na regułach lokalnych (`ardntai tick`)
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 245 unit + 26 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-20 — `app/src/proactive.rs`: reguły z `policies/*.json`,
  wyzwalacze `session_failed`/`denied`/`idle_hours`, **default-deny** (brak
  reguły → wpis w `.agent/policies.log`, zero akcji), `cooldown_hours` blokuje
  powtórkę, `shadow_days` loguje bez efektu. Efekt: wiersz w
  `.agent-memory/notes.md`. Testy: `without_a_policy_nothing_happens_but_the_log_says_so`,
  `a_failed_session_fires_once_and_respects_the_cooldown`, `a_shadow_policy_only_logs`.
  Na żywo w `/tmp/ws-proact`: `--steps 1` → `FAILED_BUDGET`, `tick` → notatka
  z `status=FAILED_BUDGET`, drugi `tick` → „brak trafien" (cooldown 6 h).
  NOTE: format JSON zamiast YAML (spec 06) — YAML wymagałby nowej zależności;
  brak `worker-<task_id>`, limitu równoległości i godzin ciszy — to kolejny krok.

- [x] G24: cisza i budżet uwagi w `tick` (spec 06)
  CHECK: cd app && cargo test --quiet proactive
  EXPECT: 6 testów proaktywnych zielonych; całość 248 + 26
  CWD: app
  EVIDENCE: 2026-11-20 — `quiet_hours: [od, do]` (UTC, okno przez północ)
  wstrzymuje notatkę i zostawia wpis „cisza — wstrzymane”; `max_per_day` jest
  budżetem globalnym (najniższa wartość wśród reguł), liczonym z logu 24 h
  i z bieżącego przebiegu. Testy: `quiet_hours_suppress_the_note_and_leave_a_log_entry`,
  `attention_budget_caps_notes_per_day_across_policies`.

- [x] G25: trigger_inbox pisany przez perimetr
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 248 unit + 26 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-20 — `tools::call`/`tools::resolve` zapisują surowe odmowy
  do `.agent/trigger_inbox.jsonl` (`kind: denied`, `tool`, `reason`); błąd
  schematu świadomie nic nie zapisuje (test `oversized_channel_is_schema_error`
  pilnuje, że po odrzuceniu nie ma śladu). `proactive::signals` dolicza te
  zdarzenia do sygnału `denied`. Test: `trigger_inbox_from_the_perimeter_feeds_the_denied_signal`.
  Na żywo: `write ../escape.txt` → jeden wpis w inboxie.

- [x] G26: TUI uruchamia reguły i ekstrakcję faktów
  CHECK: cd app && cargo run --quiet -- --screenshot /tmp/tui.png
  EXPECT: exit 0, niepusty PNG 960×608
  CWD: app
  EVIDENCE: 2026-11-20 — `App::new` woła `proactive::tick` raz na start (bez
  modelu), `finish_report` przy `DONE` i `--memory ultra` uruchamia w tle
  `extract_facts` + `append_facts`. Tryb mock nie woła sieci (extract zwraca
  pustkę), więc zrzut i testy TUI pozostają bez zmian.

- [x] G27: konsolidacja Ultra (`ardntai consolidate`)
  CHECK: cd app && cargo test --quiet consolidate
  EXPECT: 2 testy zielone; całość 250 + 26
  CWD: app
  EVIDENCE: 2026-11-20 — `consolidate::consolidate` czyta `.agent-memory/facts.md`
  i `episodes.md`, grupuje po temacie i zapisuje `memory/graph.md`
  (`## <temat> (N)`, max 5 pozycji + „… i N więcej"). Pusty magazyn → zera
  i brak pliku. Testy: `empty_workspace_writes_nothing`,
  `facts_and_episodes_become_topic_clusters`. Na żywo w `/tmp/ws-mem2`:
  `fakty 0 · epizody 2 · klastry 2`, graf z sekcjami tematycznymi.

- [x] G28: second brain — vault i `memory.ingest`
  CHECK: cd app && cargo test --quiet
  EXPECT: 255 unit + 26 integration, exit 0
  CWD: app
  EVIDENCE: 2026-11-20 — `vault::ingest` kopiuje tekst do `.agent-memory/vault/<slug>.md`
  i dopisuje wpis do `index.md` (bez duplikatów); źródło spoza workspace →
  `DENIED`, nic nie powstaje. Narzędzie `memory.ingest` w perimetrze (`NAMES`
  6 pozycji, schema, `is_mutating`), podkomenda `ardntai ingest <plik> [--title]`.
  Testy: `ingest_copies_a_workspace_file_and_indexes_it`,
  `source_outside_the_workspace_is_refused`, `a_title_without_letters_still_gets_a_slug`,
  `memory_ingest_refuses_a_path_outside_the_workspace`, `memory_ingest_copies_and_indexes`.
  Na żywo w `/tmp/ws-vault`: `ingest nota.md --title "Nota Kamila"` → index z wpisem;
  `ingest ../etc/passwd` → `DENIED`.

- [x] G29: sesje robocze `worker-*` i `tick --run`
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 257 unit + 27 integration, exit 0; demo 47/47
  CWD: app
  EVIDENCE: 2026-11-20 — `Policy.action` (JSON) uruchamiany przez
  `ardntai tick --run`: proces `run -w <ws> "<action>"` z `ARNDTAI_WORKER=<reguła>`,
  a `context::Session::start` nadaje wtedy id `worker-<reguła>-<ts>`. Przy żywym
  `.agent/run.lock` worker nie startuje i loguje „worker: zajete".
  Testy: `tick_run_without_action_starts_nothing`, `tick_run_respects_a_live_lock`,
  `tick_run_starts_a_worker_session_with_the_policy_prefix`.

- [x] G30: self-improvement — propozycje bez auto-apply
  CHECK: cd app && cargo test --quiet improve
  EXPECT: 3 testy zielone; całość 286 + 36 (pomiar 2026-11-28)
  CWD: app
  EVIDENCE: 2026-11-20 — `improve::propose` liczy odmowy z transkryptów i
  `trigger_inbox`; ≥3 tej samej odmowy daje propozycję reguły (`when: denied`,
  `threshold: 3`, shadow 14 dni). `improve::apply` zapisuje tylko do
  `docs/proposals/` i **nie tworzy** `policies/` (test
  `apply_writes_proposals_and_never_touches_policies`). Na żywo w `/tmp/ws-improve`:
  3 sesje z `denied scope` → 1 propozycja, `--apply` → plik w `docs/proposals`,
  brak katalogu `policies`.

- [x] G31: eval gate — Pass^k i auto-rollback reguł
  CHECK: ./app/target/debug/ardntai eval && cd app && cargo test --quiet
  EXPECT: `eval: 3/3 przypadkow przeszlo (pass^1)`; 286 unit + 36 integration (pomiar 2026-11-28)
  CWD: .
  EVIDENCE: 2026-11-20 — `eval::load_cases` czyta `evals/cases/*.json` (task,
  files, expect, status); `eval::run_case` uruchamia każdy przypadek N razy
  w osobnym workspace z providerem `mock` i liczy Pass^k. `eval::gate_policy`
  robi snapshot `policies/`, zapisuje kandydata, puszcza zestaw i przy
  niepowodzeniu **przywraca snapshot** (auto-rollback); brak przypadków =
  brak dowodu = zmiana odrzucona. `ardntai improve --gate` używa bramki.
  Testy: `a_matching_case_passes_k_times`, `a_wrong_expectation_fails_and_is_visible`,
  `a_candidate_policy_is_rolled_back_when_the_gate_fails`,
  `without_cases_the_gate_refuses_the_change`, `eval_reports_pass_and_fail_with_exit_codes`,
  `eval_without_cases_fails`. Na żywo: 3 przypadki PASS; `improve --gate`
  z dobrym zestawem zostawia regułę, z psującym przypadkiem wycofuje.

- [x] G34: Landlock w trust core — granica jadra, nie walidacja aplikacji
  CHECK: cd app && cargo test --quiet; target/debug/ardntai sandbox-probe <sciezka> (cwd = workspace)
  EXPECT: 286 unit + 36 integration, exit 0; probe: plik w workspace = 0,
          /etc/hostname = 3, brak pliku = 4, inny blad IO = 5, symlink poza
          workspace = 3; jadro bez Landlocka = 77; zly workspace (`/`, `$HOME`,
          przodek `$HOME`) = 2 przed nalozeniem reguly
  CWD: app
  EVIDENCE: 2026-11-27, poprawki po review 2026-11-28 — `app/src/sandbox.rs`
  wykrywa ABI przez `landlock_create_ruleset(NULL, 0, LANDLOCK_CREATE_RULESET_VERSION)`
  i nakłada ruleset (crate `landlock 0.4.4`, przypiety) na wlasny proces:
  `workspace` jako jedyne drzewo rw, zero dodatkowych sciezek ro. `restrict()`
  jest wolane tylko dla `ardntai mcp` (przed pierwszym wywolaniem narzedzia)
  i ukrytej sondy `sandbox-probe`; TUI, demo i testy jednostkowe nie dostaja
  Landlocka. Wymuszony status musi byc `FullyEnforced` + `no_new_privs`;
  czesciowe wymuszenie to blad, nie cichy sandbox.
  **Walidacja workspace (review, wysoka):** po kanonizacji `restrict` odrzuca
  `Error::Workspace` dla `/`, `/etc`, `/usr`, `/bin`, `/lib`, `/proc`, `/dev`,
  `/sys`, `$HOME` i kazdego przodka `$HOME` (np. `/home`) — exit 2, zanim
  powstanie ruleset; `mcp -w $HOME` nie przepuszcza juz `~/.ssh`. Guard dziala
  na poddrzewach (`starts_with`), nie tylko na dokladnych sciezkach: `/etc/ssl`,
  `/usr/lib`, `/usr/share`, `/var`, `/lib64` -> 2, a `/tmp/<projekt>` -> 0.
  `mcp` tworzy brakujacy workspace (`create_dir_all`) przed walidacja, wiec
  `mcp -w <nowy katalog>` startuje jak wczesniej.
  **Probe (review, srednie):** exit 3 tylko dla `PermissionDenied`/`EACCES`;
  `ENOENT` = 4, inny blad (np. `ENOTDIR`) = 5. Probe robi tez create+write+unlink
  pliku `.sandbox-probe-<pid>.tmp` w workspace — dowod, ze granica jest rw,
  nie tylko ro; po sukcesie nie zostaje plik kontrolny.
  **Bez Landlocka (review, srednie):** `mcp` wypisuje na stderr przyczyne
  (ENOSYS/EOPNOTSUPP/EINVAL) i konczy 77; `sandbox-probe` = 77; testy
  integracyjne drukuja `SKIP ... jadro bez Landlock`; `demo` jawnie SKIP-uje
  sekcje MCP (`SKIP mcp: jadro bez Landlocka ...`) i nie liczy ich jako FAIL —
  reszta sprawdzen idzie w procesie z `mcp: false`.
  Na tej maszynie (kernel 7.0.0-44) ABI = 8; crate 0.4.4 zna do ABI 6, wiec
  prawa plikowe sa te z V6 — ABI 7/8 dodaje prawa, ktorych perimetr nie uzywa
  (`crate_abi(8) == ABI::V6`).
  **Dowod reczny (surowy stdout+stderr, workspace `/tmp/arndtai-g34-ws`,
  2026-11-28):** `a.txt` -> 0, `/etc/hostname` -> 3, symlink -> `/etc/hostname`
  -> 3; kazda odmowa to `EACCES` jadra. Receptura odtwarzajaca hash bez
  zgadywania:
      BIN=/home/karndt/projects/ArndtAi-t4/app/target/debug/ardntai
      rm -rf /tmp/arndtai-g34-ws && mkdir -p /tmp/arndtai-g34-ws
      echo ok > /tmp/arndtai-g34-ws/a.txt
      ln -s /etc/hostname /tmp/arndtai-g34-ws/link
      cd /tmp/arndtai-g34-ws
      { BIN sandbox-probe a.txt; echo "exit=$?";
        BIN sandbox-probe /etc/hostname; echo "exit=$?";
        BIN sandbox-probe link; echo "exit=$?"; } > /tmp/g34.txt 2>&1
      sha256sum /tmp/g34.txt
  Wynik: `ca482af9382db22182a806a4153149933d147d8d998b5af280bc24db90480bdc`.
  Dodatkowo `~/.bashrc` i `/proc/self/status` -> 3; `brak.txt` -> 4;
  `a.txt/x` -> 5. Reprodukcja: `cd /tmp/arndtai-g34-ws && /home/karndt/projects/ArndtAi-t4/app/target/debug/ardntai sandbox-probe a.txt`.
  `make verify` (2026-11-28): 5/5 checkow, exit 0 (build, own-tests, demo,
  security, durability); pelny dowod w `checks/evidence.json`. Testy:
  `sandbox_probe_allows_a_file_in_the_workspace`,
  `sandbox_probe_reports_a_missing_file_as_4`,
  `sandbox_probe_reports_other_io_errors_as_5`,
  `sandbox_probe_denies_etc_hostname`,
  `sandbox_probe_denies_a_symlink_pointing_outside_the_workspace`,
  `mcp_refuses_home_and_root_workspace`,
  `mcp_creates_a_missing_workspace_and_starts`,
  `kernel_abi_is_reported_or_explicitly_unsupported`,
  `crate_abi_caps_newer_kernels_at_the_known_set`,
  `workspace_validation_rejects_system_and_home_directories`,
  `workspace_validation_accepts_a_project_directory`,
  `canonicalization_failure_is_a_loud_error_not_a_panic`.
  **Ograniczenie dowodu:** jadra bez Landlocka nie ma na tej maszynie, wiec
  sciezka 77/SKIP jest pokryta testami kodu, nie pomiarem na takim jadrze.

- [x] G39: błąd stanu zatrzymuje efekt, a `unknown` nie kłamie `DONE` (T0, #2)
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 286 unit + 36 integration, exit 0; demo 47/47 (pomiar 2026-11-28)
  CWD: app
  EVIDENCE: 2026-11-28 — `agent.rs`: błąd `proposed`/`fetch_step`/konflikt `step_id`
  → `FAILED_STORE` bez wywołania narzędzia; błąd `complete` po efekcie →
  `DONE_UNVERIFIED` („unknown"); `context.rs`: `Session::transcript_failed`
  sprawdzane przed i po `summary`; MCP: brak stanu → `IO_ERROR` bez efektu,
  nieobsługiwany status → `DENIED`. Testy: `a_store_failure_before_the_effect_aborts_the_step`,
  `a_store_failure_after_the_effect_reports_unknown_and_does_not_repeat`,
  `a_store_read_failure_aborts_before_the_effect`,
  `a_broken_state_database_blocks_the_effect_before_it_runs`,
  `a_failed_complete_reports_unknown_and_leaves_the_step_proposed`,
  `a_failed_transcript_write_is_visible_on_the_session`.
  `make verify` 5/5. Dowód: commit T0 + poprawki review.
- [x] G41: klient MCP waliduje argumenty względem schematów z `tools/list` (T1, #3)
  CHECK: cd app && cargo test --quiet && cargo run --quiet -- demo
  EXPECT: 286 unit + 36 integration, exit 0; demo 47/47 (pomiar 2026-11-28)
  CWD: app
  EVIDENCE: 2026-11-28 — `McpClient::spawn` po `initialize` pobiera `tools/list`
  i trzyma mapę nazwa→`inputSchema`; brak listy, pusty schemat (walidacja
  wyłączona po cichu) albo schema bez `type: object`/niepustych `properties`
  to jawny błąd startu perimetru. `McpClient::call` odrzuca nieznane narzędzie
  i argumenty niezgodne ze schematem kodem `SCHEMA_ERROR`, bez wysłania
  `tools/call` (dowód: workspace bez `.agent/state.db`, bo serwer tworzy stan
  dopiero przy wywołaniu). `McpError::Schema` niesie kod do `ToolResult` przez
  `into_tool_result()`, więc agent nie gubi go w `IO_ERROR`; `message()` nie
  dokleja kodu, więc `summary` ma go raz. Kontrakt wtedy (T1): `CONTRACT_VERSION = "0.2"`
  zgodne z `docs/contracts/mcp.md` v0.2 (dziś 0.3 — G43/G47); negocjacja — ten sam major i minor
  serwera ≤ minor klienta (serwer 0.1 OK, 1.0 odrzucony).
  Testy: `client_lists_tools_with_their_schemas`,
  `client_rejects_write_without_content_without_touching_the_server`,
  `client_rejects_unknown_tool_with_schema_error`,
  `client_still_executes_a_valid_write`,
  `tools_list_entry_without_schema_is_a_startup_error`,
  `tools_list_entry_with_empty_schema_is_a_startup_error`,
  `tools_list_without_tools_is_a_startup_error`,
  `contract_version_negotiation_accepts_older_minor_only`,
  `initialize_reports_contract_version_0_2`,
  `list_tools_exposes_input_schema_for_fs_write`.
  `make verify` 5/5: exit=0/0/0/0/0 (build/own-tests/demo/security/durability);
  tree-sha256=6a3a451211ebf17d1e2484a3bbeaf16665fbb6cae730c7fc8da50199035b4668
  (hash drzewa kodu z `checks/evidence.json`; hashe wyjścia zawierają czasy,
  więc są ważne tylko dla tego przebiegu).
  NOTE: fail-closed jest świadomy — awaria `tools/list` przy `spawn` kończy run
  statusem `FAILED_ERROR` bez żadnego efektu (patrz `docs/STATUS.md`,
  „MCP: klient waliduje schematy”). Numeracja w kolejności wdrożenia:
  T0=G39, T4=G34, T1=G41 (spec 2026-11-27 rezerwował G32 dla T2).

- [x] G42: walking skeleton hosta Python — to samo at-most-once, inny runtime (T2, #4)
  CHECK: make test-host; cd app && cargo build --quiet
  EXPECT: 31 testów OK (stan T2; dziś 120 — G47); host startuje, wykonuje `write`+`read` przez MCP,
          SIGKILL po efekcie → `unknown` bez duplikatu
  CWD: .
  EVIDENCE: 2026-11-28 — `host/` (stdlib): klient MCP ze schematami, SQLite
  `proposed/done/abandoned`, `unknown` po efekcie (exit 3), `complete` z
  `AND status='proposed'`. 31 testów Pythona wtedy (e2e 3, crash 2, gates 16,
  mcp 10) w `make verify`. Pomiar: start max 4,95 ms (budżet 300), p99 stdio 3,68 ms
  (budżet 20), zapis stanu p99 1,15 ms. Dewiacja `#core` (perimetr nadal pisze
  `steps`) opisana w ADR-006 jako przejściowa; `--stateless` w T3.
  NOTE: plan deterministyczny, nie realny provider; jeden host na workspace
  jeszcze nie wymuszony.

- [x] G44: profil agenta ogranicza narzedzia (T7, #9)
  CHECK: cd host && python3 -m unittest discover -s tests -p 'test_profiles.py'
  EXPECT: 22 testow OK; profil `research` nie moze pisac (DENIED, zero wywolania),
          nieznane narzedzie/zly poziom pamieci/zepsuty JSON = czytelny blad,
          traversal i sciezka absolutna odrzucone bez czytania pliku
  CWD: .
  EVIDENCE: 2026-11-28 — `host/ardntai_py/profiles.py`: format
  `{name, tools, memory, skills, persona, policies}`, walidacja fail-closed
  (`ProfileError` z nazwa pola i wartoscia), `allows(tool)`; `KNOWN_TOOLS`
  pilnuje literowek. `loop.run_task(profile=…)` sprawdza profil PRZED
  `tools/call`: narzedzie spoza profilu daje `DENIED`, `detail="profil '<nazwa>'"`
  i zero wywolan; brak profilu = dotychczasowa allowlista z `tools/list`.
  CLI: `--profile` szuka `profiles/<nazwa>.json` w workspace, potem w
  `profiles/` repo; `--profile-file` bierze jawna sciezke; blad profilu =
  exit 2 bez `.agent/state.db`. Przyklady `profiles/{research,writer,ops}.json`
  (research: fs.read+skill.load, writer: fs.read/write/append, ops:
  notify.send/fs.read/memory.ingest). Poprawka po review: nazwa profilu to
  jeden segment (`^[A-Za-z0-9_.-]+$`, bez `..`), a po `.resolve()` sciezka musi
  zostac w katalogu profili — traversal, sciezka absolutna i ucieczka
  symlinkiem daja `ProfileError`/exit 2 przed odczytem. `policies` walidowane
  (klucze ⊆ KNOWN_TOOLS, wartosci `allow|deny`), w v1 nieegzekwowane.
  Testy `test_profiles.py` (22): proby
  profili, walidacja, containment, bramka w petli, CLI end-to-end.
  `make verify` 5/5; `make verify-full` zielone.

- [x] G45: pamiec v1 z budzetem i proweniencja (T5, #7)
  CHECK: cd host && python3 -m unittest discover -s tests -p 'test_memory.py'
  EXPECT: 24 testow OK; sonda 20 faktow, budzet tnie wg priorytetu,
          `profile.md` nigdy nie ucinany, supersede bez duplikatu,
          nie-UTF8 pliki pomijane bez tracebacku
  CWD: .
  EVIDENCE: 2026-11-28 — `host/ardntai_py/memory.py`: poziomy `lite`
  (profile.md + memory/project.md), `pro` (+ facts/episodes), `ultra`
  (+ graph); priorytet `profile` > `project` > `facts` > `episodes` > `graph`
  > `fts`; budzet w tokenach = `ceil(znaki/4)`, przepelnienie usuwa cala
  sekcje o najnizszym priorytecie, a `profile` zostaje nawet nad budzetem.
  FTS5 indeksuje `.agent/transcripts/*.jsonl` w pamieci SQLite (brak FTS5 =
  puste `fts`, nie blad). Fakt ma `source_session`, `date`, `confidence`;
  ten sam `key` to jeden fakt — nowsza data wygrywa, przy rownej wyzsza
  pewnosc, identyczny tekst nie tworzy duplikatu. CLI `--show-context`
  drukuje `CONTEXT level=… budget=… used=… sections=…` i kazda sekcje z
  licznikiem tokenow, bez stanu i bez wywolan (exit 0 nawet bez binarki).
  Pomiar: workspace z profile.md + project.md + jednym faktem dał
  `used=28 sections=3` przy budzecie 1200. Poprawka po review: pliki pamieci
  i transkrypty nie-UTF8 sa pomijane (puste sekcje, exit 0), nie traceback;
  supersede zostawia tylko najnowszy fakt (historia wersji poza zakresem T5).
  Testy `test_memory.py` (24);
  pelny zestaw hosta 108 wtedy (e2e 3, crash 2, gates 16, mcp 10, profiles 22,
  memory 24, persona 31). `make verify` 5/5; `make verify-full` zielone.

- [x] G46: companion — karta persony, character_book, containment (T6, #8)
  CHECK: cd host && python3 -m unittest discover -s tests -p 'test_persona.py'
  EXPECT: 33 testow OK; kazde pole trafia do swojej sekcji, wpis ksiazki
          wchodzi tylko po slowie kluczowym (granica slowa, wielkosc liter
          bez znaczenia), budzet nie ucina `description`/`personality`/
          `scenario` (nawet przy 0), tnie `mes_example` → ksiazke →
          `first_mes`; pusta karta `{}` i zly/nie-UTF8 plik = czytelny
          `CardError`; `--persona` poza `personality/` (`../`, absolutna) =
          exit 2, a symlink uciekajacy z roota bez odpowiednika w repo tez;
          symlink `card.json` spada na karte z repo (exit 0)
  CWD: .
  EVIDENCE: 2026-11-28 — format karty to JSON `personality/card.json`
  (bez nowych zaleznosci; `character_book` jako lista obiektow nie wymaga
  wlasnej gramatyki jak Markdown). `host/ardntai_py/persona.py`:
  `load_card`, `parse_card` (`description` wymagany — `{}` to blad),
  `Card.sections(task, budget, turn=…, recent=…)`, `resolve_card_path`,
  `load_persona`, `default_card_path`. Stale sekcje `description`/
  `personality`/`scenario` sa zawsze-on i nigdy nie ucinane; `first_mes`/
  `mes_example` tylko w turze 0; wpisy `character_book` po `keywords`
  z granica slowa i bez wzgledu na wielkosc liter, z `priority` (wyzszy =
  wazniejszy, sekcja 3-4) i opcjonalnym `token_budget`.
  Budzet `ceil(znaki/4)`; kolejnosc ciecia: `mes_example` (5) → ksiazka
  (3-4) → `first_mes` (2), a `description`/`personality`/`scenario` zostaja
  nawet ponad budzet.
  Containment `--persona`: wzgledna sciezka od workspace, po `.resolve()`
  musi zostac w `workspace/personality` albo `repo/personality`; `../`
  i absolutna poza roots = `FAILED persona` exit 2. Symlink uciekajacy
  z roota jest odrzucany, ale gdy nazwa ma odpowiednik w repo (np.
  `card.json`), wygrywa karta z repo — exit 0, nie blad. Domyslna karta
  zawsze z repo — workspace nie nadpisuje persony.
  `--persona-file` to zaufane wejscie na dowolna sciezke. `--persona-budget`
  (600); `--show-context` dopisuje `PERSONA …` i `PERSONA_SECTION …`
  z tokenami bez stanu. Kotwica usunieta z runtime (persona zawsze-on;
  wroci, gdy pojawi sie kompakcja historii). Test `test_first_mes_is_the_third_cut_after_book`
  pilnuje trzeciego kroku ciecia. Testy `test_persona.py` (33);
  pelny zestaw hosta 120. `make verify` 5/5; `make verify-full` zielone.
- [x] G43: `effect_class` i trzy wyniki — `unknown` nie jest `failed` (T3, #5)
  CHECK: cd app && cargo test --quiet effect_class && cargo test --quiet unknown && cargo test --quiet stateless
  EXPECT: exit 0; 305 unit + 38 integration; klasy `read`/`idempotent`/`non_idempotent`/`irreversible`; `fs.read`/`fs.write` po crashu ponawialne; `fs.append` po crashu `unknown` bez powtórki; `--stateless` bez `.agent/state.db`; `UNKNOWN` → exit 3
  CWD: app
  EVIDENCE: 2026-11-28 — `tools::effect_class` (filtry: 2+16+4 testy lib,
  0+3+1 integration, exit=0,
  output-sha256=ef37825667d3e61d02658a99cbf31225ee639a1d45e8f6ce53ea4073ab06ed12,
  output-bytes=712; tree-sha256=9054e90076aa26ef0e9fd8e67ee35fdc10f9b2982e498bbceecf6d2574a30201).
  Mapowanie: `fs.read`/`skill.load` → `read`, `fs.write`/`memory.ingest` →
  `idempotent` (pełna treść + rename; ingest nadpisuje notatkę i dedupuje
  index), `fs.append`/`notify.send` → `non_idempotent`, nazwa spoza listy →
  `irreversible` (bezpieczna domyślna). `store::mark_unknown`/`reopen` zmieniają
  tylko `proposed`/`abandoned`; `complete`/`complete_with_outbox` tylko
  z `proposed` (identyczny replay to no-op). Semantyka crashu: `read`/
  `idempotent` → ponowienie (at-least-once), `non_idempotent`/`irreversible` →
  `unknown` bez efektu (at-most-once). Klasę bierze się z ZAPISANEGO wiersza
  (`row.tool`), nie z bieżącej propozycji modelu. Ścieżki `unknown`: błąd
  transportu MCP (`Timeout`/`InvalidJson`/`Rpc`/`Transport`) albo `IO_ERROR`
  narzędzia po efekcie dla klasy ≠ `read`; `Rpc`/`Transport`/`InvalidJson`
  oznaczają także niepewność przed efektem — koszt (możliwe „nie powtarzamy
  czegoś, co się nie stało”) jest świadomie akceptowany. `--stateless`
  (domyślnie off) nie czyta i nie pisze `store`; `.agent` może powstać jako
  efekt narzędzia (outbox `notify.send`, `trigger_inbox`), ale `state.db` nie.
  `UNKNOWN`/`DONE_UNVERIFIED` → exit 3 (jak host), `FAILED_*` → 1.
  Testy: `effect_class_covers_every_tool_and_only_read_may_repeat`,
  `unknown_comes_only_from_proposed_and_done_cannot_be_overwritten`,
  `reopen_resets_only_an_abandoned_step`,
  `crashed_write_is_retried_without_duplicating_content`,
  `append_after_crash_is_unknown_and_is_not_repeated`,
  `crash_class_comes_from_the_stored_row_not_the_new_action`,
  `ingest_after_crash_is_retried_because_it_overwrites`,
  `read_error_can_be_retried_and_is_not_unknown`,
  `io_error_after_a_non_idempotent_tool_is_unknown_not_failed`,
  `transport_fault_after_the_effect_is_unknown_and_does_not_repeat`,
  `perimeter_unknown_code_is_unknown_not_failed` (kod `UNKNOWN` z perimetru
  0.3 rozpoznany jak „nie powtarzaj”; `SKIPPED` z 0.2 tak samo),
  `v3_events_carry_effect_class_and_stay_readable_for_v2` (prawdziwy widok v2),
  `stateless_call_executes_the_tool_and_creates_no_state_database`,
  `stateless_still_validates_the_envelope_and_the_schema`,
  `stateless_does_not_deduplicate_step_ids`,
  `mcp_stateless_executes_without_creating_a_state_database`,
  `unknown_status_exits_with_3_and_failed_stays_1`.
  Kontrakt perimetru: `CONTRACT_VERSION = "0.3"` (`docs/contracts/mcp.md`),
  test `initialize_reports_contract_version_0_3`; negocjacja po majorze
  akceptuje tez 0.2, ale host Pythona wymaga 0.3+ przez `--stateless`
  (G47) — starsza binarka konczy start czytelnym bledem o wymogu wersji.
  `make verify-full` zielone: 305 unit + 38 integration, demo 47/47, fmt/clippy,
  docs gate, 120 testów hosta.
  NOTE: `notify.send` jest `non_idempotent`, `memory.ingest` `idempotent`
  zgodnie z `app/src/tools.rs`. Host Pythona miał wcześniej inne etykiety;
  T3b (G47) wyrównał je 1:1 i tę samą politykę retry po crashu. Wyjątek
  `cfg.mcp` (perimetr pisze `steps`) znosi `--stateless` + host bez sufiksu —
  patrz G47.

- [x] G47: host bez `#core` — `--stateless`, klasy efektów i jeden wiersz `steps` (T3b, #12)
  CHECK: cd host && python3 -m unittest discover -s tests
  EXPECT: 172 testow OK (stan po T10: e2e 3, crash 2, gates 24, mcp 12,
          profiles 22, memory 24, persona 33, provider 51, live 1 skipped;
          w T3b bylo 120);
          zero sesji `task='mcp'`, jeden wiersz
          `steps` na krok, `--stateless` bez `state.db` po stronie perimetru,
          crash `fs.append` → `UNKNOWN` (exit 3) bez duplikatu, retry
          `fs.write`/`memory.ingest` bez duplikatu, `notify.send` bez efektu,
          stary perimetr bez `--stateless` = czytelny blad o wymogu 0.3+
  CWD: .
  EVIDENCE: 2026-11-28 — `host/ardntai_py/mcp.py`: `McpClient.spawn(…,
  stateless=True)` dokłada `--stateless` do `ardntai mcp --workspace …`;
  nieudany handshake (starsza binarka odrzuca flage) daje `McpTransport`
  z „host wymaga perimetru 0.3+ (T3, `--stateless`)”. `store.CORE_SESSION_SUFFIX`
  usunięty, `loop.py` woła `client.call(…, session_id=session)` (jeden klucz).
  `EFFECT_CLASS` jest 1:1 z `app/src/tools.rs`; test
  `test_classes_are_parsed_from_the_rust_source` czyta match z tego pliku,
  więc parity nie jest deklaracją: `fs.read`/`skill.load` `read`, `fs.write`/
  `memory.ingest` `idempotent`, `fs.append`/`notify.send` `non_idempotent`,
  nieznane `irreversible`; `loop.retry_after_crash` = `read|idempotent`,
  a `store.reopen` przenosi `abandoned`→`proposed` tylko dla tej klasy.
  Retry jest polityką biblioteczną dla wywołującego, który zachowa sesję
  i plan; CLI `--resume` zamyka wiersz przed pętlą i raportuje `UNKNOWN`
  bez powtórki — testy nie obiecują retry z CLI.
  Testy: `test_e2e.py::test_write_then_read_is_done_and_persisted` (dwa
  wiersze na dwa kroki, jedna sesja, brak `task='mcp'`),
  `test_mcp.py::test_stateless_perimeter_creates_no_state_database` +
  `test_old_perimeter_without_stateless_fails_with_clear_error`,
  `test_gates.py::EffectClassTest` (4), `test_crash_policy_for_memory_ingest_and_notify_send`
  (parametryzacja idempotent→retry, non_idempotent→UNKNOWN),
  `test_proposed_write_left_by_a_crash_is_retried_not_duplicated`,
  `test_proposed_append_left_by_a_crash_is_unknown_and_not_retried`,
  `test_proposed_with_other_arguments_is_a_client_error`,
  `test_crash.py` (bez wiersza perimetru). `UNKNOWN` = exit 3
  (`loop.EXIT_CODES`). Host 120 testow (+12), `make verify-full` zielone;
  `app/` nietkniete (drzewo kodu bez zmian).

- [x] G48: provider OpenAI-compatible i realna petla decyzji (T10, #13)
  CHECK: cd host && python3 -m unittest discover -s tests
  EXPECT: 172 testow OK (provider 51, reszta bez zmian: e2e 3, crash 2,
          gates 24, mcp 12, profiles 22, memory 24, persona 33, live 1
          skipped); opcjonalny `test_live.py` z `ARNDTAI_LIVE=1` robi
          **jedno** żądanie (skip bez flagi/klucza); pełny live smoke (plik,
          transkrypt bez klucza) jest w `host/T10-EVIDENCE.md`
  CWD: .
  EVIDENCE: 2026-11-28 — `host/ardntai_py/provider.py`: klucz z
  `ARNDTAI_API_KEY` albo `~/.local/share/opencode/auth.json`
  (`["opencode-go"]["key"]`, sciezka nadpisywalna `ARNDTAI_AUTH_FILE`); base
  URL `ARNDTAI_BASE_URL` (domyslnie
  `https://opencode.ai/inference/go/openai/v1`), model `ARNDTAI_MODEL`
  (domyslnie `deepseek-v4.1-flash`), `urllib.request`, timeout 120 s,
  `Authorization: Bearer`. Narzedzia z `tools/list` ida jako
  `{type:"function",function:{name,description,parameters}}`; odpowiedz:
  `tool_calls[0]` albo fallback JSON `{"thought","tool","args"}` w tresci
  (takze blok ```json), inaczej finish. 401/403 → `ProviderAuthError`
  (CLI exit 2 przed efektem); timeout/siec/HTTP 5xx/zly JSON/zle
  `arguments` → `ProviderError` (FAILED, bez retry efektu).
  `loop.StepRunner` wydzielil wspolne bramki i stan z planu, wiec
  `--provider openai` ma te same `proposed`→efekt→`done`, allowliste,
  profil, schemat i polityke crashu; `_run_agent` dokłada personę, pamięć,
  profil/skille i listę narzędzi do system promptu, wysyła historię
  `assistant.tool_calls` + `role:tool` (fallback: `user [OBSERVATION]`),
  sumuje `usage`, a `--max-steps` bez finish daje `FAILED_BUDGET`.
  `mcp.child_env()` usuwa `ARNDTAI_API_KEY` z env perimetru;
  `provider.redact()` czysci błędy i myśl modelu przed logiem/transkryptem.
  Live (2026-11-28, auth file, bez ENV): `env -u ARNDTAI_API_KEY python3
  host/run.py -w /tmp/opencode/ardntai-t10-live --provider openai
  --max-steps 3 "write a.txt :: alfa; read a.txt"` → exit 0, `DONE`,
  `fs.write` + `fs.read` (natywne `tool_calls`), finish w 3. decyzji, plik
  `alfa` (4 B). Usage sumaryczny: 6581 prompt + 197 completion = 6778
  tokenów, `cost=0` (Go allowance), `list_cost` ~0.00049 USD, 3 żądania,
  zero retry. Klucz nie wystąpił w stdout/stderr/transkrypcie
  (`host/T10-LIVE-TRANSCRIPT.jsonl`, `host/T10-EVIDENCE.md`). Live ujawnił
  dwa wymagania opencode.ai: `User-Agent: ardntai/1.0` (Cloudflare blokuje
  domyslny UA Pythona, error 1010) i `x-opencode-session` (bez niego 400
  `MissingSessionID`); provider wysyła oba. Testy mock HTTP przez
  `http.server` (bez sieci): wire format, UA/session, tool_calls, fallback,
  401/403, zly JSON, `finish_reason=length`, siec, brak klucza, auth file,
  redakcja; petla `fs.write`+finish = DONE, budżet, błąd providera bez
  efektu, DENIED. Po review T10 fallback jest scisly: decyzja tylko jako
  cala tresc-JSON albo blok ```json na poczatku/koncu; JSON w srodku prozy to
  finish bez efektu. Wiecej niz jeden `tool_calls` daje `ProviderError`
  (jeden krok na zadanie, zaden cichy finish). Redakcja obejmuje `tool`,
  `args`, `output`, `thought`, `finish` i `reason` w stdout oraz transkrypcie;
  `cli.py` przekazuje klucz do `redact` takze po usunieciu go z ENV. Pusta
  odpowiedz bez `tool_calls` przy 0 krokach to `FAILED`, nie `DONE`. Plik auth
  musi byc regularny i ≤ 1 MB, uprawnienia szersze niz `0600` daja
  `RuntimeWarning`; `http://` w `ARNDTAI_BASE_URL` tylko dla localhost.
  Replay w trybie providera dopisuje `role:tool` z observation. 401/403 po
  pierwszym kroku to `FAILED` (exit 4), nie exit 2 — udokumentowane w README.
  `make verify-full` zielone; `app/` nietkniete.
  NOTE: live pokrył natywne `tool_calls`; fallback JSON ma tylko dowód
  testowy. `cost=0` wynika z allowance Go — `list_cost` to wartość
  katalogowa, nie obciążenie. Streaming i inni providerzy poza zakresem.

- [x] G49: strumien eventow v3 i zadania ze stdin (T8a, #10)
  CHECK: cd host && python3 -m unittest discover -s tests
  EXPECT: 182 testow OK (skipped=1; w tym 10 w `test_events.py`;
          reszta bez zmian jak G48: e2e 3, crash 2, gates 24, mcp 12,
          profiles 22, memory 24, persona 33, provider 51, live 1 skipped);
          `--json-events` pisze na stdout wylacznie JSONL `{at,kind,data}`,
          a logi na stderr; pierwszy event to `store`, potem `task`, a
          `summary` jest ostatni; bramki `RECEIVED`/`PLANNING`/
          `STEP_PROPOSED`/`SCOPE_CHECK`/`POLICY_CHECK`/`EXECUTING`/
          `OBSERVE`/`STOP_CHECK`; `--stdin-tasks` wykonuje dwa zadania i
          wysyla pierwsze `summary` przed EOF; `--once` nie czyta stdin;
          zly `-w` daje `error` + `summary` (exit 2) zamiast pustego
          stdout; 401 daje dokladnie JEDEN `error`; `tool_result_unknown`
          przy bledzie transportu append; klucz nigdy w
          stdout/stderr/transkrypcie (thought, args, output i
          summary.reason); kazdy test ma deadline
  CWD: .
  EVIDENCE: 2026-11-28 — `host/ardntai_py/events.py`: `EventStream` pisze
  jedna linie `{"at": <u64>, "kind": ..., "data": {...}}` (czas z
  `store.now_ts`), kazdy event przez `provider.redact_obj` z kluczem
  providera; `summary` normalizuje `FAILED`/`FAILED_STORE` do
  `FAILED_ERROR` kontraktu, a surowy status niesie dodatkowe `host_status`
  (pola kontraktu bez zmian, v3 czyta sie jak dotad). `loop.py`: opcjonalny
  `events=` w `run_task`/`_run_agent`/`StepRunner` (domyslnie `None`, wiec
  172 wczesniejsze testy dzialaja bez zmian) emituje `task`, bramki
  RECEIVED/PLANNING/EXECUTING/OBSERVE/STOP_CHECK, `thought` (w mocku
  `plan: <tool>`), `tool_call`/`tool_result` z `effect_class` (1:1 z Rust),
  `tool_result_cached` przy replayu, `tool_result_unknown`
  (`crash_before_result` / `effect_may_have_happened` z komunikatem
  „nie powtarzaj”), `denied` i `error`; transkrypt JSONL zostaje bez zmian.
  `cli.py`: `--json-events`, `--stdin-tasks`, `--once`; w trybie eventow
  stdout jest zarezerwowany na JSON (logi, `--json` i `--show-context`
  rozdzielone), stdin czytany leniwie (zadanie startuje po swojej linii),
  `summary` po kazdym zadaniu, exit code = ostatni niezerowy.
  Po review T8a: `error` przy 401/403 jest dokladnie jeden (petla nie
  dubluje eventu, ktory `cli.events.failure` emituje z wyjatku); zly `-w`
  daje `error` + `summary` (`FAILED_ERROR`, exit 2), bo strumien powstaje
  przed walidacja workspace; petla emituje tez `store_error` (z `redact`)
  i `store` (`path`, `journal_mode=wal`, `busy_timeout=5000` z
  `store.JOURNAL_MODE`/`BUSY_TIMEOUT_MS`, wspolnych z `connect()`); bramki
  maja pelny zestaw v3 (STEP_PROPOSED/SCOPE_CHECK/POLICY_CHECK + wczesniej
  uzywane); `summary.tool_calls`/`denied` licza eventy, nie wiersze
  `steps`; `--once` to jawny single-shot, ktory nie czyta stdin (test na
  pipe z drugim zadaniem); testy redakcji obejmuja `thought`, `args`,
  `output` i `summary.reason`; tautologiczny test pustego strumienia
  usuniety. `README.md` opisuje format i podlaczenie TUI/web; `app/`
  nietkniete, zero nowych zaleznosci (stdlib). `make verify-full` zielone.
  NOTE: eventy `tool_result_unknown` dla sciezki `store.complete` nie maja
  testu CLI (wymagalby awarii SQLite po efekcie); pokryta jest sciezka
  transportu. TUI jako konsument i rysowanie eventow to T8.

- [x] G50: TUI jako klient hosta — `tui --host` (T8b, #10)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests
  EXPECT: 309 testow unit + 43 integration (0 failed; w tym 4 unit: 2
          `host_client` z atrapa `tests/fixtures/fake_host.py` i 2 TUI —
          flagi hosta oraz render `tool_result_unknown`; 5 CLI `tui_host_*`),
          host bez zmian 182 (skip 1); `--host` domyslnie off, `--host-cmd`
          sam wlacza hosta; atrapa odsyla zadanie jako `task` i konczy EOF
          bez panic; REALNY host offline (`--provider mock --steps 3`,
          `write a.txt :: alfa; read a.txt`) konczy exit 0, wypisuje `DONE`
          (kroki 2, narzedzia 2), zostawia `a.txt` = `alfa`, a stderr
          pokazuje przyjete `--json-events --stdin-tasks --provider mock
          --max-steps 3`; brak hosta daje exit 2 i komunikat
          „nie mozna uruchomic hosta ... ARNDTAI_HOST_CMD".
  CWD: .
  EVIDENCE: 2026-11-28 — `app/src/host_client.rs`: spawn `host/run.py`
  (`ARNDTAI_HOST_CMD`/`--host-cmd`; domyslnie `python3 host/run.py` TYLKO
  z katalogu biezacego — brak szukania w gore od CWD, zeby nie uruchomic
  skryptu z niezaufanego katalogu), argumenty `-w <abs> --json-events
  --stdin-tasks --provider <p> --max-steps <n>`, stdout czytany liniami
  w watku i parsowany do `serde_json::Value`, stderr oprozniany przez
  `read_until` na bajtach + `from_utf8_lossy` az do EOF (pojedynczy
  nie-UTF8 bajt nie zabija pompy i nie blokuje rury; ostatnie 20 linii
  w `stderr_tail`), `send_task` pisze linie + flush, `close_stdin`,
  `shutdown`/`Drop` kill+wait. `app/src/tui.rs`: `--host` (domyslnie off)
  i `--host-cmd`; `App::poll_host` podaje eventy do tego samego
  `handle_event` (task pierwszy, `summary` zamyka ture), `submit_host`
  wysyla zadanie zamiast `agent::run`, `/quit`/Ctrl+C/Ctrl+D i blad
  terminala wolaja `shutdown_host`; `tool_result_unknown` v3 rysuje sie
  jako blad z powodem; przy EOF/bledzie TUI pokazuje do 5 ostatnich linii
  stderr hosta (`host(stderr): ...`). W trybie hosta naglowek composera
  pokazuje samo `host · <provider>` (bez rdzeniowego `always-approve`),
  a stopka i `summary` nie licza `skille N`. Wybor modelu, ustawienia,
  skille i bramka `ask` zostaja po stronie rdzenia — w trybie hosta ich
  nie ma (docs/TUI.md). Lista sesji i `/resume` nadal czytaja
  `.agent/sessions` rdzenia, host pisze `.agent/transcripts` — otwarte
  w #10. Dowod interaktywny: pty 120x38, `tui --host --provider mock -w
  /tmp/opencode/t8b-host-pty`, wpisane `write a.txt :: alfa; read a.txt`,
  `/quit` -> exit 0, `a.txt` = `alfa`, w ekranie `DONE`, zero panic.
  Snapshot `app/shots/t8b-host-tui.png` sha256
  `5b5eda37c51b1cd2a039c73e92ef4e6b664211850b17a79d5a9763f473fdebaf`
  — dowod wizualny, NIE bramka (nie jest uruchamiany w `CHECK`).
  `make verify-full` zielone, zero nowych zaleznosci (host stdlib, TUI bez
  nowych crate'ow). Stary tryb TUI bez regresji: 305 dotychczasowych
  testow unit i 38 integracyjnych przechodzi bez zmian.
  NOTE: brak hosta nie blokuje startu TUI — spawn jest leniwy, pierwszy
  `Enter` pokazuje blad w scrollbacku. Komenda z `--host-cmd`/
  `ARNDTAI_HOST_CMD` jest dzielona po spacjach (bez shella i cudzyslowow);
  sciezka ze spacja wymaga wrappera. Sesje hosta na liscie i `/resume`
  to osobny ticket; `--json-events` i format eventow nietkniete.

- [x] G51: agent widzi katalog — `fs.list` (T11, #15)
  CHECK: cd app && cargo test && cargo run -- demo && cd ../host && python3 -m unittest discover -s tests
  EXPECT: 317 testow unit + 43 integration (0 failed; +8 unit `tools::tests`
          list_*: korzen, podkatalog, `..`/absolutna/symlink poza → DENIED,
          `.agent` → DENIED i ukryty na liscie, limit 1000 + `truncated`,
          pusty katalog, brak katalogu → IO_ERROR, read-only/brak dryfu);
          demo 47/47; host 183 (skip 1; +1 test: profil `research` wola
          `fs.list`); `initialize` zwraca `contractVersion` 0.4, a klient
          0.4 akceptuje perimetr 0.3.
  CWD: .
  EVIDENCE: 2026-11-30 — `app/src/tools.rs`: `NAMES` ma 7 nazw,
  `effect_class("fs.list") = Read`, `is_mutating = false`,
  `resolve_dir` (brak `..`, brak sciezki absolutnej, canonicalize +
  `starts_with(root)`, symlink poza workspace → DENIED, `.agent` →
  DENIED takze po symlinku), wpisy `{name,type,size}` sortowane po nazwie,
  `MAX_LIST_ENTRIES = 1000` z `truncated`. Kontrakt `docs/contracts/mcp.md`
  v0.4 + `CONTRACT_VERSION = "0.4"`; host `EFFECT_CLASS`/`KNOWN_TOOLS`
  maja `fs.list` (parity test parsuje `tools.rs`), `profiles/research.json`
  listuje. `make verify-full` zielone, zero nowych zaleznosci.
  sha256: tools.rs=7eac700a6cf1d4808da7a9648b684ee7fa19bf5b18a14b1aa23a6b0ac294ebe7,
  loop.py=1c584bc59c93a3aa501653ec0a26f750a5495aa6339094c875cc4a1a57b2a009,
  profiles.py=bd4c9dba3df5abd2d21e8d2d5c9561c653e70487ecf1d1134579c7e47344f058.
  NOTE: `fs.list` czyta tylko metadane (`lstat`); symlink jest raportowany
  jako `symlink` bez podazania za celem, a alias do `.agent` jest pomijany
  na liscie.
- [x] G52: sesje hosta i wznowienie w trybie TUI (T8c, #14)
  CHECK: make verify-full
  EXPECT: 312 testow unit + 43 integration (0 failed), host 194 (skip 1;
          12 nowych: 9 w `host/tests/test_sessions.py`, 2 E2E historii
          w `test_events.py`, 1 w `test_provider.py`), `make verify` 5/5,
          `cargo run -- demo` 47/47; `--list-sessions --json` na pustym
          workspace zwraca `[]` i nie tworzy stanu (swiezy workspace bez
          `.agent`; istniejaca baza WAL moze dostac `-wal`/`-shm`); dwie tury
          tej samej sesji daja kroki dalej bez duplikatu i `tasks`
          `<id>`/`<id>-2`; nieznane `--session` to exit 2 bez stanu;
          `--resume --session <id>` to blad uzycia; `--stdin-tasks` to jedna
          sesja i druga tura widzi `messages` pierwszej; TUI `--host` czyta
          liste z `--list-sessions --json`, `Enter` ustawia `--session <id>`,
          odtwarza transkrypt plaski i zagniezdzony, a `kroki` licza sie
          z `provider_decision` (takze bez `thought`, syntetyczna mysl
          `plan: <tool>`), wiec nie ma `kroki 0`, gdy lista ma kroki > 0.
  CWD: .
  EVIDENCE: 2026-11-30 — `host/ardntai_py/sessions.py` (nowy): lista sesji
  z `state.db` otwartej `mode=ro` + `.agent/transcripts`; pola `id`, `task`,
  `started_at`, `status`, `steps` (decyzje: `provider_decision`, w planie
  `tool_call`), `tool_calls`, `denied`, `turns`, `last_at`; sort od
  najnowszej; `load_history` sklada `task_start`/`provider_decision`/
  `tool_result` do messages providera, a `max_step`/`session_exists` nie
  tworza stanu. `host/ardntai_py/cli.py`: `--list-sessions`, `--json` i
  `--json-sessions` (ta sama lista), `--session <id>` plus normalizacja
  `--resume <id>` (samo `--resume` zostaje recovery), walidacja nieznanego
  `id` = exit 2, `gate RESUME` i `task_start.resume` jawne w strumieniu.
  `host/ardntai_py/loop.py`: `continue_session=True` utrzymuje `id`, liczy
  `step_base` z `steps` i transkryptu (bez kolizji klucza), nadaje kolejny
  `tasks.id` (`<id>-2`, …) i wstrzykuje `history` przed nowym zadaniem;
  bez flagi stare znaczenie `session_id` (replay w tej samej turze) nietkniete.
  `host/ardntai_py/store.py`: `session_exists`, `task_count`, `max_step_id`
  (read-only). `app/src/host_client.rs`: `list_sessions()` uruchamia ten sam
  host (`--list-sessions --json`) i parsuje liste, `spawn(..., resume, ...)`
  doklada `--session <id>`; testy: lista z atrapy i argv resume.
  `app/src/tui.rs`: `host_resume`/`host_decisions`, lista hosta na starcie
  i po `summary`, `Enter` odtwarza `.agent/transcripts/<id>.jsonl` przez
  `host_transcript_events` (plaskie wpisy hosta i zagniezdzone `data`),
  `gate RECEIVED` ustawia `id` dla kolejnego spawnu, `n` zamyka stary host;
  etykieta `kroki` = decyzje, `narzedzia` osobno w wierszu, stopce i summary.
  Test TUI z atrapa `tests/fixtures/fake_host.py` (dwie sesje, wybor,
  historia, liczniki). Ograniczenie: historia jest tekstowa (brak
  `tool_call_id` i pelnej tresci finalnej odpowiedzi w transkrypcie), wiec
  provider dostaje `thought` + `[OBSERVATION]`, nie natywne `tool_calls`
  z przeszlosci. Po review (2026-12-01): `current_history` jest odtwarzane
  po KAZDEJ turze (druga linia stdin widzi pierwsza); E2E providera sprawdza
  `--session <id>` i `messages` z poprzedniej tury; licznik decyzji w TUI
  liczy `provider_decision` takze bez `thought` (syntetyczna mysl
  `plan: <tool>` w replayu), a test TUI przechodzi na plaski transkrypt
  produkcyjny i dodatkowo zagniezdzony; `--list-sessions` opisane jako
  „nie tworzy stanu” z udokumentowanymi `-wal`/`-shm`; `--resume --session`
  to blad uzycia; zostal jeden `gate RESUME` na ture (emiter w `loop.py`,
  usuniety z `cli.py`). Zero nowych zaleznosci (host stdlib, TUI bez nowych crate).
  `make verify-full` zielone; stary tryb TUI (bez `--host`) bez zmian.
  sha256: sessions.py `40f4b930cc7d31f0dc130bfc87f8b90eb77874c7215088d858322824860b5860`, cli.py `53a2b04c18c72a00334c8fdfe88419460ab244884be11fb7a0decf067d9eb86e`, loop.py `abeb175b67ff1d213648fe017d4acde5102cc21e57cdbe487765353a12a37929`, test_sessions.py `ea3d423e288be0a5a900544f87b92370294251a5f7c5f5317e3e17770189abb7`, test_events.py `0cc270a5c2e2eee9066acaf0b4b0325fd2b49ad911b2d411fbad915b469952d1`, tui.rs `59ee7af6f3eb4c1a2d177ce87b0bfa29d99e878a35117bfc0fe7cf979e065b23`.

- [x] G53: pelny slad audytu w transkrypcie hosta — te same kindy co strumien (T12, #16)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests
  EXPECT: 320 testow unit + 43 integration (0 failed); host 270 (skip 1; +11 w
          `test_transcript.py`: jawne `session_id` daje `task_start`, potem
          dokladnie jeden `store`, potem bramki; `task_start` + `store` i osiem
          bramek w kolejnosci dla kroku z narzedziem, `denied` profilu bez `tool_call`,
          `tool_result_unknown` transportu dokladnie raz, `store_error` z
          recovery w transkrypcie wskazanej sesji, `--resume` dopisuje
          `STOP_CHECK` → `task_end` do istniejacego pliku i nie tworzy pliku
          bez transkryptu, 401 → dokladnie jeden `error` → `STOP_CHECK` →
          `task_end`, redakcja `args`/`thought`/`reason`, zly workspace bez
          transkryptu ale z jednym `error` w strumieniu); `make verify-full`
          zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-01 — `host/ardntai_py/events.py`: `EventStream.emit`
  redaguje `data` przez `redact_obj`, a gdy `bind_transcript` wskazuje sink,
  zapisuje te sama, zredagowana tresc do transkryptu takze bez `--json-events`
  (poza `task`/`summary`, ktore maja tam `task_start`/`task_end`).
  `host/ardntai_py/loop.py`: `SessionLog` ma `secret` i redaguje kazdy wpis
  (ostatnia warstwa, defense in depth — `EventStream` redaguje wczesniej);
  `run_task` wiaze transkrypt **przed** `recover_interrupted` tylko dla
  `--resume` z istniejacym plikiem, wiec `store_error` z recovery trafia do
  sesji; nowe zadanie (takze jawne `session_id`) wiaze transkrypt po
  `task_start` i ma dokladnie jeden `store` (event `store` ze strumienia nie
  jest wtedy dublowany); `--resume` dopisuje
  `STOP_CHECK` → `task_end` tylko do istniejacego transkryptu i nie tworzy
  pliku, gdy go nie ma; `store` niesie `path`/`journal_mode`/`busy_timeout`,
  `STOP_CHECK` poprzedza `task_end`
  w obu petlach i na sciezce 401; `StepRunner` nie dubluje `tool_call`/
  `tool_result`/`tool_result_unknown`/`store_error` (strumien jest jedynym
  zrodlem, transkrypt jego zapisem). `host/ardntai_py/cli.py`:
  `unbind_transcript` na starcie zadania w `--stdin-tasks` i
  `events.failure(..., emit_error=False)` dla 401, zeby blad z petli nie
  powstal drugi raz; komunikat AUTH ma ten sam prefiks `provider: ` na obu
  sciezkach. `docs/contracts/events.md` opisuje transkrypt i dwa jawne
  wyjatki (recovery przed transkryptem nowego zadania, `--resume` bez pliku) bez zmiany wersji
  kontraktu. `make verify-full` zielone, zero nowych zaleznosci (host: stdlib).
  sha256: loop.py=4c4af9465d91cfd9bca2d1d64a22aa1d1d121ba56d4e641db7cb11e7c8d01d28,
  events.py=4d9ccbff59acce04593bd6471d5bf23f92df39e373162d6892830d1bd52f694f,
  cli.py=cc0fe128a0930344d06cecfbe824014030496bef471f804cf2e238317b6c27ce,
  test_transcript.py=d5fec0e457057886f579a2f0de9b65ef41fd4daf7ce296a3167df4b2d6c47fe1,
  events.md=42de69516a39ca8df545b191b946983c37ae0af922b0fbe54f54eb583175bd42.
  NOTE: transkrypt pozostaje eksportem — zrodlem prawdy jest SQLite
  `.agent/state.db`. `task` i `summary` nie sa dublowane; wpisy hosta
  `provider_decision`, `provider_error`, `tool_denied`, `tool_retry`,
  `tool_result_cached` sa bogatsze od strumienia i nie zmieniaja kontraktu.
  Dwa jawne wyjatki: (1) nowe zadanie (takze jawne `session_id`) — recovery
  biegnie przed transkryptem, wiec jego `store_error` jest tylko w strumieniu,
  a plik zaczyna sie od `task_start` i jednego `store`; (2) `--resume` bez
  transkryptu — raport jest tylko w strumieniu, plik nie powstaje.

- [x] G54: proaktywnosc hosta — `tick` default-deny, cooldown, cisza, worker (T13a, #17)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 320 unit + 43 integration (0 failed); host 270 (skip 1; 32 testy
          w `test_proactive.py`: default-deny bez `.agent`, zly JSON, nieznane
          `when`, puste `action`, `cooldown_hours < 1`, zly profil, granice
          `quiet_hours`, odrzucenie zadania przy `--tick`, `session_failed`,
          `denied` z transkryptu i inboxu oraz dedup `(at,tool,reason)`,
          `idle_hours` z mtime, brak stanu, worker jako sygnal, cisza przez
          polnoc, shadow, `max_per_day`, dry-run bez stanu, cooldown po
          udanym spawnie, brak cooldownu po bledzie spawnu i po
          natychmiastowym exit != 0, lock i zwolnienie locka, rownolegly
          lock, brak rekurencji, env/sesja widoczne w logu workera, sesja
          `worker-*` tylko z `ARNDTAI_WORKER=1`); `make verify-full` zielone,
          zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-01 — `host/ardntai_py/proactive.py`: reguly z
  `policies/*.json` (stala kolejnosc, zduplikowane `name` to blad);
  **default-deny** (brak plikow = zero akcji i zero `.agent`), walidacja
  fail-closed (zly JSON / nieznane `when` / puste `action` /
  `cooldown_hours < 1` / zly `quiet_hours` / zly `profile` → `PolicyError`,
  CLI exit 2 przed jakakolwiek akcja). Profil reguly jest rozwiazywany
  i walidowany przez `profiles.load_profile_by_name` **przed** spawnem.
  Sygnaly: status ostatniego `task_end`/`summary` (`FAILED*`), `denied`
  z najnowszego transkryptu i `.agent/trigger_inbox.jsonl` (dedup po
  `(at,tool,reason)`), `idle_hours` z mtime najnowszego transkryptu;
  transkrypty `worker-*` sa pomijane, wiec worker nie napedza kolejnego
  workera; brak transkryptu = brak stanu = brak wyzwalacza. Cooldown
  (`rules.<name>.last_run`) zapisuje **tylko udany spawn** w `--run`;
  dry-run nie tworzy `.agent/proactive.json` ani logu. `shadow_days` liczy
  sie od mtime pliku reguly, `max_per_day` jest globalnym budzetem
  odpalen/24 h (najnizsza wartosc); oba bez wpisu przy dry-run/shadow.
  `quiet_hours` to `[od,do)` w godzinach lokalnych (od != do), okno przez
  polnoc jako suma przedzialow. Log `.agent/policies.log` ma format Rusta
  `{"at","policy","effect","shadow"}`. Worker:
  `python3 host/run.py -w <ws> --once --provider <ten sam> --session
  worker-<name>-<epoch>-<pid> [--profile ...] -- "<action>"`,
  `start_new_session=True`, log `.agent/workers/<sesja>.log` (0600), env
  `ARNDTAI_WORKER=1`; krotki `wait(0.2)` odrzuca natychmiastowy exit != 0
  bez zapisu cooldownu. `--tick --run` bierze `.agent/proactive.lock`
  (`O_CREAT|O_EXCL` + pid) i zwalnia w `finally`; rownolegly tick daje
  `tick: locked`, exit 0, zero spawnow. Tick z `ARNDTAI_WORKER=1` konczy
  sie natychmiast. `host/ardntai_py/cli.py`: `--tick`/`--run` bez zadania
  i bez `--once`; konflikt z trybami zadania to exit 2; w env workera
  wymagane jest `--session worker-*`, zwykla literowka nadal daje exit 2.
  Przyklady przeniesione do `host/examples/policies/` (poza aktywnym
  `policies/`, wiec `-w .` nie zamienia ich w reguly). `host/README.md`,
  `policies/README.md` i `docs/STATUS.md` opisuja te same zasady.
  `make verify-full` zielone; zero zmian w `app/src/*`.
  sha256: proactive.py=7ae4251a2c66b9bc4001bc7d568c7d005ccd8a3091c64ef635dd84d8707c87e1,
  cli.py=f435ea5f16c4f2cd2dfce68b4e39847eeb1ad2e39497cfe6cf5f72d45adea986,
  test_proactive.py=1a94bf4379b8cb0fc94dac362a46083d9103d2bbf1b81e119d84270372316e05,
  example.json=3d55ac8384c234092416c21357daa2194df881f5e81a97d9a6c4bf137fd9d5bc.
  NOTE: to parytet semantyki `app/src/proactive.rs`, nie kopiowanie kodu.
  Cooldown jest per regula i liczy sie od faktycznego uruchomienia, wiec
  podglad nie zjada okna — roznica swiadoma wzgledem `tick` Rusta (tam
  dry-run loguje efekt). Worker nie czeka na wynik, wiec `tick --run` nie
  blokuje wolajacego; natychmiastowy blad jest jednak wykrywany krotkim
  waitem, zeby nie zjadl cooldownu.
- [x] G55: vault drugiego mozgu w kontekscie pamieci hosta (T13b, #18)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests
  EXPECT: 320 testow unit + 43 integration (0 failed); host 270 (skip 1
          z zbudowana binarka perimetru, 35 bez; +17 w `test_memory.py`: brak/empty vault
          bez sekcji, `index.md` + notatki z naglowkiem `(N notatek, ~T tokenow)`,
          kolejnosc index → najnowsza notatka, pominiety plik nie-UTF8, `lite`
          bez vaulta a `pro`/`ultra` z vaultem, uklad `vault::ingest` widoczny po
          `profile`, budzet tnie fakty przed vaultem i vault po `project`,
          `--show-context` z `SECTION vault priority=2` i exit 0, brak vaulta bez
          bledu, symlinki plikow do `/etc/hostname` i pliku poza workspace nie sa
          sledzone, symlink `index.md` pominiety, vault jako symlink katalogu poza
          workspace daje zero sekcji, notatka 8 MB czytana tylko do budzetu,
          mtime z przyszlosci przyciety (kolejnosc po nazwie), limit 200 notatek);
          `make verify-full` zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-01 — `host/ardntai_py/memory.py`: `PRIORITY` ma
  `vault: 2` (przed `facts: 3`), `LEVEL_SECTIONS` daje vault na `pro`/`ultra`.
  `_open_vault` wymaga, żeby `lstat(workspace/.agent-memory/vault)` był
  katalogiem, nie symlinkiem (`S_ISDIR`), `Path.resolve()` musi dać dokładnie
  `<realny workspace>/.agent-memory/vault` (symlink vaulta lub rodzica →
  `None`), a katalog jest otwierany
  `os.open(..., O_RDONLY | O_DIRECTORY | O_NOFOLLOW)` i `fstat` porównuje
  inode z `lstat` (TOCTOU). Lista i odczyt idą z fd katalogu
  (`os.listdir(fd)`, `os.lstat(name, dir_fd=fd)`, `os.open(name, O_NOFOLLOW,
  dir_fd=fd)`), więc containment liczy się od prawdziwego katalogu, nie od
  celu linku. `_vault_note_names` odrzuca symlinki i podkatalogi, przycina
  mtime z przyszłości do `time.time_ns()` i listę do `MAX_NOTES = 200`.
  `_read_note_at` czyta najwyżej
  `min(MAX_NOTE_BYTES, pozostały_budżet*4 + 1)` bajtów, więc 8 MB notatka nie
  jest ładowana w całości; nie-UTF8 (poza obcięciem granicy znaku) jest
  pomijany. `vault_section` dostaje pozostały budżet po sekcjach o wyższym
  priorytecie, a `MAX_NOTE_BYTES = 256 KB`. `--show-context` bez zmian w
  `cli.py` drukuje `SECTION vault priority=2 tokens=…`. `host/README.md`
  i `docs/STATUS.md` opisują poziomy, kolejność, cięcie oraz brak podążania za
  symlinkami, wymóg realnego katalogu i limity. `make verify-full` zielone,
  zero zmian w `app/src/*`, zero nowych zależności (host: stdlib).
  sha256: memory.py=4990efa9491d9c7bbc2b1d89c8fd216776409c89299e38e782b85db8976d0d9d,
  test_memory.py=cf74f73aedcf740750d6443b5fab5453318214668c78da7ef6c6cb4b12360310,
  README.md=f33c0a16ebb4a52d15acc24471f7eb6638b7bbcc5f7c50590d55929ee9ded808.
  NOTE: `vault` czyta tylko pliki bezpośrednio w katalogu vaulta — podkatalogi,
  symlinki plików i vault jako symlink katalogu są ignorowane. Vault bez
  `index.md`, ale z notatkami, nadal tworzy sekcję; pusty vault to brak sekcji.

- [x] G56: sekwencyjne `tool_calls` w jednej decyzji modelu (T14, #19)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 320 unit + 43 integration (0 failed); host 270 (skip 1 z zbudowana
          binarka perimetru, 35 bez; +15 wzgledem stanu sprzed T14, m.in. w
          `test_provider.py`, `test_sessions.py` i `test_events.py`: dwa `fs.write` w jednej decyzji → dwa pliki, dwa
          wiersze `steps` i dwa `role: tool` z `tool_call_id`; `fs.read`+
          `fs.list` → oba wyniki w kolejnej turze; `unknown` w pierwszym
          wywolaniu → drugi niewykonany i zero efektu; `DENIED` w drugim →
          pierwszy efekt zostaje, sekwencja przerwana; duplikat i pusty
          `call_id` → zero plikow i zero wierszy; granica 8 dozwolone / 9
          odrzucone; crash miedzy krokami → wczesniejszy `done`, nastepny
          `proposed`→`abandoned`/`unknown`; budzet wyczerpany paczka + finish
          → `DONE`, + narzedzia → `FAILED_BUDGET` przed efektem; historia
          2 wywolan odtworzona jako 2 `role: tool`; przerwana paczka domyka
          brakujace odpowiedzi syntetycznym `INTERRUPTED` (kazde id ma
          `role: tool`), pelna paczka bez syntetyka; pojedyncza decyzja bez
          regresji); `make verify-full` zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-01 — `provider.Decision.tool_calls` (`ToolCall`: name,
  args, call_id) zachowuje 1–8 wywolan, a pola `tool`/`args`/`tool_call_id`
  wskazuja pierwsze z nich (pojedyncza decyzja i fallback JSON bez zmian).
  Kazde `call_id` musi byc niepuste i unikalne w paczce; duplikat, pusty id
  albo brak id to `ProviderError`, a petla powtarza te sama walidacje przed
  efektem (FAILED, zero wierszy `steps`). Wiecej niz 8 wywolan to blad przed
  pierwszym efektem. `_run_agent` wykonuje wywolania po kolei: kazde ma
  wlasny monotoniczny `step_id`, bramki `STEP_PROPOSED`/`SCOPE_CHECK`/
  `POLICY_CHECK`/`EXECUTING`/`OBSERVE`, wiersz `proposed`→`done` i observation
  jako osobne `role: tool` z tym samym id; historia ma jedna wiadomosc
  assistant z cala lista, potem wyniki w kolejnosci. Pierwszy `unknown`/blad
  przerywa sekwencje bez wykonywania kolejnych wywolan (at-most-once per
  krok). `--max-steps` liczy kroki: paczka wieksza niz pozostaly budzet nie
  wykonuje sie czesciowo, a paczka, ktora wyczerpuje budzet, dostaje jedna
  ture providera bez prawa do narzedzi — finish daje `DONE`, prosba o
  narzedzia `FAILED_BUDGET` przed efektem. `provider_decision` zapisuje pelna
  liste `calls` (`{name,args,id}` po redakcji), a `sessions.load_history`
  odtwarza wszystkie `tool_calls` i `role: tool` po id; po crashu w srodku
  paczki brakujace odpowiedzi dostaja syntetyczny
  `{"ok": false, "code": "INTERRUPTED"}` (spojny z `abandoned`) w kolejnosci
  wywolan, bez duplikowania istniejacych, wiec kazde `tool_call_id` ma
  odpowiedz i OpenAI-compatible nie odrzuca historii (400). Stare transkrypty
  bez `calls` zachowuja tekstowy fallback `[OBSERVATION]`. `host/README.md`
  i `docs/STATUS.md` opisuja semantyke, id, limit 8 i budzet. `make
  verify-full` zielone, zero zmian w `app/src/*`.
  sha256: provider.py=f03b1cdc4eeffacfccbcb3d7a75754c4931b927205eacc5b2aa49e653d7918de,
  loop.py=5f2092b26731d801faee1804f89af85c2a1b3bd080e576c432d676cd1faad051,
  sessions.py=ac22877496e01146ce9af942e05420d40932aa9416faf084693f2d29f9beff3a,
  test_provider.py=da8858b05fdd8e8c50a5154b31d03fae57fafce0424b324b5e0736e34e831e11,
  test_sessions.py=3a8c97b82ed74a8b800b414889941825c74e5272b1f508b6698d216764126be9,
  README.md=f33c0a16ebb4a52d15acc24471f7eb6638b7bbcc5f7c50590d55929ee9ded808.

- [x] G57: wbudowany scheduler — tick bez zewnętrznego crona (T15, #20)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 337 unit + 43 integration (0 failed; `app/` nietknięte); host 410
           (skip 1 z zbudowaną binarką perimetru; +27 w `test_schedules.py`:
           add every/at, list/JSON, rm, on/off, off-all, zły spec
           (`--every 0`/tekst, `--at 25:00`, oba/żadne flaga+exit 2),
           duplikat, list bez `.agent`, due/not-due `every`/`at`
           ze wstrzykniętym zegarem, jedna sesja na okno, limit 10/h,
           STOP, `--tick` woła tick, `--serve` odrzuca task;
           +5 po review: off/on nieznanej na świeżym ws bez `.agent`,
           drugi serve pod lockiem nie odpala, lock sprzątany po batchu,
           ogon batcha tnie SUPPRESS przy 10/h, STOP między batchami);
           `make verify-full` zielone, zero nowych zależności, bez sieci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/schedules.py` (nowy): tabela
           `schedules` (`name` PK, `kind` `every`/`at`, `spec`, `task`,
           `profile`, `enabled`, `last_run`) + `schedule_runs` (`at`) w
           `.agent/state.db` (ten sam kształt też w `store.py::SCHEMA`,
           żeby `store.init()` zakładał je przy starcie `run_task`).
           `parse_spec` fail-closed (zły spec = `ScheduleError` PRZED
           pierwszym zapisem; CLI: exit 2); odczyty (`list`) otwierają bazę
           `mode=ro` i nie tworzą `.agent` (brak pliku = `[]`).
           Należność: `every` gdy `now - last_run >= sekundy`, `at` gdy
           dzisiejsze `HH:MM` lokalnie minęło, a `last_run` jest starsze
           (max jedno odpalenie dziennie; wyłączony nigdy).
           `serve_once` (jedna iteracja, wstrzykiwany `now`/`run_fn`):
           `mark_fired` (`last_run = now` + wpis w `schedule_runs` + prune)
           PRZED efektem — jedna sesja na okno także przy crashu; limit
           trwały max 10/h (jak T20): przekroczenie → `SUPPRESS` całego
           batcha, zero spawnów. `serve_forever`: poll co 30 s, lazy spawn
           perimetru (wpisy `--tick` nie potrzebują binarki), kill-switch
           `.agent/STOP` albo zero włączonych (po `--schedule-off all`) →
           exit 0; worker nie serwuje. Odpalenie to ten sam `run_task`
           (bramki, journal, wpis `trigger` `source: schedule:<nazwa>`);
           task `--tick` woła `proactive.tick(run=True)` z tymi samymi
           regułami/cooldownem/lockiem. CLI (`cli.py`): `--schedule-add`
           (task po `--`, profil z `--profile`), `--schedule-list [--json]`,
           `--schedule-rm`, `--schedule-on/off` (`all` = wszystkie),
           `--serve`; nie łączą się z trybami zadania/tick/events/review.
           `host/README.md` (semantyka, strażnicy, limity) i `docs/STATUS.md`.
  sha256: schedules.py=a80ac80ff647, cli.py=028cb486b403, store.py=464d5a82087e,
           test_schedules.py=45d3f4e96557, README.md=dca832c2976e,
           STATUS.md=ffe70ca77547.
  NOTE: hashe liczone przed dopisaniem G57 do `GATES.md` (sam wpis zmienia
        hash bramki, jak w G56/G63).
  FIX (review T15): TOCTOU limitu — cały batch pod nowym lockiem
        `.agent/schedules.lock` (`O_CREAT|O_EXCL` + pid, martwy usuwany raz,
        jak `proactive.lock`): check 10/h + `mark_fired` + odpalenia atomowo
        wobec drugiego serve (ten widzi `locked`, exit 0, zero spawnów);
        `set_enabled` waliduje nazwę na odczycie read-only PRZED zapisem
        (off/on nieznanej na świeżym ws = exit 2, zero `.agent`).
        Granice w `host/README.md` (lock = jeden serve naraz; STOP/off-all
        między batchami, nie w środku `run_task`; zmiana czasu/DST przy
        `at` może pominąć/zdublować dzień).

- [x] G63: ask → apply → verify → save po `accept` (T21, #26)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  (w tym e2e `--review-accept` na realnej zbudowanej binarce — `require_binary`, skip bez binarki)
  EXPECT: 323 unit + 43 integration (0 failed; +3 wzgledem stanu sprzed T21:
          rejestr 14 komend, 2 `review_run`, 1 TUI spoza hosta); host 289
          (+19 w `test_review.py`, skip 1 z zbudowana binarka perimetru);
          `make verify-full` zielone (fmt --check i clippy -D warnings czyste),
          zero nowych zaleznosci (host: stdlib), bez sieci w testach.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/review.py` (kolejka
  `.agent/review.jsonl`: `propose` → `pending`, `decide` → `accepted` /
  `rejected`, `accept_and_run` → `done` / `failed_verify` / `failed` +
  wpisy `review_decision` / `review_result` w transkrypcie sesji).
  `propose` waliduje przy zapisie (fail-closed): narzędzie w `ALLOWED_TOOLS`
  (`loop.EFFECT_CLASS`, parytet z `tools::NAMES`), `path` bez `..` /
  bezwzględnego / `.agent` (parytet z `tools::resolve`); błąd to exit 2
  i zero wpisu, a pełny schemat `inputSchema` sprawdza dopiero `accept`.
  Zepsute wiersze idą do `.agent/review.bad` (quarantine, bez duplikatów).
  `accept` wykonuje TYLKO zamrożone `{tool, args}` jednym krokiem
  `StepRunner.attempt` (profil, allowlista, schemat, `proposed` przed
  efektem), potem `verify` świeżym `fs.read` surowym `client.call`
  (zero wierszy `steps`; `expect.contains` / `expect.equals`, bez `expect`
  sam wynik `ok`), potem `save`; `failed_verify` bez ponowień, `reject`
  bez efektu. Tick z `"review": true` (`proactive.py`) kolejkuje akcję
  zamiast spawnować workera (dedup po identycznym `pending`, cooldown
  i budżet jak przy spawnie, dry-run nic nie pisze). CLI `--review-list` /
  `--review-propose` / `--review-accept` / `--review-reject`
  (`--review-reason`); TUI w trybie `--host`: `/review`, `/accept <id>`,
  `/reject <id>` (`commands.rs`, `host_client::review_run`, `tui.rs`;
  poza hostem komendy tłumaczą wymaganie `--host`).
  OVERLAP Z #21/T16: pełna kolejka review należała do #21/T16, ale #21 nie
  jest zaimplementowane — ten ticket PRZEJMUJE jej minimum (plik kolejki,
  statusy, decyzje, komendy hosta i TUI). Przy merge rozliczyć tak: #21/T16
  ma się oprzeć na `review.py` + flagach CLI z tego ticketa i dobudować
  jedynie brakujące (np. stany pośrednie, priorytety, notyfikacje), a nie
  dublować kolejki ani `GATES.md` (G63 tu, nie w #21).
  sha256: review.py=8c305fc87c05e6453d4a8eb2369b660db758ccb0895731d603d0a22edbe9d9ef,
  proactive.py=1b66cf785b24046fd5f829742565cc131a401a01058f369dbeedda3787abbfa5,
  cli.py=2cfd6ea2651f0f27cd4b1091d742639a7f1029f42c117a28e6d37720b017c238,
  test_review.py=6cf3b7c69d93812fc7305cf0aba76cf21c9206f3a6cad5e3c0e6a24cd4461470,
  commands.rs=0b40d38fb9e782e61a1e8c38bb1095828ab920cdcb40a48c1158f5fa95786c46,
  host_client.rs=41b37b8266b1691df970fb33b8773497db0168260a00380c6898dc2ab34bc6b3,
  tui.rs=8e9962aa2f37fe0d51b5f1e21f835873f455976a60708d8f129f67600f00fefd,
  host_README.md=6912bc0cdfadadfea7c7218fcbf820642daa4f111a544d57ea8892924a3fd918,
  docs_TUI.md=dee75489ea4fc1a83c573b1f2623b6dfda8fecef2e1545b78e8cbf547c7464e1,
  docs_STATUS.md=b420f3bc51008304c1ec2c3db2e1268da74839d42ca179d67e786f95d0e3b04d.
  NOTE: hashe liczone przed dopisaniem G63 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56).
- [x] G64: judge-gate przed akcja (T22, #27)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 320 unit + 43 integration (0 failed); host 294 (24 w
          `test_judge.py`: czyste read-only real, odczyty z traversal/
          absolutem/`.agent`/kodowaniem vetowane, zwykly zapis real,
          traversal/absolut/`.agent`/`~`/shell-token i duzy zapis to
          `niebezpieczne`, limit w bajtach UTF-8, kodowane `%2e%2e`/`..%2f`/
          `.AGENT`/podwojne kodowanie odrzucone, symlink poza workspace i w
          `.agent` odrzucone bez `proposed`, puste efekty to `spam`, real
          przechodzi z gate `JUDGE` w strumieniu i transkrypcie, spam
          pomijany bez bledu sesji (`skipped`/`SPAM`, drugi krok dalej
          `done`), niebezpieczne odrzucone jak `DENIED` (`reason=JUDGE`,
          exit 4, zero wywolania), ponizej progu eskalacja `NEEDS_HUMAN`
          (exit 3, brak `proposed`, wpis `tool_needs_human`, nic do
          recovery), secret redagowany takze na sciezce planowej, prog z
          `judge.json`/env/CLI, zly prog fail-closed, prog 0.0 nadal
          odmawia, brak regresji normalnych zadan; `test_transcript.py`:
          9 bramek z `JUDGE` po `POLICY_CHECK`); `make verify-full`
          zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/judge.py`: offline `classify`
          (`real` 1.00 read-only o czystej sciezce / 0.90 zwykla akcja;
          `niebezpieczne` 0.95 denylist i kanonizacja symlinkow / 0.85 duzy
          zapis w B / 0.90 nieznane narzedzie; `spam` 0.80) przed `proposed`
          (bramka `JUDGE` po `POLICY_CHECK`, przed `EXECUTING`). Sciezki
          najpierw przez normalizacje (`unquote` x3, NFC, `PurePosixPath`,
          `.agent` case-insensitive); kanonizacja `resolve()` wzgledem
          workspace — symlink poza workspace albo w `.agent` to
          `niebezpieczne`. Odczyty vetowane jak zapisy (`.agent` lezy W
          workspace, containment perimetru by go przepuscil). Precedens:
          najpierw prog, potem klasa. Pewnosc < `judge.threshold`
          (domyslnie ostroznie 0.80; CLI > env `ARNDTAI_JUDGE_THRESHOLD` >
          `<ws>/judge.json` > domyslny; zla wartosc = `PlanError`/exit 2)
          eskaluje do `NEEDS_HUMAN`. `spam` zwraca `observation {ok,
          skipped}` i idzie dalej (takze w paczce providera),
          `niebezpieczne` emituje `denied` z `reason=JUDGE`.
          `summary.status=NEEDS_HUMAN` + `host_status` (kontrakt
          v3-przyrostowy: nowy `stage` i `status`, nie nowy `kind`; stary
          konsument toleruje nieznane statusy); exit 3 znaczy „nie
          wykonano, czlowiek wymagany” (gwarancja zero-efektu — nawet
          `proposed` nie ma), w przeciwienstwie do `UNKNOWN` po crashu
          („efekt mogl zajsc”); kod exitow bez zmian. `secret` przekazywany
          jawnie do `StepRunner` takze na sciezce planowej (redakcja
          `args` w strumieniu i transkrypcie). `host/README.md` (sekcja
          Judge + progi + precedens), `docs/STATUS.md`,
          `docs/contracts/events.md` (stage `JUDGE`, status `NEEDS_HUMAN`).
          Live: `write`+`read` DONE z dwoma gate `JUDGE`; `write ../evil.txt`
          FAILED DENIED; `--judge-threshold 0.99` NEEDS_HUMAN exit 3, zero
          pliku. `make verify-full` zielone, zero zmian w `app/src/*`.
  sha256: judge.py=5301ad78d5125ca2a1278453439669e69d9cf46cf40998ee390dea2f2bf88280,
  loop.py=16d1a769f543e009000ee083d6afb8bf7f88d14392960b4acc431dd0a1c2317e,
  cli.py=0d4b0af616214c556af88b64c5c12f15af32437372c0527e31cac90a2de7e178,
  events.py=bc07a8b4e3aa45fbe7a65f46a0194f70143e33cc3093ce72810d80ce97381f32,
  test_judge.py=2eb98970360c87a02e44fd5c40b8647c3e6e101f56ff7ea8cd0760b03ec8e021,
  test_transcript.py=ef7df91a3e77f4d53006d99d83ad4d84ece6edcd25a0df56702c9184fa820abd,
  README.md=9d706a1dcbbed575013527be7881ea019b62f72fdddb3c3a3b8b84dc98575066.

- [x] G61: szablony startowe -- `--init` (T19, #24)
  CHECK: cd host && python3 -m unittest discover -s tests
  EXPECT: 395 testow OK (skip 1; 12 w `test_init.py`: init kazdego szablonu,
           brak nadpisywania (SKIP z wpisem, exit 0), nieznany szablon = exit 2
           bez kopiowania, `--init --list` (tekst i `--json`), brak aktywnych
           polityk (`policies/*.json`), brak sekretow/symlinkow, profile
           i karty parsowalne, init potem `--show-context` z profilem
           z workspace, odrzut `..`/sciezki, samo `--init` = exit 2);
           `make verify-full` zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 -- `templates/` (`pilot-badacz`: profil `research`,
           pamiec `pro` + FTS; `pilot-pisarz`: profil `writer`, `lite` +
           zalazek vaulta; `pilot-ops`: profil `ops`, `pro`, tick + review):
           kazdy z `profiles/*.json`, `memory/project.md`, karta
           `personality/card.json`, `policies/README.md` (zero `*.json`,
           default-deny po inicjalizacji jak T13a) i `README.md`.
           `host/ardntai_py/init_templates.py` (nowy): `list_templates`,
           `resolve_template` (jeden segment, containment po `resolve()`),
           `init_workspace` (COPY/SKIP bez nadpisywania, symlinki pomijane,
           zero `.agent`, zero perimetru). `host/ardntai_py/cli.py`:
           `--init [SZABLON]` + `--list` (osobny tryb jak `--tick`;
           `--list` tylko z `--init`, zadania i inne tryby to exit 2).
           `host/README.md` (sekcja Szablony + uklad), `docs/STATUS.md`
           (sekcja T19, licznik hosta 383 -> 395).
           `app/` nietkniete (Rust bez zmian).
  sha256: init_templates.py=ba13a6f3278e1d14269a268fae684d1bce04655b1bcbd8d86d937a4ae22d1b5f, cli.py=75c5361f4cfba83289285f0df4500f95e1495eee1faaec3c7a159e586035114e, test_init.py=329f88d0206c98a06fbc4e9f06183c9c8905770e1c28134062656a3b24789a6e, README.md=d607cea06e497e761189a217990c45c685b5fba37fb46d65383f41dd358efc5a, STATUS.md=493d1f7c6a0962654605b29d54a6a02a0e49fe7984b15069bf62036f36e01c30.
  NOTE: hashe liczone przed dopisaniem G61 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63).

- [x] G62: event-trigger — agent startowany zdarzeniem, nie człowiekiem (T20, #25)
  CHECK: cd host && python3 -m unittest discover -s tests
  EXPECT: 294 testow OK (skip 1; 24 w `test_triggers.py`: inbox happy path
          (plik → sesja, `done/`, wpis `trigger` w transkrypcie), zly JSON
          → `failed/` + log bez crashu, brak `task`/obiekt spoza JSON,
          watch: dopasowanie regexu i drugi skan nie powtarza (offset),
          dry-run nic nie tworzy i nic nie rusza, dedupe w drugim
          przebiegu (zero nowych sesji), limit 21 zdarzen → `SUPPRESS`
          + zero spawnów + brak `state.db`, redakcja `Bearer` w transkrypcie,
          brak zrodel → exit 0 bez `.agent`, `--watch` bez `--match` i zly
          regex → exit 2; review: `--watch` poza workspace (`/tmp`, `/etc/
          hostname`, `../`-escape) → exit 2 i zero odczytu (brak payloadu
          w sesji/logu), skan 5 MB pliku (sparse) → `SKIP truncated` + FIRE
          z ogona, regex >200 znakow → exit 2 a `(a+)+$` konczy sie bez
          zawieszenia, lock (`acquire` 2× + CLI z zywym pidem → `locked`,
          zero spawnów, inbox nietkniety), symlink w inboxie → `failed/`
          bez czytania (cel nietkniety, brak sesji), podkatalog inboxu
          ignorowany, `ARNDTAI_WORKER=1` → zero spawnów, dry-run 20 HITow
          nie zjada budzetu (potem 20 FIREow), offset awansuje przy zlym
          planie (drugi skan: `brak zdarzen`)); `make verify-full` zielone,
          zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/triggers.py` (nowy): `collect`
          (inbox `*.json` + watch od offsetu, bez efektow ubocznych),
          `decide` (dedupe `sha256(task + NUL + payload)` 10 min + limit
          20/min na batch: przekroczenie → caly batch `suppress`, zero
          spawnów), `consume_bad_files` (`failed/` + `events.log`),
          `mark_fired` + `_save_state` (atomowo, jak `proactive.py`),
          `trigger_entry` (redakcja przez `provider.redact`).
          Review: `resolve_watch` (containment po `resolve()`, poza → exit 2),
          `compile_pattern` (max 200 znakow), `_read_watch` (cap 1 MB ogona,
          `truncated`, strip NUL-i), odrzut symlinkow w inboxie,
          `acquire_lock`/`release_lock` (jak `proactive.lock`).
          `host/ardntai_py/cli.py`: `--events`/`--watch`/`--match`
          (dry-run vs `--run`; `--run` tylko z `--tick`/`--events`;
          brak zrodel → exit 0 bez `.agent`; worker nie odpala).
          `host/ardntai_py/loop.py`: `run_task(..., trigger=...)` pisze
          `trigger` po `task_start` (redakcja w `SessionLog.event`).
          Dry-run: `HIT`/`SKIP`/`SUPPRESS`/`BAD`; `--run`: `FIRE`/sesja
          `event-<hash8>-<epoch>`, inbox → `done/`, offset tylko w `--run`.
  sha256: triggers.py=c67c5bc59a533f874ac298e5f4fca623c27bdf26ffeaa3a726c7e7e3ed917f68,
          test_triggers.py=1916d920de5474209fdc30b0ec94236e4a489e1c393b86b6379a2db669fcc4dd,
          loop.py=c7cc5e83e7ef45231375851f1dc1592987521fc8204710da285718578277620b,
          cli.py=7c44ff48141f9a8613743b7148a0aa904aea274b53ca665cf178f713d7af42e7.
  NOTE: v1 tylko `--provider mock` (zdarzenie to tekst planu); brak
        `--profile`/`--persona` (osobny ticket); payload inboxu to jego
        `task` (hash z NUL jako separatorem). Review: SUPPRESS dotyczy spawnów — kwarantanna `failed/` idzie dalej; skan ucina NUL-e (szum ogona sparse); offset awansuje w `--run` bez suppress (takze skip/zly plan).
- [x] G66: raport „praca przede mna" — `--since-checkin` / `--checkin` + sekcja TUI (T24, #29)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 328 unit + 43 integration (0 failed); host 286 (skip 1 z zbudowana
          binarka perimetru; +16 wzgledem 270 sprzed T24 w `test_checkin.py`:
          brak pointera = pierwszy check-in, zapis ISO z mikrosekundami
          i parsowanie (takze formaty `Z` i ulamkowe), zepsuty pointer =
          flaga `pointer_invalid`, lista zdarzen tylko od pointera, granica
          mikrosekundowa (zdarzenie sprzed checkinu w tej samej sekundzie
          odpada, nowsze wchodzi raz; calkowity pointer wstecznie
          kompatybilny: granica wchodzi raz), tlo jako suma sygnalow bez
          dedupu (`total == ticks + workers + events`), `v: 1` w raporcie
          i w CLI, duzy transkrypt (~2 MB, 20k linii) strumieniowo < 10 s,
          brak stanu = pusta lista exit 0 bez tworzenia `.agent`, brak
          tworzenia sesji, `--checkin` przesuwa pointer, e2e zadanie laduje
          w raporcie z czekaniem na granice sekundy); `app/src/*`:
          `FocusReport` parsuje JSON hosta, pierwszy check-in z hintem,
          sekcja na starcie trybu hosta (atrapa), `/checkin` przesuwa pointer
          tylko w hoscie (rdzen = hint), blad spawna i zly JSON daja
          pierwszy check-in zamiast zer/paniki, pomoc i podpowiedzi licza
          12 komend; pointer `.agent/last_checkin` (ISO z mikrosekundami,
          UTC); raport tylko do odczytu (brak stanu = exit 0); brak
          pointera = „pierwszy check-in" + hint; wyjscie z TUI nie rusza
          pointera (tylko jawny `--checkin` / `/checkin`); sekcja znika
          pierwsza na niskim ekranie; `make verify-full` zielone, zero
          nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/checkin.py`: `read_pointer` /
          `pointer_epoch` (ISO + `Z` + ulamki, brak/zepsuty = `first_checkin`) /
          `write_pointer` (mikrosekundy, jedyny zapis) / `_iter_transcript_events`
          (generator, O(1) RAM) / `collect_events` (kindy kontraktu od `since`,
          sort at/sesja/kind, cap 50) / `count_background` (suma sygnalow
          ticks + workers + inbox, bez dedupu) / `report` (`v: 1`) +
          `render_text`. `cli.py`: `--since-checkin` (tekst/`--json`)
          i `--checkin` (raport + przesuniecie), oba bez sesji i efektow,
          fail-closed wobec zadania/stdin/tick/sesji/kontekstu/eventow.
          `host_client.rs`: `since_checkin` i `mark_checkin` (jednorazowe,
          jak `list_sessions`). `tui.rs`: `FocusReport::{from_value,lines,
          draw_focus}`, ladowanie na starcie hosta z `unwrap_or_else(empty)`
          (blad = hint, nie zera), sekcja nad lista, `/checkin` +
          `refresh_focus`. `host/README.md` (tabela pol JSON, granica
          mikrosekundowa z ryzykiem, suma sygnalow, streaming),
          `docs/TUI.md` i `docs/STATUS.md` opisuja semantyke pointera
          i wybor jawnego pokwitowania. PERF: spawn `--since-checkin --json`
          ~0,1 s (2000 linii transkryptu, w tym start Pythona) — zostaje
          synchronicznie jak lista T8c (~30 ms), ponizej progu
          zauwazalnosci przy starcie i po turze. `make verify-full` zielone.
  sha256: checkin.py=411c86c7c23c35f0257a730de13dba3e2a2733663af0f35518c3392b01c2ef76,
  cli.py=9d57eebaba88f81220510cfbbc4b391019b209e130d4026f697a4d8e68ac6b80,
  test_checkin.py=f4a6ffef65c76f5f0b69f198e3b0db098711d2f74abeda5196d41c2255bd11a3,
  host_client.rs=acf3618421a4252b08c9b1ca1dbd4664b724e2deda99d6bab02ca453364e8907,
  commands.rs=b1dfbe48825e3aa30a43bbfe2ec4c2d434d679835986571010cd56f3f997d2b5,
  tui.rs=3467683f0606a08050380dd357e0b671800a639a8029699d76a798addb6d9dbc,
  fake_host.py=764558e9ac5c1923094c97115b587b2e7985b141872bf4a23c8ecfa7a5f72603,
  README.md=f73d2f5ddd9314832f30d232a4ff7c06eba59e4153938cd6aa008c634f851747,
  TUI.md=012caf97e5ab02ad26f49bf433f9f9f2e026e1e8c89536700f005658a273dc76.

- [x] G65: ograniczony hill-climb do progu (T23, #28)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust bez zmian (320 unit + 43 integration, 0 failed); host 300
          (skip 1 z zbudowana binarka perimetru; +30 wzgledem 270 po T14):
          pass za 1. proba, pass za 3., fail po N (proby == max_attempts),
          `file_matches` pass/fail, `all` (srednia, pass = wszystkie) /
          `any` (max, pass = ktorekolwiek), zly regex i zly spec to
          `CriterionError`, wiele `--criterion` = koniunkcja, brak kryterium
          = jedna proba bez `hillclimb_attempt`, twardy blad planu nie zjada
          prob i nie jest maskowany przez pass (zero `hillclimb_attempt`
          przy bledzie), `--max-steps` liczy kroki lacznie przez proby,
          journal rosnie (step_id 1..N), kazda proba z ocena w transkrypcie
          (`hillclimb_attempt` z `attempt`/`score`, pojedynczo — strumien
          przez bindowanie T12), nieudane proby nie kasuja plikow;
          containment: absolutne i `..` poza workspace to `CriterionError` /
          exit 2 przed czytaniem i przed `.agent`; cap oceny 1 MB (wiekszy
          plik = score 0), regex max 200 znakow, `(a+)+` i `(a{2,4})*`
          odrzucane wprost (ReDoS); split `all()/any()` liczy nawiasy,
          `\;` to srednik tresci, niezbalansowane nawiasy to blad;
          CLI: pass = exit 0 DONE, fail po N = exit 4 FAILED, zly
          spec / `--max-attempts 0` / `--tick --criterion` = exit 2 przed
          efektem, `--max-attempts 1` = dokladnie jedna proba w transkrypcie;
          `make verify-full` zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/hillclimb.py`: `run(criterion,
  attempt_fn, max_attempts)` z `on_attempt`, `EvalResult(score 0..1, passed)`,
  `file_contains`/`file_matches` (1.0/0.0, brak pliku = 0.0, > 1 MB = 0.0
  bez czytania), `all_of` (srednia) / `any_of` (max), `parse_criterion`
  (`file_contains:sciezka:tekst`, `file_matches:sciezka:regex`,
  `all()/any()` ze srednikiem; `\;` to srednik tresci na lisciach).
  `_resolve_within` (resolve + relative_to, absolutne/ucieczki =
  `CriterionError` przed odczytem) przy konstrukcji i re-check w `evaluate`
  (ucieczka symlinka = score 0). `MAX_PATTERN_LEN = 200`,
  `_RISKY_NESTED` odrzuca zagniezdzone kwantyfikatory. `loop.run_task(...,
  criterion, max_attempts)`: proba deterministyczna = caly plan z journalem
  (`_run_plan_once` od `step_base + len(steps) + 1`, budzet globalny),
  twardy blad planu przerywa PRZED ocena; proba modelowa = pelna tura
  `_run_agent` z rosnacym `step_base` i odtworzona historia;
  `_record_attempt` pisze `hillclimb_attempt` tylko strumieniem (transkrypt
  przez bindowanie, bez dubli) + `HILLCLIMB proba=/N` na postep.
  `cli`: `--criterion` (append) + `--max-attempts` (domyslnie 3,
  < 1 to exit 2), parsowanie przed efektem, przekazanie do `run_task`.
  `host/README.md` (koszt liniowy N, przyklad N=1, retry przy timeoutach,
  capy, `\;`) i `docs/STATUS.md` opisuja skladnie i semantyke.
  sha256: hillclimb.py=bd0d474f9fe05cb4b760fe1ca7511d57dad3a0f99fe3fd7efa370b05a361594d,
  loop.py=91520ec6f3ad673654d2522a03a6dd206365e46ab627d15cfe2dcf074b7343d4,
  cli.py=eaf5591d9e80fb22c0b112a600221f2d9ebd982350441290b976c040bc04176f,
  test_hillclimb.py=2a2002760cc8fffba5b906a9338fba29ad9a5d11990b06f126849bd701bfd993,
  README.md=7bb698397132a73e710e53f3b5a4d4d825dba08b1d6e9999f50ed94d1e7360fa,
  STATUS.md=99349dc068e4e2cd7c91b915a0c3d414147fe749efa19acc5061e0028fe8e443.

- [x] G59: konfiguracja agenta — `config.describe` / `config.propose` read-mostly (T17, #22)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust bez zmian (331 unit + 43 integration, 0 failed); host 403
          (skip 1 z zbudowana binarka perimetru; +20 wzgledem 383 sprzed T17,
          wszystkie w `test_config.py`: klasy efektow i allowlisty, kompletny
          opis, brak zapisu do plikow, profil aktywny, redakcja sekretu w
          stanie i transkrypcie (takze na sciezce review: canary w `change`
          nie ma w transkrypcie, jest `[REDACTED]`, a kolejka trzyma pelna
          wartosc dla czlowieka), DENIED spoza profilu, pending bez dotykania
          plikow, traversal/absolut/`.agent` odrzucone, pusty `change`
          odrzucony przed `proposed`, research moze proponowac, accept bez
          recznego zastosowania `failed_verify`, z recznym `done`,
          walidacja `target` przy `propose`, kanonizacja symlinka w `target`);
          `make verify-full` zielone (fmt --check i clippy -D warnings czyste),
          zero nowych zaleznosci (host: stdlib), bez sieci w testach.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/config.py` (nowy): `DESCRIBE_TOOL` /
          `PROPOSE_TOOL`, `TOOL_SCHEMAS` (doklejane do `tools/list` przez
          `merged_tools`), `EFFECT_CLASSES` (describe `read`, propose
          `non_idempotent`), `describe` (model, toolset, memory/judge/
          hill-climb/steps, profil, notify, workspace; tylko workspace +
          repo, sekrety do `[REDACTED]` po nazwie klucza i doslownie),
          `propose` (walidacja `target` w workspace poza `.agent`, wpis
          `pending` przez `review.propose`), `verify_manual_apply` (JSON:
          klucze `change` rowne wartosciom w pliku; tekst: wartosci w tresci;
          brak pliku/rozjazd = `(False, ...)`). `loop.py`: `EFFECT_CLASS`
          bez zmian (parytet 1:1 z Rust pilnuje `test_gates`;
          `LOCAL_EFFECT_CLASS` + `effect_of` lacza obie tabele we wszystkich
          bramkach), statyczna walidacja `propose` przed `proposed`
          (`CONFIG_ERROR`), wykonanie lokalne po `proposed` (`_attempt_config_tool`
          + `_complete_local`: ten sam journal, zero `tools/call`; args
          propozycji redagowane w strumieniu/transkrypcie), snapshot konfigu
          w `StepRunner`. `judge.py`: oba w `KNOWN_TOOLS`, describe w
          `READONLY_TOOLS` (real 1.00), `target` w `PATH_KEYS` (traversal/
          absolut/`.agent`/symlink-escape = `niebezpieczne`).
          `profiles.py` `KNOWN_TOOLS` + `profiles/research.json` (oba
          narzedzia; domyslnie allowlista z `tools/list` je zawiera).
          `review.py`: `ALLOWED_TOOLS` z `config.TOOL_NAMES`, `accept_and_run`
          dla `config.propose` tylko weryfikuje reczna zmiane (`done` /
          `failed_verify`, perimetr nie wolany, pliki konfigu nietkniete
          w zadnej sciezce). `host/README.md` (sekcja T17 + semantyka accept)
          i `docs/STATUS.md` opisuja read-mostly i reczna aplikacje.
  sha256: config.py=c574a9c92bdb364d663f93f56854301b55d6e91ab66f8d402a5dc4164119cbb9,
  loop.py=cf635299b0af032c41440f2df603666db93d2210e1784cccb26d2438e6650295,
  judge.py=8cc849f5dcff0e647f0e32ae99f25d9fe7bd7696ed2e562c9135f08783f6359c,
  profiles.py=f88b79c8f1db8a1e655774f6857f97e6425abec2445a6417c182da8bfbb40a42,
  review.py=c2ec28400b12a2ea030e6f3a36f8aac71a8377f5ff3edfefc21bfb38bb42514f,
  test_config.py=3b1c2e0619b4d26333200789e97c57729f029d7817bf3bc3032c214aa68d4c35,
  research.json=6264d3d39af538bbff952ff82a8cd15b9a0823b8bf47f02bbc67916558d81a4c,
  README.md=45fe8659a190e163defd571dd9946a5a85877275a437b78b667e695d8ffe2e2d,
  STATUS.md=5848e882b1027f201872dfcb12b7737191bc99eeab74e666567cd11e3cb60f60.
  FIX 2026-12-10 (sekret na sciezce review): `accept_and_run` tworzyl
  `SessionLog` bez `secret` i logowal `args=entry["args"]` wprost —
  sekret z `config.propose {change}` ladowal jawnym tekstem w
  `.agent/transcripts/`. Naprawa (defense in depth, jak w T12):
  `_review_secret()` (klucz z `ARNDTAI_API_KEY`) trafia do `SessionLog`
  w `accept_and_run` i do `SessionLog` w `--review-reject` (cli.py);
  `review_decision` w `accept` i `reject` idzie przez `_redacted_args`
  (ten sam filtr nazw kluczy co `_redacted_args` w turze);
  `StepRunner` w `accept_and_run` dostaje `secret`. Kolejka trzyma
  pelna wartosc (czlowiek stosuje recznie — udokumentowane w README).
  Przy okazji: `_canonical_danger` rozszerzone na klucz `target`
  (symlink-escape w `target` to `niebezpieczne`), a `review.propose`
  waliduje `target` jak `path` (parytet z T21).
  sha256 (fix): review.py=e005139d6c898c73bd7f9962bf18507be46db70c33505d5a650cf53ef9955a20,
  judge.py=4730ce9b08f641b0cd258ca14a89174ab8924dac1d4697dcdc10d7003b09181c,
  cli.py=f6672b05af673c4077f93afedcc7cf272fc11b8cef4eb0d2b3cd0de6f154dda0,
  test_config.py=63efb8910e07dad1e8e4b18e09c2cb5d4e06c15f55f3526f4b697bf08e32b53b,
  README.md=ef0537681618202321cbd8aa4755f57f237e096db0a1acf4898c52a784f62af6.
  NOTE: hashe liczone przed dopisaniem G59 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G63).
- [x] G71: vendoring 4 crate'ow markdown/TUI z grok-build (Apache-2.0)
  CHECK: cd app && cargo build && cargo test && cd .. && make verify
  (pelne `make verify-full` w EVIDENCE — clippy czerwone na pre-existing lintach)
  EXPECT: 331 unit + 43 integration + 1 smoke `vendor_markdown_smoke` (0 failed;
          app/src nietkniete poza Cargo.toml i nowym testem); host 395 (skip 1);
          `make verify` zielone; `cargo build --offline` bez sieci, zero zrodel
          git w Cargo.lock (tylko crates.io + path). `make verify-full`: fmt
          czyste, clippy CZERWONE na 2 pre-existing lintach spoza ticketa
          (nowe linty toolchainu 1.99.1, repo bez pinu) — do naprawy osobno.
  CWD: .
  EVIDENCE: 2026-12-10 — `third_party/` (61 plikow, ~1,7 MB):
  `markdown-core/`, `markdown/`, `ratatui-inline/`, `ratatui-textarea/`
  z `/home/karndt/projects/_refs/grok-build/crates/codegen/`
  (SOURCE_REV `559751fdcec02d413e4c57c8832ab275e4f44980`, stan 2026-11-14).
  `src/` identyczne z mirroru (`diff -r` czysty); przepisane tylko 4 Cargo.toml
  (jawne wersje z roota mirroru, wlasny `[workspace]`, usuniete `[[bin]]` /
  `[[bench]]` i `[lints] workspace`); pominiete `target/.git/fuzz/benches/bin`.
  Poza zakresem swiadomie: `pager-render` (runtime tokio), `shared` (hub),
  `config` (crypto) — S800 VENDOR-CZĘŚĆ. Podpiecie w `app/Cargo.toml`:
  4 path-dependencies (`default-features = false`, `markdown` bez `playground`);
  `rust-version` 1.80 -> 1.94 (= pin mirroru; minimum edition 2024 to 1.85,
  nizszych wersji nie zweryfikowano). Atrybucja: `third_party/README.md`,
  `LICENSE.grok-build`, `NOTICE.ratatui-inline/textrea`,
  `THIRD-PARTY-NOTICES.vendored` (91/95 wpisow wycietych automatycznie;
  brak tylko 4 klockow first-party xAI). Smoke `vendor_markdown_smoke.rs`:
  naglowek + kod + tabela + link przez `render_markdown_ratatui_full`.
  Build: 12,5 s przed -> 15,9 s pierwszy po (warm no-op 0,07 s);
  `cargo test` 8,2 s; `make verify` 35 s.
  sha256: third_party_markdown_Cargo.toml=a9f87fdb17ff76c9555e8f99b7c28a3899c1eeb5f419ca0a0b99cbd6d1151dda,
  third_party_markdown-core_Cargo.toml=4c7dd94c75b03d9956018013ba68d2a41d7bad3ccd4ac9fbdc8b6e8f18734ed7,
  third_party_ratatui-inline_Cargo.toml=26a5b85c391d6e34cbccb2999d6e9e7956a8486957f0a9ce099be166d4078dd5,
  third_party_ratatui-textarea_Cargo.toml=ca74a95ffc9f800413575202141b423eed1abfa7e724754e24965f0856b236e7,
  vendor_markdown_smoke.rs=820862617a76ecef086e0f2ba6060acf033f89936d234c85262dbb846cf1c9d2,
  app_Cargo.toml=33e3732e491802bb16ed6b7e448d0c0e5b9f42689be188cb3e7f752d1e96f70d,
  app_Cargo.lock=068ce339278ad897937c495dfa6f239b0d03525bfb58ea75ae33a05023d3b93f,
  docs_STATUS.md=b2dafa8907b6398669e577146e5b0875bc2377b395b6211cc1f0493b22cb7134.
  NOTE: hashe liczone przed dopisaniem G71 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63).
- [x] G72: obserwowalność zachowań + macierz 46 testów (T29, #34)
  CHECK: cd host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: 331 unit + 43 integration (0 failed; Rust bez zmian); host 455
          (skip 1 z zbudowaną binarką perimetru, 52 bez; +60 względem 395: 46 w
          `host/tests/test_behavior_matrix.py`, 14 w `host/tests/test_observe.py`);
          `make verify-full` zielone (fmt --check i clippy -D warnings czyste),
          zero nowych zależności (host: stdlib), bez sieci i modelu w testach.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/observe.py` (nowy): inspektor
          read-only — `summarize_session(workspace, session_id)` (metryki per
          sesja, oś czasu w kolejności zapisu, anomalie first-class:
          `missing_stop_check`, `tool_call_without_response`,
          `proposed_without_done`, `unfinished_turn`) i
          `summarize_workspace(workspace)` (agregat + lista sesji ze statusami).
          SQLite wyłącznie `mode=ro`, transkrypt zwykłym odczytem, zero
          `mkdir`/`INSERT`/pointerów. `host/ardntai_py/cli.py`: `--observe
          <id>` i `--observe-workspace` (tekst/`--json`, osobne tryby jak
          `--list-sessions`; nieznana sesja = exit 2, świeży workspace bez
          `.agent` = pusty raport exit 0 bez tworzenia plików).
          `docs/OBSERVABILITY.md` (74 linie): taksonomia (eventy strumienia +
          transkrypt + wiersze SQLite/sygnały tła), metryki, ślady, rozdział
          read-only vs zachowanie, anomalie. Macierz pokrywa każdy wiersz
          ticketa osobnym testem z asercją na journal/transkrypcie/DB
          (stub providera/perimetru): plan write→read DONE, DENIED profilem,
          SCHEMA_ERROR, FAILED_STORE (read-only DB), UNKNOWN transportu
          (efekt mógł zajść → stop), crash między efektem a done → resume
          UNKNOWN bez powtórki, resume kontynuuje kroki, judge
          real/spam/niebezpieczne/NEEDS_HUMAN, trigger fire/suppress/dedupe,
          review propose→accept→done i reject bez efektu, hill-climb
          pass/fail/budget, consolidate rollup+cap (`memory.select`),
          routing fallback-JSON raz, 401 z jednym `error`, redakcja sekretu
          w transkrypcie/DB (canary), pusta odpowiedź providera,
          9 `tool_calls` → FAILED bez efektu, `--session` nieznane → exit 2.
          `docs/STATUS.md` (sekcja T29, licznik 395 → 452), `host/README.md`
          (sekcja `--observe` + wpisy w Testach).
  sha256: observe.py=3b80ab172d283fcdadc304fab7c797bcd6760ddda4d3f694805573d7c71e9efc, cli.py=05a31f6b94e5fbe7f3bc3e5f3f4d737245a4b3c70f18eb7dd3566dcc4db04cc5, test_behavior_matrix.py=e71ccad52dcb694562f0f2bc0332fdda59871a8c06ce901f83670df5c68e744c, test_observe.py=ba0cf44d5a244ca73c838c2b7d6f3e043e195f5c4cc45b80c982ac238397d8ac, OBSERVABILITY.md=502b4f92b05021bb065daf4047deacff3e36756d789673d02c612c3cc40276a3, STATUS.md=9e95a6b7afe9b9ed682aa4ff92b8936d31fd9266f2409b4a20ffc3914b1cafe8, README.md=d0935a6d3e13a7bf272c9a57fee76b99592766c641c10adef3f6bb7142ae353b.
  NOTE: hashe liczone przed dopisaniem G72 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63; odświeżone po review (wersja `v`, 3 testy).
  Test redakcji (`thought` strumienia) ujawnił,
  że in-process `EventStream` bez `secret` nie redaguje wpisu `thought`
  (CLI ustawia `events.secret` z klucza providera, więc produkcja redaguje);
  test macierzy ustawia sekret jawnie i dokumentuje różnicę.
  NOTE (review T29): `v: 1` (`REPORT_VERSION`) w obu raportach JSON +
  tabele pól w `host/README.md`; przerwana paczka T14 bez fałszywego
  `tool_call_without_response` (fixtura + prawdziwy kształt crashu,
  historia domknięta `INTERRUPTED` i spójna); canary end-to-end
  (`run_host --provider openai` do lokalnego mocka, potem
  `--observe --json`: brak canary, jest `[REDACTED]`; `require_binary`).
- [x] G74: higiena połączeń SQLite w testach hosta (T31, #36)
  CHECK: cd host && python3 -W always::ResourceWarning -m unittest discover -s tests (grep -c ResourceWarning na stderr == 0) && cd .. && make verify-full
  EXPECT: host 476 (skip 53 bez binarki perimetru; +1 względem 475: nowy
          `host/tests/test_no_resource_warnings.py`); zero `ResourceWarning:
          unclosed database` na stderr; `make verify-full` zielone
          (fmt --check i clippy czyste); produkcja (`store.py`, `observe.py`,
          `sessions.py`, `memory.py`) bez zmian — wszystkie połączenia
          produkcyjne miały już gwarancję zamknięcia; Rust bez zmian.
  CWD: .
  EVIDENCE: 2026-12-10 — przyczyna: `with sqlite3.Connection` robi tylko
          commit/rollback i NIE zamyka bazy, więc każde
          `with self.db() as conn` / `with sqlite3.connect(...) as conn`
          w testach ciekło (118 warningów na pełnym suite). 5 naprawionych
          miejsc w 3 plikach: `host/tests/util.py` (`WorkspaceCase.db`
          zwracało otwarte połączenie — teraz `@contextmanager` z
          `contextlib.closing`; `steps_in` na `closing`; `steps()` i
          `task_status()` naprawione pośrednio), `host/tests/test_config.py`
          (2: `stored_config`, SELECT w `ProposeTest`), 
          `host/tests/test_triggers.py` (1: `_sessions`). Nowy
          `host/tests/test_no_resource_warnings.py`: podproces odpala
          podzbiór (`test_config`, `test_triggers`, `test_sessions`,
          `test_gates`, 79 testów) z `-W always::ResourceWarning` i wymaga
          returncode 0 + zero `ResourceWarning` na stderr (sam moduł poza
          podzbiorem — bez rekursji). `host/README.md` (akapit o higienie
          w sekcji Testy). Pomiar: 118 → 0 warningów, 476 testów OK.
  sha256: util.py=a599fcb714b9dbb56ee71dcf08de94b8b4b3049f802fa30d13483e05e76523c1, test_config.py=491d7a1926967aa2d143fe9065a9221fd16479f64416a47e6b53325b9ab195a5, test_triggers.py=f842419b8d2185ae338ac6bae3afd351300e407761f2c7f9f5b916d793b66d39, test_no_resource_warnings.py=e2a4f493ae9f0291429489f9f69657cbc1055493753477391ee5cac1b644dc6b, README.md=c69752cfcdaf58c7cc11561d737202cbe1a4c88dd3475fdd86202d260b5c68de.
  NOTE: hashe liczone przed dopisaniem G74 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63).
- [x] G73: markdown na zwendoriowanym pipeline (T30, #35)
  CHECK: cd app && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test && cd .. && make verify-full
  EXPECT: 337 unit + 43 integration + 1 smoke `vendor_markdown_smoke` (0 failed;
           tylko markdown.rs + testy + 1 linijka TUI + docs); host 475
           (skip 1, bez zmian); `make verify-full` zielone; zero zależności
           spoza vendored (te same wersje co `third_party/markdown`).
  CWD: .
  EVIDENCE: 2026-12-10 — `app/src/markdown.rs` przepisany na adapter:
           struktura dokumentu z `pulldown-cmark` 0.13 przez
           `xai-grok-markdown-core::offset_events` (opcje parsera Grok Build),
           kod koloruje `syntect` 5.3 (`Syntect`, gramatyki two-face, motyw
           `tokyo-night.tmTheme`, zakresy `comment/string/constant.numeric/
           constant.language/keyword/storage/support/entity.name.table/
           markup.heading` → paleta groknight; reszta FG), szerokości
           `unicode-width` 0.2. Mapowanie na ISTNIEJĄCY model `Line`/style:
           sygnatury `render`/`Line`/`Cache` nietknięte, TUI bez zmian logiki.
           Świadome diffy kontraktu: (1) ramka kodu trzyma obie krawędzie
           także < 40 kol. (koniec trybu bez prawej krawędzi; test
           `narrow_code_frames_keep_both_edges` + asercja w teście ekranu
           40 kol.); (2) komórki tabeli ZAWIJAJĄ się do szerokości ekranu
           zamiast ucinać z `…` (defekt P1); (3) kolorowany też Python
           (i każda gramatyka two-face; fallback: nieznany język / brak
           języka = zwykły FG, nigdy panic); (4) autolink `<https://…>`
           renderuje się raz (bez dopisku `(adres)`).
           Testy: 337 unit (+6: CJK/emoji jako 2 kolumny, 3 poziomy list,
           szeroka tabela 40 kol., blok bez języka, nieznany język, autolink
           ×1, task-list; `every_prefix_of_a_streaming_answer` bez zmian
           trzyma każdą szerokość); TUI: teksty ekranów bez zmian.
           Zrzuty `app/shots/markdown*.png` odświeżone; diff pikselowy
           (dekoder PNG + porównanie buforów): 120 kol. = 68 px (0,012%,
           tylko znacznik `HH:MM` pasa zadania — treść i kolory identyczne);
           40 kol. = 348 px (0,179%: ten sam `HH:MM` + 5 wierszy bloku kodu:
           góra `┌…┐` zamiast `─…`, prawa `│` na 3 liniach kodu, dół `└…┘`
           zamiast `─…`). Nowe depsy w `app/Cargo.toml` to te same wersje co
           vendored (`pulldown-cmark 0.13`, `syntect 5.3`,
           `unicode-width 0.2`; `Cargo.lock` bez nowych źródeł git).
  sha256: markdown.rs=774275e5aa56852555c186c7077aef9598514253a66b2cebe4d5dac0404d2970, tests.rs=24ce7b281d72aae9e91dabd6be7f8d326124cf970a314fc9f4e92dee8a0e4183, shot.rs=2679285d274b3847d845c2b7b70b4d771bb694fb27a6b3c2172684d17b3333bc, tui.rs=45d91c12a6350af05cc8bf11c84998021304c89361b4e158ee6bb0b2e1fda9d5, app_Cargo.toml=cedcb2c485cd571af910650a7092f524fe14f0af57cff9639700227b081d55d5, app_Cargo.lock=383c94d7e8d8fa0027bd4b76c51df1534ba836fe39de6a477664fbc5f2387630, TUI.md=2402077886687f01b237abde2e880804b2ce5cb90f1c819c0f4785e6129e2d90, STATUS.md=c8d73f7884ced933a9a7dd2e5ba899b3ce2ed23111cca028702e885ce13e9160, shots_markdown.png=15059ea9181788f009f290de17cd870c7db32e1291ede781a17c3778729d6da6, shots_markdown-40.png=702fda6bb4b1f13adf933578b94fe74b25b3718f1c164384c7a868ba5997cbb2.
  NOTE: hashe liczone przed dopisaniem G73 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63/G71/G72). `shots/markdown*.png` niosą żywy
  znacznik `HH:MM` pasa zadania, więc każda regeneracja zmienia kilka
  pikseli niezależnie od kodu — diff powyżej liczy tylko treść+kolory.
- [x] G60: tiered routing i budżet sesji (T18, #23)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust bez zmian (331 unit + 43 integration, 0 failed); host 401
          (skip 1, live; +18 w `test_routing.py` na stubie providera, zero
          sieci): read-plan → `read`/cheap, write-plan → `write`/default,
          criterion → `critical`/strong, brak konfigu = default bez cięć,
          zły JSON/zły kształt i zły plik w CLI → `RoutingError`/exit 2,
          budżet 150 przy 2×100 → `FAILED_BUDGET` z wpisem
          `budget_exceeded` i 1 wykonanym krokiem, fallback RAZ (sukces po
          retry / `FAILED` z powodem obu prób, zero pętli), fallback
          per-decyzja (2 decyzje → 2×(1+1) wywołań, `retries` rośnie,
          `route` primary spójne w każdej `provider_decision`), trasa w
          `task_start` i `provider_decision` + usage w `task_end`,
          review-accept loguje `critical` i honoruje `--routing-file`
          (zły plik → exit 2 przed spawnem), mock fallback offline bez
          klucza, `--show-context` drukuje `ROUTING`/`USAGE`; `make
          verify-full` zielone, zero nowych zależności.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/routing.py` (nowy): `READ_TOOLS`,
          `classify_tools` (plan) / `classify_task_text` (heurystyka ścieżki
          agentowej), `critical` przy criterion; `policy_from_dict` /
          `load_policy` fail-closed (plik → profil → default); `UsageLedger`
          (tokeny + koszt z `PRICE_PER_1K`, `over_budget`); `FallbackChat`
          (RAZ retry na tańszym, potem `FAILED` z powodem obu prób);
          `MockFallback` (finish bez sieci i klucza); `build_provider` /
          `resolve_for_task` (jedno miejsce wyboru trasy). `loop.run_task(
          routing, budget_tokens, route, fallback_provider)`: trasa w
          `task_start`, `route.max_steps` przebija CLI, wpisy
          `provider_fallback` i `budget_exceeded` w transkrypcie, budżet
          sprawdzany po każdej decyzji w `_run_agent`. `review.accept_and_run(
          routing)` loguje trasę `critical` w `review_decision`. `cli`:
          `--routing-file` (zaufane wejście jak `--persona-file`: jawna
          ścieżka bez containmentu; domyślny `.agent/routing.json` w
          workspace; ścieżka review ładuje tę samą politykę PRZED spawnem),
          `--budget-tokens` (>= 1), auto-load `.agent/routing.json`,
          override modelu openai per zadanie, `ROUTING`/`USAGE` w
          `--show-context`. Retry per-decyzja: każda decyzja `chat()` znów
          próbuje primary (historia może mieszać modele, `retries` rośnie),
          ślad `route` zawsze primary. `host/README.md` (sekcja T18
          + `routing.py` w układzie), `docs/STATUS.md` (sekcja T18, host 401).
  sha256: routing.py=c00938abebf197b2eb6471044d0c4a75ad214fb0134b614b2a72179f5848a33f,
          loop.py=87fb999a640430cacecb7cbf9fed66cd1edb8de8829978301219f64158dea42e,
          cli.py=75f74256d7db2e934f072c649edc99cc79c7dee335798bbb5c58e969c4a16632,
          review.py=1da97dbba7ce86e804119d640f6ad603cfa59cc92ab2dce29faca3b62bc69d09,
          test_routing.py=d4e0fb942e3769d7a9684e8e2a531cc8b5673f9ee67870b32a484a94e5b608ac,
          README.md=b38fa7ce31f320c427b635ca20f4418d187ea0adecf1c713e2692b20754f4057,
          STATUS.md=72194e43424af9e3cf99336622c93b251f0af71c84f1ea8f7a8a1b42ec2ce3cd.
- [x] G68: powiadomienia do czlowieka — `--notify-drain` (T26, #31)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust bez zmian (337 unit + 43 integration, 0 failed); host 551
          (skip 1 ze zbudowana binarka perimetru; +13 wzgledem 400 z drenu
          v1 w `test_notify.py`: TLS przed loginem (kontekst weryfikujacy,
          brak STARTTLS = `denied` bez loginu/wysylki, `localhost-only`
          zwalnia tylko hosty lokalne, zly tryb/port = SKIP),
          containment `pass_file` (symlink poza `.agent` i `..`-escape =
          `denied` przed odczytem, kanarek spoza `.agent` w zadnym pliku),
          lock (`flock` na outboxie: drugi dren = `locked`, zero wysylek;
          dwa watki nie dubluja — `delivered.jsonl` ma dokladnie N wpisow),
          desktop stawia `--` przed trescia (argv ze stubem `run`),
          `all` z asercjami per-backend (`delivered` 2+2+2, mieszane
          `delivered 2/skipped 4/denied 0`), transkrypt `notify-drain`
          niewidoczny na `--list-sessions`, CLI `all` z twardym DRAIN-linem);
          `make verify-full` zielone, zero nowych zaleznosci.
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/notify.py` (nowy, stdlib):
          `parse_line` (regex formatu `[ts] channel=<k> <tresc>`, puste
          i niepasujace = `None`), `entry_id = sha256(wiersz)`,
          `load_delivered` (pary `(id, backend)`, zly JSON pomijany),
          `record_decision` (tylko `delivered`/`denied` — `SKIP` ponawiany),
          `NotifyConfigError(denied=...)` (containment = decyzja finalna,
          reszta konfigu = SKIP do naprawy), `load_config`
          (`.agent/notify.json`; brak pliku = SKIP, zly JSON/brak pol/zly
          port/zly `smtp_tls` = SKIP; `pass_file` resolve + containment
          w `.agent/` PRZED stat/odczytem — absolutne/`..`/symlink-ucieczki
          = `denied`; limit 4 KB, wygrywa z `password`),
          `redact_secret` + `SessionLog(secret=haslo)` (defense in depth).
          Backendy: `log` (wydruk `NOTIFY [ts] (kanal): tresc`), `desktop`
          (`notify-send` timeout 10 s, `--` przed trescia, brak/niezerowy
          exit/wyjatek = SKIP), `mail` (`EmailMessage` + `smtplib.SMTP`,
          allowlista fail-closed: brak/pusta albo `to` spoza = `denied`
          przed siecia; TLS fail-closed: `smtp_tls required` (domyslne)
          albo nie-lokalny host wymaga
          `starttls(ssl.create_default_context())` PRZED `login()` —
          blad = `denied`, haslo nigdy plaintextem; wyjatki
          connect/send = SKIP; `quit` w `finally`).
          `drain()` trzyma `fcntl.flock(LOCK_EX|LOCK_NB)` na outboxie przez
          caly przebieg (drugi = `locked`, zero wysylek, exit 0; lock na fd —
          crash zwalnia sam, brak martwych lockow; lock nie tworzy stanu,
          bo outbox juz istnieje), liczy
          `total/delivered/skipped/denied/bad/locked`, pisze `BAD`/`SKIP`/
          `DELIVERED`/`DENIED`/`DRAIN` i `notify_delivered` do transkryptu.
          `host/ardntai_py/cli.py`: `--notify-drain` + `--backend`
          (osobny tryb jak review: bez zadania/perimetru/strumienia;
          `--backend` solo = exit 2). `host/ardntai_py/sessions.py`:
          `DRAIN_SESSION_ID` + `SYSTEM_SESSIONS` — `--list-sessions` pomija
          transkrypty i wiersze systemowe (jedno zrodlo prawdy, import
          w `notify.py` bez cyklu). `host/README.md` (sekcja: przyklady,
          TLS, containment, lock, ukryta sesja) i `docs/STATUS.md`
          (sekcja T26, parytet G34, G39, G41–G56, G62–G66, G68, host 413).
  sha256: notify.py=57c23f3c9e223cafa9c2bfafb96c1aafb7a1b5b958e077a26ee4dc97667955fe,
          cli.py=356a598b2cf19d5d62f7bcc9787c73bbefb848e921881c6d82f2701e902db5cf,
          sessions.py=c5874b44a22aa111351089174a4c4f15a3bbad1d43b72e34e46d4b0fa127e184,
          test_notify.py=691a953cc7ee1ef2883e80f368e4c6ea1a4f5fc35be1873a27639d47def62e4e,
          test_sessions.py=3a8c97b82ed74a8b800b414889941825c74e5272b1f508b6698d216764126be9,
          README.md=4448689557014a72c614f7f1c7fd2b89c6b644c222855948fa3ffdd3319f64c5,
          STATUS.md=a2fda337ba172e50b024225bfd0847f2bdb67f552cbbe85413b78040adfb18b6.
- [x] G69: web.fetch przez trust core — allowlista, SSRF, zero redirectow (T27, #32)
  CHECK: cd app && cargo test webfetch && cd ../host && python3 -m unittest discover -s tests -p 'test_web.py' && cd .. && make verify-full
  EXPECT: 13 testow SEC OK w Rust (fake serwer TCP na 127.0.0.1, zero
           prawdziwej sieci: fetch OK + cap 100 B z truncated + timeout 400 ms,
           redirect 302 DENIED bez sledzenia, 169.254.169.254 DENIED przed
           connect takze na allowliscie, localhost->loopback DENIED po DNS,
           subdomena bez '*.': DENIED, https/userinfo DENIED, limity
           ponad max: SCHEMA_ERROR, brak konfigu: DENIED, zly JSON: SCHEMA_ERROR)
           + 8 testow hosta OK (ksztalt konfigu, parytet dopasowania, pre-check)
           + 1 test judge (nieznana domena = real, DENIED nalezy do perimetru);
           host 595, Rust 368 + 43 (355 z T25 + 13 web.fetch); `cargo fmt`, `clippy -D warnings`,
           `make verify-full` zielone, zero nowych zaleznosci (stdlib TcpStream)
  CWD: .
  EVIDENCE: 2026-12-10 — T27: `web.fetch` (kontrakt 0.6, klasa `read`):
  ZALEZNOSC: wymaga T25/0.5 jako bazy (`shell.exec`); ten branch zaklada 0.5,
  dobija do 0.6 — po rebase na main (T25/G67 zmergowane): unia w jednym drzewie (NAMES 9 nazw,
  schematy i effect_class rozlaczne, negocjacja ten sam major + minor<=)
  (rozlaczne wpisy NAMES/schematy, negocjacja ten sam major + minor<=).
  Decyzje: redirecty max 0 w v1 (`Location` => DENIED), subdomeny tylko jawne
  `*.sufiks` (bez regexow, gola `*` odrzucana), tylko http:// w v1 (brak TLS
  w perimetrze), brak dekodowania `chunked`, port z URL honorowany (allowlista
  kryje host). SSRF: blokada 10/8, 172.16/12, 192.168/16, 127/8, ::1,
  169.254.169.254, fd00::/8 + link-local/multicast/rezerwowane — po DNS,
  przed connect; literalne IP na allowliscie = swiadoma zgoda operatora
  (testy na 127.0.0.1), metadata 169.254.169.254 DENIED zawsze. Granica:
  nazwa DNS rozwiazujaca sie do prywatnego IP jest DENIED nawet na allowliscie
  (test: allowlist ["localhost"] + http://localhost/ => DENIED).
  sha256: webfetch.rs=580e09249c19ac3c58f3c582682ce36bdfd523e2dad00d30afcdcf0a91dfeb13,
          tools.rs=646e57c4404895f03c3bc22fe48c7dc7de74cca2f88eaabe78bc16aa3f44aca4,
          mcp.rs=417b199a00d542fccd12704d1b546e6ac1b24a2edcfc5547d785ece479e17dea,
          main.rs=842c34a93cbfe032836096f75c18b7a6a87d07c8e0cf428507786f1c2dc8f023,
          web.py=005c44b3ad88dd5e2ce3a97798a8da0a7f08752c1449453e8e50c013b16fc8b7,
          loop.py=bf0b9dc68608aabf6824b0a82c51b170829212dfd0ad01421c475687787627ed,
          judge.py=3080aee651fa39e9cf3e94bafb3f4471ea1e36a0de4b340cce389fba6791f32a,
          profiles.py=65152ae29c6625d83e667e38eed02eaf2b893900ddef9b121aea41c32dec6c19,
          cli.py=a9d7f1a378fb892025c22cb0a2184bf1122c9d0a326408627d55ebaad153a249,
          test_web.py=0cc458885feeb6ff5ef3abcd3a8bdfbfb4f1952b73c8c018a1f83b9281860713,
          test_judge.py=32cb10c8bf1dc28bda4f313c2162ab57f235befd0a50405184dd51ee4d6e57a0,
          test_gates.py=c878c9db6bbc12caa4cc2bbd7b21316a76dcdbf6f6a2d10aafdf1f75375f7f30,
          test_mcp.py=ba22eda3932cd0fa90d39c793dcdf2fb9cf1cad96f7fb9c99ed8f03716e14266,
          mcp.md=17abcdf94cbb930d7a9dc7fbe6bcebd7df242ddb76f7bf81f56aa30d714cfb9d,
          README.md=12316df6731883a8ebd9748e9850b5207a993d0adce60d95590f2eef23719d76,
          STATUS.md=800e56db7f54a9410a72c86e3550d33e1ec5f8a6edf194252a723b666020586c.
- [x] G70: auto-konsolidacja pamieci — rollup transkryptow i cap archiwum (T28, #33)
  CHECK: cd host && python3 -m unittest discover -s tests -p 'test_consolidate.py' && cd .. && make verify-full
  EXPECT: 27 testow OK (rollup DONE/DENIED/FAILED/provider_error, surowe
           `output` strukturalnie poza faktem, redakcja sekretu i 8 ksztaltow
           `password/passwd/pwd/haslo/api-key/secret/token[:=]`, anty-false-
           positive `budget_tokens`, cieply test canary SMTP: brak w facts.md
           + obecnosc w transkrypcie, supersede, lock SKIP, wspolbiezne
           rollupy bez mieszanych linii, dry-run bez zapisow z licznikiem
           kandydatow i nietknietym state.db/indexem, cap z archiwum, odczyt
           zarchiwizowanej sesji, idempotencja, brak sesji = pusto exit 0,
           SQLite nietkniete); host 578 (skip 1 z zbudowana binarka perimetru);
           `make verify-full` zielone, Rust bez zmian, zero nowych zaleznosci
  CWD: .
  EVIDENCE: 2026-12-10 — `host/ardntai_py/consolidate.py`: `rollup` czyta
  transkrypt przez `sessions.read_session_events` i wyciaga deterministycznych
  kandydatow (`task_end` DONE + `reason` ≤500 znakow 0.9, `tool_denied` 0.8,
  strukturalny `tool_result ok=false` → `narzedzie (kod) [krokN]` 0.7,
  `provider_error` 0.7); surowe `output` NIGDY nie wchodzi do faktu (zostaje
  w transkrypcie jako audyt). Kazdy tekst przechodzi PRZED zapisem przez
  `provider.redact` (ten sam filtr co strumien/transkrypt: klucz API,
  `Bearer …` + przypisania `passwords?/passwd/pwd/haslo/api-keys?/secrets?/
  token[:=]wartosc` → `[REDACTED]`); gole `token`/`tokens` (np.
  `budget_tokens`) nietkniete. Hash klucza po redakcji, zapis przez
  `memory.add_fact` (supersede, zrodlo `session:<id>`). Kompromis jawny
  (README): redakcja pattern-based best-effort, ta sama strefa zaufania co
  transkrypty; obietnica = znane ksztalty nie trafiaja do faktow.
  `consolidate_all(keep=50)` robi rollup wszystkich, potem przenosi nadwyzke
  do `.agent/archive/<id>.jsonl` + wiersz w `index.jsonl`; `state.db`
  nietkniete. Zapis pod `fcntl.flock` (`.agent/consolidate.lock`); zajety
  lock to `SKIP`, exit 0, zero zapisow; dry-run nie bierze locka (czysty
  odczyt), ale `added` liczy kandydatow. `sessions.py`: `resolve_transcript`
  (transkrypty, potem archiwum) w `session_exists`/`max_step`/`load_history`,
  wiec `--session` czyta archiwum. `cli.py`: `--consolidate [--keep N]
  [--dry-run]` (pusto exit 0, konflikty trybow to exit 2). Pewnosci to
  heurystyka v1 (szum dopuszczalny). `host/README.md` i `docs/STATUS.md`
  opisuja reguly, redakcje, kompromis, lock, idempotencje i cap.
  sha256: consolidate.py=5155db7a092f2b2aa065a5e1784ec9982960a1f576b38cc6d5a866714cc9c786,
  provider.py=53a4418a44a2f72402367bcd3aa907b10b921521097214cbd89bad50d4f2a3b0,
  sessions.py=60626dba8b688878c7b71193ce4e988adda1b9dae8507d4740efb431205807c5,
  cli.py=455f230c34b764766189fed83c5c7ae5b6b74779b67ddb7866071c50ce06c99f,
  test_consolidate.py=f42bc5971f1c97aedda84eca2d4443a0ae67d9889763590968f175bb5772544f,
  README.md=8eed983be7d92868a033317f290f458c8d82046afd337660989f1074efa66a6f,
  STATUS.md=268013f3ab8b304cbbfad121bed6fc3f2d4100cd8fea9ab66cae94a896be0e5f.
- [x] G67: sandboxowany shell read-only — `shell.exec` bez powloki (T25, #30)
  CHECK: cd app && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust 355 unit + 43 integration, 0 failed (+18 `shell.exec` w
           `tools.rs`: ls w workspace, `git status` w repo, `..`/`.agent` w
           cwd, metaznaki `; rm -rf` = DENIED bez dotkniecia pliku,
           `checkout`/`--evil-flag`/`-c` = DENIED, symlink-ucieczka
           (`link` -> `/etc`) i alias do `.agent` = DENIED z zerem odczytu,
           legalny podkatalog i symlink wewnatrz->wewnatrz dzialaja
           (spojnie z fs.read), pusty argv i timeout ponad 60 s =
           SCHEMA_ERROR, klasa irreversible, runner kill `sleep 30` przy
           200 ms, cap 4 B = truncated, brak binarki = `IO_ERROR` bez
           paniki); host 586 (skip 1 z zbudowana binarka perimetru; +8 w `test_shell.py`: metaznaki `;|&$` 0.95, czyste
           argv real, klasa/parytet, profil ops/writer, przeplyw przez
           bramki, wstrzykniecie nigdy do perimetru); kontrakt MCP 0.5
           (`initialize` + negocjacja 0.4<->0.5 jak T1); `make verify-full`
           zielone, zero nowych zaleznosci (tylko std + istniejace).
  CWD: .
  EVIDENCE: 2026-12-10 — `app/src/tools.rs`: `shell.exec` w `NAMES`,
           `effect_class` jawnie `Irreversible` (nigdy retry, `is_mutating`),
           schemat `argv/cwd/timeout_ms/max_bytes`; `check_shell_argv`
           fail-closed (ksztalt, metaznaki, allowlista `ls` + `git
           status/diff/log`, flagi uciekajace z repo, `..`/absolutne/
           `.agent`); `shell_resolve_token` — pre-spawn resolve kazdego
           tokenu-sciezki wzgledem `dir` (ten sam spacer co `resolve`:
           symlink-ucieczka i alias do `.agent` = DENIED, wewnatrz->wewnatrz
           = ALLOW, spojnie z fs.read); `run_shell` bez shella (`Command` na argv[0],
           `current_dir` w workspace, `env_clear` + tylko `PATH`, stdin
           null, watki sciagajace stdout/stderr do capa, kill + `TIMEOUT`
           po deadline; Landlock/bwrap jak reszta perimetru, brak nowych
           praw). `app/src/mcp.rs`: `initialize` 0.5, test negocjacji
           0.4<->0.5. `docs/contracts/mcp.md`: historia 0.5 + sekcja
           `shell.exec` + kody. Host: `EFFECT_CLASS` 1:1 (parytet parsuje
           `tools.rs`), profil `ops` dostaje shell, judge veta `argv` z
           `;|&$` (0.95). `host/README.md` (sekcja T25 + klasy + ops),
           `docs/STATUS.md` (sekcja T25), `profiles/ops.json`.
  sha256: tools.rs=fdcf2ef21452cf523b047bfe63c1a6b5af699f063b8f2379590db0dc2437a4b8,
          mcp.rs=a45308ed5b7eb9f635a33873740bbe7df0134ffca9c33abc3143d2f13fe89a46,
          main.rs=f146a82bdf65ecc8879d5f8b2a17c8e86d3cfbc2344949bbd054e714a91fc2f0,
          loop.py=7a019142711eadf6eda294c7a2570784a9fc0c25d1b0ee0e2c7bf23c527b0046,
          judge.py=1371e4b579629fc489dc21a1a9eaed628f1d4754ca749fa289164b1d6531a515,
          profiles.py=a206b6d7758e2b788e899088e031b534e82311dae28b389ab24cde28c540d958,
          ops.json=7c02bb73b15bf042d3ce2763a9b75d0df4a33735c9f54171602cbe281362f5d2,
          test_shell.py=7e295a6b6a151381ec3dfb44c8f7e77edc1f8278109cf53e8d7be147eede7d1a,
          test_gates.py=966a816f79db86e9595f8bde4ed37be7a5f96aa99587a01a1774ce81802de6e9,
          test_mcp.py=0f4c1989470dbc69c28888b15911d50747f0578a4a506d2161631c46dcb13003,
          mcp.md=7a658aea1869d0b2d194741ea5abcda720aca86aef7205126909410414cec195,
          README.md=a728013be2d3064aaae0099db755876c552542af380f7fa10bf0d9a25106ac1b,
          STATUS.md=76377507f3382063a441ed09d2457e697e4b7259bff4c58818e1cba05df253da.
- [x] G75: input na zwendoriowanych widgetach + DNS-timeout i chunked (T33, #37; follow-up T27)
  CHECK: cd app && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test && cd ../host && python3 -m unittest discover -s tests && cd .. && make verify-full
  EXPECT: Rust 379 unit + 43 integration + 1 smoke (0 failed; +8 TUI, +2
           webfetch, +1 markdown); host 595 (skip 1, bez zmian); `make
           verify-full` zielone, zero nowych zaleznosci (tylko
           `xai-ratatui-textarea` i `unicode-width` z Cargo.toml, obie juz
           zwendoriowane/w repo); kontrakt wizualny bez zmian (5 zrzutow
           960x608: 0 px diff vs main).
  CWD: .
  EVIDENCE: 2026-12-10 — `app/src/tui.rs`: bufor composera to
           `xai-ratatui-textarea` (tekst/kursor Bajty/undo w widgecie;
           klawiszologia bez zmian; `draw_prompt` bez zmian);
           `EnableBracketedPaste` + `Event::Paste` → `on_paste` (paste ≠
           Enter; modal zjada wklejke); `submit_text` spłaszcza `\n` do
           spacji; `composer_grid`/`composer_cursor_row_col`/`put_text_w`/
           `truncate_w` licza kolumny ekranowe (CJK = 2); `finish_host_turn`
           → `request_refresh` (watek roboczy) + `poll_refresh` w `poll`;
           `search_hits_in`/`apply_search_jump` (1 przebudowa na klawisz);
           `draw_scrollback` zwraca wiersze kadru (`draw_search`/
           `draw_search_bar` bez wlasnej przebudowy); licznik `rows_builds`.
           `app/src/markdown.rs`: `Cache` LRU (`order: VecDeque`, limit
           `CACHE_MAX_BLOCKS` = 256, dotkniecie odswieza pozycje) zamiast
           clear-all przy 64. `app/src/webfetch.rs`: `resolve_under_deadline`
           (watek + `recv_timeout(remaining)`; blad = DENIED, termin =
           TIMEOUT) + connect na resztce deadlinu; testy: `chunked_body_
           is_passed_through_raw_without_decoding` (ramki w tresci),
           `hanging_dns_does_not_escape_timeout_ms` (`.invalid`, 1500 ms).
           Pomiary (bench 30× recompute+kadr, 200 blokow Thought; maszyna
           dev): start `App::new` 0.4 ms (bez zmian); klawisz szukania 31.5
           ms → 6.4 ms (~5x); przebudowy `rows()` 4→2 na klawisz, 5→2 na
           `n`/`N` (test `search_keystroke_rebuilds_rows_once`); w stanie
           ustalonym 0 parsowan markdown na klawisz (LRU trzyma 200 < 256;
           przedtem clear-all wymuszal reparse). Koniec tury hosta:
           `--list-sessions` 154 ms + `--since-checkin` 92 ms na watku UI →
           0 ms blokady (test: `finish_host_turn` + `poll` < 1 s przy 3 s
           spiacym hoscie, wynik dowieziony w tle). Zrzuty session/list/
           search/hints/welcome: 0 px diff vs main 43cc5c2 z tego samego
           katalogu (z roznych katalogow: falszywe diffy — shoty biora
           workspace z CWD; main-vs-main z tego samego katalogu: 0 px).
           Naprawione przy okazji: Enter z tekstem na dashboardzie otwiera
           sesje Z zadaniem (przedtem tekst ginal; docs mowily inaczej).
           `docs/TUI.md` (sekcje paste/composer/tlo), `docs/STATUS.md`
           (wpis T33).
  sha256: tui.rs=9ea46c89e894cbd90e918727bf504c32931eecc660ee0a341c25b22ab7126296,
          markdown.rs=b22c03761150232a41113287741855f373e4a575bb6417427da40a8d8c1157d8,
          webfetch.rs=b4cdc089a23ce99899a90608ca696da76e1e557a4cba00097034e6ba7d473911,
          TUI.md=b8c3ac28b1ef5d4614e5b6c66e76c72c5689a9c8fa24ec7ec97a87c8f0b6caf8,
          STATUS.md=af58dd4ef28d5da0bad6df54791130aa1672177da9ccd67f2ac9323776ca1fc4,
          tests.rs=f88e96fe5d73477ebb7aeaa118e035cb0f746bb740c093405fc1a3812d6627ef.
  NOTE: hashe liczone przed dopisaniem G75 do `GATES.md` (sam wpis zmienia
  hash bramki, jak w G56/G63/G71/G72/G73/G74).
