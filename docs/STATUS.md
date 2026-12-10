# Stan projektu — 2026-12-10 (poprzednio 2026-12-01)

## 2026-12-10 — T33: input na zwendoriowanych widgetach (app, #37)

- Bufor composera to `xai-ratatui-textarea` (path-dep już był w `Cargo.toml`,
  jak markdown w T30): tekst + kursor + undo należą do widgetu; klawiszologia
  bez zmian (Enter submit, Ctrl+C/Ctrl+D, historia, `/` komendy), rysowanie
  starym `draw_prompt`. Bracketed paste (`EnableBracketedPaste` +
  `Event::Paste`): wklejka wielolinijkowa trafia do bufora jako tekst
  (`\n` ≠ Enter, zero submitów); wysyłka spłaszcza nowe linie do spacji
  (stdin hosta i rejestr są liniowe). CJK/emoji w inpucie liczone szerokością
  ekranową (`unicode-width`), jak scrollback.
- Koniec tury hosta nie spawnuje synchronicznie na wątku UI (`--list-sessions`
  ~154 ms + `--since-checkin` ~92 ms): `finish_host_turn` podnosi flagę, `poll`
  startuje wątek roboczy i odbiera wynik kanałem. Klawisz szukania rebuilduje
  `rows()` 1× zamiast 2× (kadr dokłada 1× ze scrollbacku zamiast 2×: 4→2 na
  klawisz, 5→2 na `n`/`N`); cache markdown to LRU 256 zamiast clear-all przy
  64 (gorący Thought przeżywa). Przy 200 blokach markdown klawisz szukania
  (recompute + kadr): 31.5 ms → 6.4 ms.
- Follow-up T27 w tym samym branchu: DNS idzie pod deadline (`timeout_ms`,
  wątek roboczy + `recv_timeout`; wiszący resolver daje TIMEOUT, nie
  wielosekundowy blok) + test, że `chunked` leci surowo (ramki w treści, v1
  nie dekoduje — udokumentowane).
- Dowód: Rust **379 unit + 43 integration** (+8 TUI: paste wielolinijkowy,
  `/quit` w paste, modal zjada wklejkę, CJK, spłaszczanie, historia, 1×
  rebuild, tło bez blokady; +2 webfetch: DNS-timeout, chunked; +1 markdown
  LRU); host bez zmian; `make verify-full` zielone (fmt + clippy
  `-D warnings`); zero zależności spoza third_party. Zrzuty session/list/
  search/hints/welcome 960×608: 0 px diff vs main z tego samego katalogu
  (pomiar z różnych katalogów dawał fałszywe diffy — shoty biorą workspace
  z CWD).
- Naprawione przy okazji: Enter z tekstem na dashboardzie otwiera sesję z tym
  zadaniem (przedtem tekst ginął po cichu, wbrew docs).

## 2026-12-10 — T30: markdown na zwendoriowanym pipeline (app, #35)

- `app/src/markdown.rs` nie parsuje już ręcznie: strukturę dokumentu daje
  `pulldown-cmark` 0.13 przez `xai-grok-markdown-core::offset_events` (ta sama
  konfiguracja opcji co render Grok Build), kod koloruje `syntect` 5.3 przez
  `xai-grok-markdown::Syntect` (gramatyki two-face, motyw
  `tokyo-night.tmTheme`, zakresy mapowane na paletę `groknight`), a szerokości
  liczy `unicode-width` 0.2 (CJK/emoji = 2 kolumny). Kontrakt wizualny bez
  zmian (ramki, `•`, `│`, `RULE_TEXT`, link `tekst (url)`); sygnatury używane
  przez TUI (`render`, `Line`, `Cache`) nietknięte.
- Zmiany świadome: ramka kodu trzyma obie krawędzie także poniżej 40 kolumn
  (koniec trybu bez prawej krawędzi), komórki tabeli ZAWIJAJĄ się zamiast
  ucinać z `…` (defekt P1), Python (i reszta gramatyk two-face) jest
  kolorowany, autolink `<https://…>` renderuje się raz.
- Dowód: Rust **337 unit + 43 integration** (7 nowych testów diagnozy:
  CJK/emoji, 3 poziomy list, szeroka tabela 40 kol., blok bez języka,
  nieznany język, autolink, task-list; host bez zmian); `make verify-full`
  zielone (fmt + clippy `-D warnings`); zero zależności spoza vendored
  (`pulldown-cmark`/`syntect`/`unicode-width` w tych samych wersjach co
  `third_party/markdown`). Zrzuty `shots/markdown*.png` odświeżone:
  120 kolumn pikselowo jak dotąd (różni się tylko znacznik `HH:MM`),
  40 kolumn + prawa krawędź ramki kodu (5 wierszy bloku).

## 2026-12-10 — T29: obserwowalność + macierz behawioralna (host, #34)

- Inspektor read-only (`host/ardntai_py/observe.py`): `summarize_session`
  (metryki per sesja + oś czasu + anomalie first-class:
  `missing_stop_check`, `tool_call_without_response`,
  `proposed_without_done`, `unfinished_turn`) i `summarize_workspace`
  (agregat + lista sesji ze statusami). Zero pisania: SQLite w `mode=ro`,
  brak `mkdir`/`INSERT`/pointerów — dowód w teście (świeży workspace bez
  `.agent`, brak tworzenia plików).
- CLI: `--observe <id>` (tekst/`--json`, nieznana sesja = exit 2) i
  `--observe-workspace` (tekst/`--json`). Osobne tryby jak
  `--list-sessions`; nie łączą się z zadaniem ani stanem.
- Projekt w `docs/OBSERVABILITY.md` (taksonomia: eventy strumienia +
  transkrypt + wiersze SQLite; metryki; ślady; read-only vs zachowanie;
  anomalie).
- Dowód: 46 testów w `host/tests/test_behavior_matrix.py` (każdy wiersz
  macierzy osobno, asercje na journal/transkrypcie/DB: plan, DENIED,
  SCHEMA_ERROR, FAILED_STORE, UNKNOWN transportu, crash→resume,
  judge real/spam/niebezpieczne/NEEDS_HUMAN, trigger fire/suppress/dedupe,
  review accept/reject, hill-climb pass/fail/budget, consolidate
  rollup+cap, routing fallback, 401 z jednym error, canary sekretu, pusta
  odpowiedź, 9 tool_calls, `--session` nieznane) + 11 w
  `host/tests/test_observe.py`; host **455 (skip 1 z binarką, 52 bez)**;
  `make verify-full` zielone, zero nowych zależności, `app/` nietknięte.

## 2026-12-10 — T19: szablony startowe (host, #24)

- Trzy szablony w `templates/`: `pilot-badacz` (profil `research`, pamięć
  `pro` + FTS), `pilot-pisarz` (profil `writer`, `lite` + zalążek vaulta),
  `pilot-ops` (profil `ops`, `pro`, tick + review) — każdy z profilem,
  zalążkiem `memory/project.md`, kartą `personality/card.json`,
  `policies/README.md` (bez aktywnych reguł) i własnym `README`.
- `python3 host/run.py --init <szablon> -w <ws>` kopiuje drzewo bez
  nadpisywania (istniejący plik = `SKIP` z wpisem, exit 0); nieznany
  szablon, `..` i ścieżka z `/` to `FAILED init` (exit 2, zero kopiowania);
  `--init --list` wypisuje dostępne (tekst lub `--json`); samo `--init`
  i `--list` bez `--init` to exit 2.
- Bezpieczeństwo: szablony bez sekretów i bez aktywnych polityk —
  po inicjalizacji obowiązuje default-deny (jak T13a); `--init` nie tworzy
  `.agent` ani nie woła perimetru; po inicjalizacji działa `--show-context`
  (także z `--profile <nazwa>` z workspace).
- Dowód: 12 testów (`test_init.py`), host **395 (skip 1)**;
  `make verify-full` zielone, zero nowych zależności, `app/` nietknięte.
## 2026-12-10 — T17: konfiguracja agenta (host, #22)

- `config.describe` (klasa `read`, read-only) zwraca to, co dotąd było
  rozproszone: model, toolset z allowlisty, progi pamięci/judge/hill-climb,
  profil aktywny. `config.propose` (klasa `non_idempotent`) zapisuje
  propozycję jako wpis `pending` do kolejki review (T21) zamiast
  wykonywać — jedyny zapis to `.agent/review.jsonl`, pliki
  konfiguracji są nietknięte.
