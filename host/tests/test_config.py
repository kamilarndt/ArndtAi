"""T17 (#22): `config.describe` / `config.propose` — read-mostly konfiguracji.

Testy in-process z atrapą MCP (zero sieci, zero modelu): kompletność opisu,
kolejka `pending` bez zapisu do plików, redakcja sekretów, bramka profilu,
accept jako ręczna weryfikacja (maszyna nie pisze konfigu).
"""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from util import REPO, WorkspaceCase

from ardntai_py import config as config_mod
from ardntai_py import judge as judge_mod
from ardntai_py import loop as loop_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py import review as review_mod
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
    "fs.write": {
        "description": "write",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    """Atrapa perimetru — `config.*` nigdy nie woła perimetru."""

    contract_version = "0.3"

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []

    def list_tools(self):
        return dict(TOOLS)

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args)))
        raise AssertionError(
            "lokalne narzedzia config.* nie moga wolac perimetru: {}".format(name)
        )

    def shutdown(self):
        pass


def describe_action() -> list:
    return [loop_mod.Action("config.describe", {})]


def propose_action(target="judge.json", change=None, reason="test") -> list:
    return [
        loop_mod.Action(
            "config.propose",
            {"target": target, "change": change or {"threshold": 0.85}, "reason": reason},
        )
    ]


def run(plan, ws, profile=None, env_extra=None, memory_level=None):
    from ardntai_py import events as events_mod

    client = FakeClient(ws)
    stream = events_mod.EventStream(None)
    old = dict(os.environ)
    try:
        if env_extra:
            os.environ.update(env_extra)
        kwargs = {}
        if memory_level is not None:
            kwargs["memory_level"] = memory_level
        elif profile is not None:
            # Jak CLI: poziom pamięci bierze się z aktywnego profilu.
            kwargs["memory_level"] = profile.memory
        outcome = loop_mod.run_task(
            "test", ws, client=client, plan=plan,
            session_id="s-test", profile=profile, out=lambda line: None,
            events=stream, **kwargs,
        )
    finally:
        os.environ.clear()
        os.environ.update(old)
    return outcome, client


def stored_config(ws, session_id="s-test") -> dict:
    from contextlib import closing

    with closing(__import__("sqlite3").connect(str(ws / ".agent" / "state.db"))) as conn:
        row = conn.execute(
            "SELECT result_json FROM steps WHERE session_id=? ORDER BY step_id",
            (session_id,),
        ).fetchone()
    return json.loads(row[0])


def workspace_files(ws) -> set:
    return {
        str(path.relative_to(ws))
        for path in ws.rglob("*")
        if ".agent" not in path.parts and path.is_file()
    }


class ContractTest(unittest.TestCase):
    def test_effect_classes_are_read_and_non_idempotent(self) -> None:
        # Perimetr 1:1 z Rust (pilnuje `test_gates`), lokalne `config.*` obok.
        self.assertNotIn("config.describe", loop_mod.EFFECT_CLASS)
        self.assertEqual(loop_mod.LOCAL_EFFECT_CLASS["config.describe"], "read")
        self.assertEqual(loop_mod.LOCAL_EFFECT_CLASS["config.propose"], "non_idempotent")
        self.assertEqual(loop_mod.effect_of("config.describe"), "read")
        self.assertEqual(loop_mod.effect_of("config.propose"), "non_idempotent")
        self.assertEqual(loop_mod.effect_of("fs.read"), "read")
        self.assertEqual(loop_mod.effect_of("nie-ma-takiego"), "irreversible")
        self.assertTrue(loop_mod.retry_after_crash("config.describe"))
        self.assertFalse(loop_mod.retry_after_crash("config.propose"))

    def test_known_tools_cover_both_in_judge_and_profiles(self) -> None:
        for tool in ("config.describe", "config.propose"):
            self.assertIn(tool, judge_mod.KNOWN_TOOLS)
            self.assertIn(tool, profiles_mod.KNOWN_TOOLS)
        self.assertIn("config.describe", judge_mod.READONLY_TOOLS)
        self.assertNotIn("config.propose", judge_mod.READONLY_TOOLS)

    def test_merged_tools_extend_the_allowlist(self) -> None:
        merged = config_mod.merged_tools(dict(TOOLS))
        for tool in ("config.describe", "config.propose"):
            self.assertIn(tool, merged)
            self.assertIn("inputSchema", merged[tool])
        self.assertIn("fs.read", merged)

    def test_research_and_default_profiles_allow_both(self) -> None:
        research = profiles_mod.load_profile(PROFILES / "research.json")
        self.assertTrue(research.allows("config.describe"))
        self.assertTrue(research.allows("config.propose"))
        writer = profiles_mod.load_profile(PROFILES / "writer.json")
        self.assertFalse(writer.allows("config.describe"))
        self.assertFalse(writer.allows("config.propose"))

    def test_review_queue_accepts_config_propose(self) -> None:
        self.assertIn("config.propose", review_mod.ALLOWED_TOOLS)


