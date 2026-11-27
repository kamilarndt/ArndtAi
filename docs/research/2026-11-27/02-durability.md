# 02 — Trwałość i semantyka efektów: czy Python obroni gwarancję Rusta

Research, 2026-11-27. Źródła: dokumentacja producentów, kod bibliotek, eksperyment.
Dostęp do URL: 2026-11-27.

## Werdykt

**Gwarancja ArndtAi nie jest własnością Rusta.** Należą do niej: protokół `proposed → efekt →
done` i transakcyjność SQLite. Python ma ten sam SQLite i te same transakcje, więc semantyka
przenosi się 1:1. Potwierdziłem eksperymentem: minimalny odpowiednik protokołu w Pythonie
3.14 / SQLite 3.46.1, zabity `SIGKILL` między efektem a `done`, zostawia wiersz `proposed`,
po wznowieniu przechodzi w `abandoned`, a plik nie dostaje duplikatu.

**Ale obecna semantyka jest niespójna.** `abandoned` znaczy „efekt mógł zajść", a model
dostaje `ok=false -> SKIPPED ... (at-most-once)` (`app/src/agent.rs:660-663`). Mówi
„nie udało się", gdy prawda brzmi „nie wiadomo". Agent przeprosi albo ponowi efekt inną
drogą. At-most-once pasuje tylko do efektów nieidempotentnych; dla zapisu, który i tak
nadpisuje treść, to strata pracy bez zysku.

## Tabela mechanizmów

| Mechanizm | Semantyka efektu | Crash w środku efektu | Koszt operacyjny | Źródło |
|---|---|---|---|---|
| **Temporal** | Activity **at-least-once**; `max_attempts=1` → at-most-once | retry całej funkcji; stan pośredni tylko przez heartbeat details | serwer (Temporal Service) + workery | [1][2][3][4] |
| **DBOS Transact** | workflow zawsze kończy; **step at-least-once, nigdy po `complete`**; **transakcja exactly-once** | step od początku; checkpoint po ciele stepa | biblioteka; domyślnie SQLite, prod = Postgres | [5][6][8][9] |
| **Restate** | invocation „exactly once"; `ctx.run` journalowany i retry'owany | akcja w `ctx.run` może pójść dwa razy — **wnioskowane** | serwer `restate-server` (Rust) | [10][11] |
| **Prefect** | task wznawiany; transakcje = *kompensacja*, nie atomowość | `on_rollback` ręcznie cofa efekt; „EAGER alone does not guarantee that a task body executes only once" | API server + workery | [12][13] |
| **Inngest** | step memoizowany, retry tylko nieudanego | „refund can succeed before Inngest saves the step result and retries the step" | single binary, SQLite/Postgres; Python bez checkpointingu | [14] |
| **LangGraph** | checkpoint per superstep; `sync`/`async`/`exit` | węzeł po checkpointcie wykonuje się ponownie, „including any LLM calls, API requests" | biblioteka + checkpointer | [15] |
| **SQLite WAL** | COMMIT = wpis do WAL, atomowy dla czytelników | proces: bezpieczny; `NORMAL` gubi commit przy utracie zasilania | plik | [16] |
| **Outbox** | wysyłka iff commit; relay **może wysłać dwa razy** | konsument deduplikuje po ID | tabela + relay | [20] |

## Analiza semantyki

| Klasa efektu | Przykład | Powtarzanie | Właściwa semantyka |
|---|---|---|---|
| read-only | `fs.read`, `fs.list` | zawsze bezpieczne | ponawiaj bez pytania |
| idempotentny | `fs.write` z pełną treścią, `os.replace`, PUT | bezpieczne | at-least-once |
| nieidempotentny | `fs.append`, `shell`, `notify.send` | duplikat kosztuje | at-most-once **lub** klucz idempotencji |
| nieodwracalny | shell, płatność | duplikat groźny | write-ahead + reconciliation |

