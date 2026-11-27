# Triage labels

| Rola | Etykieta | Znaczenie |
|---|---|---|
| needs-triage | `needs-triage` | Maintainer musi ocenić |
| needs-info | `needs-info` | Czeka na reportera |
| ready-for-agent | `ready-for-agent` | W pełni wyspecyfikowane, AFK-ready |
| ready-for-human | `ready-for-human` | Wymaga człowieka |
| wontfix | `wontfix` | Nie robimy |

Stan: `wontfix` już istnieje (domyślna GitHuba). Do utworzenia: `needs-triage`,
`needs-info`, `ready-for-agent`, `ready-for-human`:

```sh
gh label create needs-triage    --repo kamilarndt/ArndtAi --color FBCA04 --description "Do oceny przez maintainera"
gh label create needs-info      --repo kamilarndt/ArndtAi --color D876E3 --description "Czeka na informacje od reportera"
gh label create ready-for-agent --repo kamilarndt/ArndtAi --color 0E8A16 --description "Wyspecyfikowane, gotowe dla agenta AFK"
gh label create ready-for-human --repo kamilarndt/ArndtAi --color 1D76DB --description "Gotowe, wymaga człowieka"
```

## Reguły

1. Jedna etykieta stanu na issue — przy przejściu zdejmij poprzednią.
2. `ready-for-agent` tylko gdy issue ma cel, seam testu, kryterium akceptacji
   i zero otwartych pytań. Inaczej `ready-for-human`.
3. Nie twórz wariantów typu `agent:ready` — ten plik jest słownikiem.
