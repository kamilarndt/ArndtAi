"""Persona (T6): pola karty, character_book, budzet, kotwica, CLI."""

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
            [name for name in later if name in p.PRIORITY],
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
        self.assertIn("fakt ma zrodlo", p.render_sections(sections))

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
        self.assertNotIn("tajne", p.render_sections(sections))

    def test_keyword_respects_word_boundary(self) -> None:
        card = self._card({"keywords": ["kot"], "content": " zwierze ", "priority": 1})
        self.assertNotIn("book[0]", names(card.sections("kategoria", 10_000)))
        self.assertIn("book[0]", names(card.sections("kot", 10_000)))

    def test_overflow_removes_lowest_priority_but_keeps_description(self) -> None:
        card = p.parse_card(
            {
                "description": "D" * 400,
                "personality": "P" * 400,
                "scenario": "S" * 400,
            }
        )
        sections = card.sections("x", 150)
        self.assertEqual(names(sections), ["description"])

    def test_description_stays_even_over_budget(self) -> None:
        card = p.parse_card({"description": "D" * 400, "personality": "P" * 400})
        sections = card.sections("x", 10)
        self.assertEqual(names(sections), ["description"])

    def test_book_priority_decides_what_survives(self) -> None:
        content = "X" * 100
        card = self._card(
            {"keywords": ["k"], "content": content, "priority": 5},
            {"keywords": ["k"], "content": content, "priority": 0},
        )
        sections = card.sections("k", 10 + p.estimate_tokens(content))
        self.assertIn("book[0]", names(sections))
        self.assertNotIn("book[1]", names(sections))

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


class AnchorTest(unittest.TestCase):
    def test_anchor_returns_after_n_turns(self) -> None:
        card = make_card()
        before = card.sections("x", 10_000, turn=7)
        after = card.sections("x", 10_000, turn=8)
        self.assertNotIn("anchor", names(before))
        self.assertIn("anchor", names(after))
        anchor = next(s for s in after if s.name == "anchor")
        self.assertIn(card.description, anchor.text)
        self.assertIn(card.personality, anchor.text)

    def test_anchor_every_is_configurable_and_zero_disables(self) -> None:
        card = make_card()
        self.assertIn("anchor", names(card.sections("x", 10_000, turn=2, anchor_every=2)))
        self.assertNotIn("anchor", names(card.sections("x", 10_000, turn=2, anchor_every=3)))
        self.assertNotIn("anchor", names(card.sections("x", 10_000, turn=8, anchor_every=0)))

    def test_ab_without_anchor_persona_is_gone_after_n_turns(self) -> None:
        card = make_card()
        without = card.turn_sections("zwykle", 10_000, turn=8, anchor_every=0)
        with_anchor = card.turn_sections("zwykle", 10_000, turn=8, anchor_every=8)
        self.assertEqual(without, [])
        self.assertFalse(p.has_persona(without))
        self.assertEqual(names(with_anchor), ["anchor"])
        self.assertTrue(p.has_persona(with_anchor))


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
            p.parse_card({"character_book": [{"content": "x"}]})
        self.assertIn("keywords", str(caught.exception))
        with self.assertRaises(p.CardError):
            p.parse_card({"character_book": [{"keywords": ["k"], "content": ""}]})

    def test_missing_file_is_a_readable_card_error(self) -> None:
        with self.assertRaises(p.CardError) as caught:
            p.load_card(self.ws / "nope.json")
        self.assertIn("nie mozna odczytac", str(caught.exception))

    def test_non_utf8_card_is_a_readable_card_error(self) -> None:
        path = self.ws / "binary.json"
        path.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(p.CardError):
            p.load_card(path)

    def test_no_card_gives_empty_sections(self) -> None:
        card = p.load_card_or_empty(self.ws / "nope.json")
        self.assertEqual(card.sections("x", 10_000), [])
        self.assertEqual(p.load_card_or_empty(None).turn_sections("x", 10_000, turn=8), [])

    def test_workspace_card_wins_over_repo_example(self) -> None:
        target = self.ws / "personality" / "card.json"
        target.parent.mkdir(parents=True)
        shutil.copyfile(CARD, target)
        self.assertEqual(p.default_card_path(self.ws), target)


class CliTest(WorkspaceCase):
    def test_show_context_prints_persona_sections_and_tokens(self) -> None:
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--show-context",
                "--persona",
                str(CARD),
                "sprawdz pamiec",
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PERSONA card=", result.stdout)
        self.assertIn("PERSONA_SECTION description priority=", result.stdout)
        self.assertIn("PERSONA_SECTION book[0] priority=", result.stdout)
        self.assertIn("tokens=", result.stdout)

    def test_bad_persona_is_exit_two_without_state(self) -> None:
        path = self.ws / "bad.json"
        path.write_text(json.dumps({"tags": []}), encoding="utf-8")
        result = run_host(
            ["-w", str(self.ws), "--show-context", "--persona", str(path), "x"]
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("FAILED persona", result.stderr)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_default_repo_card_is_used_without_flag(self) -> None:
        result = run_host(["-w", str(self.ws), "--show-context", "x"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PERSONA card=", result.stdout)


if __name__ == "__main__":
    unittest.main()