**Gdzie zawodzi at-most-once.** Traci pracę: `fs.write` po crashu nie powstanie, choć mógłby.
Zlewa „nie rozpoczęto" z „zakończono, wynik przepadł" — dla decyzji agenta to różne światy.
Jest terminalne: `abandoned` nie da się odpytać, więc jedyną reconciliation jest nowy krok
(`fs.read`), którego nikt nie każe wykonać. AWS opisuje ten dylemat wprost: brak odpowiedzi
zostawia „it's not clear whether the singleton workload is running", a retry „could result in
multiple workloads"; wyjściem jest token idempotencji zapisany ACID-owo z efektem albo
reconciliation [21]. W ArndtAi gwarancja jest dodatkowo warunkowa: gdy zapis `proposed` padnie,
kod i tak wykonuje efekt, więc po crashu krok nie ma śladu i może pójść drugi raz.

**Gdzie zawodzi at-least-once.** Przy `fs.append`, `shell` i powiadomieniu bez dedupe duplikat
jest gorszy niż brak — dlatego Temporal, DBOS i Inngest każą czynić efekty idempotentnymi,
zamiast udawać, że retry jest darmowy [2][5][14].

**Gdzie zawodzi write-ahead + reconciliation.** Trzeba umieć zapytać o efekt (hash, `stat`,
`GET`), a odpowiedź bywa niejednoznaczna. Koszt: dodatkowy krok i logika per narzędzie.

## Wzorce Python — co działa, co zaskakuje

- **`sqlite3` + WAL**: kolejność ma znaczenie. `autocommit=False` otwiera transakcję już
  w `connect()`, więc `PRAGMA journal_mode=WAL` kończy się `OperationalError: cannot change
  into wal mode from within a transaction` — trafiłem to w eksperymencie. Pragmy ustawia się
  w autocommit, potem włącza tryb transakcyjny [17]. W Rust `pragma_update` tego problemu nie ma.
- **`synchronous`**: `NORMAL` w WAL nie synchronizuje commita — „might rollback following a
  power failure" [16]. `store.rs:99-101` używa WAL+NORMAL, więc testy `SIGKILL` dowodzą
  trwałości **procesu**, nie maszyny. To samo ograniczenie będzie w Pythonie; chcesz więcej — `FULL`.
- **`os.replace`** jest atomowy na POSIX [18]. Poprawny wzorzec: plik tymczasowy w tym samym
  katalogu, `flush` + `os.fsync`, `os.replace`, `fsync` katalogu.
- **Buforowanie**: `open(..., "a")` jest buforowane; `SIGKILL` gubi bufor, więc efekt bywa
  częściowy. `os.fsync` wymaga wcześniejszego `flush` [18]. W Rust `File::write` idzie prosto
  do `write(2)` — to realna różnica.
- **`O_NOFOLLOW` / `flock`**: `os.open` przyjmuje flagi, `fcntl.flock` jest doradczy i znika
  z procesem [19]. `flock` blokuje równoległość, nie crash — nie zastępuje bramki w bazie.
- **Klucze idempotencji i 2PC aplikacyjne**: wzorzec DBOS jest najlepszy do skopiowania — wynik
  transakcji w **tej samej transakcji** co dane, w tabeli `datasource_outputs`, a system DB
  tylko to potwierdza [7].
- **Czego Python nie ma**: kompilatora wymuszającego wyczerpujący `match` po stanie (w ArndtAi
  status to i tak `TEXT`, więc przewaga Rusta jest dziś teoretyczna); sygnały obsługuje tylko
  wątek główny i tylko między bajtkodami; wyjątki przerywają kod w dowolnym miejscu. GIL nie
  dotyczy crash-safety — tylko współbieżności, której tu nie ma (single-writer).

## Rekomendacja dla ArndtAi

