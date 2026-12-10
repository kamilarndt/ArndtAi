"""Bramki pętli: allowlista, schemat, budżet, kolejność `proposed` → efekt.

Testy in-process używają atrapy klienta MCP i (w jednym przypadku) atrapy
stanu — dzięki temu widać dokładnie, co było zapisane w chwili wywołania.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from util import BIN, REPO, WorkspaceCase, host_env, require_binary, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py import store as store_mod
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
    "memory.ingest": {
        "description": "ingest",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "title": {"type": "string"}},
            "required": ["path"],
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
        if name == "memory.ingest":
            return ToolResult(ok=True, output={"saved": ".agent-memory/vault/nota.md"}, bytes=4)
        if name == "notify.send":
            return ToolResult(ok=True, output={"status": "queued"}, bytes=0)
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


class EffectClassTest(unittest.TestCase):
    """Jedno źródło prawdy z `app/src/tools.rs::effect_class`."""

    def test_classes_match_the_rust_core(self) -> None:
        self.assertEqual(
            loop_mod.EFFECT_CLASS,
            {
                "fs.read": "read",
                "fs.list": "read",
                "skill.load": "read",
                "web.fetch": "read",
                "fs.write": "idempotent",
                "memory.ingest": "idempotent",
                "fs.append": "non_idempotent",
                "notify.send": "non_idempotent",
                # T25: jawnie irreversible (timeout kill, zero retry).
                "shell.exec": "irreversible",
            },
        )

    def test_classes_are_parsed_from_the_rust_source(self) -> None:
        # Parity nie jest deklaracją: test czyta match z `app/src/tools.rs`.
        source = (REPO / "app" / "src" / "tools.rs").read_text(encoding="utf-8")
        marker = "pub fn effect_class(name: &str) -> EffectClass {"
        body = source[source.index(marker) :]
        body = body[: body.index("\n}")]
        variants = {
            "Read": "read",
            "Idempotent": "idempotent",
            "NonIdempotent": "non_idempotent",
            "Irreversible": "irreversible",
        }
        parsed: dict[str, str] = {}
        for line in body.splitlines():
            if "=>" not in line or "_ =>" in line:
                continue
            variant = re.search(r"=>\s*EffectClass::(\w+)", line)
            self.assertIsNotNone(variant, line)
            for tool in re.findall(r'"([^"]+)"', line):
                parsed[tool] = variants[variant.group(1)]
        self.assertEqual(parsed, loop_mod.EFFECT_CLASS)

    def test_retry_policy_matches_rust(self) -> None:
        # `retry_after_crash`: Read | Idempotent; reszta at-most-once.
        for tool in ("fs.read", "fs.list", "skill.load", "fs.write", "memory.ingest"):
            self.assertTrue(loop_mod.retry_after_crash(tool), tool)
        for tool in ("fs.append", "notify.send", "shell.exec", "nieznane.narzedzie"):
            self.assertFalse(loop_mod.retry_after_crash(tool), tool)

    def test_unknown_exits_with_three(self) -> None:
        self.assertEqual(loop_mod.EXIT_CODES[loop_mod.UNKNOWN], 3)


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

    def test_proposed_append_left_by_a_crash_is_unknown_and_not_retried(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-test", "test")
        store.create_task("s-test", "s-test", "test", "running")
        store.proposed(
            "s-test", 1, "fs.append",
            json.dumps({"content": "a", "path": "a.txt"}, sort_keys=True),
        )

        outcome, client = self._run(
            [loop_mod.Action("fs.append", {"path": "a.txt", "content": "a"})]
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertEqual([r[3] for r in self.steps("s-test")], ["abandoned"])
        self.assertEqual(len(outcome.recovered), 1)
        self.assertEqual(outcome.recovered[0].status, "unknown")

    def test_proposed_write_left_by_a_crash_is_retried_not_duplicated(self) -> None:
        # `fs.write`/`memory.ingest` są `idempotent` w rdzeniu
        # (`EffectClass::retry_after_crash`), więc host musi mieć tę samą
        # politykę: powtórka z tą samą treścią daje ten sam stan.
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-test", "test")
        store.create_task("s-test", "s-test", "test", "running")
        args = json.dumps({"content": "a", "path": "a.txt"}, sort_keys=True)
        store.proposed("s-test", 1, "fs.write", args)
        store.mark_abandoned("s-test", 1, store_mod.crash_note())

        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})]
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1, "idempotent wolno powtórzyć")
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "a")
        self.assertEqual([r[3] for r in self.steps("s-test")], ["done"])

    def test_crash_policy_for_memory_ingest_and_notify_send(self) -> None:
        # Idempotent (memory.ingest) wolno powtórzyć bez duplikatu;
        # non_idempotent (notify.send) kończy się UNKNOWN bez wywołania.
        cases = [
            ("memory.ingest", {"path": "nota.md", "title": "Nota"}, loop_mod.DONE, 1),
            ("notify.send", {"message": "hej"}, loop_mod.UNKNOWN, 0),
        ]
        for tool, args, expected_status, expected_calls in cases:
            with self.subTest(tool=tool):
                ws = self.ws / tool.replace(".", "-")
                ws.mkdir()
                store = store_mod.Store.for_workspace(ws)
                store.init()
                store.create_session("s-test", "test")
                store.create_task("s-test", "s-test", "test", "running")
                store.proposed("s-test", 1, tool, json.dumps(args, sort_keys=True))
                store.mark_abandoned("s-test", 1, store_mod.crash_note())

                client = FakeClient(ws)
                outcome = loop_mod.run_task(
                    "test",
                    ws,
                    client=client,
                    plan=[loop_mod.Action(tool, args)],
                    session_id="s-test",
                    out=lambda line: None,
                )
                self.assertEqual(outcome.status, expected_status)
                self.assertEqual(outcome.steps[0].effect_class, loop_mod.EFFECT_CLASS[tool])
                self.assertEqual(len(client.calls), expected_calls)
                rows = self.steps_in(ws, "s-test")
                self.assertEqual([r[3] for r in rows], ["done"] if expected_calls else ["abandoned"])

    def test_proposed_with_other_arguments_is_a_client_error(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-test", "test")
        store.proposed(
            "s-test", 1, "fs.write",
            json.dumps({"content": "a", "path": "a.txt"}, sort_keys=True),
        )
        outcome, client = self._run(
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "b"})]
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())


class UnknownAfterEffectTest(WorkspaceCase):
    """Efekt zaszedł, wynik nie dotarł → `UNKNOWN`, nie `FAILED`."""

    def _run(self, result: ToolResult):
        calls: list[tuple] = []

        def call(name, args, *, task_id, session_id, step_id, timeout=None):
            calls.append((name, session_id, step_id))
            (self.ws / "a.txt").write_text("a", encoding="utf-8")
            return result

        client = FakeClient(self.ws)
        client.call = call
        outcome = loop_mod.run_task(
            "test",
            self.ws,
            client=client,
            plan=[loop_mod.Action("fs.write", {"path": "a.txt", "content": "a"})],
            session_id="s-test",
            out=lambda line: None,
        )
        return outcome, calls

    def test_core_unknown_after_effect_keeps_proposed_and_exits_unknown(self) -> None:
        outcome, calls = self._run(
            ToolResult.error(
                "IO_ERROR",
                "efekt wykonany, ale wynik niezapisany (unknown): test",
            )
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(outcome.exit_code, 3)
        self.assertEqual(len(calls), 1, "kroku nie wolno powtarzac")
        self.assertTrue((self.ws / "a.txt").exists(), "efekt zaszedl")
        self.assertEqual([r[3] for r in self.steps("s-test")], ["proposed"])
        self.assertEqual(self.task_status("s-test"), "unknown")
        self.assertEqual(outcome.steps[0].effect_class, "idempotent")

    def test_transport_timeout_after_effect_is_unknown(self) -> None:
        outcome, calls = self._run(
            ToolResult.error("TIMEOUT", "TIMEOUT: serwer MCP nie odpowiedzial w 30 s", transport=True)
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(outcome.exit_code, 3)
        self.assertEqual(len(calls), 1)
        self.assertEqual([r[3] for r in self.steps("s-test")], ["proposed"])
        self.assertEqual(self.task_status("s-test"), "unknown")

    def test_tool_error_stays_failed(self) -> None:
        outcome, calls = self._run(
            ToolResult.error("DENIED", "odmowa: sciezka poza workspace")
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.exit_code, 4)
        self.assertEqual(len(calls), 1)
        self.assertTrue((self.ws / "a.txt").exists())
        # Błąd narzędzia to wynik: krok jest zamknięty, nie `unknown`.
        rows = self.steps("s-test")
        self.assertEqual([r[3] for r in rows], ["done"])
        self.assertFalse(json.loads(rows[0][4])["ok"])
        self.assertEqual(self.task_status("s-test"), "failed")


class CompleteGuardTest(WorkspaceCase):
    """`complete` pisze tylko do `proposed` — nie wskrzesza i nie nadpisuje."""

    def setUp(self) -> None:
        super().setUp()
        self.store = store_mod.Store.for_workspace(self.ws)
        self.store.init()
        self.store.create_session("s-test", "test")

    def test_abandoned_step_cannot_be_revived(self) -> None:
        self.store.proposed("s-test", 1, "fs.write", "{}")
        self.store.mark_abandoned("s-test", 1, '{"skipped":"crash_before_result"}')
        with self.assertRaises(store_mod.StoreError):
            self.store.complete("s-test", 1, '{"ok":true}')
        rows = self.steps("s-test")
        self.assertEqual(rows[0][3], "abandoned")
        self.assertIn("crash_before_result", rows[0][4])

    def test_recorded_result_cannot_be_overwritten(self) -> None:
        self.store.proposed("s-test", 1, "fs.write", "{}")
        self.store.complete("s-test", 1, '{"ok":true,"bytes":1}')
        with self.assertRaises(store_mod.StoreError):
            self.store.complete("s-test", 1, '{"ok":false,"bytes":999}')
        rows = self.steps("s-test")
        self.assertEqual(rows[0][3], "done")
        self.assertEqual(json.loads(rows[0][4]), {"ok": True, "bytes": 1})

    def test_reopen_only_accepts_an_abandoned_step(self) -> None:
        self.store.proposed("s-test", 1, "fs.write", "{}")
        with self.assertRaises(store_mod.StoreError):
            self.store.reopen("s-test", 1)
        self.store.mark_abandoned("s-test", 1, store_mod.crash_note())
        self.store.reopen("s-test", 1)
        self.assertEqual([r[3] for r in self.steps("s-test")], ["proposed"])

    def test_complete_without_a_proposed_row_is_an_error(self) -> None:
        with self.assertRaises(store_mod.StoreError):
            self.store.complete("s-test", 9, '{"ok":true}')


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
