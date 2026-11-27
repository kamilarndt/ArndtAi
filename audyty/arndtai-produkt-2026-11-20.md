# Audyt produktowy ArndtAi — 2026-11-20

Audyt na jawne polecenie Kamila: „sprawdź i dokonaj krytycznego audytu, patrz na niego
jako osobny produkt, nie jako uzupełnienie naszego harnessu".
Audytor: budy. Wszystkie liczby poniżej zmierzone tego dnia komendami na żywo,
nie przepisane z dokumentów projektu. Dokumenty projektu traktowane jako hipotezy.

## Werdykt jednym zdaniem

Inżyniersko to solidny, przetestowany prototyp z jednym naprawdę wyróżniającym mechanizmem
(niepowtarzanie kroków po crashu), ale jako osobny produkt to dziś etap 0: zero dowodów,
że ktokolwiek tego chce, brak licencji (prawnie nikt nie może tego użyć), i zestaw narzędzi
za wąski, żeby konkurować z darmowymi agentami od kodu.

ETAP jako produkt: 0 z 5 kroków przed sprzedażą (licencja, użytkownicy, dystrybucja,
cena, potwierdzony popyt — żadnego nie ma).
ETAP jako inżynieria: większość zadeklarowanego zakresu stoi i przeszła na żywo.

## Co sprawdziłem sam (komenda → wynik)

| sprawdzenie | komenda | wynik |
|---|---|---|
| testy | `cargo test` w `app/` | 264 unit + 29 integration = 293, 0 failed, exit 0 — zgodne z docs |
| bramka pełna | `make verify` | 5/5 (build, testy, demo, security, durability), exit 0 |
| demo | `ardntai demo` | 47/47 sprawdzeń, exit 0 |
| realny przebieg | mock, scratch workspace | `write a.txt :: alfa; read a.txt` → DONE, 3 kroki, 2 narzędzia, exit 0 |
| wznowienie | `ardntai --resume "append a.txt :: beta"` | krok 3 dopisany do TEJ SAMEJ sesji (1795164614), plik = `alfabeta`, exit 0 |
| trwały stan | odczyt `.agent/state.db` | sessions=1, steps=3 (wszystkie `done` z wynikami), outbox=0 |
| GitHub na żywo | API, 2026-11-20 | 0 gwiazdek, 0 forków, 0 issues, 0 obserwujących; repo utworzone 2026-11-19 |
| release | API releases | v1.0.0 (2026-11-20 08:37 UTC), 1 plik (linux-x86_64, 2,0 MB), **0 pobrań** |
| licencja | API + `ls LICENSE*` | **BRAK** (license: None) |
| waga kodu | `wc -l app/src/*.rs` | 23 569 linii: interfejs 49% (11 434), rdzeń 43% (10 074), reszta 9% |
| historia | `git shortlog` / tagi | 45 commitów w 2 dni (19–20 lis), v0.1.0 → v1.0.0 w ~18 h |
| eval suite | `ls evals/cases/` | 3 przypadki, provider mock |
| powiadomienia | kod `app/src/tools.rs:780-830` | dopisuje linię do `.agent/outbox/notifications.log` + wpis do tabeli outbox w tej samej transakcji; status `queued`; **żaden konsument tego nie dostarcza na zewnątrz** |
| web UI | `app/web/serve.py` | ma `POST /api/run` i `/api/stop` (sterowanie), bind 127.0.0.1 — README twierdzi „tylko odczyt" |

Nie sprawdzałem sam (wymaga klucza API): `scripts/live_test.py` (docs deklarują 8/8
na żywym modelu) oraz realne zadania na prawdziwym modelu poza jednym udokumentowanym
przebiegiem (`mimo-v2.6-flash`, 3 kroki, plik `one.txt` = `alfa`, transkrypt w `app/shots/`).
To deklaracja projektu, nie mój dowód.

## Mocne strony (zweryfikowane)

1. **Niepowtarzanie po crashu — flagowy mechanizm, działa.** Trzy testy na prawdziwym
   SIGKILL w `app/tests/cli.rs` (przeszły w moim przebiegu) + mój żywy test wznowienia:
   krok `done` wraca z wyniku, efekt nie jest powtarzany, nowa tura liczy kroki dalej.
   To jest realna, obronialna cecha — większość agentów tego nie ma.
