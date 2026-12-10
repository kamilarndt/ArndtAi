# Kontrakt eventów — v3 (2026-11-28)

Zmiana v2 → v3 (przyrostowa, T3/ADR-006):

- `tool_call` i `tool_result` niosą nowe pole `effect_class`
  (`read` / `idempotent` / `non_idempotent` / `irreversible`),
- nowy typ `tool_result_unknown` — efekt mógł zajść, wyniku nie ma,
- status kroku w `steps` może być `unknown` (obok `proposed`/`done`/`abandoned`),
- `status` w `summary` może być `UNKNOWN`.

Konsument v2 czyta v3 bez błędu: nieznane pole w `data` ignoruje, a nieznany
`kind` pomija. Traci tylko rozróżnienie „efekt mógł zajść” i klasę efektu.
Znaczenie istniejących pól i typów się nie zmienia. Zmiana v1 → v2 (2026-11-19):
dodany typ `gate` (przejścia bramek w transkrypcie, wymóg
`05-LOOP-AND-GATES.md`). Reszta bez zmian; konsument v1 czyta v2 bez błędu
(nieznany `kind` pomija), ale traci telemetrię bramek.

Źródło prawdy: `app/src/context.rs` (`Session::event`) i `app/src/agent.rs`.
Każdy event to jedna linia JSONL w `.agent/sessions/<session_id>.jsonl`:

```json
{"at": 1794534331, "kind": "tool_call", "data": {"step": 1, "tool": "fs.write", "args": {"path": "a.txt", "content": "x"}, "effect_class": "idempotent"}}
```

- `at` — uniksowy czas w sekundach (u64),
- `kind` — jeden z typów poniżej,
- `data` — obiekt; pola wymagane są wyszczególnione.

Konsument (frontend Fazy C) czyta wyłącznie ten format. Dodanie typu = nowa
wersja tego pliku, nie cicha zmiana.

## Typy eventów

| `kind` | Kiedy | `data` |
|---|---|---|
| `task` | start sesji | `text` — zadanie |
| `thought` | model zwrócił decyzję | `step`, `thought` |
| `tool_call` | przed wykonaniem narzędzia | `step`, `tool`, `args`, `effect_class` (v3) |
| `tool_result` | po wykonaniu | `step`, `tool`, `ok`, `code`, `bytes`, `output`, `effect_class` (v3) |
| `tool_result_unknown` | efekt mógł zajść, wyniku nie ma (v3) | `step`, `tool`, `effect_class`, `reason`, `message`, opcjonalnie `code` |
| `tool_result_cached` | krok `done` odczytany z SQLite (wznowienie) | `step`, `tool`, `result` |
| `denied` | bramka allowlisty/budżetu odrzuciła akcję | `step`, `tool`, `reason`, `drift` |
| `store` | stan magazynu na starcie | `path`, `journal_mode`, `busy_timeout` |
| `store_error` | błąd SQLite (nie zabija pętli) | `stage`, `message` |
| `error` | zakończenie z błędem | `message` |
| `repair` | jedna próba naprawy odpowiedzi modelu | `step`, `detail` |
| `gate` | przejście etapu pętli (v2) | `stage`, `detail` |
| `summary` | zawsze na końcu | `status`, `steps`, `tool_calls`, `denied`, `drift`, `reason` |

`reason` w `tool_result_unknown` (v3): `crash_before_result` (krok `proposed`
po crashu) albo `effect_may_have_happened` (błąd transportu/`IO_ERROR` po
wywołaniu). `message` mówi modelowi wprost: „unknown — nie powtarzaj”.

`tool_result_skipped` (v2) nie jest już emitowany od v3: krok po crashu
dostaje `tool_result_unknown` (albo jest ponawiany, gdy klasa na to pozwala).
Stare transkrypty nadal mogą go zawierać — to zapis historyczny, nie aktywny
kontrakt; konsument może go pominąć albo pokazać jako historię.

