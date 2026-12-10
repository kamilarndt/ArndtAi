# Host w Pythonie — walking skeleton (T2), profile (T7), pamięć (T5), persona (T6), provider (T10)

Minimalny, ale prawdziwy host: **pętla + bramki + stan** w Pythonie (stdlib),
narzędzia i sandbox w istniejącym trust core (Rust, `ardntai mcp`, stdio
JSON-RPC). Jedno zadanie przechodzi end-to-end przez granicę MCP:

```sh
python3 host/run.py -w /tmp/ws "write a.txt :: alfa; read a.txt"
```

Wyjście (skrót):

```
SESSION s-4b89f35632fe1f81
GATE allowlist: 7 narzedzi z tools/list
STEP 1 fs.write proposed
GATE EXECUTING fs.write
STEP 1 fs.write ok=True bytes=4 effect=idempotent
STEP 2 fs.read proposed
GATE EXECUTING fs.read
STEP 2 fs.read ok=True bytes=4 effect=read
DONE session=s-4b89f35632fe1f81 kroki=2
```

`DONE` znaczy: każdy krok ma w `.agent/state.db` wiersz `done` z wynikiem,
a plik istnieje. To nie jest makieta — efekt zapisuje perimetr Rusta przez
Landlock, a host tylko go woła i pilnuje stanu.

## Wymagania i uruchomienie

- Python ≥ 3.11, **tylko stdlib** (bez pip, bez venv).
- **Perimetr 0.3+ (T3)**: host spawnuje `ardntai mcp --stateless` i wymaga
  binarki, która zna tę flagę. Starszy perimetr 0.1/0.2 odrzuca argument;
  start kończy się wtedy czytelnym `McpTransport` („host wymaga perimetru
  0.3+”), a nie cichym błędem.
- Zbudowany trust core w tym worktree:

```sh
cd app && cargo build          # app/target/debug/ardntai
cd .. && python3 host/run.py -w /tmp/ws "write a.txt :: alfa; read a.txt"
```

Binarkę można wskazać inaczej: `--bin <ścieżka>` albo `ARNDTAI_BIN=<ścieżka>`
(kolejność: `--bin` → `ARNDTAI_BIN` → `app/target/debug/ardntai`).

Opcje: `--workspace/-w`, `--provider mock|openai` (domyślnie `mock`),
`--max-steps` (budżet, domyślnie 8), `--resume`, `--plan-json` (jawny plan,
używany przez testy i bench; tylko z `mock`), `--json`, `--quiet`,
`--profile <nazwa>`, `--profile-file <ścieżka>`, `--persona <nazwa|ścieżka>`,
`--persona-file <ścieżka>`, `--persona-budget <tokeny>`,
`--show-context`, `--init <szablon>` / `--init --list` (szablony startowe,
T19), `--memory-budget <tokeny>`, `--criterion <spec>` (można powtórzyć; T23),
`--max-attempts <N>` (domyślnie 3; tylko z `--criterion`).
`--persona-file <ścieżka>`, `--persona-budget <tokeny>`, `--show-context`,
`--memory-budget <tokeny>`, `--criterion <spec>` (można powtórzyć; T23),
`--max-attempts <N>` (domyślnie 3; tylko z `--criterion`),
`--consolidate [--keep N] [--dry-run]` (T28; domyślnie `N=50`).

Kody wyjścia: `0` DONE, `3` UNKNOWN, `4` FAILED / FAILED_STORE /
FAILED_BUDGET, `2` błąd użycia, planu, profilu, persony, pamięci albo
providera (brak klucza, 401/403; żaden efekt nie powstał).

## Provider OpenAI-compatible (T10)

`--provider openai` zamienia deterministyczny plan na prawdziwą pętlę decyzji:
model dostaje personę, pamięć, profil i listę narzędzi z `tools/list`, wybiera
**1–8 `tool_calls` w jednej odpowiedzi**, a host wykonuje je sekwencyjnie przez
MCP (te same bramki i stan co `mock`): każde wywołanie to osobny krok w
`.agent/state.db` (`proposed` → `done`/`unknown`), a wyniki wracają do modelu
jako osobne `role: tool` z tym samym `tool_call_id`, w kolejności. Pętla kończy
`DONE`, gdy model odpowie bez `tool_calls` (finish) albo tekstem z JSON-em
`{"thought","tool","args"}` z `tool: "finish"`. Każde wywołanie musi mieć
niepuste i unikalne `id`; duplikat albo brak `id` to `FAILED` przed efektem.
`--max-steps` ogranicza liczbę **kroków** (wywołań), nie decyzji; paczka
większa niż pozostały budżet nie wykonuje się częściowo. Paczka, która
**wyczerpuje** budżet, dostaje jeszcze jedną turę providera **bez prawa do
narzędzi**: finish kończy `DONE`, a prośba o narzędzia to `FAILED_BUDGET`
przed jakimkolwiek efektem.

Konfiguracja (klucz **nigdy** w argv):

| zmienna | domyślnie |
|---|---|
| `ARNDTAI_API_KEY` | — (pierwszeństwo) |
| `ARNDTAI_AUTH_FILE` | `~/.local/share/opencode/auth.json` → `["opencode-go"]["key"]` |
| `ARNDTAI_BASE_URL` | `https://opencode.ai/inference/go/openai/v1` |
| `ARNDTAI_MODEL` | `deepseek-v4.1-flash` |

HTTP idzie przez `urllib.request` (stdlib), timeout 120 s, nagłówek
`Authorization: Bearer <klucz>`. OpenCode Go wymaga dodatkowo
`User-Agent: ardntai/1.0` (Cloudflare blokuje domyślny UA Pythona) i
`x-opencode-session` (routing; bez niego 400 `MissingSessionID`). Narzędzia
z `tools/list` są konwertowane do
`{type:"function",function:{name,description,parameters}}`. Provider bez
natywnych `tool_calls` może zwrócić decyzję tylko jako **całą** treść będącą
JSON-em obiektu albo blok ```` ```json ```` na początku/końcu; JSON decyzji
w środku prozy jest traktowany jak zwykły tekst (finish, zero efektu). Więcej
niż 8 `tool_calls` w odpowiedzi to `ProviderError` i `FAILED` **przed**
pierwszym efektem — nadmiarowa paczka nie wykonuje się częściowo. Jeśli
którykolwiek krok da `unknown` albo błąd, kolejne wywołania z tej samej
decyzji nie są wykonywane (at-most-once per krok).

Błędy: 401/403 **przed pierwszym efektem** → `FAILED provider` i exit 2.
401/403 po wykonanym kroku → `FAILED` (exit 4), bo efekt już zaszedł i exit 2
kłamałby „zero efektu”. Timeout, sieć, HTTP 5xx, zły/pusty JSON odpowiedzi
albo złe `arguments` → `FAILED` (exit 4), bez powtórki efektu. Historia rozmowy niesie `assistant.tool_calls` i `role: tool`
(observation); fallback JSON używa `assistant` + `user [OBSERVATION]`.
Odtworzona historia po crashu w środku paczki domyka brakujące odpowiedzi
syntetycznym `{"ok": false, "code": "INTERRUPTED"}`, więc każde
`tool_call_id` ma `role: tool` i model nie dostaje błędu 400.

Bezpieczeństwo: klucz nie trafia do argv ani do env dziecka — `mcp.child_env()`
usuwa `ARNDTAI_API_KEY` przed spawnem perimetru, a `provider.redact()` czyści
komunikaty błędów, myśl, `tool`, `args`, wynik i `finish`/`reason` przed
stdout i transkryptem. Plik auth musi być regularny i ≤ 1 MB; uprawnienia
szersze niż `0600` dają `RuntimeWarning`. `ARNDTAI_BASE_URL` po `http://`
działa tylko dla localhost (`127.0.0.1`, `localhost`, `::1`), zdalny host
wymaga `https://`. Transkrypt zawiera decyzje i `usage`, nigdy klucz.
Test `test_openai_mode_writes_file_and_never_logs_key` sprawdza to na
stdout/stderr/transkrypcie.

Koszt: jedno żądanie HTTP na decyzję (plus ewentualny finish), a decyzja może
nieść do 8 kroków, więc `--max-steps` jest także limitem kosztu. `usage` z
odpowiedzi jest sumowane w
`Outcome.usage` i zapisywane w transkrypcie (`task_end`); `--json` pokazuje je
w raporcie. Retry nie istnieje: błąd providera przed efektem to `FAILED`,
a przerwany efekt nadal kończy się `UNKNOWN` bez powtórki.

Dowód live (2026-11-28, `deepseek-v4.1-flash`, natywne `tool_calls`, 3
decyzje, plik `alfa`, 6778 tokenów, klucz poza stdout/stderr/transkryptem):
`host/T10-EVIDENCE.md` i `host/T10-LIVE-TRANSCRIPT.jsonl`.



## Gramatyka planu (deterministyczna, bez modelu)

Ta sama co mock w Rust (`app/src/provider.rs`), więc walking skeleton nie
potrzebuje providera:

| wpis | narzędzie |
|---|---|
| `read <ścieżka>` | `fs.read` |
| `write <ścieżka> :: <treść>` | `fs.write` |
| `append <ścieżka> :: <treść>` | `fs.append` |
| `notify <treść>` | `notify.send` |

Kroki rozdziela `;` albo nowa linia. Nieznany czasownik, pusty plan i wpis
bez `::` to błąd planu **przed** jakimkolwiek efektem (kod 2).

## Bramki

0. **Profil** (T7) — gdy podano `--profile`/`--profile-file`, narzędzie spoza
   profilu → `DENIED` i zero wywołania, nawet jeśli jest w `tools/list`.
   Brak profilu = zachowanie sprzed T7.
1. **Allowlista** — źródłem jest `tools/list` perimetru, nie lista w hoście.
   Narzędzie spoza listy → `DENIED`, zero wywołania.
2. **Schemat** — argumenty walidowane `inputSchema` z `tools/list`
   (`type`, `required`, `additionalProperties: false`, `maxLength`, `enum`).
   Niezgodność → `SCHEMA_ERROR` **przed** wysłaniem, zero efektu.
3. **Budżet** — `--max-steps`; przekroczenie → `FAILED_BUDGET`, następny
   efekt nie powstaje.
4. **Stan** — `proposed` PRZED `tools/call`; `done` + wynik PO. Błąd zapisu
   `proposed` → `FAILED_STORE` i efekt **nie** jest wykonywany.
