# Szablon `pilot-pisarz` (T19)

Pisarz: poprawia i dopisuje tekst w workspace (profil `writer`: `fs.read`,
`fs.write`, `fs.append`). Nie wysyła powiadomień.

Zawartość po `--init pilot-pisarz -w <ws>`:

- `profiles/writer.json` — profil (pamięć `lite`);
- `memory/project.md` — zalążek: głos, odbiorca, źródła stylu;
- `.agent-memory/vault/index.md` — pusty indeks drugiego mózgu; notatki
  dokładaj jawnie (`memory.ingest`), vault czytany jest na poziomach
  `pro`/`ultra`;
- `personality/card.json` — karta redaktora (zawsze-on, jak T6);
- `policies/README.md` — brak aktywnych reguł (default-deny);
- `README.md` — ten plik (opis szablonu).
