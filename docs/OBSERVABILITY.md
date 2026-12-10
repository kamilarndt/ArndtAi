# Obserwowalność zachowań agenta (T29, #34)

Inspektor (`host/ardntai_py/observe.py`, CLI `--observe` /
`--observe-workspace`) czyta, nigdy nie pisze. To rozdział ról: **pętla
zachowuje się, inspektor opowiada, co zaszło** — i jawnie zgłasza
anomalie, zamiast liczyć statystyki.

## 1. Taksonomia obserwacji

Trzy źródła, każde z inną rolą:

- **eventy strumienia** (`--json-events`, kontrakt v3 w
  `docs/contracts/events.md`): `task`, `thought`, `tool_call`,
  `tool_result` (+ `effect_class`), `tool_result_unknown`,
  `tool_result_cached`, `denied`, `gate` (m.in. `JUDGE`,
  `hillclimb_attempt`, `trigger`, `review_*`), `store`/`store_error`,
  `error`, `summary`. Kolejność = przyczynowość `step→gate→efekt`.
- **wpisy transkryptu** (`.agent/transcripts/<id>.jsonl`, T12): ten sam
  zapis co strumień (te same `kindy`, ta sama kolejność, ta sama
  redakcja) plus wpisy bogatsze: `provider_decision`, `provider_error`,
  `tool_denied`, `tool_retry`, `tool_needs_human`, `tool_skipped`,
  `task_start`/`task_end` (= `task`/`summary` ze strumienia).
- **wiersze SQLite** (`.agent/state.db`, źródło prawdy): `sessions`
  (id, zadanie, czas), `steps` (`proposed`/`done`/`abandoned` +
  `result_json`), `tasks` (tury `<id>`, `<id>-2`, …). Sygnały tła to nie
  kroki: `policies.log`, `trigger_inbox.jsonl`, `.agent/review.jsonl`
  czyta się osobno (`--since-checkin`, `--tick`, `--review-list`).

## 2. Metryki

Per sesja (`summarize_session`): liczba decyzji (`provider_decision` +
`thought`), narzędzi (`tool_call`), `DENIED`, `NEEDS_HUMAN`, `SPAM`,
`UNKNOWN` (transport + `effect_may_have_happened`), retry/replay
(`tool_retry`, `tool_result_cached`), tokeny/koszt z `usage`
(`task_end`, suma `provider_decision`), czas trwania (ostatni minus
pierwszy `at`), trigger/hill-climb/review liczniki.
Per workspace (`summarize_workspace`): agregat + lista sesji
(`id`, zadanie, status, kroki, narzędzia, odmowy, tury, kody anomalii).

## 3. Ślady (trace)

Oś czasu to transkrypt w kolejności zapisu: `task_start → store →
RECEIVED → … → tool_call → tool_result → … → STOP_CHECK → task_end`.
Każdy wpis ma `at`, `kind`, `step` i jednolinijkowy skrót. Rekonstrukcja
przyczynowości: ten sam `step` łączy `gate STEP_PROPOSED → SCOPE_CHECK
→ POLICY_CHECK → JUDGE → EXECUTING → tool_call → OBSERVE →
tool_result`; odpowiedź zamyka wołanie (`tool_result[_unknown|cached]`,
`denied`); `hillclimb_attempt` i `review_*` dopinają próby i decyzje.

## 4. Read-only kontra zachowanie

Inspektor: `mode=ro` na SQLite, zwykły odczyt transkryptu, zero `mkdir` /
`INSERT` / pointerów. Dowód: `--observe-workspace` na świeżym workspace
nie zostawia `.agent`; `--observe <nieznane>` to exit 2 bez stanu.
Pętla: jedyny writer (`proposed` przed efektem, `done` po, `abandoned`
po crashu). Inspektor nigdy nie naprawia, nie wznawia, nie czyści —
do tego są `--resume`, `--session` i `--run`.

## 5. Anomalie (first-class)
`summarize_session` zwraca je jawnie; CLI drukuje przed metrykami:

- `missing_stop_check` — transkrypt bez terminalnego `STOP_CHECK`
  (sesja przerwana albo w toku; inspektor nie zgaduje, zgłasza),
- `tool_call_without_response` — `tool_call` kroku bez żadnej odpowiedzi
  (`tool_result[_unknown|cached]`, `denied`) — efekt niepotwierdzony,
- `proposed_without_done` — wiersz `steps` wisi w `proposed`/`abandoned`
  (efekt mógł zajść, wynik nie dotarł),
- `unfinished_turn` — wiele tur w `running` (przerwana wielotura).

`UNKNOWN` to nie `FAILED`, a `NEEDS_HUMAN` to nie `UNKNOWN`: pierwsze
mówi „efekt mógł zajść, nie powtarzaj", drugie „nic nie wykonano,
człowiek wymagany". Macierz w `host/tests/test_behavior_matrix.py`
(46 testów) pokrywa każde zachowanie osobno, na journal/transkrypcie/DB.

## 6. Wersja kontraktu

Raporty JSON (`--observe --json`, `--observe-workspace --json`) niosą
`v: 1` (`host/ardntai_py/observe.py::REPORT_VERSION`); tabele pól w
`host/README.md` (sekcja Obserwowalność). Niekompatybilna zmiana pól
podbija `v` — konsument czyta wersję zamiast zgadywać (jak `v` w
`--since-checkin`). Przerwana paczka (T14, `INTERRUPTED`) nie daje
fałszywego `tool_call_without_response`: wołania, które nigdy nie padły,
nie są „bez odpowiedzi" — pokryte testem na fixturze i na prawdziwym
kształcie crashu w `host/tests/test_observe.py`.