2. **Bezpieczeństwo przemyślane, nie dekoracyjne.** Ścieżki kanonikalizowane i porównywane
   z korzeniem oraz z `.agent`, symlink na zewnątrz odrzucany (jest test), zapis atomowy
   (`create_new` + `O_NOFOLLOW` + `rename`), limit 1 MB, klucz API nigdy w argv
   (`curl --config`, plik 0600), web tylko na 127.0.0.1, jeden pisarz na workspace
   (`run.lock`), reguły proaktywne default-deny, 3 odmowy z rzędu → FAILED_STALLED.
3. **Trwały stan i audyt.** SQLite WAL + transkrypty JSONL, zamrożone kontrakty
   (`docs/contracts/mcp.md`, `events.md`), powiadomienie i status kroku w jednej transakcji
   (`store.rs:454 complete_with_outbox`) — spójność nawet przy crashu.
4. **Dyscyplina dowodów.** `GATES.md` z hashami, `checks/` z logami, `make verify`
   w pre-commit, pre-push i GitHub Actions (badge zielony, run 44702648228).
   Jak na projekt solo-agentowy to poziom powyżej średniej.
5. **Mały, tani rdzeń.** 6 zależności Cargo, brak stosu HTTP (provider woła `curl`),
   binarka 2 MB. Pamięć ultra ma czytelnika I generator grafu (`consolidate`) —
   dawna atrapa „graph.md czytany, nikt nie generuje" została domknięta.

## Ryzyka i dziury (ważone mocniej niż zalety)

1. **Zero popytu, zero dystrybucji.** 0 gwiazdek/forków/pobrań, repo ma 1 dzień.
   Brak licencji = prawnie nikt nie może tego użyć, skopiować ani współtworzyć.
   README tylko po polsku = rynek ograniczony do polskojęzycznych. Nie ma ceny,
   strony produktu ani kanału dotarcia. Pytanie „kto poza tobą tego użyje/zapłaci"
   nie ma dziś żadnej odpowiedzi — a to ono rozstrzyga o racji bytu produktu.
2. **Powiadomienie to kolejka bez dostawcy.** `notify.send` zapisuje do lokalnego logu
   i tabeli i zwraca `queued`. Nic tego nie wysyła (brak webhooka, maila, powiadomienia
   pulpitu), nic nie opróżnia kolejki. README obiecuje „wysyła powiadomienie" —
   produktowo pętla wartości nie domyka: agent „powiadamia" do pliku, którego nikt nie czyta.
3. **Za wąski zestaw narzędzi na realną pracę.** 6 operacji: czytanie/pisanie/dopisywanie
   plików, powiadomienie-do-logu, ładowanie skilli, ingest do vaulta. Bez shella, bez
   uruchamiania programów, bez gita, bez sieci. Nie uruchomi testów, nie naprawi kodu
   inaczej niż pisząc tekst, nie zrobi researchu. Wobec Claude Code / OpenCode / aider
   (darmowe, shell + git + web, ogromne ekosystemy) to nie konkurent — to znacznie węższa
   kategoria „urzędnika plikowego".
4. **Wersja 1.0.0 po 2 dniach i 45 commitach to liczba marketingowa, nie dojrzałość.**
   Dla obcego użytkownika to sygnał ostrzegawczy, nie zaufania. Dokumenty są wewnętrznie
   sprzeczne: README „web tylko czyta" vs `serve.py` ze sterowaniem; README „bez CI
   po stronie GitHuba" vs działający badge i sekcja CI; nagłówek „Znane ograniczenia (v0.1)"
   przy wersji 1.0.0; BIG-PICTURE „brak repo git, 984 MB" vs 45 commitów.
   Pierwsze wrażenie obcego = chaos, choć kod jest poukładany.
