"""Klient MCP: handshake, tools/list, walidacja schematem, kody błędów."""

from __future__ import annotations

import unittest

from util import WorkspaceCase, require_binary

from ardntai_py import mcp
from ardntai_py.mcp import McpClient, McpTransport, validate_arguments


class ValidationTest(unittest.TestCase):
    SCHEMA = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string", "maxLength": 5},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    }

    def test_valid_arguments_pass(self) -> None:
        self.assertEqual(validate_arguments(self.SCHEMA, {"path": "a", "content": "abc"}), [])

    def test_missing_required_is_reported(self) -> None:
        problems = validate_arguments(self.SCHEMA, {"path": "a"})
        self.assertEqual(len(problems), 1)
        self.assertIn("content", problems[0])

    def test_wrong_type_and_extra_property_are_reported(self) -> None:
        problems = validate_arguments(
            self.SCHEMA, {"path": 1, "content": "abc", "mode": "x"}
        )
        joined = "; ".join(problems)
        self.assertIn("path", joined)
        self.assertIn("mode", joined)

    def test_max_length_is_enforced(self) -> None:
        problems = validate_arguments(self.SCHEMA, {"path": "a", "content": "abcdef"})
        self.assertTrue(problems)
        self.assertIn("dluzsze", problems[0])

    def test_non_contract_versions_are_incompatible(self) -> None:
        self.assertTrue(mcp.contract_compatible("0.1", "0.2"))
        self.assertTrue(mcp.contract_compatible("0.2", "0.1"))
        self.assertFalse(mcp.contract_compatible("1.0", "0.2"))
        self.assertFalse(mcp.contract_compatible("", "0.2"))


class LiveClientTest(WorkspaceCase):
    def test_handshake_lists_tools_with_schemas(self) -> None:
        binary = require_binary(self)
        with McpClient.spawn(self.ws, binary) as client:
            # T11: kontrakt perimetru to 0.6 (0.5 z T25 jako baza); host akceptuje 0.x po majorze.
            self.assertIn(client.contract_version, ("0.1", "0.2", "0.3", "0.4", "0.5", "0.6"))
            # T3b: host zawsze prosi perimetr o tryb bezstanowy.
            self.assertIn("--stateless", client._proc.args)
            tools = client.list_tools()
            self.assertEqual(
                sorted(tools),
                [
                    "fs.append",
                    "fs.list",
                    "fs.read",
                    "fs.write",
                    "memory.ingest",
                    "notify.send",
                    "shell.exec",
                    "skill.load",
                    "web.fetch",
                ],
            )
            for name, spec in tools.items():
                self.assertIsInstance(spec["inputSchema"], dict, name)
                self.assertEqual(spec["inputSchema"].get("type"), "object", name)

    def test_stateless_perimeter_creates_no_state_database(self) -> None:
        binary = require_binary(self)
        with McpClient.spawn(self.ws, binary, stateless=True) as client:
            client.list_tools()
        self.assertFalse(
            (self.ws / ".agent" / "state.db").exists(),
            "--stateless nie moze utworzyc state.db po stronie perimetru",
        )

    def test_old_perimeter_without_stateless_fails_with_clear_error(self) -> None:
        # Perimetr 0.1/0.2 nie zna `--stateless`: ma się to skończyć jednym,
        # czytelnym komunikatem o wymogu 0.3+, nie cichym wyjątkiem.
        fake = self.ws / "old-perimeter"
        fake.write_text(
            "#!/bin/sh\n"
            "echo 'error: unexpected argument --stateless' >&2\n"
            "exit 2\n",
            encoding="utf-8",
        )
        fake.chmod(0o755)
        with self.assertRaises(McpTransport) as caught:
            McpClient.spawn(self.ws, fake)
        message = str(caught.exception)
        self.assertIn("0.3+", message)
        self.assertIn("--stateless", message)

    def test_missing_file_returns_not_found_without_exception(self) -> None:
        binary = require_binary(self)
        with McpClient.spawn(self.ws, binary) as client:
            result = client.call(
                "fs.read", {"path": "brak.txt"},
                task_id="t", session_id="s", step_id=1,
            )
            self.assertFalse(result.ok)
            self.assertEqual(result.code, "NOT_FOUND")
            self.assertIn("NOT_FOUND", result.summary())

    def test_write_then_read_over_stdio(self) -> None:
        binary = require_binary(self)
        with McpClient.spawn(self.ws, binary) as client:
            written = client.call(
                "fs.write", {"path": "a.txt", "content": "alfa"},
                task_id="t", session_id="s", step_id=1,
            )
            self.assertTrue(written.ok, written.summary())
            self.assertEqual(written.bytes, 4)
            read = client.call(
                "fs.read", {"path": "a.txt"},
                task_id="t", session_id="s", step_id=2,
            )
            self.assertTrue(read.ok, read.summary())
            self.assertEqual(read.output["content"], "alfa")
            self.assertEqual(read.output["size"], 4)

    def test_shutdown_is_clean_and_repeated_calls_work(self) -> None:
        binary = require_binary(self)
        client = McpClient.spawn(self.ws, binary)
        client.shutdown()
        client.shutdown()  # idempotentne

    def test_nonzero_step_id_is_required_by_the_core(self) -> None:
        """Kontrakt wymaga koperty; klient zawsze ją wysyła (tu: step 7).

        T3b: `--stateless` nie zapisuje `steps` — koperta jest walidowana,
        a wiersz stanu należy do hosta, nie do perimetru.
        """
        binary = require_binary(self)
        with McpClient.spawn(self.ws, binary) as client:
            result = client.call(
                "fs.write", {"path": "b.txt", "content": "x"},
                task_id="task-1", session_id="s-1", step_id=7,
            )
            self.assertTrue(result.ok, result.summary())
        self.assertEqual((self.ws / "b.txt").read_text(encoding="utf-8"), "x")
        self.assertFalse((self.ws / ".agent" / "state.db").exists())


if __name__ == "__main__":
    unittest.main()