## Trwały transkrypt hosta (T12, bez zmiany wersji)

Python host pisze własny transkrypt sesji do
`.agent/transcripts/<session_id>.jsonl`. To **ten sam** zapis co strumień
`--json-events`, a nie drugi strumień: te same `kind`, ta sama kolejność
etapów i ta sama redakcja (`provider.redact_obj`) — klucz providera nie może
trafić do pliku nawet wtedy, gdy model wstawi go do `thought`, `args` albo
`output`. Zapis działa również bez `--json-events`.

| w transkrypcie | odpowiednik w strumieniu |
|---|---|
| `task_start` (`task`) | `task` |
| `store`, `gate`, `thought`, `tool_call`, `tool_result`, `denied`, `tool_result_unknown`, `store_error`, `error` | ten sam `kind` i te same pola `data` |
| `task_end` (`status`, `reason`, `usage`) | `summary` (`status`, `reason`, …) |

`task` i `summary` nie są dublowane w transkrypcie: mają tam własne
`task_start`/`task_end`. Kolejność bramek jest kolejnością wykonania:
`RECEIVED` → `PLANNING` → `STEP_PROPOSED` → `SCOPE_CHECK` → `POLICY_CHECK` →
`JUDGE` (od T22) → `EXECUTING` → `OBSERVE` → `STOP_CHECK`, a `STOP_CHECK` poprzedza `task_end`
(także na ścieżce 401: `error` → `STOP_CHECK` → `task_end`).
Host dopisuje też wpisy bogatsze od strumienia (`provider_decision`,
`provider_error`, `tool_denied`, `tool_retry`, `tool_result_cached`) — to
audyt, nie nowe typy kontraktu; konsument strumienia ich nie zobaczy.
Transkrypt jest eksportem: źródłem prawdy pozostaje SQLite `.agent/state.db`.

Dwa jawne wyjątki od „każdy event trafia do pliku”:

1. **Nowe zadanie / recovery bez transkryptu sesji.** `recover_interrupted`
   biegnie przed utworzeniem sesji nowego zadania. Sink jest wiązany **przed**
   recovery tylko dla `--resume` z istniejącym transkryptem. Nowe zadanie
   (także jawne `session_id`) wiąże transkrypt dopiero po `task_start`, więc
   plik zaczyna się od `task_start`, ma dokładnie jeden `store` i dopiero
   potem bramki; `store_error` z recovery dla nowego zadania zostaje tylko
   w strumieniu (nie ma jeszcze pliku, do którego miałby należeć).
2. **`--resume` bez transkryptu.** Raport `--resume` dopisuje `task_end`
   (status i powód) do transkryptu wskazanej sesji tylko wtedy, gdy plik już
   istnieje. Brak pliku nie jest błędem: `--resume` nie tworzy nowego
   transkryptu, a raport (`store`, `task`, `STOP_CHECK`) idzie tylko
   strumieniem.


## Klasy efektu (v3, ADR-006)

`effect_class` to jedno pole na narzędzie, wspólne dla pętli, eventów i
przyszłego hosta. Mapowanie (`app/src/tools.rs::effect_class`):

| narzędzie | `effect_class` | ponowienie po błędzie |
|---|---|---|
| `fs.read` | `read` | wolno — brak efektu ubocznego |
| `fs.list` | `read` | wolno — tylko odczyt katalogu |
| `skill.load` | `read` | wolno — tylko odczyt `SKILL.md` |
| `fs.write` | `idempotent` | pełna treść + atomowy `rename`; powtórka daje ten sam stan |
| `fs.append` | `non_idempotent` | nie — powtórka dopisuje tekst drugi raz |
| `memory.ingest` | `idempotent` | notatka jest nadpisywana, wpis w `index.md` dedupowany |
| `notify.send` | `non_idempotent` | nie — powtórka wysyła powiadomienie drugi raz |
| nazwa spoza listy | `irreversible` | nie — bezpieczna klasa domyślna |

