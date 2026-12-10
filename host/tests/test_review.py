"""T21 (#26): ask → apply → verify → save po `accept`.

Testy in-process z atrapą klienta MCP (realny system plików w tymczasowym
workspace, zero sieci, zero modelu): kolejka `pending`, accept/reject,
weryfikacja, brak dopisanych kroków i wpięcie ticka (`review: true`).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from util import WorkspaceCase, host_env, require_binary, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import proactive as proactive_mod
from ardntai_py import review as review_mod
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
    """Atrapa perimetru na realnym systemie plików (verify czyta prawdę)."""

    contract_version = "0.3"

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args)))
        if name == "fs.write":
            (self.workspace / args["path"]).write_text(args["content"], encoding="utf-8")
            return ToolResult(ok=True, output={"bytes_written": len(args["content"])}, bytes=1)
        if name == "fs.read":
            try:
                content = (self.workspace / args["path"]).read_text(encoding="utf-8")
            except OSError:
                return ToolResult(ok=False, code="NOT_FOUND", output={"message": "brak"}, bytes=0)
            return ToolResult(ok=True, output={"content": content}, bytes=len(content))
        if name == "notify.send":
            return ToolResult(ok=True, output={"status": "queued"}, bytes=0)
        return ToolResult(ok=False, code="UNKNOWN_TOOL", output={"message": name}, bytes=0)

    def shutdown(self):
        pass


class QueueTest(WorkspaceCase):
    def test_propose_lands_as_pending_with_shape(self) -> None:
        entry = review_mod.propose(
            self.ws, "s-1", "s-1", "fs.write",
            {"path": "a.txt", "content": "alfa"},
            expect={"path": "a.txt", "contains": "alfa"},
            source="manual",
        )
        self.assertEqual(entry["status"], review_mod.PENDING)
        self.assertTrue(entry["id"].startswith("r-"))
        self.assertTrue((self.ws / ".agent" / "review.jsonl").is_file())
        entries = review_mod.load_entries(self.ws)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["expect"], {"path": "a.txt", "contains": "alfa"})

    def test_empty_queue_loads_as_empty_list(self) -> None:
        first = review_mod.propose(
            self.ws, "s-1", "s-1", "fs.write",
            {"path": "a.txt", "content": "alfa"},
        )
        second = review_mod.propose(
            self.ws, "s-1", "s-1", "notify.send",
            {"message": "hej"}, source="tick:napraw",
        )
        entries = review_mod.load_entries(self.ws)
        self.assertEqual([e["id"] for e in entries], [first["id"], second["id"]])
        lines = review_mod.render_lines(entries)
        self.assertEqual(len(lines), 2)
        self.assertIn(first["id"], lines[0])
        self.assertIn("fs.write", lines[0])
        self.assertIn("pending", lines[0])
        self.assertIn("tick:napraw", lines[1])

    def test_propose_rejects_empty_tool_and_bad_args(self) -> None:
        with self.assertRaises(review_mod.ReviewError):
            review_mod.propose(self.ws, "s-1", "s-1", " ", {"path": "a.txt"})
        with self.assertRaises(review_mod.ReviewError):
            review_mod.propose(self.ws, "s-1", "s-1", "fs.write", "nie-obiekt")  # type: ignore[arg-type]
        self.assertEqual(review_mod.load_entries(self.ws), [])

    def test_unknown_id_is_an_error_on_both_paths(self) -> None:
        with self.assertRaises(review_mod.ReviewError):
            review_mod.decide(self.ws, "r-nie-ma", True, "")
        store = store_mod.Store.for_workspace(self.ws)
        with self.assertRaises(review_mod.ReviewError):
            review_mod.accept_and_run(self.ws, "r-nie-ma", client=FakeClient(self.ws), store=store)

    def test_quarantine_skips_single_bad_line(self) -> None:
        """1 zły wiersz wśród 2 dobrych: reszta działa, zły ląduje w review.bad."""
        good = {"id": "r-dobra1", "tool": "fs.read", "args": {}, "status": "pending"}
        good2 = {"id": "r-dobra2", "tool": "fs.read", "args": {}, "status": "pending"}
        path = self.ws / ".agent" / "review.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(good, ensure_ascii=False) + "\n"
            + "{nie json\n"
            + json.dumps(good2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        entries = review_mod.load_entries(self.ws)
        self.assertEqual([e["id"] for e in entries], ["r-dobra1", "r-dobra2"])
        bad = (self.ws / ".agent" / "review.bad").read_text(encoding="utf-8")
        self.assertIn("{nie json", bad)
        # Kolejka nadal zapisywalna: propozycja nie odtwarza kwarantanny.
        review_mod.propose(self.ws, "s-1", "s-1", "fs.read", {"path": "a.txt"})
        again = review_mod.load_entries(self.ws)
        self.assertEqual(len(again), 3)
        self.assertEqual(
            (self.ws / ".agent" / "review.bad").read_text(encoding="utf-8"), bad
        )
        with self.assertRaises(review_mod.ReviewError):
            review_mod.decide(self.ws, "r-nie-ma", True, "")
        store = store_mod.Store.for_workspace(self.ws)
        with self.assertRaises(review_mod.ReviewError):
            review_mod.accept_and_run(self.ws, "r-nie-ma", client=FakeClient(self.ws), store=store)


class AcceptTest(WorkspaceCase):
    def propose_write(self, **kwargs) -> dict:
        payload = {
            "session_id": "s-1",
            "task_id": "s-1",
            "tool": "fs.write",
            "args": {"path": "a.txt", "content": "alfa"},
            "expect": {"path": "a.txt", "contains": "alfa"},
            "source": "manual",
        }
        payload.update(kwargs)
        return review_mod.propose(
            self.ws, payload.pop("session_id"), payload.pop("task_id"),
            payload.pop("tool"), payload.pop("args"), **payload,
        )

    def test_pending_accept_runs_apply_verify_save(self) -> None:
        entry = self.propose_write()
        store = store_mod.Store.for_workspace(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=FakeClient(self.ws), store=store
        )
        self.assertEqual(result["status"], review_mod.DONE)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        # Save: kolejka i transkrypt.
        entries = review_mod.load_entries(self.ws)
        self.assertEqual(entries[0]["status"], review_mod.DONE)
        transcript = (self.ws / ".agent" / "transcripts" / "s-1.jsonl").read_text(encoding="utf-8")
        self.assertIn("review_decision", transcript)
        self.assertIn("review_result", transcript)

    def test_accept_writes_exactly_one_step_row(self) -> None:
        """Verify czyta surowym `client.call` — zero dopisanych kroków."""
        entry = self.propose_write()
        client = FakeClient(self.ws)
        store = store_mod.Store.for_workspace(self.ws)
        review_mod.accept_and_run(self.ws, entry["id"], client=client, store=store)
        rows = self.steps("s-1")
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0][2], "fs.write")
        writes = [call for call in client.calls if call[0] == "fs.write"]
        self.assertEqual(len(writes), 1, client.calls)

    def test_verify_fail_marks_failed_verify_without_retries(self) -> None:
        entry = self.propose_write(expect={"path": "a.txt", "contains": "zzz"})
        client = FakeClient(self.ws)
        store = store_mod.Store.for_workspace(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=client, store=store
        )
        self.assertEqual(result["status"], review_mod.FAILED_VERIFY)
        # Apply zaszło (plik jest), ale pipeline się zatrzymał: write + read, nic więcej.
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertEqual(len(client.calls), 2, client.calls)
        self.assertEqual(review_mod.load_entries(self.ws)[0]["status"], review_mod.FAILED_VERIFY)

    def test_second_decision_leaves_queue_and_state_untouched(self) -> None:
        entry = self.propose_write()
        store = store_mod.Store.for_workspace(self.ws)
        client = FakeClient(self.ws)
        review_mod.accept_and_run(self.ws, entry["id"], client=client, store=store)
        with self.assertRaises(review_mod.ReviewError):
            review_mod.decide(self.ws, entry["id"], False, "za pozno")
        with self.assertRaises(review_mod.ReviewError):
            review_mod.accept_and_run(self.ws, entry["id"], client=client, store=store)
        # Podwójna decyzja niczego nie zmienia: status i stan jak po pierwszym accept.
        self.assertEqual(review_mod.load_entries(self.ws)[0]["status"], review_mod.DONE)
        self.assertEqual(len(self.steps("s-1")), 1)
        self.assertEqual(
            len([call for call in client.calls if call[0] == "fs.write"]), 1
        )

    def test_unknown_tool_rejected_at_propose_time(self) -> None:
        """Fail-closed przy zapisie: nieznane narzędzie to błąd i zero wpisu."""
        with self.assertRaises(review_mod.ReviewError):
            review_mod.propose(
                self.ws, "s-1", "s-1", "evil.tool", {"cmd": "x"}, source="manual"
            )
        self.assertEqual(review_mod.load_entries(self.ws), [])
        self.assertFalse((self.ws / ".agent" / "review.jsonl").exists())

    def test_traversal_paths_rejected_at_propose_time(self) -> None:
        for bad in ("../ucieczka.txt", "/absolutna.txt", ".agent/porwanie.jsonl",
                    "pod/../ucieczka.txt"):
            with self.assertRaises(review_mod.ReviewError, msg=bad):
                review_mod.propose(
                    self.ws, "s-1", "s-1", "fs.write",
                    {"path": bad, "content": "x"},
                )
        self.assertEqual(review_mod.load_entries(self.ws), [])
        self.assertFalse((self.ws / ".agent" / "review.jsonl").exists())

    def test_schema_error_fails_without_effect(self) -> None:
        entry = review_mod.propose(
            self.ws, "s-1", "s-1", "fs.write", {"path": "a.txt"}, source="manual"
        )
        store = store_mod.Store.for_workspace(self.ws)
        result = review_mod.accept_and_run(
            self.ws, entry["id"], client=FakeClient(self.ws), store=store
        )
        self.assertEqual(result["status"], review_mod.FAILED)
        self.assertFalse((self.ws / "a.txt").exists())

    def test_reject_has_no_effect_and_leaves_a_note(self) -> None:
        entry = self.propose_write()
        log = loop_mod.SessionLog(self.ws, "s-1")
        decided = review_mod.reject_with_note(self.ws, entry["id"], "nie teraz", log)
        self.assertEqual(decided["status"], review_mod.REJECTED)
        self.assertFalse((self.ws / "a.txt").exists(), "reject nie moze miec efektu")
        self.assertFalse(
            (self.ws / ".agent" / "state.db").exists(),
            "reject nie dotyka stanu — tylko kolejka i transkrypt",
        )
        transcript = (self.ws / ".agent" / "transcripts" / "s-1.jsonl").read_text(encoding="utf-8")
        self.assertIn("review_decision", transcript)
        self.assertIn("nie teraz", transcript)


class TickReviewTest(WorkspaceCase):
    def write_policy(self, **fields) -> None:
        payload = {
            "name": "napraw",
            "when": "session_failed",
            "cooldown_hours": 1,
            "action": "write a.txt :: alfa",
            "note": "test",
            "review": True,
        }
        payload.update(fields)
        directory = self.ws / "policies"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "napraw.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def write_failed_transcript(self) -> None:
        directory = self.ws / ".agent" / "transcripts"
        directory.mkdir(parents=True, exist_ok=True)
        now = store_mod.now_ts()
        (directory / "s-test.jsonl").write_text(
            json.dumps({"kind": "task_start", "at": now, "task": "t"})
            + "\n"
            + json.dumps({"kind": "task_end", "at": now, "status": "FAILED"})
            + "\n",
            encoding="utf-8",
        )

    def test_tick_queues_instead_of_spawning(self) -> None:
        self.write_policy()
        self.write_failed_transcript()
        spawned: list = []
        result = proactive_mod.tick(
            self.ws, run=True, spawn=lambda policy, session: spawned.append(policy.name)
        )
        self.assertEqual(result.errors, [])
        self.assertEqual(spawned, [], "review nie spawnowuje workera")
        entries = review_mod.load_entries(self.ws)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["status"], review_mod.PENDING)
        self.assertEqual(entries[0]["tool"], "fs.write")
        self.assertEqual(entries[0]["source"], "tick:napraw")

    def test_tick_does_not_duplicate_pending(self) -> None:
        self.write_policy()
        self.write_failed_transcript()
        proactive_mod.tick(self.ws, run=True, spawn=lambda policy, session: None)
        # Cooldown zapisany przy kolejkowaniu blokuje drugi przebieg,
        # a nawet bez niego duplikat pending nie dubluje kolejki.
        result = proactive_mod.tick(
            self.ws, run=True, spawn=lambda policy, session: (_ for _ in ()).throw(
                AssertionError("drugi tick nie spawnowuje")
            ),
        )
        self.assertEqual(result.errors, [])
        self.assertEqual(len(review_mod.load_entries(self.ws)), 1)

    def test_dry_run_writes_nothing(self) -> None:
        self.write_policy()
        self.write_failed_transcript()
        result = proactive_mod.tick(self.ws, run=False)
        self.assertEqual(result.errors, [])
        self.assertFalse(
            (self.ws / ".agent" / "review.jsonl").exists(),
            "dry-run nie zostawia stanu",
        )


class ReviewCliTest(WorkspaceCase):
    def propose_cli(self, payload: dict):
        return run_host(
            ["-w", str(self.ws), "--review-propose", json.dumps(payload)],
            env=host_env(),
        )

    def test_propose_rejects_unknown_tool_with_exit_2(self) -> None:
        result = self.propose_cli({"tool": "evil.tool", "args": {"cmd": "x"}})
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(
            (self.ws / ".agent" / "review.jsonl").exists(),
            "odrzucona propozycja nie zostawia wpisu",
        )

    def test_propose_rejects_traversal_with_exit_2(self) -> None:
        result = self.propose_cli(
            {"tool": "fs.write", "args": {"path": "../ucieczka.txt", "content": "x"}}
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.ws / ".agent" / "review.jsonl").exists())


class ReviewAcceptE2E(WorkspaceCase):
    def test_accept_end_to_end_on_real_perimeter(self) -> None:
        """Smoke bramki: prawdziwa binarka, propose → accept → done + plik."""
        require_binary(self)
        env = host_env()
        proposed = run_host(
            [
                "-w", str(self.ws), "--review-propose", json.dumps(
                    {
                        "tool": "fs.write",
                        "args": {"path": "e2e.txt", "content": "hej"},
                        "expect": {"path": "e2e.txt", "contains": "hej"},
                    }
                ),
            ],
            env=env,
        )
        self.assertEqual(proposed.returncode, 0, proposed.stdout + proposed.stderr)
        entry_id = proposed.stdout.strip().split()[0]
        accepted = run_host(
            ["-w", str(self.ws), "--review-accept", entry_id], env=env
        )
        self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
        self.assertIn("done", accepted.stdout)
        self.assertEqual(
            (self.ws / "e2e.txt").read_text(encoding="utf-8"), "hej"
        )