- Oba narzędzia są lokalne w hoście (`StepRunner` wykonuje je
  bez `tools/call`, perimetr nietknięty), z tymi samymi bramkami:
  profil → allowlista (doklejona do `tools/list`) → schemat →
  judge → `proposed` → `done`. Na allowliście profilu
  `research` i domyślnie; `target` poza workspace (traversal, absolut,
  `.agent`) odrzuca judge, zły kształt walidacja przed `proposed`
  (`CONFIG_ERROR`).
- `--review-accept` wpisu `config.propose` nie wykonuje efektu: weryfikuje,
  czy człowiek zastosował zmianę ręcznie (`done` przy
  zgodności, `failed_verify` z instrukcją w przeciwnym razie).
  Sekrety (klucz providera, hasła SMTP z `notify.json`) redagowane do
  `[REDACTED]` u źródła; args propozycji w
  strumieniu/transkrypcie też zredagowane.
- Dowód: 20 testów (`host/tests/test_config.py`), host **403**;
  `make verify-full` zielone, zero nowych zależności, `app/`
  nietknięte. FIX: sekret na ścieżce review redagowany jak w turze
  (transkrypt bez sekretu, kolejka z pełną wartością dla człowieka);
  `target` walidowany przy `propose` i kanonizowany w judge.
## 2026-12-10 — T15: wbudowany scheduler — tick bez zewnętrznego crona (host)

- `--schedule-add <nazwa> --every 3600|--at 08:00 -- <zadanie>` (+ `--profile`
  opcjonalnie), `--schedule-list [--json]`, `--schedule-rm`, `--schedule-on/off`
  (`all` wyłącza wszystkie), `--serve` (pętla foreground, poll co 30 s).
  Tabele `schedules` (`name`, `kind`, `spec`, `task`, `profile`, `enabled`,
  `last_run`) i `schedule_runs` w `.agent/state.db` (też w `store.py`, żeby
  `run_task` zakładał je przy starcie).
- Semantyka: `every` należny gdy `now - last_run >= sekundy`; `at` gdy
  dzisiejsze `HH:MM` lokalnie minęło, a `last_run` jest starsze (max jedno
  odpalenie dziennie). Każdy wpis max 1 sesja na okno
  (`sched-<nazwa>-<epoch>-<pid>`, `last_run` przy odpaleniu — także przy
  błędzie). Odpalenie przez ten sam `run_task` (bramki, journal, wpis
  `trigger`); zadanie `--tick` woła `proactive.tick --run`.
- Strażniki: kill-switch `.agent/STOP` albo `--schedule-off all` kończy
  `--serve` (exit 0); limit max 10 odpaleń/h globalnie, trwały
  (`schedule_runs`, anti-loop jak T20) — przekroczenie to `SUPPRESS`, zero
  spawnów; worker nie serwuje. Fail-closed: zły spec/duplikat/nieznana
  nazwa/pusty task to exit 2, zero zapisu; `--schedule-list` nie tworzy
  `.agent`.
- Dowód: 22 testy (`test_schedules.py`: add/list/rm/on/off, zły spec ×4,
  duplikat, list bez `.agent`, due/not-due `every`/`at` z wstrzykniętym
  zegarem, jedna sesja na okno, limit/h, STOP, off-all, `--tick`, `--serve`
  odrzuca task), bramka G57; `make verify-full` zielone, zero nowych
  zależności, `app/` nietknięte, bez sieci w testach.
## 2026-12-10 — T18: tiered routing + budżet (host, #23)

- Trasy `read` (tylko odczyt → tani/szybki), `write` (zapis → domyślny),
  `critical` (hill-climb z `--criterion`, review-accept → mocny); konfig
  `<ws>/.agent/routing.json` albo sekcja `routing` w profilu, flagi
  `--routing-file` / `--budget-tokens`; brak konfigu = dzisiejsze zachowanie.
- Licznik `UsageLedger` z `usage` providera (tokeny + szacunkowy koszt);
  przebicie budżetu = `FAILED_BUDGET` z wpisem `budget_exceeded` (stop,
  nie ciche cięcie); `route.max_steps` przebija `--max-steps`.
- Fallback: błąd providera (timeout / 5xx / auth / zły JSON) → RAZ retry na
  tańszym (mock zawsze offline), potem `FAILED` z powodem obu prób, bez
  pętli. Ślad trasy (`provider`/`model`/`powód`) w `task_start`
  i `provider_decision`; `--show-context` pokazuje `ROUTING` i `USAGE`.
- Dowód: 18 testów (`host/tests/test_routing.py`) na stubie providera, zero
  sieci; host **401 (skip 1, live)**; `make verify-full` zielone, zero nowych
  zależności, `app/` nietknięte.
## 2026-12-10 — T26: powiadomienia do człowieka (host, #31)

- `--notify-drain [--backend log|desktop|mail|all]` (`host/ardntai_py/notify.py`,
  stdlib): czyta `.agent/outbox/notifications.log` (format perimetru),
  dostarcza i oznacza dostarczone w `.agent/outbox/delivered.jsonl`
  (`id = sha256(wiersza)`, para z backendem — rerun idempotentny, `SKIP`
  nie jest oznaczany, więc ponawiany).
- `log` (domyślny): czytelny wydruk; `desktop`: `notify-send` best-effort
  (brak binarki = `SKIP`, nie błąd; treść po `--`); `mail`: `smtplib`, konfig
  `<ws>/.agent/notify.json` (`smtp_host/port`, `smtp_tls: required|localhost-only`,
  `user`, `pass_file`?/`password`, `from`, `to` + `to_allowlist`) — spoza allowlisty
  = `DENIED` przed wysyłką, brak konfigu = `SKIP`; TLS fail-closed (`STARTTLS`
  z weryfikacją certyfikatu przed `login()`, inaczej `DENIED`; `localhost-only`
  tylko dla hostów lokalnych); `pass_file` zawierany w `.agent/` (resolve +
  containment: absolutne/`..`/symlink-ucieczki = `DENIED` przed odczytem);
  hasło redagowane na stdout/logach/transkrypcie.
- Każdy wpis to `notify_delivered` (`backend`, `id`, `decision`:
  delivered/skip/denied) w transkrypcie sesji `notify-drain` (systemowej,
  pomijanej przez `--list-sessions`); zły wiersz outboxu = `bad`, nie blokuje
  reszty; brak outboxu = exit 0; równoległy dren = `locked` (`flock`, zero wysyłek).
- Dowód: 30 testów (`test_notify.py`, fake SMTP-stuby, zero sieci); host
  **413 testów**; `make verify-full` zielone, zero nowych zależności,
  zero zmian w `app/`. Bramka G68.

## 2026-12-10 — T28: auto-konsolidacja pamięci (host, #33)

- `--consolidate [--keep N] [--dry-run]` (domyślnie `N=50`): `rollup`
  czyta transkrypt sesji i wyciąga kandydatów na fakty — `task_end` DONE
  + `reason` (0.9), `tool_denied` (0.8), `tool_result ok=false` i
  `provider_error` (0.7) — zapis przez `memory.add_fact` (supersede po
  kluczu, źródło `session:<id>`); klucz to `session_id` + hash treści
  PO redakcji (`provider.redact`), więc drugi rollup nie dubluje.
  Fakt to esencja strukturalna, NIGDY kopia `output` (output zostaje
  w transkrypcie); filtr tnie też `password/passwd/pwd/hasło/api-key/
  secret/token[:=]wartość`. Kompromis jawny: redakcja pattern-based
  (best-effort), ta sama strefa zaufania co transkrypty.
  Pewności to heurystyka v1 (0.9/0.8/0.7).
- Cap: sesje starsze niż `keep` (po `last_at`) do
  `.agent/archive/<id>.jsonl` + wiersz w `index.jsonl`; `state.db`
  nietknięte, archiwum czytelne dla `--session` (fallback).
  Dry-run pokazuje fakty/archiwum, zero zapisów (liczby to kandydaci);
  pusto to exit 0; zajęty lock (`flock`) to `SKIP`, exit 0.
- Dowód: 27 testów (`test_consolidate.py`), host **410 (skip 1)**;
  `make verify-full` zielone, zero nowych zależności, `app/` nietknięte.

## 2026-12-10 — T25: sandboxowany shell read-only (perimetr + host, #30)

- `shell.exec` w trust core (Rust): `argv[]` (min 1), `cwd` w workspace,
  `timeout_ms` (domyślnie 10 s, max 60 s), `max_bytes` (domyślnie 64 KB,
  cap każdego strumienia). Fail-closed: puste argv → `SCHEMA_ERROR`,
  `cwd` z `..`/absolutne/`.agent` → `DENIED` przed spawnem.