`unknown` znaczy „efekt mógł zajść”, a nie „nie udało się”. Dlatego krok klasy
innej niż `read`, po którym przyszedł błąd transportu albo `IO_ERROR`, kończy
się `unknown` i nie jest powtarzany; dla `read` ten sam błąd to zwykły
`failed`, a kolejna próba jest dozwolona.

Niepewność bywa też **przed** efektem: `Rpc`, `Transport` i `InvalidJson`
oznaczają, że nie wiemy, czy serwer zdążył wykonać narzędzie. Dla klasy innej
niż `read` taki krok również dostaje `unknown` — świadomie akceptujemy koszt
„nie powtarzamy czegoś, co może się nie stać” zamiast ryzyka duplikatu.
Jawne odmowy (`DENIED`, `SCHEMA_ERROR`, `NOT_FOUND`) to `failed` bez efektu.

Wyjątek `cfg.mcp` (stary rdzeń przez perimetr, TUI): kroki `steps` pisze
serwer MCP, a rdzeń nie zapisuje `unknown` do cudzych wierszy. Raport zadania
i eventy (`tool_result_unknown`, `summary.status = UNKNOWN`) mówią prawdę, ale
wiersz kroku zostaje po stronie serwera — to osobny ticket (docelowo
`--stateless` i jeden writer).

`stage` w `gate`: `RECEIVED`, `PLANNING`, `STEP_PROPOSED`, `SCOPE_CHECK`,
`POLICY_CHECK`, `EXECUTING`, `OBSERVE`, `STOP_CHECK` — oraz `JUDGE` (T22,
host: klasyfikacja przed efektem, między `POLICY_CHECK` a `EXECUTING`;
`detail` niesie klasę, pewność i próg, np.
`real fs.write conf=0.90 thr=0.80 …`). Kolejność w pliku jest
kolejnością wykonania; TUI tych eventów nie rysuje (telemetria), web UI rysuje.
Konsument toleruje nieznane `stage` tak jak nieznane `kind` (kontrakt
przyrostowy, bez zmiany wersji).

`status` w `summary`: `DONE`, `UNKNOWN` (v3), `FAILED_BUDGET`,
`FAILED_STALLED`, `FAILED_ERROR`, `FAILED_STEPS` — oraz `NEEDS_HUMAN`
(T22, host: eskalacja bramki judge; `host_status` niesie surowy status
hosta tak samo jak przy innych statusach). Exit 3 przy `NEEDS_HUMAN`
znaczy „nie wykonano, człowiek wymagany” (zero efektu, gwarancja judge —
krok nie powstał, nawet `proposed` nie ma); to nie `UNKNOWN` po crashu
(„efekt mógł zajść”). Konsument toleruje nieznane `status` w `summary`
tak jak nieznane `kind` i nieznane `stage` (kontrakt przyrostowy, bez
zmiany wersji).

## Stan trwały (SQLite `.agent/state.db`)

Eventy to log; stan odtwarzalny jest w tabelach. Kontrakt między nimi:

| tabela | kolumny | rola |
|---|---|---|
| `sessions` | `id`, `task`, `started_at` | jedna sesja = jeden plik JSONL |
| `steps` | `session_id`, `step_id`, `tool`, `args_json`, `status`, `result_json` | `status` ∈ `proposed`/`done`/`abandoned`/`unknown` (v3); klucz `(session_id, step_id)` |
| `outbox` | `session_id`, `step_id`, `payload`, `created_at` | unikalny per krok (`outbox_step_once`) |

Reguły:

