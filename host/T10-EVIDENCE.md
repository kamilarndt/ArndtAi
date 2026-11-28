# T10 — dowód live: provider OpenAI-compatible i realna pętla

Data: 2026-11-28. Worktree: `ArndtAi-t10`, branch `t10-provider`.
Model: `deepseek-v4.1-flash`, base URL
`https://opencode.ai/inference/go/openai/v1`.

## Przebieg

```sh
env -u ARNDTAI_API_KEY python3 host/run.py \
  -w /tmp/opencode/ardntai-t10-live \
  --provider openai --max-steps 3 \
  "write a.txt :: alfa; read a.txt"
```

Klucz pochodził z domyślnego pliku auth OpenCode (`opencode-go`), nie z ENV;
nie był drukowany ani przekazywany do argv.

Wynik: `exit=0`, `DONE session=s-cb3b62aa672afd97 kroki=2`, plik
`/tmp/opencode/ardntai-t10-live/a.txt` zawiera `alfa` (4 bajty).

## Co zrobił model

Provider zwrócił **natywne `tool_calls`** (fallback JSON nie był potrzebny):

1. `fs.write {"path": "a.txt", "content": "alfa"}` → `ok=True bytes=4 effect=idempotent`
2. `fs.read {"path": "a.txt"}` → `ok=True bytes=4 effect=read`
3. finish (brak `tool_calls`): „Zapisane i odczytane… Potwierdzone przez odczyt”.

Każdy krok ma w `.agent/state.db` wiersz `proposed` → `done`; perimetr 0.3+
działał z `--stateless`.

## Usage i koszt

Suma z trzech odpowiedzi (`task_end.usage`): `prompt_tokens=6581`,
`completion_tokens=197`, `total_tokens=6778`, `cost=0` (Go allowance).
`list_cost` z odpowiedzi to ~0.00049 USD łącznie; trzy żądania HTTP, zero
retry. Cache: 2176 tokenów promptu w trzecim żądaniu.

## Bezpieczeństwo klucza

Sprawdzone po przebiegu (bez drukowania wartości): klucz **nie występuje**
w stdout, stderr ani transkrypcie. Test
`test_openai_mode_writes_file_and_never_logs_key` robi to samo na mocku HTTP,
a `test_key_is_removed_from_child_environment` pilnuje, że
`ARNDTAI_API_KEY` nie trafia do env perimetru.

Transkrypt: `host/T10-LIVE-TRANSCRIPT.jsonl` (zdarzenia `task_start`,
`provider_decision`, `tool_call`, `tool_result`, `task_end`; brak klucza).

## Wymagania żądania odkryte w live

opencode.ai odrzuca domyślny UA Pythona (Cloudflare `error 1010`) i wymaga
nagłówka `x-opencode-session` (bez niego 400 `MissingSessionID`). Provider
wysyła `User-Agent: ardntai/1.0` oraz stabilny `x-opencode-session` na przebieg
sesji; inne serwery OpenAI-compatible ignorują ten nagłówek.

## Czego nie zweryfikowano

- innego providera niż OpenCode Go (testy mockują format OpenAI),
- streamingu i obrazów (poza zakresem T10),
- zachowania przy wyczerpaniu allowance (tu `cost=0`, `allowance` pokryła
  `list_cost`),
- live fallbacku JSON w treści (model miał natywne `tool_calls`; fallback
  pokrywają testy mock HTTP).

## Smoke po review (2026-11-28)

Po poprawkach review wykonano opcjonalny test `host/tests/test_live.py`:

```sh
env -u ARNDTAI_API_KEY ARNDTAI_LIVE=1 \
  python3 -m unittest discover -s tests -p 'test_live.py' -v
```

Wynik: `Ran 1 test … OK` — **jedno** żądanie do `deepseek-v4.1-flash`,
niepusta odpowiedź; bez flagi test jest pomijany, bez klucza również.
Pełnego zadania nie powtarzano.