- Faza 1 allowlista: `ls` (flagi tylko `-l,-a,-la,-al,-1,--all`, reszta
  → `DENIED`), `git status/diff/log` (m.in. `checkout` → `DENIED`; flagi
  uciekające z repo `-C,-c,--git-dir,--work-tree,--output,...` →
  `DENIED`); metaznak powłoki w tokenie → `DENIED` (powłoki nie ma:
  `Command` bezpośrednio na `argv[0]`).
- Wykonanie: `current_dir` w workspace, env wyczyszczone (tylko `PATH`),
  stdout/stderr cap + flaga `truncated`, timeout zabija proces (`TIMEOUT`,
  zero wiszenia). Pod Landlock + bwrap jak reszta perimetru, brak nowych
  praw i zależności. Klasa `irreversible` (nigdy retry).
- Kontrakt MCP 0.4 → 0.5 (negocjacja jak T1: ten sam major, minor serwera
  ≤ klienta). Host: `EFFECT_CLASS` + parytet, profil `ops` dostaje shell,
  judge vetuje `argv` z `;|&$` → `niebezpieczne` 0.95.
- Dowód: 18 testów Rusta (`tools.rs`: allowlista, `..`/`.agent`,
  symlink-ucieczka w argv = DENIED (wewnątrz→wewnątrz ALLOW jak fs.read),
  brak shella, cap, deterministyczny kill `sleep 30`, brak binarki =
  `IO_ERROR`) + 8 testów hosta (`test_shell.py`); Rust 355+43,
  host **586 (skip 1)**; `make verify-full` zielone. Bramka G67.
## 2026-12-10 — T27: web.fetch przez trust core (host + perimetr, #32)

- `web.fetch` (kontrakt **0.6**, dobija do 0.5 z T25): perimetr (Rust,
  `app/src/webfetch.rs`, stdlib `TcpStream`, zero nowych depów) pobiera
  `http://` URL i zwraca `{status, url, content, bytes, truncated}`.
  Klasa `read`, `is_mutating=false`.
- Allowlista `<ws>/.agent/web.json` (`{"allow":[...]}`): brak pliku = DENIED
  wszystkiego; zły JSON/kształt = `SCHEMA_ERROR` (host sprawdza przed startem,
  exit 2 — `host/ardntai_py/web.py`). Dopasowanie: dokładny host albo
  `*.sufiks`; subdomena bez wpisu `*.` nie przechodzi; goła `*` odrzucana.
- SSRF po DNS/przed connect (`10/8`, `172.16/12`, `192.168/16`, `127/8`,
  `::1`, `169.254.169.254`, `fd00::/8` + pokrewne): literalne IP na
  allowliście = świadoma zgoda operatora, metadata zawsze DENIED.
  Redirecty: max 0 (3xx = DENIED). Cap `max_bytes` (256 KB/1 MB, `truncated`),
  timeout `timeout_ms` (15 s/30 s). Tylko `http://`; `https`/userinfo DENIED.
- Host: `EFFECT_CLASS` + `KNOWN_TOOLS` (loop/judge/profiles), judge mówi
  `real` dla nieznanej domeny (DENIED należy do perimetru — podział jawny
  w kodzie i teście). Kontrakt 0.6 wymaga T25/0.5 jako bazy — po rebase na
  main (T25 zmergowane) obie gałęzie w jednym drzewie, bez konfliktu semantyki.
- Dowód: 13 testów SEC w Ruście (fake TCP na `127.0.0.1`, zero prawdziwej
  sieci) + 8 hosta (`test_web.py`) + 1 judge (podział); host **595**,
  Rust 368 + 43 (355 z T25 + 13 web.fetch); `cargo fmt`, `clippy -D warnings`, `make verify-full`
  zielone. Bramka G69.

## 2026-12-10 — T20: event-trigger — agent startowany zdarzeniem (host)

- `--events` (dry-run: `HIT`/`SKIP`/`SUPPRESS`, nic nie zapisuje, brak
  `.agent`) i `--events --run` (odpala sesje `event-<hash8>-<epoch>` przez
  ten sam `run_task` co zwykłe zadania: plan deterministyczny, bramki,
  `proposed` → `done`).
- File-drop inbox (`.agent/inbox/*.json` → sesja → `done/`; zły JSON/brak
  `task`/zły plan → `failed/` + wpis w `.agent/events.log`, exit bez
  crashu) i log-stream watcher (`--watch` + `--match`, skan od offsetu
  `.agent/watch.offset`, offset rośnie tylko w `--run`).
- Każda odpalona sesja ma w transkrypcie wpis `trigger` (`source`, `payload`
  po redakcji, `decision: "fire"`); pominięcia lądują w `events.log`.
- Strażnik: dedupe `sha256(task + NUL + payload)` (10 min) + limit 20/min
  (stan `.agent/events.json`); przekroczenie → `SUPPRESS`, zero spawnów,
  pliki i offset nietknięte (SUPPRESS dotyczy spawnów — kwarantanna złych
  plików do `failed/` idzie dalej). Worker (`ARNDTAI_WORKER=1`) nie odpala.
- Review bezpieczeństwa: containment watcha w workspace (`resolve()`,
  poza → exit 2, zero odczytu), symlink w inboxie → `failed/` bez czytania,
  cap 1 MB ogona na skan (`SKIP truncated`), regex max 200 znaków,
  lock `.agent/events.lock` (`locked` → zero spawnów), offset awansuje też
  przy samych skipach/złych planach.
- Dowód: 24 testy (`test_triggers.py`), host **294 (skip 1)**;
  `make verify-full` zielone, zero nowych zależności, `app/` nietknięte.

## 2026-12-01 — T14: sekwencyjne `tool_calls` w jednej decyzji (host)

## Jednym zdaniem
Rdzeń (M0 + Faza B), TUI bez runtime'u Groka (rundy 14–18), testy na żywo
i web UI są zamknięte. Kierunek na dalszy etap ustala **ADR-006**: Python host
+ Rust trust core w osobnym procesie MCP; stary binarny rdzeń zostaje domyślny
do parytetu. Domknięte są T0 (ciche błędy starego rdzenia), T4 (Landlock),
T1 (walidacja schematów MCP), T3 (effect_class/unknown), T5 (pamięć),
T6 (companion), T7 (profile), T9 (dokumenty + bramka), T9b (fmt/clippy),
T3b (`--stateless`, koniec `#core`), T10 (provider + realna pętla) i T8b
(TUI jako klient hosta) oraz T11 (`fs.list` — agent widzi katalog), T14
(sekwencyjne `tool_calls` w jednej decyzji) i T22 (judge-gate przed akcją);
w #10 zostaje podłączenie listy sesji hosta.

## 2026-12-10 — T22: judge-gate przed akcją (host, #27)

- Bramka `JUDGE` w pętli hosta (`host/ardntai_py/judge.py`), między
  `POLICY_CHECK` a `EXECUTING`: reguły offline klasyfikują krok jako
  `real` / `spam` / `niebezpieczne`, zanim powstanie `proposed`.
- `real` wykonuje; `spam` pomija krok bez błędu sesji (`skipped`/`SPAM`,
  zero wywołania); `niebezpieczne` odmawia jak `DENIED` (`denied`,
  `reason=JUDGE`, exit 4). Pewność poniżej progu eskaluje do człowieka
  (`NEEDS_HUMAN`, exit 3, krok nie wykonany, wpis `tool_needs_human`).
- Denylist po normalizacji (`unquote` ×3, NFC, `PurePosixPath`, `.agent`
  case-insensitive) + kanonizacja `resolve()` względem workspace: symlink
  poza workspace albo w `.agent` to `niebezpieczne`. Odczyty vetowane jak
  zapisy (`.agent` leży w workspace, containment by go przepuścił); limit
  w bajtach UTF-8; precedens: najpierw próg, potem klasa; `secret`
  redagowany także na ścieżce planowej.
- Próg `judge.threshold` (domyślnie ostrożnie 0.80): `--judge-threshold` >
  `ARNDTAI_JUDGE_THRESHOLD` > `<ws>/judge.json` > domyślny; zła wartość to
  błąd fail-closed (exit 2). Ślad: gate `JUDGE` w strumieniu i transkrypcie
  (klasa, pewność, próg), spójnie z events v3.
- Dowód: 24 testy hosta (`host/tests/test_judge.py`), bramka G64;
  host **294 testy**; `make verify-full` zielone, zero nowych zależności
  i zero zmian w `app/src/*`.

## 2026-12-10 — T24: raport „praca przede mną" (host + TUI, #29)

