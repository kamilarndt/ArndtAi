# Tryb TUI

`ardntai tui` (albo `ardntai --tui`) otwiera pełnoekranowy ekran w terminalu.
Bez zadania startuje na **liście sesji** (odpowiednik dashboardu Grok Build);
z zadaniem w argumencie — od razu na ekranie sesji z wpisanym zadaniem.

Wzorzec i mapowanie plików oryginału: `docs/re/grok-build-tui.md`.
Port czytany z lokalnego klonu `reference/grok-build` (commit `2bdd1d6`).

## Ekran startowy — lista sesji

```
~/p/ArndtAi/app                       ◆ 4 gotowe │ ◆ 1 błąd
+ Nowa sesja                              Filtr: wszystkie  /
▾ Gotowe 4 ───────────────────────────────────────────────────
▏ ◆ write raport.txt :: alfa; read                       1m
▏   Wrote raport.txt
▾ Błąd 1 ─────────────────────────────────────────────────────
  ◆ write a.txt :: x; read a.txt            failed        1m
    FAILED_BUDGET  budzet krokow wyczerpany (1)

  ╭────────────────────────────────────────────────────────────╮
  │❯ Nowe zadanie… (Enter startuje, n nowa sesja)              │
  ╰────────────────────────────────────────────────────────────╯
↑↓: wybor  │  Enter: otworz  │  n: nowa sesja  │  /: filtr  │  Esc: wyjscie
```

Dane: wyłącznie `.agent/sessions/*.jsonl` i `.agent/resume` — żaden wiersz nie
jest zmyślony. Pusty katalog pokazuje „Brak sesji w .agent/sessions”.

Wiersz sesji (3 linie, jak `dashboard/row.rs` + `row_title.rs` + `row_activity.rs`):

| element | skąd |
|---|---|
| znacznik `▏` + ikona stanu (`◆` / `◇` / spinner) | `RowState` |
| tytuł | pierwsze `task` (30 znaków) albo `Nowa sesja #<id>` |
| ` · subtitle` przygaszony | gałąź gita, gdy jest |
| badge `worktree`, `needs-input`, `failed` | tylko gdy prawdziwe |
| wiek po prawej (`1m`, `2h`) | ostatni event |
| druga linia | ostatnie narzędzie / ostatnia myśl / `Pending: …`; bez aktywności — liczniki |
| trzecia linia | oddech (`ROW_HEIGHT = 3`) |

Nagłówek: gałąź, badge `worktree`, ścieżka skrócona (`~/…`), po prawej liczniki
niezerowych stanów. Drugi wiersz: `+ Nowa sesja` i `Filtr: <stan>  /`.
Wszystko z paddingiem 2 kolumn (`HEADER_OUTER_HPAD`, `LIST_OUTER_HPAD`).

Grupy w kolejności: czeka na Ciebie → w toku → bezczynna → gotowe → błąd.

## Ekran sesji

```
ArndtAI · offline (mock)      sesja 17945827 · krok 6/12      screenshot-ws
  ...scrollback z akcentem ┃ po lewej...
  ◆ Read notatka.txt   +18 B
    ArndtAI TUI działa
  ┃ Run fs.read  (wiersz tury, tylko gdy leci tura)
  ╭─────────────────────────────────────── zadanie ─╮
  │❯ Zadanie dla ArndtAI…                            │
  ╰──────────────────────────────────────────────────╯
kroki 6/12 · narzedzia 4 · odmowy 1 · DONE     offline (mock) · pamiec lite
Enter: send  │  Ctrl+L: clear  │  PgUp/PgDn: scroll  │  Ctrl+C: quit
```

Bloki scrollbacku (znaki z `scrollback/blocks/*`): `❯` zadanie, `◆ Thought`,
`◆ Czasownik ścieżka` (w toku — akcent `┃`, puls), `✓`/`✗` wynik pod nagłówkiem
w tym samym miejscu, `+N B` rozmiar, `·` magazyn. Dla `fs.write` dochodzi blok
`diff`: numer linii i treść na tle `diff_insert_bg` (nowy plik = same wstawienia).

