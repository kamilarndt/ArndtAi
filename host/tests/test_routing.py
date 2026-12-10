"""Tiered routing + budżet sesji (T18, #23). Zero sieci, stub providera."""

from __future__ import annotations

import json
import unittest
from unittest import mock
from pathlib import Path

from ardntai_py import loop as loop_mod
from ardntai_py import provider as provider_mod
from ardntai_py import review as review_mod
from ardntai_py import routing as routing_mod
from ardntai_py.mcp import ToolResult
from ardntai_py.provider import Decision, ProviderConfig, ProviderError, ToolCall
from util import WorkspaceCase, run_host

KEY = "routing-test-key"

TOOLS = {
    "fs.write": {
        "description": "zapis",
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
    "fs.read": {
        "description": "odczyt",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    contract_version = "0.3"

    def __init__(self, tools=None) -> None:
        self.calls = []
        self.tools = TOOLS if tools is None else tools

    def list_tools(self):
        return self.tools

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, args))
        return ToolResult(
            ok=True,
            output={"path": args.get("path", ""), "echo": args.get("content", "")},
            bytes=1,
        )


class StubProvider:
    profile = None

    def __init__(self, decisions) -> None:
        self.decisions = list(decisions)
        self.calls = 0
        self.config = ProviderConfig(api_key=KEY)

    def chat(self, messages, tools):
        self.calls += 1
        item = self.decisions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def write_decision(usage_total=10, call_id="call-1", path="a.txt", content="alfa"):
    return Decision(
        tool="fs.write",
        args={"path": path, "content": content},
        thought="zapisuje",
        tool_call_id=call_id,
        usage={"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": usage_total},
    )


def finish_decision(text="gotowe", usage_total=5):
    return Decision(
        finish=True, content=text,
        usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": usage_total},
    )


def transcript_lines(ws: Path, session_id: str) -> list[dict]:
    path = ws / ".agent" / "transcripts" / (session_id + ".jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def find(lines: list[dict], kind: str) -> dict | None:
    for line in lines:
        if line.get("kind") == kind:
            return line
    return None


POLICY_JSON = {
    "rules": {
        "read": {"provider": "mock", "model": "cheap"},
        "write": {"provider": "mock", "model": "default"},
        "critical": {"provider": "openai", "model": "strong"},
    },
    "budget_tokens": 100000,
    "fallback": {"provider": "mock", "model": "mock-cheap"},
}


class RoutingTest(WorkspaceCase):
    def policy(self) -> routing_mod.RoutingPolicy:
        return routing_mod.policy_from_dict(json.loads(json.dumps(POLICY_JSON)), "test")

    # -- klasyfikacja -----------------------------------------------------
    def test_read_plan_routes_cheap(self):
        plan = loop_mod.compile_plan("read a.txt")
        route = self.policy().route_for(
            routing_mod.classify_tools([a.tool for a in plan])
        )
        self.assertEqual((route.kind, route.model), ("read", "cheap"))

    def test_write_plan_routes_default(self):
        plan = loop_mod.compile_plan("write a.txt :: alfa; read a.txt")
        route = self.policy().route_for(
            routing_mod.classify_tools([a.tool for a in plan])
        )
        self.assertEqual((route.kind, route.model), ("write", "default"))

    def test_criterion_forces_critical(self):
        plan = loop_mod.compile_plan("read a.txt")
        kind = routing_mod.classify_tools([a.tool for a in plan], critical=True)
        route = self.policy().route_for(kind)
        self.assertEqual((route.kind, route.model), ("critical", "strong"))

    def test_no_config_is_default_behavior(self):
        policy = routing_mod.load_policy(self.ws)
        self.assertEqual(policy.source, "default")
        route = policy.route_for("write")
        self.assertEqual((route.provider, route.model), ("mock", "mock"))
        self.assertIn("brak konfigu", route.reason)

    # -- walidacja fail-closed --------------------------------------------
    def test_bad_json_and_shape_are_routing_error(self):
        bad = self.ws / ".agent" / "routing.json"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("{nie json", encoding="utf-8")
        with self.assertRaises(routing_mod.RoutingError):
            routing_mod.load_policy(self.ws)
        bad.write_text('{"rules": {"read": {"provider": "tani"}}}', encoding="utf-8")
        with self.assertRaises(routing_mod.RoutingError):
            routing_mod.load_policy(self.ws)
        bad.write_text('{"budget_tokens": 0}', encoding="utf-8")
        with self.assertRaises(routing_mod.RoutingError):
            routing_mod.load_policy(self.ws)

    def test_profile_routing_section(self):
        profile = type("P", (), {"name": "ops", "routing": {"rules": {"read": {"provider": "mock", "model": "cheap"}}}})()
        policy = routing_mod.load_policy(self.ws, profile=profile)
        self.assertEqual(policy.route_for("read").model, "cheap")

    # -- licznik i budżet ---------------------------------------------------
    def test_ledger_cost_estimate(self):
        ledger = routing_mod.UsageLedger()
        ledger.add({"prompt_tokens": 1000, "completion_tokens": 1000, "total_tokens": 2000}, model="strong")
        self.assertEqual(ledger.total_tokens, 2000)
        self.assertAlmostEqual(ledger.cost_usd, 0.02)
        self.assertTrue(ledger.over_budget(1000))
        self.assertFalse(ledger.over_budget(2000))
        self.assertFalse(ledger.over_budget(None))

    def test_budget_stop_with_entry_not_silent_cut(self):
        provider = StubProvider(
            [write_decision(100, "c1"), write_decision(100, "c2"), finish_decision()]
        )
        outcome = loop_mod.run_task(
            "zapisz pliki",
            self.ws,
            client=FakeClient(),
            provider=provider,
            routing=self.policy(),
            budget_tokens=150,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        lines = transcript_lines(self.ws, outcome.session_id)
        exceeded = find(lines, "budget_exceeded")
        self.assertIsNotNone(exceeded)
        self.assertEqual(exceeded["total_tokens"], 200)
        # Stop PRZED drugim efektem: tylko pierwszy krok wykonany.
        self.assertEqual(len(outcome.steps), 1)

    def test_ledger_in_transcript_task_start_and_end(self):
        provider = StubProvider([write_decision(10, "c1"), finish_decision("ok", 5)])
        outcome = loop_mod.run_task(
            "zapisz a.txt", self.ws, client=FakeClient(),
            provider=provider, routing=self.policy(),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        lines = transcript_lines(self.ws, outcome.session_id)
        start = find(lines, "task_start")
        self.assertEqual(start["route"]["kind"], "write")
        self.assertEqual(start["route"]["model"], "default")
        end = find(lines, "task_end")
        self.assertEqual(end["usage"]["total_tokens"], 15)
        decision = find(lines, "provider_decision")
        self.assertEqual(decision["route"]["kind"], "write")

    # -- fallback: RAZ retry, potem FAILED ----------------------------------
    def test_fallback_once_then_done(self):
        primary = StubProvider([ProviderError("timeout 1"), write_decision(10, "c1"), finish_decision()])
        fallback = StubProvider([write_decision(10, "f1"), finish_decision()])
        chat = routing_mod.FallbackChat(primary, fallback)
        first = chat.chat([], TOOLS)
        self.assertEqual(first.tool, "fs.write")
        self.assertTrue(chat.used_fallback)
        self.assertEqual(chat.retries, 1)
        self.assertEqual(primary.calls, 1)

    def test_fallback_double_fail_is_failed_with_reason_no_loop(self):
        primary = StubProvider([ProviderError("timeout"), ProviderError("znowu")])
        fallback = StubProvider([ProviderError("500")])
        chat = routing_mod.FallbackChat(primary, fallback)
        with self.assertRaises(ProviderError) as ctx:
            chat.chat([], TOOLS)
        self.assertIn("primary", str(ctx.exception))
        self.assertIn("fallback", str(ctx.exception))
        self.assertEqual((primary.calls, fallback.calls), (1, 1))

    def test_agent_loop_uses_fallback_and_logs_it(self):
        primary = StubProvider([ProviderError("timeout"), finish_decision("po fallbacku", 5)])
        outcome = loop_mod.run_task(
            "zadanie", self.ws, client=FakeClient(), provider=primary,
            routing=self.policy(),
            fallback_provider=routing_mod.MockFallback(),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        lines = transcript_lines(self.ws, outcome.session_id)
        retry = find(lines, "provider_fallback")
        self.assertIsNotNone(retry)
        self.assertIn("timeout", retry["reason"])

    # -- mock zawsze offline --------------------------------------------------
    def test_mock_fallback_offline_no_key_no_network(self):
        import os

        env = {k: v for k, v in os.environ.items() if k != "ARNDTAI_API_KEY"}
        with mock.patch.dict(os.environ, env, clear=True):
            offline = routing_mod.build_provider({"provider": "mock", "model": "mock-cheap"})
            decision = offline.chat([], {})
            self.assertTrue(decision.finish)

    # -- review-accept to trasa krytyczna --------------------------------------
    def test_review_accept_logs_critical_route(self):
        entry = review_mod.propose(
            self.ws, "s-1", "recenzja",
            "fs.write", {"path": "a.txt", "content": "alfa"},
        )
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=FakeClient(), routing=self.policy()
        )
        self.assertEqual(result["status"], review_mod.DONE)
        lines = transcript_lines(self.ws, "s-1")
        decision = find(lines, "review_decision")
        self.assertEqual(decision["route"]["kind"], "critical")
        self.assertEqual(decision["route"]["model"], "strong")

    def test_fallback_per_decision_not_sticky_two_rounds_fail(self):
        # Retry dotyczy JEDNEJ decyzji: decyzja 1 (primary pada → fallback
        # pisze → krok done), decyzja 2 ZNÓW próbuje primary (nie sticky)
        # → pada → fallback pada → FAILED z powodem obu prób.
        primary = StubProvider(
            [ProviderError("timeout-1"), ProviderError("timeout-2")]
        )
        fallback = StubProvider(
            [write_decision(10, "f1"), ProviderError("boom-500")]
        )
        outcome = loop_mod.run_task(
            "zadanie", self.ws, client=FakeClient(), provider=primary,
            routing=self.policy(), fallback_provider=fallback,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertIn("primary", outcome.reason)
        self.assertIn("fallback", outcome.reason)
        self.assertEqual((primary.calls, fallback.calls), (2, 2))
        lines = transcript_lines(self.ws, outcome.session_id)
        retries = [line for line in lines if line.get("kind") == "provider_fallback"]
        self.assertEqual(len(retries), 2)
        start = find(lines, "task_start")
        decisions = [line for line in lines if line.get("kind") == "provider_decision"]
        self.assertTrue(decisions)
        for decision in decisions:
            # Ślad spójny: każda decyzja niesie trasę primary z task_start.
            self.assertEqual(decision["route"], start["route"])
        self.assertEqual(start["route"]["kind"], "write")

    # -- CLI: --show-context pokazuje licznik -----------------------------------
    def test_show_context_prints_routing_and_usage(self):
        proc = run_host(["-w", str(self.ws), "--show-context", "read a.txt"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ROUTING kind=read", proc.stdout)
        self.assertIn("USAGE tokens=0", proc.stdout)

    def test_cli_bad_routing_file_is_exit_2(self):
        bad = self.ws / "bad-routing.json"
        bad.write_text("{nie json", encoding="utf-8")
        proc = run_host(
            ["-w", str(self.ws), "--routing-file", str(bad), "--show-context", "read a.txt"]
        )
        self.assertEqual(proc.returncode, 2)

    def test_review_accept_uses_routing_file(self):
        bad = self.ws / "bad-routing.json"
        bad.write_text("{nie json", encoding="utf-8")
        # Zły konfig wychodzi PRZED spawnem perimetru: exit 2 bez binarki.
        proc = run_host(
            ["-w", str(self.ws), "--routing-file", str(bad),
             "--review-accept", "r-nieistnieje"]
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("FAILED routing", proc.stderr)


if __name__ == "__main__":
    unittest.main()