- Host: `--since-checkin` (`host/ardntai_py/checkin.py`) skanuje
  `state.db`/transkrypty od pointera `.agent/last_checkin` (ISO, UTC,
  z mikrosekundami): lista zdarzeń/decyzji/wyników (maks. 50, reszta
  w `total_events` + `truncated`) + licznik tła jako suma sygnałów
  (`ticks` z `.agent/policies.log`, `workers` z sesji `worker-*`,
  `events` z `.agent/trigger_inbox.jsonl`, bez dedupu).
  `--checkin` przesuwa pointer na teraz. Oba tryby tylko do odczytu wobec
  sesji (brak stanu = pusta lista, exit 0); nie łączą się z zadaniem,
  `--stdin-tasks`, `--tick`, `--session`/`--resume`, `--show-context` ani
  `--json-events`. Brak pointera = „pierwszy check-in" + hint.
  Odczyt strumieniowy (O(1) RAM); raport JSON ma `v: 1`.
- TUI w trybie hosta: start spawnuje `--since-checkin --json` i rysuje
  sekcję nad listą (tytuł z licznikiem + próbka 3 wierszy; na niskim ekranie
  znika pierwsza). Po wyjściu z TUI pointer nie jest ruszany — przesuwa go
  tylko jawny `--checkin` albo komenda `/checkin` (w rdzeniu: hint).
  Błąd hosta (zły host-cmd, zły JSON) daje pierwszy check-in z hintem,
  nigdy fałszywe zera.
- Dowód: 16 testów hosta (`test_checkin.py`: brak/zapis/zepsuty pointer,
  ISO z mikrosekundami i format `Z`, granica mikrosekundowa (zdarzenie
  sprzed checkinu w tej samej sekundzie odpada, nowsze wchodzi raz;
  całkowity pointer wstecznie kompatybilny), tło jako suma sygnałów,
  `v: 1` w raporcie i CLI, duży transkrypt (~2 MB) strumieniowo < 10 s,
  brak stanu = exit 0 bez `.agent`, brak tworzenia sesji, `--checkin`
  przesuwa pointer, e2e z perimetrem z czekaniem na granicę sekundy) +
  8 w `app` (`FocusReport` parsuje JSON hosta, hint pierwszego check-inu,
  sekcja na starcie z atrapy, `/checkin` tylko w hoście, błąd spawna
  i zły JSON dają hint zamiast zer/paniki, pomoc i podpowiedzi liczą
  12 komend). Review: pointer z mikrosekundami (koniec dubla granicy),
  odczyt strumieniowy, spawn raportu ~0,1 s (synchronicznie, jak T8c).
  Bramka G66; `make verify-full` zielone, zero nowych zależności.
(TUI jako klient hosta) oraz T11 (`fs.list` — agent widzi katalog) i T14
(sekwencyjne `tool_calls` w jednej decyzji); w #10 zostaje podłączenie listy
sesji hosta. T23 (#28) dodaje ograniczony hill-climb do progu (kryterium
jawne w zadaniu, `--criterion`/`--max-attempts`, bramka G65).

## 2026-12-10 — T23: ograniczony hill-climb do progu (host, #28)

- Nowy moduł `host/ardntai_py/hillclimb.py` (stdlib): pętla
  `run(criterion, attempt_fn, max_attempts)` — próba, ocena (score 0..1 +
  pass), stop na pass albo wyczerpaniu N. Kryteria wbudowane:
  `file_contains(path, text)`, `file_matches(path, regex)`, `all(...)`
  (score = średnia) / `any(...)` (score = max); wiele flag `--criterion`
  łączy się koniunkcją.
- Podpięcie w CLI: `--criterion SPEC` (powtarzalna) + `--max-attempts N`
  (domyślnie 3); zły spec/regex/N < 1 to exit 2 przed efektem. Bez kryterium
  jedna próba jak dawniej. Próba = normalna tura z pełnym journalem
  (at-most-once per próba, kroki numerują dalej); nieudane próby nie kasują
  plików. Każda próba zapisuje `hillclimb_attempt` (`attempt`/`score`) w
  transkrypcie i strumieniu. `--max-steps` liczy kroki łącznie przez próby.
- Dowód: 30 nowych testów w `host/tests/test_hillclimb.py` (jednostki `run` /
  kryteria / parser + integracja pętli i CLI, bez sieci i modelu —
  `attempt_fn` to stub); host **300 testów (skip 1 z binarką)**;
  `make verify-full` zielone, zero nowych zależności i zero zmian w `app/`.
- Poprawki po review: containment ścieżek (absolutne i `..` poza workspace
  to `CriterionError`/exit 2 przed czytaniem i przed `.agent`); cap oceny
  1 MB i limit regexu 200 znaków + odrzut zagnieżdżonych kwantyfikatorów
  (ReDoS); split `all()/any()` liczy nawiasy, `\;` to średnik treści;
  twardy błąd planu sprawdzany przed oceną (pass nie maskuje błędu);
  `hillclimb_attempt` tylko strumieniem (transkrypt przez bindowanie).

## 2026-12-10 — T21: ask → apply → verify → save po approve (#26)

- **Minimalna kolejka review** (`host/ardntai_py/review.py`): kroki
  proponowane przez tick (`"review": true`) lądują w
  `.agent/review.jsonl` ze statusem `pending`. CLI: `--review-list`,
  `--review-propose JSON`, `--review-accept <id>`, `--review-reject <id>`
  (`--review-reason` dla obu); TUI w trybie `--host`: `/review`,
  `/accept <id> [powód]`, `/reject <id> [powód]` (`app/src/commands.rs`,
  `host_client::review_run`, 14 komend w rejestrze).
- **Pipeline po accept**: jeden krok `StepRunner.attempt` z zamrożonym
  `{tool, args}` (te same bramki co normalna tura — profil, allowlista,
  schemat, `proposed` przed efektem), potem `verify` (ponowny `fs.read`
  surowym `client.call`, bez wiersza `steps`; zgodność z `expect.contains` /
  `expect.equals`, bez `expect` sam wynik `ok`), potem `save` (wpisy
  `review_decision`/`review_result` w transkrypcie + status `done`,
  `failed_verify` albo `failed` w kolejce).
- **Bezpieczeństwo**: accept nie woła modelu i nie dopisuje kroków;
  `failed_verify` nie ponawia się automatycznie; reject to brak efektu.
- **Walidacja dwupoziomowa**: `propose` odrzuca narzędzie spoza allowlisty
  (`loop.EFFECT_CLASS`, parytet 1:1 z `tools::NAMES`) i `path` z traversalem
  (`..`, bezwzględny, `.agent` — parytet z `tools::resolve`): exit 2, zero
  wpisu. Pełny schemat `inputSchema` sprawdza dopiero `accept`.
- **Odporność**: zepsute wiersze kolejki lądują w `.agent/review.bad`
  (quarantine, bez duplikatów), reszta działa.
- Dowód: 19 testów w `test_review.py` bez sieci i modelu (pending→accept→done
  z plikiem, reject bez efektu, verify-fail, brak dopisanych kroków, pusta
  kolejka, złe id, podwójna decyzja bez zmian stanu, allowlista i traversal
  w `propose` + exit 2 w CLI, quarantine 1 złej linii wśród 2 dobrych, tick
  kolejkuje zamiast spawnować bez duplikatów, dry-run nic nie pisze, e2e
  `--review-accept` na realnej binarce ze skipem) + 3 nowe testy Rust
  (rejestr 14 komend, 2 `review_run`, 1 TUI spoza hosta); host **289 testów
  (skip 1)**, Rust **323 unit + 43 integration**; `make verify-full` zielone,
  zero nowych zależności.
  Bramka G63; overlap z #21/T16: ten ticket przejmuje minimalną kolejkę
  (pending/accept/reject + komendy) — pełna kolejka z #21 ma się oprzeć
  na tym pliku i CLI, nie dublować ich.

## 2026-12-01 — T14: sekwencyjne `tool_calls` w jednej decyzji (host)

- `provider.Decision` niesie `tool_calls: list[ToolCall]` (`name`, `args`,
  `call_id`); pola `tool`/`args`/`tool_call_id` nadal wskazują pierwsze
  wywołanie, więc pojedyncza decyzja i fallback JSON działają bez zmian.
- Pętla wykonuje wywołania **po kolei**: każde dostaje własny `step_id`,
  `STEP_PROPOSED`/`SCOPE_CHECK`/`POLICY_CHECK`/`EXECUTING`/`OBSERVE`, wiersz
  `proposed` → `done`/`unknown` i observation jako osobne `role: tool` z tym
  samym `tool_call_id`. Historia ma jedną wiadomość assistant z całą listą
  `tool_calls`, potem wyniki w kolejności; dopiero po nich kolejna decyzja.
