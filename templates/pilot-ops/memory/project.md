# Projekt operatorski (zalążek szablonu `pilot-ops`)

- **Co monitorujemy:** dopisz pliki/logi, których stan ma znaczenie.
- **Kogo powiadamiać:** kanał `notify.send` (log) — treść powiadomienia
  zawsze konkretna: co, gdzie, o której.
- **Co pamiętać:** fakty trafiają do `memory/facts.md` przez
  `memory.ingest` (profil `ops` nie pisze plików roboczych).
- **Pętla tick → review:** reguły dokładaj do `<ws>/policies/*.json`
  (przykłady: `host/examples/policies/`); trafienia z `"review": true`
  lądują w kolejce `.agent/review.jsonl` zamiast spawnować workery (T21).
