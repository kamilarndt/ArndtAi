#!/usr/bin/env python3
"""Testy bramki dokumentów (stdlib unittest).

Uruchomienie tak jak w Makefile:
    cd scripts && python3 -m unittest test_check_docs.py
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import check_docs


class CheckDocsTest(unittest.TestCase):
    def write(self, text: str) -> Path:
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=".md", delete=False, encoding="utf-8"
        )
        tmp.write(text)
        tmp.close()
        self.addCleanup(lambda: Path(tmp.name).unlink(missing_ok=True))
        return Path(tmp.name)

    def test_clean_document_has_no_findings(self) -> None:
        path = self.write(
            "# Dokument\n\n"
            "265 testów, demo 47/47, 6 narzędzi.\n"
            "Kontrakt MCP v0.1, wersja v0.10, 134 testy, 139/39, 139 sprawdzen.\n"
            "Repo jest publiczne.\n"
        )
        self.assertEqual(check_docs.check_files([path]), [])

    def test_every_forbidden_phrase_is_reported(self) -> None:
        path = self.write(
            "# Stare\n\n"
            "Trzy narzędzia i 34 testy.\n"
            "Demo 39/39 oraz 39 sprawdzen.\n"
            "bez CI po stronie GitHuba, repo prywatne, (v0.1), 232 unit.\n"
        )
        findings = check_docs.check_files([path])
        found = {label for _, _, label in findings}
        expected = {label for label, _, _ in check_docs.FORBIDDEN}
        self.assertEqual(found, expected)

    def test_number_boundaries_do_not_match_longer_numbers(self) -> None:
        path = self.write("134 testy, 139/39, 139 sprawdzen, v0.10, v0.1.2.\n")
        self.assertEqual(check_docs.check_files([path]), [])

    def test_reports_file_and_line_number(self) -> None:
        path = self.write("linia 1\nlinia 2 z frazą Trzy narzędzia\n")
        findings = check_docs.check_files([path])
        self.assertEqual(len(findings), 1)
        _, line, label = findings[0]
        self.assertEqual(line, 2)
        self.assertEqual(label, "Trzy narzędzia")

    def test_missing_file_is_reported(self) -> None:
        missing = Path("/nonexistent/README.md")
        findings = check_docs.check_files([missing])
        self.assertEqual(len(findings), 1)
        self.assertIn("brak pliku", findings[0][2])

    def test_gated_files_cover_review_targets(self) -> None:
        names = {path.name for path in check_docs.FILES}
        self.assertTrue(
            {"AGENTS.md", "BIG-PICTURE.md", "README.md", "tui-parity.md"} <= names
        )


if __name__ == "__main__":
    unittest.main()
