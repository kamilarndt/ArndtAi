"""ArndtAI Python host — walking skeleton (T2).

Moduły:
- `mcp`   — klient stdio JSON-RPC do trust core (`ardntai mcp`)
- `store` — SQLite `.agent/state.db` (WAL, jedyny writer: ten host)
- `loop`  — pętla: bramki (allowlista, schemat, budżet), plan, stan
- `cli`   — `python3 host/run.py`

Kontrakt: `docs/contracts/mcp.md` (v0.3; klient akceptuje 0.x po majorze). Spec: T2 w
`docs/specs/2026-11-27-python-host-trust-core.md`.
"""

__all__ = ["mcp", "store", "loop", "cli"]
