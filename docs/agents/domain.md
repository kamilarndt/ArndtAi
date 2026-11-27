# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root. Created 2026-11-27, when the terms behind ADR-006 were resolved. Extend it when a new domain term is settled; do not scaffold terms before they are decided.
- **`docs/architecture/adr/`**: read ADRs that touch the area you're about to work in. **This is not `docs/adr/`** — that path does not exist in this repo.
- **`docs/contracts/`**: frozen wire formats (`mcp.md`, `events.md`). Changing one requires a new version, not an in-place edit (rule 1 in `AGENTS.md`).
- **`docs/re/`**: decision notes, deviations and debt. Supporting context, not ADRs.

If any of these files don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront.

## File structure

Single-context repo (this one):

```
/
├── GLOSSARY.md                 ← created lazily
├── docs/
│   ├── architecture/adr/       ← ADR-001 … ADR-006
│   ├── contracts/              ← frozen formats
│   └── agents/                 ← this configuration
└── app/src/
```

There is no `GLOSSARY-MAP.md` and no monorepo signal: single-context.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0007 (event-sourced orders), but worth reopening because…_

## Numeracja ADR-ów

Najwyższy numer to `ADR-006`. Numery 004 są **zdublowane**
(`ADR-004-language-split.md`, `ADR-004-plugins.md`), a starych plików nie
przenumerowujemy bez osobnej decyzji: nowy ADR bierze `ADR-007`.
`ADR-004-language-split.md` jest oznaczony jako zastąpiony przez `ADR-006`.