5. **Repo wygląda jak warsztat agenta, nie sklep produktu.** W drzewie publicznym:
   `build-activity.log` (53 KB), `inbox/build-progress.json`, `investigation.cany/`,
   `capture/`, kilkanaście zrzutów PNG w `app/shots/`, materiał wejściowy speców.
   Do tego katalog główny miesza materiał Craft Anything z aplikacją (`app/`).
   Kupujący/obcy developer widzi bałagan zanim zobaczy wartość.
6. **Eval gate to smoke test, nie pomiar jakości.** 3 przypadki na atrapie providera
   sprawdzają pętlę, nie to, czy prawdziwy model robi zadania dobrze. Pass^k na 3 przypadkach
   brzmi poważnie, ale dowodzi niewiele. Dowodów na żywym modelu jest cienko:
   1 udokumentowane zadanie + deklarowane 8 scenariuszy (niesprawdzone przeze mnie).
7. **Dystrybucja jednoplatformowa.** Tylko linux-x86_64 tarball, bez podpisu binarki,
   bez auto-update, bez Windows/Mac. Budowa ze źródeł wymaga Rusta. Na produkt
   konsumencki/developerski to za mało; na niszowe narzędzie serwerowe — akceptowalne.
8. **Świadome ograniczenia, które zamykają duże ambicje.** Jeden workspace, jeden pisarz,
   brak streamingu, brak pluginów in-process (ADR-004). W porządku dla niszy,
   ale wykluczają „asystenta do wszystkiego" — a README miejscami tak go sugeruje.

## Jedyna obronialna nisza (uczciwie)

„Niezniszczalna, audytowalna automatyzacja plików": zadania bez nadzoru, gdzie każdy krok
musi być zapisany, zatwierdzony przez bramki i niepowtórzony po crashu — przetwarzanie
dokumentów, raporty, pilnowanie folderu. Wyróżniki: at-most-once + default-deny + ślad
audytowy + jedna mała binarka. Ale: (a) tego kupca dziś nie ma i nie wiadomo, czy istnieje,
(b) cron + skrypt robi to samo taniej dla stałych zadań — agent wygrywa tylko tam, gdzie
zadania są zmienne i wymagają rozumienia języka, (c) flagowy mechanizm jest prawdziwy,
lecz reszta produktu (powiadomienia, dystrybucja, storefront) nie domyka pętli wartości.

## Opcje (decyzja u Kamila)

**A. Test popytu — REKOMENDACJA, bo najtaniej kupuje odpowiedź na jedyne pytanie, które dziś blokuje.**
   Licencja MIT + README po angielsku + posprzątany storefront + jeden konkretny scenariusz
   niszowy („pilnuje folderu, przetwarza dokumenty, po crashu nie powtarza, pełny ślad")
   i pokazanie tego 2–3 społecznościom (Show HN, r/rust, polskie grupy dev).
   Koszt: ~1 dzień pracy. Odwracalne w 100%. Efekt: realny sygnał „chce/nie chce"
   zanim wydamy tygodnie na budowanie. Ryzyko: tylko czas.

**B. Komponent, nie produkt.** Przestać udawać produkt i użyć silnika w naszym harnessie
   (wznowienie po crashu + perimetr + audyt to tam realna wartość).
   Koszt: 0 nowej pracy. Efekt: wartość zostaje wewnątrz; opcja osobnego produktu zamrożona
   (repo istnieje, można wrócić). Odwracalne.

**C. Rozbudowa do produktu.** Shell/exec, prawdziwe dostarczanie powiadomień
   (webhook/mail), binarki Win/Mac, realny zestaw eval, streaming.
   Koszt: tygodnie–miesiące. Efekt: wejście w walkę z darmowymi gigantami bez dowodu popytu.
   Nie rekomenduję teraz — to palenie pieniędzy na hipotezę.

## Pytanie do Kamila (jedno, o fakt)

Masz na myśli konkretną osobę albo firmę, która by za to zapłaciła (kto, za jaki ból),
czy to na razie „może komuś się przyda"? Od tej odpowiedzi zależy A vs B.

---

Dowody surowe: przebiegi w scratchu audytora (`~/.hermes/profiles/budy/cache/scratch/ardntai-probe/`),
wyjścia komend w treści tabeli. Audyt nie zmieniał kodu projektu; ten plik jest jedynym zapisem.