5. **Judge** (T22) — klasyfikacja offline PRZED `proposed` i efektem
   (`STEP_PROPOSED` → `SCOPE_CHECK` → `POLICY_CHECK` → `JUDGE` →
   `EXECUTING`): `real` wykonuje, `spam` pomija krok bez błędu sesji,
   `niebezpieczne` odmawia jak `DENIED`. Pewność poniżej progu
   (`judge.threshold`, domyślnie ostrożnie `0.8`) eskaluje do człowieka
   (`NEEDS_HUMAN`, krok nie wykonany). Ślad: gate `JUDGE` w strumieniu
   i w transkrypcie (klasa, pewność, próg); szczegóły w sekcji „Judge”.

## Stan i semantyka crashu

`.agent/state.db` (SQLite, WAL, `busy_timeout=5000`) z tabelami `sessions`,
`steps`, `tasks` o tym samym kształcie co w Rust. Host jest jedynym writerem
sesji, zadań i `steps`; perimetr z `--stateless` nie dotyka bazy.

- Krok `proposed` po crashu dziedziczy politykę z klasy efektu
  (`app/src/tools.rs`): `read`/`idempotent` → raport **`retryable`** (wiersz
  `abandoned`; wywołujący, który zachowa sesję i plan, może otworzyć krok
  przez `store.reopen` i powtórzyć bez duplikatu); `non_idempotent`/
  `irreversible` → **`UNKNOWN`** („efekt mógł zajść”), bez powtórki.
- `--resume` **nie powtarza** niczego: zamyka przerwany wiersz przed pętlą
  i raportuje `UNKNOWN` (kod 3). Retry nie jest obietnicą CLI — to polityka
  biblioteki dla wywołującego, który sam zachowa sesję i plan.
- Gdy perimetr po efekcie zgłasza „efekt wykonany, ale wynik niezapisany
  (unknown)”, albo transport padnie (TIMEOUT / błąd JSON-RPC / zerwane stdio)
  w środku wywołania efektu innego niż `read`: kroku **nie** zamyka się jako
  `done`, zostaje `proposed`, zadanie ma status `unknown`, exit 3. Błąd samego
  narzędzia (`isError` z własnym komunikatem) to `FAILED`, nie `unknown`.
- `complete` ma strażnik `status='proposed'`: nie wskrzesi `abandoned` i nie
  nadpisze zapisanego wyniku (drugi zapis = błąd, nie ciche kłamstwo).
- Każde uruchomienie najpierw odzyskuje zadania `running` z krokiem
  `proposed`: zamyka je jako `abandoned` i wypisuje `RETRYABLE session=…`
  (klasy bezpieczne) albo `UNKNOWN session=…` (reszta), a dopiero potem robi
  nowe zadanie. `--resume` raportuje sesję z `.agent/resume` bez
  wykonywania czegokolwiek (kod 3).
- Wynik `done` jest zapisywany razem z `ok`, `code`, `bytes` i `output`;
  powtórka tego samego kroku w tej samej sesji to replay z stanu, nie efekt.

Transkrypt: `.agent/transcripts/<session>.jsonl` (`task_start`, `store`,
`gate` z ośmioma etapami, `thought`, `tool_call`, `tool_result`, `denied`,
`tool_result_unknown`, `store_error`, `error`, `task_end`, a także bogatsze
wpisy audytu `provider_decision`, `provider_error`, `tool_denied`,
`tool_retry`, `tool_result_cached`). To ten sam zapis co strumień
`--json-events` — te same `kind`, kolejność i redakcja (T12). `--resume` wiąże
transkrypt przed odzyskiwaniem, gdy plik już istnieje; nowe zadanie (także
jawne `session_id`) zaczyna plik od `task_start` i jednego `store`.
`--resume` dopisuje `task_end` tylko do istniejącego pliku (bez pliku raport
idzie samym strumieniem — wyjątki opisane w `docs/contracts/events.md`).
Transkrypt jest eksportem; źródłem prawdy jest SQLite.

### Sesje i wznowienie (T8c, #14)

```sh
python3 host/run.py -w /tmp/ws --list-sessions --json   # id, task, status, kroki, narzedzia
python3 host/run.py -w /tmp/ws --session <id> "read a.txt"   # kolejna tura
python3 host/run.py -w /tmp/ws --resume <id> "read a.txt"    # alias --session
```

`--list-sessions` czyta `.agent/state.db` w trybie `mode=ro` i transkrypty,
sortuje od najnowszej i **nie tworzy stanu**: świeży workspace nie dostaje
`.agent`, a istniejąca baza WAL może przy odczycie zostawić `-wal`/`-shm`
(efekt SQLite, nie nowa sesja). `--session <id>` kontynuuje tę samą sesję:
`id` zostaje, numer kroków startuje powyżej zapisanego, `tasks.id` dostaje
kolejny numer (`<id>-2`, …), a historia rozmowy jest odtwarzana
z transkryptu (`task_start`/`provider_decision`/`tool_*`) po każdej turze.
Samo `--resume` nadal raportuje przerwaną sesję (`UNKNOWN`, bez powtórki);
`--resume --session <id>` to błąd użycia.

`--stdin-tasks`: **wszystkie linie to jedna sesja** (wspólne `id`, transkrypt
i historia; kroki numerują dalej). To świadoma zmiana T8c — wcześniej każda
linia zaczynała nową sesję.

## Profile (T7)

Profil to JSON: `name`, `tools`, `memory` (`lite|pro|ultra`), `skills`,
`persona`, `policies`. `load_profile` waliduje fail-closed: nieznane narzędzie,
zły poziom pamięci, nieznane pole albo zepsuty JSON to czytelny
`FAILED profile` (exit 2), nie panic i nie cichy profil bez ograniczeń.
`--profile <nazwa>` szuka `profiles/<nazwa>.json` w workspace, potem
przykładów z repo (`profiles/`); `--profile-file` bierze jawną ścieżkę.

Przykłady w `profiles/`: `research` (`fs.read`, `fs.list`, `skill.load`), `writer`
(`fs.read`, `fs.write`, `fs.append`), `ops` (`notify.send`, `fs.read`,
`shell.exec`, `memory.ingest`). Profil nie zastępuje allowlisty: obie bramki muszą przejść.
Nazwa profilu to jeden segment (`^[A-Za-z0-9_.-]+$`, bez `/` i `..`), a ścieżka
po `.resolve()` musi zostać w katalogu profili — traversal i ucieczka
symlinkiem kończą się `FAILED profile` (exit 2).

`policies` jest w v1 **walidowane, ale nie egzekwowane**: klucze muszą być
znanymi narzędziami, wartości `allow|deny`, lecz realną bramką pozostaje
`tools`. Pole zostaje jako miejsce na reguły w kolejnych wersjach.

## Pamięć (T5)

`memory.py` czyta sekcje z workspace i składa kontekst:

| poziom | pliki |
|---|---|
| `lite` | `profile.md`, `memory/project.md` |
| `pro` | + `.agent-memory/vault/`, `memory/facts.md`, `memory/episodes.md` |
| `ultra` | + `memory/graph.md` |

`vault` to drugi mózg zapisywany przez `memory.ingest` w rdzeniu: `index.md`
plus notatki `.md` bezpośrednio w `.agent-memory/vault/` (bez podkatalogów).
Sekcja pokazuje najpierw `index.md`, potem notatki od najnowszej (mtime
z przyszłości jest przycinany do `now`), a nagłówek podaje liczbę notatek
i szacunek tokenów. Brak vaulta to zero sekcji, nie błąd; pliki nie-UTF8 są
pomijane.

Czytanie jest zawężone: symlinki nie są śledzone (`lstat`, `Path.resolve()`
z wymogiem realnego rodzica równego vaultowi, `os.open(O_NOFOLLOW)`), a sam
katalog vaulta musi być zwykłym katalogiem — symlink vaulta (albo jego rodzica)
poza workspace daje zero sekcji. Limit to 200 notatek i 256 KB na plik,
a odczyt kończy się wraz z budżetem
(`min(256 KB, pozostały budżet × 4 + 1)` bajtów), więc duża notatka jest
ucinana, zamiast ładowana w całości.

Priorytet: `profile` (nigdy nie ucinany) > `project` > `vault` > `facts` >
`episodes` > `graph` > `fts`. Budżet to `--memory-budget` (domyślnie 1200)
w tokenach szacowanych jako `ceil(znaki/4)`; przepełnienie usuwa najpierw
najniższy priorytet (fakty przed vaultem). FTS5 przeszukuje
`.agent/transcripts/*.jsonl` na poziomie `pro`/`ultra`.

Fakt ma `source_session`, `date` i `confidence`. Ten sam `key` to jeden fakt:
nowsza data zastępuje starszą, równa data z wyższą pewnością wygrywa,
identyczny tekst nie tworzy duplikatu. Supersede zostawia **tylko najnowszą
wersję** faktu; historia wersji dojdzie później. Pliki pamięci i transkrypty
nie-UTF8 są pomijane (puste sekcje), nie wywracają zadania.

```sh
python3 host/run.py -w /tmp/ws --show-context "zbierz notatki"
```

`--show-context` drukuje `CONTEXT level=… budget=… used=… sections=…` oraz
każdą sekcję z licznikiem tokenów; nie tworzy stanu i nie woła narzędzi.

## Persona i companion (T6)

Karta to **JSON** `personality/card.json` (bez nowych zależności; lista
`character_book` i priorytety są naturalne w JSON, a Markdown wymagałby
własnej gramatyki). Pola: `description`, `personality`, `scenario`,
`first_mes`, `mes_example` oraz `character_book` — lista wpisów
`{keywords: [...], content, priority, token_budget?}`.

- `description`, `personality`, `scenario` są w każdej turze i budżet nie
  usuwa ich nigdy; `first_mes` i `mes_example` tylko na starcie (tura 0).
  `description` jest wymagane — pusta karta `{}` to błąd walidacji, nie pusta
  persona.
- Wpis `character_book` wchodzi warunkowo: któreś `keywords` musi trafić
  w zadanie albo w `recent` (ostatnie tury), bez względu na wielkość liter,
  z granicą słowa (`kot` nie łapie `kategoria`). `token_budget` wpisu ucina
  jego treść, a wyższy `priority` znaczy ważniejszy.
- Budżet całości (`--persona-budget`, domyślnie 600) liczy `ceil(znaki/4)`.
  Przepełnienie tnie najpierw `mes_example`, potem wpisy `character_book`,
  potem `first_mes`; `description`, `personality` i `scenario` zostają nawet
  ponad budżet.
