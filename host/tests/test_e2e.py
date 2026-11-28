"""End-to-end: jedno zadanie przez prawdziwy perimetr MCP."""

from __future__ import annotations

import json
import unittest

from util import WorkspaceCase, require_binary, run_host


class EndToEndTest(WorkspaceCase):
    def test_write_then_read_is_done_and_persisted(self) -> None:
        require_binary(self)
        result = run_host(["-w", str(self.ws), "write a.txt :: alfa; read a.txt"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("DONE", result.stdout)
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        self.assertIn("fs.write ok=True bytes=4", result.stdout)
        self.assertIn("fs.read ok=True bytes=4", result.stdout)

        session = [
            line.split("SESSION ", 1)[1].strip()
            for line in result.stdout.splitlines()
            if line.startswith("SESSION ")
        ][0]

        rows = self.steps(session)
        self.assertEqual([(r[1], r[2], r[3]) for r in rows], [(1, "fs.write", "done"), (2, "fs.read", "done")])
        # T3b: `--stateless` znaczy dokładnie jeden wiersz `steps` na krok.
        self.assertEqual(len(rows), 2, "jeden krok = jeden wiersz, bez wierszy perimetru")
        self.assertEqual(
            [r[0] for r in self.steps()],
            [session, session],
            "zero fantomowych sesji (m.in. `#core`/`task='mcp'`)",
        )
        with self.db() as conn:
            sessions = conn.execute("SELECT id, task FROM sessions ORDER BY id").fetchall()
        self.assertEqual([row[0] for row in sessions], [session])
        self.assertNotEqual(sessions[0][1].strip().lower(), "mcp")
        # Wynik odczytu jest zapisany w stanie, nie tylko wypisany.
        read_output = json.loads(rows[1][4])["output"]
        self.assertEqual(read_output["content"], "alfa")
        self.assertEqual(self.task_status(session), "done")

        # Transkrypt JSONL jest eksportem tej samej prawdy.
        transcript = self.ws / ".agent" / "transcripts" / (session + ".jsonl")
        kinds = [json.loads(line)["kind"] for line in transcript.read_text().splitlines()]
        self.assertIn("task_start", kinds)
        self.assertIn("tool_result", kinds)
        self.assertIn("task_end", kinds)

    def test_budget_gate_refuses_second_step(self) -> None:
        require_binary(self)
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--max-steps",
                "1",
                "write a.txt :: alfa; write b.txt :: beta",
            ]
        )
        self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
        self.assertIn("FAILED_BUDGET", result.stdout)
        self.assertTrue((self.ws / "a.txt").exists())
        self.assertFalse((self.ws / "b.txt").exists())

    def test_unknown_verb_never_touches_the_core(self) -> None:
        require_binary(self)
        result = run_host(["-w", str(self.ws), "deploy prod"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("FAILED plan", result.stderr)
        self.assertFalse((self.ws / ".agent" / "state.db").exists(), "plan nie może tworzyć stanu")


if __name__ == "__main__":
    unittest.main()