Geometria pionowa z `AgentViewLayout::compute`:

| element | wysokość |
|---|---|
| górny pasek | 1 |
| scrollback | `Min(5)`, resztę zabiera |
| wiersz tury | 1 + 1 wiersz odstępu (tylko gdy tura leci) |
| odstęp promptu | 1 (0 na krótkim terminalu) |
| composer | `2 + wiersze tekstu`, min 3, maks. połowa ekranu |
| dolny status | 1 |
| podpowiedzi | 1 |

## Zwijanie przy małym terminalu

- `≤ 20` wierszy (`AUTO_COMPACT_MAX_ROWS`) — tryb kompaktowy: bez pionowego
  marginesu, padding boczny 1 kolumna.
- `≤ 16` wierszy (`SHORT_TERMINAL_ROWS`) — najpierw znika wiersz tury, potem
  odstęp promptu; scrollback, composer i pasek statusu zostają.
- `< 40` kolumn (`MIN_DASHBOARD_WIDTH`) — wiersz listy traci badge i subtitle,
  wiersz akcji zwija się do `+ nowa` i `/ <filtr>`, środek górnego paska znika
  przed nachodzeniem na boki. Żaden tekst nie wychodzi za ekran.

## Klawisze

Lista sesji:

- `↑` / `↓` — wybór wiersza (gdy pole nowego zadania jest puste).
- `Enter` — wejście w zaznaczoną sesję; z wpisanym tekstem — nowa sesja z tym zadaniem.
- `n` — nowa sesja.
- `/` — filtr: wszystkie → błędy → w toku.
- `Esc` — wyjście z programu.
- Pisanie w polu na dole (litery, `Backspace`, strzałki, `Home`/`End`).
  Skróty `n` i `/` działają tylko przy pustym polu, żeby nie zjadały liter.

Sesja:

- `Enter` — wyślij zadanie do pętli (`agent::run`).
- `PgUp` / `PgDn` — przewijanie historii; `PgDn` do końca wraca do „na żywo".
- `Up` / `Down` — historia wpisanych zadań.
- `Esc` — powrót do listy sesji.
- `Ctrl+L` — czyści scrollback (transkrypt zostaje na dysku).
- `Ctrl+U` — czyści wpisane zadanie.
- `Ctrl+C` / `Ctrl+D` — wyjście.
- Kółko myszy przewija scrollback.

### Wklejanie i composer wielolinijkowy (T33)

- Terminal dostaje `EnableBracketedPaste`: wklejka przychodzi jako jedno
  zdarzenie `Event::Paste` (także wielolinijkowa), zamiast serii klawiszy.
  Bez tego terminal zamieniałby każdą nową linię wklejki w osobny `Enter`.
- Cała wklejka trafia do bufora composera jako tekst: `\n` w paste to NIE
  `Enter` (zero submitów, zero interpretacji komend). Bufor trzyma wiele
  linii; composer rośnie do połowy ekranu, siatka łamie akapity jawnie.
- Wysyłka spłaszcza nowe linie do spacji (`submit_text`): stdin hosta
  (`send_task` pisze jedną linię) i rejestr komend są liniowe. Zadania
  jednolinijkowe bez zmian. `/quit` we wklejce nie ubija — dopiero jawny
  `Enter` wykonuje komendę z pierwszej linii (jak wpisane ręcznie).
- Bufor to zwendoriowany widget `xai-ratatui-textarea` (path-dep
  `third_party/ratatui-textarea`, jak markdown w T30): tekst, kursor i undo
  należą do widgetu. Klawiszologia bez zmian (Enter submit, Ctrl+C/Ctrl+D,
  historia, `/` komendy); rysowanie idzie starym `draw_prompt`, więc kontrakt
  wizualny nie zmienia się ani o piksel (5 zrzutów 0 px diff vs main).
  Różnice tylko tam, gdzie bufor jest nowy: `Home`/`End` to początek/koniec
  linii logicznej (przy jednej linii jak dawniej), `Backspace`/`Delete`
  kasują po grafemach (emoji/ZWJ jako całość), `Ctrl+U` czyści wszystko,
  a `Ctrl+Z` cofa / `Ctrl+Y` (albo `Ctrl+Shift+Z`) ponawia na stosie undo
  widgetu — we wszystkich trzech polach (powitalne, lista, sesja).