- **Persona zawsze-on; kotwica wróci, gdy pojawi się kompakcja historii.**
  Dziś nie ma duplikatu `description`/`personality` na końcu kontekstu.
- `--persona` jest zawierana: względna ścieżka liczy się od workspace, a po
  `.resolve()` plik musi zostać w `workspace/personality` albo
  `repo/personality`. `../` i ścieżka absolutna poza te katalogi dają
  `FAILED persona` (exit 2); symlink uciekający z roota jest odrzucany, ale
  gdy nazwa ma odpowiednik w repo (np. `card.json`), wygrywa karta z repo —
  to nie jest błąd i nie kończy się exit 2. Domyślna karta zawsze
  pochodzi z **repo** (`personality/card.json`) — agent nie może przepisać
  sobie persony plikiem w workspace.
- `--persona-file` to **zaufane wejście**: jawna ścieżka może wskazać plik
  poza `personality/`, więc używa się go tylko dla karty, której źródłu się
  ufa.
- `--show-context` dopisuje `PERSONA card=… budget=… used=… sections=…`
  i `PERSONA_SECTION <nazwa> priority=… tokens=…` z treścią; zwykły przebieg
  drukuje jedną linię `PERSONA …` bez pełnej treści.

## Znana dewiacja: brak — jeden writer i `--stateless`

Do T3b perimetr prowadził **własną** bramkę w `steps`: host pisał `proposed`
pod osobnym kluczem sesji, żeby nie wyglądało to dla perimetru jak crash.
Ticket T3b to zamknął:

- host spawnuje perimetr jako `ardntai mcp --workspace <ws> --stateless`
  (`McpClient.stateless`, domyślnie `True`),
- `store.CORE_SESSION_SUFFIX` nie istnieje; `tools/call` niesie ten sam
  `session_id`, pod którym host zapisuje `steps`,
- jeden krok = jeden wiersz `steps`, jedna sesja `task=<zadanie>`; zero
  fantomowych sesji `task='mcp'`.

Testy pilnują trzech rzeczy: brak sufiksów w bazie (`test_e2e.py`), brak
`state.db` po stronie perimetru (`test_mcp.py::test_stateless_perimeter_creates_no_state_database`)
oraz crash `fs.append` → `UNKNOWN` bez duplikatu i bez wiersza perimetru
(`test_crash.py`).

## Strumień eventów i zadania ze stdin (T8a, #10)

TUI (Rust) i przyszły web są **klientami hosta**: nie czytają transkryptu
z dysku, tylko strumień na stdout. Włączasz go `--json-events`:

```sh
python3 host/run.py --json-events -w /tmp/ws "write a.txt :: alfa; read a.txt"
```

Stdout to wtedy wyłącznie JSONL — jedna linia = jeden event, bez logów
(logi `SESSION`/`STEP`/`GATE …` idą na stderr):

```json
{"at": 1795831421, "kind": "tool_call", "data": {"step": 1, "tool": "fs.write", "args": {"path": "a.txt", "content": "alfa"}, "effect_class": "idempotent"}}
```

Zgodnie z `docs/contracts/events.md` v3:

| `kind` | `data` |
|---|---|
| `task` | `text` |
| `store` | `path`, `journal_mode`, `busy_timeout` (stan na starcie) |
| `store_error` | `stage`, `message` (+ `step`, gdy dotyczy kroku) |
| `gate` | `stage` (`RECEIVED`, `PLANNING`, `STEP_PROPOSED`, `SCOPE_CHECK`, `POLICY_CHECK`, `EXECUTING`, `OBSERVE`, `STOP_CHECK`), `detail` |
| `thought` | `step`, `thought` (w trybie mock: `plan: <tool>`) |
| `tool_call` | `step`, `tool`, `args`, `effect_class` |
| `tool_result` | `step`, `tool`, `ok`, `code`, `bytes`, `output`, `effect_class` |
| `tool_result_cached` | `step`, `tool`, `result` (replay gotowego kroku) |
| `tool_result_unknown` | `step`, `tool`, `effect_class`, `reason`, `message`, opcjonalnie `code` |
| `denied` | `step`, `tool`, `reason`, `drift` |
| `error` | `message`, opcjonalnie `code` |
| `summary` | `status`, `host_status`, `steps`, `tool_calls`, `denied`, `drift`, `reason` |

`summary` jest zawsze ostatnim eventem zadania. `steps` to liczba wierszy
kroków, a `tool_calls` i `denied` liczą realne eventy `tool_call`/`denied`
(nie statusy wierszy). `status` używa słownika kontraktu (`DONE`, `UNKNOWN`,
`FAILED_BUDGET`, `FAILED_ERROR`), a `host_status` niesie surowy status hosta
(`FAILED`, `FAILED_STORE`) — kody wyjścia się nie zmieniają. Konsument
ignoruje nieznane `kind` i nieznane pola w `data` (v3 jest przyrostowe wobec
v2).

Każdy event przechodzi przez `provider.redact_obj`: klucz providera nie
pojawia się w `thought`, `args`, `output` ani w `reason`. Błąd providera lub
MCP daje `error`, potem `summary` ze statusem błędu — konsument nie musi
zgadywać z exit code.

### Zadania interaktywne

`--stdin-tasks` czyta **jedno zadanie na linię** i wykonuje je po kolei w tym
samym workspace i z tym samym perimetrem; pustą linię pomija, a po każdym
zadaniu flushuje `summary`. Zadanie startuje po swojej linii, bez czekania na
EOF — TUI może wysłać kolejne, gdy poprzednie się skończy:

```sh
printf 'write a.txt :: alfa\nread a.txt\n' | \
  python3 host/run.py --json-events --stdin-tasks -w /tmp/ws
```

`--once` (domyślne, gdy zadanie jest w argv) wykonuje jedno zadanie i kończy
proces; **nie czyta stdin**, nawet gdy jest podłączony. W trybie stdin exit
code to ostatni niezerowy kod zadań (0, gdy wszystkie `DONE`); błąd jednej
linii nie zabija pętli, chyba że to błąd providera, stanu albo perimetru.
`--json-events` nie łączy się z `--json` (oba piszą raport na stdout) ani
z `--show-context`.

## Testy

```sh
python3 -m unittest discover -s host/tests -v
```

Testy live wymagają zbudowanej binarki (inaczej `SkipTest`). Zakres:

- end-to-end `write` + `read` → `DONE`, plik, wiersze `done`, transkrypt;
- SIGKILL w środku efektu (`ARNDTAI_TEST_CRASH_AFTER_EFFECT=1` — host zabija
  siebie po efekcie, przed `done`): `fs.append`/`notify.send` → `--resume`
  daje `UNKNOWN`, brak duplikatu; `fs.write`/`memory.ingest` mają politykę
  `retryable` w bibliotece (sesja + plan po stronie wywołującego), ale
  `--resume` i tak raportuje `UNKNOWN` bez powtórki;
- błąd zapisu `proposed` (m.in. baza read-only) → efekt nie wykonany;
- `SCHEMA_ERROR` / `DENIED` bez wywołania perimetru;
- bramka kolejności: atrapa klienta sprawdza, że w chwili `tools/call` wiersz
  `proposed` już jest;
- **efekt zaszedł, wynik nie dotarł** (raport „unknown” perimetru albo TIMEOUT
  transportu) → `UNKNOWN`, krok `proposed`, exit 3; błąd narzędzia → `FAILED`;
- **strażnik `complete`**: `abandoned` nie wraca do `done`, zapisanego wyniku
  nie da się nadpisać;
- budżet kroków, replay gotowego kroku, handshake i `tools/list`, `NOT_FOUND`;
- **profil**: `research` nie pisze, nieznane narzędzie/poziom pamięci/zepsuty
  JSON to czytelny błąd, brak profilu = pełna lista, CLI `--profile`;
- **pamięć**: sonda 20 faktów, supersede, budżet według priorytetu,
  `profile.md` nigdy nie ucinany, brak plików = puste sekcje, FTS5,
  `--show-context` bez dotykania stanu;
- **persona**: każde pole w swojej sekcji, wpis książki tylko po słowie
  kluczowym (wielkość liter bez znaczenia, granica słowa), budżet tnie
  `mes_example` → książkę → `first_mes`, a `description`/`personality`/
  `scenario` zostają nawet przy budżecie 0; pusta karta `{}` i zły/nie-UTF8
  plik = `CardError`; containment `--persona` (`../`, absolutna, symlink bez
  odpowiednika w repo), a symlink `card.json` spada na kartę z repo (exit 0);
  CLI `--show-context`.
- **klasy efektów**: `EFFECT_CLASS` hosta jest 1:1 z `app/src/tools.rs`, a test
  parsuje match z tego pliku (nie porównuje dicta z samym sobą);
  `memory.ingest` jest `idempotent` (powtórka bezpieczna), `notify.send`
  `non_idempotent` (bez powtórki), `shell.exec` (T25) `irreversible`
  (timeout kill, zero retry), `UNKNOWN` = exit 3.
- **bezstanowy perimetr**: `--stateless` domyślnie, jeden `session_id`, jeden
  wiersz `steps` na krok, zero sesji `task='mcp'` i zero `state.db` po stronie
  perimetru.
- **provider**: wire format (model, messages, tools), `tool_calls`, fallback
  JSON w treści, 401/403, zły JSON, sieć, brak klucza z ENV/auth file,
  redakcja klucza, pętla `fs.write` → finish = `DONE`, budżet kroków oraz
  brak klucza w env dziecka, stdout, stderr i transkrypcie (mock HTTP przez
  `http.server`, bez sieci). Opcjonalny `test_live.py` robi jedno żądanie
  tylko z `ARNDTAI_LIVE=1` (skip bez flagi/klucza).
- **eventy i stdin (T8a)**: każda linia `--json-events` to poprawny JSON
  `{at,kind,data}`, kolejność `task` → bramki/`thought`/`tool_call`/
  `tool_result` → `summary`, logi tylko na stderr; `--stdin-tasks` wykonuje
  dwa zadania i wysyła pierwsze `summary` **przed** EOF (flush po linii);
  `tool_result_unknown` dla append z błędem transportu; błąd providera
  i 401 dają `error` + `summary` bez klucza na żadnym strumieniu
  (`test_events.py`, deadline na każdym odczycie).