- Limity: maks. 8 `tool_calls` na decyzję (więcej = `FAILED` przed efektem,
  także w adapterze providera). Każde `call_id` musi być niepuste i unikalne
  w paczce; duplikat/pusty to `ProviderError`/`FAILED` **przed** pierwszym
  efektem i bez wierszy `steps`. `--max-steps` liczy kroki, nie decyzje;
  paczka większa niż pozostały budżet nie wykonuje się częściowo, a paczka,
  która **wyczerpuje** budżet, dostaje jedną turę providera bez prawa do
  narzędzi: finish → `DONE`, prośba o narzędzia → `FAILED_BUDGET` przed
  efektem. Pierwszy `unknown`/błąd przerywa sekwencję — kolejne wywołania z
  tej decyzji nie powstają (at-most-once per krok zostaje).
- Historia: `provider_decision.calls` zapisuje pełną listę
  `{name,args,id}` (z redakcją), a `sessions.load_history` odtwarza wszystkie
  `tool_calls` i odpowiadające im `role: tool` po `tool_call_id`; stare
  transkrypty bez `calls` nadal dają tekstowe `[OBSERVATION]`. Po crashu w
  środku paczki brakującym odpowiedziom dopisuje syntetyczny
  `{"ok": false, "code": "INTERRUPTED"}` (zgodny z `abandoned`), więc
  historia nie kończy się assistantem bez odpowiedzi (OpenAI 400).
- Dowód: 15 nowych testów hosta względem 255 sprzed T14 (`test_provider.py`:
  dwa `fs.write` w jednej
  decyzji → dwa pliki, dwa wiersze i dwa `role: tool`; `fs.read`+`fs.list` →
  oba wyniki w następnej turze; `unknown` w pierwszym → drugi niewykonany;
  `DENIED` w drugim → pierwszy efekt zostaje; duplikat/pusty `call_id` → zero
  plików i zero wierszy; 8 dozwolone / 9 odrzucone; crash między krokami →
  wcześniejszy `done`, następny `proposed`→`abandoned`/`unknown`; budżet
  wyczerpany paczką + finish → `DONE`, + narzędzia → `FAILED_BUDGET`;
  pełna historia 2 wywołań z transkryptu; `test_sessions.py`: przerwana
  paczka → dwa `role: tool` z syntetycznym `INTERRUPTED`, pełna paczka bez
  syntetyka), bramka G56; host **270 testów
  (skip 1 z binarką, 35 bez)**; `make verify-full` zielone, zero nowych
  zależności i zero zmian w `app/src/*`.

## 2026-12-01 — T13a: proaktywność hosta (#17)

- **`--tick` / `--tick --run` w hoście** (`host/ardntai_py/proactive.py`):
  reguły z `policies/*.json` workspace, wyzwalacze `session_failed`,
  `denied` (transkrypt + `.agent/trigger_inbox.jsonl`) i `idle_hours` (mtime
  najnowszego transkryptu). Brak transkryptu = brak stanu = brak wyzwalacza.
- **Default-deny i fail-closed:** brak plików polityk to zero akcji i zero
  `.agent` (także w dry-run). Zły JSON, nieznane `when`, puste `action`,
  `cooldown_hours < 1` albo zły `quiet_hours` → `FAILED policies`, exit 2,
  zero akcji. Kolejność plików jest stała, zduplikowane `name` to błąd.
- **Cooldown** w `.agent/proactive.json` (`rules.<name>.last_run`) zapisuje
  tylko udany spawn workera. Dry-run nic nie zapisuje, więc podgląd nie
  zjada okna; błąd spawnu nie zapisuje cooldownu (następny tick próbuje
  ponownie). Log `.agent/policies.log` zachowuje format Rusta
  `{"at","policy","effect","shadow"}`.
- **Cisza** `quiet_hours` liczona w godzinach lokalnych jako `[od, do)`;
  `od == do` to błąd, a okno przez północ (`[22, 6)`) jest sumą
  przedziałów. Trafienie w ciszy daje `SUPPRESS … cisza` i zero spawnów.
- **Paritet shadow/budżet:** `shadow_days` liczy się od mtime pliku reguły
  (świeża reguła tylko loguje), a `max_per_day` jest globalnym budżetem
  odpalen/24 h (najniższa wartość); brak pól = brak limitu. Oba stany
  wchodzą do cooldownu dopiero po udanym spawnie.
- **Pętla i lock:** sygnały pomijają transkrypty `worker-*` (worker nie
  napędza kolejnego workera), a odmowy są deduplikowane po
  `(at, tool, reason)` między transkryptem a `trigger_inbox`.
  `--tick --run` bierze `.agent/proactive.lock` (`O_CREAT|O_EXCL` + pid)
  i zwalnia w `finally`; równoległy tick daje `tick: locked`, exit 0, zero
  spawnów. Sesja ma sufiks pid, więc dwa ticki nie piszą tego samego logu.
- **Worker:** `python3 host/run.py -w <ws> --once --provider <ten sam>
  --session worker-<name>-<epoch>-<pid> [--profile …] -- "<action>"`, nowa
  sesja procesu (`start_new_session=True`), log `.agent/workers/<sesja>.log`
  (`0600`), `ARNDTAI_WORKER=1`. Host nie czeka; krótki `wait(0.2)`
  odrzuca natychmiastowy exit != 0 bez zapisu cooldownu. `--` chroni
  action zaczynające się od `-`. W tym env CLI wymaga `--session worker-*`;
  zwykła literówka w `--session` nadal daje exit 2. Profil reguły jest
  walidowany przed spawnem.
- **Testy:** 32 w `host/tests/test_proactive.py` (m.in. default-deny, zły
  JSON, nieznane `when`, puste `action`, zły profil, cooldown, shadow,
  `max_per_day`, cisza przez północ i granice, `session_failed`, `denied`
  z inboxu i dedup, `idle_hours`, worker jako sygnał, lock równoległy,
  brak rekurencji, env/sesja widoczne w logu, natychmiastowy błąd workera,
  sesja `worker-*`). Host: **238 testów (skip 1)**; `make verify-full`
  zielone; zero nowych zależności i zero zmian w `app/src/*`.
- **Przykłady:** `host/examples/policies/` (poza aktywnym `policies/`, więc
  nieaktywne w świeżym workspace i przy `-w .`). Opis: `host/README.md`,
  `policies/README.md`, G54.
## 2026-12-01 — T13b: vault drugiego mózgu w kontekście pamięci (host)

- `memory.py` ma sekcję `vault`: czyta `.agent-memory/vault/index.md` i pliki
  `.md` bezpośrednio z tego katalogu (bez podkatalogów), z pominięciem
  nie-UTF8/IOError. Kolejność: `index.md`, potem notatki od najnowszej
  (mtime); nagłówek podaje liczbę notatek i szacunek tokenów.
- Poziomy: `lite` bez vaulta, `pro`/`ultra` z vaultem. Priorytet:
  `profile` (nigdy nie ucinany) > `project` > `vault` > `facts` > `episodes` >
  `graph` > `fts`; budżet tnie fakty przed vaultem. `--show-context` pokazuje
  `SECTION vault priority=2`, a brak vaulta to zero sekcji, nie błąd.
- Dowód: 17 nowych testów hosta (`test_memory.py`: brak/notatki/kolejność/
  nie-UTF8/poziomy/układ z `vault::ingest`/budżet/CLI oraz symlinki plików
  i katalogu vaulta, symlink `index.md`, notatka 8 MB, mtime z przyszłości,
  limit 200 notatek), bramka G55; `make verify-full` zielone, zero zmian
  w `app/src/*`.
- Bezpieczeństwo: vault musi być realnym katalogiem (`lstat` + `S_ISDIR`, bez
  symlinka; realny vault == `<realny workspace>/.agent-memory/vault`),
  otwierany `O_DIRECTORY|O_NOFOLLOW` z weryfikacją inode; pliki przez
  `O_NOFOLLOW`, limit 200 notatek, 256 KB/plik i odczyt tylko do budżetu.

## 2026-11-28 — po T0/T4/T1/T9b: pomiar i zielona bramka

- **Pomiar kodu:** 309 testów unit + 43 integration, demo 47/47, 27 plików
  `app/src/*.rs` (28 317 linii), 7 narzędzi w `tools::NAMES`.
