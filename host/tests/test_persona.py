"""Persona (T6): pola karty, character_book, budzet, containment, CLI."""

from __future__ import annotations

import json
import shutil
import unittest

from util import REPO, WorkspaceCase, run_host

from ardntai_py import persona as p

CARD = REPO / "personality" / "card.json"


def make_card(**overrides) -> p.Card:
    raw = {
        "description": "D" * 40,
        "personality": "P" * 40,
        "scenario": "S" * 40,
        "first_mes": "F" * 40,
        "mes_example": "E" * 40,
        "character_book": [],
    }
    raw.update(overrides)
    return p.parse_card(raw)


def names(sections) -> list[str]:
    return [section.name for section in sections]


def text_of(sections) -> str:
    return "\n\n".join(section.text for section in sections)


class SampleCardTest(unittest.TestCase):
    def test_sample_card_loads_all_four_fields(self) -> None:
        card = p.load_card(CARD)
        self.assertTrue(card.description)
        self.assertTrue(card.personality)
        self.assertTrue(card.scenario)
        self.assertTrue(card.first_mes)
        self.assertTrue(card.mes_example)
        self.assertGreaterEqual(len(card.character_book), 2)


class SectionTest(unittest.TestCase):
    def test_each_field_lands_in_its_own_section(self) -> None:
        card = p.load_card(CARD)
        sections = card.sections("zwykle zadanie", 10_000)
        by_name = {section.name: section for section in sections}
        self.assertEqual(by_name["description"].text, card.description)
        self.assertEqual(by_name["personality"].text, card.personality)
        self.assertEqual(by_name["scenario"].text, card.scenario)
        self.assertEqual(by_name["first_mes"].text, card.first_mes)
        self.assertEqual(by_name["mes_example"].text, card.mes_example)

    def test_first_mes_and_example_only_on_start(self) -> None:
        card = make_card()
        start = names(card.sections("x", 10_000, turn=0))
        later = names(card.sections("x", 10_000, turn=1))
        self.assertIn("first_mes", start)
        self.assertIn("mes_example", start)
        self.assertNotIn("first_mes", later)
        self.assertNotIn("mes_example", later)
        self.assertEqual(
            later,
            ["description", "personality", "scenario"],
        )


