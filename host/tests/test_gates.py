"""Bramki pętli: allowlista, schemat, budżet, kolejność `proposed` → efekt.

Testy in-process używają atrapy klienta MCP i (w jednym przypadku) atrapy
stanu — dzięki temu widać dokładnie, co było zapisane w chwili wywołania.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from util import BIN, WorkspaceCase, host_env, require_binary, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import store as store_mod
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
    """Atrapa MCP: zapisuje wywołania i pozwala zajrzeć do stanu w ich trakcie."""

    contract_version = "0.1"

    def __init__(self, workspace: Path, callback=None) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []
        self.callback = callback

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if self.callback is not None:
            self.callback(name, args, session_id, step_id)
        if name == "fs.read":
            return ToolResult(ok=True, output={"content": "x", "size": 1}, bytes=1)
        (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(
            ok=True, output={"bytes_written": len(args["content"].encode())},
            bytes=len(args["content"].encode()),
        )

    def shutdown(self):
        pass


class PlanTest(unittest.TestCase):
    def test_plan_language_matches_the_rust_mock(self) -> None:
        plan = loop_mod.compile_plan("write a.txt :: alfa; read a.txt\nappend b :: b; notify hej")
        self.assertEqual([a.tool for a in plan], ["fs.write", "fs.read", "fs.append", "notify.send"])
        self.assertEqual(plan[0].args, {"path": "a.txt", "content": "alfa"})
        self.assertEqual(plan[3].args, {"message": "hej"})

    def test_malformed_plan_is_an_error_before_any_effect(self) -> None:
        for task in ("write a.txt", "read", "delete x", ""):
            with self.assertRaises(loop_mod.PlanError):
                loop_mod.compile_plan(task)


class GateTest(WorkspaceCase):
    def _run(self, plan, **kwargs):
        client = kwargs.pop("client", None) or FakeClient(self.ws)
        return loop_mod.run_task(
            kwargs.pop("task", "test"),
            self.ws,
            client=client,
            plan=plan,
            session_id="s-test",
            out=kwargs.pop("out", lambda line: None),
            **kwargs,
        ), client

    def test_schema_mismatch_is_schema_error_and_sends_nothing(self) -> None:
        outcome, client = self._run([loop_mod.Action("fs.write", {"path": "a.txt"})])
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "SCHEMA_ERROR")
        self.assertEqual(client.calls, [], "niezgodny schemat nie może dojść do perimetru")
        self.assertFalse((self.ws / "a.txt").exists())

    def test_unknown_tool_is_denied_by_the_allowlist(self) -> None:
        outcome, client = self._run([loop_mod.Action("fs.delete", {"path": "a.txt"})])
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "DENIED")
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())

    def test_budget_stops_before_the_next_effect(self) -> None:
        outcome, client = self._run(
            [
                loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"}),
                loop_mod.Action("fs.write", {"path": "b.txt", "content": "b"}),
            ],
            max_steps=1,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        self.assertEqual(len(client.calls), 1)
        self.assertFalse((self.ws / "b.txt").exists())

    def test_proposed_row_exists_before_the_core_is_called(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        seen: list[str] = []

        def check(_name, _args, _session, step_id):
            row = store.fetch_step("s-test", step_id)
            seen.append(row.status if row else "brak")

        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})],
            client=FakeClient(self.ws, callback=check),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(seen, ["proposed"], "efekt bez wiersza proposed jest zakazany")
        self.assertEqual(len(client.calls), 1)

    def test_store_failure_on_proposed_blocks_the_effect(self) -> None:
        class BrokenProposed(store_mod.Store):
            def proposed(self, *args, **kwargs):
                raise store_mod.StoreError("test: baza read-only")

            def init(self):
                return super().init()

            def unfinished_tasks(self):
                return []

            def create_session(self, *args, **kwargs):
                return None

            def create_task(self, *args, **kwargs):
                return None

        client = FakeClient(self.ws)
        outcome = loop_mod.run_task(
            "test",
            self.ws,
            client=client,
            plan=[loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})],
            store=BrokenProposed(self.ws / ".agent" / "state.db"),
            session_id="s-test",
            out=lambda line: None,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_STORE)
        self.assertEqual(client.calls, [], "bez proposed efekt nie może się wykonać")
        self.assertFalse((self.ws / "a.txt").exists())

    def test_completed_step_is_replayed_not_repeated(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-test", "test")
        args = json.dumps({"content": "a", "path": "a.txt"}, ensure_ascii=False, sort_keys=True)
        store.proposed("s-test", 1, "fs.write", args)
        store.complete("s-test", 1, json.dumps({"ok": True, "output": {}, "bytes": 1}))

        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})]
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(client.calls, [], "gotowy krok to replay, nie drugi efekt")
        self.assertFalse((self.ws / "a.txt").exists())

    def test_proposed_left_by_a_crash_is_unknown_and_not_retried(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-test", "test")
        store.create_task("s-test", "s-test", "test", "running")
        store.proposed(
            "s-test", 1, "fs.write",
            json.dumps({"content": "a", "path": "a.txt"}, sort_keys=True),
        )

        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})]
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertEqual([r[3] for r in self.steps("s-test")], ["abandoned"])
        self.assertEqual(len(outcome.recovered), 1)


class ReadOnlyStateTest(WorkspaceCase):
    def test_readonly_state_blocks_the_effect(self) -> None:
        require_binary(self)
        import os
        import stat

        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        db = self.ws / ".agent" / "state.db"
        os.chmod(db, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        os.chmod(db.parent, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, db.parent, stat.S_IRWXU)

        result = run_host(["-w", str(self.ws), "write a.txt :: alfa"])
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("FAILED_STORE", result.stdout + result.stderr)
        self.assertFalse((self.ws / "a.txt").exists(), "bez stanu efekt nie może powstać")


if __name__ == "__main__":
    unittest.main()
