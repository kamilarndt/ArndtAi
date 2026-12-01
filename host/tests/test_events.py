"""T8a: strumień eventów (`--json-events`) i zadania ze stdin.

Testy nie mogą wisieć: każde wejście/wyjście procesu ma deadline, a czytanie
stdout idzie przez wątek + `queue.get(timeout=…)`.
"""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ardntai_py import loop as loop_mod
from ardntai_py import store as store_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult
from util import (
    RUN,
    WorkspaceCase,
    cleanup,
    host_env,
    require_binary,
    run_host,
    workspace,
)

KEY = "sk-t8a-must-never-appear-1234567890"

TOOLS = {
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


def events_of(stdout: str) -> list[dict]:
    parsed = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        parsed.append(json.loads(line))
    return parsed


def kinds(events: list[dict]) -> list[str]:
    return [event["kind"] for event in events]


def run_host_with_input(args: list[str], text: str, env: dict | None = None, timeout: int = 60):
    return subprocess.run(
        [sys.executable, str(RUN)] + args,
        input=text,
        capture_output=True,
        text=True,
        env=env or host_env(),
        timeout=timeout,
    )


class EventStreamTest(unittest.TestCase):
    def test_contract_shape_and_redaction_everywhere(self) -> None:
        lines: list[str] = []
        stream = EventStream(lines.append, secret=KEY)
        stream.start_task()
        stream.emit("gate", stage="RECEIVED", detail="s-1")
        stream.emit("thought", step=1, thought="mysl " + KEY)
        stream.emit(
            "tool_call",
            step=1,
            tool="fs.write",
            args={"content": KEY},
            effect_class="idempotent",
        )
        stream.emit(
            "tool_result",
            step=1,
            tool="fs.write",
            ok=True,
            output={"content": KEY},
        )
        stream.emit("summary", status="DONE", reason="powod " + KEY)
        self.assertEqual(len(lines), 5)
        for line in lines:
            event = json.loads(line)
            self.assertEqual(list(event), ["at", "kind", "data"])
            self.assertIsInstance(event["at"], int)
            self.assertNotIn(KEY, line, "klucz nie moze przejsc redakcji")
        first = json.loads(lines[0])
        self.assertEqual(first["kind"], "gate")
        self.assertEqual(first["data"]["stage"], "RECEIVED")

    def test_summary_counts_tool_call_events_not_steps(self) -> None:
        lines: list[str] = []
        stream = EventStream(lines.append)
        stream.start_task()
        stream.emit("tool_call", step=1, tool="fs.read", args={})
        stream.emit("tool_call", step=2, tool="fs.read", args={})
        stream.emit("denied", step=3, tool="nope", reason="ALLOWLIST", drift=False)
        outcome = loop_mod.Outcome(
            task="t",
            status="DONE",
            reason="r",
            session_id="s",
            task_id="t",
            steps=[],
        )
        stream.summary(outcome)
        data = json.loads(lines[-1])["data"]
        self.assertEqual(data["tool_calls"], 2, "liczy realne tool_call, nie steps")
        self.assertEqual(data["denied"], 1)
        self.assertEqual(data["steps"], 0)
        # Nowe zadanie zeruje liczniki.
        stream.start_task()
        stream.emit("tool_call", step=1, tool="fs.read", args={})
        stream.summary(outcome)
        self.assertEqual(json.loads(lines[-1])["data"]["tool_calls"], 1)


class _UnknownClient:
    """Transport nie wie, czy efekt zaszedł — kontrakt: `tool_result_unknown`."""

    contract_version = "0.3"

    def call(self, tool, args, **kwargs):
        return ToolResult.error("TRANSPORT", "stdin zamkniete", transport=True)


class UnknownEventTest(unittest.TestCase):
    def test_append_transport_error_emits_tool_result_unknown(self) -> None:
        ws = workspace("ardntai-t8a-unknown-")
        self.addCleanup(cleanup, ws)
        store = store_mod.Store.for_workspace(ws)
        store.init()
        store.create_session("s-1", "dopisz")
        store.create_task("s-1", "s-1", "dopisz", "running")
        lines: list[str] = []
        runner = loop_mod.StepRunner(
            _UnknownClient(),
            store,
            "s-1",
            "s-1",
            loop_mod.SessionLog(ws, "s-1"),
            lambda _line: None,
            None,
            TOOLS,
            events=EventStream(lines.append),
        )
        attempt = runner.attempt(1, "fs.append", {"path": "a.txt", "content": "x"})
        self.assertEqual(attempt.status, loop_mod.UNKNOWN)
        payloads = [json.loads(line) for line in lines]
        unknown = [e for e in payloads if e["kind"] == "tool_result_unknown"]
        self.assertEqual(len(unknown), 1)
        data = unknown[0]["data"]
        self.assertEqual(data["step"], 1)
        self.assertEqual(data["tool"], "fs.append")
        self.assertEqual(data["effect_class"], "non_idempotent")
        self.assertEqual(data["reason"], "effect_may_have_happened")
        self.assertIn("nie powtarzaj", data["message"])


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - nazwa wymagana przez http.server
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        # T8c: historia wznowienia sprawdzana jest po `messages` żądania.
        self.server.requests.append(json.loads(raw.decode("utf-8")) if raw else {})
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


class ProviderCase(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.reply = (500, {"error": {"message": "boom"}})
        self.server.replies = []
        self.server.requests = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.base = "http://127.0.0.1:{}/v1".format(self.server.server_address[1])

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def env(self) -> dict:
        return host_env(
            ARNDTAI_API_KEY=KEY,
            ARNDTAI_BASE_URL=self.base,
            ARNDTAI_MODEL="m-test",
        )

    def transcript(self) -> Path:
        files = list((self.ws / ".agent" / "transcripts").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        return files[0]


def _tool_call(
    name: str, args: dict, call_id: str = "call-1", content: str = ""
) -> dict:
    return {
        "id": "cmpl-1",
        "model": "m-test",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": [
                        {
                            "id": call_id,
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


def _finish(text: str = "gotowe") -> dict:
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


class _LineReader(threading.Thread):
    def __init__(self, stream) -> None:
        super().__init__(daemon=True)
        self.stream = stream
        self.lines: queue.Queue[str] = queue.Queue()

    def run(self) -> None:
        for line in iter(self.stream.readline, ""):
            self.lines.put(line)

    def next_event(self, timeout: float = 30.0) -> dict:
        line = self.lines.get(timeout=timeout)
        return json.loads(line)


class JsonEventsCliTest(WorkspaceCase):
    def test_mock_stream_is_jsonl_with_contract_kinds(self) -> None:
        require_binary(self)
        result = run_host(
            ["-w", str(self.ws), "--json-events", "write a.txt :: alfa; read a.txt"],
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        events = events_of(result.stdout)
        order = kinds(events)
        self.assertEqual(order[0], "store", "stan na starcie")
        self.assertEqual(order[1], "task", "pierwszy event po store to zadanie")
        self.assertEqual(order[-1], "summary", "summary zawsze na koncu")
        self.assertIn("thought", order)
        self.assertEqual(order.count("tool_call"), 2)
        self.assertEqual(order.count("tool_result"), 2)
        store = events[0]["data"]
        self.assertEqual(store["journal_mode"], "wal")
        self.assertEqual(store["busy_timeout"], 5000)
        self.assertTrue(store["path"].endswith("state.db"))
        gates = [e["data"]["stage"] for e in events if e["kind"] == "gate"]
        self.assertEqual(gates[0], "RECEIVED")
        self.assertEqual(gates[1], "PLANNING")
        self.assertEqual(gates[-1], "STOP_CHECK")
        # Pelny zestaw etapow (kontrakt v3) dla kazdego kroku.
        self.assertIn("STEP_PROPOSED", gates)
        self.assertIn("SCOPE_CHECK", gates)
        self.assertIn("POLICY_CHECK", gates)
        self.assertIn("EXECUTING", gates)
        self.assertIn("OBSERVE", gates)
        summary = events[-1]["data"]
        self.assertEqual(summary["status"], "DONE")
        self.assertEqual(summary["steps"], 2)
        self.assertEqual(summary["tool_calls"], 2)
        self.assertEqual(summary["denied"], 0)
        # Logi postępu nie mogą zanieczyszczać stdout.
        self.assertNotIn("SESSION", result.stdout)
        self.assertIn("SESSION", result.stderr)

    def test_bad_workspace_still_emits_error_and_summary(self) -> None:
        require_binary(self)
        result = run_host(
            ["-w", str(self.ws / "nie-ma"), "--json-events", "write a.txt :: x"],
            timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        events = events_of(result.stdout)
        self.assertEqual(kinds(events), ["error", "summary"])
        self.assertIn("workspace", events[0]["data"]["message"])
        self.assertEqual(events[-1]["data"]["status"], "FAILED_ERROR")
        self.assertIn("workspace", result.stderr)

    def test_once_runs_argv_task_and_ignores_stdin(self) -> None:
        require_binary(self)
        result = run_host_with_input(
            [
                "-w",
                str(self.ws),
                "--json-events",
                "--once",
                "write a.txt :: alfa",
            ],
            "write b.txt :: beta\n",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        events = events_of(result.stdout)
        tasks = [e["data"]["text"] for e in events if e["kind"] == "task"]
        self.assertEqual(tasks, ["write a.txt :: alfa"])
        self.assertEqual(kinds(events).count("summary"), 1)
        self.assertTrue((self.ws / "a.txt").exists())
        self.assertFalse((self.ws / "b.txt").exists(), "--once nie czyta stdin")

    def test_stdin_executes_two_tasks_and_flushes_each(self) -> None:
        require_binary(self)
        proc = subprocess.Popen(
            [
                sys.executable,
                str(RUN),
                "-w",
                str(self.ws),
                "--json-events",
                "--stdin-tasks",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=host_env(),
        )
        self.addCleanup(self._kill, proc)
        reader = _LineReader(proc.stdout)
        reader.start()

        proc.stdin.write("write a.txt :: alfa\n")
        proc.stdin.flush()
        first = []
        while True:
            event = reader.next_event()
            first.append(event)
            if event["kind"] == "summary":
                break
        self.assertEqual(
            [e["data"]["text"] for e in first if e["kind"] == "task"],
            ["write a.txt :: alfa"],
        )

        proc.stdin.write("read a.txt\n")
        proc.stdin.flush()
        proc.stdin.close()
        second = []
        while True:
            event = reader.next_event()
            second.append(event)
            if event["kind"] == "summary":
                break
        self.assertEqual(proc.wait(timeout=60), 0, proc.stderr.read())
        reader.join(timeout=5)
        all_events = first + second
        tasks = [e["data"]["text"] for e in all_events if e["kind"] == "task"]
        summaries = [e for e in all_events if e["kind"] == "summary"]
        self.assertEqual(tasks, ["write a.txt :: alfa", "read a.txt"])
        self.assertEqual(len(summaries), 2)
        self.assertTrue(all(s["data"]["status"] == "DONE" for s in summaries))
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")

    def _kill(self, proc) -> None:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


class ProviderJsonEventsTest(ProviderCase):
    def test_provider_stream_has_thought_and_no_key(self) -> None:
        require_binary(self)
        self.server.replies = [
            (200, _tool_call("fs.write", {"path": "a.txt", "content": "x"})),
            (200, _finish("zapisane")),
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
        events = events_of(result.stdout)
        self.assertIn("thought", kinds(events))
        self.assertIn("tool_call", kinds(events))
        self.assertIn("tool_result", kinds(events))
        summary = events[-1]
        self.assertEqual(summary["kind"], "summary")
        self.assertEqual(summary["data"]["status"], "DONE")
        self.assertNotIn(KEY, result.stdout)
        self.assertNotIn(KEY, result.stderr)
        self.assertNotIn(KEY, self.transcript().read_text(encoding="utf-8"))

    def test_auth_failure_emits_error_summary_and_exit_2(self) -> None:
        require_binary(self)
        self.server.reply = (401, {"error": {"message": "bad key"}})
        result = run_host(
            ["-w", str(self.ws), "--provider", "openai", "--json-events",
             "write a.txt :: alfa"],
            env=self.env(),
            timeout=60,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        events = events_of(result.stdout)
        self.assertEqual(kinds(events).count("error"), 1, "401 to jeden error, nie dwa")
        self.assertEqual(events[-1]["kind"], "summary")
        self.assertEqual(events[-1]["data"]["status"], "FAILED_ERROR")
        self.assertNotIn(KEY, result.stdout + result.stderr)
        self.assertFalse((self.ws / "a.txt").exists(), "401 nie tworzy efektu")

    def test_stdin_tasks_share_one_session_and_history(self) -> None:
        # T8c review: druga linia stdin to ta sama sesja i widzi kontekst
        # pierwszej — provider dostaje jej zadanie w `messages`.
        require_binary(self)
        self.server.replies = [(200, _finish("pierwsza")), (200, _finish("druga"))]
        result = run_host_with_input(
            [
                "-w",
                str(self.ws),
                "--provider",
                "openai",
                "--json-events",
                "--stdin-tasks",
            ],
            "pierwsze zadanie\ndrugie zadanie\n",
            env=self.env(),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        events = events_of(result.stdout)
        self.assertEqual(
            [e["data"]["text"] for e in events if e["kind"] == "task"],
            ["pierwsze zadanie", "drugie zadanie"],
        )
        files = list((self.ws / ".agent" / "transcripts").glob("*.jsonl"))
        self.assertEqual(len(files), 1, "obie linie to jedna sesja")
        starts = [json.loads(line) for line in files[0].read_text().splitlines()]
        self.assertEqual(
            len([e for e in starts if e["kind"] == "task_start"]),
            2,
            "dwie tury w jednym transkrypcie",
        )
        self.assertEqual(len(self.server.requests), 2)
        second = self.server.requests[1]["messages"]
        self.assertTrue(
            any(
                message.get("role") == "user"
                and "pierwsze zadanie" in str(message.get("content"))
                for message in second
            ),
            "druga tura musi dostac historie pierwszej: {}".format(second),
        )

    def test_session_flag_replays_history_and_continues_steps(self) -> None:
        # T8c review: E2E `--session <id>` — ten sam id, kroki dalej,
        # a pierwsze żądanie drugiej tury niesie rozmowę z transkryptu.
        require_binary(self)
        self.server.replies = [
            (
                200,
                _tool_call(
                    "fs.write",
                    {"path": "a.txt", "content": "alfa"},
                    content="mysl pierwsza",
                ),
            ),
            (200, _finish("zapisane")),
        ]
        first = run_host(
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
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        session = (self.ws / ".agent" / "resume").read_text(encoding="utf-8").strip()

        self.server.replies = [
            (200, _tool_call("fs.read", {"path": "a.txt"})),
            (200, _finish("druga tura")),
        ]
        second = run_host(
            [
                "-w",
                str(self.ws),
                "--provider",
                "openai",
                "--json-events",
                "--session",
                session,
                "read a.txt",
            ],
            env=self.env(),
            timeout=60,
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        events = events_of(second.stdout)
        self.assertEqual(
            [e["data"]["stage"] for e in events if e["kind"] == "gate"].count("RESUME"),
            1,
            "dokladnie jeden gate RESUME na ture",
        )
        messages = self.server.requests[-1]["messages"]
        self.assertTrue(
            any(
                message.get("role") == "user"
                and "write a.txt :: alfa" in str(message.get("content"))
                for message in messages
            ),
            "poprzednie zadanie w historii: {}".format(messages),
        )
        self.assertTrue(
            any(
                message.get("role") == "assistant"
                and "mysl pierwsza" in str(message.get("content"))
                for message in messages
            ),
            "poprzednia decyzja w historii: {}".format(messages),
        )
        self.assertTrue(
            any(
                message.get("role") == "tool"
                and message.get("tool_call_id") == "call-1"
                and '"ok"' in str(message.get("content"))
                for message in messages
            ),
            "wynik narzedzia w historii jako role:tool: {}".format(messages),
        )
        self.assertEqual(
            [(row[1], row[2]) for row in self.steps(session)],
            # Tura 1: decyzja 1 = fs.write, decyzja 2 = finish. Tura 2
            # startuje od 3, więc wiersze `steps` to 1 i 3 (bez kolizji).
            [(1, "fs.write"), (3, "fs.read")],
            "kroki numeruja dalej w tej samej sesji",
        )
        files = list((self.ws / ".agent" / "transcripts").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        lines = [json.loads(line) for line in files[0].read_text().splitlines()]
        self.assertEqual(
            len([e for e in lines if e["kind"] == "task_start"]),
            2,
            "dwie tury w jednym transkrypcie",
        )

    def test_provider_failure_emits_error_then_summary(self) -> None:
        require_binary(self)
        result = run_host(
            ["-w", str(self.ws), "--provider", "openai", "--json-events",
             "write a.txt :: alfa"],
            env=self.env(),
            timeout=60,
        )
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        events = events_of(result.stdout)
        order = kinds(events)
        self.assertIn("error", order)
        self.assertEqual(order[-1], "summary")
        summary = events[-1]["data"]
        self.assertEqual(summary["status"], "FAILED_ERROR")
        self.assertEqual(summary["steps"], 0)
        self.assertNotIn(KEY, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
