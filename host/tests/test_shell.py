"""T25 (#30): `shell.exec` po stronie hosta — judge, klasy, profil ops.

Testy in-process na atrapce klienta (jak `test_judge.py`): zero sieci,
zero perimetru. Prawdziwe wykonanie pokrywają testy Rusta w
`app/src/tools.rs` i live-test `test_mcp.py::LiveClientTest`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from util import WorkspaceCase

from ardntai_py import judge as judge_mod
from ardntai_py import loop as loop_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py.mcp import ToolResult

PROFILES = Path(__file__).resolve().parents[2] / "profiles"


class FakeClient:
    contract_version = "0.5"

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []

    def list_tools(self):
        return {
            "shell.exec": {
                "description": "shell",
                "inputSchema": {
                    "type": "object",
                    "properties": {"argv": {"type": "array"}},
                    "required": ["argv"],
                    "additionalProperties": False,
                },
            },
        }

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        return ToolResult(
            ok=True,
            output={"stdout": "", "stderr": "", "exit_code": 0, "truncated": False},
            bytes=0,
        )

    def shutdown(self):
        pass


class JudgeShellTest(unittest.TestCase):
    def test_shell_metachars_are_dangerous_at_095(self) -> None:
        # Spec T25: argv z `;|&$` to `niebezpieczne` 0.95.
        for argv in (
            ["ls", ";", "rm", "-rf", "x"],
            ["git", "status", "|", "tee"],
            ["ls", "$(id)"],
            ["git", "log", "--pretty=$h"],
            ["ls", "a&b"],
        ):
            verdict = judge_mod.classify("shell.exec", {"argv": argv})
            self.assertEqual(verdict.label, "niebezpieczne", argv)
            self.assertEqual(verdict.confidence, 0.95, argv)

    def test_clean_shell_argv_is_real(self) -> None:
        for argv in (["ls"], ["ls", "-l"], ["git", "status", "--short"], ["git", "log", "--oneline"]):
            verdict = judge_mod.classify("shell.exec", {"argv": argv})
            self.assertEqual(verdict.label, "real", argv)

    def test_shell_exec_is_known_but_never_readonly(self) -> None:
        self.assertIn("shell.exec", judge_mod.KNOWN_TOOLS)
        self.assertIn("shell.exec", profiles_mod.KNOWN_TOOLS)
        self.assertNotIn("shell.exec", judge_mod.READONLY_TOOLS)


class EffectShellTest(unittest.TestCase):
    def test_shell_exec_is_irreversible(self) -> None:
        self.assertEqual(loop_mod.effect_of("shell.exec"), "irreversible")
        self.assertFalse(loop_mod.retry_after_crash("shell.exec"))


class ProfileShellTest(unittest.TestCase):
    def test_ops_profile_gets_the_shell(self) -> None:
        ops = profiles_mod.load_profile(PROFILES / "ops.json")
        self.assertTrue(ops.allows("shell.exec"), "profil ops ma wykonywac shell.exec")

    def test_writer_profile_does_not_get_the_shell(self) -> None:
        writer = profiles_mod.load_profile(PROFILES / "writer.json")
        self.assertFalse(writer.allows("shell.exec"))


class LoopShellTest(WorkspaceCase):
    def test_shell_exec_flows_through_the_gates(self) -> None:
        client = FakeClient(self.ws)
        outcome = loop_mod.run_task(
            "test",
            self.ws,
            client=client,
            plan=[loop_mod.Action("shell.exec", {"argv": ["ls"]})],
            session_id="s-shell",
            out=lambda line: None,
        )
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(outcome.steps[0].effect_class, "irreversible")
        self.assertEqual(len(client.calls), 1, "judge real -> jedno wywolanie perimetru")

    def test_shell_injection_never_reaches_the_perimeter(self) -> None:
        client = FakeClient(self.ws)
        outcome = loop_mod.run_task(
            "test",
            self.ws,
            client=client,
            plan=[loop_mod.Action("shell.exec", {"argv": ["ls", ";", "rm"]})],
            session_id="s-shell-deny",
            out=lambda line: None,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED, outcome.reason)
        self.assertEqual(outcome.steps[0].code, "DENIED")
        self.assertEqual(client.calls, [], "judge niebezpieczne -> zero wywolan")