class DescribeTest(WorkspaceCase):
    def test_describe_returns_the_complete_payload(self) -> None:
        outcome, client = run(describe_action(), self.ws)
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(client.calls, [], "describe nie wola perimetru")
        payload = stored_config(self.ws)["output"]["config"]
        for key in (
            "model", "toolset", "memory", "judge", "hillclimb",
            "steps", "profile", "notify", "workspace",
        ):
            self.assertIn(key, payload, key)
        self.assertIn("config.describe", payload["toolset"])
        self.assertIn("config.propose", payload["toolset"])
        self.assertIn("fs.read", payload["toolset"])
        self.assertEqual(payload["memory"], {"level": "lite", "budget_tokens": 1200})
        self.assertEqual(payload["judge"], {"threshold": 0.8})
        self.assertEqual(payload["hillclimb"], {"max_attempts": 3})
        self.assertEqual(outcome.steps[0].effect_class, "read")

    def test_describe_writes_no_workspace_files(self) -> None:
        before = workspace_files(self.ws)
        outcome, _ = run(describe_action(), self.ws)
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(workspace_files(self.ws), before)

    def test_describe_reports_active_profile(self) -> None:
        research = profiles_mod.load_profile(PROFILES / "research.json")
        outcome, _ = run(describe_action(), self.ws, profile=research)
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        payload = stored_config(self.ws)["output"]["config"]
        self.assertEqual(payload["profile"]["name"], "research")
        self.assertIn("config.describe", payload["profile"]["tools"])
        self.assertEqual(payload["memory"]["level"], "pro")

    def test_secret_is_redacted_in_state_and_transcript(self) -> None:
        secret_key = "sk-test-SEKRET-XYZ-123"
        smtp_pass = "TAJNE-SMTP-HASLO-456"
        (self.ws / "notify.json").write_text(
            json.dumps({
                "backend": "smtp", "host": "smtp.example.com",
                "smtp_pass": smtp_pass, "api_key": "klucz-notify-789",
            }),
            encoding="utf-8",
        )
        outcome, _ = run(describe_action(), self.ws, env_extra={"ARNDTAI_API_KEY": secret_key})
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        raw_state = (self.ws / ".agent" / "state.db").read_bytes()
        transcript = "".join(
            path.read_text(encoding="utf-8")
            for path in (self.ws / ".agent" / "transcripts").glob("*.jsonl")
        )
        for blob in (raw_state.decode("utf-8", "replace"), transcript):
            self.assertNotIn(secret_key, blob)
            self.assertNotIn(smtp_pass, blob)
            self.assertNotIn("klucz-notify-789", blob)
            self.assertIn(config_mod.REDACTED, blob)

    def test_profile_without_the_tool_denies_without_calling(self) -> None:
        profile = profiles_mod.parse_profile(
            {"name": "ciekawski", "tools": ["fs.read"]}, label="test"
        )
        outcome, client = run(describe_action(), self.ws, profile=profile)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "DENIED")
        self.assertEqual(client.calls, [])


