#!/usr/bin/env python3
"""Bramka prawdy dokumentów: stare frazy i liczby nie mogą wrócić.

Sprawdza README, AGENTS, BIG-PICTURE, ARCHITECTURE, STATUS, mapę docs
i notatkę o parity TUI. Uruchamiane w `make verify`; kod wyjścia 1 =
dokument kłamie względem kodu.

Wzorce mają granice liczb/słów i kontekst: „34 test” nie łapie „134 testy”,
„v0.1” łapie wersję produktu (`(v0.1)`, nagłówek, „wersja v0.1”), ale nie
„v0.10”, „v0.1.2” ani legalne „kontrakt MCP v0.1”.

Uzycie:
    python3 scripts/check_docs.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "BIG-PICTURE.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "STATUS.md",
    ROOT / "docs" / "README.md",
    ROOT / "docs" / "re" / "tui-parity.md",
]

# (etykieta, wzorzec, dlaczego jest zakazana)
FORBIDDEN = [
    ("Trzy narzędzia", r"\btrzy\s+narzędzia\b", "perimetr ma 6 narzędzi (tools::NAMES)"),
    ("34 test", r"(?<!\d)34\s+test", "jest 265 testów unit + 29 integration"),
    ("39/39", r"(?<!\d)39/39(?!\d)", "demo ma 47/47 sprawdzeń"),
    ("39 sprawd", r"(?<!\d)39\s+sprawd", "demo ma 47 sprawdzeń"),
    (
        "bez CI po stronie GitHuba",
        r"bez\s+CI\s+po\s+stronie\s+GitHuba",
        "CI działa w .github/workflows/verify.yml",
    ),
    (
        "repo prywatne",
        r"\b(?:repo|repozytorium)\s+prywatne\b",
        "repo jest publiczne",
    ),
    (
        "v0.1",
        r"(?:\(v0\.1\)|^\s*#{1,6}\s+v0\.1\b|(?:wersja|wydanie|release)\s+v0\.1\b)",
        "wersja crate to 1.0.0",
    ),
    ("232 unit", r"(?<!\d)232\s+unit", "jest 265 testów unit"),
]
COMPILED = [
    (label, re.compile(pattern, re.IGNORECASE), reason)
    for label, pattern, reason in FORBIDDEN
]


def check_files(paths: list[Path]) -> list[tuple[Path, int, str]]:
    """Zwraca (plik, linia, etykieta); brak pliku to linia 0."""
    findings: list[tuple[Path, int, str]] = []
    for path in paths:
        if not path.is_file():
            findings.append((path, 0, "brak pliku"))
            continue
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            for label, pattern, _ in COMPILED:
                if pattern.search(line):
                    findings.append((path, lineno, label))
    return findings


def main() -> int:
    findings = check_files(FILES)
    if findings:
        reasons = {label: reason for label, _, reason in FORBIDDEN}
        for path, lineno, label in findings:
            where = "?" if lineno == 0 else str(lineno)
            if lineno == 0:
                reason = "plik musi istnieć"
                shown = path
            else:
                reason = reasons.get(label, "")
                shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            print(f"FAIL {shown}:{where}: {label} — {reason}")
        print(f"DOCS FAIL: {len(findings)} nieaktualnych wpisów")
        return 1
    print(f"DOCS OK ({len(FILES)} plików, {len(FORBIDDEN)} zakazanych fraz)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
