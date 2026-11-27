# Rdzeń w Pythonie + perimetr w Rust — ocena inżynierska

Data: 2026-11-27. Zakres: źródła pierwotne (dokumentacja, repozytoria, PyPI, pomiary lokalne).
Metoda: dokumentacja producentów + `gh api` + mikrobenchmarki (Python 3.14.4, 16 rdzeni, Rust
release). Rzeczy niezmierzone oznaczam **[nie sprawdzono]**.

## Werdykt

Architektura jest sensowna, ale nie w wersji „przepisujemy rdzeń na Pythona”. Sensowna wersja to
**odwrócenie zależności**: Python jest *hostem* (pętla decyzyjna, polityki, prompt, konfiguracja,
ewaluacje), a Rust pozostaje *osobnym procesem* wykonującym narzędzia i egzekwującym sandbox.
To nie egzotyczny układ: Sentry trzyma aplikację w Pythonie, symbolicację w Ruście; Pydantic —
API w Pythonie, walidację w Ruście. Kluczowa różnica: tam granica jest **procesowa lub wąska**,
nie „PyO3 na wszystko”.

Ocena: **7/10 — warto, pod trzema warunkami**. (1) Granica procesów przez stdio/MCP, nie PyO3.
(2) Jeden writer do SQLite — Python; perimetr nie dotyka `steps`. (3) TUI, sandbox ścieżek i
render markdown zostają w Ruście. Motywem musi być ekosystem (biblioteki agentowe, prototypowanie
specjalizowanych agentów, eval), bo samej konfigurowalności nie warto kupować przepisaniem
23,6 tys. linii — to da się zrobić i w Ruście.

## Granica procesów

| opcja | kiedy | koszt |
|---|---|---|
| **PyO3 + maturin** (Rust jako moduł Pythona) | wąska, gorąca funkcja (parser, walidacja, render) | ABI CPython, wheels per platforma, brak izolacji awarii, GIL |
| **osobny proces + MCP/stdio** | perimetr narzędzi, sandbox, wszystko co ma przetrwać crash | dwa runtime'y, serializacja, latencja IPC |
| JSON-lines własny | gdy MCP to overkill, jeden konsument | własna wersja protokołu, własne błędy |
| gRPC/HTTP | zdalny perimetr, wielu klientów | proto, HTTP/2, deployment — przerost dla jednego użytkownika |

PyO3 0.30.1 (2026-10-14) wspiera free-threaded Python od 3.14 i udostępnia `Python::detach`,
czyli zwolnienie GILa na czas pracy w Ruście. To rozwiązuje *jeden* problem: długie wywołanie
Rusta nie blokuje innych wątków Pythona. Nie rozwiązuje reszty: crash w Ruście zabija hosta,
każda zmiana wymaga przebudowy wheels (cp314 lub abi3, manylinux — maturin opisuje ograniczenia),
a debugowanie staje się jednoprocesowe i przez to mylące.

Mostek async (`pyo3-async-runtimes`, 202 gwiazdki, wydanie 0.30.0 z 2026-10-15) istnieje, ale jest
niszowy wobec 25 tys. gwiazdek oficjalnego SDK MCP. To sygnał: asyncio + PyO3 to ścieżka z małą
społecznością, a każdy błąd granicy będziesz debugować sam.

Dlatego dla **perimetru** wybieram proces. Uzasadnienie nie jest wydajnościowe, tylko bezpieczeństwa:
bramka narzędzi ma sens tylko wtedy, gdy kod, który jej pilnuje, nie dzieli przestrzeni adresowej
z kodem, który może ją obejść. Dziś sandbox to `canonicalize` + `starts_with(root)` w `tools.rs`
(bez Landlock/seccomp). Po przeniesieniu rdzenia do Pythona ten sandbox staje się **doradczy**:
Python ma te same uprawnienia do systemu plików i może pisać obok perimetru. To realne osłabienie,
nie teoretyczne.

MCP 2026-07-28 sprzyja tej granicy: brak handshake'u i sesji, a każde żądanie niesie wersję
protokołu w `_meta` — mniej stanu do synchronizacji.

## MCP w Pythonie

