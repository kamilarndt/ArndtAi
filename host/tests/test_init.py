"""Szablony startowe (T19, #24): `--init` kopiuje, nie nadpisuje.

Bez binarki perimetru: `--init`, `--init --list` i `--show-context` nie
dotykaja MCP ani `.agent/state.db`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from util import HOST, REPO, WorkspaceCase, run_host

sys.path.insert(0, str(HOST))

from ardntai_py import init_templates as init_mod  # noqa: E402

TEMPLATES = REPO / "templates"
EXPECTED = {
    "pilot-badacz": (
        "profiles/research.json",
        "memory/project.md",
        "personality/card.json",
        "policies/README.md",
        "README.md",
    ),
    "pilot-pisarz": (
        "profiles/writer.json",
        "memory/project.md",
        ".agent-memory/vault/index.md",
        "personality/card.json",
        "policies/README.md",
        "README.md",
    ),
    "pilot-ops": (
        "profiles/ops.json",
        "memory/project.md",
        "personality/card.json",
        "policies/README.md",
        "README.md",
    ),
}
PROFILES = {
    "pilot-badacz": ("profiles/research.json", "research"),
    "pilot-pisarz": ("profiles/writer.json", "writer"),
    "pilot-ops": ("profiles/ops.json", "ops"),
}


class InitTemplatesTest(WorkspaceCase):
    def init(self, *args: str):
        return run_host(list(args) + ["-w", str(self.ws)])

    def test_init_badacz_copies_expected_files(self) -> None:
        proc = self.init("--init", "pilot-badacz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for rel in EXPECTED["pilot-badacz"]:
            self.assertTrue((self.ws / rel).is_file(), rel)
            self.assertIn("COPY {}".format(rel), proc.stdout)
        self.assertFalse((self.ws / ".agent").exists())
        self.assertEqual(list((self.ws / "policies").glob("*.json")), [])

    def test_init_pisarz_copies_expected_files(self) -> None:
        proc = self.init("--init", "pilot-pisarz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for rel in EXPECTED["pilot-pisarz"]:
            self.assertTrue((self.ws / rel).is_file(), rel)
        self.assertFalse((self.ws / ".agent").exists())

    def test_init_ops_copies_expected_files(self) -> None:
        proc = self.init("--init", "pilot-ops")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for rel in EXPECTED["pilot-ops"]:
            self.assertTrue((self.ws / rel).is_file(), rel)
        self.assertFalse((self.ws / ".agent").exists())

    def test_init_does_not_overwrite_existing_files(self) -> None:
        target = self.ws / "memory" / "project.md"
        target.parent.mkdir(parents=True)
        target.write_text("MOJE WLASNE\n", encoding="utf-8")
        proc = self.init("--init", "pilot-badacz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(target.read_text(encoding="utf-8"), "MOJE WLASNE\n")
        self.assertIn("SKIP memory/project.md (istnieje)", proc.stdout)
        self.assertIn("COPY profiles/research.json", proc.stdout)

    def test_init_unknown_template_is_exit_2_without_copying(self) -> None:
        proc = self.init("--init", "nie-ma-takiego")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("FAILED init", proc.stderr)
        self.assertEqual(
            [path for path in self.ws.iterdir() if path.name != ".agent"], []
        )
        self.assertFalse((self.ws / ".agent").exists())

    def test_init_list_shows_all_templates(self) -> None:
        proc = self.init("--init", "--list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for name in ("pilot-badacz", "pilot-pisarz", "pilot-ops"):
            self.assertIn(name, proc.stdout)
        as_json = self.init("--init", "--list", "--json")
        self.assertEqual(as_json.returncode, 0, as_json.stderr)
        self.assertEqual(
            sorted(json.loads(as_json.stdout)),
            ["pilot-badacz", "pilot-ops", "pilot-pisarz"],
        )

    def test_templates_have_no_active_policies(self) -> None:
        for name in EXPECTED:
            policies = TEMPLATES / name / "policies"
            self.assertTrue(policies.is_dir(), name)
            self.assertEqual(list(policies.glob("*.json")), [], name)

    def test_templates_have_no_secrets_or_symlinks(self) -> None:
        import re

        secret = re.compile(
            r"sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{16,}"
            r"|xox[bap]-[A-Za-z0-9-]{8,}|Bearer\s+[A-Za-z0-9\-._~+/]{16,}"
        )
        for path in sorted(TEMPLATES.rglob("*")):
            self.assertFalse(path.is_symlink(), "symlink: {}".format(path))
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(
                    secret.search(text), "sekret w {}".format(path)
                )

    def test_template_profiles_and_cards_are_valid(self) -> None:
        from ardntai_py import persona as persona_mod
        from ardntai_py import profiles as profiles_mod

        for name, rels in EXPECTED.items():
            profile_path = TEMPLATES / name / PROFILES[name][0]
            profile = profiles_mod.load_profile(profile_path)
            self.assertEqual(profile.name, PROFILES[name][1], name)
            card_path = TEMPLATES / name / "personality" / "card.json"
            raw = json.loads(card_path.read_text(encoding="utf-8"))
            card = persona_mod.parse_card(raw, path=card_path)
            self.assertTrue(card.description, name)

    def test_init_then_show_context_works(self) -> None:
        proc = self.init("--init", "pilot-badacz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        shown = run_host(
            ["--profile", "research", "--show-context", "-w", str(self.ws),
             "zbierz notatki"]
        )
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("CONTEXT level=pro", shown.stdout)
        self.assertIn("SECTION project", shown.stdout)

    def test_init_rejects_traversal_and_paths(self) -> None:
        for bad in ("../profiles", "a/b", "..", "."):
            proc = self.init("--init", bad)
            self.assertEqual(proc.returncode, 2, bad)
            self.assertIn("FAILED init", proc.stderr, bad)

    def test_init_without_template_or_list_is_exit_2(self) -> None:
        proc = self.init("--init")
        self.assertEqual(proc.returncode, 2)
        self.assertFalse((self.ws / ".agent").exists())
