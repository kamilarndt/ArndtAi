"""Provider OpenAI-compatible: wire format, decyzje, błędy i redakcja klucza.

Sieci nie ma: każde wywołanie idzie do lokalnego `http.server` w wątku.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from ardntai_py import events as events_mod
from ardntai_py import loop as loop_mod
from ardntai_py import persona as persona_mod
from ardntai_py import profiles as profiles_mod
from ardntai_py import provider as provider_mod
from ardntai_py import sessions as sessions_mod
from ardntai_py import store as store_mod
from ardntai_py.mcp import ToolResult
from ardntai_py.provider import (
    Decision,
    ProviderAuthError,
    ProviderConfig,
    ProviderConfigError,
    ProviderError,
    ToolCall,
    chat,
    load_api_key,
    openai_tools,
    parse_text_decision,
    redact,
)
from util import WorkspaceCase, cleanup, host_env, require_binary, run_host, workspace

KEY = "test-key-do-not-log-1234567890"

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
    "fs.read": {
        "description": "odczyt pliku",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
}


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - nazwa wymagana przez http.server
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        self.server.requests.append(
            {
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": json.loads(raw.decode("utf-8")) if raw else {},
            }
        )
        status, payload = (
            self.server.replies.pop(0) if self.server.replies else self.server.reply
        )
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):  # cisza w testach
        pass


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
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

    def config(self, **overrides):
        values = {"api_key": KEY, "base_url": self.base, "model": "m-test", "timeout": 5.0}
        values.update(overrides)
        return ProviderConfig(**values)

    def reply(self, status=200, payload=None):
        self.server.reply = (status, payload if payload is not None else {})


def tool_call_payload(name="fs.write", args=None, call_id="call-1", content=""):
    if args is None:
        args = {"path": "a.txt", "content": "x"}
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


class WireFormatTest(ServerCase):
    def test_request_carries_model_messages_and_tools(self):
        self.reply(payload=tool_call_payload())
        messages = [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "zadanie"},
        ]
        decision = chat(messages, TOOLS, config=self.config())
        self.assertIsInstance(decision, Decision)
        request = self.server.requests[0]
        self.assertEqual(request["path"], "/v1/chat/completions")
        self.assertEqual(request["headers"]["authorization"], "Bearer " + KEY)
        self.assertEqual(request["headers"]["user-agent"], "ardntai/1.0")
        self.assertTrue(request["headers"]["x-opencode-session"].startswith("ardntai-"))
        self.assertEqual(request["body"]["model"], "m-test")
        self.assertEqual(request["body"]["messages"], messages)
        self.assertEqual(request["body"]["tool_choice"], "auto")
        self.assertEqual(len(request["body"]["tools"]), 2)
        function = request["body"]["tools"][0]["function"]
        self.assertIn("name", function)
        self.assertIn("description", function)
        self.assertEqual(function["parameters"], TOOLS[function["name"]]["inputSchema"])
        self.assertEqual(self.server.requests[0]["body"]["tools"][0]["type"], "function")


class ToolCallsTest(ServerCase):
    def test_parses_tool_call_and_usage(self):
        self.reply(payload=tool_call_payload(args={"path": "a.txt", "content": "alfa"}))
        decision = chat([{"role": "user", "content": "x"}], TOOLS, config=self.config())
        self.assertFalse(decision.finish)
        self.assertEqual(decision.tool, "fs.write")
        self.assertEqual(decision.args, {"path": "a.txt", "content": "alfa"})
        self.assertEqual(decision.tool_call_id, "call-1")
        self.assertEqual(decision.usage["total_tokens"], 15)

    def test_arguments_may_already_be_an_object(self):
        payload = tool_call_payload()
        payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = {
            "path": "b.txt"
        }
        self.reply(payload=payload)
        decision = chat([], TOOLS, config=self.config())
        self.assertEqual(decision.args, {"path": "b.txt"})

    def test_multiple_tool_calls_are_kept_in_one_decision(self):
        payload = tool_call_payload()
        payload["choices"][0]["message"]["tool_calls"].append(
            {
                "id": "call-2",
                "type": "function",
                "function": {
                    "name": "fs.read",
                    "arguments": json.dumps({"path": "b.txt"}),
                },
            }
        )
        self.reply(payload=payload)
        decision = chat([], TOOLS, config=self.config())
        self.assertFalse(decision.finish)
        self.assertEqual(
            [(call.name, call.args, call.call_id) for call in decision.tool_calls],
            [
                ("fs.write", {"path": "a.txt", "content": "x"}, "call-1"),
                ("fs.read", {"path": "b.txt"}, "call-2"),
            ],
        )
        # Zgodność: pola pojedynczej decyzji wskazują pierwsze wywołanie.
        self.assertEqual(decision.tool, "fs.write")
        self.assertEqual(decision.tool_call_id, "call-1")

    def test_eight_tool_calls_allowed_and_nine_rejected(self):
        def payload_with(count):
            payload = tool_call_payload()
            calls = payload["choices"][0]["message"]["tool_calls"]
            for position in range(2, count + 1):
                calls.append(
                    {
                        "id": "call-{}".format(position),
                        "type": "function",
                        "function": {
                            "name": "fs.read",
                            "arguments": json.dumps({"path": "b.txt"}),
                        },
                    }
                )
            return payload

        # Granica: 8 wywołań to poprawna decyzja z pełną listą.
        self.reply(payload=payload_with(8))
        decision = chat([], TOOLS, config=self.config())
        self.assertEqual(len(decision.tool_calls), 8)
        self.assertEqual(decision.tool_calls[-1].call_id, "call-8")

        # 9 to błąd adaptera: brak decyzji, więc nie ma czego wykonywać.
        self.reply(payload=payload_with(9))
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())

    def test_tool_calls_require_unique_non_empty_id(self):
        # Duplikat id i pusty id to błąd przed jakimkolwiek efektem:
        # nie da się skorelować observation z wywołaniem.
        for ids in (("call-1", "call-1"), ("call-1", "")):
            payload = tool_call_payload()
            calls = payload["choices"][0]["message"]["tool_calls"]
            calls.append(
                {
                    "id": ids[1],
                    "type": "function",
                    "function": {
                        "name": "fs.read",
                        "arguments": json.dumps({"path": "b.txt"}),
                    },
                }
            )
            self.reply(payload=payload)
            with self.assertRaises(ProviderError):
                chat([], TOOLS, config=self.config())

    def test_tool_call_without_id_is_provider_error(self):
        payload = tool_call_payload()
        del payload["choices"][0]["message"]["tool_calls"][0]["id"]
        self.reply(payload=payload)
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())

    def test_malformed_argument_json_is_provider_error(self):
        payload = tool_call_payload()
        payload["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = "{"
        self.reply(payload=payload)
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())


class FallbackTest(ServerCase):
    def test_plain_json_in_content_is_a_decision(self):
        body = json.dumps(
            {
                "thought": "najpierw zapis",
                "tool": "fs.write",
                "args": {"path": "a.txt", "content": "alfa"},
            }
        )
        self.reply(
            payload={
                "choices": [
                    {"message": {"role": "assistant", "content": body}},
                ]
            }
        )
        decision = chat([], TOOLS, config=self.config())
        self.assertEqual(decision.tool, "fs.write")
        self.assertEqual(decision.args["content"], "alfa")
        self.assertEqual(decision.thought, "najpierw zapis")

    def test_fenced_json_in_content_is_a_decision(self):
        content = 'Robie krok:\n```json\n{"thought":"t","tool":"fs.read","args":{"path":"a.txt"}}\n```'
        self.reply(payload={"choices": [{"message": {"content": content}}]})
        decision = chat([], TOOLS, config=self.config())
        self.assertEqual(decision.tool, "fs.read")

    def test_text_without_json_is_finish(self):
        self.reply(
            payload={"choices": [{"message": {"role": "assistant", "content": "Gotowe."}}]}
        )
        decision = chat([], TOOLS, config=self.config())
        self.assertTrue(decision.finish)
        self.assertIsNone(decision.tool)
        self.assertEqual(decision.content, "Gotowe.")

    def test_tool_finish_is_finish(self):
        content = '{"thought":"koniec","tool":"finish","args":{}}'
        self.reply(payload={"choices": [{"message": {"content": content}}]})
        decision = chat([], TOOLS, config=self.config())
        self.assertTrue(decision.finish)

    def test_broken_decision_json_is_provider_error(self):
        self.reply(
            payload={"choices": [{"message": {"content": '{"tool": "fs.write", "args": {'}}]}
        )
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())

    def test_json_decision_in_prose_is_not_a_decision(self):
        text = 'Oto przykład: {"tool":"fs.write","args":{"path":"a.txt"}} i tyle.'
        self.assertIsNone(parse_text_decision(text))
        body = 'Przykład:\n```json\n{"tool":"fs.write","args":{}}\n```\nkoniec'
        self.assertIsNone(parse_text_decision(body))

    def test_parse_text_decision_ignores_non_decision_json(self):
        self.assertIsNone(parse_text_decision('{"answer": 42}'))
        self.assertIsNone(parse_text_decision("zwykly tekst"))


    def test_truncated_response_is_provider_error(self):
        payload = {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"role": "assistant", "content": ""},
                }
            ]
        }
        self.reply(payload=payload)
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())

    def test_reasoning_text_can_carry_fallback_decision(self):
        body = '{"thought":"t","tool":"fs.read","args":{"path":"a.txt"}}'
        payload = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning_content": body,
                    },
                }
            ]
        }
        self.reply(payload=payload)
        decision = chat([], TOOLS, config=self.config())
        self.assertEqual(decision.tool, "fs.read")


class HttpErrorTest(ServerCase):
    def test_401_is_auth_error_and_redacts_body(self):
        self.reply(status=401, payload={"error": "bad key " + KEY})
        with self.assertRaises(ProviderAuthError) as caught:
            chat([], TOOLS, config=self.config())
        self.assertNotIn(KEY, str(caught.exception))

    def test_403_is_auth_error(self):
        self.reply(status=403, payload={"error": "forbidden"})
        with self.assertRaises(ProviderAuthError):
            chat([], TOOLS, config=self.config())

    def test_other_status_is_provider_error_and_redacts(self):
        self.reply(status=500, payload={"error": "boom " + KEY})
        with self.assertRaises(ProviderError) as caught:
            chat([], TOOLS, config=self.config())
        self.assertNotIn(KEY, str(caught.exception))

    def test_non_json_body_is_provider_error(self):
        self.reply(status=200, payload=b"<html>nie json</html>")
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=self.config())

    def test_network_error_is_provider_error(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        cfg = self.config(base_url="http://127.0.0.1:{}/v1".format(port), timeout=0.5)
        with self.assertRaises(ProviderError):
            chat([], TOOLS, config=cfg)


class ConfigTest(unittest.TestCase):
    def test_env_key_wins_over_auth_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "auth.json"
            key = load_api_key(missing, env={"ARNDTAI_API_KEY": "env-key"})
            self.assertEqual(key, "env-key")

    def test_auth_file_entry_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_text(
                json.dumps({"opencode-go": {"key": "file-key"}}), encoding="utf-8"
            )
            path.chmod(0o600)
            self.assertEqual(load_api_key(path, env={}), "file-key")

    def test_missing_key_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ProviderConfigError):
                load_api_key(Path(tmp) / "missing.json", env={})

    def test_auth_file_without_provider_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_text(json.dumps({"other": {"key": "x"}}), encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ProviderConfigError):
                load_api_key(path, env={})

    def test_broken_auth_file_is_a_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_text("{", encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ProviderConfigError):
                load_api_key(path, env={})

    def test_from_env_uses_defaults_and_env_overrides(self):
        with mock.patch.dict(
            os.environ,
            {
                "ARNDTAI_API_KEY": KEY,
                "ARNDTAI_BASE_URL": "https://example.test/v1/",
                "ARNDTAI_MODEL": "m-env",
            },
            clear=False,
        ):
            cfg = ProviderConfig.from_env()
        self.assertEqual(cfg.api_key, KEY)
        self.assertEqual(cfg.base_url, "https://example.test/v1")
        self.assertEqual(cfg.model, "m-env")
        self.assertEqual(cfg.chat_url, "https://example.test/v1/chat/completions")

    def test_remote_http_base_is_refused(self):
        with mock.patch.dict(
            os.environ,
            {"ARNDTAI_API_KEY": KEY, "ARNDTAI_BASE_URL": "http://example.test/v1"},
            clear=False,
        ):
            with self.assertRaises(ProviderConfigError):
                ProviderConfig.from_env()

    def test_localhost_http_base_is_allowed(self):
        with mock.patch.dict(
            os.environ,
            {"ARNDTAI_API_KEY": KEY, "ARNDTAI_BASE_URL": "http://127.0.0.1:9/v1"},
            clear=False,
        ):
            self.assertTrue(ProviderConfig.from_env().base_url.startswith("http://127.0.0.1"))

    def test_auth_file_must_be_regular_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ProviderConfigError):
                load_api_key(Path(tmp), env={})

    def test_auth_file_over_one_megabyte_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_bytes(b"{" + b"x" * (provider_mod.MAX_AUTH_FILE_BYTES + 1) + b"}")
            path.chmod(0o600)
            with self.assertRaises(ProviderConfigError):
                load_api_key(path, env={})

    def test_open_auth_file_permissions_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            path.write_text(
                json.dumps({"opencode-go": {"key": "file-key"}}), encoding="utf-8"
            )
            path.chmod(0o644)
            with self.assertWarns(RuntimeWarning):
                self.assertEqual(load_api_key(path, env={}), "file-key")

    def test_config_repr_does_not_contain_key(self):
        cfg = ProviderConfig(api_key=KEY)
        self.assertNotIn(KEY, repr(cfg))


class RedactionTest(unittest.TestCase):
    def test_redacts_key_and_bearer(self):
        text = "Authorization: Bearer {} oraz {}".format(KEY, KEY)
        cleaned = redact(text, KEY)
        self.assertNotIn(KEY, cleaned)
        self.assertIn("[REDACTED]", cleaned)


class ToolsTest(unittest.TestCase):
    def test_conversion_matches_openai_shape(self):
        converted = openai_tools(TOOLS)
        self.assertEqual([tool["function"]["name"] for tool in converted], list(TOOLS))
        for tool in converted:
            self.assertEqual(tool["type"], "function")
            self.assertIsInstance(tool["function"]["parameters"], dict)

    def test_tool_without_schema_is_skipped(self):
        self.assertEqual(openai_tools({"x": {"description": "bez schematu"}}), [])


class FakeClient:
    """Atrapa MCP: rejestruje wywołania, nie dotyka dysku.

    `root` włącza realny zapis `fs.write` (dowód dwóch plików w T14),
    `unknown_tools` symuluje transport bez wyniku (efekt mógł zajść).
    """

    contract_version = "0.3"

    def __init__(self, root=None, unknown_tools=(), tools=None) -> None:
        self.calls = []
        self.root = Path(root) if root is not None else None
        self.unknown_tools = frozenset(unknown_tools)
        self.tools = TOOLS if tools is None else tools

    def list_tools(self):
        return self.tools

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, args, session_id, step_id))
        if name in self.unknown_tools:
            return ToolResult.error("IO_ERROR", "brak wyniku (unknown)", transport=True)
        if self.root is not None and name == "fs.write":
            target = self.root / args["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(args["content"], encoding="utf-8")
        return ToolResult(ok=True, output={"path": args.get("path", ""), "echo": args.get("content", "")}, bytes=1)


class StubProvider:
    """Model-atrapa: zwraca decyzje po kolei albo podnosi wyjątek."""

    profile = None

    def __init__(self, decisions):
        self.decisions = list(decisions)
        self.calls = []
        self.config = ProviderConfig(api_key=KEY)

    def chat(self, messages, tools):
        self.calls.append((json.loads(json.dumps(messages)), tools))
        item = self.decisions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def write_decision(path="a.txt", content="alfa", call_id="call-1"):
    return Decision(
        tool="fs.write",
        args={"path": path, "content": content},
        thought="zapisuje",
        tool_call_id=call_id,
    )


def multi_decision(*specs, thought="robie kilka rzeczy"):
    """Decyzja z wieloma `tool_calls`: (name, args, call_id) po kolei."""
    return Decision(
        tool_calls=[ToolCall(name, args, call_id) for name, args, call_id in specs],
        thought=thought,
    )


#: Narzędzia do testów sekwencji: pełny zestaw używany lokalnie (T14).
SEQUENCE_TOOLS = dict(TOOLS)
SEQUENCE_TOOLS["fs.list"] = {
    "description": "lista katalogu",
    "inputSchema": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
        "additionalProperties": False,
    },
}
SEQUENCE_TOOLS["fs.append"] = {
    "description": "dopisz do pliku",
    "inputSchema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    },
}


def finish_decision(text="gotowe"):
    return Decision(finish=True, content=text, usage={"total_tokens": 7})


class AgentLoopTest(WorkspaceCase):
    def run_agent(
        self, provider, *, task="zapisz a.txt", max_steps=3, profile=None, card=None,
        session_id=None, history=None, client=None, events=None,
    ):
        client = client or FakeClient()
        lines = []
        outcome = loop_mod.run_task(
            task,
            self.ws,
            client=client,
            provider=provider,
            max_steps=max_steps,
            profile=profile,
            card=card,
            session_id=session_id,
            history=history,
            events=events,
            out=lines.append,
        )
        return outcome, client, lines

    def test_tool_then_finish_is_done(self):
        provider = StubProvider([write_decision(), finish_decision()])
        outcome, client, lines = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual([call[0] for call in client.calls], ["fs.write"])
        self.assertEqual(len(outcome.steps), 1)
        self.assertEqual(outcome.steps[0].status, "done")
        self.assertEqual(outcome.usage.get("total_tokens"), 7)
        rows = self.steps(outcome.session_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "fs.write")
        self.assertEqual(rows[0][3], "done")

    def test_second_request_carries_tool_observation(self):
        provider = StubProvider([write_decision(), finish_decision()])
        self.run_agent(provider)
        messages = provider.calls[1][0]
        self.assertEqual(messages[-2]["role"], "assistant")
        self.assertEqual(messages[-2]["tool_calls"][0]["function"]["name"], "fs.write")
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertEqual(messages[-1]["tool_call_id"], "call-1")
        self.assertIn('"ok": true', messages[-1]["content"])

    def test_two_writes_in_one_decision_write_two_files_in_two_steps(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-1"),
                    ("fs.write", {"path": "b.txt", "content": "beta"}, "call-2"),
                ),
                finish_decision(),
            ]
        )
        client = FakeClient(root=self.ws)
        outcome, client, _lines = self.run_agent(provider, client=client)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(len(outcome.steps), 2)
        self.assertEqual([step.step_id for step in outcome.steps], [1, 2])
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertEqual((self.ws / "b.txt").read_text(encoding="utf-8"), "beta")
        rows = self.steps(outcome.session_id)
        self.assertEqual(
            [(row[1], row[2], row[3]) for row in rows],
            [(1, "fs.write", "done"), (2, "fs.write", "done")],
        )
        # Kolejna tura modelu widzi jedną wiadomość assistant z dwoma
        # wywołaniami i dwa `role: tool` z tymi samymi id, w kolejności.
        messages = provider.calls[1][0]
        assistant = [m for m in messages if m["role"] == "assistant"][-1]
        self.assertEqual(
            [call["id"] for call in assistant["tool_calls"]], ["call-1", "call-2"]
        )
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(
            [m["tool_call_id"] for m in tool_messages], ["call-1", "call-2"]
        )
        self.assertIn('"path": "a.txt"', tool_messages[0]["content"])
        self.assertIn('"path": "b.txt"', tool_messages[1]["content"])

    def test_read_and_list_results_return_in_one_turn(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.read", {"path": "a.txt"}, "call-read"),
                    ("fs.list", {"path": "."}, "call-list"),
                ),
                finish_decision(),
            ]
        )
        client = FakeClient(tools=SEQUENCE_TOOLS)
        outcome, client, _lines = self.run_agent(provider, client=client)
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual([step.tool for step in outcome.steps], ["fs.read", "fs.list"])
        messages = provider.calls[1][0]
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(
            [m["tool_call_id"] for m in tool_messages], ["call-read", "call-list"]
        )
        self.assertIn('"path": "a.txt"', tool_messages[0]["content"])
        self.assertIn('"path": "."', tool_messages[1]["content"])

    def test_unknown_in_first_call_stops_the_sequence_without_second_effect(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.append", {"path": "b.txt", "content": "beta"}, "call-1"),
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-2"),
                ),
                finish_decision(),
            ]
        )
        client = FakeClient(
            root=self.ws, tools=SEQUENCE_TOOLS, unknown_tools=("fs.append",)
        )
        outcome, client, _lines = self.run_agent(provider, client=client)
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual([call[0] for call in client.calls], ["fs.append"])
        self.assertFalse((self.ws / "a.txt").exists(), "drugi krok nie moze sie wykonac")
        self.assertEqual([step.status for step in outcome.steps], ["unknown"])
        rows = self.steps(outcome.session_id)
        self.assertEqual([(row[1], row[2], row[3]) for row in rows], [(1, "fs.append", "proposed")])

    def test_more_than_eight_calls_fails_before_any_effect(self):
        decision = multi_decision(
            *[
                ("fs.write", {"path": "f{}.txt".format(i), "content": "x"}, "call-{}".format(i))
                for i in range(9)
            ]
        )
        outcome, client, lines = self.run_agent(StubProvider([decision]))
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertEqual(outcome.steps, [])
        self.assertEqual(self.steps(outcome.session_id), [])
        self.assertIn("limit to 8", outcome.reason)

    def test_crash_between_calls_keeps_done_then_unknown_for_proposed(self):
        # Stan po SIGKILL między krokami: pierwszy wywołanie `done`, drugie
        # `proposed` bez wyniku. Sekwencja nie powtarza appendu (at-most-once).
        session_id = "s-midcrash"
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        store.create_session(session_id, "dwa zapisy")
        first = {"path": "a.txt", "content": "alfa"}
        second = {"path": "b.txt", "content": "beta"}
        store.proposed(
            session_id, 1, "fs.write", json.dumps(first, ensure_ascii=False, sort_keys=True)
        )
        store.complete(
            session_id,
            1,
            json.dumps({"ok": True, "code": None, "bytes": 1, "output": {"path": "a.txt"}}),
        )
        store.proposed(
            session_id, 2, "fs.append", json.dumps(second, ensure_ascii=False, sort_keys=True)
        )
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", first, "call-1"),
                    ("fs.append", second, "call-2"),
                ),
                finish_decision(),
            ]
        )
        client = FakeClient(root=self.ws, tools=SEQUENCE_TOOLS)
        outcome, client, _lines = self.run_agent(
            provider, session_id=session_id, client=client
        )
        self.assertEqual(outcome.status, loop_mod.UNKNOWN)
        self.assertEqual(client.calls, [], "zaden krok nie moze sie wykonac")
        self.assertEqual([step.status for step in outcome.steps], ["done", "unknown"])
        rows = self.steps(session_id)
        self.assertEqual(
            [(row[1], row[2], row[3]) for row in rows],
            [(1, "fs.write", "done"), (2, "fs.append", "abandoned")],
        )
        self.assertFalse((self.ws / "b.txt").exists())

    def test_denied_second_call_keeps_first_effect_and_stops(self):
        profile = profiles_mod.Profile(
            name="p-ograniczony", tools=("fs.write",), memory="lite", skills=()
        )
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-1"),
                    ("fs.read", {"path": "a.txt"}, "call-2"),
                ),
                finish_decision(),
            ]
        )
        client = FakeClient(root=self.ws)
        outcome, client, _lines = self.run_agent(
            provider, profile=profile, client=client
        )
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertEqual([call[0] for call in client.calls], ["fs.write"])
        self.assertEqual([step.status for step in outcome.steps], ["done", "denied"])
        self.assertEqual([row[1] for row in self.steps(outcome.session_id)], [1])

    def test_call_id_must_be_non_empty_and_unique(self):
        for ids in (("dup", "dup"), ("dup", "")):
            with self.subTest(ids=ids):
                provider = StubProvider(
                    [
                        multi_decision(
                            ("fs.write", {"path": "a.txt", "content": "alfa"}, ids[0]),
                            ("fs.write", {"path": "b.txt", "content": "beta"}, ids[1]),
                        )
                    ]
                )
                client = FakeClient(root=self.ws)
                outcome, client, _lines = self.run_agent(provider, client=client)
                self.assertEqual(outcome.status, loop_mod.FAILED)
                self.assertEqual(client.calls, [])
                self.assertFalse((self.ws / "a.txt").exists())
                self.assertFalse((self.ws / "b.txt").exists())
                self.assertEqual(self.steps(outcome.session_id), [])
                self.assertIn("unikalnego 'id'", outcome.reason)

    def test_history_replays_both_calls_as_tool_messages(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-1"),
                    ("fs.write", {"path": "b.txt", "content": "beta"}, "call-2"),
                ),
                finish_decision(),
            ]
        )
        outcome, _client, _lines = self.run_agent(
            provider,
            client=FakeClient(root=self.ws),
            events=events_mod.EventStream(),
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        history = sessions_mod.load_history(self.ws, outcome.session_id)
        self.assertEqual(
            [m["role"] for m in history], ["user", "assistant", "tool", "tool"]
        )
        assistant = history[1]
        self.assertEqual(
            [call["id"] for call in assistant["tool_calls"]], ["call-1", "call-2"]
        )
        self.assertEqual(
            [message["tool_call_id"] for message in history[2:4]],
            ["call-1", "call-2"],
        )
        self.assertIn('"path": "a.txt"', history[2]["content"])
        self.assertIn('"path": "b.txt"', history[3]["content"])

    def test_budget_exhausted_by_pack_allows_one_finish_turn(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-1"),
                    ("fs.write", {"path": "b.txt", "content": "beta"}, "call-2"),
                ),
                finish_decision("oba pliki gotowe"),
            ]
        )
        client = FakeClient(root=self.ws)
        outcome, client, _lines = self.run_agent(
            provider, max_steps=2, client=client
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertIn("oba pliki gotowe", outcome.reason)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertEqual((self.ws / "b.txt").read_text(encoding="utf-8"), "beta")
        self.assertEqual(provider.calls[1][1], [], "tura finish bez prawa do narzedzi")
        self.assertEqual(len(self.steps(outcome.session_id)), 2)

    def test_budget_finish_turn_cannot_call_tools(self):
        provider = StubProvider(
            [
                multi_decision(
                    ("fs.write", {"path": "a.txt", "content": "alfa"}, "call-1"),
                    ("fs.write", {"path": "b.txt", "content": "beta"}, "call-2"),
                ),
                multi_decision(
                    ("fs.write", {"path": "c.txt", "content": "gamma"}, "call-3")
                ),
            ]
        )
        client = FakeClient(root=self.ws)
        outcome, client, _lines = self.run_agent(
            provider, max_steps=2, client=client
        )
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        self.assertEqual(provider.calls[1][1], [])
        self.assertFalse((self.ws / "c.txt").exists())
        self.assertEqual(len(client.calls), 2)
        self.assertEqual([row[1] for row in self.steps(outcome.session_id)], [1, 2])

    def test_resume_injects_history_before_the_new_task(self):
        # T8c: wznowiona sesja widzi poprzednie tury, zanim dostanie nowe
        # zadanie; system prompt zostaje na początku.
        history = [
            {"role": "user", "content": "wczesniejsze zadanie"},
            {"role": "assistant", "content": "wczesniejsza odpowiedz"},
        ]
        provider = StubProvider([finish_decision()])
        outcome, _client, _lines = self.run_agent(
            provider, task="nowe zadanie", history=history
        )
        self.assertEqual(outcome.status, loop_mod.DONE)
        messages = provider.calls[0][0]
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[1:3], history)
        self.assertEqual(messages[3], {"role": "user", "content": "nowe zadanie"})

    def test_budget_stops_before_extra_effect(self):
        decisions = [write_decision() for _ in range(4)]
        outcome, client, lines = self.run_agent(StubProvider(decisions), max_steps=2)
        self.assertEqual(outcome.status, loop_mod.FAILED_BUDGET)
        self.assertEqual(len(client.calls), 2)

    def test_provider_error_is_failed_without_effect(self):
        outcome, client, lines = self.run_agent(StubProvider([ProviderError("timeout")]))
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertIn("timeout", outcome.reason)

    def test_auth_error_before_first_step_propagates(self):
        with self.assertRaises(ProviderAuthError):
            self.run_agent(StubProvider([ProviderAuthError("401")]))
        self.assertEqual(self.steps(), [])

    def test_tool_outside_allowlist_is_denied_without_call(self):
        provider = StubProvider([Decision(tool="rm.rf", args={}, tool_call_id="c")])
        outcome, client, lines = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertEqual(outcome.steps[0].code, "DENIED")

    def test_system_prompt_has_persona_memory_profile_and_tools(self):
        (self.ws / "memory").mkdir()
        (self.ws / "memory" / "project.md").write_text(
            "PROJEKT-UNIKALNY", encoding="utf-8"
        )
        card = persona_mod.parse_card({"description": "Jestem kotem"})
        profile = profiles_mod.Profile(
            name="p-test", tools=("fs.write",), memory="lite", skills=("s1",)
        )
        provider = StubProvider([finish_decision()])
        self.run_agent(provider, profile=profile, card=card)
        system = provider.calls[0][0][0]
        self.assertEqual(system["role"], "system")
        self.assertIn("Jestem kotem", system["content"])
        self.assertIn("PROJEKT-UNIKALNY", system["content"])
        self.assertIn("PROFIL p-test", system["content"])
        self.assertIn("s1", system["content"])
        self.assertIn("fs.write", system["content"])

    def test_finish_without_tool_is_done(self):
        outcome, client, lines = self.run_agent(StubProvider([finish_decision("nic nie trzeba")]))
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(client.calls, [])
        self.assertEqual(outcome.steps, [])
        self.assertIn("nic nie trzeba", outcome.reason)

    def test_empty_finish_with_zero_steps_fails(self):
        outcome, client, lines = self.run_agent(StubProvider([finish_decision("")]))
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(client.calls, [])
        self.assertIn("bez tresci", outcome.reason)

    def test_auth_error_after_first_step_is_failed_not_raised(self):
        provider = StubProvider([write_decision(), ProviderAuthError("401")])
        outcome, client, lines = self.run_agent(provider)
        self.assertEqual(outcome.status, loop_mod.FAILED)
        self.assertEqual(len(client.calls), 1)
        self.assertIn("provider", outcome.reason)

    def test_redaction_covers_finish_args_thought_and_output(self):
        decisions = [
            Decision(
                tool="fs.write",
                args={"path": "a.txt", "content": KEY},
                thought="mysl " + KEY,
                tool_call_id="call-1",
            ),
            finish_decision("gotowe " + KEY),
        ]
        outcome, client, lines = self.run_agent(StubProvider(decisions))
        transcript = (self.ws / ".agent" / "transcripts" / (outcome.session_id + ".jsonl")).read_text(
            encoding="utf-8"
        )
        joined = "\n".join(lines)
        self.assertNotIn(KEY, joined)
        self.assertNotIn(KEY, transcript)
        self.assertNotIn(KEY, outcome.reason)
        self.assertIn(provider_mod.REDACTED, joined)
        self.assertIn("provider_decision", transcript)

    def test_replay_appends_tool_observation_to_history(self):
        store = store_mod.Store.for_workspace(self.ws)
        store.init()
        args = {"path": "a.txt", "content": "alfa"}
        args_json = json.dumps(args, ensure_ascii=False, sort_keys=True)
        store.create_session("s-replay", "zapisz a.txt")
        store.create_task("s-replay", "s-replay", "zapisz a.txt", "running")
        store.proposed("s-replay", 1, "fs.write", args_json)
        store.complete(
            "s-replay",
            1,
            json.dumps({"ok": True, "code": None, "bytes": 4, "output": {"replayed": True}}),
        )
        provider = StubProvider([write_decision(), finish_decision()])
        outcome, client, lines = self.run_agent(provider, session_id="s-replay")
        self.assertEqual(outcome.status, loop_mod.DONE)
        self.assertEqual(client.calls, [])
        self.assertEqual(outcome.steps[0].detail, "wynik z zapisanego kroku (replay)")
        messages = provider.calls[1][0]
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertIn("replayed", messages[-1]["content"])

    def test_fallback_json_decision_uses_user_observation(self):
        fallback = Decision(
            tool="fs.read",
            args={"path": "a.txt"},
            thought="czytam",
            content='{"tool":"fs.read","args":{"path":"a.txt"}}',
        )
        provider = StubProvider([fallback, finish_decision()])
        self.run_agent(provider)
        messages = provider.calls[1][0]
        self.assertEqual(messages[-2]["role"], "assistant")
        self.assertNotIn("tool_calls", messages[-2])
        self.assertEqual(messages[-1]["role"], "user")
        self.assertIn("[OBSERVATION]", messages[-1]["content"])


class ChildEnvTest(unittest.TestCase):
    def test_key_is_removed_from_child_environment(self):
        from ardntai_py.mcp import child_env

        env = child_env({"ARNDTAI_API_KEY": KEY, "PATH": "/bin"})
        self.assertNotIn("ARNDTAI_API_KEY", env)
        self.assertEqual(env["PATH"], "/bin")


class CliProviderTest(ServerCase):
    def test_openai_mode_writes_file_and_never_logs_key(self):
        require_binary(self)
        ws = workspace("ardntai-t10-")
        self.addCleanup(cleanup, ws)
        with tempfile.TemporaryDirectory() as tmp:
            auth = Path(tmp) / "auth.json"
            auth.write_text(
                json.dumps({"opencode-go": {"key": KEY}}), encoding="utf-8"
            )
            auth.chmod(0o600)
            env = host_env(
                ARNDTAI_BASE_URL=self.base,
                ARNDTAI_MODEL="m-test",
                ARNDTAI_AUTH_FILE=str(auth),
            )
            env.pop("ARNDTAI_API_KEY", None)
            self.server.replies = [
                (
                    200,
                    tool_call_payload(
                        content="mysl " + KEY,
                        args={"path": "a.txt", "content": "alfa"},
                    ),
                ),
                (
                    200,
                    {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "gotowe " + KEY,
                                }
                            }
                        ],
                        "usage": {"total_tokens": 12},
                    },
                ),
            ]
            result = run_host(
                [
                    "-w",
                    str(ws),
                    "--provider",
                    "openai",
                    "--max-steps",
                    "3",
                    "zapisz a.txt :: alfa",
                ],
                env=env,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DONE", result.stdout)
        self.assertEqual((ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        transcript = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ws / ".agent" / "transcripts").glob("*.jsonl")
        )
        self.assertIn("provider_decision", transcript)
        self.assertNotIn(KEY, result.stdout)
        self.assertNotIn(KEY, result.stderr)
        self.assertNotIn(KEY, transcript)
        self.assertIn("[REDACTED]", transcript)

    def test_cli_401_exits_2_without_effect(self):
        require_binary(self)
        ws = workspace("ardntai-t10-")
        self.addCleanup(cleanup, ws)
        self.reply(status=401, payload={"error": "bad key " + KEY})
        env = host_env(
            ARNDTAI_API_KEY=KEY,
            ARNDTAI_BASE_URL=self.base,
            ARNDTAI_MODEL="m-test",
        )
        result = run_host(
            ["-w", str(ws), "--provider", "openai", "zapisz a.txt :: alfa"],
            env=env,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("FAILED provider", result.stderr)
        self.assertNotIn(KEY, result.stderr)
        self.assertFalse((ws / "a.txt").exists())

    def test_cli_without_key_exits_2(self):
        require_binary(self)
        ws = workspace("ardntai-t10-")
        self.addCleanup(cleanup, ws)
        env = host_env(ARNDTAI_AUTH_FILE=str(ws / "missing-auth.json"))
        env.pop("ARNDTAI_API_KEY", None)
        result = run_host(
            ["-w", str(ws), "--provider", "openai", "zapisz a.txt :: alfa"],
            env=env,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("FAILED provider", result.stderr)
        self.assertFalse((ws / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
