# Domain docs

Układ: **single-context** (jedno `CONTEXT.md` w korzeniu repo).

## Gdzie co leży

- `CONTEXT.md` — słownik domeny repo. **Jeszcze nie istnieje**; powstaje przy
  pierwszej sesji `grill-with-docs`/`tdd`. Do tego czasu źródłem języka są
  `docs/ARCHITECTURE.md` i `docs/contracts/`.
- `docs/architecture/adr/` — decyzje architektoniczne (`ADR-NNN-<slug>.md`).
  **To nie jest domyślne `docs/adr/`** — czytaj tę ścieżkę.
- `docs/re/` — notatki decyzyjne, odstępstwa i dług. Kontekst uzupełniający, nie ADR.
- `docs/contracts/` — formaty zamrożone (`mcp.md`, `events.md`).

## Reguły dla agenta

1. Czytaj `CONTEXT.md` przed nazywaniem nowych pojęć. Nowy termin = wpis
   w `CONTEXT.md`, nie synonim w kodzie.
2. Przed zmianą architektury sprawdź ADR-y. Sprzeczność z ADR = nowy ADR,
   nie cicha zmiana.
3. Najwyższy numer ADR to `ADR-005`. Uwaga: numery 004 są zdublowane
   (`ADR-004-language-split.md`, `ADR-004-plugins.md`) — nowy ADR bierze `006`,
   starych nie przenumerowujemy bez osobnej decyzji.
4. `docs/contracts/` jest zamrożone: zmiana = nowa wersja, nie edycja w miejscu
   (zasada 1 z `AGENTS.md`).
