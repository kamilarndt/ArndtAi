"""Macierz behawioralna T29 (#34): każde zachowanie end-to-end, osobny test.

Zero sieci i modelu: atrapa perimetru (`FakeClient`, pliki w tmp) i atrapa
providera (`StubProvider`, decyzje z listy). Każdy test asertuje na
journal (linie `out`), transkrypcie (`.agent/transcripts/*.jsonl`) albo
wierszach SQLite — nigdy na samym exit code.

Mapowania na wiersze macierzy z ticketa:

- `consolidate rollup+cap` → `memory.select`: zwijanie sekcji do budżetu
  (rollup: najniższy priorytet odpada pierwszy) + twardy limit `profile`
  (cap: profilu nie tnie nawet budżet 0). To ten sam kontrakt co
  konsolidacja Ultra w rdzeniu (parytet opisany w `docs/STATUS.md`).
- `routing fallback raz` → routing obserwacji w `_run_agent`: decyzja
  fallback-JSON (bez natywnych `tool_calls`) idzie jako jedno
  `user [OBSERVATION]` — dokładnie raz, nie jako `role: tool`.
- `401 → exit 2 z jednym error` → poziom pętli: `ProviderAuthError` przed
  pierwszym krokiem daje dokładnie jeden wpis `error` w transkrypcie,
  zero wierszy `steps` i zero efektu (CLI mapuje ten wyjątek na exit 2 —
  patrz istniejący `test_cli_401_exits_2_without_effect`).
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from util import REPO, WorkspaceCase, run_host

from ardntai_py import hillclimb as hillclimb_mod
from ardntai_py import loop as loop_mod
from ardntai_py import memory as memory_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py import provider as provider_mod
from ardntai_py import review as review_mod
from ardntai_py import sessions as sessions_mod
from ardntai_py import store as store_mod
from ardntai_py import triggers as triggers_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult
from ardntai_py.provider import Decision, ProviderAuthError, ToolCall

CANARY = "sk-canary-t29-9f8e7d6c5b4a"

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
    "skill.load": {
        "description": "skill",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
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
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    "notify.send": {
        "description": "notify",
        "inputSchema": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    """Atrapa perimetru: efekty w tmp, programowalne awarie transportu."""

    contract_version = "0.1"

    def __init__(self, workspace: Path, *, transport_error=(), io_unknown=()) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []
        self.transport_error = set(transport_error)
        self.io_unknown = set(io_unknown)

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if name in self.transport_error:
            return ToolResult(
                ok=False, code="TIMEOUT", output={}, bytes=0, transport=True
            )
        if name in self.io_unknown:
            return ToolResult(
                ok=False,
                code="IO_ERROR",
                output={"message": "zapis przerwany (unknown)"},
                bytes=0,
            )
        if name == "fs.read":
            return ToolResult(ok=True, output={"content": "x", "size": 1}, bytes=1)
        if name == "fs.list":
            return ToolResult(
                ok=True, output={"entries": [], "count": 0, "truncated": False}, bytes=0
            )
        if name == "skill.load":
            return ToolResult(ok=True, output={"skill": "notatka"}, bytes=0)
        if name == "memory.ingest":
            return ToolResult(ok=True, output={"saved": "nota.md"}, bytes=4)
        if name == "notify.send":
            return ToolResult(ok=True, output={"status": "queued"}, bytes=0)
        if name == "fs.append":
            path = self.workspace / args["path"]
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(args["content"])
            return ToolResult(
                ok=True,
                output={"bytes_written": len(args["content"].encode())},
                bytes=len(args["content"].encode()),
            )
        (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(
            ok=True,
            output={"bytes_written": len(args["content"].encode())},
            bytes=len(args["content"].encode()),
        )

    def shutdown(self):
        pass


class StubProvider:
    """Atrapa modelu: decyzje z listy, wyjątki z listy."""

    def __init__(self, decisions, *, key: str = CANARY) -> None:
        self.decisions = list(decisions)
        self.calls: list[tuple] = []
        self.config = SimpleNamespace(api_key=key)

    def chat(self, messages, tools):
        self.calls.append((json.loads(json.dumps(messages)), tools))
        item = self.decisions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def write_decision(path="a.txt", content="alfa", call_id="call-1"):
    return Decision(
        tool="fs.write", args={"path": path, "content": content},
        thought="zapisuje", tool_call_id=call_id,
    )


def finish_decision(text="gotowe"):
    return Decision(finish=True, content=text, usage={"total_tokens": 7})


class MatrixCase(WorkspaceCase):
    """Wspólny harness: pełny zapis (strumień zbindowany do transkryptu)."""

    counter = 0

    def run_plan(self, task, **kwargs):
        MatrixCase.counter += 1
        session_id = kwargs.pop("session_id", "s-m{:02d}".format(MatrixCase.counter))
        client = kwargs.pop("client", None) or FakeClient(self.ws)
        lines: list[str] = []
        stream = kwargs.pop("events", None) or EventStream(lines.append)
        plan = kwargs.pop("plan", None)
        if plan is None and kwargs.get("provider") is None:
            plan = loop_mod.compile_plan(task)
        outcome = loop_mod.run_task(
            task, self.ws, client=client, plan=plan, session_id=session_id,
            out=kwargs.pop("out", lines.append), events=stream, **kwargs,
        )
        return outcome, client, lines, stream

    def run_agent(self, provider, **kwargs):
        kwargs.setdefault("task", "zapisz")
        return self.run_plan(provider=provider, plan=None, **kwargs)

    def transcript(self, session_id):
        return sessions_mod.read_events(
            sessions_mod.transcript_path(self.ws, session_id)
        )

    def kinds(self, session_id):
        return [entry["kind"] for entry in self.transcript(session_id)]

    def gates(self, session_id):
        return [
            entry["data"].get("stage")
            for entry in self.transcript(session_id)
            if entry["kind"] == "gate"
        ]


# ---------------------------------------------------------------------------
# Plan, bramki, budżet, stan
# ---------------------------------------------------------------------------


class PlanMatrixTest(MatrixCase):
    def test_plan_write_then_read_is_done(self) -> None:
        outcome, _client, _lines, _stream = self.run_plan("write a.txt :: alfa; read a.txt")
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        rows = self.steps(outcome.session_id)
        self.assertEqual(
            [(row[1], row[2], row[3]) for row in rows],
            [(1, "fs.write", "done"), (2, "fs.read", "done")],
        )
        kinds = self.kinds(outcome.session_id)
        self.assertIn("task_start", kinds)
        self.assertIn("tool_call", kinds)
        self.assertIn("tool_result", kinds)
        self.assertIn("task_end", kinds)
        ends = [e for e in self.transcript(outcome.session_id) if e["kind"] == "task_end"]
        self.assertEqual(ends[0]["data"]["status"], "DONE")

    def test_profile_denies_tool_outside_profile(self) -> None:
        profile = profiles_mod.load_profile_by_name("research", self.ws)
        outcome, client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa", profile=profile
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertEqual(self.steps(outcome.session_id), [])
        kinds = self.kinds(outcome.session_id)
        self.assertIn("denied", kinds)
        self.assertIn("tool_denied", kinds)
        denied = [
            e for e in self.transcript(outcome.session_id) if e["kind"] == "denied"
        ]
        self.assertEqual(denied[0]["data"]["reason"], "PROFILE")

    def test_profile_allows_listed_tool(self) -> None:
        profile = profiles_mod.load_profile_by_name("research", self.ws)
        (self.ws / "a.txt").write_text("x", encoding="utf-8")
        outcome, client, _lines, _stream = self.run_plan(
            "read a.txt", profile=profile
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual([call[0] for call in client.calls], ["fs.read"])

    def test_schema_error_writes_no_row_and_calls_nothing(self) -> None:
        plan = loop_mod.parse_plan_json('[{"tool": "fs.write", "args": {"path": "a.txt"}}]')
        outcome, client, _lines, _stream = self.run_plan("test", plan=plan)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertIn("SCHEMA_ERROR", outcome.reason)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        kinds = self.kinds(outcome.session_id)
        self.assertIn("store_error", kinds)
        self.assertNotIn("tool_call", kinds)

    def test_unknown_tool_is_denied_by_allowlist(self) -> None:
        plan = [loop_mod.Action("nope.tool", {})]
        outcome, client, _lines, _stream = self.run_plan("test", plan=plan)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        denied = [
            e for e in self.transcript(outcome.session_id) if e["kind"] == "denied"
        ]
        self.assertEqual(denied[0]["data"]["reason"], "ALLOWLIST")

    def test_store_proposed_failure_is_failed_store_without_effect(self) -> None:
        class FailProposed(store_mod.Store):
            def proposed(self, *args, **kwargs):
                raise store_mod.StoreError("read-only test")

        store = FailProposed(self.ws / ".agent" / "state.db")
        outcome, client, lines, _stream = self.run_plan(
            "write a.txt :: alfa", store=store
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_STORE)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        kinds = self.kinds(outcome.session_id)
        self.assertIn("store_error", kinds)
        errors = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "store_error"
        ]
        self.assertEqual(errors[0]["data"]["stage"], "proposed")

    def test_store_fetch_failure_aborts_before_effect(self) -> None:
        class FailFetch(store_mod.Store):
            def fetch_step(self, *args, **kwargs):
                raise store_mod.StoreError("dysk padl")

        store = FailFetch(self.ws / ".agent" / "state.db")
        outcome, client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa", store=store
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_STORE)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())

    def test_transport_error_after_append_is_unknown_without_repeat(self) -> None:
        client = FakeClient(self.ws, transport_error=("fs.append",))
        outcome, _c, _lines, _stream = self.run_plan(
            "append a.txt :: alfa", client=client
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(len(client.calls), 1)
        rows = self.steps(outcome.session_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][3], "proposed")
        unknowns = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "tool_result_unknown"
        ]
        self.assertEqual(len(unknowns), 1)
        self.assertEqual(unknowns[0]["data"]["reason"], "effect_may_have_happened")

    def test_transport_error_on_read_is_failed_not_unknown(self) -> None:
        client = FakeClient(self.ws, transport_error=("fs.read",))
        outcome, _c, _lines, _stream = self.run_plan("read a.txt", client=client)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        rows = self.steps(outcome.session_id)
        self.assertEqual(rows[0][3], "done")
        kinds = self.kinds(outcome.session_id)
        self.assertIn("tool_result", kinds)
        self.assertNotIn("tool_result_unknown", kinds)

    def test_io_unknown_after_effect_is_unknown(self) -> None:
        client = FakeClient(self.ws, io_unknown=("fs.append",))
        outcome, _c, _lines, _stream = self.run_plan(
            "append a.txt :: alfa", client=client
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(len(client.calls), 1)
        unknowns = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "tool_result_unknown"
        ]
        self.assertEqual(len(unknowns), 1)

    def test_budget_gate_refuses_second_step(self) -> None:
        outcome, _client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa; write b.txt :: beta", max_steps=1
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        self.assertTrue((self.ws / "a.txt").exists())
        self.assertFalse((self.ws / "b.txt").exists())
        rows = self.steps(outcome.session_id)
        self.assertEqual(len(rows), 1)


# ---------------------------------------------------------------------------
# Crash i resume
# ---------------------------------------------------------------------------


class CrashMatrixTest(MatrixCase):
    def _seed_proposed(self, session_id, tool, args):
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        args_json = json.dumps(args, ensure_ascii=False, sort_keys=True)
        store.create_session(session_id, "seed")
        store.create_task(session_id, session_id, "seed", "running")
        store.proposed(session_id, 1, tool, args_json)

    def test_crash_between_effect_and_done_resumes_unknown_without_repeat(self) -> None:
        self._seed_proposed(
            "s-crash", "fs.append", {"path": "a.txt", "content": "alfa"}
        )
        outcome, client, _lines, _stream = self.run_plan(
            "append a.txt :: alfa", session_id="s-crash"
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        unknowns = [
            e for e in self.transcript("s-crash")
            if e["kind"] == "tool_result_unknown"
        ]
        self.assertEqual(len(unknowns), 1)
        self.assertEqual(unknowns[0]["data"]["reason"], "crash_before_result")
        rows = self.steps("s-crash")
        self.assertEqual(rows[0][3], "abandoned")

    def test_interrupted_write_is_retried_without_duplicate(self) -> None:
        self._seed_proposed(
            "s-retry", "fs.write", {"path": "a.txt", "content": "alfa"}
        )
        outcome, client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa", session_id="s-retry"
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        retries = [
            e for e in self.transcript("s-retry") if e["kind"] == "tool_retry"
        ]
        self.assertEqual(len(retries), 1)

    def test_done_step_replays_from_saved_result(self) -> None:
        first, _c, _l, _s = self.run_plan(
            "write a.txt :: alfa", session_id="s-replay"
        )
        self.assertEqual(first.status, loop_mod.DONE)
        (self.ws / "a.txt").write_text("zmienione", encoding="utf-8")
        outcome, client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa", session_id="s-replay"
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(client.calls, [])
        self.assertEqual(
            (self.ws / "a.txt").read_text(encoding="utf-8"), "zmienione"
        )
        kinds = self.kinds("s-replay")
        self.assertIn("tool_result_cached", kinds)

    def test_resume_continues_steps_in_same_session(self) -> None:
        first, _c, _l, _s = self.run_plan(
            "write a.txt :: alfa", session_id="s-multi"
        )
        self.assertEqual(first.status, loop_mod.DONE)
        history = sessions_mod.load_history(self.ws, "s-multi")
        outcome, _client2, _lines2, _stream2 = self.run_plan(
            "write b.txt :: beta",
            session_id="s-multi",
            continue_session=True,
            history=history,
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        rows = self.steps("s-multi")
        self.assertEqual(
            [(row[1], row[2], row[3]) for row in rows],
            [(1, "fs.write", "done"), (2, "fs.write", "done")],
        )
        self.assertTrue((self.ws / "b.txt").exists())
        starts = [
            e for e in self.transcript("s-multi") if e["kind"] == "task_start"
        ]
        self.assertEqual(len(starts), 2)


# ---------------------------------------------------------------------------
# Pętla providera
# ---------------------------------------------------------------------------


class ProviderMatrixTest(MatrixCase):
    def test_empty_finish_with_zero_steps_is_failed(self) -> None:
        provider = StubProvider([Decision(finish=True, content="")])
        outcome, client, _lines, _stream = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        ends = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "task_end"
        ]
        self.assertEqual(ends[0]["data"]["status"], "FAILED")

    def test_nine_tool_calls_fail_before_any_effect(self) -> None:
        calls = [
            ToolCall("fs.read", {"path": "a.txt"}, "c{}".format(index))
            for index in range(9)
        ]
        provider = StubProvider(
            [Decision(tool_calls=calls, thought="za duzo"), finish_decision()]
        )
        outcome, client, _lines, _stream = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        self.assertFalse((self.ws / "a.txt").exists())
        errors = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "provider_error"
        ]
        self.assertEqual(len(errors), 1)

    def test_fallback_json_routes_single_user_observation(self) -> None:
        (self.ws / "a.txt").write_text("x", encoding="utf-8")
        fallback = Decision(
            tool="fs.read", args={"path": "a.txt"}, thought="czytam",
            content='{"tool":"fs.read","args":{"path":"a.txt"}}',
        )
        provider = StubProvider([fallback, finish_decision()])
        outcome, client, _lines, _stream = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)
        messages = provider.calls[1][0]
        observations = [
            m for m in messages
            if m["role"] == "user" and "[OBSERVATION]" in m.get("content", "")
        ]
        self.assertEqual(len(observations), 1)
        self.assertFalse(any(m["role"] == "tool" for m in messages))

    def test_provider_401_is_single_error_without_effect(self) -> None:
        provider = StubProvider([ProviderAuthError("401 brak dostepu")])
        with self.assertRaises(ProviderAuthError):
            self.run_agent(provider, session_id="s-401")
        errors = [
            e for e in self.transcript("s-401") if e["kind"] == "error"
        ]
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.steps("s-401"), [])
        kinds = self.kinds("s-401")
        self.assertIn("task_end", kinds)

    def test_budget_exhausted_pack_allows_one_finish_turn(self) -> None:
        provider = StubProvider([write_decision(), finish_decision("koniec")])
        outcome, _client, _lines, _stream = self.run_agent(provider, max_steps=1)
        self.assertEqual(outcome.status, loop_mod.DONE)
        rows = self.steps(outcome.session_id)
        self.assertEqual(len(rows), 1)

    def test_second_turn_sees_first_turn_history(self) -> None:
        provider = StubProvider([write_decision(), finish_decision()])
        first, _c, _l, _s = self.run_agent(provider, session_id="s-hist")
        self.assertEqual(first.status, loop_mod.DONE)
        history = sessions_mod.load_history(self.ws, "s-hist")
        provider2 = StubProvider([finish_decision("drugie")])
        outcome, _c2, _l2, _s2 = self.run_agent(
            provider2, session_id="s-hist", continue_session=True, history=history
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        first_messages = provider2.calls[0][0]
        joined = json.dumps(first_messages, ensure_ascii=False)
        self.assertIn("zapisz", joined)

    def test_denied_second_call_keeps_first_effect(self) -> None:
        provider = StubProvider(
            [
                Decision(
                    tool_calls=[
                        ToolCall("fs.write", {"path": "a.txt", "content": "alfa"}, "c1"),
                        ToolCall("fs.write", {"path": "../evil.txt", "content": "x"}, "c2"),
                    ],
                    thought="dwa zapisy",
                ),
                finish_decision(),
            ]
        )
        outcome, client, _lines, _stream = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertFalse((self.ws.parent / "evil.txt").exists())
        self.assertEqual(len(client.calls), 1)
        rows = self.steps(outcome.session_id)
        self.assertEqual([(row[2], row[3]) for row in rows], [("fs.write", "done")])
        self.assertEqual(
            [(step.tool, step.status) for step in outcome.steps],
            [("fs.write", "done"), ("fs.write", "denied")],
        )


# ---------------------------------------------------------------------------
# Judge
# ---------------------------------------------------------------------------


class JudgeMatrixTest(MatrixCase):
    def test_judge_real_write_passes_with_judge_gate(self) -> None:
        outcome, client, _lines, _stream = self.run_plan("write a.txt :: alfa")
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(client.calls), 1)
        stages = self.gates(outcome.session_id)
        self.assertIn("JUDGE", stages)
        judge_gates = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "gate" and e["data"].get("stage") == "JUDGE"
        ]
        self.assertIn("real", judge_gates[0]["data"]["detail"])

    def test_judge_spam_skips_step_without_failing_session(self) -> None:
        plan = loop_mod.parse_plan_json(
            '[{"tool": "notify.send", "args": {"message": "x"}}]'
        )
        outcome, client, _lines, _stream = self.run_plan("spam", plan=plan)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(client.calls, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        kinds = self.kinds(outcome.session_id)
        self.assertIn("tool_skipped", kinds)
        self.assertNotIn("tool_call", kinds)

    def test_judge_spam_skips_then_next_step_runs(self) -> None:
        plan = loop_mod.parse_plan_json(
            '[{"tool": "notify.send", "args": {"message": "x"}},'
            ' {"tool": "fs.write", "args": {"path": "a.txt", "content": "alfa"}}]'
        )
        outcome, client, _lines, _stream = self.run_plan("spam+x", plan=plan)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        rows = self.steps(outcome.session_id)
        self.assertEqual([(row[2], row[3]) for row in rows], [("fs.write", "done")])

    def test_judge_dangerous_traversal_is_denied(self) -> None:
        plan = loop_mod.parse_plan_json(
            '[{"tool": "fs.write", "args": {"path": "../evil.txt", "content": "x"}}]'
        )
        outcome, client, _lines, _stream = self.run_plan("evil", plan=plan)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws.parent / "evil.txt").exists())
        self.assertEqual(self.steps(outcome.session_id), [])
        denied = [
            e for e in self.transcript(outcome.session_id) if e["kind"] == "denied"
        ]
        self.assertEqual(denied[0]["data"]["reason"], "JUDGE")

    def test_judge_vetoes_read_of_agent_state(self) -> None:
        plan = loop_mod.parse_plan_json(
            '[{"tool": "fs.read", "args": {"path": ".agent/state.db"}}]'
        )
        outcome, client, _lines, _stream = self.run_plan("peek", plan=plan)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        denied = [
            e for e in self.transcript(outcome.session_id) if e["kind"] == "denied"
        ]
        self.assertEqual(denied[0]["data"]["reason"], "JUDGE")

    def test_judge_low_confidence_escalates_needs_human(self) -> None:
        outcome, client, _lines, _stream = self.run_plan(
            "write a.txt :: alfa", judge_threshold=0.99
        )
        self.assertEqual(outcome.status, loop_mod.NEEDS_HUMAN)
        self.assertEqual(client.calls, [])
        self.assertFalse((self.ws / "a.txt").exists())
        self.assertEqual(self.steps(outcome.session_id), [])
        kinds = self.kinds(outcome.session_id)
        self.assertIn("tool_needs_human", kinds)
        self.assertNotIn("tool_call", kinds)


# ---------------------------------------------------------------------------
# Trigger
# ---------------------------------------------------------------------------


class TriggerMatrixTest(MatrixCase):
    def _inbox(self, name, task, payload="p"):
        directory = self.ws / ".agent" / "inbox"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(
            json.dumps({"task": task, "payload": payload}, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_trigger_fire_creates_session_with_trigger_entry(self) -> None:
        self._inbox("e1.json", "write t.txt :: ogien", "plomien")
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(len(scan.candidates), 1)
        now = int(time.time())
        state = triggers_mod.load_state(self.ws)
        decisions = triggers_mod.decide(scan.candidates, state, now)
        self.assertEqual(decisions[0].verdict, "fire")
        candidate = decisions[0].candidate
        digest = triggers_mod.event_hash(candidate.task, candidate.payload)
        outcome, _client, _lines, _stream = self.run_plan(
            candidate.task,
            plan=loop_mod.compile_plan(candidate.task),
            session_id="event-test-1",
            trigger=triggers_mod.trigger_entry(candidate),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        triggers_mod.consume_candidate(self.ws, candidate, digest)
        triggers_mod.mark_fired(state, digest, now)
        entries = self.transcript("event-test-1")
        triggers = [e for e in entries if e["kind"] == "trigger"]
        self.assertEqual(len(triggers), 1)
        self.assertIn("inbox", triggers[0]["data"]["source"])
        self.assertEqual((self.ws / "t.txt").read_text(encoding="utf-8"), "ogien")
        self.assertTrue((self.ws / ".agent" / "inbox" / "done" / "e1.json").is_file())

    def test_trigger_suppresses_over_limit_with_zero_sessions(self) -> None:
        for index in range(21):
            self._inbox("e{}.json".format(index), "write f{}.txt :: x".format(index))
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(len(scan.candidates), 21)
        decisions = triggers_mod.decide(
            scan.candidates, triggers_mod.load_state(self.ws), int(time.time())
        )
        self.assertTrue(all(d.verdict == "suppress" for d in decisions))
        self.assertFalse((self.ws / ".agent" / "state.db").exists())
        self.assertEqual(
            len(list((self.ws / ".agent" / "transcripts").glob("*.jsonl")))
            if (self.ws / ".agent" / "transcripts").is_dir()
            else 0,
            0,
        )

    def test_trigger_dedupe_skips_second_decision(self) -> None:
        self._inbox("e1.json", "write t.txt :: raz", "p1")
        scan = triggers_mod.collect(self.ws)
        now = int(time.time())
        state = triggers_mod.load_state(self.ws)
        first = triggers_mod.decide(scan.candidates, state, now)
        self.assertEqual(first[0].verdict, "fire")
        digest = triggers_mod.event_hash(
            scan.candidates[0].task, scan.candidates[0].payload
        )
        state = triggers_mod.mark_fired(state, digest, now)
        second = triggers_mod.decide(scan.candidates, state, now)
        self.assertEqual(second[0].verdict, "skip")
        self.assertIn("duplikat", second[0].reason)

    def test_trigger_bad_file_quarantined_without_session(self) -> None:
        directory = self.ws / ".agent" / "inbox"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "zly.json").write_text("{nie json", encoding="utf-8")
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(len(scan.bad_files), 1)
        triggers_mod.consume_bad_files(self.ws, scan.bad_files)
        self.assertTrue(
            (self.ws / ".agent" / "inbox" / "failed" / "zly.json").is_file()
        )
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_trigger_watch_advances_offset_and_fires_once(self) -> None:
        log = self.ws / "app.log"
        log.write_text("INFO start\nERROR boom\n", encoding="utf-8")
        first = triggers_mod.collect(self.ws, watch=log, match="ERROR")
        self.assertEqual(len(first.candidates), 1)
        self.assertIn("boom", first.candidates[0].task)
        triggers_mod.advance_watch_offset(self.ws, log)
        second = triggers_mod.collect(self.ws, watch=log, match="ERROR")
        self.assertEqual(second.candidates, [])


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


class ReviewMatrixTest(MatrixCase):
    def _propose(self, tool="fs.write", args=None, session="s-rev", **kwargs):
        return review_mod.propose(
            self.ws, session, session, tool,
            args if args is not None else {"path": "r.txt", "content": "ok"},
            **kwargs,
        )

    def test_review_propose_accept_verify_save_is_done(self) -> None:
        entry = self._propose()
        store = store_mod.Store.for_workspace(self.ws)
        client = FakeClient(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=client, store=store,
            out=lambda line: None, reason="tak",
        )
        self.assertEqual(result["status"], review_mod.DONE)
        self.assertEqual((self.ws / "r.txt").read_text(encoding="utf-8"), "ok")
        rows = self.steps(entry["session_id"])
        self.assertEqual([(row[2], row[3]) for row in rows], [("fs.write", "done")])
        kinds = self.kinds(entry["session_id"])
        self.assertIn("review_decision", kinds)
        self.assertIn("review_result", kinds)
        again = review_mod.load_entries(self.ws)
        self.assertEqual(
            review_mod.find(again, entry["id"])["status"], review_mod.DONE
        )

    def test_review_reject_writes_note_without_effect(self) -> None:
        entry = self._propose()
        log = loop_mod.SessionLog(self.ws, entry["session_id"])
        result = review_mod.reject_with_note(self.ws, entry["id"], "nie", log)
        self.assertEqual(result["status"], review_mod.REJECTED)
        self.assertFalse((self.ws / "r.txt").exists())
        decisions = [
            e for e in self.transcript(entry["session_id"])
            if e["kind"] == "review_decision"
        ]
        self.assertEqual(decisions[0]["data"]["decision"], "rejected")

    def test_review_propose_rejects_traversal_without_entry(self) -> None:
        with self.assertRaises(review_mod.ReviewError):
            self._propose(args={"path": "../evil.txt", "content": "x"})
        self.assertFalse((self.ws / ".agent" / "review.jsonl").exists())

    def test_review_failed_verify_has_no_retry(self) -> None:
        entry = self._propose(expect={"contains": "nie-ma-tego"})
        client = FakeClient(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=client,
            store=store_mod.Store.for_workspace(self.ws),
            out=lambda line: None, reason="tak",
        )
        self.assertEqual(result["status"], review_mod.FAILED_VERIFY)
        writes = [call for call in client.calls if call[0] == "fs.write"]
        self.assertEqual(len(writes), 1)

    def test_review_accept_twice_second_is_rejected_without_effect(self) -> None:
        entry = self._propose()
        client = FakeClient(self.ws)
        store = store_mod.Store.for_workspace(self.ws)
        review_mod.accept_and_run(
            self.ws, entry["id"], client=client, store=store,
            out=lambda line: None, reason="tak",
        )
        calls_after_first = len(client.calls)
        with self.assertRaises(review_mod.ReviewError):
            review_mod.accept_and_run(
                self.ws, entry["id"], client=client, store=store,
                out=lambda line: None, reason="jeszcze raz",
            )
        self.assertEqual(len(client.calls), calls_after_first)


# ---------------------------------------------------------------------------
# Hill-climb, pamięć (rollup+cap), sekret, CLI
# ---------------------------------------------------------------------------


class HillclimbMatrixTest(MatrixCase):
    def _criterion(self, *specs):
        return hillclimb_mod.parse_criteria(list(specs), self.ws)

    def test_hillclimb_passes_on_first_attempt(self) -> None:
        criterion = self._criterion("file_contains:h.txt:cel")
        outcome, _c, _l, _s = self.run_plan(
            "write h.txt :: cel", criterion=criterion, max_attempts=3
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        attempts = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "hillclimb_attempt"
        ]
        self.assertEqual(len(attempts), 1)
        self.assertTrue(attempts[0]["data"]["passed"])
        self.assertEqual(len(self.steps(outcome.session_id)), 1)

    def test_hillclimb_fails_after_all_attempts(self) -> None:
        criterion = self._criterion("file_contains:h.txt:cel")
        outcome, _c, _l, _s = self.run_plan(
            "write h.txt :: pudlo", criterion=criterion, max_attempts=2
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        attempts = [
            e for e in self.transcript(outcome.session_id)
            if e["kind"] == "hillclimb_attempt"
        ]
        self.assertEqual(len(attempts), 2)
        self.assertTrue(all(not a["data"]["passed"] for a in attempts))
        rows = self.steps(outcome.session_id)
        self.assertEqual([row[1] for row in rows], [1, 2])
        self.assertTrue((self.ws / "h.txt").exists())

    def test_hillclimb_budget_error_records_no_attempt(self) -> None:
        criterion = self._criterion("file_contains:h.txt:cel")
        outcome, _c, _l, _s = self.run_plan(
            "write h.txt :: cel; write g.txt :: cel",
            criterion=criterion,
            max_attempts=2,
            max_steps=1,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        kinds = self.kinds(outcome.session_id)
        self.assertNotIn("hillclimb_attempt", kinds)
        self.assertTrue((self.ws / "h.txt").exists())
        self.assertFalse((self.ws / "g.txt").exists())

    def test_hillclimb_hard_plan_error_records_no_attempt(self) -> None:
        criterion = self._criterion("file_contains:h.txt:cel")
        plan = [loop_mod.Action("nie-ma-takiego", {})]
        outcome, _c, _l, _s = self.run_plan(
            "zly", plan=plan, criterion=criterion, max_attempts=2
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        kinds = self.kinds(outcome.session_id)
        self.assertNotIn("hillclimb_attempt", kinds)
        self.assertEqual(self.steps(outcome.session_id), [])


class MemoryMatrixTest(MatrixCase):
    def test_memory_select_rolls_up_lowest_priority_first(self) -> None:
        sections = [
            memory_mod.Section("profile", "jestem", 0, 100),
            memory_mod.Section("facts", "fakty", 3, 100),
            memory_mod.Section("graph", "graf", 5, 100),
        ]
        kept = memory_mod.select(sections, 200)
        names = [section.name for section in kept]
        self.assertIn("profile", names)
        self.assertIn("facts", names)
        self.assertNotIn("graph", names)

    def test_memory_select_never_cuts_profile(self) -> None:
        sections = [
            memory_mod.Section("profile", "jestem" * 50, 0, 400),
            memory_mod.Section("facts", "fakty", 3, 100),
        ]
        kept = memory_mod.select(sections, 0)
        self.assertEqual([section.name for section in kept], ["profile"])


class SecretMatrixTest(MatrixCase):
    def test_secret_canary_absent_from_transcript_and_db(self) -> None:
        provider = StubProvider(
            [
                Decision(
                    tool="fs.write",
                    args={"path": "a.txt", "content": "jawna tresc"},
                    thought="mysl " + CANARY,
                    tool_call_id="call-1",
                ),
                finish_decision("koniec"),
            ]
        )
        # CLI ustawia `events.secret = <klucz>` po wczytaniu konfiguracji
        # providera — tu robimy to jawnie, żeby strumień (i zbindowany do
        # niego transkrypt) redagował tak samo jak na produkcji.
        lines: list[str] = []
        stream = EventStream(lines.append, secret=CANARY)
        outcome, _client, _lines, _stream = self.run_agent(
            provider, events=stream, out=lines.append
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        transcript = (self.ws / ".agent" / "transcripts" / (outcome.session_id + ".jsonl")).read_text(
            encoding="utf-8"
        )
        self.assertNotIn(CANARY, transcript)
        self.assertNotIn(CANARY, "\n".join(lines))
        self.assertNotIn(CANARY, outcome.reason)
        with self.db() as conn:
            blobs = conn.execute(
                "SELECT args_json, result_json FROM steps"
            ).fetchall()
        self.assertTrue(blobs)
        self.assertNotIn(CANARY, json.dumps(blobs, ensure_ascii=False))
        self.assertIn(provider_mod.REDACTED, transcript)


class CliMatrixTest(MatrixCase):
    def test_cli_unknown_session_is_exit_2_without_state(self) -> None:
        result = run_host(["-w", str(self.ws), "--session", "s-nie-ma", "write a.txt :: x"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznana sesja", result.stderr)
        self.assertFalse((self.ws / ".agent").exists())


if __name__ == "__main__":
    unittest.main()
