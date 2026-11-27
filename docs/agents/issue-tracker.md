# Issue tracker — GitHub Issues

Issue dla ArndtAi żyją w GitHub Issues: `kamilarndt/ArndtAi` (publiczne).

## Komendy

- lista: `gh issue list --repo kamilarndt/ArndtAi`
- odczyt: `gh issue view <n> --repo kamilarndt/ArndtAi --comments`
- nowe: `gh issue create --repo kamilarndt/ArndtAi --title "..." --body-file /tmp/opencode/issue-<n>.md`
- komentarz: `gh issue comment <n> --repo kamilarndt/ArndtAi --body-file /tmp/opencode/comment-<n>.md`
- etykieta: `gh issue edit <n> --repo kamilarndt/ArndtAi --add-label <label>`
- zamknięcie: `gh issue close <n> --repo kamilarndt/ArndtAi`

## Reguły

1. Treść issue po polsku — tak jak dokumenty repo.
2. Długie body przez `--body-file`, nie przez `--body` z heredokiem pełnym backticków.
3. Jedno issue = jeden vertical slice, który działa samodzielnie. Blokery nazwane
   w treści: `Blokowany przez: #N`, `Blokuje: #N`.
4. Zamknięcie wymaga dowodu: link do commita + wynik `make verify` w komentarzu.
5. PRD z `to-prd` ląduje jako issue; etykietę `ready-for-agent` dostaje dopiero
   po triage, nie od razu.
