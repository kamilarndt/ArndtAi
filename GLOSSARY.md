# GLOSSARY — ArndtAi

Jedno słowo = jedno znaczenie. Nowy termin wchodzi tutaj, zanim pojawi się
w kodzie, specu albo tickecie. Jeśli pojęcie ma odpowiednik, którego nie wolno
używać, jest wypisany w „unikaj".

## Rdzeń pojęć

**Agent** — program, który dostaje zadanie, planuje kroki i wykonuje je przez
narzędzia pod bramkami. Unikaj: „bot", „asystent", „copilot".

**Host** — proces Pythona: pętla, bramki, kontekst, pamięć, profile, wywołania
providera, wyłączny zapis do SQLite.

**Trust core** („rdzeń zaufania") — osobny proces Rusta: wykonanie narzędzi,
sandbox, walidacja schematów, serwer MCP. Unikaj: „backend", „worker".

**Perimetr** — serwer MCP wystawiający narzędzia; część trust core. Unikaj:
„plugin" na narzędzie MCP.

**Workspace** — jeden katalog roboczy; granica zapisu i odczytu narzędzi.

**Zadanie** — tekst wejściowy użytkownika; jedno uruchomienie pętli.

**Sesja** — trwały zapis przebiegu zadania: identyfikator, wiersze w SQLite,
transkrypt JSONL.

**Krok** (`step`) — jedna decyzja modelu i jedno wywołanie narzędzia; klucz
`(session_id, step_id)`.

**Efekt** — zmiana poza procesem: plik, powiadomienie, uruchomiony program.
To, czego nie da się cofnąć przez ponowne uruchomienie agenta.

**Klasa efektu** (`effect_class`) — `read`, `idempotent`, `non_idempotent`,
`irreversible`. Wyznacza, czy krok wolno powtórzyć po crashu.

**Wynik kroku** — `done` (efekt wykonany i zapisany), `failed` (efekt nie
zaszedł i wiadomo dlaczego), `unknown` (efekt mógł zajść, brak dowodu).
Unikaj: „abandoned" — nazwa historyczna, nie używana w nowych kontraktach.

**Bramka** — decyzja przed efektem: allowlista, zakres, dryf, budżet, polityka.

**Polityka** — reguła proaktywna z `policies/*.json`; default-deny.

**Profil** — konfiguracja specjalizowanego agenta: podzbiór narzędzi, skille,
poziom pamięci, polityki, persona. Unikaj: „subagent", „tryb", „rola".

**Subagent** — osobna sesja lub proces delegowany przez host. W v1 nie istnieje;
nie mylić z profilem.

**Skill** — folder z `SKILL.md`; procedura bez nowego kodu.

**Persona** — karta companiona: `description`, `personality`, `scenario`,
`first_mes`, `mes_example`, `character_book`.

**Pamięć** — poziomy `lite` / `pro` / `ultra`: pliki projektu, fakty, epizody,
graf; wyszukiwanie przez FTS5.

**Fakt** — trwały wpis w `facts.md` z `source_session`, `date`, `confidence`.

**Epizod** — wiersz w `episodes.md` opisujący jeden przebieg.

**Transkrypt** — JSONL eventów sesji; nie jest źródłem prawdy.

**Stan** — SQLite `.agent/state.db`; jedyne źródło prawdy o sesjach i krokach.

## Zasady użycia

- „Agent" to całość; „host" i „trust core" to jego dwie części — nie zamieniaj.
- „Profil" konfiguruje agenta; „subagent" to osobny byt wykonawczy.
- „Wynik kroku" ma trzy wartości; nie wracaj do dwuwartościowego `ok`.
- „Efekt" jest nieodwracalny albo nie; nie nazywaj efektem odczytu.