- Szerokości ekranowe w inpucie (`unicode-width`, jak scrollback w T30):
  CJK/emoji liczą się jako 2 kolumny w siatce composera, pozycji kursora
  i polu listy (wcześniej kursor rozjeżdżał się przy szerokich znakach).
  Dla ASCII matematyka jest identyczna jak dawniej.
- Przy otwartym modalu (`ask`, szukanie, `/model`, `/settings`, `/skills`)
  wklejka jest ignorowana — modal zjada klawisze, tak samo jak przy pisaniu.

### Odświeżanie hosta w tle (T33)

Koniec tury hosta (`summary`) nie woła już `host/run.py --list-sessions`
i `--since-checkin` synchronicznie na wątku UI (razem ~250 ms blokady
pętli zdarzeń). Zamiast tego `finish_host_turn` tylko podnosi flagę, a `poll`
startuje wątek roboczy i odbiera wynik kanałem (`request_refresh` /
`poll_refresh`); błąd hosta zostawia starą listę, jak dawniej. Jawne akcje
użytkownika (wejście w modal, `n`, `/checkin`) dalej odświeżają synchronicznie.
Naprawione przy okazji: `Enter` z tekstem na dashboardzie otwiera sesję
Z tym zadaniem (przedtem wpisany tekst ginął po cichu — docs mówiły inaczej).

## Jak to jest podłączone

TUI nie ma własnej pętli: woła `agent::run`, a `context::Session::event`
oprócz zapisu linii do `.agent/sessions/<id>.jsonl` wysyła tę samą linię do
sinku TUI (`context::set_event_sink`). Kontrakt `docs/contracts/events.md`
i format JSONL zostają bez zmian — to ten sam strumień, tylko z drugim
konsumentem. Lista sesji tylko czyta te pliki.

Dlatego działają bez zmian: bramki (allowlista, scope guard, dryf), budżet
kroków, SQLite + recovery, outbox `notify.send` i `--provider mock`.
Tryb `--host` (T8b, poniżej) podmienia źródło eventów na hosta Pythona.

## Tryb `--host`: TUI jako klient hosta Pythona (T8b)

`ardntai tui --host` uruchamia hosta (`host/run.py`) i rysuje jego eventy
w tym samym UI. Bez `--host` zostaje domyślny rdzeń Rust — nic się nie zmienia.

```sh
ardntai tui --host --provider mock -w /tmp/ws   # offline, plan deterministyczny
ardntai tui --host                              # host domyślnie --provider openai
ARNDTAI_HOST_CMD="python3 /tmp/moj-host.py" ardntai tui --host
```

Komenda: `--host-cmd "<komenda>"` albo `ARNDTAI_HOST_CMD` (tokeny rozdzielone
spacją) → domyślnie `python3 host/run.py` **tylko z katalogu bieżącego**
(inne położenie wymaga jawnej komendy). Host dostaje
`-w <workspace> --json-events --stdin-tasks --provider <p> --max-steps <n>`;
brak `--provider` znaczy `openai` (mock: `--provider mock`).
`--host-cmd`/`ARNDTAI_HOST_CMD` dzieli komendę po spacjach, bez shella i
cudzysłowów — ścieżka ze spacją wymaga wrappera (np. skryptu `.sh`).

TUI czyta stdout liniami jako `{at,kind,data}` — ten sam format co
`docs/contracts/events.md` v3 i ten sam `handle_event`, który rysuje sesję
Rust. Dlatego bloki, markdown i liczniki działają bez drugiego renderera,
a bramki zostają wyłącznie po stronie hosta (TUI ich nie duplikuje).

- `Enter` w composerze wysyła linię zadania na stdin hosta; `summary` kończy
  turę, a host czeka na kolejne zadanie w tym samym workspace.