1. **Nie przenosić bramki przez granicę procesu.** Dziś przy MCP perimetr zapisuje `proposed`
   i `done` na tym samym `state.db` (`app/src/mcp.rs:194-208`), więc okno między efektem
   a `done` to jeden lokalny `UPDATE`. Gdy Python-core zacznie wołać perimetr, `done` wróci
   przez IPC i okno się poszerzy. Zostaw zapis kroku tam, gdzie dzieje się efekt.
2. **Trzy wyniki, nie dwa**: `done`, `failed`, `unknown`. `unknown` musi trafić do modelu jako
   `ok=unknown` z instrukcją „sprawdź efekt przed ponowieniem", nie jako `ok=false`.
3. **`effect_class` w kontrakcie narzędzia** (`read` / `idempotent` / `non_idempotent`)
   i polityka: read → ponów; idempotent → at-least-once; non_idempotent → at-most-once
   + `unknown`; sieciowe → at-least-once + klucz idempotencji w outboxie.
4. **Nie adoptować DBOS bez decyzji o semantyce.** DBOS 3.7.0 (2026-11-24, MIT) domyślnie
   używa SQLite i spełnia „lokalnie, bez serwera" [8][22], ale jego stepy są **at-least-once**,
   a SQLite producent reklamuje jako dev/edge („for production use, we recommend Postgres") [8].
   To zmiana gwarancji, nie drop-in.
5. **Pilnować wersji SQLite.** Bug WAL-reset dotyczy 3.7.0–3.51.2, naprawiony w 3.51.3; wymaga
   dwóch połączeń piszących/checkpointujących [16]. Lokalny `sqlite3` to biblioteka systemowa
   (tu 3.46.1), więc migracja może cofnąć wersję względem `rusqlite` z `bundled`.

## Testy do przeniesienia

| Test | Co dowodzi |
|---|---|
| `killing_the_process_while_the_model_thinks...` (`cli.rs:1031`) | `done` + wynik przeżywa SIGKILL; wznowienie bierze `cached` |
| `killing_the_process_inside_the_tool...` (`cli.rs:1165`) | `proposed` w środku efektu → `abandoned`, zero powtórzenia |
| `mcp_resume_replays_a_done_step...` (`cli.rs:1109`) | ta sama bramka po stronie perimetru |
| crash **po** efekcie, **przed** `done` (mój eksperyment) | efekt zaszedł, wiersz `proposed`; wymusza jawne `unknown` |
| ten sam `step_id`, inne argumenty → `DENIED` (`mcp.rs:164-174`) | brak cichego drugiego efektu |
| `notify.send`: `done` + outbox w jednej transakcji (`store.rs:455-487`) | brak powiadomienia bez śladu i śladu bez powiadomienia |
| dwa kolejne wznowienia | idempotencja recovery |
| `proposed` nie zapisał się, efekt i tak poszedł | **dzisiejsza luka**: decyzja, nie wzorzec |

## Czego nie zweryfikowano

- Trwałości przy **utracie zasilania**: `SIGKILL` jej nie obejmuje, a `NORMAL` jej nie daje.
- Czy Restate gubi/duplikuje efekt `ctx.run` — wniosek z modelu journalu, nie zdanie producenta.
- Zachowania Prefecta przy crashu w środku taska — tylko dokumentacja transakcji.
- DBOS + SQLite w produkcji: producent nie rekomenduje, brak publicznych case studies.
- Czy `langgraph-checkpoint-sqlite` ma ostrzeżenie „not for production" — nie znalazłem.

## Źródła

[1] Temporal, *Activity Execution* — https://docs.temporal.io/activity-execution
[2] Temporal, *Python: Make Activities idempotent* — https://docs.temporal.io/develop/python/best-practices/error-handling
[3] Temporal, *Standalone Activity* — https://docs.temporal.io/standalone-activity
[4] Temporal, *Local Activity* — https://docs.temporal.io/local-activity
[5] DBOS, *Workflows* — https://docs.dbos.dev/python/tutorials/workflow-tutorial
[6] DBOS, *Steps* — https://docs.dbos.dev/python/tutorials/step-tutorial
[7] DBOS, *Transactions & Datasources* — https://docs.dbos.dev/python/tutorials/transaction-tutorial
[8] DBOS, *Add DBOS To Your App* — https://docs.dbos.dev/python/integrating-dbos
[9] DBOS, `_sys_db_sqlite.py` — https://github.com/dbos-inc/dbos-transact-py/blob/main/dbos/_sys_db_sqlite.py
[10] Restate, *Key Concepts* — https://docs.restate.dev/foundations/key-concepts
[11] Restate, *Durable Steps (Python)* — https://docs.restate.dev/develop/python/durable-steps
[12] Prefect, *Transactional workflows* — https://docs.prefect.io/v3/advanced/transactions
[13] Prefect, *Scale self-hosted* — https://docs.prefect.io/v3/advanced/self-hosted
[14] Inngest, *Durable workflows* — https://www.inngest.com/docs/learn/how-functions-are-executed
[15] LangGraph, *Checkpointers* — https://docs.langchain.com/oss/python/langgraph/checkpointers
[16] SQLite, *Write-Ahead Logging* — https://sqlite.org/wal.html
[17] Python, *sqlite3: Transaction control* — https://docs.python.org/3/library/sqlite3.html#transaction-control
[18] Python, `os.replace`, `os.fsync` — https://docs.python.org/3/library/os.html
[19] Python, `fcntl.flock` — https://docs.python.org/3/library/fcntl.html
[20] microservices.io, *Transactional outbox* — https://microservices.io/patterns/data/transactional-outbox.html
[21] AWS Builders' Library, *Making retries safe with idempotent APIs* — https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/
[22] PyPI JSON: `dbos` 3.7.0 (2026-11-24), `langgraph-checkpoint-sqlite` 3.1.3, `restate-sdk` 1.5.5, `temporalio` 1.37.0, `inngest` 0.5.20
[23] ArndtAi: `app/src/store.rs:96-101,337-487`, `app/src/agent.rs:582-666`, `app/src/mcp.rs:154-211`, `app/tests/cli.rs:1031-1239`

## Streszczenie — 10 zdań

1. Gwarancja at-most-once w ArndtAi wynika z protokołu `proposed → efekt → done` i transakcyjności SQLite, nie z Rusta.
2. Python 3.14 + `sqlite3` odtwarza ją w kilkudziesięciu liniach; `SIGKILL` po efekcie zostawia `proposed`, a wznowienie nie dubluje pliku.
3. Temporal, DBOS, Restate, Inngest i LangGraph traktują efekt jako at-least-once, a „exactly-once" uzyskują przez idempotencję lub journal.
4. DBOS to jedyna dojrzała biblioteka Python z durable execution na SQLite bez serwera, ale daje at-least-once.
5. Restate, Temporal i Prefect wymagają procesu serwera; Inngest to single binary, więc też nie „bez serwera".
6. Prefectowe transakcje to kompensacja, nie atomowość — EAGER nie gwarantuje jednokrotnego wykonania ciała taska.
7. LangGraph checkpointuje stan grafu, nie efekt: po crashu węzeł wykonuje się ponownie, z wywołaniami LLM i API.
8. Obecny `abandoned` melduje modelowi `ok=false`, czyli kłamie o stanie „nie wiadomo" — to najpoważniejszy błąd do naprawy.
9. Poprawny model to trzy wyniki (`done`/`failed`/`unknown`), `effect_class` per narzędzie i klucz idempotencji dla efektów sieciowych.
10. Migracja rdzenia na Pythona jest semantycznie bezpieczna, o ile bramka zostaje tam, gdzie dzieje się efekt, a `NORMAL` nie jest sprzedawane jako trwałość na utratę zasilania.
