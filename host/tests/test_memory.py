"""Pamięć (T5): budżet, priorytety, proweniencja, supersede, FTS, CLI."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from util import REPO, WorkspaceCase, run_host

from ardntai_py import memory as mem

PROFILES = REPO / "profiles"


def section(name: str, chars: int) -> mem.Section:
    return mem.make_section(name, name[0] * chars)


class FactTest(WorkspaceCase):
    def test_render_and_parse_roundtrip_keeps_provenance(self) -> None:
        fact = mem.Fact(
            key="jezyk",
            text="Host jest w Pythonie",
            source_session="s-abc",
            date="2026-11-28",
            confidence=0.9,
        )
        parsed = mem.parse_facts(mem.render_facts([fact]))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].key, "jezyk")
        self.assertEqual(parsed[0].text, "Host jest w Pythonie")
        self.assertEqual(parsed[0].source_session, "s-abc")
        self.assertEqual(parsed[0].date, "2026-11-28")
        self.assertAlmostEqual(parsed[0].confidence, 0.9)

    def test_newer_fact_supersedes_older(self) -> None:
        old = mem.Fact("motyw", "ciemny", "s-1", "2026-11-27", 0.5)
        new = mem.Fact("motyw", "jasny", "s-2", "2026-11-28", 0.5)
        facts = mem.supersede([old], new)
        self.assertEqual(len(facts), 1)
        self.assertEqual(facts[0].text, "jasny")
        self.assertEqual(facts[0].source_session, "s-2")

    def test_older_fact_does_not_override_newer(self) -> None:
        new = mem.Fact("motyw", "jasny", "s-2", "2026-11-28", 0.5)
        old = mem.Fact("motyw", "ciemny", "s-1", "2026-11-26", 0.9)
        facts = mem.supersede([new], old)
        self.assertEqual(facts[0].text, "jasny")

    def test_same_date_higher_confidence_wins(self) -> None:
        weak = mem.Fact("motyw", "ciemny", "s-1", "2026-11-28", 0.4)
        strong = mem.Fact("motyw", "jasny", "s-2", "2026-11-28", 0.8)
        self.assertEqual(mem.supersede([weak], strong)[0].text, "jasny")
        self.assertEqual(mem.supersede([strong], weak)[0].text, "jasny")

    def test_identical_fact_is_a_duplicate_not_a_supersede(self) -> None:
        one = mem.Fact("motyw", "ciemny", "s-1", "2026-11-28", 0.5)
        same = mem.Fact("motyw", "ciemny", "s-2", "2026-11-28", 0.5)
        self.assertEqual(len(mem.supersede([one], same)), 1)

    def test_twenty_fact_probe_then_supersede_keeps_count(self) -> None:
        for index in range(20):
            mem.add_fact(
                self.ws,
                mem.Fact(
                    key="f{}".format(index),
                    text="fakt numer {}".format(index),
                    source_session="s-{}".format(index),
                    date="2026-11-27",
                    confidence=0.5,
                ),
            )
        facts = mem.load_facts(self.ws)
        self.assertEqual(len(facts), 20)
        self.assertTrue((self.ws / "memory" / "facts.md").is_file())
        self.assertTrue(all(f.source_session.startswith("s-") for f in facts))

        mem.add_fact(
            self.ws,
            mem.Fact("f7", "zaktualizowany fakt", "s-new", "2026-11-28", 0.9),
        )
        facts = mem.load_facts(self.ws)
        self.assertEqual(len(facts), 20, "supersede nie tworzy duplikatu")
        updated = [fact for fact in facts if fact.key == "f7"]
        self.assertEqual(updated[0].text, "zaktualizowany fakt")
        self.assertEqual(updated[0].source_session, "s-new")

    def test_missing_key_is_derived_from_text(self) -> None:
        facts = mem.supersede([], mem.Fact("", "Ala ma kota"))
        self.assertEqual(facts[0].key, "ala ma kota")
        self.assertEqual(len(mem.supersede(facts, mem.Fact("", "Ala ma kota"))), 1)


class SelectTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sections = [
            section("profile", 400),   # 100 tokenów
            section("project", 200),   # 50
            section("facts", 800),     # 200
            section("episodes", 1600), # 400
            section("fts", 1200),      # 300
        ]

    def test_budget_keeps_high_priority_and_drops_low(self) -> None:
        kept = mem.select(self.sections, 400)
        self.assertEqual([s.name for s in kept], ["profile", "project", "facts"])
        self.assertLessEqual(sum(s.tokens for s in kept), 400)

    def test_budget_drops_from_the_lowest_priority(self) -> None:
        kept = mem.select(self.sections, 1000)
        self.assertEqual(
            [s.name for s in kept], ["profile", "project", "facts", "episodes"]
        )
        self.assertNotIn("fts", [s.name for s in kept])

    def test_profile_survives_a_tiny_budget(self) -> None:
        kept = mem.select(self.sections, 1)
        self.assertEqual([s.name for s in kept], ["profile"])

    def test_large_budget_keeps_everything_in_priority_order(self) -> None:
        kept = mem.select(self.sections, 10000)
        self.assertEqual(
            [s.name for s in kept],
            ["profile", "project", "facts", "episodes", "fts"],
        )

    def test_vault_is_kept_before_facts(self) -> None:
        sections = [
            section("profile", 400),  # 100
            section("project", 200),  # 50
            section("vault", 800),    # 200
            section("facts", 800),    # 200
        ]
        kept = mem.select(sections, 400)  # 350 mieści się bez faktów
        self.assertEqual([s.name for s in kept], ["profile", "project", "vault"])
        self.assertLessEqual(sum(s.tokens for s in kept), 400)

    def test_vault_falls_after_project_when_budget_shrinks(self) -> None:
        sections = [
            section("profile", 400),  # 100
            section("project", 200),  # 50
            section("vault", 800),    # 200
            section("facts", 800),    # 200
        ]
        kept = mem.select(sections, 300)  # zostaje 150 miejsca: vault nie wchodzi
        self.assertEqual([s.name for s in kept], ["profile", "project"])


class ContextTest(WorkspaceCase):
    def test_no_files_means_empty_sections_without_error(self) -> None:
        self.assertEqual(mem.context_sections("cokolwiek", self.ws), [])
        self.assertEqual(mem.load_facts(self.ws), [])
        self.assertIsNone(mem.profile_text(self.ws))

    def test_lite_reads_profile_and_project_only(self) -> None:
        (self.ws / "profile.md").write_text("Profil agenta", encoding="utf-8")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "project.md").write_text("Projekt", encoding="utf-8")
        (self.ws / "memory" / "facts.md").write_text(
            "- **a** — fakt (source_session=s, date=2026-11-28, confidence=0.5)",
            encoding="utf-8",
        )
        names = [s.name for s in mem.context_sections("x", self.ws, level="lite")]
        self.assertEqual(names, ["profile", "project"])

    def test_pro_adds_facts_and_episodes_but_not_graph(self) -> None:
        (self.ws / "profile.md").write_text("Profil", encoding="utf-8")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "facts.md").write_text("- fakt", encoding="utf-8")
        (self.ws / "memory" / "episodes.md").write_text("Odcinek", encoding="utf-8")
        (self.ws / "memory" / "graph.md").write_text("Graf", encoding="utf-8")
        names = [s.name for s in mem.context_sections("x", self.ws, level="pro")]
        self.assertEqual(names, ["profile", "facts", "episodes"])

    def test_ultra_adds_graph(self) -> None:
        (self.ws / "profile.md").write_text("Profil", encoding="utf-8")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "graph.md").write_text("Graf", encoding="utf-8")
        names = [s.name for s in mem.context_sections("x", self.ws, level="ultra")]
        self.assertEqual(names, ["profile", "graph"])

    def test_profile_is_never_cut_by_the_budget(self) -> None:
        (self.ws / "profile.md").write_text("x" * 4000, encoding="utf-8")
        sections = mem.context_sections("x", self.ws, level="lite", budget=1)
        self.assertEqual([s.name for s in sections], ["profile"])
        self.assertGreater(sections[0].tokens, 1, "profil zostaje nawet nad budżetem")

    def test_unknown_level_is_an_error(self) -> None:
        with self.assertRaises(mem.MemoryError):
            mem.context_sections("x", self.ws, level="max")

    def test_non_utf8_memory_files_are_skipped_not_fatal(self) -> None:
        (self.ws / "profile.md").write_bytes(b"\xff\xfe profil")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "project.md").write_bytes(b"\xff projekt")
        self.assertEqual(
            mem.context_sections("x", self.ws, level="lite"), []
        )
        self.assertIsNone(mem.profile_text(self.ws))


class FtsTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        transcripts = self.ws / ".agent" / "transcripts"
        transcripts.mkdir(parents=True)
        (transcripts / "s-1.jsonl").write_text(
            json.dumps(
                {"kind": "tool_result", "text": "kryptonim ZORZA w notatce"},
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    def test_fts_finds_a_word_from_the_host_transcript(self) -> None:
        found = mem.search_transcripts(self.ws, "ZORZA")
        if found is None:
            self.skipTest("SQLite bez FTS5")
        self.assertIn("ZORZA", found)
        self.assertIn("s-1", found)

    def test_pro_context_includes_the_fts_section(self) -> None:
        if mem.search_transcripts(self.ws, "ZORZA") is None:
            self.skipTest("SQLite bez FTS5")
        names = [
            s.name for s in mem.context_sections("ZORZA", self.ws, level="pro")
        ]
        self.assertIn("fts", names)

    def test_non_utf8_transcript_is_skipped(self) -> None:
        (self.ws / ".agent" / "transcripts" / "bad.jsonl").write_bytes(b"\xff\xfe")
        self.assertIsNone(mem.search_transcripts(self.ws, "cokolwiek"))


class VaultTest(WorkspaceCase):
    def _vault(self, index: str | None = None) -> None:
        path = self.ws / ".agent-memory" / "vault"
        path.mkdir(parents=True)
        if index is not None:
            (path / "index.md").write_text(index, encoding="utf-8")

    def test_absent_vault_means_no_section(self) -> None:
        names = [s.name for s in mem.context_sections("x", self.ws, level="pro")]
        self.assertNotIn("vault", names)
        self.assertIsNone(mem.vault_section(self.ws))

    def test_empty_vault_means_no_section(self) -> None:
        self._vault()
        self.assertIsNone(mem.vault_section(self.ws))

    def test_index_and_notes_build_a_section_with_header(self) -> None:
        self._vault("# Second brain — index\n\n- [Nota](nota.md)\n")
        vault = self.ws / ".agent-memory" / "vault"
        (vault / "nota.md").write_text("# Nota\n\ntresc notatki", encoding="utf-8")
        (vault / "druga.md").write_text("# Druga\n\ninna tresc", encoding="utf-8")

        found = mem.vault_section(self.ws)
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.name, "vault")
        self.assertEqual(found.priority, 2)
        self.assertIn("(2 notatek, ~", found.text)
        self.assertIn("tokenow)", found.text)
        self.assertLessEqual(found.tokens, mem.DEFAULT_BUDGET_TOKENS)
        self.assertIn("- [Nota](nota.md)", found.text)
        self.assertIn("tresc notatki", found.text)
        self.assertIn("inna tresc", found.text)

    def test_index_comes_first_then_notes_newest_first(self) -> None:
        self._vault("# INDEX-MARKER\n")
        vault = self.ws / ".agent-memory" / "vault"
        old = vault / "stara.md"
        new = vault / "nowa.md"
        old.write_text("STARA-TRESC", encoding="utf-8")
        new.write_text("NOWA-TRESC", encoding="utf-8")
        os.utime(old, ns=(1_000_000_000, 1_000_000_000))
        os.utime(new, ns=(2_000_000_000, 2_000_000_000))

        text = mem.vault_section(self.ws).text
        self.assertLess(text.index("INDEX-MARKER"), text.index("NOWA-TRESC"))
        self.assertLess(text.index("NOWA-TRESC"), text.index("STARA-TRESC"))

    def test_non_utf8_note_is_skipped(self) -> None:
        self._vault("# index\n")
        vault = self.ws / ".agent-memory" / "vault"
        (vault / "dobra.md").write_text("DOBRA-TRESC", encoding="utf-8")
        (vault / "zla.md").write_bytes(b"\xff\xfe ZLA")

        found = mem.vault_section(self.ws)
        assert found is not None
        self.assertIn("DOBRA-TRESC", found.text)
        self.assertNotIn("ZLA", found.text)
        self.assertIn("(1 notatek, ~", found.text)

    def test_lite_level_does_not_read_the_vault(self) -> None:
        self._vault("# index\n\n- [Nota](nota.md)\n")
        (self.ws / ".agent-memory" / "vault" / "nota.md").write_text(
            "TRESC", encoding="utf-8"
        )
        names = [s.name for s in mem.context_sections("x", self.ws, level="lite")]
        self.assertNotIn("vault", names)
        names = [s.name for s in mem.context_sections("x", self.ws, level="ultra")]
        self.assertIn("vault", names)

    def test_ingest_shaped_vault_reaches_context_after_profile(self) -> None:
        # Dokladnie to, co zapisuje `vault::ingest` w rdzeniu.
        self._vault("# Second brain — index\n\n- [Nota](nota.md)\n")
        (self.ws / ".agent-memory" / "vault" / "nota.md").write_text(
            "# Nota\n\ntresc", encoding="utf-8"
        )
        (self.ws / "profile.md").write_text("Profil", encoding="utf-8")
        sections = mem.context_sections("x", self.ws, level="pro")
        names = [s.name for s in sections]
        self.assertEqual(names, ["profile", "vault"])
        vault = sections[1]
        self.assertEqual(vault.priority, 2)
        self.assertIn("(1 notatek, ~", vault.text)
        self.assertIn("- [Nota](nota.md)", vault.text)
        self.assertIn("tresc", vault.text)

    def test_symlinks_in_the_vault_are_never_followed(self) -> None:
        self._vault("# index\n")
        vault = self.ws / ".agent-memory" / "vault"
        (vault / "zwykla.md").write_text("ZWYKLA-TRESC", encoding="utf-8")
        outside = Path(tempfile.mkdtemp(prefix="ardntai-vault-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        secret = outside / "secret.txt"
        secret.write_text("SEKRET-POZA-WORKSPACE", encoding="utf-8")
        os.symlink(secret, vault / "leak.md")
        os.symlink("/etc/hostname", vault / "host.md")

        found = mem.vault_section(self.ws)
        assert found is not None
        self.assertIn("ZWYKLA-TRESC", found.text)
        self.assertNotIn("SEKRET-POZA-WORKSPACE", found.text)
        self.assertNotIn("leak.md", found.text)
        self.assertNotIn("host.md", found.text)
        self.assertIn("(1 notatek, ~", found.text)

    def test_symlinked_index_is_ignored(self) -> None:
        vault = self.ws / ".agent-memory" / "vault"
        vault.mkdir(parents=True)
        outside = self.ws.parent / "ardntai-index-secret-{}.txt".format(os.getpid())
        outside.write_text("SEKRETNY-INDEX", encoding="utf-8")
        self.addCleanup(outside.unlink, )
        os.symlink(outside, vault / "index.md")
        (vault / "nota.md").write_text("NOTATKA", encoding="utf-8")

        found = mem.vault_section(self.ws)
        assert found is not None
        self.assertNotIn("SEKRETNY-INDEX", found.text)
        self.assertIn("NOTATKA", found.text)

    def test_vault_directory_symlink_outside_is_rejected(self) -> None:
        outside = Path(tempfile.mkdtemp(prefix="ardntai-evil-vault-"))
        self.addCleanup(shutil.rmtree, outside, True)
        (outside / "index.md").write_text("# EVIL-INDEX", encoding="utf-8")
        (outside / "evil.md").write_text("EVIL-NOTATKA", encoding="utf-8")
        base = self.ws / ".agent-memory"
        base.mkdir(parents=True)
        os.symlink(outside, base / "vault")

        self.assertIsNone(mem.vault_section(self.ws))
        names = [s.name for s in mem.context_sections("x", self.ws, level="pro")]
        self.assertNotIn("vault", names)

        # Zwykly katalog po usunieciu symlinka dziala, a index jest pierwszy.
        os.unlink(base / "vault")
        (base / "vault").mkdir()
        (base / "vault" / "index.md").write_text("# INDEX-OK", encoding="utf-8")
        (base / "vault" / "nota.md").write_text("NOTATKA-OK", encoding="utf-8")
        found = mem.vault_section(self.ws)
        assert found is not None
        self.assertLess(found.text.index("# INDEX-OK"), found.text.index("NOTATKA-OK"))

    def test_huge_note_is_read_only_to_the_budget(self) -> None:
        self._vault("# index\n")
        huge = self.ws / ".agent-memory" / "vault" / "ogromna.md"
        huge.write_bytes(b"# Ogromna\n" + b"x" * (8 * 1024 * 1024))

        found = mem.vault_section(self.ws, budget=300)
        assert found is not None
        self.assertLessEqual(found.tokens, 300)
        self.assertLessEqual(len(found.text), 300 * 4)
        self.assertIn("…", found.text)

        # Sama funkcja odczytu nie bierze wiecej niz limit budzetu.
        fd = mem._open_vault(self.ws)
        assert fd is not None
        try:
            text = mem._read_note_at(fd, "ogromna.md", 300 * 4 + 1)
        finally:
            os.close(fd)
        assert text is not None
        self.assertLessEqual(len(text.encode("utf-8")), 300 * 4 + 1)

    def test_future_mtime_is_clamped_and_order_falls_back_to_name(self) -> None:
        self._vault("# index\n")
        vault = self.ws / ".agent-memory" / "vault"
        a = vault / "a.md"
        b = vault / "b.md"
        a.write_text("A-TRESC", encoding="utf-8")
        b.write_text("B-TRESC", encoding="utf-8")
        os.utime(a, ns=(4_102_444_800_000_000_000, 4_102_444_800_000_000_000))
        os.utime(b, ns=(4_133_980_800_000_000_000, 4_133_980_800_000_000_000))

        text = mem.vault_section(self.ws).text
        self.assertLess(text.index("a.md"), text.index("b.md"))

    def test_note_count_is_capped(self) -> None:
        self._vault("# index\n")
        vault = self.ws / ".agent-memory" / "vault"
        for index in range(mem.MAX_NOTES + 5):
            (vault / "n{:03d}.md".format(index)).write_text(
                "notatka {}".format(index), encoding="utf-8"
            )
        found = mem.vault_section(self.ws, budget=100000)
        assert found is not None
        self.assertIn("({} notatek".format(mem.MAX_NOTES), found.text)


class CliContextTest(WorkspaceCase):
    def _write_base(self) -> None:
        (self.ws / "profile.md").write_text("Profil: tester pamieci.", encoding="utf-8")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "project.md").write_text("Projekt: host.", encoding="utf-8")
        (self.ws / "memory" / "facts.md").write_text(
            "- **jezyk** — Python (source_session=s-1, date=2026-11-28, confidence=0.9)",
            encoding="utf-8",
        )

    def test_show_context_prints_sections_and_token_counter(self) -> None:
        self._write_base()
        result = run_host(["-w", str(self.ws), "--show-context", "zbierz notatki"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("CONTEXT level=lite", result.stdout)
        self.assertIn("used=", result.stdout)
        self.assertIn("SECTION profile priority=0", result.stdout)
        self.assertIn("SECTION project priority=1", result.stdout)
        self.assertNotIn("SECTION facts", result.stdout)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_profile_sets_the_memory_level_and_budget_cuts(self) -> None:
        self._write_base()
        target = self.ws / "profiles"
        target.mkdir()
        shutil.copy(PROFILES / "research.json", target / "research.json")
        result = run_host(
            [
                "-w", str(self.ws),
                "--profile", "research",
                "--show-context",
                "zbierz notatki",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PROFILE research", result.stdout)
        self.assertIn("CONTEXT level=pro", result.stdout)
        self.assertIn("SECTION facts priority=3", result.stdout)

        cut = run_host(
            [
                "-w", str(self.ws),
                "--show-context",
                "--memory-budget", "1",
                "zbierz notatki",
            ]
        )
        self.assertEqual(cut.returncode, 0, cut.stdout + cut.stderr)
        self.assertIn("sections=1", cut.stdout)
        self.assertIn("SECTION profile", cut.stdout)
        self.assertNotIn("SECTION project", cut.stdout)

    def _write_vault(self) -> None:
        vault = self.ws / ".agent-memory" / "vault"
        vault.mkdir(parents=True)
        (vault / "index.md").write_text(
            "# Second brain — index\n\n- [Nota](nota.md)\n", encoding="utf-8"
        )
        (vault / "nota.md").write_text(
            "# Nota\n\ntresc notatki z vaulta", encoding="utf-8"
        )

    def test_show_context_prints_vault_before_facts(self) -> None:
        self._write_base()
        self._write_vault()
        target = self.ws / "profiles"
        target.mkdir()
        shutil.copy(PROFILES / "research.json", target / "research.json")
        result = run_host(
            [
                "-w", str(self.ws),
                "--profile", "research",
                "--show-context",
                "zbierz notatki",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SECTION vault priority=2", result.stdout)
        self.assertIn("(1 notatek, ~", result.stdout)
        self.assertIn("tresc notatki z vaulta", result.stdout)
        self.assertLess(
            result.stdout.index("SECTION vault"), result.stdout.index("SECTION facts")
        )

    def test_show_context_without_vault_is_not_an_error(self) -> None:
        self._write_base()
        target = self.ws / "profiles"
        target.mkdir()
        shutil.copy(PROFILES / "research.json", target / "research.json")
        result = run_host(
            [
                "-w", str(self.ws),
                "--profile", "research",
                "--show-context",
                "zbierz notatki",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("SECTION vault", result.stdout)
        self.assertIn("SECTION profile priority=0", result.stdout)

    def test_show_context_survives_non_utf8_files(self) -> None:
        (self.ws / "profile.md").write_bytes(b"\xff\xfe profil")
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "project.md").write_bytes(b"\xff projekt")
        target = self.ws / "profiles"
        target.mkdir()
        shutil.copy(PROFILES / "research.json", target / "research.json")
        transcripts = self.ws / ".agent" / "transcripts"
        transcripts.mkdir(parents=True)
        (transcripts / "bad.jsonl").write_bytes(b"\xff\xfe")

        result = run_host(
            [
                "-w", str(self.ws),
                "--profile", "research",
                "--show-context",
                "zbierz notatki",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertIn("sections=0", result.stdout)


if __name__ == "__main__":
    unittest.main()