- `/quit`, `Ctrl+C` i koniec terminala zamykają stdin i zabijają proces.
- Brak `python3`/hosta to wpis `Error` w scrollbacku i komunikat w toaście,
  nie panic. EOF w trakcie zadania kończy turę błędem; następne zadanie
  uruchamia nowy proces (stan jest w `.agent/state.db`).
- `tool_result_unknown` (v3) rysuje się jak błąd z powodem
  (`crash_before_result` / `effect_may_have_happened`), bez powtórki kroku.

### Sesje hosta i wznowienie (T8c)

- Przy starcie TUI w trybie `--host` woła `host/run.py -w <ws>
  --list-sessions --json` (ta sama komenda co `--host-cmd`). Lista pokazuje
  sesje hosta z `.agent/state.db` i `.agent/transcripts`, od najnowszej;
  po każdym `summary` jest odświeżana, bez restartu TUI.
- Druga linia wiersza ma rozdzielone liczniki: `kroki N` to decyzje modelu
  (`provider_decision`, także `finish` i decyzje bez tekstu — w replayu
  dostają syntetyczną myśl `plan: <tool>`), `narzedzia M` to wywołania
  narzędzi. Dzięki temu rozmowa bez narzędzi nie kończy się mylącym
  `DONE · kroki 0`; stopka hosta ma ten sam podział
  (`kroki N · narzedzia M`).
- `Enter` na wierszu wznawia sesję: TUI zamyka stary proces hosta, odtwarza
  historię z `.agent/transcripts/<id>.jsonl` (`task_start`,
  `provider_decision`, `tool_*`, `task_end`) do scrollbacku i następny spawn
  dostaje `--session <id>`. Kolejne zadania w tym oknie kontynuują ten sam
  `id` i numer kroków (`<id>-2`, `<id>-3`, … w `tasks`).
- `n` (nowa sesja) zamyka proces przywiązany do starej sesji, więc pierwsze
  zadanie zaczyna nowy `id`.

### Kolejka review: `/review`, `/accept`, `/reject` (T21, #26)

W trybie `--host` TUI pokazuje kolejkę propozycji hosta i zbiera decyzje —
sama nie wykonuje niczego, efekt dzieje się w hoście:

- `/review` — lista wpisów `.agent/review.jsonl` (id, status, narzędzie, args),
- `/accept <id> [powód]` — host wykonuje zamrożone `{tool, args}`
  (apply → verify → save); wynik wraca do scrollbacku,
- `/reject <id> [powód]` — odrzucenie bez efektu, z wpisem w transkrypcie.

Poza trybem `--host` komendy tłumaczą, że kolejka wymaga hosta. Szczegóły
semantyki (statusy `pending`/`done`/`failed_verify`, brak ponowień,
tick z `"review": true` zamiast workera): `host/README.md`.

### Sekcja „praca przede mną" i `/checkin` (T24)

Miara z filmu 52JX83rGPLc [00:21:00–00:21:15]: użyteczna praca wykonana bez
Ciebie. Przy starcie w trybie `--host` TUI woła `host/run.py -w <ws>
--since-checkin --json` (ta sama komenda co `--host-cmd`) i rysuje nad listą
sesji sekcję: tytuł z licznikiem (`N zdarzeń · w tle M (tick T · worker W)`)
+ próbkę do 3 zdarzeń od pointera `.agent/last_checkin`. Brak pointera =
„pierwszy check-in" + hint. Na niskim ekranie sekcja znika pierwsza;
po każdej turze hosta i po `/checkin` jest odświeżana bez restartu TUI.

