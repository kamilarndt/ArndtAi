# Spec — Python host + Rust trust core

Data: 2026-11-27. Status: **draft do akceptacji** (nieopublikowany w trackerze).
Decyzja architektoniczna: `docs/architecture/adr/ADR-006-python-host-rust-trust-core.md`.
Podstawa: `docs/research/2026-11-27/00-SYNTHESIS.md`.

## Problem

ArndtAi jest jednym programem w Rust, który zamknął sobie drogę do Pythona
(ADR-004), nie ma profilów specjalizowanych agentów, a jego flagowa gwarancja
ma trzy ciche pęknięcia: błąd zapisu `proposed`/`complete` jest połykany
(`mcp.rs:194,208`, `agent.rs:624-631`), transkrypt połyka błąd
(`context.rs:273-284`), a `abandoned` melduje modelowi „nie udało się", gdy
prawda brzmi „nie wiadomo" (`agent.rs:655-661`). Dokumenty podają nieaktualne
liczby i sprzeczne decyzje.

## Cel

Agent, którego właściciel używa codziennie: Pythonowy host dla konfigurowalności
i profili, Rustowy trust core dla sandboxa i narzędzi, zachowana gwarancja
„efekt nie powtarza się po crashu", pamięć z budżetem i proweniencją, wąski
companion. Bez pełnego portu TUI i bez platformy dla wielu użytkowników.

## Poza zakresem

- Pełny port TUI, markdown i sandboxa do Pythona.
- CHARX, `tags`, A2A, graf temporalny, pluginy in-process.
- Wielu użytkowników, Windows/macOS, chmura, auto-update.
- Streaming tokenów w nowym hoście (zostaje w starym rdzeniu do parytetu).
- Auto-apply self-improvement.

## Decyzje implementacyjne

1. Python host: pętla, bramki, kontekst, pamięć, skille, profile, provider,
   wyłączny zapis SQLite.
2. Rust trust core: osobny proces po MCP/stdio; narzędzia, sandbox, schematy,
   `is_error`; nie pisze do `steps`.
3. Migracja stranglerem: `ardntai` (Rust) domyślny do parytetu; `ardntai-py`
   obok. TUI zostaje klientem eventów.
4. Semantyka: `done` / `failed` / `unknown` + `effect_class`; nowa wersja
   kontraktu eventów (przyrostowo).
5. Bezpieczeństwo: Landlock w trust core; bwrap tylko dla przyszłego shella;
   `-q` w każdym wywołaniu `curl` (wdrożone).
6. Specjalizacja: profil jako konfiguracja; 3–5 profili na start.

## Seamy testowe

Najwyższy możliwy seam to **granica MCP między hostem a trust core**: jedno
zadanie end-to-end przechodzi przez pętlę, bramki, stan i narzędzia, a test
może zabić proces w środku efektu. Drugi seam jest czysto funkcyjny:
**selekcja pamięci** (`select(facts, budget, query) -> sections`) — bez I/O,
deterministyczna, więc testuje budżet, priorytet i proweniencję bez modelu.

Seamy pomocnicze: protokół stanu (wstrzykiwanie awarii na każdym przejściu)
i ładowanie profilu (`load_profile` + `allows(tool)`).

## User stories

1. Uruchamiam `ardntai-py "write a.txt :: x"` i dostaję `DONE` oraz plik.
2. Po `SIGKILL` w środku narzędzia ponowienie nie tworzy duplikatu; krok jest
   `unknown`, nie `failed`.
3. `fs.read` wolno ponowić zawsze; `fs.append` jest `non_idempotent`.
4. Raport pokazuje klasę efektu i wynik kroku.
5. Profil `research` ma tylko odczyt; agent nie może pisać.
6. Profil `writer` pisze, ale nie wysyła powiadomień.
7. Fakt pamięci ma źródło, datę i pewność; nowszy zastępuje starszy.
8. Budżet pamięci ucina według priorytetu i nigdy nie usuwa persony.
9. Persona trafia do promptu w czterech polach; `character_book` odpala się
   słowem kluczowym.
10. Persona zawsze-on; kotwica wróci, gdy pojawi się kompakcja historii.
11. Narzędzie poza workspace jest odrzucane przez Landlock, nawet gdy walidacja
    ścieżki zostanie ominięta.
12. Shell (później) działa tylko w bwrap: bez sieci, bez `/home`, jeden bind rw.
13. Zgoda jest związana z hashem `argv` i rozwiązanych ścieżek.
14. TUI czyta eventy hosta po parytecie; do tego czasu działa na starym rdzeniu.
15. Każdy przeniesiony moduł ma odpowiednik testu przed kodem.
16. Liczby w dokumentach są zgodne z kodem (test/generator).
17. CI uruchamia `fmt` i `clippy`, nie tylko `make verify`.

