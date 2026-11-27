# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Rola (kanoniczna) | Etykieta w trackerze | Znaczenie |
| ----------------- | -------------------- | --------- |
| `needs-triage`    | `needs-triage`       | Maintainer musi ocenić to issue |
| `needs-info`      | `needs-info`         | Czeka na reportera o więcej informacji |
| `ready-for-agent` | `ready-for-agent`    | W pełni wyspecyfikowane, gotowe dla agenta AFK |
| `ready-for-human` | `ready-for-human`    | Wymaga implementacji przez człowieka |
| `wontfix`         | `wontfix`            | Nie będzie zrobione |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Stan na 2026-11-27: wszystkie pięć istnieje na GitHubie (`wontfix` jest domyślną
etykietą GitHuba, pozostałe cztery utworzone przez `setup-matt-pocock-skills`).
Nowych wariantów typu `agent:ready` nie tworzymy — ten plik jest słownikiem.
