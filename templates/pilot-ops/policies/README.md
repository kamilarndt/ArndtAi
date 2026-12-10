# Polityki (szablon `pilot-ops`)

Brak aktywnych reguł — po inicjalizacji obowiązuje default-deny (jak T13a):
`--tick` kończy się brakiem trafień i niczego nie uruchamia.

Aby aktywować regułę, skopiuj przykład i dostosuj:

```sh
cp host/examples/policies/example.json <ws>/policies/moja-regula.json
```

Format i walidacja fail-closed: `policies/README.md` w korzeniu repo
(sekcja Host Pythona) oraz `host/README.md` (sekcja Proaktywność).
Kolejkę review opisuje sekcja „Kolejka review” w `host/README.md`.