Oficjalne SDK: `mcp` **2.3.0** na PyPI; 2.0.0 wyszło 2026-07-28. Repo
`modelcontextprotocol/python-sdk`: 24 994 gwiazdki, ostatni push 2026-11-17. SDK v2 to
`MCPServer` (dawne `FastMCP`) + pierwszej klasy `Client`; transporty stdio, Streamable HTTP, SSE.
Schemat narzędzia powstaje z type hintów. FastMCP żyje dalej jako projekt PrefectHQ (28 790
gwiazdek), ale przy jednym konsumencie jest opcjonalny.

Trzy rzeczy, które trzeba znać przed projektem kontraktu:

1. **Walidacja argumentów zniknęła z low-level `Server` w v2.** Dokumentacja mówi wprost:
   schemat jest „advertised but never applied”. Przy `MCPServer` i dekoratorach SDK pisze schemat,
   ale i tak warto walidować po stronie Rusta — to on jest strefą zaufania.
2. **Błędy mają dwa kanały.** Wyjątek w handlerze staje się `-32603` z zamazanym komunikatem;
   `MCPError` przechodzi z kodem; `CallToolResult(is_error=True)` widzi model. Perimetr powinien
   zwracać `is_error` dla awarii narzędzia (np. brak pliku), a nie rzucać — inaczej model dostaje
   „Internal server error” bez kontekstu.
3. **Dwie ery protokołu.** Obecny `mcp.rs` obsługuje `initialize` i echo wersji, nie ma
   `server/discover`. Klient v2 w trybie `auto` sonduje `discover`, a po błędzie wraca do
   `initialize`; na czas skeletonu pinuj `mode="legacy"` i dopiero potem dodaj `discover`.

Czy Pythonowy klient wystarcza rdzeniowi? Tak: host spawnuje serwer jako podproces i woła
`tools/call`. Koszt to mapowanie `ToolResult` na `content` + `structuredContent` i utrzymanie
kontraktu w dwóch miejscach — mały, testowalny shim.

## SQLite

`sqlite3` ze stdlib wystarcza. `aiosqlite` (0.22.1, 2025-12-23) to cienka warstwa: jedno
połączenie = jeden wątek z kolejką, więc nie daje równoległości zapisów, tylko nie blokuje pętli.
SQLAlchemy to ORM i sesje, niepotrzebne przy dzienniku kroków.

Pomiary lokalne tej maszyny:

- insert z autocommit (WAL, `synchronous=NORMAL`): **61,7 tys. wierszy/s**
- insert w jednej transakcji: **389 tys. wierszy/s**
- `json.loads` decyzji 245 B: **3,6 µs/op** (281 tys. op/s)
- start interpretera: **13 ms** (mediana)

SQLite w trybie WAL dopuszcza wielu czytelników i **tylko jednego pisarza naraz** — to zdanie
jest wprost w `sqlite.org/wal.html`, sekcja 2.2. Dlatego odpowiedź na pytanie „czy Python może być
jedynym writerem, gdy Rust pisze tylko `steps`” brzmi: **nie komplikuj — niech Rust nie pisze
wcale**. Dziennik kroków to stan decyzyjny; jeśli dwa procesy go piszą, idempotencja per
`(session_id, step_id)` i at-most-once po crashu przestają mieć jedno źródło prawdy. Perimetr
zwraca wynik, host go zapisuje. Jeśli kiedyś trzeba inaczej, to jedna tabela, `INSERT OR IGNORE`
i `busy_timeout`, ale to dług techniczny, nie wzorzec.

W Pythonie: `timeout=5.0` to domyślny busy timeout (5 s), `check_same_thread=True` domyślnie —
czyli jedno połączenie na wątek. WAL nie działa po NFS i wymaga wspólnej pamięci na tym samym
hoście; dla lokalnego agenta bez znaczenia, ale wyklucza bazę na share.

## Pakowanie

- `uv` + `pyproject.toml` + wheel: najprostsze, przewidywalne. `uv python install` pobiera
  samodzielne CPython z **python-build-standalone** (dokumentacja uv), więc „Linux bez Pythona”
  da się obsłużyć bez roota: katalog z interpreterem + venv + binarka Rusta.
- **PyInstaller** (6.22.3): one-file rozpakowuje archiwum do `_MEIxxxx` w `/tmp` przy **każdym**
  starcie; dokumentacja wprost ostrzega, że `/tmp` z `noexec` psuje bundle i że start jest
  wolniejszy niż one-folder.
