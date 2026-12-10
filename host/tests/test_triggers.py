"""Testy źródeł zdarzeń (T20, #25): inbox, watch, dedupe, strażnik, redakcja.

Bez sieci: inbox i watch to pliki lokalne, `--provider mock`, decyzje
deterministyczne. Testy `--run` wymagają binarki perimetru (jak reszta
e2e hosta; `SkipTest` bez niej).
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

HOST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST))

from ardntai_py import triggers as triggers_mod  # noqa: E402
from util import WorkspaceCase, host_env, require_binary, run_host  # noqa: E402


def _inbox(ws: Path, name: str, payload: dict | str) -> Path:
    directory = ws / ".agent" / "inbox"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _transcript_lines(ws: Path, session_id: str) -> list[dict]:
    path = ws / ".agent" / "transcripts" / (session_id + ".jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _sessions(ws: Path) -> list[str]:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(str(ws / ".agent" / "state.db"))) as conn:
        return [
            row[0]
            for row in conn.execute("SELECT id FROM sessions ORDER BY rowid").fetchall()
        ]


class CollectTest(WorkspaceCase):
    def test_inbox_collects_valid_json(self) -> None:
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa", "source": "test"})
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(len(scan.candidates), 1)
        self.assertEqual(scan.candidates[0].source, "inbox:a.json")
        self.assertEqual(scan.candidates[0].task, "write a.txt :: alfa")
        self.assertEqual(scan.bad_files, [])

    def test_bad_json_is_reported_not_raised(self) -> None:
        _inbox(self.ws, "zla.json", "{nie json")
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(scan.candidates, [])
        self.assertEqual(len(scan.bad_files), 1)
        self.assertIn("zly JSON", scan.bad_files[0][1])

    def test_missing_task_is_reported_not_raised(self) -> None:
        _inbox(self.ws, "pusta.json", {"source": "test"})
        _inbox(self.ws, "tab.json", [1, 2])
        scan = triggers_mod.collect(self.ws)
        self.assertEqual(scan.candidates, [])
        self.assertEqual(len(scan.bad_files), 2)

    def test_watch_matches_regex_from_saved_offset(self) -> None:
        log = self.ws / "app.log"
        log.write_text("start\nALARM: cos\ninny\n", encoding="utf-8")
        scan = triggers_mod.collect(self.ws, watch=log, match="ALARM")
        self.assertEqual([c.task for c in scan.candidates], ["ALARM: cos"])

    def test_bad_regex_is_a_clear_error(self) -> None:
        log = self.ws / "app.log"
        log.write_text("x\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            triggers_mod.collect(self.ws, watch=log, match="([a")


class DryRunCliTest(WorkspaceCase):
    def test_no_sources_exit_0_without_agent(self) -> None:
        proc = run_host(["-w", str(self.ws), "--events"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("brak", proc.stdout.lower())
        self.assertFalse((self.ws / ".agent").exists())

    def test_dry_run_lists_hits_and_creates_nothing(self) -> None:
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa"})
        proc = run_host(["-w", str(self.ws), "--events"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("HIT inbox:a.json", proc.stdout)
        # Dry-run nie rusza inboxu ani stanu.
        self.assertTrue((self.ws / ".agent" / "inbox" / "a.json").is_file())
        self.assertFalse((self.ws / ".agent" / "events.json").exists())
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_watch_requires_match(self) -> None:
        proc = run_host(["-w", str(self.ws), "--events", "--watch", "x"])
        self.assertEqual(proc.returncode, 2)
        proc = run_host(
            ["-w", str(self.ws), "--events", "--watch", "x", "--match", "([a"]
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)


class SecurityTest(WorkspaceCase):
    def test_watch_outside_workspace_is_rejected(self) -> None:
        outside = Path("/tmp/poza-ws-t20.log")
        outside.write_text("write a.txt :: alfa\n", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        for target in (str(outside), "/etc/hostname"):
            proc = run_host(
                ["-w", str(self.ws), "--events",
                 "--watch", target, "--match", ".*"]
            )
            self.assertEqual(proc.returncode, 2, proc.stderr)
        # Zero odczytu: brak sesji, brak logu, brak stanu.
        self.assertFalse((self.ws / ".agent" / "state.db").exists())
        self.assertFalse((self.ws / ".agent" / "events.log").exists())

    def test_watch_dotdot_escape_is_rejected(self) -> None:
        evil = self.ws.parent / "evil-t20.log"
        evil.write_text("write a.txt :: alfa\n", encoding="utf-8")
        self.addCleanup(lambda: evil.unlink(missing_ok=True))
        proc = run_host(
            ["-w", str(self.ws), "--events",
             "--watch", "../evil-t20.log", "--match", ".*"]
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertFalse((self.ws / "a.txt").exists())

    def test_scan_cap_truncates_big_file(self) -> None:
        require_binary(self)
        log = self.ws / "big.log"
        with open(log, "wb") as handle:
            handle.truncate(5 * 1024 * 1024)
            handle.seek(5 * 1024 * 1024 - 100)
            handle.write(b"write big.txt :: alarm\n")
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run",
             "--watch", str(log), "--match", "alarm"],
            env=host_env(),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("truncated", proc.stdout)
        self.assertIn("FIRE watch:big.log", proc.stdout)
        self.assertEqual((self.ws / "big.txt").read_text(encoding="utf-8"), "alarm")

    def test_long_pattern_is_rejected_and_evil_pattern_completes(self) -> None:
        log = self.ws / "app.log"
        log.write_text("aaa\n", encoding="utf-8")
        proc = run_host(
            ["-w", str(self.ws), "--events",
             "--watch", str(log), "--match", "x" * 201]
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        # `(a+)+$` na krotkich liniach nie wiesza skanu (limit czasu w run_host).
        proc = run_host(
            ["-w", str(self.ws), "--events",
             "--watch", str(log), "--match", "(a+)+$"]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_lock_second_run_is_locked(self) -> None:
        self.assertTrue(triggers_mod.acquire_lock(self.ws))
        try:
            self.assertFalse(triggers_mod.acquire_lock(self.ws))
        finally:
            triggers_mod.release_lock(self.ws)
        self.assertTrue(triggers_mod.acquire_lock(self.ws))
        triggers_mod.release_lock(self.ws)
        # CLI: zastany lock z zywym pidem → zero spawnów.
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa"})
        (self.ws / ".agent" / "events.lock").write_text(
            str(os.getpid()), encoding="utf-8"
        )
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("locked", proc.stdout)
        self.assertTrue((self.ws / ".agent" / "inbox" / "a.json").is_file())
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_inbox_symlink_is_rejected(self) -> None:
        require_binary(self)
        outside = self.ws.parent / "sekret-t20.txt"
        outside.write_text("sekret", encoding="utf-8")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        link = self.ws / ".agent" / "inbox"
        link.mkdir(parents=True, exist_ok=True)
        os.symlink(outside, link / "link.json")
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(
            (self.ws / ".agent" / "inbox" / "failed" / "link.json").is_symlink()
        )
        log = (self.ws / ".agent" / "events.log").read_text(encoding="utf-8")
        self.assertIn("symlink", log)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())
        self.assertEqual(outside.read_text(encoding="utf-8"), "sekret")

    def test_inbox_subdir_is_ignored(self) -> None:
        sub = self.ws / ".agent" / "inbox" / "sub"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "evil.json").write_text(
            json.dumps({"task": "write evil.txt :: x"}), encoding="utf-8"
        )
        proc = run_host(["-w", str(self.ws), "--events"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("brak zdarzen", proc.stdout)
        self.assertFalse((self.ws / "evil.txt").exists())

    def test_worker_env_spawns_nothing(self) -> None:
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa"})
        env = host_env(ARNDTAI_WORKER="1")
        proc = run_host(["-w", str(self.ws), "--events", "--run"], env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("pominiete", proc.stdout)
        self.assertTrue((self.ws / ".agent" / "inbox" / "a.json").is_file())
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_dry_run_does_not_feed_rate_limit(self) -> None:
        require_binary(self)
        for index in range(20):
            _inbox(
                self.ws, "e{:02d}.json".format(index),
                {"task": "write f{:02d}.txt :: x".format(index)},
            )
        dry = run_host(["-w", str(self.ws), "--events"])
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(dry.stdout.count("HIT inbox:"), 20)
        self.assertFalse((self.ws / ".agent" / "events.json").exists())
        run = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stdout.count("FIRE inbox:"), 20)

    def test_offset_advances_on_bad_plan(self) -> None:
        require_binary(self)
        log = self.ws / "app.log"
        log.write_text("ALARM: bum\n", encoding="utf-8")
        first = run_host(
            ["-w", str(self.ws), "--events", "--run",
             "--watch", str(log), "--match", "ALARM"],
            env=host_env(),
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("zly plan", first.stdout + first.stderr)
        second = run_host(
            ["-w", str(self.ws), "--events", "--run",
             "--watch", str(log), "--match", "ALARM"],
            env=host_env(),
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("brak zdarzen", second.stdout)
        self.assertNotIn("SKIP", second.stdout)
class RunCliTest(WorkspaceCase):
    def test_file_drop_happy_path_moves_to_done(self) -> None:
        require_binary(self)
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa", "source": "test"})
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((self.ws / ".agent" / "inbox" / "done" / "a.json").is_file())
        self.assertFalse((self.ws / ".agent" / "inbox" / "a.json").exists())
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "alfa")
        sessions = _sessions(self.ws)
        self.assertEqual(len(sessions), 1)
        kinds = [line["kind"] for line in _transcript_lines(self.ws, sessions[0])]
        self.assertIn("trigger", kinds)
        entry = next(
            line for line in _transcript_lines(self.ws, sessions[0])
            if line["kind"] == "trigger"
        )
        self.assertEqual(entry["source"], "inbox:a.json")
        self.assertEqual(entry["payload"], "write a.txt :: alfa")
        self.assertEqual(entry["decision"], "fire")

    def test_bad_json_goes_to_failed_without_crash(self) -> None:
        require_binary(self)
        _inbox(self.ws, "zla.json", "{nie json")
        _inbox(self.ws, "ok.json", {"task": "write a.txt :: alfa"})
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(
            (self.ws / ".agent" / "inbox" / "failed" / "zla.json").is_file()
        )
        self.assertTrue(
            (self.ws / ".agent" / "inbox" / "done" / "ok.json").is_file()
        )
        log = (self.ws / ".agent" / "events.log").read_text(encoding="utf-8")
        self.assertIn("zla.json", log)

    def test_watch_offset_second_scan_does_not_repeat(self) -> None:
        require_binary(self)
        log = self.ws / "app.log"
        log.write_text("write raz.txt :: alarm\n", encoding="utf-8")
        first = run_host(
            ["-w", str(self.ws), "--events", "--run",
             "--watch", str(log), "--match", "alarm"],
            env=host_env(),
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("FIRE watch:app.log", first.stdout)
        with open(log, "a", encoding="utf-8") as handle:
            handle.write("szum\nwrite dwa.txt :: alarm\n")
        second = run_host(
            ["-w", str(self.ws), "--events", "--run",
             "--watch", str(log), "--match", "alarm"],
            env=host_env(),
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(second.stdout.count("FIRE watch:app.log"), 1)
        self.assertTrue((self.ws / "raz.txt").is_file())
        self.assertTrue((self.ws / "dwa.txt").is_file())

    def test_dedupe_second_run_skips(self) -> None:
        require_binary(self)
        _inbox(self.ws, "a.json", {"task": "write a.txt :: alfa"})
        first = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        _inbox(self.ws, "b.json", {"task": "write a.txt :: alfa"})
        second = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("SKIP inbox:b.json", second.stdout)
        self.assertIn("duplikat", second.stdout)
        self.assertEqual(len(_sessions(self.ws)), 1)

    def test_rate_limit_suppresses_without_spawns(self) -> None:
        require_binary(self)
        for index in range(21):
            _inbox(
                self.ws, "e{:02d}.json".format(index),
                {"task": "write f{:02d}.txt :: x".format(index)},
            )
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("SUPPRESS", proc.stdout)
        self.assertNotIn("FIRE", proc.stdout)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())
        log = (self.ws / ".agent" / "events.log").read_text(encoding="utf-8")
        self.assertIn("suppress", log)

    def test_payload_is_redacted_in_transcript(self) -> None:
        require_binary(self)
        _inbox(
            self.ws, "sekret.json",
            {"task": "write a.txt :: Bearer abc123"},
        )
        proc = run_host(
            ["-w", str(self.ws), "--events", "--run"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        sessions = _sessions(self.ws)
        self.assertEqual(len(sessions), 1)
        raw = (self.ws / ".agent" / "transcripts" / (sessions[0] + ".jsonl")).read_text(
            encoding="utf-8"
        )
        self.assertNotIn("abc123", raw)
        self.assertIn("[REDACTED]", raw)


if __name__ == "__main__":
    unittest.main()