Po wyjściu z TUI pointer **nie** jest ruszany. Przesuwa go tylko jawne
pokwitowanie: `python3 host/run.py -w <ws> --checkin` albo komenda `/checkin`
w TUI (tylko tryb hosta; w rdzeniu daje hint). Pointer niesie mikrosekundy,
więc zdarzenia sprzed checkinu z tej samej sekundy nie dublują się w raporcie;
błąd hosta (zły host-cmd, zły JSON) daje sekcję pierwszego check-inu z hintem,
nigdy fałszywe zera. Szczegóły raportu (wersja `v`, tabela pól, suma sygnałów,
odczyt strumieniowy): `host/README.md` („praca przede mną").

Ograniczenia trybu hosta:
- historia odtwarzana jest jako tekst: `provider_decision` daje assistantowi
  `thought`, a `tool_result` wraca jako `[OBSERVATION]` w wiadomości `user`.
  Transkrypt nie zapisuje `tool_call_id` ani treści finalnej odpowiedzi, więc
  provider dostaje wierny, ale tekstowy przebieg rozmowy (bez natywnych
  `tool_calls` z historii),
- `/model`, `/settings` (tryb zgód), `/skills` i `/skill` dotyczą rdzenia;
  host bierze profil/personę z własnej konfiguracji (`--profile`, `--persona`),
- bramka zgód `ask` nie jest podłączona do hosta — host ma własne bramki,
- nagłówek pokazuje `host · <provider>` zamiast modelu; `/export` i `/copy`
  działają z tego, co widać w scrollbacku.

Narzędzia perimeteru: `fs.read`, `fs.write`, `fs.append`, `notify.send`.
Detektor dryfu liczy tylko mutacje (`fs.write`, `fs.append`, `notify.send`);
`fs.read` nie wchodzi do okna i nie może wywołać odmowy — odmowę dla odczytu
daje wyłącznie scope guard.

## Zrzuty ekranu

- `ardntai --screenshot plik.png` — ekran sesji (demo, 120 klatek) → 960×608.
- `ardntai --screenshot-list plik.png` — ekran listy na prawdziwych sesjach
  z `.agent/sessions` bieżącego workspace'u → 960×608.
- `ardntai --screenshot-host plik.png` — snapshot kontrolny trybu `--host`:
  prawdziwy proces hosta Pythona z `--provider mock`, zadanie `write a.txt ::
  alfa; read a.txt`, workspace jednorazowy (`app/shots/t8b-host-tui.png`).
  To dowód wizualny, nie bramka — nie jest uruchamiany w `CHECK` G50.

Oba rysują do bufora, zamieniają znaki na piksele i zapisują PNG. Nie dotykają
terminala, nie otwierają okna i nie zabierają fokusu; kończą się po zapisie.
Workspace zrzutu sesji jest jednorazowy i usuwany.

## Bez terminala

Gdy stdin/stdout nie jest terminalem (rura, CI), `ardntai tui` nie rysuje
ekranu: z zadaniem w argumencie robi zwykły przebieg liniowy, bez zadania
wypisuje instrukcję i kończy się kodem 0.

## Ograniczenia tej rundy

- Markdown w scrollbacku renderuje `app/src/markdown.rs` na zwendoriowanym
  pipeline (T30, #35): struktura dokumentu z `pulldown-cmark` 0.13
  (`third_party/markdown-core`), kolorowanie kodu `syntect` 5.3
  (`third_party/markdown`, motyw `tokyo-night.tmTheme`, zakresy mapowane na
  czterokolorową paletę `groknight`: słowo kluczowe, string, liczba,
  komentarz; nieznany język i blok bez języka to zwykły tekst, nigdy panic),
  szerokości ekranowe z `unicode-width` 0.2 (CJK/emoji = 2 kolumny).
  Ramka kodu trzyma obie krawędzie także poniżej 40 kolumn, a treść komórek
  tabeli zawija się do szerokości ekranu zamiast ucinać z `…`.
  Mermaid leci zwykłym blokiem kodu; LaTeX zostaje dosłownym `$…$`.

- Brak procentu kontekstu w wierszu listy: transkrypt nie zapisuje użycia
  kontekstu, a zmyślona liczba byłaby gorsza niż brak.
- Brak peeku/podglądu sesji, worktree pickera, modalów i kolejki promptów —
  to panele oryginału bez odpowiednika w ArndtAi.
- Mermaid w scrollbacku leci zwykłym blokiem kodu (bez diagramu); kontrakt
  daje tekst.
- Jedna paleta (`groknight`), bez przełączania motywów.
- Brak zaznaczania i wyszukiwania tekstu w scrollbacku.
