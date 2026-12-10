"""Inspektor obserwowalności T29 (#34): metryki, oś czasu, anomalie, CLI.

Tylko odczyt: żaden test nie wymaga binarki perimetru ani sieci.
Sesje-fixture powstają in-process (plan deterministyczny + FakeClient),
anomalie na ręcznie pisanych transkryptach (minimalny JSONL).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from util import WorkspaceCase, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import observe as observe_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult


class FakeClient:
    contract_version = "0.1"

    def __init__(self, workspace: Path, *, transport_error=()) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []
        self.transport_error = set(transport_error)

    def list_tools(self):
        return {
            "fs.write": {
                "description": "w",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                    "additionalProperties": False,
                },
            },
            "fs.append": {
                "description": "a",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                    "additionalProperties": False,
                },
            },
        }

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if name in self.transport_error:
            return ToolResult(
                ok=False, code="TIMEOUT", output={}, bytes=0, transport=True
            )
        (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(ok=True, output={"bytes_written": 1}, bytes=1)

    def shutdown(self):
        pass


def _write_transcript(workspace: Path, session_id: str, entries: list[dict]) -> None:
    directory = workspace / ".agent" / "transcripts"
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / (session_id + ".jsonl"), "w", encoding="utf-8") as handle:
        for index, entry in enumerate(entries):
            handle.write(
                json.dumps(
                    {"kind": entry["kind"], "at": 1_700_000_000 + index,
                     **entry.get("data", {})},
                    ensure_ascii=False,
                )
                + "\n"
            )


class SummarizeSessionTest(WorkspaceCase):
    def _done_session(self, session_id="s-obs"):
        lines: list[str] = []
        outcome = loop_mod.run_task(
            "write a.txt :: alfa; write b.txt :: beta",
            self.ws,
            client=FakeClient(self.ws),
            plan=loop_mod.compile_plan("write a.txt :: alfa; write b.txt :: beta"),
            session_id=session_id,
            out=lines.append,
            events=EventStream(lines.append),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        return session_id

    def test_clean_session_has_metrics_timeline_and_no_anomalies(self) -> None:
        session_id = self._done_session()
        summary = observe_mod.summarize_session(self.ws, session_id)
        self.assertEqual(summary["status"], "DONE")
        self.assertEqual(summary["metrics"]["tool_calls"], 2)
        self.assertEqual(summary["metrics"]["decisions"], 2)
        self.assertEqual(summary["metrics"]["denied"], 0)
        self.assertEqual(summary["anomalies"], [])
        kinds = [entry["kind"] for entry in summary["timeline"]]
        self.assertEqual(kinds[0], "task_start")
        self.assertEqual(kinds[-1], "task_end")
        self.assertIn("store", kinds)
        self.assertIn("tool_call", kinds)
        self.assertIn("tool_result", kinds)
        stop = [
            entry for entry in summary["timeline"]
            if entry["kind"] == "gate" and "STOP_CHECK" in entry["summary"]
        ]
        self.assertEqual(len(stop), 1)
        self.assertEqual(len(summary["steps"]), 2)
        self.assertTrue(all(row["has_result"] for row in summary["steps"]))

    def test_unknown_transport_flags_proposed_without_done(self) -> None:
        lines: list[str] = []
        outcome = loop_mod.run_task(
            "append a.txt :: alfa",
            self.ws,
            client=FakeClient(self.ws, transport_error=("fs.append",)),
            plan=loop_mod.compile_plan("append a.txt :: alfa"),
            session_id="s-unk",
            out=lines.append,
            events=EventStream(lines.append),
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        summary = observe_mod.summarize_session(self.ws, "s-unk")
        self.assertEqual(summary["metrics"]["unknown"], 1)
        codes = [item["code"] for item in summary["anomalies"]]
        self.assertIn("proposed_without_done", codes)
        hanging = [
            item for item in summary["anomalies"]
            if item["code"] == "proposed_without_done"
        ]
        self.assertEqual(hanging[0]["step"], 1)

    def test_transcript_without_stop_check_is_anomaly(self) -> None:
        _write_transcript(
            self.ws, "s-nostop",
            [
                {"kind": "task_start", "data": {"task": "x"}},
                {"kind": "task_end", "data": {"status": "DONE", "reason": "ok"}},
            ],
        )
        summary = observe_mod.summarize_session(self.ws, "s-nostop")
        codes = [item["code"] for item in summary["anomalies"]]
        self.assertIn("missing_stop_check", codes)

    def test_tool_call_without_response_is_anomaly(self) -> None:
        _write_transcript(
            self.ws, "s-noresp",
            [
                {"kind": "task_start", "data": {"task": "x"}},
                {"kind": "tool_call",
                 "data": {"step": 1, "tool": "fs.write", "args": {}}},
                {"kind": "task_end", "data": {"status": "FAILED", "reason": "stop"}},
            ],
        )
        summary = observe_mod.summarize_session(self.ws, "s-noresp")
        hanging = [
            item for item in summary["anomalies"]
            if item["code"] == "tool_call_without_response"
        ]
        self.assertEqual(len(hanging), 1)
        self.assertEqual(hanging[0]["step"], 1)

    def test_unknown_session_raises(self) -> None:
        with self.assertRaises(observe_mod.ObserveError):
            observe_mod.summarize_session(self.ws, "s-nie-ma")


class SummarizeWorkspaceTest(WorkspaceCase):
    def test_aggregate_lists_sessions_with_statuses(self) -> None:
        lines: list[str] = []
        loop_mod.run_task(
            "write a.txt :: alfa", self.ws, client=FakeClient(self.ws),
            plan=loop_mod.compile_plan("write a.txt :: alfa"),
            session_id="s-jeden", out=lines.append,
            events=EventStream(lines.append),
        )
        loop_mod.run_task(
            "write", self.ws, client=FakeClient(self.ws),
            plan=[loop_mod.Action("nie-ma", {})],
            session_id="s-dwa", out=lines.append,
            events=EventStream(lines.append),
        )
        summary = observe_mod.summarize_workspace(self.ws)
        self.assertEqual(summary["sessions"], 2)
        self.assertEqual(summary["by_status"].get("DONE"), 1)
        self.assertEqual(summary["by_status"].get("FAILED"), 1)
        self.assertEqual(summary["totals"]["tool_calls"], 1)
        by_id = {row["id"]: row for row in summary["sessions_list"]}
        self.assertEqual(by_id["s-jeden"]["status"], "DONE")
        self.assertEqual(by_id["s-dwa"]["status"], "FAILED")
        self.assertEqual(by_id["s-dwa"]["anomalies"], [])

    def test_empty_workspace_is_empty_aggregate(self) -> None:
        summary = observe_mod.summarize_workspace(self.ws)
        self.assertEqual(summary["sessions"], 0)
        self.assertEqual(summary["sessions_list"], [])


class ObserveCliTest(WorkspaceCase):
    def test_observe_text_prints_anomalies_first(self) -> None:
        lines: list[str] = []
        loop_mod.run_task(
            "write a.txt :: alfa", self.ws, client=FakeClient(self.ws),
            plan=loop_mod.compile_plan("write a.txt :: alfa"),
            session_id="s-cli", out=lines.append,
            events=EventStream(lines.append),
        )
        result = run_host(["-w", str(self.ws), "--observe", "s-cli"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SESJA s-cli status=DONE", result.stdout)
        self.assertIn("ANOMALIE", result.stdout)
        self.assertIn("OS CZASU", result.stdout)

    def test_observe_json_reports_metrics(self) -> None:
        lines: list[str] = []
        loop_mod.run_task(
            "write a.txt :: alfa", self.ws, client=FakeClient(self.ws),
            plan=loop_mod.compile_plan("write a.txt :: alfa"),
            session_id="s-cli", out=lines.append,
            events=EventStream(lines.append),
        )
        result = run_host(["-w", str(self.ws), "--observe", "s-cli", "--json"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["session_id"], "s-cli")
        self.assertEqual(payload["metrics"]["tool_calls"], 1)
        self.assertIn("timeline", payload)

    def test_observe_unknown_session_is_exit_2_without_state(self) -> None:
        before = set(path.name for path in self.ws.iterdir())
        result = run_host(["-w", str(self.ws), "--observe", "s-nie-ma"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznana sesja", result.stderr)
        self.assertEqual(set(path.name for path in self.ws.iterdir()), before)
        self.assertFalse((self.ws / ".agent").exists())

    def test_observe_workspace_on_fresh_workspace_creates_nothing(self) -> None:
        before = set(path.name for path in self.ws.iterdir())
        result = run_host(["-w", str(self.ws), "--observe-workspace"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sesje=0", result.stdout)
        self.assertEqual(set(path.name for path in self.ws.iterdir()), before)
        self.assertFalse((self.ws / ".agent").exists())


if __name__ == "__main__":
    unittest.main()
