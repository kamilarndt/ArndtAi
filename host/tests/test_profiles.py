"""Profile (T7): walidacja, bramka w pętli, CLI i trzy przykłady z repo."""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from util import REPO, WorkspaceCase, require_binary, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py.mcp import ToolResult

PROFILES = REPO / "profiles"

TOOLS = {
    "fs.read": {
        "description": "read",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    "fs.list": {
        "description": "list",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": [],
            "additionalProperties": False,
        },
    },
    "fs.write": {
        "description": "write",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    "fs.append": {
        "description": "append",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    """Atrapa MCP — liczy wywołania, żeby dowieść „zero wywołania”."""

    contract_version = "0.2"

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if name == "fs.list":
            return ToolResult(
                ok=True,
                output={
                    "entries": [{"name": "a.txt", "type": "file", "size": 1}],
                    "count": 1,
                    "truncated": False,
                },
                bytes=1,
            )
        (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(ok=True, output={}, bytes=len(args["content"].encode()))

    def shutdown(self):
        pass


def write_profile(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class SampleProfileTest(unittest.TestCase):
    def test_research_can_read_but_not_write(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "research.json")
        self.assertEqual(profile.name, "research")
        self.assertTrue(profile.allows("fs.read"))
        self.assertTrue(profile.allows("fs.list"))
        self.assertTrue(profile.allows("skill.load"))
        self.assertFalse(profile.allows("fs.write"))
        self.assertFalse(profile.allows("notify.send"))

    def test_writer_writes_but_does_not_notify(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "writer.json")
        self.assertTrue(profile.allows("fs.write"))
        self.assertTrue(profile.allows("fs.append"))
        self.assertFalse(profile.allows("notify.send"))

    def test_ops_notifies_and_ingests_but_does_not_write(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "ops.json")
        self.assertTrue(profile.allows("notify.send"))
        self.assertTrue(profile.allows("memory.ingest"))
        self.assertFalse(profile.allows("fs.write"))


class ProfileValidationTest(WorkspaceCase):
    def test_unknown_tool_is_a_clear_error(self) -> None:
        path = write_profile(
            self.ws / "bad.json",
            {"name": "bad", "tools": ["fs.read", "fs.teleport"]},
        )
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        message = str(caught.exception)
        self.assertIn("nieznane narzedzie", message)
        self.assertIn("fs.teleport", message)

    def test_unknown_memory_level_is_a_clear_error(self) -> None:
        path = write_profile(
            self.ws / "bad.json",
            {"name": "bad", "tools": ["fs.read"], "memory": "max"},
        )
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        self.assertIn("poziom pamieci", str(caught.exception))
        self.assertIn("max", str(caught.exception))

    def test_broken_json_is_an_error_not_a_panic(self) -> None:
        path = self.ws / "broken.json"
        path.write_text('{"name": "x", "tools": [}', encoding="utf-8")
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        self.assertIn("niepoprawny JSON", str(caught.exception))

    def test_missing_file_is_an_error(self) -> None:
        with self.assertRaises(profiles_mod.ProfileError):
            profiles_mod.load_profile(self.ws / "nie-ma.json")

    def test_non_utf8_profile_is_a_clear_error(self) -> None:
        path = self.ws / "bad.json"
        path.write_bytes(b"\xff\xfe")
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        self.assertIn("nie mozna odczytac", str(caught.exception))

    def test_unknown_field_is_rejected_instead_of_ignored(self) -> None:
        path = write_profile(
            self.ws / "bad.json",
            {"name": "bad", "tools": ["fs.read"], "tool": ["fs.write"]},
        )
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        self.assertIn("nieznane pola", str(caught.exception))

    def test_traversal_name_is_rejected_before_reading_any_file(self) -> None:
        outside = self.ws / "outside"
        outside.mkdir()
        # Gdyby nazwa przeszla, ten plik zostalby odczytany i danio by
        # "niepoprawny JSON"; komunikat musi byc o nazwie, nie o JSON-ie.
        (outside / "evil.json").write_text("{nie json", encoding="utf-8")
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile_by_name("../outside/evil", self.ws)
        message = str(caught.exception)
        self.assertIn("nazwa profilu", message)
        self.assertNotIn("niepoprawny JSON", message)

    def test_absolute_path_is_rejected_as_a_profile_name(self) -> None:
        outside = self.ws / "outside"
        outside.mkdir()
        target = outside / "evil.json"
        write_profile(target, {"name": "evil", "tools": ["fs.write"]})
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile_by_name(str(target), self.ws)
        self.assertIn("nazwa profilu", str(caught.exception))

    def test_symlink_escape_is_rejected_after_resolve(self) -> None:
        outside = self.ws / "outside"
        outside.mkdir()
        target = write_profile(
            outside / "evil.json", {"name": "evil", "tools": ["fs.write"]}
        )
        profiles_dir = self.ws / "profiles"
        profiles_dir.mkdir()
        try:
            (profiles_dir / "escape.json").symlink_to(target)
        except OSError as exc:
            self.skipTest("brak symlinkow: {}".format(exc))
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile_by_name("escape", self.ws)
        self.assertIn("wychodzi poza", str(caught.exception))

    def test_unknown_policy_tool_is_rejected(self) -> None:
        path = write_profile(
            self.ws / "bad.json",
            {
                "name": "bad",
                "tools": ["fs.read"],
                "policies": {"write": "deny"},
            },
        )
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        message = str(caught.exception)
        self.assertIn("policies", message)
        self.assertIn("write", message)

    def test_policy_value_must_be_allow_or_deny(self) -> None:
        path = write_profile(
            self.ws / "bad.json",
            {
                "name": "bad",
                "tools": ["fs.read"],
                "policies": {"fs.write": "maybe"},
            },
        )
        with self.assertRaises(profiles_mod.ProfileError) as caught:
            profiles_mod.load_profile(path)
        self.assertIn("allow", str(caught.exception))
        self.assertIn("deny", str(caught.exception))

    def test_defaults_are_lite_and_empty(self) -> None:
        path = write_profile(self.ws / "min.json", {"name": "min", "tools": ["fs.read"]})
        profile = profiles_mod.load_profile(path)
        self.assertEqual(profile.memory, "lite")
        self.assertEqual(profile.skills, ())
        self.assertEqual(profile.policies, {})


class LoopProfileGateTest(WorkspaceCase):
    def _run(self, plan, profile=None):
        client = FakeClient(self.ws)
        outcome = loop_mod.run_task(
            "test",
            self.ws,
            client=client,
            plan=plan,
            session_id="s-test",
            profile=profile,
            out=lambda line: None,
        )
        return outcome, client

    def test_research_profile_denies_write_without_calling_it(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "research.json")
        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            profile=profile,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "DENIED")
        self.assertIn("research", outcome.reason)
        self.assertEqual(client.calls, [], "narzędzie spoza profilu nie może być wołane")
        self.assertFalse((self.ws / "a.txt").exists())

    def test_research_profile_may_list_the_workspace(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "research.json")
        self.assertTrue(profile.allows("fs.list"))
        outcome, client = self._run(
            [loop_mod.Action("fs.list", {"path": "."})], profile=profile
        )
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(client.calls[0][0], "fs.list")
        self.assertEqual(client.calls[0][1], {"path": "."})

    def test_no_profile_keeps_the_old_behaviour(self) -> None:
        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})]
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)
        self.assertTrue((self.ws / "a.txt").exists())

    def test_writer_profile_allows_write(self) -> None:
        profile = profiles_mod.load_profile(PROFILES / "writer.json")
        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            profile=profile,
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)


