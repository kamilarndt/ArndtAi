"""ArndtAI Python host — walking skeleton (T2), profile (T7), pamiec (T5).

Moduły:
- `mcp`      — klient stdio JSON-RPC do trust core (`ardntai mcp`)
- `store`    — SQLite `.agent/state.db` (WAL, jedyny writer: ten host)
- `loop`     — pętla: bramki (allowlista, schemat, profil, budżet), plan, stan
- `profiles` — profil agenta: podzbiór narzędzi, poziom pamięci, persona
- `memory`   — sekcje pamięci, budżet tokenów, fakty z proweniencją, FTS5
- `persona`  — karta: cztery pola, `character_book`, budżet, containment
- `provider` — OpenAI-compatible: klucz z ENV/auth file, `tool_calls`, redakcja
- `cli`      — `python3 host/run.py`

Kontrakt: `docs/contracts/mcp.md` (v0.3; klient akceptuje 0.x po majorze). Spec: T2/T3/T5/T6/T7 w
`docs/specs/2026-11-27-python-host-trust-core.md`.
"""

__all__ = ["mcp", "store", "loop", "profiles", "memory", "persona", "cli"]
