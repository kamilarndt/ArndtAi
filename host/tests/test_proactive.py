"""T13a (#17): proaktywność hosta — default-deny, cooldown, cisza, worker.

Testy nie wołają modelu ani prawdziwego hosta: `tick` dostaje wstrzyknięty
`spawn`, a argv/env workera sprawdzamy bez uruchamiania procesu.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from util import WorkspaceCase, host_env, require_binary, run_host

from ardntai_py import proactive as proactive_mod


def at_local_hour(hour: int) -> int:
    """Timestamp, którego lokalna godzina to `hour` (minuty bez zmian)."""
    now = int(time.time())
    return now + (hour - time.localtime(now).tm_hour) * 3600


class PolicyCase(WorkspaceCase):
    def write_policy(self, name: str = "regula", **fields) -> Path:
        payload = {
            "name": name,
            "when": "session_failed",
            "cooldown_hours": 1,
            "action": "read a.txt",
            "note": "test",
        }
        payload.update(fields)
        directory = self.ws / "policies"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (name + ".json")
        path.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        return path

    def write_transcript(
        self,
        status: str = "FAILED",
        *,
        denied: int = 0,
        mtime: int | None = None,
        session: str = "s-test",
    ) -> Path:
        directory = self.ws / ".agent" / "transcripts"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (session + ".jsonl")
        now = int(time.time())
        lines = [
            {"kind": "task_start", "at": now, "task": "test"},
        ]
        for index in range(denied):
            lines.append(
                {
                    "kind": "denied",
                    "at": now + index,
                    "tool": "fs.read",
                    "reason": "ALLOWLIST",
                }
            )
        lines.append({"kind": "task_end", "at": now, "status": status})
        path.write_text(
            "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
            encoding="utf-8",
        )
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def policy(self, **fields) -> proactive_mod.Policy:
        payload = {
            "name": "regula",
            "when": "session_failed",
            "threshold": 1,
            "cooldown_hours": 1,
            "quiet_hours": None,
            "action": "read a.txt",
            "note": "",
            "profile": None,
            "shadow_days": 0,
            "max_per_day": 0,
        }
        payload.update(fields)
        return proactive_mod.Policy(
            **payload, path=self.ws / "policies" / "regula.json"
        )


class ValidationTest(PolicyCase):
    def test_fresh_workspace_is_default_deny_and_creates_no_agent(self) -> None:
        result = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("default-deny", result.stdout)
        self.assertFalse((self.ws / ".agent").exists(), "tick nie tworzy .agent")

    def test_bad_json_exits_2_without_any_action(self) -> None:
        directory = self.ws / "policies"
        directory.mkdir(parents=True)
        (directory / "zla.json").write_text("{nie json", encoding="utf-8")
        result = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("zly JSON", result.stderr)
        self.assertFalse((self.ws / ".agent").exists(), "walidacja nie tworzy .agent")

    def test_unknown_when_exits_2(self) -> None:
        self.write_policy(when="cron")
        result = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznane `when`", result.stderr)

    def test_empty_action_exits_2(self) -> None:
        self.write_policy(action="   ")
        result = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("`action`", result.stderr)

    def test_cooldown_below_one_exits_2(self) -> None:
        self.write_policy(cooldown_hours=0)
        result = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cooldown_hours", result.stderr)

    def test_missing_profile_exits_2_before_spawn(self) -> None:
        self.write_transcript("FAILED")
        self.write_policy(when="session_failed", profile="nie-ma-takiego")
        result = run_host(["-w", str(self.ws), "--tick", "--run"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("profil", result.stderr)
        self.assertFalse((self.ws / ".agent" / "workers").exists())
        self.assertFalse((self.ws / ".agent" / "proactive.json").exists())

    def test_quiet_hours_reject_equal_bounds_and_accept_24(self) -> None:
        self.write_policy(quiet_hours=[10, 10])
        equal = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(equal.returncode, 2, equal.stdout + equal.stderr)
        self.assertIn("quiet_hours", equal.stderr)
        self.write_policy(quiet_hours=[22, 24])
        valid = run_host(["-w", str(self.ws), "--tick"])
        self.assertEqual(valid.returncode, 0, valid.stdout + valid.stderr)

    def test_tick_rejects_a_task_and_run_without_tick(self) -> None:
        with_task = run_host(["-w", str(self.ws), "--tick", "read a.txt"])
        self.assertEqual(with_task.returncode, 2, with_task.stdout + with_task.stderr)
        only_run = run_host(["-w", str(self.ws), "--run"])
        self.assertEqual(only_run.returncode, 2, only_run.stdout + only_run.stderr)


class SignalsTest(PolicyCase):
    def test_failed_session_matches(self) -> None:
        self.write_transcript("FAILED_BUDGET")
        self.write_policy(when="session_failed")
        result = proactive_mod.tick(self.ws)
        self.assertEqual([p.name for p in result.hits], ["regula"])
        self.assertEqual(result.exit_code, 0)

    def test_done_session_does_not_match_session_failed(self) -> None:
        self.write_transcript("DONE")
        self.write_policy(when="session_failed")
        lines: list[str] = []
        result = proactive_mod.tick(self.ws, out=lines.append)
        self.assertEqual(result.hits, [])
        self.assertIn("brak trafien", "\n".join(lines))

    def test_denied_counts_transcript_and_trigger_inbox(self) -> None:
        self.write_transcript("FAILED", denied=2)
        inbox = self.ws / ".agent" / "trigger_inbox.jsonl"
        inbox.write_text(
            json.dumps({"kind": "denied", "tool": "fs.read"}) + "\n",
            encoding="utf-8",
        )
        self.write_policy(when="denied", threshold=3)
        result = proactive_mod.tick(self.ws)
        self.assertEqual([p.name for p in result.hits], ["regula"])

    def test_idle_hours_use_the_newest_transcript_mtime(self) -> None:
        now = int(time.time())
        self.write_transcript("DONE", mtime=now - 50 * 3600)
        self.write_policy(when="idle_hours", threshold=48)
        result = proactive_mod.tick(self.ws, now=now)
        self.assertEqual([p.name for p in result.hits], ["regula"])

    def test_the_same_denial_is_counted_once_across_transcript_and_inbox(self) -> None:
        path = self.write_transcript("FAILED", denied=1)
        first = json.loads(path.read_text(encoding="utf-8").splitlines()[1])
        inbox = self.ws / ".agent" / "trigger_inbox.jsonl"
        inbox.write_text(
            json.dumps(
                {
                    "kind": "denied",
                    "at": first["at"],
                    "tool": first["tool"],
                    "reason": first["reason"],
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.write_policy(when="denied", threshold=2)
        deduped = proactive_mod.tick(self.ws)
        self.assertEqual(deduped.hits, [], "ta sama odmowa nie liczy sie dwa razy")
        with open(inbox, "a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {
                        "kind": "denied",
                        "at": first["at"] + 1,
                        "tool": "fs.list",
                        "reason": "ALLOWLIST",
                    }
                )
                + "\n"
            )
        distinct = proactive_mod.tick(self.ws)
        self.assertEqual([p.name for p in distinct.hits], ["regula"])

    def test_worker_transcript_is_not_a_signal(self) -> None:
        self.write_transcript("FAILED", session="worker-regula-1-2")
        self.write_policy(when="session_failed")
        result = proactive_mod.tick(self.ws)
        self.assertEqual(result.hits, [], "worker nie moze napedzac kolejnego workera")

    def test_no_state_means_no_trigger(self) -> None:
        self.write_policy(when="idle_hours", threshold=1)
        result = proactive_mod.tick(self.ws, now=int(time.time()) + 10_000)
        self.assertEqual(result.hits, [])


class QuietAndCooldownTest(PolicyCase):
    def test_quiet_hours_cross_midnight(self) -> None:
        self.assertTrue(proactive_mod.in_quiet_hours(23, 22, 6))
        self.assertTrue(proactive_mod.in_quiet_hours(3, 22, 6))
        self.assertFalse(proactive_mod.in_quiet_hours(6, 22, 6))
        self.assertFalse(proactive_mod.in_quiet_hours(12, 22, 6))
        self.assertFalse(proactive_mod.in_quiet_hours(10, 10, 10))

    def test_quiet_hours_suppress_dry_run_and_run(self) -> None:
        now = at_local_hour(23)
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed", quiet_hours=[22, 6])
        spawned: list[str] = []
        dry = proactive_mod.tick(self.ws, now=now)
        self.assertEqual(dry.hits, [])
        self.assertEqual(dry.suppressed, [("regula", "cisza")])
        real = proactive_mod.tick(
            self.ws, now=now, run=True, spawn=lambda p, s: spawned.append(s)
        )
        self.assertEqual(real.hits, [])
        self.assertEqual(spawned, [])

    def test_dry_run_writes_no_state_and_no_log(self) -> None:
        self.write_transcript("FAILED")
        self.write_policy(when="session_failed")
        result = proactive_mod.tick(self.ws)
        self.assertEqual(len(result.hits), 1)
        self.assertFalse((self.ws / ".agent" / "proactive.json").exists())
        self.assertFalse((self.ws / ".agent" / "policies.log").exists())

    def test_run_records_cooldown_and_second_tick_is_suppressed(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed", cooldown_hours=6)
        started: list[str] = []

        def spawn(policy, session_id):
            started.append(session_id)
            return 123

        first = proactive_mod.tick(self.ws, now=now, run=True, spawn=spawn)
        self.assertEqual(first.exit_code, 0)
        self.assertEqual(len(first.fired), 1)
        self.assertRegex(started[0], r"^worker-regula-\d+-\d+$")
        state = json.loads(
            (self.ws / ".agent" / "proactive.json").read_text(encoding="utf-8")
        )
        self.assertEqual(state["rules"]["regula"]["last_run"], now)

        second = proactive_mod.tick(self.ws, now=now + 3600, run=True, spawn=spawn)
        self.assertEqual(second.hits, [])
        self.assertEqual(second.suppressed, [("regula", "cooldown")])
        self.assertEqual(len(started), 1, "cooldown blokuje drugi spawn")

        log = (self.ws / ".agent" / "policies.log").read_text(encoding="utf-8")
        entry = json.loads(log.splitlines()[0])
        self.assertEqual(set(entry), {"at", "policy", "effect", "shadow"})
        self.assertEqual(entry["policy"], "regula")
        self.assertTrue(entry["effect"].startswith("worker: start "))

    def test_shadow_days_suppress_until_the_policy_file_is_old(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        path = self.write_policy(when="session_failed", shadow_days=14)
        fresh = proactive_mod.tick(self.ws, now=now)
        self.assertEqual(fresh.hits, [])
        self.assertEqual(fresh.suppressed, [("regula", "shadow")])
        os.utime(path, (now - 15 * 86400, now - 15 * 86400))
        old = proactive_mod.tick(self.ws, now=now)
        self.assertEqual([p.name for p in old.hits], ["regula"])

    def test_max_per_day_blocks_the_next_fire_in_the_same_day(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed", cooldown_hours=1, max_per_day=1)
        started: list[str] = []
        first = proactive_mod.tick(
            self.ws, now=now, run=True, spawn=lambda p, s: started.append(s)
        )
        self.assertEqual(len(first.fired), 1)
        second = proactive_mod.tick(
            self.ws, now=now + 7200, run=True, spawn=lambda p, s: started.append(s)
        )
        self.assertEqual(second.hits, [])
        self.assertEqual(second.suppressed, [("regula", "budzet")])
        self.assertEqual(len(started), 1)

    def test_run_takes_and_releases_the_lock(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed")
        proactive_mod.tick(self.ws, now=now, run=True, spawn=lambda p, s: 1)
        self.assertFalse((self.ws / ".agent" / "proactive.lock").exists())

    def test_parallel_lock_exits_0_without_spawning(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed")
        lock = self.ws / ".agent" / "proactive.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(str(os.getpid()), encoding="utf-8")
        started: list[str] = []
        lines: list[str] = []
        result = proactive_mod.tick(
            self.ws,
            now=now,
            run=True,
            spawn=lambda p, s: started.append(s),
            out=lines.append,
        )
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.fired, [])
        self.assertEqual(started, [])
        self.assertIn("locked", "\n".join(lines))
        self.assertTrue(lock.exists(), "cudzy lock zostaje")

    def test_spawn_error_does_not_record_cooldown(self) -> None:
        now = int(time.time())
        self.write_transcript("FAILED", mtime=now)
        self.write_policy(when="session_failed")

        def boom(policy, session_id):
            raise OSError("brak python3")

        failed = proactive_mod.tick(self.ws, now=now, run=True, spawn=boom)
        self.assertEqual(failed.exit_code, 2)
        self.assertEqual(failed.fired, [])
        self.assertFalse((self.ws / ".agent" / "proactive.json").exists())

        retry = proactive_mod.tick(
            self.ws, now=now, run=True, spawn=lambda p, s: 7
        )
        self.assertEqual(retry.exit_code, 0)
        self.assertEqual(len(retry.fired), 1, "po bledzie spawnu wolno sprobowac")

    def test_worker_env_marks_no_recursion_and_stops_immediately(self) -> None:
        self.write_transcript("FAILED")
        self.write_policy(when="session_failed")
        started: list[str] = []
        with mock.patch.dict(os.environ, {proactive_mod.WORKER_ENV: "1"}):
            result = proactive_mod.tick(
                self.ws, run=True, spawn=lambda p, s: started.append(s)
            )
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.hits, [])
        self.assertEqual(started, [])

    def test_worker_env_short_circuits_even_broken_policies(self) -> None:
        directory = self.ws / "policies"
        directory.mkdir(parents=True)
        (directory / "zla.json").write_text("{nie json", encoding="utf-8")
        with mock.patch.dict(os.environ, {proactive_mod.WORKER_ENV: "1"}):
            result = proactive_mod.tick(self.ws, run=True)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.errors, [])

    def test_worker_process_sees_session_and_env_in_its_log(self) -> None:
        session = "worker-regula-123-456"
        policy = self.policy(name="regula", action="write a.txt :: alfa")
        fake = self.ws / "fake_worker.py"
        fake.write_text(
            "import json, os, sys\n"
            "print(json.dumps({'argv': sys.argv[1:],"
            " 'worker': os.environ.get('ARNDTAI_WORKER')}), flush=True)\n",
            encoding="utf-8",
        )
        process = proactive_mod.spawn_worker(
            self.ws, policy, session, "mock", run_py=fake
        )
        self.assertEqual(process.wait(timeout=5), 0)
        log_path = self.ws / ".agent" / "workers" / (session + ".log")
        payload = json.loads(log_path.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(payload["worker"], "1")
        self.assertIn("--session", payload["argv"])
        self.assertEqual(
            payload["argv"][payload["argv"].index("--session") + 1], session
        )
        self.assertEqual(payload["argv"][payload["argv"].index("--") + 1], policy.action)
        self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)


class WorkerSpawnTest(PolicyCase):
    def test_immediate_worker_failure_is_not_a_fire(self) -> None:
        self.write_transcript("FAILED")
        # Po `--` to jest zadanie, nie flaga: worker konczy sie szybko kodem 2
        # (nieznany plan), wiec tick nie moze zapisac cooldownu.
        self.write_policy(when="session_failed", action="--stdin-tasks")
        result = run_host(["-w", str(self.ws), "--tick", "--run"])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("FAILED regula", result.stdout)
        self.assertFalse((self.ws / ".agent" / "proactive.json").exists())
        logs = list((self.ws / ".agent" / "workers").glob("*.log"))
        self.assertEqual(len(logs), 1)
        self.assertIn("FAILED plan", logs[0].read_text(encoding="utf-8"))


class WorkerSessionTest(WorkspaceCase):
    def test_worker_env_can_create_the_prefixed_session(self) -> None:
        require_binary(self)
        session = "worker-regula-123"
        result = run_host(
            ["-w", str(self.ws), "--session", session, "write a.txt :: worker"],
            env=host_env(ARNDTAI_WORKER="1"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("SESSION {}".format(session), result.stdout)
        self.assertTrue(
            (self.ws / ".agent" / "transcripts" / (session + ".jsonl")).is_file()
        )
        self.assertEqual((self.ws / "a.txt").read_text(encoding="utf-8"), "worker")

    def test_worker_env_rejects_a_non_worker_session_prefix(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "--session", "s-cokolwiek", "read a.txt"],
            env=host_env(ARNDTAI_WORKER="1"),
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("worker: session", result.stderr)
        self.assertFalse((self.ws / ".agent").exists())

    def test_worker_env_requires_a_worker_session(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "read a.txt"],
            env=host_env(ARNDTAI_WORKER="1"),
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("worker: wymagane --session worker-", result.stderr)
        self.assertFalse((self.ws / ".agent").exists())

    def test_unknown_session_without_worker_env_still_exits_2(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "--session", "worker-regula-123", "read a.txt"]
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznana sesja", result.stderr)


if __name__ == "__main__":
    unittest.main()