- **Nuitka**: kompiluje do C, ale nadal używa `libpython`; to nie jest statyczna binarka.
- **shiv**: zipapp (PEP 441) — nadal wymaga interpreter Pythona na celu.

Wniosek: „jedna binarka” jest osiągalna (PyInstaller/Nuitka), ale kosztuje start, zależność od
glibc i kruchość dystrybucji. Rekomendacja: **dwa artefakty** — binarka Rusta (już jest) + wheel
Pythona + `uv`-zarządzany interpreter. To uczciwiej niż udawać single-file.

## Wydajność

Jedyny policzalny koszt to JSON: **3,6 µs** w Pythonie vs **0,86 µs** w `serde_json` (pomiar
lokalny, ten sam payload) — 4,2×, ale przy jednej decyzji na krok to 3 µs, czyli nic. SQLite jest
w C, FTS też; SSE i HTTP w asyncio wystarczają.

Python realnie nie wystarcza tam, gdzie jest render: TUI 7,7 tys. linii ratatui, markdown z
cache'em szerokości, `notify.send` z podpisami — tego nie przenoś. Nie wystarcza też jako miejsce
egzekwowania sandboxa (wyżej) i przy ciężkim przetwarzaniu strumieni tokenów.

Co zmierzyć **przed** decyzją: p50/p99 wywołania narzędzia przez stdio (cel < 20 ms), lag pętli
asyncio przy streamingu, RSS całości (dwa runtime'y), start do pierwszego promptu, przepustowość
replayu transkryptów. GIL przestaje być problemem, jeśli trzymasz CPU po stronie Rusta; jeśli nie
— free-threaded 3.14 ma 5–10% kary na jednowątkowym kodzie (dokumentacja 3.14), więc to nie jest
darmowe.

## Migracje i przykłady

Wzorce: **strangler fig** (nowy host woła stary perimetr, moduły za interfejsem), **walking
skeleton** (najcieńsza pionowa ścieżka end-to-end) i **branch by abstraction**. Mamy dodatkowy,
mocny oracle: transkrypty JSONL i 293 testy. Replay tych samych transkryptów przez oba rdzenie to
test parytetu, nie porównanie opinii.

Przykłady:
- **Pydantic v2**: API Python, walidacja w Ruście (`pydantic-core`). Sukces, ale kosztował breaking
  changes i przewodnik migracji; repo jest zarchiwizowane (ostatni push 2026-01-07).
  Lekcja: granica musi być wąska i stabilna.
- **Sentry + symbolicator**: Pythonowy core, rustowa symbolizacja jako osobny deploy — najbliższy
  analog proponowanego układu.
- **uv/ruff**: przepisanie narzędzi Pythona na Rusta; udało się dzięki ogromnemu korpusowi
  zgodności (`uv` ma stronę „Compatibility with pip”). Lekcja odwrotna: bez corpusu parytetu nie ma.

Czego nie znalazłem: rzetelnego publicznego post-mortemu migracji **Rust → Python** rdzenia —
oznaczam **[nie sprawdzono]**.

## Alternatywa TypeScript

Schemat MCP jest normatywnie w TypeScripcie (`schema.ts`), a `typescript-sdk` ma 13 832 gwiazdki.
TS wygrywa dystrybucją: `bun build --compile` jest **stabilne**, pakuje runtime i cross-kompiluje
(`--target=bun-linux-x64`); Node SEA jest nadal „1.1 Active development”. TS wygrywa też tym, że
web UI jest już w JS.

Ale TS przegrywa tam, gdzie Python wygrywa: ekosystem agentowy, biblioteki ewaluacji, szybkość
pisania specjalizowanych agentów. Perimetr i tak zostaje w Ruście, więc TS nie kupuje „jednej
binarki” — dokłada trzeci język. Ewentualnie TS jako warstwa UI/CLI nad Pythonem, nie rdzeń.

## Walking skeleton (≤ 1 tydzień)

Poniedziałek: `server/discover`, `structuredContent`, mapowanie błędów na `is_error`, test
kontraktu. Wtorek: host w Pythonie (`mcp` 2.x, `Client(StdioServerParameters(...), mode="legacy")`)
woła `fs.read`/`fs.write` na istniejącym `ardntai mcp`. Środa: Python zapisuje `steps` do tej
samej bazy; replay jednej sesji 1:1. Czwartek: jedna bramka i składanie promptu. Piątek: harness
parytetu — 10 transkryptów, porównanie decyzji i efektów, pomiar p99 i RSS. Weekend: `uv`
packaging i decyzja go/no-go.

Kryteria akceptacji: 10/10 transkryptów identycznych co do efektów; p99 narzędzia < 20 ms;
start < 300 ms; po `SIGKILL` kroku `proposed` nadal `abandoned`; zero podwójnych zapisów.

## Ryzyka (3 największe)

1. **Erozja granicy zaufania.** Python może ominąć sandbox ścieżek. Bez Landlock/seccomp lub
   osobnego użytkownika „perimetr” jest kontrolą przypadkowych błędów, nie bezpieczeństwa.
2. **Dwa runtime'y, brak jednego artefaktu.** Podwójne pakowanie, logi, debug, wersje; single-file
   w Pythonie ma znane wady (PyInstaller/`/tmp`, `libpython`).
3. **Rozjazd stanu i protokołu.** Dwa writery, dwie wersje MCP, dwie definicje błędów. Lekarstwo:
   jeden writer, pin wersji, testy kontraktu i replay.

Czwarte, miękkie: niedoszacowanie parytetu. 293 testy to zachowania, które trzeba przenieść albo
udowodnić, że ich nie ruszamy.

## Źródła (dostęp 2026-11-27)

- SDK MCP Python: https://github.com/modelcontextprotocol/python-sdk · https://py.sdk.modelcontextprotocol.io/whats-new/ · wersje: https://py.sdk.modelcontextprotocol.io/protocol-versions/
- Specyfikacja MCP 2026-07-28: https://modelcontextprotocol.io/specification/latest · Rust SDK: https://github.com/modelcontextprotocol/rust-sdk
- PyO3 (GIL, `detach`, free-threading): https://pyo3.rs/latest/parallelism.html · maturin: https://www.maturin.rs/distribution.html · async: https://github.com/PyO3/pyo3-async-runtimes
- Python 3.14: https://docs.python.org/3/whatsnew/3.14.html · `sqlite3`: https://docs.python.org/3/library/sqlite3.html
- SQLite WAL: https://sqlite.org/wal.html · busy_timeout: https://sqlite.org/pragma.html
- uv: https://docs.astral.sh/uv/concepts/python-versions/ · PyInstaller: https://pyinstaller.org/en/stable/operating-mode.html
- Nuitka: https://github.com/Nuitka/Nuitka · shiv: https://github.com/linkedin/shiv
- Bun: https://bun.com/docs/compiler/executables · Node SEA: https://nodejs.org/api/single-executable-applications.html · TS SDK: https://github.com/modelcontextprotocol/typescript-sdk
- PyPI: https://pypi.org/pypi/mcp/json · https://pypi.org/pypi/aiosqlite/json
- Sentry symbolicator: https://github.com/getsentry/symbolicator · Pydantic migration: https://docs.pydantic.dev/latest/migration/

## Streszczenie (10 zdań)

1. Proponowany układ jest sensowny tylko jako „Python host + osobny proces Rusta”, nie jako PyO3 na całym perimetrze.
2. Granica procesowa jest konieczna dla bezpieczeństwa, bo obecny sandbox to tylko sprawdzanie ścieżek.
3. MCP przez stdio jest wystarczające; spec 2026-07-28 jest bezstanowa, więc nie ma sesji do synchronizacji.
4. Oficjalne SDK Pythona 2.3.0 jest dojrzałe i wystarcza jako klient perimetru.
5. Trzeba jawnie obsłużyć dwa kanały błędów MCP (`is_error` vs `-32603`), inaczej model dostanie bezużyteczne komunikaty.
6. SQLite w Pythonie jest wystarczająco szybkie (61 tys. wierszy/s z autocommit), a WAL i tak dopuszcza jednego pisarza.
7. Jedynym writerem powinien być Python; perimetr ma zwracać wynik, nie zapisywać kroków.
8. JSON w Pythonie jest 4× wolniejszy niż w Ruście, ale w budżecie jednej decyzji na krok to nieistotne.
9. „Jedna binarka” w Pythonie jest możliwa, lecz kosztowna; uczciwsze są dwa artefakty plus `uv`.
10. Największe ryzyka to erozja granicy zaufania, koszt dwóch runtime'ów i rozjazd stanu — dlatego walking skeleton z replayem transkryptów jest obowiązkowy przed przepisaniem czegokolwiek.