class CharacterBookTest(unittest.TestCase):
    def _card(self, *entries) -> p.Card:
        return make_card(character_book=list(entries))

    def test_entry_triggers_on_task_keyword(self) -> None:
        card = self._card(
            {"keywords": ["pamiec"], "content": "fakt ma zrodlo", "priority": 2}
        )
        sections = card.sections("sprawdz pamiec projektu", 10_000)
        self.assertIn("book[0]", names(sections))
        self.assertIn("fakt ma zrodlo", text_of(sections))

    def test_entry_triggers_on_recent_turns(self) -> None:
        card = self._card(
            {"keywords": ["blad"], "content": "przeczytaj kod", "priority": 1}
        )
        sections = card.sections("kontynuuj", 10_000, recent=["byl blad w kroku"])
        self.assertIn("book[0]", names(sections))

    def test_entry_without_keyword_does_not_enter(self) -> None:
        card = self._card({"keywords": ["pamiec"], "content": "tajne", "priority": 1})
        sections = card.sections("napisuj plik", 10_000)
        self.assertNotIn("book[0]", names(sections))
        self.assertNotIn("tajne", text_of(sections))

    def test_keyword_respects_word_boundary(self) -> None:
        card = self._card({"keywords": ["kot"], "content": " zwierze ", "priority": 1})
        self.assertNotIn("book[0]", names(card.sections("kategoria", 10_000)))
        self.assertIn("book[0]", names(card.sections("kot", 10_000)))

    def test_keyword_is_case_insensitive(self) -> None:
        card = self._card({"keywords": ["Pamięć"], "content": "fakt", "priority": 1})
        self.assertIn("book[0]", names(card.sections("sprawdz PAMIĘĆ", 10_000)))

    def test_mes_example_is_cut_before_book(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 40,
                "first_mes": "F" * 40,
                "mes_example": "E" * 100,
                "character_book": [
                    {"keywords": ["k"], "content": "B" * 100, "priority": 0}
                ],
            }
        )
        # 10 + 10 + 25 + 25 = 70 tokenow; 45 zostawia wszystko poza example.
        kept = card.sections("k", 45)
        self.assertEqual(names(kept), ["description", "first_mes", "book[0]"])
        self.assertNotIn("mes_example", names(kept))

    def test_book_is_cut_after_mes_example(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 40,
                "first_mes": "F" * 40,
                "mes_example": "E" * 100,
                "character_book": [
                    {"keywords": ["k"], "content": "B" * 100, "priority": 0}
                ],
            }
        )
        kept = card.sections("k", 20)
        self.assertEqual(names(kept), ["description", "first_mes"])
        self.assertNotIn("mes_example", names(kept))
        self.assertNotIn("book[0]", names(kept))

    def test_first_mes_is_the_third_cut_after_book(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 40,
                "personality": "P" * 40,
                "scenario": "S" * 40,
                "first_mes": "F" * 40,
            }
        )
        # 10 + 10 + 10 + 10 = 40 tokenow. Budzet 30 usuwa juz sam
        # `first_mes`; stale pola 2/1/0 zostaja.
        kept = card.sections("x", 30)
        self.assertEqual(names(kept), ["description", "personality", "scenario"])
        self.assertNotIn("first_mes", names(kept))
        self.assertEqual(len(card.sections("x", 40)), 4, "budzet 40 zostawia first_mes")

    def test_protected_persona_survives_zero_budget(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 400,
                "personality": "P" * 400,
                "scenario": "S" * 400,
            }
        )
        kept = card.sections("x", 0)
        self.assertEqual(names(kept), ["description", "personality", "scenario"])
        self.assertGreater(sum(section.tokens for section in kept), 0)

    def test_very_long_description_does_not_evict_persona(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 4000,
                "personality": "P" * 40,
                "scenario": "S" * 40,
            }
        )
        kept = card.sections("x", 0)
        self.assertEqual(names(kept), ["description", "personality", "scenario"])

    def test_book_priority_decides_what_survives(self) -> None:
        content = "X" * 100
        card = self._card(
            {"keywords": ["k"], "content": content, "priority": 5},
            {"keywords": ["k"], "content": content, "priority": 0},
        )
        kept = card.sections("k", 10 + 10 + 10 + 10 + p.estimate_tokens(content))
        self.assertIn("book[0]", names(kept))
        self.assertNotIn("book[1]", names(kept))

    def test_entry_token_budget_truncates_its_content(self) -> None:
        card = self._card(
            {
                "keywords": ["k"],
                "content": "x" * 100,
                "priority": 1,
                "token_budget": 5,
            }
        )
        section = next(s for s in card.sections("k", 10_000) if s.name == "book[0]")
        self.assertEqual(section.tokens, 5)
        self.assertEqual(len(section.text), 20)


class CardErrorTest(WorkspaceCase):
    def test_bad_json_is_a_readable_card_error(self) -> None:
        path = self.ws / "bad.json"
        path.write_text("{", encoding="utf-8")
        with self.assertRaises(p.CardError) as caught:
            p.load_card(path)
        self.assertIn("niepoprawny JSON", str(caught.exception))
        self.assertIn(str(path), str(caught.exception))

    def test_unknown_top_level_field_is_rejected(self) -> None:
        with self.assertRaises(p.CardError) as caught:
            p.parse_card({"description": "x", "tags": []})
        self.assertIn("tags", str(caught.exception))

    def test_malformed_book_entry_is_rejected(self) -> None:
        with self.assertRaises(p.CardError) as caught:
            p.parse_card({"description": "x", "character_book": [{"content": "x"}]})
        self.assertIn("keywords", str(caught.exception))
        with self.assertRaises(p.CardError):
            p.parse_card(
                {"description": "x", "character_book": [{"keywords": ["k"], "content": ""}]}
            )

    def test_empty_or_descriptionless_card_is_rejected(self) -> None:
        for raw in ({}, {"character_book": []}, {"description": ""}, {"description": "  "}):
            with self.assertRaises(p.CardError) as caught:
                p.parse_card(raw)
            self.assertIn("description", str(caught.exception))

    def test_missing_file_is_a_readable_card_error(self) -> None:
        with self.assertRaises(p.CardError) as caught:
            p.load_card(self.ws / "nope.json")
        self.assertIn("nie mozna odczytac", str(caught.exception))

    def test_non_utf8_card_is_a_readable_card_error(self) -> None:
        path = self.ws / "binary.json"
        path.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(p.CardError):
            p.load_card(path)


class ContainmentTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        (self.ws / "personality").mkdir()

    def test_workspace_card_is_allowed(self) -> None:
        target = self.ws / "personality" / "custom.json"
        shutil.copyfile(CARD, target)
        self.assertEqual(p.resolve_card_path("custom.json", self.ws), target.resolve())
        self.assertTrue(p.load_persona("custom.json", self.ws).description)

    def test_repo_card_by_name_is_allowed(self) -> None:
        self.assertEqual(
            p.resolve_card_path("card.json", self.ws), REPO / "personality" / "card.json"
        )

    def test_traversal_is_refused(self) -> None:
        with self.assertRaises(p.CardError) as caught:
            p.resolve_card_path("../outside.json", self.ws)
        self.assertIn("poza", str(caught.exception))

    def test_absolute_path_outside_roots_is_refused(self) -> None:
        outside = self.ws / "outside.json"
        outside.write_text("{}", encoding="utf-8")
        with self.assertRaises(p.CardError) as caught:
            p.resolve_card_path(str(outside), self.ws)
        self.assertIn("poza", str(caught.exception))

    def test_symlink_escaping_root_is_refused(self) -> None:
        target = self.ws / "target.json"
        shutil.copyfile(CARD, target)
        link = self.ws / "personality" / "link.json"
        link.symlink_to(target)
        with self.assertRaises(p.CardError) as caught:
            p.resolve_card_path("link.json", self.ws)
        self.assertIn("poza", str(caught.exception))

    def test_symlinked_workspace_card_falls_back_to_repo_card(self) -> None:
        # `card.json` ma odpowiednik w repo, więc uciekający symlink w
        # workspace nie jest błędem: wygrywa karta z repo, nie efekt exit 2.
        target = self.ws / "target.json"
        shutil.copyfile(CARD, target)
        (self.ws / "personality" / "card.json").symlink_to(target)
        self.assertEqual(
            p.resolve_card_path("card.json", self.ws),
            REPO / "personality" / "card.json",
        )
        self.assertEqual(
            p.load_persona("card.json", self.ws).description,
            p.load_card(REPO / "personality" / "card.json").description,
        )

    def test_default_is_repo_even_when_workspace_has_card(self) -> None:
        (self.ws / "personality" / "card.json").write_text(
            json.dumps(
                {
                    "description": "WORKSPACE",
                    "personality": "P",
                    "scenario": "S",
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(p.default_card_path(), REPO / "personality" / "card.json")
        self.assertEqual(p.load_persona("card.json", self.ws).description, "WORKSPACE")


class CliTest(WorkspaceCase):
    def test_show_context_prints_persona_sections_and_tokens(self) -> None:
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--show-context",
                "--persona",
                "card.json",
                "sprawdz pamiec",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PERSONA card=", result.stdout)
        self.assertIn("PERSONA_SECTION description priority=", result.stdout)
        self.assertIn("PERSONA_SECTION book[0] priority=", result.stdout)
        self.assertIn("tokens=", result.stdout)

    def test_bad_persona_file_is_exit_two_without_state(self) -> None:
        path = self.ws / "bad.json"
        path.write_text(json.dumps({"tags": []}), encoding="utf-8")
        result = run_host(
            ["-w", str(self.ws), "--show-context", "--persona-file", str(path), "x"]
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("FAILED persona", result.stderr)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_default_ignores_workspace_card(self) -> None:
        target = self.ws / "personality"
        target.mkdir()
        (target / "card.json").write_text(
            json.dumps({"description": "WORKSPACE", "personality": "P", "scenario": "S"}),
            encoding="utf-8",
        )
        result = run_host(["-w", str(self.ws), "--show-context", "x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PERSONA card={}".format(REPO / "personality" / "card.json"), result.stdout)
        self.assertNotIn("WORKSPACE", result.stdout)

    def test_persona_file_is_trusted_input(self) -> None:
        trusted = self.ws / "trusted.json"
        shutil.copyfile(CARD, trusted)
        result = run_host(
            ["-w", str(self.ws), "--show-context", "--persona-file", str(trusted), "x"]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PERSONA card={}".format(trusted), result.stdout)

    def test_persona_traversal_is_exit_two(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "--show-context", "--persona", "../outside.json", "x"]
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("FAILED persona", result.stderr)


if __name__ == "__main__":
    unittest.main()
