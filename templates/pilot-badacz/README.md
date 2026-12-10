# Szablon `pilot-badacz` (T19)

Badacz: czyta źródła, składa notatki, cytuje. Nie zmienia plików ani nie
wysyła powiadomień (profil `research`: `fs.read`, `fs.list`, `skill.load`).

Zawartość po `--init pilot-badacz -w <ws>`:

- `profiles/research.json` — profil (pamięć `pro`, FTS po transkryptach);
- `memory/project.md` — zalążek projektu badawczego;
- `personality/card.json` — karta badacza (zawsze-on, jak T6);
- `policies/README.md` — brak aktywnych reguł (default-deny);
- `README.md` — ten plik (opis szablonu).

Dalszy krok: `tick`/`review` nie są częścią szablonu — reguły dokładaj
zgodnie z `host/README.md` (sekcja Proaktywność) i `policies/README.md`
w workspace.
