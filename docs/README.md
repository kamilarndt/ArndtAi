# Dokumentacja ArndtAi — mapa

Kolejność czytania: `README.md` (korzeń) → ten plik → `STATUS.md` →
`ARCHITECTURE.md` → kontrakty i ADR.

| dokument | po co | status |
|---|---|---|
| `../README.md` | czym jest projekt, jak uruchomić, gwarancje | żywy |
| `../AGENTS.md` | zasady pracy agenta w tym repo, układ katalogów | żywy |
| `../GATES.md` | bramki akceptacji G1–G41 + komendy i dowody | żywy (dopisywany) |
| `STATUS.md` | co działa, co zamknięte po audycie, co otwarte | żywy (aktualizuj przy zmianie stanu) |
| `ARCHITECTURE.md` | moduły, pętla, magazyn, sandbox, provider, web | żywy (opis stanu faktycznego) |
| `contracts/mcp.md` | koperta wywołań MCP, kody błędów, timeouty | **zamrożony 0.2** (kod: `CONTRACT_VERSION = 0.1` — do podniesienia w T1) |
| `contracts/events.md` | typy eventów JSONL i tabele SQLite | **zamrożony v2** |
| `specs/2026-11-27-python-host-trust-core.md` | migracja do Python host + Rust trust core (T0–T9, G32–G37) | plan |
| `research/2026-11-27/` | pięć raportów + synteza decyzji językowej | materiał źródłowy |
| `architecture/adr/ADR-001-single-writer.md` | kto pisze do SQLite | decyzja |
| `architecture/adr/ADR-002-gates-and-recovery.md` | bramki M0 i recovery | decyzja (zakres M0) |
| `architecture/adr/ADR-003-sandbox-and-outbox.md` | sandbox i outbox | decyzja |
| `architecture/adr/ADR-004-language-split.md` | pierwotny wybór języka | zastąpiony przez ADR-006 |
| `architecture/adr/ADR-004-plugins.md` | pluginy poza zakresem | decyzja |
| `architecture/adr/ADR-005-ci.md` | bramka lokalna + hosted CI | decyzja |
| `architecture/adr/ADR-006-python-host-rust-trust-core.md` | Python host, Rust trust core | **przyjęta 2026-11-27** |
| `re/README.md` | odstępstwa od spec, dług, wybory po audycie | żywy |

Poza `docs/`:

| ścieżka | rola |
|---|---|
| `audyty/arndtai-2026-11-13.md` | audyt wejściowy (32 znaleziska) |
| `audyty/ardntai-agent-2026-11-13.zip` | paczka agenta do audytu (kod + binarka + hashe) |
| `scripts/verify.py` | generuje dowody do `checks/` i `craft.json` |
| `scripts/check_docs.py` | odrzuca stare frazy i liczby w README/ARCHITECTURE/STATUS |
| `scripts/test_check_docs.py` | testy bramki dokumentów (`python3 -m unittest`) |

Zasada: **formaty zamrożone** zmienia się przez nową wersję pliku i wpis
w `STATUS.md`, nigdy cichą edycją.
