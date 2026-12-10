"""Allowlista domen dla `web.fetch` (T27, #32) — host-side.

Perimetr (Rust, `app/src/webfetch.rs`) jest egzekutorem: brak pliku
`<ws>/.agent/web.json` to DENIED wszystkiego, zly JSON/ksztalt to
SCHEMA_ERROR. Ten modul daje hostowi ten sam odczyt PRZED startem
perimetru, zeby zla konfiguracja konczyla sie czystym exit 2 (jak inne
bledy planu/konfigu w `cli.py`), a nie dopiero w trakcie zadania.

Zasady dopasowania (parytet z Rust, test `test_web.py`):
- dokladny host albo wpis `*.sufiks` (jawna subdomena, bez regexow);
- gola `*` i puste wpisy sa odrzucane przy ladowaniu;
- wielkosc liter i koncowa kropka sa normalizowane.
"""

from __future__ import annotations

from pathlib import Path


CONFIG_FILENAME = "web.json"

#: Narzedzie, ktorego plan wyzwala weryfikacje konfigu.
WEB_TOOL = "web.fetch"


class WebConfigError(Exception):
    """Zly `.agent/web.json` — fail-closed, zero efektu sieciowego."""


def config_path(workspace: Path | str) -> Path:
    """Sciezka pliku allowlisty w workspace."""
    return Path(workspace) / ".agent" / CONFIG_FILENAME


def load_allowlist(workspace: Path | str) -> list[str]:
    """Wczytuje i normalizuje allowliste; brak pliku to pusta lista.

    Pusta lista znaczy "siec zamknieta" (perimetr DENIED-uje kazdy fetch) —
    to legalny stan, nie blad. Bledem (WebConfigError) jest tylko zly JSON
    albo zly ksztalt: brak klucza `allow`, nie-tablica, nie-stringi, puste
    wpisy albo gola `*`.
    """
    path = config_path(workspace)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise WebConfigError("nie mozna odczytac {}: {}".format(path, exc)) from exc
    import json as _json

    try:
        data = _json.loads(raw)
    except ValueError as exc:
        raise WebConfigError("zly JSON w {}: {}".format(path, exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("allow"), list):
        raise WebConfigError(
            "{} musi miec {{\"allow\":[...]}}".format(path)
        )
    allow: list[str] = []
    for entry in data["allow"]:
        if not isinstance(entry, str):
            raise WebConfigError("wpis allowlisty musi byc stringiem")
        norm = entry.strip().lower().rstrip(".")
        if not norm or norm == "*":
            raise WebConfigError(
                "pusty wpis albo gola '*' (uzyj dokladnego hosta lub '*.sufiks')"
            )
        allow.append(norm)
    return allow


def host_allowed(host: str, allow: list[str]) -> bool:
    """Parzystosc z `host_allowed` w Ruście: dokladnie albo `*.sufiks`."""
    norm = host.strip().lower().rstrip(".")
    for entry in allow:
        if entry.startswith("*."):
            suffix = entry[2:]
            if (
                len(norm) > len(suffix)
                and norm.endswith(suffix)
                and norm[len(norm) - len(suffix) - 1] == "."
            ):
                return True
        elif norm == entry:
            return True
    return False


def ensure_config_for_plan(workspace: Path | str, plan) -> None:
    """Weryfikacja przed startem: plan z `web.fetch` wymaga poprawnego konfigu.

    Brak pliku = siec zamknieta (legalne, perimetr odmowi krokiem DENIED).
    Zly JSON/ksztalt = WebConfigError (caller mapuje na exit 2).
    """
    if plan is None:
        return
    if not any(getattr(a, "tool", None) == WEB_TOOL for a in plan):
        return
    load_allowlist(workspace)
