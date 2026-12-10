"""Hill-climb do progu (T23, #28): proba -> ocena -> poprawka, max N prob.

Testy in-process uzywaja atrapy MCP zapisujacej do workspace (jak
`test_gates.FakeClient`); tylko testy CLI wymagaja zbudowanej binarki.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from util import WorkspaceCase, host_env, require_binary, run_host

from ardntai_py import hillclimb as hill_mod
from ardntai_py import events as events_mod
from ardntai_py import loop as loop_mod
from ardntai_py.mcp import ToolResult

TOOLS = {
    "fs.read": {
        "description": "read",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"path": "x"}},
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    "fs.write": {
        "description": "write",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"x"}, "content": {"y"}},
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
}


class FakeClient:
    """Atrapa MCP: `fs.write` zapisuje do workspace, reszta jest stala."""

    contract_version = "0.1"

    def __init__(self, workspace: Path, writer=None) -> None:
        self.workspace = Path(workspace)
        self.calls: list[tuple] = []
        self.writer = writer

    def list_tools(self):
        return TOOLS

    def call(self, name, args, *, task_id, session_id, step_id, timeout=None):
        self.calls.append((name, dict(args), session_id, step_id))
        if name == "fs.write":
            content = args["content"]
            if self.writer is not None:
                content = self.writer(args, len(self.calls))
            (self.workspace / args["path"]).write_text(content, encoding="utf-8")
            return ToolResult(
                ok=True, output={"bytes_written": len(content.encode())},
                bytes=len(content.encode()),
            )
        return ToolResult(ok=True, output={"content": "x", "size": 1}, bytes=1)

    def shutdown(self):
        pass


def run_plan(case: WorkspaceCase, task: str, criterion=None, max_attempts: int = 3,
             client=None, events=None):
    client = client or FakeClient(case.ws)
    # Strumien bez stdout: eventy (m.in. `hillclimb_attempt`) trafiaja do
    # transkryptu przez bindowanie (T12), jak na sciezce CLI.
    if events is None:
        events = events_mod.EventStream(None)
    return loop_mod.run_task(
        task,
        case.ws,
        client=client,
        plan=loop_mod.compile_plan(task),
        out=lambda line: None,
        events=events,
        criterion=criterion,
        max_attempts=max_attempts,
    )


def transcript_events(case: WorkspaceCase, session_id: str) -> list[dict]:
    lines = (
        case.ws / ".agent" / "transcripts" / (session_id + ".jsonl")
    ).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


class RunUnitTest(unittest.TestCase):
    def test_pass_first_attempt(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            seen = []

            def attempt(n: int) -> None:
                seen.append(n)
                (base / "a.txt").write_text("alfa", encoding="utf-8")

            result = hill_mod.run(
                hill_mod.file_contains(base, "a.txt", "alfa"), attempt, 3
            )
        self.assertTrue(result.passed)
        self.assertEqual([r.attempt for r in result.attempts], [1])
        self.assertEqual(seen, [1])
        self.assertEqual(result.attempts[0].score, 1.0)

    def test_pass_on_third_attempt(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            def attempt(n: int) -> None:
                (base / "a.txt").write_text(
                    "alfa" if n >= 3 else "nie to", encoding="utf-8"
                )

            seen = []
            result = hill_mod.run(
                hill_mod.file_contains(base, "a.txt", "alfa"),
                attempt,
                5,
                on_attempt=lambda r: seen.append((r.attempt, r.score)),
            )
        self.assertTrue(result.passed)
        self.assertEqual(result.tries, 3)
        self.assertEqual([s for _, s in seen], [0.0, 0.0, 1.0])

    def test_fail_after_n_attempts(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            calls = []

            def attempt(n: int) -> None:
                calls.append(n)
                (base / "a.txt").write_text("ciagle zle", encoding="utf-8")

            result = hill_mod.run(
                hill_mod.file_contains(base, "a.txt", "alfa"), attempt, 4
            )
        self.assertFalse(result.passed)
        self.assertEqual(calls, [1, 2, 3, 4])
        self.assertEqual(result.tries, 4)
        self.assertEqual(result.last_score, 0.0)

    def test_max_attempts_one(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            calls = []
            result = hill_mod.run(
                hill_mod.file_contains(base, "a.txt", "alfa"),
                lambda n: calls.append(n),
                1,
            )
        self.assertFalse(result.passed)
        self.assertEqual(calls, [1])

    def test_attempt_exception_propagates(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            def attempt(n: int) -> None:
                raise RuntimeError("boom {}".format(n))

            with self.assertRaises(RuntimeError):
                hill_mod.run(
                    hill_mod.file_contains(base, "a.txt", "alfa"), attempt, 3
                )

    def test_max_attempts_zero_is_value_error(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with self.assertRaises(ValueError):
                hill_mod.run(
                    hill_mod.file_contains(base, "a.txt", "alfa"),
                    lambda n: None,
                    0,
                )


class CriteriaTest(unittest.TestCase):
    def test_file_matches(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "a.txt").write_text("alfa-123", encoding="utf-8")
            ok = hill_mod.file_matches(base, "a.txt", r"^alfa-\d+$").evaluate()
            self.assertTrue(ok.passed)
            self.assertEqual(ok.score, 1.0)
            bad = hill_mod.file_matches(base, "a.txt", r"^beta").evaluate()
            self.assertFalse(bad.passed)
            self.assertEqual(bad.score, 0.0)

    def test_bad_regex_is_criterion_error(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(hill_mod.CriterionError):
                hill_mod.file_matches(Path(tmp), "a.txt", "([")

    def test_missing_file_scores_zero(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            result = hill_mod.file_contains(Path(tmp), "nie-ma.txt", "x").evaluate()
            self.assertFalse(result.passed)
            self.assertEqual(result.score, 0.0)

    def test_all_and_any(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "a.txt").write_text("alfa", encoding="utf-8")
            yes = hill_mod.file_contains(base, "a.txt", "alfa")
            no = hill_mod.file_contains(base, "a.txt", "beta")
            both = hill_mod.all_of(yes, no).evaluate()
            self.assertFalse(both.passed)
            self.assertEqual(both.score, 0.5)
            either = hill_mod.any_of(yes, no).evaluate()
            self.assertTrue(either.passed)
            self.assertEqual(either.score, 1.0)
            self.assertTrue(hill_mod.all_of(yes, yes).evaluate().passed)
            self.assertFalse(hill_mod.any_of(no, no).evaluate().passed)


class ParseTest(unittest.TestCase):
    def test_parse_single_specs(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "a.txt").write_text("alfa beta", encoding="utf-8")
            self.assertTrue(
                hill_mod.parse_criterion("file_contains:a.txt:alfa", base).evaluate().passed
            )
            self.assertTrue(
                hill_mod.parse_criterion(r"file_matches:a.txt:^alfa \w+$", base)
                .evaluate()
                .passed
            )
            combo = hill_mod.parse_criterion(
                "all(file_contains:a.txt:alfa;file_matches:a.txt:beta)", base
            )
            self.assertTrue(combo.evaluate().passed)
            either = hill_mod.parse_criterion(
                "any(file_contains:a.txt:nie-ma;file_contains:a.txt:alfa)", base
            )
            self.assertTrue(either.evaluate().passed)

    def test_parse_errors(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for spec in ("", "blah", "file_contains", "file_contains::x",
                         "file_contains:a.txt", "nieznane:a.txt:x",
                         "file_matches:a.txt:([", "all(", "all()",
                         "all(file_contains:a.txt:x", "any()"):
                with self.assertRaises(hill_mod.CriterionError, msg=spec):
                    hill_mod.parse_criterion(spec, base)

    def test_containment_rejects_absolute_and_escape(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for bad in ("/etc/shadow", "/tmp/x", "../ucieczka.txt", "a/../../x"):
                with self.assertRaises(hill_mod.CriterionError, msg=bad):
                    hill_mod.parse_criterion(
                        "file_contains:{}:x".format(bad), base
                    )
                with self.assertRaises(hill_mod.CriterionError, msg=bad):
                    hill_mod.parse_criterion(
                        r"file_matches:{}:^x$".format(bad), base
                    )
            # Legalne: w workspace i `..` zawarte w srodku.
            (base / "sub").mkdir()
            (base / "sub" / "a.txt").write_text("x", encoding="utf-8")
            ok = hill_mod.parse_criterion("file_contains:sub/../sub/a.txt:x", base)
            self.assertTrue(ok.evaluate().passed)

    def test_eval_cap_and_redos_guards(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            big = base / "big.bin"
            big.write_bytes(b"z" * (2 * 1024 * 1024))
            result = hill_mod.file_contains(base, "big.bin", "z").evaluate()
            self.assertFalse(result.passed)
            self.assertIn("1 MB", result.detail)
            result = hill_mod.file_matches(base, "big.bin", "z").evaluate()
            self.assertFalse(result.passed)
            with self.assertRaises(hill_mod.CriterionError):
                hill_mod.file_matches(base, "a.txt", "x" * 201)
            # Klasyczny wykladniczy backtracking: odrzut w konstrukcji,
            # wiec test nie ma szans sie zawiesic.
            with self.assertRaises(hill_mod.CriterionError):
                hill_mod.file_matches(base, "a.txt", "(a+)+$")
            with self.assertRaises(hill_mod.CriterionError):
                hill_mod.file_matches(base, "a.txt", "(a{2,4})*b")
            # Zwykle grupy z kwantyfikatorem na zewnatrz dzialaja.
            (base / "a.txt").write_text("ababx", encoding="utf-8")
            self.assertTrue(
                hill_mod.file_matches(base, "a.txt", r"(ab)+x").evaluate().passed
            )

    def test_split_handles_escaped_semicolon_and_nesting(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "a.txt").write_text("a;b", encoding="utf-8")
            combo = hill_mod.parse_criterion(
                r"all(file_matches:a.txt:a\;b;file_contains:a.txt:a\;b)", base
            )
            self.assertTrue(combo.evaluate().passed)
            nested = hill_mod.parse_criterion(
                "all(any(file_contains:a.txt:nie-ma;file_contains:a.txt:a\\;b);"
                "file_matches:a.txt:b$)",
                base,
            )
            self.assertTrue(nested.evaluate().passed)
            with self.assertRaises(hill_mod.CriterionError):
                hill_mod.parse_criterion(
                    "all(file_matches:a.txt:(a;file_contains:a.txt:x)", base
                )

    def test_parse_criteria_combines_with_all(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertIsNone(hill_mod.parse_criteria(None, base))
            self.assertIsNone(hill_mod.parse_criteria([], base))
            single = hill_mod.parse_criteria(["file_contains:a.txt:x"], base)
            self.assertEqual(single.name, "file_contains:a.txt")
            multi = hill_mod.parse_criteria(
                ["file_contains:a.txt:x", "file_contains:b.txt:y"], base
            )
            self.assertTrue(multi.name.startswith("all("))


class LoopHillClimbTest(WorkspaceCase):
    def test_pass_first_attempt_done_and_logged(self) -> None:
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = run_plan(self, "write a.txt :: alfa", criterion, 3)
        self.assertEqual(outcome.status, "DONE")
        self.assertIn("hill-climb", outcome.reason)
        self.assertIn("1/3", outcome.reason)
        events = transcript_events(self, outcome.session_id)
        scored = [e for e in events if e.get("kind") == "hillclimb_attempt"]
        self.assertEqual(len(scored), 1)
        self.assertEqual(scored[0]["attempt"], 1)
        self.assertEqual(scored[0]["score"], 1.0)
        self.assertTrue(scored[0]["passed"])
        self.assertEqual(len(self.steps(outcome.session_id)), 1)

    def test_pass_second_attempt_journal_grows(self) -> None:
        # Pierwsze `fs.write` pisze zla tresc, kolejne juz dobra.
        def writer(args, call_no):
            return args["content"] if call_no > 1 else "zla tresc"

        client = FakeClient(self.ws, writer=writer)
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = run_plan(self, "write a.txt :: alfa", criterion, 3, client)
        self.assertEqual(outcome.status, "DONE")
        self.assertIn("2/3", outcome.reason)
        events = transcript_events(self, outcome.session_id)
        scored = [e for e in events if e.get("kind") == "hillclimb_attempt"]
        self.assertEqual([e["attempt"] for e in scored], [1, 2])
        self.assertEqual([e["score"] for e in scored], [0.0, 1.0])
        rows = self.steps(outcome.session_id)
        self.assertEqual([r[1] for r in rows], [1, 2])
        self.assertTrue(all(r[3] == "done" for r in rows))
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")

    def test_fail_after_n_attempts_failed(self) -> None:
        client = FakeClient(self.ws, writer=lambda args, n: "ciagle zle")
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = run_plan(self, "write a.txt :: alfa", criterion, 3, client)
        self.assertEqual(outcome.status, "FAILED")
        self.assertIn("3 probach", outcome.reason)
        self.assertEqual(outcome.exit_code, 4)
        events = transcript_events(self, outcome.session_id)
        scored = [e for e in events if e.get("kind") == "hillclimb_attempt"]
        self.assertEqual(len(scored), 3)
        rows = self.steps(outcome.session_id)
        self.assertEqual(len(rows), 3)
        # Nieudane proby nie kasuja plikow — slad pierwszej proby zostaje.
        self.assertTrue((self.ws / "a.txt").is_file())

    def test_no_criterion_single_attempt_unchanged(self) -> None:
        outcome = run_plan(self, "write a.txt :: alfa; read a.txt")
        self.assertEqual(outcome.status, "DONE")
        self.assertEqual(len(self.steps(outcome.session_id)), 2)
        events = transcript_events(self, outcome.session_id)
        self.assertFalse(
            [e for e in events if e.get("kind") == "hillclimb_attempt"]
        )

    def test_hard_plan_error_stops_without_eating_attempts(self) -> None:
        client = FakeClient(self.ws)
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = loop_mod.run_task(
            "write a.txt :: alfa",
            self.ws,
            client=client,
            plan=[loop_mod.Action("nie.ma", {})],
            out=lambda line: None,
            events=events_mod.EventStream(None),
            criterion=criterion,
            max_attempts=3,
        )
        self.assertEqual(outcome.status, "FAILED")
        self.assertIn("przerwana", outcome.reason)
        self.assertEqual(len(client.calls), 0)
        events = transcript_events(self, outcome.session_id)
        self.assertFalse(
            [e for e in events if e.get("kind") == "hillclimb_attempt"]
        )

    def test_pass_does_not_mask_plan_error(self) -> None:
        # Plik juz spelnia kryterium, ale plan pada na bramce: wynik to
        # FAILED, a ocena w ogole sie nie odbywa (zero `hillclimb_attempt`).
        (self.ws / "a.txt").write_text("alfa", encoding="utf-8")
        client = FakeClient(self.ws)
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = loop_mod.run_task(
            "write a.txt :: alfa",
            self.ws,
            client=client,
            plan=[loop_mod.Action("nie.ma", {})],
            out=lambda line: None,
            events=events_mod.EventStream(None),
            criterion=criterion,
            max_attempts=3,
        )
        self.assertEqual(outcome.status, "FAILED")
        self.assertIn("nie ocenione", outcome.reason)
        events = transcript_events(self, outcome.session_id)
        self.assertFalse(
            [e for e in events if e.get("kind") == "hillclimb_attempt"]
        )

    def test_budget_counts_steps_across_attempts(self) -> None:
        client = FakeClient(self.ws, writer=lambda args, n: "ciagle zle")
        criterion = hill_mod.file_contains(self.ws, "a.txt", "alfa")
        outcome = loop_mod.run_task(
            "write a.txt :: alfa",
            self.ws,
            client=client,
            plan=loop_mod.compile_plan("write a.txt :: alfa"),
            max_steps=2,
            out=lambda line: None,
            criterion=criterion,
            max_attempts=5,
        )
        self.assertEqual(outcome.status, "FAILED_BUDGET")
        self.assertLessEqual(len(client.calls), 2)


class CliHillClimbTest(WorkspaceCase):
    def test_cli_pass_with_criterion(self) -> None:
        require_binary(self)
        proc = run_host(
            [
                "-w", str(self.ws),
                "--criterion", "file_contains:a.txt:alfa",
                "--max-attempts", "3",
                "write a.txt :: alfa",
            ],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DONE", proc.stdout + proc.stderr)

    def test_cli_fail_after_attempts(self) -> None:
        require_binary(self)
        proc = run_host(
            [
                "-w", str(self.ws),
                "--criterion", "file_contains:a.txt:alfa",
                "--max-attempts", "2",
                "write a.txt :: zla",
            ],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 4, proc.stderr)
        self.assertFalse((self.ws / "a.txt").read_text(encoding="utf-8").find("alfa") >= 0)

    def test_cli_containment_is_usage_error_without_state(self) -> None:
        require_binary(self)
        for spec in ("file_contains:/etc/shadow:x", "file_contains:../ucieczka:x"):
            proc = run_host(
                ["-w", str(self.ws), "--criterion", spec, "write a.txt :: x"],
                env=host_env(),
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertIn("workspace", proc.stderr)
        # Parsowanie pada przed spawnem perimetru: zero stanu, zero odczytu.
        self.assertFalse((self.ws / ".agent").exists())

    def test_cli_max_attempts_one_fails_after_single_try(self) -> None:
        require_binary(self)
        proc = run_host(
            [
                "-w", str(self.ws),
                "--criterion", "file_contains:a.txt:alfa",
                "--max-attempts", "1",
                "write a.txt :: zla",
            ],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 4, proc.stderr)
        lines = (
            self.ws / ".agent" / "transcripts"
        ).glob("*.jsonl")
        scored = [
            json.loads(line)
            for path in lines
            for line in path.read_text(encoding="utf-8").splitlines()
            if json.loads(line).get("kind") == "hillclimb_attempt"
        ]
        self.assertEqual(len(scored), 1)

    def test_cli_bad_criterion_is_usage_error(self) -> None:
        require_binary(self)
        proc = run_host(
            ["-w", str(self.ws), "--criterion", "blah", "write a.txt :: x"],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("criterion", proc.stderr)

    def test_cli_bad_max_attempts_is_usage_error(self) -> None:
        require_binary(self)
        proc = run_host(
            ["-w", str(self.ws), "--max-attempts", "0", "write a.txt :: x"],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_cli_tick_rejects_criterion(self) -> None:
        require_binary(self)
        proc = run_host(
            ["-w", str(self.ws), "--tick", "--criterion", "file_contains:a.txt:x"],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)


if __name__ == "__main__":
    unittest.main()
