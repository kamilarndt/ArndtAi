"""Szablony startowe (T19, #24): jeden szablon zamiast skladania profilu,
pamieci i persony recznie.

`--init <szablon> -w <ws>` kopiuje drzewo `templates/<szablon>/` do
workspace: brakujace pliki jako `copied`, istniejace jako `skipped` (bez
nadpisywania, exit 0). Nieznany szablon, `..` i ucieczka symlinkiem to
`InitError` (CLI: exit 2, zero kopiowania). Szablony nie maja sekretow ani
aktywnych polityk (`policies/` to sam `README.md` — default-deny po
inicjalizacji, jak T13a).
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TEMPLATES_DIR = REPO / "templates"

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class InitError(Exception):
    """Fail-closed: zla nazwa, brak szablonu albo ucieczka poza katalog."""


@dataclass(frozen=True)
class CopiedFile:
    """Jeden plik szablonu: `rel` wzgledem workspace, `status`."""

    rel: str
    status: str  # "copied" | "skipped" | "skipped-symlink"


def list_templates() -> list[str]:
    """Posortowane nazwy szablonow (podkatalogi `templates/`)."""
    if not TEMPLATES_DIR.is_dir():
        return []
    return sorted(
        entry.name for entry in TEMPLATES_DIR.iterdir() if entry.is_dir()
    )


def resolve_template(name: str) -> Path:
    """Katalog szablonu po walidacji nazwy i containment (bez odczytu)."""
    if not name or not NAME_RE.match(name) or name in (".", ".."):
        raise InitError("nieznany szablon {!r}".format(name))
    root = TEMPLATES_DIR.resolve()
    candidate = (root / name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise InitError("nieznany szablon {!r}".format(name))
    if not candidate.is_dir():
        raise InitError("nieznany szablon {!r}".format(name))
    return candidate


def init_workspace(name: str, workspace: Path) -> list[CopiedFile]:
    """Kopiuje szablon do workspace; istniejace pliki pomija (SKIP).

    Nie tworzy `.agent` ani zadnego stanu — czysta kopia plikow.
    Symlinkow ze szablonu nie sledzi (pomija z wpisem).
    """
    source = resolve_template(name)
    done: list[CopiedFile] = []
    for dirpath, _dirnames, filenames in os.walk(source, followlinks=False):
        for filename in sorted(filenames):
            src = Path(dirpath) / filename
            rel = src.relative_to(source).as_posix()
            if src.is_symlink():
                done.append(CopiedFile(rel, "skipped-symlink"))
                continue
            dest = workspace / rel
            if dest.exists() or dest.is_symlink():
                done.append(CopiedFile(rel, "skipped"))
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            done.append(CopiedFile(rel, "copied"))
    return done
