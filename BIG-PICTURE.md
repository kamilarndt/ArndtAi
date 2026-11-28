<!-- open-steps:begin -->
_Snapshot historyczny: zmierzony 2026-11-19, zanim repo było w git. Aktualny stan: sekcja „2026-11-27” na końcu pliku i `docs/STATUS.md`._
_Etapy datowane tam, gdzie stoją; wszystko bez daty w tym bloku nie jest zmierzone._

## Czym to jest

ArndtAi to samodzielny agent wykonawczy: dostaje zadanie po polsku, sam planuje
kroki, woła narzędzia (czytanie, pisanie i dopisywanie plików, powiadomienia,
ładowanie skilli) i zapisuje każdy krok w bazie SQLite. Ma bramki zgód, więc
nie każdy zapis przechodzi bez pytania. Obsługuje go się z terminala (TUI)
albo z linii poleceń. Napisany w Rust, buduje się i testuje lokalnie na Linuksie.

## Co w nim jest

| Funkcja | Co robi | Etap | Ostatnia praca | Sygnał |
|---|---|---|---|---|
| pętla decyzyjna z bramkami | planuje krok, sprawdza zakres, wykonuje narzędzie | live (14 lis) | nie sprawdzono | nie sprawdzono |
| trwały stan i wznowienie | SQLite WAL, transkrypty JSONL, `--resume` liczy kroki dalej | live (14 lis) | nie sprawdzono | nie sprawdzono |
| perimetr narzędzi MCP | `fs.read`, `fs.write`, `fs.append`, `notify.send`, `skill.load` | live (14 lis) | nie sprawdzono | nie sprawdzono |
| TUI (ratatui) | powitanie, rozmowa, sesje, `/model`, `/settings`, `/skills`, `/copy`, `/export`, markdown | live (14 lis) | nie sprawdzono | nie sprawdzono |
| skille | `SKILL.md` z trzech katalogów, lista w prompcie, treść przez `skill.load` | live (14 lis) | nie sprawdzono | nie sprawdzono |
| pamięć i wyszukiwanie | FTS5 po transkryptach, poziomy `lite`/`pro`, backfill starej bazy przy migracji (test 19 lis) | live (19 lis) | nie sprawdzono | nie sprawdzono |
| testy na żywo | `scripts/live_test.py`, 8 scenariuszy, prawdziwy model, pty + pyte | live (14 lis) | nie sprawdzono | nie sprawdzono |

Kolumny „Ostatnia praca" i „Sygnał" są **historycznie nie sprawdzone**: skrypt
pomiarowy (`census.sh`) odmówił — katalog nie był wtedy repozytorium git.
Zmierzone ręcznie daty zapisu plików: `app/src/` 14 lis 03:07,
`docs/STATUS.md` 14 lis 03:09. Od 19 listopada git istnieje, więc ten brak
przestał obowiązywać — aktualne pomiary są w sekcji „2026-11-27" i w
`docs/STATUS.md`.

## Warte wycofania

Nie znaleziono — brak pomiaru (kolumna „Sygnał" nie istnieje bez git).

## Co dalej (stan z 2026-11-19)

- Faza C, web UI — źródło: `docs/STATUS.md` (M1, poz. 1).
- Faza C (web UI) na kontrakcie `docs/contracts/events.md` — źródło: `docs/STATUS.md` (M1, poz. 1).
- Python core (ADR-004, status Proposed) — źródło: `docs/STATUS.md` (M1, poz. 3).
- Repozytorium git — źródło: `docs/STATUS.md` (M1, poz. 4): `app/` ma 984 MB, brak historii zmian.
- Render markdown w `/export` i `/copy` — źródło: raport builda runda 18 (`build-activity.log`, 14 lis 03:09), „następny krok wart zlecenia".

_Starzenie i okablowanie: w tym bloku nie zmierzone (wtedy brak git). Etap
pochodzi z `docs/STATUS.md` z 14 listopada i jest tylko tak świeży, jak data
obok niego. Blok zostaje jako historia._
<!-- open-steps:end -->

## 2026-11-28: gdzie jest prawda

- **Git istnieje** od 19 listopada: `github.com/kamilarndt/ArndtAi`, publiczne;
  historia zmian i `git blame` są dostępne, więc „brak pomiaru bez git" już
  nie obowiązuje.
- **Zmierzony stan kodu:** 307 testów unit + 41 integration, demo 47/47,
  27 plików `app/src/*.rs` (27 349 linii), 6 narzędzi perimetru. Pełna tabela
  LOC jest w `docs/ARCHITECTURE.md` §10.
- **Kierunek:** ADR-006 (Accepted) — Python host + Rust trust core w osobnym
  procesie MCP. Stary binarny rdzeń zostaje domyślny do parytetu; TUI zostaje
  klientem kontraktu eventów. ADR-004 (język) jest oznaczony jako zastąpiony.
- **Zamknięte:** T0 (G39 — `unknown` zamiast fałszywego `DONE`), T4 (G34 —
  Landlock jako granica jądra), T1 (G41 — walidacja schematów MCP), T9
  (dokumenty + `check_docs.py`) i T9b (`cargo fmt` + `clippy`).
- **Praca:** spec `docs/specs/2026-11-27-python-host-trust-core.md`, tickety
  T0–T9, GitHub issues #1–#11; otwarte T2, T3, T5–T8.
- **Prawda o stanie:** `docs/STATUS.md` (co działa), `docs/ARCHITECTURE.md`
  (jak zbudowane), `GATES.md` (dowody). Ten plik jest mapą, nie źródłem liczb.
- **Bramka dokumentów:** `scripts/check_docs.py` w `make verify` odrzuca powrót
  starych fraz i liczb w siedmiu plikach dokumentacji.

## 2026-11-20: dokończenie agenta

Dodane i dowiedzione (G27-G30): `consolidate` (graf pamięci), `ingest` +
`memory.ingest` (second brain), `tick --run` (sesje `worker-*`, lock blokuje),
`improve` (propozycje bez auto-apply). Decyzje: ADR-004 (pluginy poza zakresem),
ADR-005 (CI lokalne). Doszło: eval gate Pass^k z auto-rollbackiem (G31),
rozbiórki HyAtlas-Memory i Character Card V2 (`docs/re/`), demo 47 sprawdzeń.
Bramka: 264 unit + 29 integration (pomiar 2026-11-20; dziś 307 + 41 — patrz
sekcja „2026-11-28”), `make verify` OK.
