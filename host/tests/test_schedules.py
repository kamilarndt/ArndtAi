"""T15 (#20): wbudowany scheduler — tick bez zewnętrznego crona.

Testy nie wołają modelu ani sieci: odpalenia dostają wstrzyknięty `run_fn`
albo idą ścieżką `--tick` (same reguły, bez perimetru). Zegar jest
wstrzykiwany (`now`), więc nic nie czeka.
"""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

from util import WorkspaceCase, run_host

from ardntai_py import schedules as sched_mod


def cli(*args: str, ws) -> object:
    return run_host(["-w", str(ws)] + list(args))


class ScheduleCliCase(WorkspaceCase):
    def test_add_every_and_list(self):
        proc = cli(
            "--schedule-add", "poranny", "--every", "3600",
            "--", "write a.txt :: alfa",
            ws=self.ws,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SCHED-ADD poranny every:3600", proc.stdout)
        entries = sched_mod.list_schedules(self.ws)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual((entry.name, entry.kind, entry.spec), ("poranny", "every", "3600"))
        self.assertEqual(entry.task, "write a.txt :: alfa")
        self.assertIsNone(entry.profile)
        self.assertTrue(entry.enabled)
        self.assertEqual(entry.last_run, 0)

    def test_add_at_and_list_json(self):
        proc = cli(
            "--schedule-add", "nocny", "--at", "08:00",
            "--", "read a.txt",
            ws=self.ws,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = cli("--schedule-list", "--json", ws=self.ws)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["kind"], "at")
        self.assertEqual(payload[0]["spec"], "08:00")
        self.assertTrue(payload[0]["enabled"])

    def test_rm_removes(self):
        self.assertEqual(
            cli("--schedule-add", "x", "--every", "60", "--", "read a.txt", ws=self.ws).returncode,
            0,
        )
        proc = cli("--schedule-rm", "x", ws=self.ws)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("SCHED-RM x", proc.stdout)
        self.assertEqual(sched_mod.list_schedules(self.ws), [])
        # Nieznana nazwa to exit 2.
        proc = cli("--schedule-rm", "x", ws=self.ws)
        self.assertEqual(proc.returncode, 2)

    def test_on_off_toggle(self):
        cli("--schedule-add", "x", "--every", "60", "--", "read a.txt", ws=self.ws)
        self.assertEqual(cli("--schedule-off", "x", ws=self.ws).returncode, 0)
        self.assertFalse(sched_mod.list_schedules(self.ws)[0].enabled)
        self.assertEqual(cli("--schedule-on", "x", ws=self.ws).returncode, 0)
        self.assertTrue(sched_mod.list_schedules(self.ws)[0].enabled)
        # Nieznana nazwa to exit 2.
        self.assertEqual(cli("--schedule-off", "duch", ws=self.ws).returncode, 2)

    def test_off_all_disables_everything(self):
        cli("--schedule-add", "a", "--every", "60", "--", "read a.txt", ws=self.ws)
        cli("--schedule-add", "b", "--at", "08:00", "--", "read a.txt", ws=self.ws)
        proc = cli("--schedule-off", "all", ws=self.ws)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        entries = sched_mod.list_schedules(self.ws)
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(not entry.enabled for entry in entries))

    def test_bad_every_is_exit2_with_zero_write(self):
        proc = cli("--schedule-add", "zly", "--every", "0", "--", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("FAILED schedule", proc.stderr)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())
        self.assertEqual(sched_mod.list_schedules(self.ws), [])

    def test_bad_every_text_is_exit2(self):
        proc = cli("--schedule-add", "zly", "--every", "co-chwile", "--", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)
        self.assertFalse((self.ws / ".agent" / "state.db").exists())

    def test_bad_at_is_exit2_and_keeps_existing(self):
        cli("--schedule-add", "dobry", "--every", "60", "--", "read a.txt", ws=self.ws)
        proc = cli("--schedule-add", "zly", "--at", "25:00", "--", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("FAILED schedule", proc.stderr)
        entries = sched_mod.list_schedules(self.ws)
        self.assertEqual([entry.name for entry in entries], ["dobry"])

    def test_every_and_at_together_or_missing_is_exit2(self):
        proc = cli(
            "--schedule-add", "x", "--every", "60", "--at", "08:00",
            "--", "read a.txt", ws=self.ws,
        )
        self.assertEqual(proc.returncode, 2)
        proc = cli("--schedule-add", "y", "--", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(sched_mod.list_schedules(self.ws), [])

    def test_duplicate_name_is_exit2(self):
        self.assertEqual(
            cli("--schedule-add", "x", "--every", "60", "--", "read a.txt", ws=self.ws).returncode,
            0,
        )
        proc = cli("--schedule-add", "x", "--every", "60", "--", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(len(sched_mod.list_schedules(self.ws)), 1)

    def test_list_on_fresh_workspace_creates_no_agent(self):
        proc = cli("--schedule-list", ws=self.ws)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("brak harmonogramow", proc.stdout)
        self.assertFalse((self.ws / ".agent").exists())


def at_today(hour: int, minute: int = 0) -> int:
    """Epoch dzisiejszego `hour:minute` w czasie lokalnym."""
    now = time.localtime()
    return int(time.mktime((now.tm_year, now.tm_mon, now.tm_mday, hour, minute, 0, 0, 0, -1)))


class ScheduleDueCase(WorkspaceCase):
    def test_every_due_when_never_ran(self):
        entry = sched_mod.add_schedule(self.ws, "x", "every", "3600", "read a.txt")
        self.assertTrue(sched_mod.is_due(entry, 10_000))

    def test_every_not_due_inside_window(self):
        entry = sched_mod.add_schedule(self.ws, "x", "every", "3600", "read a.txt")
        sched_mod.mark_fired(self.ws, "x", 10_000)
        entry = sched_mod.get_schedule(self.ws, "x")
        assert entry is not None
        self.assertEqual(entry.last_run, 10_000)
        self.assertFalse(sched_mod.is_due(entry, 10_000 + 100))
        self.assertTrue(sched_mod.is_due(entry, 10_000 + 3600))

    def test_at_due_after_time_not_before(self):
        entry = sched_mod.add_schedule(self.ws, "x", "at", "08:00", "read a.txt")
        self.assertFalse(sched_mod.is_due(entry, at_today(7, 59)))
        self.assertTrue(sched_mod.is_due(entry, at_today(9, 0)))

    def test_at_fires_once_per_day(self):
        entry = sched_mod.add_schedule(self.ws, "x", "at", "08:00", "read a.txt")
        morning = at_today(9, 0)
        sched_mod.mark_fired(self.ws, "x", morning)
        entry = sched_mod.get_schedule(self.ws, "x")
        assert entry is not None
        self.assertFalse(sched_mod.is_due(entry, morning + 3600))
        # Następnego dnia to samo HH:MM jest znowu należne.
        self.assertTrue(sched_mod.is_due(entry, morning + 24 * 3600))

    def test_disabled_is_never_due(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        sched_mod.set_enabled(self.ws, "x", False)
        entry = sched_mod.get_schedule(self.ws, "x")
        assert entry is not None
        self.assertFalse(sched_mod.is_due(entry, 10_000))


class ServeCase(WorkspaceCase):
    def test_serve_once_fires_single_session_per_window(self):
        sched_mod.add_schedule(self.ws, "x", "every", "3600", "read a.txt")
        calls: list = []
        now = 10_000
        fired, suppressed = sched_mod.serve_once(
            self.ws, now, run_fn=lambda entry, at: calls.append((entry.name, at)) or 0
        )
        self.assertEqual(fired, ["x"])
        self.assertEqual(suppressed, [])
        self.assertEqual(calls, [("x", now)])
        # Ten sam `now`: okno już zużyte, zero kolejnych sesji.
        fired, _ = sched_mod.serve_once(
            self.ws, now, run_fn=lambda entry, at: calls.append((entry.name, at)) or 0
        )
        self.assertEqual(fired, [])
        self.assertEqual(len(calls), 1)

    def test_hourly_cap_suppresses_without_spawn(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        now = 10_000
        for index in range(sched_mod.MAX_RUNS_PER_HOUR):
            sched_mod.mark_fired(self.ws, "x", now - 60 * (index + 1))
        # Cofnij last_run, żeby wpis był należny mimo capu.
        import sqlite3

        with sqlite3.connect(str(self.ws / ".agent" / "state.db")) as conn:
            conn.execute("UPDATE schedules SET last_run=0 WHERE name='x'")
        calls: list = []
        lines: list = []
        fired, suppressed = sched_mod.serve_once(
            self.ws,
            now,
            run_fn=lambda entry, at: calls.append(entry.name) or 0,
            out=lines.append,
        )
        self.assertEqual(fired, [])
        self.assertEqual(suppressed, ["x"])
        self.assertEqual(calls, [])
        self.assertTrue(any("SUPPRESS" in line for line in lines))

    def test_stop_file_ends_serve_without_firing(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        (self.ws / ".agent").mkdir(parents=True, exist_ok=True)
        (self.ws / ".agent" / "STOP").write_text("stop\n", encoding="utf-8")
        calls: list = []
        lines: list = []
        code = sched_mod.serve_forever(
            self.ws,
            now_fn=lambda: 10_000,
            sleep_fn=lambda _: None,
            max_iterations=5,
            run_fn=lambda entry, at: calls.append(entry.name) or 0,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertTrue(any("STOP" in line for line in lines))

    def test_off_all_stops_serve_loop(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        sched_mod.set_enabled(self.ws, "all", False)
        calls: list = []
        lines: list = []
        code = sched_mod.serve_forever(
            self.ws,
            now_fn=lambda: 10_000,
            sleep_fn=lambda _: None,
            max_iterations=5,
            run_fn=lambda entry, at: calls.append(entry.name) or 0,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertTrue(any("wszystkie harmonogramy off" in line for line in lines))

    def test_tick_task_calls_tick_not_plan(self):
        # `--tick` jako task: reguły, nie plan; bez perimetru i bez sesji.
        sched_mod.add_schedule(self.ws, "x", "every", "1", "--tick")
        lines: list = []
        code = sched_mod._fire_entry(
            sched_mod.get_schedule(self.ws, "x"),
            self.ws,
            client=None,
            provider="mock",
            max_steps=30,
            now=10_000,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertTrue(any("SCHED-FIRE x session=tick" in line for line in lines))

    def test_serve_cli_rejects_task_argv(self):
        proc = cli("--serve", "read a.txt", ws=self.ws)
        self.assertEqual(proc.returncode, 2)


class ScheduleReviewFixesCase(WorkspaceCase):
    def test_off_unknown_on_fresh_ws_creates_no_agent(self):
        for flag in ("--schedule-off", "--schedule-on"):
            proc = cli(flag, "duch", ws=self.ws)
            self.assertEqual(proc.returncode, 2, proc)
            self.assertIn("FAILED schedule", proc.stderr)
        proc = cli("--schedule-off", "all", ws=self.ws)
        self.assertEqual(proc.returncode, 2, proc)
        # Walidacja jest przed zapisem: świeży workspace bez `.agent`.
        self.assertFalse((self.ws / ".agent").exists())

    def test_second_serve_skips_while_lock_held(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        self.assertTrue(sched_mod.acquire_lock(self.ws))
        try:
            calls: list = []
            lines: list = []
            fired, suppressed = sched_mod.serve_once(
                self.ws,
                10_000,
                run_fn=lambda entry, at: calls.append(entry.name) or 0,
                out=lines.append,
            )
            self.assertEqual((fired, suppressed), ([], []))
            self.assertEqual(calls, [])
            self.assertTrue(any("locked" in line for line in lines))
        finally:
            sched_mod.release_lock(self.ws)
        # Po zwolnieniu locka ten sam batch odpala normalnie.
        calls2: list = []
        fired, _ = sched_mod.serve_once(
            self.ws,
            10_000,
            run_fn=lambda entry, at: calls2.append(entry.name) or 0,
            out=lambda line: None,
        )
        self.assertEqual(fired, ["x"])
        self.assertEqual(calls2, ["x"])

    def test_lock_released_after_batch(self):
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        sched_mod.serve_once(
            self.ws, 10_000, run_fn=lambda entry, at: 0, out=lambda line: None
        )
        # Batch sprząta lock: da się go wziąć z powrotem.
        self.assertTrue(sched_mod.acquire_lock(self.ws))
        sched_mod.release_lock(self.ws)

    def test_batch_tail_suppressed_at_cap(self):
        sched_mod.add_schedule(self.ws, "a", "every", "1", "read a.txt")
        sched_mod.add_schedule(self.ws, "b", "every", "1", "read a.txt")
        now = 10_000
        for index in range(sched_mod.MAX_RUNS_PER_HOUR - 1):
            sched_mod.mark_fired(self.ws, "a", now - 60 * (index + 1))
        import sqlite3

        with sqlite3.connect(str(self.ws / ".agent" / "state.db")) as conn:
            conn.execute("UPDATE schedules SET last_run=0")
        calls: list = []
        lines: list = []
        fired, suppressed = sched_mod.serve_once(
            self.ws,
            now,
            run_fn=lambda entry, at: calls.append(entry.name) or 0,
            out=lines.append,
        )
        # 9 zużytych + 1 w batchu = 10/h: ogon batcha tnie SUPPRESS.
        self.assertEqual(len(fired), 1)
        self.assertEqual(len(suppressed), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(sched_mod.runs_in_last_hour(self.ws, now), 10)

    def test_stop_between_batches_not_mid_run(self):
        # STOP w `sleep_fn`: pierwszy batch odpalony, drugi już nie startuje.
        sched_mod.add_schedule(self.ws, "x", "every", "1", "read a.txt")
        calls: list = []
        state = {"n": 0}

        def now_fn() -> int:
            state["n"] += 1
            return 10_000 + state["n"] * 60

        def sleep_fn(_: float) -> None:
            (self.ws / ".agent" / "STOP").write_text("stop\n", encoding="utf-8")

        lines: list = []
        code = sched_mod.serve_forever(
            self.ws,
            now_fn=now_fn,
            sleep_fn=sleep_fn,
            max_iterations=10,
            run_fn=lambda entry, at: calls.append(entry.name) or 0,
            out=lines.append,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["x"])
        self.assertTrue(any("STOP" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