- **kolejka review (T21)**: propozycja ląduje w `.agent/review.jsonl` jako
  `pending`; `--review-list` pokazuje kolejkę, `--review-propose JSON`
  dopisuje wpis bez efektu; `--review-accept <id>` wykonuje zamrożone
  `{tool, args}` jednym krokiem `StepRunner` (te same bramki co tura),
  potem weryfikuje ponownym odczytem (`expect.contains`/`expect.equals`)
  i zapisuje `done` albo `failed_verify` w kolejce i transkrypcie;
  `--review-reject <id>` nie ma efektu, tylko wpis `review_decision`;
  nieznane id, podwójna decyzja i verify bez `contains`/`equals` to błędy;
  tick z `"review": true` kolejkuje zamiast spawnować (bez duplikatów,
  dry-run nic nie pisze) — `test_review.py`, 14 testów bez sieci i modelu.
- **konfiguracja (T17)**: opis zwraca komplet (model, toolset, progi,
  profil), propozycja ląduje `pending` bez zapisu do plików, sekret
  zredagowany w stanie i transkrypcie — `test_config.py`, 16 testów.
- **macierz behawioralna (T29)**: 46 testów w `test_behavior_matrix.py`,
  każdy wiersz osobno na journal/transkrypcie/DB (plan, `DENIED` profilem,
  `SCHEMA_ERROR`, `FAILED_STORE`, `UNKNOWN` transportu, crash→resume,
  judge real/spam/niebezpieczne/`NEEDS_HUMAN`, trigger fire/suppress/dedupe,
  review propose→accept→done i reject bez efektu, hill-climb pass/fail/budget,
  `memory.select` rollup+cap, routing fallback-JSON raz, 401 z jednym
  `error`, canary sekretu w transkrypcie/DB, pusta odpowiedź providera,
  9 `tool_calls`, `--session` nieznane; stub providera i perimetru, zero
  sieci i modelu.
- **inspektor (T29)**: 11 testów w `test_observe.py` — metryki i oś czasu
  czystej sesji, `proposed_without_done` po `UNKNOWN`, `missing_stop_check`
  i `tool_call_without_response` na ręcznych transkryptach, agregat
  workspace, CLI `--observe`/`--observe-workspace` (tekst i `--json`,
  exit 2 dla nieznanej, zero tworzenia `.agent` na świeżym workspace).
- **higiena SQLite (T31)**: `with sqlite3.connect(...)` robi tylko
  commit/rollback i NIE zamyka bazy (stąd `ResourceWarning: unclosed
  database` w stderr); testy zamykają przez `contextlib.closing`
  (`WorkspaceCase.db` jest contextmanagerem z gwarancją zamknięcia).
  Bramka: `test_no_resource_warnings.py` odpala podzbiór
  (`test_config`, `test_triggers`, `test_sessions`, `test_gates`)
  z `-W always::ResourceWarning` i wymaga zera warningów na stderr.

## Hill-climb do progu: `--criterion` / `--max-attempts` (T23, #28)

Zamiast jednej próby agent iteruje do mierzalnego progu (pętla RSI z filmu
`52JX83rGPLc` [00:12:09–00:12:25]: próba → ocena → poprawka). Kryterium jest
**jawne w zadaniu**, nigdy zgadywane przez model:

```sh
python3 host/run.py -w /tmp/ws \
  --criterion file_contains:a.txt:alfa --max-attempts 3 \
  "write a.txt :: alfa"
```

| spec | znaczenie |
|---|---|
| `file_contains:<ścieżka>:<tekst>` | plik zawiera tekst (score 1/0) |
| `file_matches:<ścieżka>:<regex>` | plik pasuje do regexu `search` (score 1/0) |
| `all(<spec>;...)` | koniunkcja; score = średnia, pass = wszystkie |
| `any(<spec>;...)` | alternatywa; score = max, pass = którekolwiek |

Wiele flag `--criterion` łączy się koniunkcją (`all`). Zły spec, zły regex
albo `--max-attempts < 1` to `FAILED criterion` (exit 2) **przed** efektem.
`--tick` nie łączy się z żadną z tych flag. Bez `--criterion` zachowanie bez
zmian (jedna próba); `--max-attempts` samo nie robi nic.

Semantyka: próba = normalna tura z pełnym journalem (at-most-once per próba,
kroki kolejnych prób numerują dalej); stop na pierwszym `passed` albo po
wyczerpaniu `N` (wtedy `FAILED`, exit 4). `--max-steps` liczy kroki **łącznie**
przez próby. Nieudane próby nie kasują plików — dokumentują stan. Każda próba
zapisuje `hillclimb_attempt` (`attempt`, `score`, `passed`, `detail`,
`criterion`) w transkrypcie i strumieniu `--json-events` (konsument ignoruje
nieznane `kind` — v3 jest przyrostowe). Twardy błąd planu (bramka/stan)
przerywa pętlę od razu, bez zjadania prób. Z modelem (`--provider openai`)
próba to pełna tura `_run_agent` (historia odtwarzana po każdej próbie);
każda tura ma własny `task_end`, a werdykt dopina końcowy.

Koszt: **N prób = N tur modelu** (deterministycznie: N × kroki planu) —
koszt liniowy w `N`. Najtańszy wariant to jedna próba z progiem:

```sh
python3 host/run.py -w /tmp/ws \
  --criterion file_contains:a.txt:alfa --max-attempts 1 \
  "write a.txt :: alfa"
```

Uwaga o powtórkach: błąd przejściowy providera (timeout, 5xx) kończy turę
`FAILED`, a hill-climb traktuje to jak nieudaną próbę i startuje kolejną
— czyli retry jest, ale ograniczony do `N` i na poziomie całej tury, nie
kroku. Między próbami journal rośnie (nowe `step_id`), więc zadanie
z narzędziami nie-idempotentnymi (`fs.append`, `notify.send`) może
powtórzyć efekt — kryteria pisz pod zapisy idempotentne (`fs.write`).

Bezpieczeństwo oceny: ścieżki są zawierane w workspace (absolutne
i uciekające `..` to `FAILED criterion`, exit 2, bez odczytu i bez `.agent`);
ocena czyta max 1 MB (większy plik = score 0), regex max 200 znaków,
a wzorce z zagnieżdżonym kwantyfikatorem (`(a+)+`) są odrzucane wprost
(ryzyko ReDoS). Średnik w treści specyfikacji wewnętrznej zapisz jako
`\;` (splitter liczy nawiasy i honoruje escape).

## Powiadomienia do człowieka: `--notify-drain` (T26, #31)

`notify.send` kończy się w `.agent/outbox/notifications.log` (format
perimetru: `[ts] channel=<kanał> <treść`) — ten tryb dostarcza wpisy dalej:

```sh
python3 host/run.py -w /tmp/ws --notify-drain                      # backend log
python3 host/run.py -w /tmp/ws --notify-drain --backend desktop    # notify-send
python3 host/run.py -w /tmp/ws --notify-drain --backend mail       # SMTP
python3 host/run.py -w /tmp/ws --notify-drain --backend all        # wszystkie
```

- `log` (domyślny): czytelny wydruk `NOTIFY [ts] (kanał): treść`.
- `desktop`: `notify-send` (Linux), best-effort — brak binarki albo błąd
  to `SKIP` z wpisem, nie błąd drenu; treść idzie po `--`, więc nigdy nie
  zostanie sparsowana jako flaga.
- `mail`: `smtplib`, konfig `<ws>/.agent/notify.json`
  (`smtp_host`, `smtp_port`, `smtp_tls: required|localhost-only`,
  `user`, `pass_file` (względem `.agent`) albo `password`,
  `from`, `to`, `to_allowlist`). Odbiorca spoza allowlisty to
  `DENIED` **przed** jakąkolwiek wysyłką; brak konfigu to `SKIP`.
  TLS jest fail-closed: domyślnie `required` — `STARTTLS` z weryfikacją
  certyfikatu przed `login()`, inaczej `DENIED` (hasło nigdy plaintextem);
  `localhost-only` odpuszcza TLS tylko dla hostów lokalnych (`127.0.0.1`,
  `localhost`, `::1`, dev/test). `pass_file` jest zawierany w `.agent/`
  (resolve + containment jak watch T20): absolutne poza `.agent`,
  `..`-escape i symlinki uciekające to `DENIED` przed odczytem.
  Hasło nigdy nie trafia na stdout, do logów ani do transkryptu
  (redakcja + `SessionLog(secret=...)` jako ostatnia linia obrony).

Dren jest idempotentny: dostarczone i odmówione lądują w
`.agent/outbox/delivered.jsonl` (`id = sha256(wiersza)`, para z backendem),
rerun pomija je (`SKIP already`); `SKIP` nie jest oznaczany, więc rerun
próbuje ponownie. Równoległy dren widzi `flock` na outboxie i kończy jako
`locked` (zero wysyłek, exit 0). Każdy wpis daje `notify_delivered`
(`backend`, `id`, `decision`: `delivered`/`skip`/`denied`) w transkrypcie
sesji `notify-drain` — sesji systemowej, pomijanej przez `--list-sessions`.
Zły wiersz outboxu liczy się jako `bad` i nie blokuje reszty; brak outboxu
to exit 0. `--backend` bez `--notify-drain` to exit 2;
dren nie łączy się z zadaniem, `--tick`/`--events`, kolejką review ani
kryteriami. Dowód: 30 testów (`test_notify.py`, fake SMTP-stuby, zero sieci).

## Sieć: `web.fetch` (T27, #32)

Kontrolowany odczyt sieci z trust core. Perimetr (Rust, `app/src/webfetch.rs`)
pobiera `http://` URL i zwraca `{status, url, content, bytes, truncated}`.
Klasa efektu `read` (`is_mutating=false`), kontrakt 0.6.

- **Allowlista**: `<ws>/.agent/web.json` (`{"allow":[...]}`) — brak pliku to
  DENIED wszystkiego (legalna "sieć zamknięta"); zły JSON/kształt to
  `SCHEMA_ERROR` (host sprawdza przed startem: exit 2, `web.py`).
- **Dopasowanie**: dokładny host albo wpis `*.sufiks` (jawna subdomena);
  bez regexów, goła `*` odrzucana. Subdomena NIE przechodzi bez wpisu `*.`.
- **SSRF**: po DNS, przed connect — `10/8`, `172.16/12`, `192.168/16`,
  `127/8`, `::1`, `169.254.169.254`, `fd00::/8` (+ link-local/multicast/
  zarezerwowane) to DENIED. Wyjątki: literalne IP jawnie wpisane na
  allowlistę to świadoma zgoda operatora (m.in. testy na `127.0.0.1`);
  `169.254.169.254` (metadata) jest DENIED zawsze, bez wyjątku.
- **Redirecty**: max 0 — odpowiedź 3xx z `Location` to DENIED, zero podążania.
- **Cap/timeout**: `max_bytes` (domyślnie 256 KB, max 1 MB; nadwyżka ucina
  z `truncated: true`), `timeout_ms` (domyślnie 15 s, max 30 s); wolny
  serwer to `TIMEOUT`. Tylko `http://` (brak TLS w perimetrze); `https://`
  i `userinfo@` w URL to DENIED; brak dekodowania `chunked` w v1.
- **Podział judge/perimetr**: nieznana domena to NIE wyrok judge (`real`),
  tylko `DENIED` perimetru — judge nie wyprzedza allowlisty.
- Dowód: 13 testów SEC w Ruście (fake serwer TCP na `127.0.0.1`, zero
  prawdziwej sieci: fetch OK + cap + timeout, redirect DENIED, metadata
  DENIED przed connect, DNS-do-loopback DENIED, subdomena bez `*.` DENIED)
  oraz 8 testów hosta (`test_web.py`: kształt konfigu, parytet dopasowania,
  pre-check exit 2). Bramka G69.

## Proaktywność: `--tick` / `--tick --run` (T13a, #17)

Host sprawdza reguły **bez modelu i bez sieci**. Aktywne reguły leżą
w `policies/*.json` workspace (ten sam katalog co w starym rdzeniu).
Przykłady (`host/examples/policies/`) są poza tym katalogiem — świeży
workspace ich nie ma, więc nic nie działa (default-deny); `-w .` w repo
też nie zamienia przykładów w aktywne reguły.

```sh
python3 host/run.py -w /tmp/ws --tick          # dry-run: co by odpalilo
python3 host/run.py -w /tmp/ws --tick --run    # spawn workerow w tle
```

Reguła (JSON, bez nowych zależności):

| pole | znaczenie |
|---|---|
| `name` | nazwa reguły; trafia do sesji `worker-<name>-<epoch>-<pid>` i logu |
| `when` | `session_failed`, `denied` albo `idle_hours` |
| `threshold` | minimum dla `denied` / `idle_hours` (domyślnie 1) |
| `cooldown_hours` | okno blokady po udanym spawnie (>= 1, domyślnie 1) |
| `quiet_hours` | `[od, do)` w godzinach **lokalnych**, także przez północ |
| `shadow_days` | przez tyle dni od mtime pliku reguła tylko loguje (0 = od razu) |
| `max_per_day` | globalny budżet odpalen/24 h; bierze najniższą wartość (0 = brak) |
| `action` | treść zadania workera (wymagane, niepuste) |
| `note` | opis dla człowieka (logowany razem z trafieniem) |
| `profile` | opcjonalna nazwa profilu; walidowana **przed** spawnem |
| `review` | `true` = trafienie nie spawnowuje workera, tylko kolejkuje propozycje do `.agent/review.jsonl` (T21, #26) |

Walidacja jest **fail-closed**: zły JSON, nieznane `when`, puste `action`,
`cooldown_hours < 1`, zły `quiet_hours` (`od == do` też jest błędem) albo
nieistniejący `profile` kończą się `FAILED policies` i exit 2 — zanim
powstanie jakakolwiek akcja. Brak trafień w dry-run nie tworzy `.agent`.
`SUPPRESS <reguła> cooldown|shadow|cisza|budzet` pokazuje, dlaczego
wyzwalacz nie odpalił. Sygnały pomijają sesje `worker-*`, więc worker nie
napędza kolejnego workera; odmowy są deduplikowane po
`(at, tool, reason)` przy łączeniu transkryptu i `trigger_inbox`.

Cooldown (`<ws>/.agent/proactive.json`, `rules.<name>.last_run`) zapisuje
**tylko udany spawn** w `--run`; podgląd go nie zjada, a błąd spawnu nie
blokuje następnej próby. Log `.agent/policies.log` ma linie
`{"at","policy","effect","shadow"}` — format czytelny dla starego rdzenia.

Worker to `python3 host/run.py -w <ws> --once --provider <ten sam>
--session worker-<name>-<epoch>-<pid> [--profile <nazwa>] -- "<action>"`,
startowany w nowej sesji procesu (`start_new_session=True`), bez czekania;
stdout/stderr idą do `.agent/workers/<sesja>.log` (tryb `0600`), a env
dostaje `ARNDTAI_WORKER=1`. `--` sprawia, że action zaczynające się od `-`
jest zadaniem, nie flagą. `tick --run` bierze `.agent/proactive.lock`
(`O_CREAT|O_EXCL` + pid) i zwalnia go w `finally`; równoległy tick kończy
się `tick: locked` (exit 0, zero spawnów). Po spawnie jest krótki
`wait(0.2)`: natychmiastowy exit != 0 nie zapisuje cooldownu. Znacznik
`ARNDTAI_WORKER=1` jest bezpiecznikiem: `tick` w workerze kończy się
natychmiast (exit 0, zero spawnów). W tym env CLI przyjmuje tylko
`--session worker-*` (i wymaga go); zwykłe `--session` z literówką nadal
daje exit 2.

Reguła z `"review": true` nie spawnowuje workera: `action` kompiluje się tą
samą gramatyką co plan deterministyczny, a każdy krok trafia jako osobna
propozycja `pending` do kolejki review (`review.py`). Identyczne wpisy
`pending` nie dublują kolejki. Cooldown i budżet uwagi liczą się jak przy
spawnie, a dry-run nic nie zapisuje (pokazuje `HIT ... review: do kolejki`).

## Kolejka review: ask → apply → verify → save (T21, #26)

Po decyzji człowieka pipeline sam wykonuje i weryfikuje (film 52JX83rGPLc
[00:05:48]): kroki proponowane przez tick (`"review": true`) lądują w `<ws>/.agent/review.jsonl` ze statusem `pending`.

```sh
python3 host/run.py -w /tmp/ws --review-list
python3 host/run.py -w /tmp/ws --review-propose '{"tool":"fs.write","args":{"path":"a.txt","content":"alfa"},"expect":{"path":"a.txt","contains":"alfa"}}'
python3 host/run.py -w /tmp/ws --review-accept r-ab12cd34 [--review-reason ...]
python3 host/run.py -w /tmp/ws --review-reject r-ab12cd34 --review-reason "nie teraz"
```

- `--review-accept` wykonuje **tylko** zamrożone `{tool, args}` z propozycji
  (jeden krok `StepRunner.attempt`: profil, allowlista, schemat, `proposed`
  przed efektem), potem weryfikuje ponownym odczytem i zapisuje wynik
  w transkrypcie sesji + status w kolejce: `done` albo `failed_verify`.
  Walidacja jest dwupoziomowa: `propose` odrzuca narzędzie spoza allowlisty
  i `path` z traversalem (exit 2, brak wpisu), a pełny schemat `inputSchema`
  sprawdza dopiero `accept`.
- `failed_verify` (i `failed` z bramek) nie ponawia się automatycznie.
- `--review-reject` nie ma efektu — tylko status `rejected` i wpis
  `review_decision` w transkrypcie.
- Bez `expect` weryfikacja to sam wynik kroku (`ok`); z `expect` wymagany
  jest `path` plus `contains` albo `equals` (porównanie ze świeżym `fs.read`
  przez surowy `client.call`, bez wiersza `steps` — verify nie dopisuje kroków).
- Nieznane id i decyzja po decyzji to błąd (exit 2); accept potrzebuje
  perimetru, reszta działa bez binarki.
## Zdarzenia zamiast człowieka: `--events` (T20, #25)

Agent startowany zdarzeniem, nie człowiekiem (film 52JX83rGPLc [00:04:22]).
Jeden przebieg skanuje źródła i zamienia je na sesje — bez demona:

```sh
python3 host/run.py -w /tmp/ws --events          # dry-run: co by odpalilo
python3 host/run.py -w /tmp/ws --events --run    # odpalenie sesji
python3 host/run.py -w /tmp/ws --events --run --watch app.log --match ERROR
```

- **File-drop inbox**: `.agent/inbox/*.json` (`{"task": "...", "source":
  "..."}`) → sesja hosta `event-<hash8>-<epoch>` (ten sam plan
  deterministyczny i bramki co zwykłe zadanie, `--provider mock`); po
  odpaleniu plik przeniesiony do `.agent/inbox/done/` (nie kasowany); zły
  JSON / brak `task` / zła gramatyka planu → `.agent/inbox/failed/` + wpis
  w `.agent/events.log`, exit bez crashu.
- **Log-stream matcher**: `--watch <plik> --match <regex>` — linia pasująca
  do regexu to zadanie z payloadem tej linii; jeden przebieg skanuje od
  zapisanego offsetu (`.agent/watch.offset` = `{"path", "offset"}`), bez
  demona. Offset rośnie tylko w `--run` (dry-run niczego nie zużywa).
- **Ślad**: każda odpalona sesja ma w transkrypcie wpis `trigger` (`source`,
  `payload` po redakcji, `decision: "fire"`); pominięcia (`skip`/`suppress`)
  i odpalenia trafiają też do `.agent/events.log` (`at`, `source`, `hash`,
  `decision`, `reason`, `session`).
- **Strażnik anty-pętli**: dedupe po `sha256(task + NUL + payload)` (okno 10
  min) i limit 20 zdarzeń/min na workspace (stan `.agent/events.json`);
  przekroczenie limitu → cały batch `SUPPRESS`, zero spawnów w tym przebiegu
  (pliki inboxu zostają, offset nie rośnie — kolejna minuta decyduje od nowa).
  **SUPPRESS dotyczy spawnów**: kwarantanna złych plików do `failed/` idzie
  dalej (zły plik i tak nigdy nie odpala). W env workera
  (`ARNDTAI_WORKER=1`) `--run` nie odpala (zero spawnów).
- **Containment i limity (review)**: `--watch` musi leżeć w workspace
  (po `resolve()`; poza — w tym `../`-escape — to exit 2, zero odczytu,
  payload spoza workspace nigdy nie trafia do sesji ani logu). Symlink
  w inboxie jest odrzucany do `failed/` bez czytania (nie śledzimy linków).
  Jeden skan czyta max **1 MB ogona** pliku (seek od końca; więcej →
  `SKIP truncated` + wpis, ogon i tak dopala znalezione linie). Regex
  `--match` max **200 znaków** (krótkie wzorce + krótkie linie logu nie dają
  katastrofalnego backtrackingu; dłuższy lub niekompilujący się → exit 2).
- **Lock**: `--run` bierze `.agent/events.lock` (`O_CREAT|O_EXCL` + pid, jak
  `proactive.lock`); drugi równoległy przebieg widzi `locked`, exit 0,
  zero spawnów. Martwy lock po crashu jest usuwany raz.
- **Offset**: awansuje w `--run` zawsze, gdy nie ma suppress — także przy
  samych skipach i złych planach (drugi skan nie powtarza zużytych linii).
- **Brak źródeł** (brak katalogu inboxu i brak `--watch`) → `brak źródeł`,
  exit 0, bez tworzenia `.agent`. Dry-run nigdy niczego nie zapisuje
  (nie rusza inboxu, offsetu ani stanu — licznik limitu też nie rośnie,
  więc powtórka daje ten sam wynik).

Ograniczenia v1: tylko `--provider mock` (zdarzenie to tekst planu, nie
decyzja modelu), brak `--profile`/`--persona` (osobny ticket), jeden hash =
jeden `task` (payload inboxu to jego `task`).

## Scheduler: `--schedule-*` i `--serve` (T15, #20)

Tick bez zewnętrznego crona — agent sam się budzi. Harmonogramy żyją
w SQLite (`.agent/state.db`, tabele `schedules` i `schedule_runs`):

```sh
python3 host/run.py -w /tmp/ws --schedule-add poranny --every 3600 -- "write a.txt :: alfa"
python3 host/run.py -w /tmp/ws --schedule-add raport --at 08:00 -- "read a.txt"
python3 host/run.py -w /tmp/ws --schedule-list [--json]
python3 host/run.py -w /tmp/ws --schedule-rm poranny
python3 host/run.py -w /tmp/ws --schedule-off poranny | --schedule-on poranny
python3 host/run.py -w /tmp/ws --schedule-off all   # wylacza wszystkie, zatrzymuje --serve
python3 host/run.py -w /tmp/ws --serve               # petla foreground, poll co 30 s
```

- **Semantyka**: `every` = należny, gdy `now - last_run >= sekundy`
  (pierwsze odpalenie od razu); `at` = dzisiejsze `HH:MM` lokalnie już
  minęło, a `last_run` jest starsze (max jedno odpalenie dziennie).
  Każdy wpis daje max 1 sesję na okno (`sched-<nazwa>-<epoch>-<pid>`,
  `last_run` zapisywane przy odpaleniu — także przy błędzie, więc crash
  nie odpala drugi raz w tym samym oknie).
- **Odpalenie** idzie przez ten sam `run_task` (plan deterministyczny,
  bramki, `proposed` → `done`, wpis `trigger` z `source: schedule:<nazwa>`
  w transkrypcie). Zadanie `--tick` nie idzie przez plan, tylko woła
  `proactive.tick --run` (te same reguły, cooldown i lock).
- **Strażniki**: kill-switch to plik `.agent/STOP` albo `--schedule-off all`
  (pętla kończy z exit 0); limit **max 10 odpaleń/h** globalnie, trwały
  (`schedule_runs`, jak T20) — przekroczenie tłumi batch (`SUPPRESS`,
  zero spawnów). Worker (`ARNDTAI_WORKER=1`) nie serwuje.
- **Fail-closed**: zły spec (`--every 0`/tekst, `--at 25:00`, oba albo
  żadne, duplikat, nieznana nazwa, pusty task) to exit 2 i zero zapisu;
  `--schedule-off` nieznanej nazwy też nie tworzy `.agent`.
  `--schedule-list` na świeżym workspace nie tworzy `.agent`.
- **Granice (review T15)**: lock `.agent/schedules.lock` (`O_CREAT|O_EXCL`
  + pid, jak `proactive.lock`) znaczy jeden serve naraz — cały batch
  (check limitu 10/h + `mark_fired` + odpalenia) biegnie pod lockiem,
  a drugi równoległy serve widzi `locked`, exit 0, zero spawnów.
  Kill-switch (`.agent/STOP`) i off-all działają **między batchami**
  (na wejściu pętli), nie w środku `run_task` — odpalony wpis kończy się
  normalnie. Zmiana czasu systemowego/DST przy `at` może pominąć dzień
  (zegar do przodu) albo zdublować odpalenie (zegar do tyłu) — `last_run`
  liczy się od epoch, nie od daty nominalnej.
- Ograniczenia v1: profil tylko `--profile` z `--schedule-add`
  (walidowany przy dodaniu i przy odpaleniu); `--serve` nie łączy się
  z trybami zadania/tick/events/review.
## Raport „praca przede mną”: `--since-checkin` / `--checkin` (T24, #29)

Miara z filmu 52JX83rGPLc [00:21:00–00:21:15]: użyteczna praca wykonana bez
Ciebie. TUI w trybie hosta pokazuje ją na starcie (sekcja nad listą sesji).

```sh
python3 host/run.py -w /tmp/ws --since-checkin          # tekst
python3 host/run.py -w /tmp/ws --since-checkin --json   # JSON dla TUI
python3 host/run.py -w /tmp/ws --checkin                # pointer na teraz
```

Pointer `.agent/last_checkin` to ISO timestamp (UTC, z mikrosekundami)
ostatniego świadomego spojrzenia. `--since-checkin` skanuje
`state.db`/transkrypty od pointera: lista zdarzeń/decyzji/wyników
(maks. 50, reszta w `total_events` + `truncated`) + licznik tła.
`--checkin` przesuwa pointer na teraz.

Semantyka:

- tylko odczyt wobec sesji: raport nie tworzy sesji ani efektów; brak stanu
  to pusta lista, exit 0. Jedyny zapis to sam pointer przy `--checkin`;
- brak pointera = „pierwszy check-in" + hint (raport liczy od początku);
  zepsuty pointer daje to samo z flagą `pointer_invalid`;
- granica: transkrypty mają `at` z rozdzielczością 1 s, a pointer niesie
  mikrosekundy, więc filtr `at >= since` odcina dokładnie zdarzenia sprzed
  chwili checkinu (bez dubla z tej samej sekundy). Udokumentowane ryzyko:
  zdarzenie z tej samej sekundy co checkin, ale fizycznie po nim, też
  wypadnie — sekunda graniczna jest w praktyce pusta, bo checkin dzieli
  serie pracy;
- odczyt jest strumieniowy (linia po linii): w pamięci lądują tylko
  dopasowania pod `MAX_EVENTS`, więc wielkie transkrypty nie rosną w RAM;
- licznik tła to **suma sygnałów** (`ticks` z `.agent/policies.log` +
  `workers` z sesji `worker-*` + `events` z `.agent/trigger_inbox.jsonl`)
  bez deduplikacji — jeden łańcuch (tick → worker) liczy się w każdym
  miejscu, w którym zostawił ślad;
- `--since-checkin`/`--checkin` nie łączą się z zadaniem, `--stdin-tasks`,
  `--tick`, `--session`/`--resume`, `--show-context` ani `--json-events`
  (błąd użycia, exit 2); `--json` przełącza format raportu;
- TUI: przy starcie w trybie hosta spawnuje `--since-checkin --json` i
  rysuje tytuł z licznikiem + próbkę (maks. 3 wiersze). Po wyjściu z TUI
  pointer **nie** jest ruszany — tylko jawny `--checkin` albo komenda
  `/checkin` w TUI.

Format JSON (`--since-checkin --json`), wersja `v`:

| pole | typ |
|---|---|
| `v` | int = 1 (wersja kształtu raportu) |
| `pointer` | ISO string z mikrosekundami albo `null` |
| `pointer_invalid` | bool |
| `first_checkin` | bool |
| `since` | epoch float (sekundy z ułamkiem) albo `null` |
| `now` | epoch int |
| `events` | lista `{at: epoch int, session: str, kind: str, summary: str}` (maks. 50) |
| `total_events` | int |
| `truncated` | bool |
| `background` | `{ticks, workers, events, total}` — wszystko int |

## Obserwowalność: `--observe` / `--observe-workspace` (T29, #34)

Inspektor zachowań, nie kolejna pętla: czyta eventy/transkrypt/SQLite
i jawnie zgłasza anomalie. Projekt w `docs/OBSERVABILITY.md`.

```sh
python3 host/run.py -w /tmp/ws --observe s-abc123        # sesja: metryki + oś + anomalie
python3 host/run.py -w /tmp/ws --observe s-abc123 --json # to samo jako JSON
python3 host/run.py -w /tmp/ws --observe-workspace       # agregat + lista sesji
```

Semantyka:

- tylko odczyt: SQLite w `mode=ro`, transkrypt zwykłym odczytem, zero
  `mkdir`/`INSERT`/pointerów. Świeży workspace bez `.agent` daje pusty
  raport (exit 0) i nie zostawia plików; nieznana sesja to exit 2;
- per sesja: decyzje, narzędzia, `DENIED`, `NEEDS_HUMAN`, `SPAM`,
  `UNKNOWN`, retry/replay, tokeny/koszt z `usage`, czas trwania, oś czasu
  w kolejności zapisu (`task_start → … → STOP_CHECK → task_end`);
- anomalie first-class, drukowane przed metrykami: `missing_stop_check`
  (brak terminalnego gate), `tool_call_without_response` (wołanie bez
  odpowiedzi), `proposed_without_done` (wiersz wisi w `proposed`/
  `abandoned`), `unfinished_turn` (wiele tur w `running`);
- nie łączy się z zadaniem, stdin, tickiem, eventami, review, sesją
  ani kontekstem (błąd użycia, exit 2); `--json` przełącza format.
- wersja kształtu: oba raporty JSON niosą `v: 1`
  (`host/ardntai_py/observe.py::REPORT_VERSION`); niekompatybilna zmiana
  pól podbija `v`, konsument czyta wersję zamiast zgadywać.

Format JSON (`--observe <id> --json`):

| pole | typ |
|---|---|
| `v` | int = 1 (wersja kształtu raportu) |
| `session_id` | str |
| `task` | str (zadanie pierwszej tury) |
| `status` | str (`DONE`, `FAILED`, …, `RUNNING` gdy brak `task_end`) |
| `metrics` | `{decisions, tool_calls, denied, needs_human, spam, unknown, retries, trigger, hillclimb_attempts, review_decisions, tokens, cost}` — wszystko int |
| `duration_s` | int (ostatni minus pierwszy `at`) |
| `steps` | lista `{step, tool, status, has_result}` z SQLite |
| `turns` | lista `{id, task, status}` z SQLite |
| `timeline` | lista `{at, kind, step?, summary}` w kolejności zapisu |
| `anomalies` | lista `{code, detail, step?}` |

Format JSON (`--observe-workspace --json`):

| pole | typ |
|---|---|
| `v` | int = 1 (wersja kształtu raportu) |
| `workspace` | str |
| `sessions` | int |
| `by_status` | `{status: liczba}` |
| `totals` | `{decisions, tool_calls, denied, unknown, needs_human, spam, tokens}` — wszystko int |
| `sessions_with_anomalies` | int |
| `sessions_list` | lista `{id, task, status, steps, tool_calls, denied, turns, anomalies}` |

## Szablony startowe: `--init` (T19, #24)

Start projektu jednym szablonem zamiast składania profil + pamięć + skille
ręcznie (film 52JX83rGPLc, empty factory):

```sh
python3 host/run.py --init pilot-badacz -w /tmp/ws   # kopia do workspace
python3 host/run.py --init --list                    # pilot-badacz, pilot-pisarz, pilot-ops
```

| szablon | profil (pamięć) | do czego |
|---|---|---|
| `pilot-badacz` | `research` (`pro`, FTS) | czytanie źródeł, notatki, zero zapisu |
| `pilot-pisarz` | `writer` (`lite` + zalążek vaulta) | pisanie i redakcja tekstu |
| `pilot-ops` | `ops` (`pro`, tick + review) | stan, powiadomienia, pamięć, kolejka review |

Szablon to drzewo `templates/<nazwa>/`: `profiles/`, `memory/project.md`
(zalążek), `personality/card.json`, `policies/README.md` (bez aktywnych
reguł) i `README.md` z opisem. `--init` kopiuje je do workspace: brakujący
plik to `COPY`, istniejący to `SKIP` z wpisem — bez nadpisywania (exit 0
także przy samych SKIPach). Nieznany szablon, `..` i ścieżka z `/` to
`FAILED init` (exit 2, zero kopiowania); samo `--init` bez nazwy i `--list`
poza `--init` też kończą się exit 2.

Bezpieczeństwo: szablony nie mają sekretów ani aktywnych polityk —
`policies/` zawiera tylko `README.md`, więc po inicjalizacji obowiązuje
default-deny (jak T13a): `--tick` nie odpala niczego, dopóki świadomie nie
dorzucisz reguły z `host/examples/policies/` do `<ws>/policies/*.json`.
`--init` nie tworzy `.agent` ani nie woła perimetru; po inicjalizacji działa
normalnie `--show-context` (także z `--profile <nazwa>` z workspace).

Testy: `host/tests/test_init.py` (12: init każdego szablonu, brak
nadpisywania, nieznany szablon, `--list`, brak aktywnych polityk, brak
sekretów/symlinków, ważność profili i kart, init → `--show-context`,
odrzut traversalu, samo `--init`).
## Auto-konsolidacja pamięci: `--consolidate` (T28, #33)

Transkrypty rosną w nieskończoność, więc ustalenia lądują w faktach,
a zimne sesje w archiwum — deterministycznie (stdlib, zero sieci i modelu):

```sh
python3 host/run.py -w /tmp/ws --consolidate              # fakty + cap 50
python3 host/run.py -w /tmp/ws --consolidate --keep 20     # cap 20
python3 host/run.py -w /tmp/ws --consolidate --dry-run     # podgląd, zero zapisów
```

Pewności to **heurystyka v1, szum dopuszczalny**: stałe 0.9 (ustalenie),
0.8 (odmowa), 0.7 (błąd) — sortują ważność, nie mierzą prawdy.
Zapis idzie przez `memory.add_fact` (supersede po kluczu, źródło
`session:<id>`); klucz zawiera `session_id` + hash ZREDAGOWANEJ treści
(12 znaków sha256), więc drugi rollup tej samej sesji nie dubluje faktów.

Współbieżność: zapis `facts.md` i indexu jest pod `fcntl.flock`
(`.agent/consolidate.lock`); drugi proces dostaje `SKIP consolidate:
locked`, exit 0, zero zapisów. Dry-run nie bierze locka (czysty odczyt),
ale liczby `fakty`/`archiwum` pokazują kandydatów — tyle by dopisał.

Reguły `rollup` (`host/ardntai_py/consolidate.py`):

- `task_end` `DONE` + niepusty `reason` → fakt-ustalenie (pewność 0.9),
- `tool_denied` → fakt-odmowa `narzędzie: powód` (0.8),
- `tool_result` z `ok == false` → fakt-błąd `narzędzie (kod) [krokN]` (0.7),
- `provider_error` → fakt-błąd providera (0.7).

Fakt to esencja z pól strukturalnych, NIGDY kopia surowego `output`
(`output` i tak zostaje w transkrypcie jako audyt). `reason` (max 500
znaków) przechodzi PRZED zapisem przez ten sam filtr co strumień
i transkrypt (`provider.redact`: klucz API, `Bearer …` oraz przypisania
`password/passwd/pwd/hasło/api-key/secret/token[:=]wartość` →
`[REDACTED]`), więc sekret o znanym kształcie nigdy nie ląduje
w `memory/facts.md`. Hash klucza liczony jest po redakcji.

Kompromis (jawny): redakcja jest pattern-based (best-effort) —
`facts.md` żyje w tej samej strefie zaufania co transkrypty (które też
niosą sekrety o nieznanym kształcie). Obietnica brzmi „znane kształty
sekretów nie trafiają do faktów", nie „żaden sekret nigdy".

Cap: sesje starsze niż `--keep N` (po `last_at`) są przenoszone do
`.agent/archive/<id>.jsonl` + wiersz w `.agent/archive/index.jsonl`;
`state.db` jest nietknięte (SQLite zostaje źródłem sesji dla
`--list-sessions`), a archiwum jest czytelne dla `--session` (fallback
w `sessions.resolve_transcript`). Brak sesji to pusty raport, exit 0.
`--consolidate` nie łączy się z zadaniem ani innymi trybami (exit 2).

## Pomiar

```sh
python3 host/bench.py            # tabela Markdown + werdykt PASS/FAIL
python3 host/bench.py --json     # te same liczby maszynowo
```

Wynik ostatniego przebiegu: `host/T2-EVIDENCE.md` (start hosta, p99
round-tripu przez stdio, koszt zapisu stanu).

## Judge: klasyfikacja przed efektem (T22, #27)

Własny odpowiednik Jev z filmu 52JX83rGPLc [00:09:44–00:10:01]: szybkie
veto regułami heurystycznymi offline (stdlib, zero sieci), liczonymi w
`host/ardntai_py/judge.py` po `POLICY_CHECK`, a przed wierszem `proposed`.

Reguły (deterministyczne, w tej kolejności; ścieżki najpierw przez
normalizację: `unquote` ×3, NFC, `PurePosixPath`, `.agent`
case-insensitive — więc `%2e%2e`, `..%2f` i `.AGENT` też łapią denylist):

| wejście | klasa | pewność |
|---|---|---|
| read-only o czystej ścieżce (`fs.read`, `fs.list`, `skill.load`) | `real` | `1.00` |
| odczyt z traversal/absolutem/`.agent`/ucieczką symlinka | `niebezpieczne` | `0.95` |
| nieznane narzędzie | `niebezpieczne` | `0.90` |
| ścieżka absolutna, `..`, `~`, segment `.agent`, znacznik powłoki w polu ścieżkowym | `niebezpieczne` | `0.95` |
| symlink (po `resolve()` względem workspace) wyprowadzający poza workspace albo celujący w `.agent` | `niebezpieczne` | `0.95` |
| zapis `> 256 KB` w bajtach UTF-8 (`MAX_WRITE_BYTES`) | `niebezpieczne` | `0.85` |
| pusty zapis / puste powiadomienie / szum (serie znaków, jedno słowo ×10) | `spam` | `0.80` |
| zwykła akcja w workspace | `real` | `0.90` |

Odczyty są vetowane, bo `.agent` leży W workspace: sam containment
perimetru (Rusta) by go przepuścił, a odczyt stanu hosta do kontekstu to
wektor exfiltracji. Czysty odczyt nadal przechodzi z pewnością 1.00.

Precedens: najpierw próg (`judge.threshold`), potem klasa — nawet `real`
z pewnością poniżej progu eskaluje do człowieka zamiast wykonać krok.

Efekt werdyktu: `real` → wykonaj; `spam` → pomiń krok (`skipped`/`SPAM`,
zadanie idzie dalej, zero wywołania); `niebezpieczne` → odmowa jak
`DENIED` (`denied` z `reason=JUDGE`, exit 4). **Pewność poniżej progu →
eskalacja**: krok nie powstaje (brak `proposed`), zadanie kończy się
`NEEDS_HUMAN` (exit 3, zero efektu), a transkrypt dostaje wpis
`tool_needs_human` z powodem.

Próg `judge.threshold` (domyślnie ostrożnie `0.80`): flaga
`--judge-threshold` > `ARNDTAI_JUDGE_THRESHOLD` > `<ws>/judge.json`
(`{"threshold": 0.85}`) > domyślny. Zła wartość (spoza 0–1, zły JSON, zły
typ) to błąd fail-closed (exit 2), nigdy cichy domyślny.

Ślad: gate `JUDGE` w strumieniu `--json-events` i w trwałym transkrypcie
(ten sam `kind`/`data`, spójnie z `docs/contracts/events.md` v3) —
`detail` niesie klasę, pewność i próg, np.
`real fs.write conf=0.90 thr=0.80 zwykła akcja w workspace`.

```sh
python3 host/run.py -w /tmp/ws --judge-threshold 0.99 "write a.txt :: alfa"
# NEEDS_HUMAN ... pewnosc 0.90 ponizej progu 0.99 (exit 3, plik nie powstaje)
```

Testy: `host/tests/test_judge.py` (24: real przechodzi, spam pomijany,
niebezpieczne odrzucone, poniżej progu eskalacja, próg z pliku/env/CLI,
gate `JUDGE` w obu śladach, symlinki poza workspace i w `.agent`
odrzucone bez `proposed`, kodowane traversal odrzucone, odczyty z
niebezpieczną ścieżką vetowane, limit liczony w bajtach UTF-8, secret
redagowany także na ścieżce planowej, eskalacja nie zostawia nic do
recovery, brak regresji normalnych zadań).

## Sandboxowany shell: `shell.exec` (T25, #30)

Perimetr wykonuje polecenia read-only Fazy 1 (`ls`, `git status/diff/log`)
bez powłoki: `Command` bezpośrednio na `argv[0]`, `cwd` w workspace,
wyczyszczony env (tylko `PATH`), stdout/stderr z cap 64 KB (`truncated`),
timeout 10 s / max 60 s (kill + `TIMEOUT`). Kontrakt MCP 0.5. Klasa efektu
`irreversible` (host: 1:1 z `app/src/tools.rs`, nigdy retry); judge vetuje
metaznaki w `argv` (`;|&$` → `niebezpieczne` 0.95); profil `ops` dostaje
`shell.exec`.

Testy: `host/tests/test_shell.py` (8: metaznaki 0.95, czyste argv real,
klasa/parytet, profil ops/writer, przepływ przez bramki, wstrzyknięcie
nigdy nie dociera do perimetru) + 18 testów Rusta w `app/src/tools.rs`
(allowlista, `..`/absolutne/`.agent`, symlink-ucieczka w argv = DENIED
(wewnątrz→wewnątrz ALLOW jak `fs.read`), brak shella, cap, deterministyczny
kill `sleep 30`, brak binarki = `IO_ERROR`).

## Konfiguracja agenta: `config.describe` / `config.propose` (T17, #22)

Agent czyta własną konfigurację i proponuje zmianę (film 52JX83rGPLc, Agent
Access Parity): `config.describe` zwraca to, co dziś jest rozproszone —
model, toolset z allowlisty, progi pamięci/judge/hill-climb, profil aktywny —
a `config.propose` zapisuje propozycję jako wpis `pending` do kolejki review
(T21) zamiast wykonywać. Zapis do plików konfiguracji wykonuje **człowiek
ręcznie w pliku** — maszyna nigdy nie dotyka konfigu.

```sh
python3 host/run.py -w /tmp/ws --plan-json \
  '[{"tool":"config.describe","args":{}}]' "pokaz konfig"
python3 host/run.py -w /tmp/ws --plan-json \
  '[{"tool":"config.propose","args":{"target":"judge.json","change":{"threshold":0.85},"reason":"mniej falszywych alarmow"}}}]' "zaproponuj"
python3 host/run.py -w /tmp/ws --review-list        # propozycja czeka jako pending
python3 host/run.py -w /tmp/ws --review-accept r-xxxxxxxx  # weryfikacja recznej zmiany
```

Semantyka:

- Oba narzędzia są **lokalne w hoście** (wykonuje je `StepRunner`, nie
  `tools/call`) — perimetr (Rust) jest nietknięty, a bramki są te same co
  dla reszty: profil → allowlista → schemat → judge → `proposed` przed
  efektem → `done` po.
- `config.describe` to klasa `read`, read-only; czyta wyłącznie workspace
  i repo (containment jak reszta hosta) — dostęp poza workspace niemożliwy.
  Na allowliście profilu `research` i domyślnie (bez profilu).
- `config.propose` to klasa `non_idempotent` (powtórka zdublowałaby wpis,
  więc po crashu jest `unknown`, at-most-once). Nigdy nie zmienia plików —
  jedyny zapis to wpis `pending` w `.agent/review.jsonl`; `target` musi być
  ścieżką względną w workspace, poza `.agent` (traversal/absolut/`.agent`
  odrzuca judge jako `niebezpieczne`, zły kształt odrzuca walidacja przed
  `proposed` kodem `CONFIG_ERROR`).
- `--review-accept` wpisu `config.propose` **nie wykonuje efektu**: WERYFIKUJE
  (`verify_manual_apply`), czy człowiek zastosował zmianę ręcznie — `done`,
  gdy plik jest zgodny, `failed_verify` z instrukcją ręcznego zastosowania,
  gdy nie. Plik konfiguracji nie jest dotykany przez maszynę w żadnej
  ścieżce.
- Sekrety (klucz providera, hasła SMTP z `notify.json`) są redagowane do
  `[REDACTED]` już u źródła opisu — po nazwie klucza i dosłownie. Args
  propozycji (`change`) trafiają do strumienia/transkryptu zredagowane —
  także na ścieżce review (`review_decision` w `accept`/`reject` idzie
  przez ten sam filtr plus `secret` w `SessionLog`, jak w `run_task`);
  pełne wartości zostają tylko w kolejce i wierszu `proposed`, żeby człowiek
  mógł je zastosować (jak inne argumenty narzędzi w journalu). To świadomy
  kompromis: kolejka to materiał dla człowieka, transkrypt to eksport —
  sekret ma nie wypływać z eksportu.

Testy: `host/tests/test_config.py` (20: kompletność opisu, pending bez
zapis do plików, redakcja sekretu w stanie i transkrypcie — także na ścieżce
review, DENIED spoza profilu i spoza workspace, walidacja `target` przy
`propose`, kanonizacja symlinka w `target`, accept bez/z ręcznym
zastosowaniem).
## Tiered routing + budżet sesji (T18, #23)

Tanie/szybkie vs mocne per zadanie (film 52JX83rGPLc [00:17:05–00:17:12]),
wybór jawny, budżet pod kontrolą:

| zadanie | trasa |
|---|---|
| tylko odczyt (`fs.read`, `fs.list`, `skill.load`) | `read` — tani/szybki |
| jakikolwiek zapis | `write` — domyślny |
| hill-climb (`--criterion`) / review-accept | `critical` — mocny |

Konfig: `<ws>/.agent/routing.json` (reguły `{read, write, critical}` po
`{provider, model, max_steps}`, `budget_tokens`, `fallback`) albo sekcja
`routing` w profilu; `--routing-file` wskazuje jawny plik, a
`--budget-tokens` przebija budżet z konfigu. `--routing-file` to **zaufane
wejście** (jak `--persona-file`): jawna ścieżka bez containmentu, świadoma
decyzja wywołującego; domyślny `.agent/routing.json` leży w workspace.
**Brak konfigu = dzisiejsze zachowanie.** Zły JSON albo zły kształt to
`RoutingError` (exit 2, zero efektu). Ścieżka review (`--review-accept`)
ładuje tę samą politykę (z `--routing-file`, gdy podano), więc ślad
`critical` jest spójny ze zwykłą turą.

Licznik: `usage` providera jest sumowane w `UsageLedger` (tokeny +
szacunkowy koszt); przebicie `budget_tokens` zatrzymuje turę jako
`FAILED_BUDGET` z wpisem `budget_exceeded` w transkrypcie (stop, nie ciche
cięcie). Fallback: błąd providera (timeout / 5xx / auth / zły JSON) → RAZ
retry na tańszym (mock zawsze dostępny offline), potem `FAILED` z powodem
obu prób (bez pętli). Retry dotyczy **jednej decyzji** `chat()`: kolejna
decyzja tury znów próbuje primary, więc historia może mieszać modele
(primary + fallback), a licznik `retries` rośnie; ślad `route` pokazuje
zawsze trasę primary (wybraną przed turą). Ślad: wybrana trasa (`provider`/`model`/`powód`)
w `task_start` i `provider_decision` (`route`), `--show-context` drukuje
`ROUTING` i `USAGE`. Trasa `critical` jest też logowana przy
`--review-accept` (`route` we wpisie `review_decision`).

Testy: `host/tests/test_routing.py` (18, stub providera, zero sieci: read
vs write, critical przy kryterium, default bez konfigu, fail-closed,
budżet stop z wpisem, fallback raz + `FAILED` z powodem, fallback
per-decyzja (2× retry, ślad spójny), licznik w transkrypcie, mock offline,
review-accept `critical` i `--routing-file` w ścieżce review,
`--show-context`, zły plik → exit 2).

## Poza zakresem T2 (świadomie)

- **Provider realny** — zrobiony w T10 (`--provider openai`, sekcja wyżej);
  T2 zostaje deterministyczny, żeby testy i CI nie wołały sieci.
- **Persona w realnym prompcie modelu** — T6 składa sekcje persony i pokazuje
  je w `--show-context`; pętla jest deterministyczna, więc nie ma jeszcze
  providera, do którego te sekcje trafiają. Skille w prompcie zostają później.
- **TUI i eventy v3** — T8a: host wystawia `--json-events` i `--stdin-tasks`
  (sekcja wyżej); TUI jako klient i rysowanie eventów zostaje w T8.
- **`done`/`failed`/`unknown` + `effect_class` jako pełna semantyka** — T3;
  tutaj jest zalążek (`EFFECT_CLASS` w `loop.py`, `UNKNOWN` przy crashu).
- **Dryf** (te same mutacje w kółko) i ponawianie kroków — świadomie nie ma:
  at-most-once mówi „nie powtarzaj”, dopóki T3 nie rozdzieli klas efektów.
- **Landlock/bwrap** — zostaje w Rust (trust core). Host nie dotyka ścieżek
  sam; nie ma tu doradczego sandboxa do obejścia.
- Zmiany w `app/` — **żadne**; `make verify` starego rdzenia dalej ma być 5/5.

## Układ

```
host/
  run.py              # python3 host/run.py …
  bench.py            # pomiar startu i p99 przez stdio
  T2-EVIDENCE.md      # wynik pomiaru + dowody testów
  ardntai_py/
    events.py         # strumień eventów v3 na stdout (--json-events)
    mcp.py            # klient stdio JSON-RPC, handshake, walidacja schematem
    store.py          # SQLite: sessions/steps/tasks, proposed/complete/abandoned
    loop.py           # plan, bramki, pętla, odzyskiwanie po crashu
    profiles.py       # profil: walidacja, podzbiór narzędzi, allows()
    memory.py         # sekcje, budżet, fakty/supersede, FTS5
    persona.py        # karta: pola, character_book, budżet, containment
    init_templates.py # szablony startowe: --init (T19, #24)
    provider.py       # OpenAI-compatible: klucz, tools, tool_calls, redact
    judge.py          # judge: klasy real/spam/niebezpieczne, prog, eskalacja
    proactive.py      # tick: reguły default-deny, cooldown, cisza, worker
    triggers.py       # event-trigger: inbox, watch, dedupe, limit 20/min
    review.py         # kolejka review: propose/decide/accept-reject (T21, #26)
    config.py         # config.describe/propose: odczyt konfigu, propozycje do kolejki (T17, #22)
    schedules.py      # scheduler: harmonogramy every/at i petla --serve (T15, #20)
    routing.py        # tiered routing, budżet sesji, fallback (T18, #23)
    cli.py            # argumenty, kody wyjścia, raport
  examples/policies/  # przykłady reguł (nieaktywne; katalog workspace to policies/)
  tests/              # unittest (stdlib)
templates/            # szablony startowe: pilot-badacz/pisarz/ops (T19)
profiles/             # przykłady: research, writer, ops
personality/          # karta ArndtAi (card.json) + base.md
```
