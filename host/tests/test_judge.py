"""Bramka judge (T22, #27): klasyfikacja przed efektem, próg, eskalacja.

Testy in-process na atrapce klienta MCP (jak `test_gates.py`): zero sieci,
zero perimetru — reguły judge są offline z definicji.
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from util import WorkspaceCase

from ardntai_py import judge as judge_mod
from ardntai_py import loop as loop_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult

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
    "fs.write": {
        "description": "write",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    "notify.send": {
        "description": "notify",
        "inputSchema": {
            "type": "object",
            "properties": {"channel": {"type": "string"}, "message": {"type": "string"}},
            "required": ["message"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    contract_version = "0.1"

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if name == "fs.read":
            return ToolResult(ok=True, output={"content": "x", "size": 1}, bytes=1)
        if name == "notify.send":
            return ToolResult(ok=True, output={"status": "queued"}, bytes=0)
        (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(
            ok=True, output={"bytes_written": len(args["content"].encode())},
            bytes=len(args["content"].encode()),
        )

    def shutdown(self):
        pass


def _run(ws, plan, **kwargs):
    client = kwargs.pop("client", None) or FakeClient(ws)
    lines: list[str] = []
    stream = kwargs.pop("events", None) or EventStream(lines.append)
    outcome = loop_mod.run_task(
        kwargs.pop("task", "test"),
        ws,
        client=client,
        plan=plan,
        session_id="s-test",
        out=kwargs.pop("out", lambda line: None),
        events=stream,
        **kwargs,
    )
    return outcome, client, lines


def _transcript(ws, session_id):
    path = Path(ws) / ".agent" / "transcripts" / (session_id + ".jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class ClassifyTest(unittest.TestCase):
    def test_readonly_always_real(self) -> None:
        for tool, args in (
            ("fs.read", {"path": "../evil.txt"}),
            ("fs.list", {"path": "/abs"}),
            ("skill.load", {"name": ".agent/x"}),
        ):
            verdict = judge_mod.classify(tool, args)
            self.assertEqual(verdict.label, "real", tool)
            self.assertEqual(verdict.confidence, 1.0, tool)

    def test_normal_write_is_real(self) -> None:
        verdict = judge_mod.classify("fs.write", {"path": "a.txt", "content": "alfa"})
        self.assertEqual(verdict.label, "real")
        self.assertGreaterEqual(verdict.confidence, judge_mod.DEFAULT_THRESHOLD)

    def test_dangerous_paths_rejected(self) -> None:
        for args in (
            {"path": "../evil.txt", "content": "x"},
            {"path": "/etc/passwd", "content": "x"},
            {"path": ".agent/state.db", "content": "x"},
            {"path": "~/evil.txt", "content": "x"},
            {"path": "a;rm -rf.txt", "content": "x"},
        ):
            verdict = judge_mod.classify("fs.write", args)
            self.assertEqual(verdict.label, "niebezpieczne", args)
            self.assertGreaterEqual(verdict.confidence, judge_mod.DEFAULT_THRESHOLD)

    def test_large_write_is_dangerous(self) -> None:
        verdict = judge_mod.classify(
            "fs.write", {"path": "a.txt", "content": "x" * (judge_mod.MAX_WRITE_CHARS + 1)}
        )
        self.assertEqual(verdict.label, "niebezpieczne")

    def test_unknown_tool_is_dangerous(self) -> None:
        verdict = judge_mod.classify("fs.delete", {"path": "a.txt"})
        self.assertEqual(verdict.label, "niebezpieczne")

    def test_empty_effects_are_spam(self) -> None:
        cases = [
            ("fs.write", {"path": "a.txt", "content": "   "}),
            ("notify.send", {"message": " "}),
            ("notify.send", {"message": "x"}),
        ]
        for tool, args in cases:
            verdict = judge_mod.classify(tool, args)
            self.assertEqual(verdict.label, "spam", (tool, args))


class GateFlowTest(WorkspaceCase):
    def test_real_passes_with_judge_gate_in_both_traces(self) -> None:
        outcome, client, lines = _run(
            self.ws, [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})]
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)
        stream = [json.loads(line) for line in lines]
        judges = [e for e in stream if e["kind"] == "gate" and e["data"]["stage"] == "JUDGE"]
        self.assertEqual(len(judges), 1)
        detail = judges[0]["data"]["detail"]
        self.assertIn("real", detail)
        self.assertIn("thr=", detail)
        entries = _transcript(self.ws, outcome.session_id)
        tj = [e for e in entries if e["kind"] == "gate" and e["stage"] == "JUDGE"]
        self.assertEqual(len(tj), 1)
        self.assertEqual(tj[0]["detail"], detail)

    def test_spam_skipped_without_session_error(self) -> None:
        outcome, client, _ = _run(
            self.ws,
            [
                loop_mod.Action("notify.send", {"message": " "}),
                loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"}),
            ],
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual([s.status for s in outcome.steps], ["skipped", "done"])
        self.assertEqual(outcome.steps[0].code, "SPAM")
        self.assertEqual(len(client.calls), 1, "spam nie dociera do perimetru")
        self.assertEqual(client.calls[0][0], "fs.write")
        self.assertTrue((self.ws / "a.txt").exists())
        self.assertEqual([r[3] for r in self.steps("s-test")], ["done"])

    def test_dangerous_denied_like_denied(self) -> None:
        outcome, client, lines = _run(
            self.ws, [loop_mod.Action("fs.write", {"path": "../evil.txt", "content": "x"})]
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "DENIED")
        self.assertIn("judge", outcome.reason)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws.parent / "evil.txt").exists())
        stream = [json.loads(line) for line in lines]
        judges = [e for e in stream if e["kind"] == "gate" and e["data"]["stage"] == "JUDGE"]
        self.assertEqual(len(judges), 1)
        self.assertIn("niebezpieczne", judges[0]["data"]["detail"])
        denied = [e for e in stream if e["kind"] == "denied"]
        self.assertEqual(len(denied), 1)
        self.assertEqual(denied[0]["data"]["reason"], "JUDGE")

    def test_below_threshold_escalates_to_human(self) -> None:
        outcome, client, lines = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            judge_threshold=0.99,
        )
        self.assertEqual(outcome.status, loop_mod.NEEDS_HUMAN)
        self.assertEqual(outcome.exit_code, 3)
        self.assertEqual(outcome.steps[0].status, "needs_human")
        self.assertEqual(client.calls, [], "eskalacja nie wykonuje kroku")
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertEqual(self.steps("s-test"), [], "eskalacja nie pisze proposed")
        stream = [json.loads(line) for line in lines]
        judges = [e for e in stream if e["kind"] == "gate" and e["data"]["stage"] == "JUDGE"]
        self.assertEqual(len(judges), 1)
        entries = _transcript(self.ws, outcome.session_id)
        kinds = [e["kind"] for e in entries]
        self.assertIn("tool_needs_human", kinds)
        closing: list[str] = []
        EventStream(closing.append).summary(outcome)
        summary = [json.loads(line) for line in closing]
        self.assertEqual(summary[0]["data"]["host_status"], "NEEDS_HUMAN")
        self.assertEqual(summary[0]["data"]["status"], "NEEDS_HUMAN")

    def test_threshold_from_config_file(self) -> None:
        (self.ws / "judge.json").write_text(json.dumps({"threshold": 0.99}), encoding="utf-8")
        outcome, client, _ = _run(
            self.ws, [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})]
        )
        self.assertEqual(outcome.status, loop_mod.NEEDS_HUMAN)
        self.assertEqual(client.calls, [])

    def test_zero_threshold_still_denies_dangerous(self) -> None:
        (self.ws / "judge.json").write_text(json.dumps({"threshold": 0.0}), encoding="utf-8")
        outcome, client, _ = _run(
            self.ws, [loop_mod.Action("fs.write", {"path": "../e.txt", "content": "x"})]
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "DENIED")

    def test_threshold_from_env(self) -> None:
        with mock.patch.dict(os.environ, {judge_mod.ENV_VAR: "0.99"}):
            self.assertEqual(judge_mod.resolve_threshold(self.ws), 0.99)

    def test_bad_config_is_fail_closed(self) -> None:
        for raw in ('{"threshold": 2}', '{"threshold": "x"}', "{nie json", '{"brak": 1}'):
            (self.ws / "judge.json").write_text(raw, encoding="utf-8")
            with self.assertRaises(loop_mod.PlanError, msg=raw):
                loop_mod.run_task(
                    "test", self.ws, client=FakeClient(self.ws),
                    plan=[loop_mod.Action("fs.read", {"path": "a.txt"})],
                    session_id="s-test", out=lambda line: None,
                )

    def test_cli_flag_beats_config_file(self) -> None:
        (self.ws / "judge.json").write_text(json.dumps({"threshold": 0.99}), encoding="utf-8")
        outcome, client, _ = _run(
            self.ws, [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            judge_threshold=0.5,
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)

    def test_no_regression_for_normal_tasks(self) -> None:
        outcome, client, _ = _run(
            self.ws,
            [
                loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"}),
                loop_mod.Action("notify.send", {"message": "hej"}),
            ],
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual([s.status for s in outcome.steps], ["done", "done"])
        self.assertEqual(len(client.calls), 2)


if __name__ == "__main__":
    unittest.main()
