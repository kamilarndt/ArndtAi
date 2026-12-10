"""T12: trwały transkrypt ma te same etapy co strumień `--json-events` (v3).

Transkrypt to zapis, nie drugi strumień: te same `kind`, ta sama kolejność
i ta sama redakcja. Testy sprawdzają plik, nie tylko stdout, i wymagają
konkretnych etapów bramek — sam `assertIn` byłby tautologią.
"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ardntai_py import loop as loop_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py import store as store_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult
from util import (
    REPO,
    WorkspaceCase,
    cleanup,
    host_env,
    require_binary,
    run_host,
    workspace,
)

KEY = "sk-t12-must-never-appear-1234567890"

TOOLS = {
    "fs.read": {
        "description": "odczyt pliku",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    "fs.write": {
        "description": "zapis pliku",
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
        "description": "dopisanie do pliku",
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


class FakeClient:
    """Atrapa perimetru: efekt zapisuje lokalnie, `result` wymusza błąd."""

    contract_version = "0.3"

    def __init__(self, ws: Path, result: ToolResult | None = None) -> None:
        self.ws = Path(ws)
        self.result = result
        self.calls: list[tuple] = []

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if self.result is not None:
            return self.result
        if name == "fs.read":
            return ToolResult(ok=True, output={"content": "x", "size": 1}, bytes=1)
        (self.ws / args["path"]).write_text(args["content"], encoding="utf-8")
        return ToolResult(
            ok=True,
            output={},
            bytes=len(args["content"].encode("utf-8")),
        )

    def shutdown(self) -> None:
        pass


def _run(ws: Path, plan, *, profile=None, client=None, events=None, session_id=None):
    stream = events if events is not None else EventStream(None)
    outcome = loop_mod.run_task(
        "zadanie T12",
        ws,
        client=client or FakeClient(ws),
        plan=plan,
        profile=profile,
        session_id=session_id,
        out=lambda _line: None,
        events=stream,
    )
    path = Path(ws) / ".agent" / "transcripts" / (outcome.session_id + ".jsonl")
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return outcome, entries


class TranscriptKindOrderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = workspace("ardntai-t12-")
        self.addCleanup(cleanup, self.ws)

    def test_tool_step_records_all_nine_gates_and_store(self) -> None:
        lines: list[str] = []
        outcome, entries = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            events=EventStream(lines.append),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        kinds = [entry["kind"] for entry in entries]
        # Dokładna sekwencja, nie zbiór: kolejność etapów jest częścią umowy.
        self.assertEqual(
            kinds,
            [
                "task_start",
                "store",
                "gate",
                "gate",
                "thought",
                "gate",
                "gate",
                "gate",
                "gate",
                "gate",
                "tool_call",
                "gate",
                "tool_result",
                "gate",
                "task_end",
            ],
        )
        gates = [entry["stage"] for entry in entries if entry["kind"] == "gate"]
        self.assertEqual(
            gates,
            [
                "RECEIVED",
                "PLANNING",
                "STEP_PROPOSED",
                "SCOPE_CHECK",
                "POLICY_CHECK",
                "JUDGE",
                "EXECUTING",
                "OBSERVE",
                "STOP_CHECK",
            ],
        )
        store = entries[1]
        self.assertTrue(str(store["path"]).endswith("state.db"))
        self.assertEqual(store["journal_mode"], "wal")
        self.assertEqual(store["busy_timeout"], 5000)
        # Jeden krok = jeden `tool_call`/`tool_result`; brak `task`/`summary`
        # (transkrypt ma własne `task_start`/`task_end`).
        self.assertNotIn("task", kinds)
        self.assertNotIn("summary", kinds)
        self.assertEqual(kinds.count("tool_call"), 1)
        self.assertEqual(kinds.count("tool_result"), 1)
        # Strumień nadal ma kontraktowe `store` na początku i nie dubluje
        # eventów tylko dlatego, że transkrypt je zapisuje.
        stream = [json.loads(line) for line in lines]
        self.assertEqual(stream[0]["kind"], "store")
        self.assertEqual([e["kind"] for e in stream].count("tool_call"), 1)

    def test_explicit_session_has_task_start_then_exactly_one_store(self) -> None:
        outcome, entries = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            session_id="s-explicit",
        )
        self.assertEqual(outcome.session_id, "s-explicit")
        kinds = [entry["kind"] for entry in entries]
        self.assertEqual(kinds[0], "task_start")
        self.assertEqual(kinds[1], "store", "drugi wpis to jedyny store")
        self.assertEqual(kinds.count("store"), 1, "store dokladnie raz")

    def test_second_task_does_not_write_to_the_first_transcript(self) -> None:
        stream = EventStream(None)  # bez --json-events: transkrypt i tak dziala
        first_outcome, first_entries = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "alfa"})],
            events=stream,
        )
        first_path = (
            self.ws / ".agent" / "transcripts" / (first_outcome.session_id + ".jsonl")
        )
        snapshot = first_path.read_text(encoding="utf-8")
        second_outcome, _ = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "b.txt", "content": "beta"})],
            events=stream,
        )
        self.assertNotEqual(first_outcome.session_id, second_outcome.session_id)
        self.assertEqual(
            first_path.read_text(encoding="utf-8"),
            snapshot,
            "drugie zadanie nie moze dopisac do transkryptu pierwszego",
        )
        self.assertEqual(
            [entry["kind"] for entry in first_entries].count("task_start"),
            1,
        )

    def test_profile_denial_reaches_the_transcript(self) -> None:
        profile = profiles_mod.load_profile(REPO / "profiles" / "research.json")
        client = FakeClient(self.ws)
        outcome, entries = _run(
            self.ws,
            [loop_mod.Action("fs.write", {"path": "a.txt", "content": "x"})],
            profile=profile,
            client=client,
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [], "odmowa profilu nie moze wolac narzedzia")
        denied = [entry for entry in entries if entry["kind"] == "denied"]
        self.assertEqual(len(denied), 1, "denied dokladnie raz, bez duplikatu")
        self.assertEqual(denied[0]["step"], 1)
        self.assertEqual(denied[0]["tool"], "fs.write")
        self.assertEqual(denied[0]["reason"], "PROFILE")
        self.assertNotIn("tool_call", [entry["kind"] for entry in entries])

    def test_transport_unknown_reaches_the_transcript_once(self) -> None:
        client = FakeClient(
            self.ws,
            result=ToolResult.error("TRANSPORT", "stdin zamkniete", transport=True),
        )
        outcome, entries = _run(
            self.ws,
            [loop_mod.Action("fs.append", {"path": "a.txt", "content": "x"})],
            client=client,
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        unknown = [entry for entry in entries if entry["kind"] == "tool_result_unknown"]
        self.assertEqual(len(unknown), 1)
        payload = unknown[0]
        self.assertEqual(payload["step"], 1)
        self.assertEqual(payload["tool"], "fs.append")
        self.assertEqual(payload["effect_class"], "non_idempotent")
        self.assertEqual(payload["reason"], "effect_may_have_happened")
        self.assertIn("nie powtarzaj", payload["message"])


class RecoveryTranscriptTest(unittest.TestCase):
    """Recovery i `--resume` też zostawiają ślad w transkrypcie (T12)."""

    def setUp(self) -> None:
        self.ws = workspace("ardntai-t12-recovery-")
        self.addCleanup(cleanup, self.ws)

    def _seed_crash(self, session: str = "s-crash") -> store_mod.Store:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session(session, "przerwane zadanie")
        store.create_task(session, session, "przerwane zadanie", "running")
        store.proposed(
            session, 1, "fs.append", '{"path": "a.txt", "content": "x"}'
        )
        (self.ws / ".agent" / "resume").write_text(session + "\n", encoding="utf-8")
        return store

    def _transcript(self, session: str = "s-crash") -> Path:
        return self.ws / ".agent" / "transcripts" / (session + ".jsonl")

    def _seed_transcript(self) -> Path:
        path = self._transcript()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"kind": "task_start", "at": 1, "task": "stara tura"}) + "\n",
            encoding="utf-8",
        )
        return path

    def _resume(self, store, events):
        return loop_mod.run_task(
            "wznow",
            self.ws,
            client=FakeClient(self.ws),
            resume=True,
            store=store,
            out=lambda _line: None,
            events=events,
        )

    def _entries(self, path: Path) -> list[dict]:
        return [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]

    def test_recovery_store_error_lands_in_the_pointer_transcript(self) -> None:
        store = self._seed_crash()
        path = self._seed_transcript()

        def boom(*_args, **_kwargs):
            raise store_mod.StoreError("dysk pelny")

        store.mark_abandoned = boom
        outcome = self._resume(store, EventStream(None))
        self.assertEqual(outcome.status, loop_mod.FAILED)

        entries = self._entries(path)
        errors = [entry for entry in entries if entry["kind"] == "store_error"]
        self.assertEqual(len(errors), 1, "recovery: jeden store_error, bez duplikatu")
        self.assertEqual(errors[0]["stage"], "recover")
        self.assertIn("dysk pelny", errors[0]["message"])
        kinds = [entry["kind"] for entry in entries]
        self.assertLess(
            kinds.index("store_error"),
            kinds.index("task_end"),
            "store_error z recovery musi byc przed task_end",
        )
        self.assertEqual(kinds[-2:], ["gate", "task_end"])
        self.assertEqual(entries[-2]["stage"], "STOP_CHECK")

    def test_resume_appends_task_end_to_the_existing_transcript(self) -> None:
        store = self._seed_crash()
        path = self._seed_transcript()
        outcome = self._resume(store, EventStream(None))
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        entries = self._entries(path)
        self.assertEqual(entries[-2]["kind"], "gate")
        self.assertEqual(entries[-2]["stage"], "STOP_CHECK")
        self.assertEqual(entries[-2]["detail"], loop_mod.UNKNOWN)
        self.assertEqual(entries[-1]["kind"], "task_end")
        self.assertEqual(entries[-1]["status"], loop_mod.UNKNOWN)
        self.assertIn("unknown", entries[-1]["reason"].lower())

    def test_resume_without_transcript_creates_no_file(self) -> None:
        store = self._seed_crash()
        lines: list[str] = []
        outcome = self._resume(store, EventStream(lines.append))
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertFalse(
            self._transcript().exists(),
            "brak transkryptu to jawny wyjatek: --resume nie tworzy pliku",
        )
        stream = [json.loads(line)["kind"] for line in lines]
        self.assertEqual(stream, ["store", "task", "gate"])
        self.assertEqual(json.loads(lines[-1])["data"]["stage"], "STOP_CHECK")


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - nazwa wymagana przez http.server
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        status, payload = (
            self.server.replies.pop(0)
            if self.server.replies
            else self.server.reply
        )
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def _tool_call(name: str, args: dict) -> dict:
    return {
        "id": "cmpl-1",
        "model": "m-test",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "mysl " + KEY,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(args),
                            },
                        }
                    ],
                },
            }
        ],
    }


def _finish(text: str) -> dict:
    return {
        "id": "cmpl-2",
        "model": "m-test",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": text},
            }
        ],
    }


class ProviderTranscriptTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.reply = (500, {"error": {"message": "boom"}})
        self.server.replies = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.base = "http://127.0.0.1:{}/v1".format(self.server.server_address[1])

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def env(self) -> dict:
        return host_env(
            ARNDTAI_API_KEY=KEY,
            ARNDTAI_BASE_URL=self.base,
            ARNDTAI_MODEL="m-test",
        )

    def entries(self) -> list[dict]:
        files = list((self.ws / ".agent" / "transcripts").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        return [
            json.loads(line)
            for line in files[0].read_text(encoding="utf-8").splitlines()
        ]

    def test_401_writes_exactly_one_error_to_the_transcript(self) -> None:
        require_binary(self)
        self.server.reply = (401, {"error": {"message": "bad key"}})
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--provider",
                "openai",
                "--json-events",
                "write a.txt :: alfa",
            ],
            env=self.env(),
            timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        events = [
            json.loads(line) for line in result.stdout.splitlines() if line.strip()
        ]
        self.assertEqual(
            [event["kind"] for event in events].count("error"),
            1,
            "strumien: 401 to jeden error",
        )
        entries = self.entries()
        errors = [entry for entry in entries if entry["kind"] == "error"]
        self.assertEqual(len(errors), 1, "transkrypt: tez dokladnie jeden error")
        self.assertIn("401", errors[0]["message"])
        kinds = [entry["kind"] for entry in entries]
        self.assertEqual(kinds[-3:], ["error", "gate", "task_end"])
        self.assertEqual(entries[-2]["stage"], "STOP_CHECK")
        self.assertEqual(
            entries[-2]["detail"], loop_mod.FAILED, "401 konczy sie FAILED"
        )
        self.assertEqual(entries[-1]["status"], loop_mod.FAILED)

    def test_key_is_redacted_in_args_thought_and_reason(self) -> None:
        require_binary(self)
        self.server.replies = [
            (200, _tool_call("fs.write", {"path": "a.txt", "content": KEY})),
            (200, _finish("gotowe " + KEY)),
        ]
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--provider",
                "openai",
                "--json-events",
                "write a.txt :: alfa",
            ],
            env=self.env(),
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        entries = self.entries()
        text = "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries)
        self.assertNotIn(KEY, text, "klucz nie moze trafic do transkryptu")
        self.assertIn("[REDACTED]", text, "redakcja musi byc widoczna")
        call = [entry for entry in entries if entry["kind"] == "tool_call"][0]
        self.assertEqual(call["args"]["content"], "[REDACTED]", "kanal: argument")
        decision = [
            entry for entry in entries if entry["kind"] == "provider_decision"
        ][0]
        self.assertIn("[REDACTED]", decision["thought"], "kanal: thought")
        end = entries[-1]
        self.assertEqual(end["kind"], "task_end")
        self.assertIn("[REDACTED]", end["reason"], "kanal: summary.reason")

    def test_bad_workspace_emits_one_error_and_no_transcript(self) -> None:
        require_binary(self)
        missing = self.ws / "nie-ma"
        result = run_host(
            ["-w", str(missing), "--json-events", "write a.txt :: x"],
            timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        events = [
            json.loads(line) for line in result.stdout.splitlines() if line.strip()
        ]
        self.assertEqual([event["kind"] for event in events], ["error", "summary"])
        self.assertFalse(
            (missing / ".agent").exists(),
            "brak workspace = brak transkryptu, ale strumien mowi prawde",
        )


if __name__ == "__main__":
    unittest.main()
