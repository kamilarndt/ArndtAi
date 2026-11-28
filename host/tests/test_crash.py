"""SIGKILL w środku efektu: `unknown`, zero duplikatu, brak powtórzenia."""

from __future__ import annotations

import signal
import unittest

from util import WorkspaceCase, host_env, require_binary, run_host


class CrashRecoveryTest(WorkspaceCase):
    def _crash(self, task: str):
        require_binary(self)
        env = host_env(ARNDTAI_TEST_CRASH_AFTER_EFFECT="1")
        result = run_host(["-w", str(self.ws), task], env=env)
        # Host ginie od SIGKILL po efekcie, przed zapisem `done`.
        self.assertEqual(result.returncode, -signal.SIGKILL, result.stdout + result.stderr)
        return result

    def _session(self) -> str:
        return (self.ws / ".agent" / "resume").read_text(encoding="utf-8").strip()

    def test_resume_reports_unknown_and_does_not_repeat_the_append(self) -> None:
        self._crash("append a.txt :: alfa")
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")

        session = self._session()
        rows = self.steps(session)
        self.assertEqual([(r[1], r[2], r[3]) for r in rows], [(1, "fs.append", "proposed")])
        # T3b: perimetr `--stateless` nie dopisał własnej bramki.
        self.assertEqual(len(self.steps()), 1, "jeden wiersz na krok, bez wiersza perimetru")

        result = run_host(["-w", str(self.ws), "--resume"])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("UNKNOWN", result.stdout)
        self.assertNotIn("DONE", result.stdout)

        # Dowód braku duplikatu: nadal dokładnie jeden `alfa`.
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        rows = self.steps(session)
        self.assertEqual([r[3] for r in rows], ["abandoned"])
        self.assertEqual(len(rows), 1, "krok nie może się zdublować")
        self.assertEqual(self.task_status(session), "unknown")

    def test_next_run_reports_unknown_for_the_orphan_and_does_new_work(self) -> None:
        self._crash("append a.txt :: alfa")
        session = self._session()

        result = run_host(["-w", str(self.ws), "write b.txt :: beta"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UNKNOWN session={}".format(session), result.stdout)
        self.assertIn("DONE", result.stdout)
        self.assertEqual((self.ws / "b.txt").read_text(encoding="utf-8"), "beta")
        self.assertEqual(
            (self.ws / "a.txt").read_text(encoding="utf-8"),
            "alfa",
            "odzyskany krok nie może zostać powtórzony",
        )
        self.assertEqual(self.task_status(session), "unknown")


if __name__ == "__main__":
    unittest.main()