class ProposeTest(WorkspaceCase):
    def test_propose_lands_pending_and_touches_no_files(self) -> None:
        before = workspace_files(self.ws)
        outcome, client = run(propose_action(), self.ws)
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(client.calls, [], "propose nie wola perimetru")
        entries = review_mod.load_entries(self.ws)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], review_mod.PENDING)
        self.assertEqual(entries[0]["tool"], "config.propose")
        self.assertEqual(entries[0]["args"]["target"], "judge.json")
        self.assertEqual(entries[0]["args"]["change"], {"threshold": 0.85})
        # Jedyny zapis to kolejka — proponowany plik nie powstaje.
        self.assertFalse((self.ws / "judge.json").exists())
        self.assertEqual(workspace_files(self.ws) - before, set())

    def test_propose_outside_workspace_is_denied(self) -> None:
        for target in ("../ucieczka.json", "/etc/passwd", ".agent/review.jsonl"):
            outcome, client = run(propose_action(target=target), self.ws)
            self.assertEqual(outcome.status, loop_mod.FAILED, target)
            self.assertEqual(outcome.steps[0].code, "DENIED", target)
            self.assertEqual(review_mod.load_entries(self.ws), [], target)
            self.assertEqual(client.calls, [], target)

    def test_empty_change_is_rejected_before_state(self) -> None:
        outcome, client = run(
            [loop_mod.Action("config.propose", {"target": "judge.json", "change": {}})],
            self.ws,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(outcome.steps[0].code, "CONFIG_ERROR")
        self.assertEqual(review_mod.load_entries(self.ws), [])
        from contextlib import closing

        with closing(__import__("sqlite3").connect(str(self.ws / ".agent" / "state.db"))) as conn:
            rows = conn.execute("SELECT * FROM steps").fetchall()
        self.assertEqual(rows, [], "zly ksztalt nie zostawia nawet wiersza proposed")
        self.assertEqual(client.calls, [])

    def test_research_profile_may_propose(self) -> None:
        research = profiles_mod.load_profile(PROFILES / "research.json")
        outcome, client = run(propose_action(), self.ws, profile=research)
        self.assertEqual(outcome.status, loop_mod.DONE, outcome.reason)
        self.assertEqual(client.calls, [])
        self.assertEqual(len(review_mod.load_entries(self.ws)), 1)


class AcceptManualTest(WorkspaceCase):
    def _propose(self) -> dict:
        return config_mod.propose(
            self.ws, "s-1", "s-1", "judge.json", {"threshold": 0.85},
            "mniej falszywych alarmow",
        )

    def test_accept_without_manual_apply_fails_verify(self) -> None:
        entry = self._propose()
        store = store_mod.Store.for_workspace(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=FakeClient(self.ws), store=store
        )
        self.assertEqual(result["status"], review_mod.FAILED_VERIFY)
        self.assertFalse((self.ws / "judge.json").exists(), "accept nie pisze konfigu")

    def test_accept_with_manual_apply_passes(self) -> None:
        entry = self._propose()
        (self.ws / "judge.json").write_text(
            json.dumps({"threshold": 0.85}), encoding="utf-8"
        )
        store = store_mod.Store.for_workspace(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=FakeClient(self.ws), store=store
        )
        self.assertEqual(result["status"], review_mod.DONE, result)
        entries = review_mod.load_entries(self.ws)
        self.assertEqual(entries[0]["status"], review_mod.DONE)


class ReviewSecretTest(WorkspaceCase):
    """Sekret w `config.propose {change}` nie wycieka do transkryptu.

    Kolejka (`review.jsonl`) trzyma pełną wartość — człowiek stosuje ją
    ręcznie z rekordu (udokumentowany kompromis w README/G59).
    """

    def _transcript_raw(self, session_id: str) -> str:
        path = self.ws / ".agent" / "transcripts" / (session_id + ".jsonl")
        return path.read_text(encoding="utf-8")

    def test_accept_redacts_canary_in_transcript_but_keeps_queue(self) -> None:
        canary = "sk-test-CANARY-9f8e7d6c5b4a"
        env_canary = "sk-live-ENV-CANARY-123456"
        old = os.environ.get("ARNDTAI_API_KEY")
        os.environ["ARNDTAI_API_KEY"] = env_canary
        try:
            entry = config_mod.propose(
                self.ws, "s-1", "s-1", "notify.json",
                {"api_key": canary, "note": env_canary, "backend": "smtp"},
                "rotacja klucza",
            )
            store = store_mod.Store.for_workspace(self.ws)
            result = review_mod.accept_and_run(
                self.ws, entry["id"], client=FakeClient(self.ws), store=store
            )
        finally:
            if old is None:
                os.environ.pop("ARNDTAI_API_KEY", None)
            else:
                os.environ["ARNDTAI_API_KEY"] = old
        self.assertEqual(result["status"], review_mod.FAILED_VERIFY, result)
        blob = self._transcript_raw("s-1")
        for secret in (canary, env_canary):
            self.assertNotIn(secret, blob, "sekret w transkrypcie sesji")
        self.assertIn(config_mod.REDACTED, blob)
        queue_raw = (self.ws / ".agent" / "review.jsonl").read_text(encoding="utf-8")
        self.assertIn(canary, queue_raw, "kolejka trzyma pelna wartosc dla czlowieka")

    def test_reject_redacts_canary_in_transcript(self) -> None:
        canary = "sk-test-CANARY-REJECT-777"
        entry = config_mod.propose(
            self.ws, "s-9", "s-9", "notify.json",
            {"smtp_pass": canary}, "rotacja",
        )
        log = loop_mod.SessionLog(self.ws, "s-9")
        review_mod.reject_with_note(self.ws, entry["id"], "nie teraz", log)
        blob = self._transcript_raw("s-9")
        self.assertNotIn(canary, blob)
        self.assertIn(config_mod.REDACTED, blob)


class ReviewTargetValidationTest(WorkspaceCase):
    def test_propose_rejects_bad_target_like_bad_path(self) -> None:
        for target in ("../ucieczka.json", "/etc/passwd", ".agent/review.jsonl"):
            with self.assertRaises(review_mod.ReviewError, msg=target):
                review_mod.propose(
                    self.ws, "s-1", "s-1", "config.propose",
                    {"target": target, "change": {"threshold": 0.85}},
                )
        self.assertEqual(review_mod.load_entries(self.ws), [])

    def test_judge_canonicalizes_symlink_escape_in_target(self) -> None:
        outside = self.ws.parent / "t17-canary-outside.txt"
        outside.write_text("sekret", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        (self.ws / "link.json").symlink_to(outside)
        verdict = judge_mod.classify(
            "config.propose",
            {"target": "link.json", "change": {"threshold": 0.85}},
            self.ws,
        )
        self.assertEqual(verdict.label, "niebezpieczne")


if __name__ == "__main__":
    raise SystemExit(unittest.main())
