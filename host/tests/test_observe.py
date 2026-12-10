"""Inspektor obserwowalności T29 (#34): metryki, oś czasu, anomalie, CLI.

Tylko odczyt: żaden test nie wymaga binarki perimetru ani sieci.
Sesje-fixture powstają in-process (plan deterministyczny + FakeClient),
anomalie na ręcznie pisanych transkryptach (minimalny JSONL).
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from util import WorkspaceCase, cleanup, host_env, require_binary, run_host

from ardntai_py import loop as loop_mod
from ardntai_py import observe as observe_mod
from ardntai_py import sessions as sessions_mod
from ardntai_py import store as store_mod
from ardntai_py.events import EventStream
from ardntai_py.mcp import ToolResult
from ardntai_py.provider import Decision, ToolCall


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
        self.assertEqual(payload["v"], observe_mod.REPORT_VERSION)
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
        as_json = run_host(["-w", str(self.ws), "--observe-workspace", "--json"])
        self.assertEqual(as_json.returncode, 0, as_json.stdout + as_json.stderr)
        payload = json.loads(as_json.stdout)
        self.assertEqual(payload["v"], observe_mod.REPORT_VERSION)
        self.assertEqual(payload["sessions"], 0)


class _QuietHandler(BaseHTTPRequestHandler):
    """Lokalny mock providera (jak w `test_provider.py`): zero sieci."""

    def do_POST(self):  # noqa: N802 - nazwa wymagana przez http.server
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        self.server.requests.append(json.loads(raw.decode("utf-8")) if raw else {})
        status, payload = (
            self.server.replies.pop(0) if self.server.replies else self.server.reply
        )
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):  # cisza w testach
        pass


def _tool_call_payload(name, args, call_id, content=""):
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
                                "arguments": json.dumps(args, ensure_ascii=False),
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


class InterruptedPackTest(WorkspaceCase):
    """Resume po crashu w środku paczki: zero fałszywych anomalii (review T29).

    Kształt przerwanej paczki z T14: `provider_decision` z dwoma wywołaniami
    i brakujące odpowiedzi domyka `_close_tool_calls` syntetykiem
    `INTERRUPTED` — historia jest spójna (każde `tool_call_id` ma odpowiedź),
    a inspektor nie zgłasza `tool_call_without_response` za wołania, które
    nigdy nie padły.
    """

    def _assert_history_coherent(self, session_id) -> None:
        history = sessions_mod.load_history(self.ws, session_id)
        pending: list[str] = []
        for message in history:
            for call in message.get("tool_calls") or []:
                pending.append(str(call.get("id")))
            if message.get("role") == "tool":
                self.assertIn(str(message.get("tool_call_id")), pending)
                pending.remove(str(message.get("tool_call_id")))
        self.assertEqual(pending, [])

    def test_fixture_two_calls_one_result_has_no_false_anomaly(self) -> None:
        _write_transcript(
            self.ws, "s-pack",
            [
                {"kind": "task_start", "data": {"task": "dwa zapisy"}},
                {
                    "kind": "provider_decision",
                    "data": {
                        "step": 1, "tool": "", "args": {}, "finish": False,
                        "thought": "robie dwie rzeczy", "usage": {},
                        "calls": [
                            {"name": "fs.write",
                             "args": {"path": "a.txt", "content": "x"},
                             "id": "call-1"},
                            {"name": "fs.append",
                             "args": {"path": "b.txt", "content": "y"},
                             "id": "call-2"},
                        ],
                    },
                },
                {"kind": "tool_call",
                 "data": {"step": 1, "tool": "fs.write",
                          "args": {"path": "a.txt", "content": "x"}}},
                {"kind": "tool_result",
                 "data": {"step": 1, "tool": "fs.write", "ok": True,
                          "code": None, "bytes": 1, "output": {"path": "a.txt"}}},
                {"kind": "task_end",
                 "data": {"status": "UNKNOWN", "reason": "crash"}},
            ],
        )
        history = sessions_mod.load_history(self.ws, "s-pack")
        interrupted = [
            m for m in history
            if m.get("role") == "tool" and "INTERRUPTED" in m.get("content", "")
        ]
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]["tool_call_id"], "call-2")
        self._assert_history_coherent("s-pack")
        summary = observe_mod.summarize_session(self.ws, "s-pack")
        codes = [item["code"] for item in summary["anomalies"]]
        self.assertNotIn("tool_call_without_response", codes)

    def test_real_mid_pack_crash_shape_has_no_false_anomaly(self) -> None:
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session("s-mid", "dwa zapisy")
        store.create_task("s-mid", "s-mid", "dwa zapisy", "running")
        first = {"path": "a.txt", "content": "alfa"}
        second = {"path": "b.txt", "content": "beta"}
        store.proposed(
            "s-mid", 1, "fs.write", json.dumps(first, ensure_ascii=False, sort_keys=True)
        )
        store.complete(
            "s-mid", 1,
            json.dumps({"ok": True, "code": None, "bytes": 1,
                        "output": {"path": "a.txt"}}),
        )
        store.proposed(
            "s-mid", 2, "fs.append",
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )
        lines: list[str] = []
        outcome = loop_mod.run_task(
            "dwa zapisy", self.ws, client=FakeClient(self.ws),
            provider=SimpleStub(
                [
                    Decision(
                        tool_calls=[
                            ToolCall("fs.write", first, "call-1"),
                            ToolCall("fs.append", second, "call-2"),
                        ],
                        thought="dwa zapisy",
                    ),
                    Decision(finish=True, content="koniec"),
                ]
            ),
            session_id="s-mid", out=lines.append,
            events=EventStream(lines.append),
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self._assert_history_coherent("s-mid")
        summary = observe_mod.summarize_session(self.ws, "s-mid")
        codes = [item["code"] for item in summary["anomalies"]]
        self.assertNotIn("tool_call_without_response", codes)
        hanging = [
            item for item in summary["anomalies"]
            if item["code"] == "proposed_without_done"
        ]
        self.assertEqual([item["step"] for item in hanging], [2])


class SimpleStub:
    """Atrapa providera bez sekretu (decyzje z listy)."""

    def __init__(self, decisions) -> None:
        self.decisions = list(decisions)
        self.calls: list[tuple] = []
        self.config = None

    def chat(self, messages, tools):
        self.calls.append((messages, tools))
        item = self.decisions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class CanaryEndToEndTest(WorkspaceCase):
    """Sekret kończy w `--observe --json` jako `[REDACTED]` (review T29).

    Klucz API idzie przez `run_host --provider openai` do lokalnego mocka
    (jak `test_provider.py::CliProviderTest`, zero sieci i modelu), a potem
    ta sama sesja jest odczytana przez `--observe --json`.
    """

    CANARY = "e2e-canary-t29-4d2f8a1c0b"

    def setUp(self) -> None:
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
        self.server.requests = []
        self.server.reply = (200, {})
        self.server.replies = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.base = "http://127.0.0.1:{}/v1".format(self.server.server_address[1])

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_secret_travels_redacted_into_observe_json(self) -> None:
        require_binary(self)
        key = self.CANARY
        self.server.replies = [
            (200, _tool_call_payload(
                "fs.write", {"path": "a.txt", "content": "alfa"},
                "call-1", content="mysl " + key,
            )),
            (200, {"choices": [{"message": {"role": "assistant",
                                            "content": "gotowe " + key}}],
                   "usage": {"total_tokens": 12}}),
        ]
        env = host_env(
            ARNDTAI_API_KEY=key,
            ARNDTAI_BASE_URL=self.base,
            ARNDTAI_MODEL="m-test",
        )
        run = run_host(
            ["-w", str(self.ws), "--provider", "openai", "--max-steps", "3",
             "zapisz a.txt"],
            env=env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        session = [
            line.split("SESSION ", 1)[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("SESSION ")
        ][0]
        self.assertNotIn(key, run.stdout)
        self.assertNotIn(key, run.stderr)
        observed = run_host(["-w", str(self.ws), "--observe", session, "--json"])
        self.assertEqual(observed.returncode, 0, observed.stdout + observed.stderr)
        payload = json.loads(observed.stdout)
        self.assertEqual(payload["v"], observe_mod.REPORT_VERSION)
        dumped = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn(key, dumped)
        self.assertIn("[REDACTED]", dumped)


if __name__ == "__main__":
    unittest.main()
