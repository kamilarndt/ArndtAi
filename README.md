# ArndtAi

[![make verify](https://github.com/kamilarndt/ArndtAi/actions/workflows/verify.yml/badge.svg)](https://github.com/kamilarndt/ArndtAi/actions/workflows/verify.yml) [![release](https://img.shields.io/github/v/release/kamilarndt/ArndtAi)](https://github.com/kamilarndt/ArndtAi/releases/tag/v1.0.0)

Agent wykonawczy, który robi zadania na plikach w jednym katalogu roboczym:
czyta, listuje katalog, pisze, dopisuje, wysyła powiadomienie, ładuje skill
i wciąga notatkę do pamięci — siedem narzędzi perimetru — a po crashu nie
powtarza tego, co już
zrobił. Dwa interfejsy: terminal (TUI) i przeglądarka (podgląd oraz sterowanie
sesjami). Rdzeń w Rust, bez zależności HTTP (provider woła `curl`).

## Instalacja

```sh
cargo install --path app          # daje `ardntai` w ~/.cargo/bin
# albo bez instalacji:
cd app && cargo build --release   # app/target/release/ardntai
```

Wymagania: Rust (edition 2021), `curl` w PATH. Klucz providera podajesz
zmienną środowiskową — nigdy w argv:

```sh
export ARNDTAI_API_KEY=...            # OpenAI-compatible
export ARNDTAI_BASE_URL=...           # np. https://opencode.ai/inference/go/openai/v1
export ARNDTAI_MODEL=...              # opcjonalnie: id modelu
```

## Pierwsze zadanie

```sh
mkdir -p /tmp/ws && cd /tmp/ws
ardntai "write a.txt :: tresc; read a.txt"     # mock: działa bez klucza
ardntai "notatka: dodaj linie" --provider openai
ardntai tui                                    # tryb terminalowy
ardntai tui --host --provider mock             # TUI jako klient hosta Pythona
ardntai --resume "dopisz druga linie"           # wznowienie po przerwaniu
python3 host/run.py -w /tmp/ws --list-sessions --json   # sesje hosta (tylko odczyt)
python3 host/run.py -w /tmp/ws --session <id> "read a.txt"  # kolejna tura tej sesji
# --stdin-tasks: WSZYSTKIE linie to jedna sesja (kroki dalej, wspólna historia)
printf 'write a.txt :: alfa\nread a.txt\n' | python3 host/run.py -w /tmp/ws --stdin-tasks
```

Podgląd sesji w przeglądarce (tylko odczyt):

```sh
cd /tmp/ws && python3 -m http.server 8765
# otwórz http://127.0.0.1:8765/<ścieżka-do-ArndtAi>/app/web/
```

Sterowanie zadaniami z przeglądarki (`serve.py`, Python stdlib):

```sh
python3 app/web/serve.py --workspace /tmp/ws --port 8766 \
  --bin ./app/target/debug/ardntai
# otwórz http://127.0.0.1:8766/web/
```

## Znane ograniczenia (1.0.0)

- Model odpowiada strumieniem (`stream: true`), a TUI pokazuje tekst w miejscu;
  pętla nadal planuje jeden krok na raz, więc kolejny krok czeka na koniec
  odpowiedzi.
- Statyczna strona web tylko czyta; zadania wysyłasz przez `serve.py`, TUI albo CLI.
- `demo` i część testów działają na atrapie providera; zachowanie prawdziwego
  modelu zależy od niego (format JSON, limity).
- Jeden writer bazy: dwa procesy na tym samym workspace to nie jest wspierany
  scenariusz (poza perimetrem MCP, który ma własną bramkę).
- `tui --host` uruchamia `host/run.py` **tylko z katalogu bieżącego**
  (inna lokalizacja wymaga jawnego `--host-cmd` albo `ARNDTAI_HOST_CMD`);
  nie szuka skryptu w katalogach nadrzędnych.
- Bez podpisu binarki i bez auto-update. CI po stronie GitHuba jest aktywne
  (`.github/workflows/verify.yml`) i woła `make verify-full`; bramka jest
  zielona (5/5 + lint 0).

Stan szczegółowy: `docs/STATUS.md`; bramki i dowody: `GATES.md`.

## Układ

```
app/                     kod (Cargo.toml, src/, tests/)
docs/contracts/          mcp.md, events.md — formaty zamrożone
docs/architecture/adr/   ADR-001..006 (dwie decyzje o numerze 004: język i pluginy)
docs/re/                 notatki decyzyjne, odstępstwa
docs/specs/              specyfikacje funkcji (Faza C)
docs/ARCHITECTURE.md     jak zbudowane (moduły, pętla, magazyn)
docs/STATUS.md           co zrobione, co otwarte, dług
docs/README.md           mapa dokumentacji
audyty/                  audyt 2026-11-13 + paczka zip do audytu
scripts/verify.py        dowody do checks/craft.json (wymaga craft.json; patrz docs/STATUS.md)
GATES.md                 bramki akceptacji i komendy
AGENTS.md                zasady pracy w repo
```

Kod jest w `app/`, bo projekt jest prowadzony przez Craft Anything w trybie
„start-from": korzeń trzyma dokumenty, aplikacja żyje w `app/`.

## Uruchomienie

```sh
cd app
cargo build
cargo test                              # 328 unit + 43 integration
cargo run -- demo                       # 47 sprawdzen na realnych artefaktach
cargo run -- -w /tmp/ws "write a.txt :: tresc; read a.txt"
cargo run -- -w /tmp/ws "notify gotowe"
cargo run -- -w /tmp/ws --resume        # wznowienie po przerwaniu
```

Polecenia: `run`, `demo`, `tui`, `skills`, `status`, `tick`, `tools`.

Flagi: `-w/--workspace`, `--provider mock|anthropic|openai`, `--steps N`,
`--memory lite|pro|ultra`, `--facts`/`--no-facts`, `--mcp|--no-mcp`,
`--resume`, `-q`.
Komendy pomocnicze: `mcp` (serwer MCP na stdin/stdout), `skills`, `status`,
`demo`.

## Co działa

| komenda | co robi |
|---|---|
| `ardntai run "<zadanie>"` | jedno zadanie: pętla, bramki, perimetr MCP |
| `ardntai run --resume "<dopisek>"` | wznowienie ostatniej sesji (at-most-once) |
| `ardntai tui` | terminalowy interfejs (historia, `/model`, `/skills`, `/export`) |
| `ardntai tui --host` | to samo UI, ale eventy i zadania idą do hosta Pythona (`--provider` domyślnie `openai`); lista sesji czyta `--list-sessions`, `Enter` wznawia `--session <id>` i odtwarza historię z `.agent/transcripts` |
| `python3 host/run.py --list-sessions [--json]` | sesje hosta: `id`, zadanie, status, kroki (decyzje) i narzędzia; **nie tworzy stanu** (świeży workspace bez `.agent`; odczyt istniejącej bazy WAL może zostawić `-wal`/`-shm`) |
| `python3 host/run.py --session <id> "<zadanie>"` | kontynuacja tej samej sesji: ten sam `id`, kolejna tura, kroki dalej; historia z transkryptu |
| `ardntai demo` | 47 sprawdzeń na realnych artefaktach |
| `ardntai status` | stan workspace: sesje, pamięć, outbox, model |
| `ardntai skills` | osobowość, skille i poziom pamięci |
| `ardntai tick` | reguły proaktywne z `policies/*.json` (default-deny) |
| `ardntai tick --run` | to samo + start zadania reguły w sesji `worker-*` |
| `ardntai consolidate` | graf pamięci (`memory/graph.md`) z faktów i epizodów |
| `ardntai ingest <plik>` | second brain: kopia do `.agent-memory/vault` + index |
| `ardntai improve` | propozycje reguł z powtarzalnych odmów (`--apply` → `docs/proposals/`, `--gate` → eval + rollback) |
| `ardntai eval [--k N]` | eval gate: Pass^k na `evals/cases/*.json` (provider mock) |
| `ardntai tools` | lista narzędzi perimetru i ich argumentów |

## Czego nie ma (świadomie)

- **Pluginów in-process** — ADR-004; perimetr to MCP.
- **Canary/auto-rollback na produkcji** — jest Pass^k i rollback reguł w `improve --gate`,
  nie ma stopniowego wdrażania na żywym ruchu (brak ruchu).
- **Rozbiórek REA** HyAtlas/Hello Minds/SillyTavern/dsh — brak źródeł,
  `docs/re/README.md`.

## Bramki

Zadanie przechodzi, gdy: allowlista i budżet przepuszczają akcję, a po
wykonaniu krok jest `done` w `.agent/state.db`. Odmowa kończy się wpisem
`denied` i po trzech z rzędu statusem `FAILED_STALLED`.

## Stan trwały

- `.agent/state.db` — `sessions`, `steps`, `outbox`; WAL + `busy_timeout=5000`.
- `.agent/sessions/<id>.jsonl` — transkrypt eventów (`docs/contracts/events.md`).
- `.agent/resume` — `session_id`, w który trafia `--resume`.
- `.agent/outbox/notifications.log` — eksport powiadomień (źródłem prawdy jest
  tabela `outbox`).

## Bezpieczeństwo

- Ścieżki wyłącznie względne, bez `..`; cel jest canonikalizowany i porównywany
  z korzeniem **oraz** z `.agent` — symlink/alias do `.agent` jest odrzucany.
- Zapis atomowy (`create_new` + `O_NOFOLLOW` + `rename`), limit 1 MB.
- Klucz API nie występuje w `argv`: nagłówki idą do pliku `0600` przez
  `curl --config`.

## Dokumenty

- `AGENTS.md` — zasady pracy agenta w tym repo (układ, komendy, ograniczenia).
- `docs/README.md` — mapa całej dokumentacji.
- `docs/STATUS.md` — stan: co działa, co zamknięte po audycie, co otwarte.
- `docs/ARCHITECTURE.md` — budowa: moduły, pętla, magazyn, sandbox, provider.
- `docs/contracts/mcp.md` — koperta wywołań, kody błędów.
- `docs/contracts/events.md` — schemat eventów i tabel.
- `docs/re/README.md` — decyzje, odstępstwa, znane braki.
- `audyty/arndtai-2026-11-13.md` — audyt wejściowy (F1-F32).

## CI

`make verify` (build, testy, demo, dowody, spójność dokumentów) jest zielone
lokalnie i w hookach. `make verify-full` (= `verify` + `lint`) przechodzi
lokalnie: 5/5 checków i zero błędów `cargo fmt --check` / `clippy -D warnings`.
CI (`.github/workflows/verify.yml`) instaluje `rustfmt` i `clippy` i woła
`make verify-full`. `make lint` przy braku `rustfmt`/`clippy` kończy się
**niezerowym kodem** i komunikatem `LINT FAIL` — brak narzędzia nie jest
„zielonym” wynikiem. Repo jest publiczne, więc minuty Actions są darmowe.

## Licencja

MIT — patrz `LICENSE`.

## Launcher `arndtai`

```sh
ln -s "$PWD/scripts/arndtai" ~/.local/bin/arndtai
arndtai                 # TUI jako klient hosta Python (--host)
arndtai --legacy        # stary TUI w rdzeniu Rust
arndtai run "zadanie"   # reszta komend przechodzi do binarki
```

Domyślny workspace to `~/agent-ws` (nadpisz `-w` albo `ARNDTAI_WORKSPACE`).
