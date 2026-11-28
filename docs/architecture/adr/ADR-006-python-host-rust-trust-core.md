# ADR-006 — Python host + Rust trust core

**Status:** Accepted (2026-11-27, decyzja właściciela)
**Zastępuje:** decyzję z `ADR-004-language-split.md` („rdzeń zostaje w Rust, migracja odłożona bezterminowo")
**Podstawa:** `docs/research/2026-11-27/00-SYNTHESIS.md` i research 01–05

## Kontekst

Pierwotna specyfikacja (`craft-anything-input/01-ARCHITECTURE.md:4-5`) mówiła:
rdzeń w Pythonie, perimetr w TypeScript/Rust. M0 powstał w Rust, a `ADR-004`
zamknął migrację bezterminowo, mimo że warunek powrotu („konkretna funkcja
wymagająca ekosystemu Python") nie został spełniony — decyzję podjęli agenci
wykonujący zadania, nie właściciel.

Research z 2026-11-27 ustalił:

- gwarancja at-most-once nie jest cechą Rusta — to protokół `proposed → efekt
  → done` + transakcyjny SQLite; przenosi się do Pythona 1:1 (eksperyment 02);
- żaden z 17 zbadanych systemów nie pokrywa potrzeb w jednym produkcie;
- Python host + osobny proces Rusta to 7/10; PyO3 odrzucone (crash zabija
  hosta, wheels per platforma, GIL, debugowanie jednoprocesowe);
- sandbox ścieżek w Pythonie staje się doradczy — granica musi być jądrowa
  (Landlock, a dla shella bwrap).

Właściciel chce: Pythonowego rdzenia dla konfigurowalności i specjalizowanych
agentów, z Rustem rozszerzającym możliwości, których Python nie daje.

## Decyzja

1. **Python jest hostem.** Należą do niego: pętla decyzyjna, bramki (allowlista,
   zakres, dryf, budżet), składanie kontekstu, pamięć, skille, profile agentów,
   wywołania providera, ewaluacje oraz **wyłączny zapis do SQLite**.
2. **Rust jest trust core — osobnym procesem po MCP/stdio.** Należą do niego:
   wykonanie narzędzi plikowych, sandbox (Landlock; bwrap dla przyszłego
   shella), walidacja schematów, zwracanie `is_error` do modelu. Perimetr nie
   pisze do tabeli `steps`.
3. **Granica to proces i protokół, nie PyO3.** Transport: MCP po stdio,
   line-delimited JSON-RPC. Obecny `mcp.rs` zna tylko `initialize`, więc klient
   Pythona pinuje tryb legacy do czasu rozszerzenia serwera.
4. **Semantyka efektów:** trzy wyniki (`done`, `failed`, `unknown`) i
   `effect_class` per narzędzie (`read`, `idempotent`, `non_idempotent`,
   `irreversible`). `unknown` znaczy „efekt mógł zajść", nie „nie udało się".
   Kontrakt eventów podniesiony do nowej wersji (przyrostowo).
5. **Specjalizacja to konfiguracja, nie kod:** profil = zestaw narzędzi +
   skille + poziom pamięci + polityki + persona. Bez osobnych procesów, dopóki
   profile nie zaczną konkurować o jeden workspace.
6. **Migracja jest stranglerem.** Stary binarny `ardntai` (Rust) zostaje
   domyślny do osiągnięcia parytetu. Nowy host startuje jako `ardntai-py`
   (CLI). TUI w Rust zostaje klientem kontraktu eventów; przełącza się na host
   po parytecie pętli i pamięci.
7. **Companion jest wąski:** cztery pola karty (`description`, `personality`,
   `scenario`, `mes_example`/`first_mes`) + `character_book` z budżetem.
   Bez CHARX, `tags`, A2A i grafu temporalnego.

## Konsekwencje

- Przenosimy około 10 tys. linii logiki rdzenia (z 24 tys. w repo); TUI
  (7,7 tys. linii), narzędzia, sandbox i render markdown zostają w Rust.
- Dwa runtime'y do debugowania i pakowania: binarka Rusta + wheel Pythona
  (`uv`); „jedna binarka" w Pythonie to iluzja (PyInstaller/Nuitka).
- Dotychczasowe 294 testy stają się specyfikacją akceptacyjną nowego rdzenia;
  każdy przeniesiony moduł musi mieć odpowiednik testu przed kodem.
- Latencja granicy MCP jest niezmierzona; pierwszy pomiar należy do walking
  skeletonu (cel: p99 < 20 ms, start < 300 ms).
- Bez Landlock sandbox po stronie Pythona jest doradczy. Wdrożenie Landlock
  jest warunkiem, nie opcją.
- Dokumenty do aktualizacji: `ARCHITECTURE.md`, `STATUS.md`, `README.md`,
  `docs/agents/domain.md` (nowy najwyższy ADR).

## Alternatywy odrzucone

- **A. Rust core + pythonowe narzędzia** — nie daje „agentów jako bytów",
  tylko szerszy zestaw narzędzi; konfigurowalność zostaje w Rust.
- **C. Pełny port (także TUI/markdown/sandbox)** — 8–14 tygodni, brak
  publicznego post-mortemu takiej migracji, a jedyna rzecz, której Python nie
  daje (sandbox jądrowy), i tak wymaga osobnego procesu.
- **D. Cudza pętla (Hermes/PydanticAI)** — szybki prototyp, ale Hermes nie ma
  krokowej gwarancji at-most-once ani audytu; oddajemy kontrolę nad rdzeniem.
  Zostaje jako plan awaryjny, jeśli skeleton nie dowiedzie stabilności.

## Nowelizacja 2026-11-28 (T3b): zamknięte

Walking skeleton hosta Pythona (T2) ujawnił kolizję: perimetr MCP **nadal zapisywał**
`proposed`/`done` do `steps`, bo obsługiwał stary rdzeń Rust (wyjątek
single-writer z ADR-001). Host Pythona jest jedynym writerem własnej bazy,
więc wołał perimetr z `session_id="<sesja>#core"`, a perimetr tworzył
fantomową sesję `task='mcp'` pod tym kluczem.

Domknięcie jest dwuczęściowe i obie części są w kodzie:

- T3 dał perimetrowi `--stateless`: nie czyta i nie pisze `store`, więc
  `state.db` nie powstaje po jego stronie (test
  `stateless_call_executes_the_tool_and_creates_no_state_database`).
- T3b (host) woła perimetr z `--stateless` i **bez** sufiksu `#core`
  (usunięte `store.CORE_SESSION_SUFFIX`), z jednym `session_id`.

Warunek zamknięcia — test, że host bez sufiksu i perimetr `--stateless` dają
**jeden wiersz `steps` na krok i zero fantomowych sesji** — jest spełniony:
`host/tests/test_e2e.py::test_write_then_read_is_done_and_persisted` sprawdza
dokładnie dwa wiersze dla dwóch kroków, jedną sesję i brak sesji `task='mcp'`;
`host/tests/test_crash.py` sprawdza, że crash nie zostawia wiersza perimetru.
Nie ma stanu przejściowego ani dual-writera `steps`.

## Warunki powrotu do Rust-only

Zmiana decyzji wymaga nowego ADR i dowodu, że Python host nie osiąga parytetu
w którymś z trzech wymiarów: stabilność po SIGKILL, p99 granicy MCP, koszt
utrzymania dwóch runtime'ów. Sama preferencja językowa nie jest powodem.