- **ADR-006 przyjęty** (Python host + Rust trust core; zastępuje decyzję
  „rdzeń zostaje w Rust" z ADR-004). Research: `docs/research/2026-11-27/`
  (5 raportów + synteza). Spec i kolejność: `docs/specs/2026-11-27-python-host-trust-core.md`.
- **Bramki dowiedzione:** G39 (T0 — błąd stanu nie wykonuje efektu, `unknown`
  zamiast fałszywego `DONE`), G34 (T4 — Landlock jako granica jądra),
  G41 (T1 — klient MCP waliduje argumenty względem `tools/list`).
- **Dokumenty przestały kłamać:** `README.md`, ten plik i `ARCHITECTURE.md`
  podają zmierzone liczby; `scripts/check_docs.py` w `make verify` odrzuca
  powrót starych fraz i liczb (7 plików). `make lint` (fmt + clippy) jest
  zielony, a `make verify-full` przechodzi lokalnie i w CI.
- **Praca rozpisana:** GitHub issues #1–#11 odpowiadają ticketom T0–T9;
  T0–T7, T9/T9b, T8b i T10 zamknięte; w #10 zostaje lista sesji/`/resume` hosta.
- **T2 walking skeleton (2026-11-28):** `host/` w Pythonie (stdlib): klient MCP,
  SQLite `proposed/done/abandoned`, `unknown` po efekcie zamiast `failed`,
  strażnik `complete` (`AND status='proposed'`), SIGKILL bez duplikatu.
  31 testów Pythona w `make verify` (0,7 s; stan T2 — dziś 120, G47); start
  max 4,95 ms, p99 przez stdio 3,68 ms.
- **T3b — koniec `#core` (2026-11-28):** host spawnuje perimetr z
  `--stateless` i woła go z tym samym `session_id` (bez sufiksu). Jeden krok =
  jeden wiersz `steps`, jedna sesja `task=<zadanie>`, zero fantomowych sesji
  `task='mcp'` i zero `state.db` po stronie perimetru. Klasy efektów hosta są
  1:1 z `app/src/tools.rs` (`memory.ingest` = `idempotent`, `notify.send` =
  `non_idempotent`), a polityka retry po crashu jest wspólna
  (`read`/`idempotent` wolno powtórzyć; `non_idempotent`/`irreversible` →
  `UNKNOWN`, exit 3). Retry to polityka biblioteczna dla wywołującego, który
  zachowa sesję i plan; `--resume` raportuje `UNKNOWN` bez powtórki.
  Wymagany perimetr 0.3+ (`--stateless`); starsza binarka kończy start
  czytelnym błędem. Testy hosta: **120** (G47; dziś 172, G48).
- **T10 — provider i realna pętla (2026-11-28):** host woła `deepseek-v4.1-flash`
  (klucz z `~/.local/share/opencode/auth.json` albo `ARNDTAI_API_KEY`; nigdy
  w argv, env dziecka, logach ani transkrypcie), narzędzia z `tools/list`,
  natywne `tool_calls` + ścisły fallback JSON, wspólne bramki/stan/profil.
  Live: `write`+`read` → DONE, 6778 tokenów, 3 żądania; 182 testy hosta.
- **T8b — TUI jako klient hosta (2026-11-28):** `ardntai tui --host` spawnuje
  `host/run.py` (`ARNDTAI_HOST_CMD` / `--host-cmd` nadpisują komendę), czyta
  JSONL `{at,kind,data}` v3 w wątku i podaje te same `Value` do `handle_event`,
  co sesja Rust — bez drugiego renderera i bez duplikowania bramek. Wpisane
  zadanie idzie linią na stdin, `summary` kończy turę, `/quit` zamyka proces.
  Brak `python3`/hosta to czytelny błąd (exit 2), nie panic. `host/run.py`
  jest szukany tylko w katalogu bieżącym (jawne `--host-cmd`/
  `ARNDTAI_HOST_CMD` dla innej lokalizacji), a pompa stderr czyta bajty
  `read_until` + `lossy` do EOF, więc nie-UTF8 log nie blokuje hosta; przy
  EOF/błędzie TUI pokazuje 5 ostatnich linii `host(stderr)`. Nagłówek i
  stopka w trybie hosta nie pokazują `always-approve` ani `skille N`.
  Testy: 4 unit (2 `host_client` z atrapą `tests/fixtures/fake_host.py`
  + 2 TUI: flagi hosta i render `tool_result_unknown`) + 5 CLI (w tym
  realny host `--provider mock`); razem **328 unit + 43 integration**,
  host bez zmian **182**. Zrzut realnego przebiegu (mock provider,
  `write`+`read`, DONE): `app/shots/t8b-host-tui.png` (G50; snapshot,
  nie bramka).
  Lista sesji i `/resume` nadal czytają `.agent/sessions` rdzenia — host pisze
  transkrypty do `.agent/transcripts`, więc to zostaje otwarte w #10.
- **T11 — `fs.list` (2026-11-30):** agent widzi katalog, a nie tylko pliki,
  o których mu powiedziano. `fs.list` (`path` domyślnie `.`) zwraca
  `{entries:[{name,type,size}], count, truncated}`, sortowane po nazwie,
  limit 1000 wpisów. Sandbox jak `fs.read`: bez `..`, bez ścieżek
  absolutnych, symlink poza workspace i `.agent` odrzucone (`DENIED`);
  brak katalogu to `IO_ERROR`. Klasa `read`, `is_mutating=false` — detektor
  dryfu go pomija. Kontrakt `mcp.md` **v0.4**, `CONTRACT_VERSION = "0.4"`;
  host ma `fs.list` w `EFFECT_CLASS` i `KNOWN_TOOLS`, a profil `research`
  może listować. Testy: 7 nowych unit w `tools::tests` i 1 hosta (profil
  `research` + plan `fs.list`), G51.
- **T8c — sesje i wznowienie w trybie hosta (2026-11-30, #14):** host CLI ma
  `--list-sessions [--json]` (alias `--json-sessions`) — czyta
  `.agent/state.db` w trybie `mode=ro` i `.agent/transcripts`, zwraca `id`,
  `task`, `started_at`, `status`, `steps` (decyzje), `tool_calls`, `turns`,
  `last_at`, sortuje od najnowszej i **nie tworzy stanu**: świeży workspace
  nie dostaje `.agent`, a odczyt istniejącej bazy WAL może zostawić
  `-wal`/`-shm` (efekt SQLite). `--session <id>` (oraz `--resume <id>`)
  kontynuuje tę samą sesję: `id` zostaje, kolejne tury dostają `tasks.id`
  `<id>-2`, `<id>-3`, a numer kroków startuje powyżej zapisanego
  (`step_base`), więc `steps` nie łapie kolizji `(session_id, step_id)`;
  nieznane `id` to exit 2 bez efektu. Historia wraca z transkryptu
  (`task_start`/`provider_decision`/`tool_*`) do messages providera **po
  każdej turze**, także kolejnych linii `--stdin-tasks` (wszystkie linie =
  jedna sesja; świadoma zmiana). Wejście w sesję jest jawne w `gate RESUME`
  (dokładnie raz na turę) i `task_start.resume`. TUI `--host` pokazuje listę
  sesji hosta (spawn `--list-sessions --json` na starcie, odświeżenie po
  każdym `summary`), `Enter` odtwarza transkrypt (płaski `SessionLog` i
  zagnieżdżone `data`) i restartuje hosta z `--session <id>`, a `n` zamyka
  proces starej sesji. Liczniki są rozdzielone: `kroki N` = decyzje
  (`provider_decision`, także bez tekstu — w replayu syntetyczna myśl
  `plan: <tool>`), `narzedzia M` = wywołania; koniec mylącego
  `DONE · kroki 0` przy rozmowie. Testy: **328 unit + 43 integration**
  (3 nowe: 2 `host_client` z listą/resume i 1 TUI host-list), host **194**
  (12 nowych: 9 w `test_sessions.py`, 2 E2E historii w `test_events.py`,
  1 w `test_provider.py`; reszta bez regresji). Ograniczenie ówczesnej wersji:
  historia była tekstowa — transkrypt nie miał `tool_call_id` ani pełnej
  treści finalnej odpowiedzi, więc assistant dostawał `thought`, a wynik
  narzędzia wracał jako `[OBSERVATION]` w `user`. T14 (wyżej) dokłada pełne
  `calls` i odtwarza `role: tool`; stare transkrypty zachowują ten fallback.
- **T12 — pełny ślad audytu w transkrypcie (2026-12-01):** trwały
  `.agent/transcripts/<id>.jsonl` ma te same kindy co strumień
  `--json-events`: `task_start`, `store` (`path`, `journal_mode`,
  `busy_timeout`), osiem bramek w kolejności (`RECEIVED` → `PLANNING` →
  `STEP_PROPOSED` → `SCOPE_CHECK` → `POLICY_CHECK` → `EXECUTING` →
  `OBSERVE` → `STOP_CHECK`), `thought`, `tool_call`, `tool_result`,
  `denied`, `tool_result_unknown`, `store_error`, `error`, `task_end`.
  Każdy wpis przechodzi tę samą redakcję co strumień (klucz nie trafia do
  pliku), a `error` przy 401 jest dokładnie jeden i poprzedza `task_end`
  (`error` → `STOP_CHECK` → `task_end`). `--resume` wiąże transkrypt przed
  odzyskiwaniem, gdy plik istnieje; nowe zadanie (także jawne `session_id`)
  zaczyna plik od `task_start` i dokładnie jednego `store`, a `--resume`
  dopisuje `task_end` tylko do istniejącego transkryptu — wyjątki opisuje
  `events.md`. Testy hosta: **194** (skip 1; 11 nowych w
  `test_transcript.py`), G53.

## Co działa (z dowodem)

| obszar | dowód |
|---|---|
| pętla + bramki | `cargo test` → **337 unit + 43 integration**, exit 0; `cargo run -- demo` → 47/47 |
| trwały stan, wznowienie | nowa tura liczy kroki dalej (`max+1`), replay tylko w turze |
| idempotencja, sandbox | `mcp::tests`, `tools::tests`, `store::tests`, `sandbox::tests` (Landlock, G34) |
| narzędzia | 7: `fs.read`, `fs.list`, `fs.write`, `fs.append`, `notify.send`, `skill.load`, `memory.ingest` |
| TUI — ekrany | powitanie, rozmowa, lista sesji, modal sesji, `/model`, `/settings`, `/skills`, wyszukiwanie |
| TUI — dane | okno kontekstu z `limit.context` modelu; ceny z `cost.text.*`; licznik `skille N` |
| TUI — komendy | `/help`, `/model`, `/settings`, `/skills`, `/skill`, `/copy`, `/export`, `/clear`, `/quit`, `/resume`, `/checkin`, `/review`, `/accept`, `/reject` |
| ustawienia | `.agent/config`: motyw, tryb zgód (`always-approve`/`ask`), pamięć, znaczniki, mysz, limit odpowiedzi; env > plik > domyślna |
| skille | `skills/<nazwa>/SKILL.md`, trzy katalogi, lista w prompcie (max 20), treść przez `/skill` lub `skill.load` (8 KB) |
| markdown | pulldown-cmark + syntect + unicode-width (vendored, T30): nagłówki, listy, kod (wszystkie gramatyki two-face, fallback plain), tabela ze zawijaniem, cytat; surowe w wynikach narzędzi |
| testy na żywo | `scripts/live_test.py`, 8/8 (realny model OC-Go, pty + pyte) |
| zrzut `--screenshot` | dwa testy w `app/tests/cli.rs` (PNG 960×608, rozmiar `83x38`, brak ścieżki → exit 2) — dodane przez CA w rundzie 19 |
| kill -9 | `app/tests/cli.rs` — trzy testy na prawdziwym SIGKILL: krok `done` wraca z wyniku, `proposed` → `abandoned`, perimetr MCP też nie powtarza; G15 w `GATES.md` |
| backfill FTS | baza bez `user_version` po migracji trafia w wyszukiwaniu — `store::tests::backfill_indexes_transcripts_written_before_fts_existed` (dowód: po usunięciu `rebuild` test jest czerwony) |
| kontrakty | `mcp.md` v0.4 i `CONTRACT_VERSION = "0.4"` (T11), `events.md` v2 (+`repair`, tabele M1) |
| bramki | `GATES.md` G1–G53 z hashami |
| kontrakty | `mcp.md` v0.4 i `CONTRACT_VERSION = "0.4"` (T11), `events.md` v3 (+`tool_result_unknown`, transkrypt hosta T12) |
| bramki | `GATES.md` G1–G51 i G53 (G52: T8c, osobny ticket) z hashami |

## Co pozostaje (M1)

1. ~~Faza C — web UI (MVP)~~ — `app/web/` (HTML+JS, bez zależności): lista sesji,
   13 typów eventów, filtr `kind`, szukanie, tail po pełnych liniach; sprawdzone
   w Orca browser (commit `d52a675`, zrzut `app/shots/faza-c-sesja.png`).
   Render markdown (`markdown.js`) i sterowanie zadaniami (`serve.py`:
   `POST /api/run`, `POST /api/stop`) są w środku.
2. ~~Perimetr MCP po SIGKILL~~ — sprawdzone 19 listopada: perimetr oddaje wynik
   z `steps.result_json`, efektu nie powtarza; trzy testy w `app/tests/cli.rs`.
3. Python host (ADR-006 Accepted): T0–T7, T9, T3b, T10, T8b i T8c zamknięte;
   lista sesji i `/resume` czytają teraz transkrypty hosta. Parytet: G34,
   G39, G41–G56, G57, G59–G66, G67–G68, G70–G74. Host: 586 testów.
   G39, G41–G56, G57, G59–G66, G67–G70. Host: 595 testów (T25: shell.exec, T27: web.fetch, kontrakt 0.6).
   G39, G41–G56, G59, G61–G66, G71–G73. Host: 475 testów.
   G39, G41–G56, G62–G66. Host: 401 testów.
   G39, G41–G56, G62–G66, G68. Host: 413 testów.
4. **Repo git jest** (`github.com/kamilarndt/ArndtAi`, publiczne, od 19 listopada);
   `make verify` + hook pre-commit pilnują dowodów przed commitem.
5. Streaming tokenów: provider wysyła `stream: true`, TUI pokazuje tekst
   w miejscu (`provider::Delta`); pętla nadal dostaje jedną kompletną decyzję
   na krok, więc kolejny krok planowania czeka na koniec strumienia.

## Znane ograniczenia (nie błędy)

- Licznik kontekstu: `usage` używane, gdy provider je zwraca; inaczej szacunek z `~`.
- `/copy` zależy od terminala (OSC 52 bywa wyłączone) — komunikat mówi „wysłano".
- Oryginalnego pagera nie uruchamialiśmy (wymaga konta xAI); wierność oparta na
  zrzucie README i kodzie `xai-grok-pager`.
- Glif `❯` w zrzutach PNG wychodzi jako `>` — font8x8 nie ma U+276F; w terminalu jest poprawny.


## Wydanie 0.1.0 (2026-11-19)

- `cargo install --path app` → `ardntai 0.1.0`; `--version` to flaga (G17).
- Realne zadanie na żywym modelu (`mimo-v2.6-flash`, OC-Go): DONE w 3 krokach,
  2 wywołania narzędzi, plik `one.txt` = `alfa`; transkrypt
  `app/shots/live-v01b-sesja.jsonl`.
- README przepisany pod użytkownika (instalacja, pierwsze zadanie, ograniczenia).
- ADR-004 zamknięty: rdzeń zostaje w Rust (decyzja zastąpiona przez ADR-006
  2026-11-27; wpis zostaje jako historia).

## Audyt ustaleń (2026-11-19)

`docs/audits/spec-gap-2026-11-19.md` — 79 wymagań z `craft-anything-input/00-09`:
DONE 36, CZĘŚĆ 24, BRAK 18. Domknięte tego dnia:

- kontrakt eventów **v2** z `gate` (G18) — trajectory ma etapy bramek;
- `personality/base.md` i `skills/przyklad/SKILL.md` w repo (A08) — `ardntai skills`
  widzi osobowość z pliku i 1 skill (647 B, lista w promptcie: 70 znaków);
- single-writer: ADR-001 nowelizacja (A19) — perimetr MCP jako świadomy wyjątek
  ograniczony do tabeli `steps`.

Otwarte: web control (`POST /run`), pamięć Pro/Ultra, proaktywność.

## v0.3 (2026-11-19)

- `app/web/serve.py` — serwer UI (Python, stdlib): `POST /api/run`, `--resume`,
  `POST /api/stop`, `GET /api/status`, `GET /api/sessions`, tail po `Range`.
- UI: pole zadania + `Uruchom`/`Zatrzymaj`, status biegu, auto-wybór nowej sesji.
- Bezpieczeństwo: bind 127.0.0.1, jedno zadanie naraz (409), treść zadania nie
  jest ścieżką. Rdzeń (`app/src/`) i `Cargo.toml` nietknięte.

## Pamięć: co działa (2026-11-20)

| poziom | czyta | pisze |
|---|---|---|
| lite | `memory/project.md`, FTS po transkryptach | nic |
| pro | + `memory/facts.md`, `memory/episodes.md` | `.agent-memory/episodes.md` (wiersz na przebieg) |
| ultra | + `memory/graph.md` | to samo co pro (konsolidacja grafu: brak) |

Otwarte: ekstrakcja faktów i konsolidacja w tle wymagają wywołania modelu;
`graph.md` jest czytany, ale nikt go nie generuje.

## Jeden writer na workspace (2026-11-20)

`.agent/run.lock` (pid) blokuje drugi przebieg: kod wyjścia 2, status
`FAILED_LOCKED`, komunikat z pidem. Lock po crashu jest sprzątany przy
następnym starcie. Dotyczy CLI, TUI i zadań uruchamianych z web UI
(`serve.py` dodatkowo ma własne 409 dla dwóch żądań w jednym procesie).

## Fakty (ultra) — 2026-11-20

`--memory ultra` po zadanym `DONE` robi jedno dodatkowe, tanie wywołanie modelu
i dopisuje do `.agent-memory/facts.md` maks. 3 trwałe fakty (bez duplikatów).
`pro` wymaga `--facts`; `lite` i tryb offline nic nie robią. TUI jeszcze nie
woła ekstrakcji — tylko CLI.

## Proaktywność (2026-11-20)

`ardntai tick` sprawdza reguły z `policies/*.json` bez modelu i bez sieci:
`session_failed`, `denied`, `idle_hours`. Default-deny — brak reguły to wpis
w `.agent/policies.log`, nie akcja. `cooldown_hours` chroni przed powtórką,
`shadow_days` trzyma świeżą regułę w trybie obserwacji. Efekt: wiersz
w `.agent-memory/notes.md` (czytany przez pamięć `pro`/`ultra`).

Otwarte ze specu 06: `worker-<task_id>` (sesja robocza), limit równoległości,
budżet uwagi i godziny ciszy, `trigger_inbox` po stronie perimetru.

## Runda proaktywna (2026-11-20)

- `tick`: `quiet_hours` (UTC, okno przez północ) i globalny `max_per_day`
  (budżet uwagi liczony z logu 24 h).
- Perimetr pisze surowe odmowy (`scope`, `..`, `.agent`) do
  `.agent/trigger_inbox.jsonl`; `tick` dolicza je do sygnału `denied`.
  Błąd schematu nie zostawia śladu (świadomie — to błąd klienta).
- TUI: `tick` na starcie; przy `DONE` na `--memory ultra` ekstrakcja faktów
  w tle.

## Konsolidacja Ultra (2026-11-20)

`ardntai consolidate` buduje `memory/graph.md` z faktów i epizodów (klastry
tematyczne, bez modelu). Pusty magazyn nie tworzy pliku. `ultra` czyta ten
plik w kolejnych przebiegach (`context.rs:156-158`).

## Second brain (2026-11-20)

`.agent-memory/vault/` z `index.md`; `ardntai ingest <plik> [--title ...]` oraz
narzędzie `memory.ingest` kopiują tekst i dopisują wpis. Pusty na start,
ingest tylko na jawne polecenie (spec 02). Źródło spoza workspace → `DENIED`.

## Self-improvement (2026-11-20)

`ardntai improve` liczy powtarzające się odmowy (transkrypty + `trigger_inbox`)
i proponuje regułę `policies/*.json`; `--apply` zapisuje propozycję do
`docs/proposals/` i nie zmienia artefaktów. Eval gate (Pass^k, holdout, canary,
auto-rollback) ze spełu 06 nie jest zbudowany — świadomie: bez niego
automatyczne stosowanie byłoby niebezpieczne, a propozycje są przeglądane ręcznie.

## Stan względem specu 00–09 (2026-11-20)

| obszar | pozycje | stan |
|---|---|---|
| rdzeń, pętla, bramki (05) | A01-A12 | DONE |
| magazyn, transkrypty, recovery (01) | A13-A20 | DONE |
| perimetr MCP (01, 04) | B01, B04 | DONE |
| pamięć Lite/Pro (02) | B02, B06 | DONE |
| pamięć Ultra: konsolidacja (02) | B03 | DONE (`consolidate`) |
| second brain + ingest (02, 00) | B05 | DONE (`vault`, `memory.ingest`) |
| rozbiórki REA (02-06) | B07, C05, E09 | DONE: `docs/re/hyatlas-memory.md`, `character-cards.md`; dsh-superagent CZĘŚĆ (publiczny opis) |
| osobowość jako plik (03) | C01-C04 | CZĘŚĆ: `personality/base.md` czytany; format karty (C03) POZA ZAKRESEM |
| skille (04) | D01-D03, D05 | DONE |
| pluginy (04) | D04 | POZA ZAKRESEM (ADR-004) |
| proaktywność (06) | E01-E05 | DONE (`policies/`, `trigger_inbox`, `tick`, `tick --run`, cisza i budżet) |
| self-improvement (06) | E06 | DONE: `improve` + `--gate` (eval + rollback) |
| eval gate (06) | E07 | DONE: `eval` (Pass^k) + rollback w `improve --gate` |
| TUI (NEXT.md) | rundy 14-18 | DONE (bez voice/share/plugin/workflow/dashboard) |
| web UI (09 Faza C) | F01-F11 | DONE: odczyt + sterowanie (`serve.py`), streaming przez tail |

## Eval gate (2026-11-20)

`ardntai eval [--k N]` — Pass^k na `evals/cases/*.json`, provider mock,
czysty workspace na każde powtórzenie. `ardntai improve --gate` przepuszcza
kandydata przez zestaw i robi auto-rollback z snapshotu `policies/`, gdy
cokolwiek padnie; brak przypadków odrzuca zmianę.

## MCP: klient waliduje schematy z `tools/list` (2026-11-27)

`McpClient` po `initialize` pobiera `tools/list` i trzyma mapę
nazwa→`inputSchema`; `call` odrzuca nieznane narzędzie oraz argumenty
niezgodne ze schematem kodem `SCHEMA_ERROR`, zanim wyśle `tools/call`.
Perimetr bez schematów nie startuje — to świadome fail-closed: awaria
`tools/list` (albo pusty/brakujący schemat) kończy run statusem
`FAILED_ERROR`, bez żadnego efektu. Kontrakt v0.3 (T3); negocjacja wersji:
ten sam major i minor serwera ≤ minor klienta (serwer 0.1 akceptowany,
1.0 odrzucany).

## Vendoring grok-build: klocki markdown/TUI (2026-12-10, G71)

`third_party/` — 4 crate'y z mirroru `/home/karndt/projects/_refs/grok-build`
(`SOURCE_REV 559751fdcec02d413e4c57c8832ab275e4f44980`, stan 2026-11-14),
Apache-2.0 (SpaceXAI): `markdown-core/`, `markdown/`, `ratatui-inline/`,
`ratatui-textarea/` (oryginalne nazwy pakietów `xai-grok-*`, `src/`
identyczne z mirroru — `diff -r` czysty; pominięte `target/.git/fuzz/benches/bin`).
Celowo poza zakresem: `pager-render` (runtime tokio), `shared` (hub),
`config` (crypto) — decyzja S800 VENDOR-CZĘŚĆ.
Podpięcie: path-dependencies w `app/Cargo.toml` (`default-features = false`,
`markdown` bez `playground`); `rust-version` 1.80 → **1.94** (= pin mirroru
`rust-toolchain.toml`; minimum edition 2024 to 1.85, ale niższych wersji nie
zweryfikowano). Atrybucja: `third_party/README.md`, `LICENSE.grok-build`,
`NOTICE.ratatui-inline/textrea`, `THIRD-PARTY-NOTICES.vendored` (91 wpisów
z mirroru; brak tylko 4 klocków first-party).
Dowód: `app/tests/vendor_markdown_smoke.rs` (nagłówek/kod/tabela/link przez
`render_markdown_ratatui_full`, bez TUI). Stan: 331 unit + 43 integration
+ 1 smoke (0 failed); host 395 (skip 1); `make verify` zielone.
`make verify-full`: fmt czyste, clippy CZERWONE na 2 pre-existing lintach
(`tui.rs:3987`, `markdown/tests.rs:558` — pliki spoza tego ticketa, nowe
linty toolchainu 1.99.1; repo nie ma pinu toolchainu). Build: 12,5 s
przed → 15,9 s pierwszy po (warm no-op 0,07 s); `cargo build --offline`
bez sieci, `Cargo.lock` zero źródeł `git` (tylko crates.io + path).
