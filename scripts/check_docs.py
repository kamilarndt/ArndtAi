#!/usr/bin/env python3
"""Bramka prawdy dokumentów: stare frazy i liczby nie mogą wrócić.

Sprawdza README.md, docs/ARCHITECTURE.md i docs/STATUS.md. Uruchamiane
w `make verify`; kod wyjścia 1 = dokument kłamie względem kodu.

Uzycie:
    python3 scripts/check_docs.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    ROOT / "README.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "STATUS.md",
]

# (fraza, dlaczego jest zakazana)
FORBIDDEN = [
    ("Trzy narzędzia", "perimetr ma 6 narzędzi (tools::NAMES)"),
    ("34 test", "jest 265 testów unit + 29 integration"),
    ("39/39", "demo ma 47/47 sprawdzeń"),
    ("39 sprawd", "demo ma 47 sprawdzeń"),
    ("bez CI po stronie GitHuba", "CI działa w .github/workflows/verify.yml"),
    ("repo prywatne", "repo jest publiczne"),
    ("v0.1", "wersja crate to 1.0.0"),
    ("232 unit", "jest 265 testów unit"),
]


def check_files(paths: list[Path]) -> list[tuple[Path, int, str]]:
    """Zwraca (plik, linia, fraza); brak pliku to linia 0."""
    findings: list[tuple[Path, int, str]] = []
    for path in paths:
        if not path.is_file():
            findings.append((path, 0, "brak pliku"))
            continue
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            for phrase, _ in FORBIDDEN:
                if phrase in line:
                    findings.append((path, lineno, phrase))
    return findings


def main() -> int:
    findings = check_files(FILES)
    if findings:
        reasons = dict(FORBIDDEN)
        for path, lineno, phrase in findings:
            where = "?" if lineno == 0 else str(lineno)
            reason = "plik musi istnieć" if lineno == 0 else reasons.get(phrase, "")
            print(f"FAIL {path.relative_to(ROOT) if path.is_absolute() and path.exists() else path}:{where}: {phrase} — {reason}")
        print(f"DOCS FAIL: {len(findings)} nieaktualnych wpisów")
        return 1
    print(f"DOCS OK ({len(FILES)} pliki, {len(FORBIDDEN)} zakazanych fraz)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