## Ticket breakdown

Każdy ticket jest tracer bulletem: przechodzi przez wszystkie warstwy, jest
weryfikowalny sam i mieści się w jednej sesji. „Blokuje" = krawędź zależności.

| id | ticket | blokuje | dowód | szacunek |
|---|---|---|---|---|
| T0 | Domknięcie cichych błędów w starym rdzeniu: `proposed`/`complete`, transkrypt, status zadania | — | testy „zepsuta baza": efekt nie wykonuje się bez wiersza `proposed`; raport widzi błąd zapisu | 1–2 dni |
| T1 | Trust core jako serwer MCP: schematy z `tools/list`, `is_error`, tryb legacy | — | test klient↔serwer, schema mismatch, błąd widoczny w modelu | 2 dni |
| T2 | Host skeleton: pętla + bramki + stan + CLI, jedno zadanie przez MCP | T1 | SIGKILL bez duplikatu; p99 < 20 ms; start < 300 ms | 3–5 dni |
| T3 | Semantyka `done`/`failed`/`unknown` + `effect_class` + events v3 | T2 | test każdej klasy efektu; `unknown` nie jest `failed` | 2 dni |
| T4 | Landlock w trust core + `-q` (wdrożone) + testy odmowy | — | odczyt poza workspace → `EACCES`; `~/.ssh` niedostępny | 2–3 dni |
| T5 | Pamięć v1: `profile.md` zawsze, fakty z proweniencją, budżet, FTS | T2 | sonda 20 faktów; licznik tokenów; supersede | 5 dni |
| T6 | Companion: 4 pola + `character_book`; persona zawsze-on | T5 | persona zawsze-on; kotwica wróci, gdy pojawi się kompakcja historii; budżet nie ucina `description`/`personality`/`scenario` | 3 dni |
| T7 | Profile: konfiguracja, podzbiór narzędzi, 3 profile przykładowe | T2 | profil `research` nie może pisać | 2 dni |
| T8 | TUI jako klient hosta (eventy + komendy) | T2, T3 | TUI pokazuje przebieg z hosta; brak regresji starego trybu | 3–4 dni |
| T9 | Prawda dokumentów + `fmt`/`clippy` w bramce | — | liczby = kod; CI czerwony na formacie | 1–2 dni |
| T10 | Provider OpenAI-compatible + realna pętla decyzji hosta | T2, T3b | live: plik powstaje, transkrypt bez klucza | 3–4 dni |
| T3b | `--stateless` w hoście, koniec `#core`, wyrównanie klas | T3 | jeden wiersz `steps`, zero fantomów | 1 dzień |

Kolejność: T0 → T1 → T2 → (T3, T5, T7 równolegle) → T6; T4 i T9 równolegle od startu;
T8 po T3. T0 idzie pierwszy, bo stary rdzeń zostaje domyślny do parytetu — nie
można zostawić w nim cichych błędów, które podważają flagową gwarancję.

## Bramki akceptacji

Numeracja jest nadawana **w kolejności wdrożenia**, od G39 w górę (T0 = G39,
T4 = G34, T1 = G41). Mapowanie ticket → bramka żyje w `GATES.md`; ten spec nie
rezerwuje numerów z góry, bo kolejność merge'y bywa inna niż kolejność ticketów.

- T0: błąd stanu zatrzymuje efekt; `unknown` nie mówi `DONE` — G39.
- T4: Landlock odmawia poza workspace — G34 (numer z pierwotnej rezerwacji).
- T1: klient odrzuca argumenty niezgodne ze schematem z `tools/list` — G41.
- T2: host wykonuje zadanie end-to-end przez MCP.
- T3: SIGKILL w środku efektu → `unknown`, bez duplikatu.
- T5: pamięć — sonda 20 faktów, budżet, proweniencja.
- T7: profil ogranicza narzędzia.
- T8: TUI czyta eventy hosta bez regresji.
- T9: dokumenty zgodne z kodem; `fmt`/`clippy` w bramce.

## Ryzyka

- p99 granicy MCP niezmierzone; akceptacja w T2.
- Pakowanie dwóch runtime'ów: binarka Rusta + wheel + `uv`; brak „jednej binarki".
- Sandbox doradczy do czasu T4 — T4 nie jest opcjonalny przed shellem.
- Zakres: pokusa dodania A2A, CHARX i pełnego portu TUI. Poza zakresem.
- Brak publicznego post-mortemu migracji Rust→Python rdzenia; dlatego strangler
  i stary rdzeń zostają do parytetu.
