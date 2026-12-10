# Szablon `pilot-ops` (T19)

Ops: czyta stan, powiadamia i zapisuje fakty do pamięci (profil `ops`:
`notify.send`, `fs.read`, `memory.ingest`). Nie pisze plików roboczych.

Zawartość po `--init pilot-ops -w <ws>`:

- `profiles/ops.json` — profil (pamięć `pro`);
- `memory/project.md` — zalążek: co monitorujemy, kogo powiadamiać;
- `personality/card.json` — karta operatora (zawsze-on, jak T6);
- `policies/README.md` — brak aktywnych reguł (default-deny);
- `README.md` — ten plik (opis szablonu).

Dalszy krok (dopiero po inicjalizacji, świadomie): reguły `tick`
(`<ws>/policies/*.json`, przykłady w `host/examples/policies/`) i kolejka
review (`--review-propose` / `--review-accept`, T21) — to one robią z opsa
pętlę „tick → review”, nie sam szablon.