1. `proposed` przed efektem ubocznym, `done` + `result_json` po nim — jedna transakcja z outboxem, gdy narzędziem jest `notify.send`.
2. Wznowienie: `done` → wynik z `result_json`, zero wykonania. `proposed`/`abandoned` + klasa `read`/`idempotent` → krok wolno wykonać ponownie (at-least-once; `abandoned` wraca przez `reopen` do `proposed`). `proposed`/`abandoned` + klasa `non_idempotent`/`irreversible` → `unknown`, zero wykonania (at-most-once, reguła 4).
3. `complete` przyjmuje wyłącznie krok `proposed`; nie wskrzesza `abandoned`/`unknown` i nie nadpisuje zapisanego wyniku.
4. `unknown` (v3) powstaje wyłącznie z `proposed` i znaczy „efekt mógł zajść”: krok nie jest powtarzany, a zadanie kończy się `UNKNOWN`. Klasę bierze się z **zapisanego wiersza** (`row.tool`), nie z bieżącej propozycji modelu — nawet gdy model pod tym samym `step_id` proponuje inne narzędzie.
5. Jeden proces pisze (`PRAGMA journal_mode=WAL`, `busy_timeout=5000`); serwer MCP czyta i dopisuje własne kroki, ale nigdy nie dotyka cudzych wierszy.
6. Perimetr z `--stateless` (T3, ADR-006) nie czyta i nie pisze tej bazy: waliduje kopertę i schematy, wykonuje narzędzia, zostawia `sessions`/`steps` jedynemu writerowi (hostowi). Domyślnie flaga jest wyłączona — stary rdzeń bez zmian.

## Zdarzenie `repair` (od 2026-11-14)

Gdy odpowiedź modelu nie jest poprawnym JSON-em, agent wysyła **jedno** dodatkowe
żądanie („zwróć wyłącznie poprawny JSON") i zapisuje to w transkrypcie:

```json
{"at": 1794616000, "kind": "repair", "data": {"step": 3, "detail": "próba 1/2: brak konca JSON-a; ogon: \"...\""}}
```

- `step` — numer kroku, którego dotyczy naprawa,
- `detail` — numer próby i ogon surowej odpowiedzi (diagnostyka, nie treść użytkownika).
- Maksymalnie **jedna** naprawa na krok. Druga nieudana odpowiedź kończy się
  `FAILED_ERROR`, a `detail` zawiera ogon odpowiedzi z drugiej próby.

Konsumenci (web UI, inspektor) mogą ignorować to zdarzenie; nie zmienia ono
kolejności pozostałych eventów.

## Tabele M1 (od 2026-11-14)

Dokument `09-INSTRUKCJA-DOKONCZENIA.md:40-42` wymagał `tasks`, `sessions`,
`transcripts`, `outbox`. Stan po rundzie M1 (2026-11-14):

| tabela | kolumny | rola |
|---|---|---|
| `tasks` | `id`, `session_id`, `text`, `status`, `created_at` | zadanie jako wiersz; `id` = `session_id` tury, która je zaczęła |
| `transcripts` | `id`, `session_id`, `step`, `kind`, `payload`, `at` | przeszukiwalna kopia eventów JSONL (JSONL pozostaje eksportem) |
| `transcripts_fts` | FTS5 po `payload` | indeks wyszukiwania, synchronizowany triggerami |
| `turns` | — | rozróżnienie tura skończona / przerwana (od rundy 10) |

Zasady:

1. **JSONL jest kontraktem, SQLite jest indeksem.** Kolejność zapisu: event do
   JSONL, potem wiersz w `transcripts`; brak wiersza nie unieważnia transkryptu.
2. **FTS obejmuje eventy od wdrożenia M1.** Stara historia nie jest przepisana —
   uzupełnienie (backfill) to osobna decyzja, nie wymóg kontraktu.
3. **Puste zapytanie FTS zwraca pustą listę**, nie błąd (składnia `MATCH ''` jest
   niepoprawna w SQLite, więc funkcja odsiewa je przed wykonaniem).
4. Poziom pamięci `pro` dokłada do kontekstu do 8 trafień z poprzednich sesji.
