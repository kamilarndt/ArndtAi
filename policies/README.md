# Polityki proaktywne

Reguły sprawdzane przez `ardntai tick` (bez modelu, bez sieci). Format JSON
(spec 06 mówi `*.yaml`; YAML wymagałby zależności — te same pola).

| pole | znaczenie |
|---|---|
| `name` | nazwa reguły (trafia do notatki i logu) |
| `when` | `session_failed`, `denied`, `idle_hours` |
| `threshold` | dla `denied`: minimalna liczba; dla `idle_hours`: godziny |
| `cooldown_hours` | ten sam wyzwalacz nie powtórzy się w tym oknie |
| `shadow_days` | >0: przez tyle dni reguła tylko loguje (shadow), potem działa |
| `quiet_hours` | `[od, do]` w UTC; w tym oknie reguła tylko loguje „cisza” |
| `max_per_day` | budżet uwagi: limit notatek w 24 h (globalny, bierze najniższy) |
| `action` | treść zadania uruchamianego przez `ardntai tick --run` w sesji `worker-<name>-<ts>` |
| `note` | tekst notatki; wykonanie dopisuje status, odmowy i ciszę |

Efekt: wiersz w `.agent-memory/notes.md` i wpis w `.agent/run` → log
`.agent/policies.log`. Brak pasującej reguły = wpis „brak reguly — porzucone”
(default-deny z `06-PROACTIVITY-AND-SELF-IMPROVEMENT.md`).

## Host Pythona (T13a)

`python3 host/run.py -w <ws> --tick [--run]` czyta ten sam katalog
`policies/*.json`, ale bez modelu i bez notatek: efektem jest log
`.agent/policies.log`, cooldown `.agent/proactive.json` i worker
`.agent/workers/<sesja>.log`. Pola wymagane przez hosta to `name`, `when`
(`session_failed`/`denied`/`idle_hours`), `cooldown_hours` (>= 1), `action`
(niepuste) i `note`; `threshold`, `quiet_hours` (godziny **lokalne**,
`[od, do)`, `od != do`), `profile`, `shadow_days` i `max_per_day` są
opcjonalne. `profile` jest walidowany przed spawnem, `shadow_days` liczy
się od mtime pliku reguły, a `max_per_day` jest globalnym budżetem 24 h
(najniższa wartość). Przykłady leżą w `host/examples/policies/`, poza
aktywnym katalogiem — świeży workspace ich nie ma, więc default-deny nic
nie robi. Walidacja jest fail-closed: zły JSON, nieznane `when`, puste
`action`, zły profil albo `quiet_hours` → exit 2 i zero akcji.