class CliProfileTest(WorkspaceCase):
    def test_profile_file_denies_write_end_to_end(self) -> None:
        require_binary(self)
        result = run_host(
            [
                "-w", str(self.ws),
                "--profile-file", str(PROFILES / "research.json"),
                "write a.txt :: alfa",
            ]
        )
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("PROFILE research", result.stdout)
        self.assertIn("GATE DENIED fs.write poza profilem research", result.stdout)
        self.assertFalse((self.ws / "a.txt").exists())

    def test_profile_by_name_reads_workspace_profiles(self) -> None:
        require_binary(self)
        target = self.ws / "profiles"
        target.mkdir()
        shutil.copy(PROFILES / "research.json", target / "research.json")
        result = run_host(["-w", str(self.ws), "--profile", "research", "write a.txt :: alfa"])
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("poza profilem research", result.stdout)
        self.assertFalse((self.ws / "a.txt").exists())

    def test_missing_profile_name_is_usage_error(self) -> None:
        result = run_host(["-w", str(self.ws), "--profile", "nie-ma", "read a.txt"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("FAILED profile", result.stderr)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_broken_profile_never_touches_state(self) -> None:
        path = self.ws / "broken.json"
        path.write_text("{nie json", encoding="utf-8")
        result = run_host(
            ["-w", str(self.ws), "--profile-file", str(path), "write a.txt :: alfa"]
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("FAILED profile", result.stderr)
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertFalse((self.ws / ".agent" / "state.db").exists())


if __name__ == "__main__":
    unittest.main()
