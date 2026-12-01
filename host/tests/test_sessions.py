"""T8c: lista sesji hosta i wznowienie tej samej sesji (#14).

Dwie rzeczy muszą być prawdą naraz: `--list-sessions` niczego nie tworzy,
a `--session <id>` kontynuuje `id`, numer kroków i transkrypt — bez duplikatu
wiersza `steps`.
"""

from __future__ import annotations

import json
import unittest

from util import WorkspaceCase, require_binary, run_host

from ardntai_py import sessions as sessions_mod


class ListSessionsTest(WorkspaceCase):
    def test_empty_workspace_lists_nothing_and_creates_no_state(self) -> None:
        result = run_host(["-w", str(self.ws), "--list-sessions", "--json"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), [])
        self.assertFalse(
            (self.ws / ".agent").exists(),
            "--list-sessions nie moze tworzyc .agent/state.db",
        )

    def test_list_on_existing_wal_db_touches_sidecars_but_creates_no_state(self) -> None:
        # Udokumentowany efekt SQLite: odczyt istniejącej bazy WAL tworzy
        # `-wal`/`-shm`. To nie jest nowy stan sesji — świeży workspace nie
        # dostaje nawet `.agent` (test wyżej).
        require_binary(self)
        first = run_host(["-w", str(self.ws), "write a.txt :: alfa"])
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        state = self.ws / ".agent" / "state.db"
        self.assertTrue(state.is_file())
        for suffix in ("-wal", "-shm"):
            (self.ws / ".agent" / ("state.db" + suffix)).unlink(missing_ok=True)

        listed = run_host(["-w", str(self.ws), "--list-sessions", "--json"])
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        self.assertTrue(
            (self.ws / ".agent" / "state.db-wal").is_file(),
            "odczyt WAL zostawia sidecar -wal (SQLite)",
        )
        self.assertTrue(
            (self.ws / ".agent" / "state.db-shm").is_file(),
            "odczyt WAL zostawia sidecar -shm (SQLite)",
        )
        rows = json.loads(listed.stdout)
        self.assertEqual([row["id"] for row in rows], [
            (self.ws / ".agent" / "resume").read_text(encoding="utf-8").strip()
        ])

    def test_json_sessions_alias_has_the_fields_tui_reads(self) -> None:
        result = run_host(["-w", str(self.ws), "--json-sessions"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual(rows, [])

    def test_unknown_session_exits_2_without_a_plan(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "--session", "s-nie-ma", "read a.txt"]
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznana sesja", result.stderr)
        self.assertFalse((self.ws / ".agent").exists(), "brak stanu przy bledzie")

    def test_resume_and_session_together_is_a_usage_error(self) -> None:
        result = run_host(
            [
                "-w",
                str(self.ws),
                "--resume",
                "--session",
                "s-cokolwiek",
                "read a.txt",
            ]
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nie laczy sie z --session", result.stderr)

    def test_resume_with_id_is_an_alias_for_session(self) -> None:
        result = run_host(
            ["-w", str(self.ws), "--resume", "s-nie-ma", "read a.txt"]
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("nieznana sesja", result.stderr)


class ResumeSessionTest(WorkspaceCase):
    def _steps(self, session: str) -> list[tuple]:
        return [(r[1], r[2], r[3]) for r in self.steps(session)]

    def test_two_tasks_keep_one_session_and_number_steps_up(self) -> None:
        require_binary(self)
        first = run_host(["-w", str(self.ws), "write a.txt :: alfa"])
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        session = (self.ws / ".agent" / "resume").read_text(encoding="utf-8").strip()
        self.assertEqual(self._steps(session), [(1, "fs.write", "done")])

        second = run_host(["-w", str(self.ws), "--session", session, "read a.txt"])
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("SESSION {}".format(session), second.stdout)

        # Ten sam id, kroki dalej, zero duplikatow (klucz session_id, step_id).
        self.assertEqual(
            self._steps(session),
            [(1, "fs.write", "done"), (2, "fs.read", "done")],
        )
        self.assertEqual(len(self.steps(session)), 2, "dwa kroki, nie cztery")

        with self.db() as conn:
            sessions = conn.execute("SELECT id FROM sessions").fetchall()
            tasks = conn.execute(
                "SELECT id, session_id FROM tasks WHERE session_id=? ORDER BY id",
                (session,),
            ).fetchall()
        self.assertEqual([row[0] for row in sessions], [session], "jedna sesja")
        self.assertEqual(
            [row[0] for row in tasks],
            [session, session + "-2"],
            "kolejna tura ma wlasny tasks.id, ale ten sam session_id",
        )

        transcript = self.ws / ".agent" / "transcripts" / (session + ".jsonl")
        events = sessions_mod.read_events(transcript)
        starts = [e for e in events if e["kind"] == "task_start"]
        self.assertEqual(len(starts), 2, "dwie tury w jednym transkrypcie")
        self.assertTrue(starts[1]["data"]["resume"], "druga tura jawnie resumed")
        self.assertEqual(starts[1]["data"]["step_base"], 1)

        listed = run_host(["-w", str(self.ws), "--list-sessions", "--json"])
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        rows = json.loads(listed.stdout)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], session)
        self.assertEqual(row["status"], "DONE")
        self.assertEqual(row["steps"], 2, "kroki = decyzje z obu tur")
        self.assertEqual(row["tool_calls"], 2, "narzedzia osobno")
        self.assertEqual(row["turns"], 2)
        self.assertEqual(row["task"], "write a.txt :: alfa")
        self.assertLessEqual(row["started_at"], row["last_at"])


class HistoryTest(WorkspaceCase):
    def test_history_rebuilds_provider_messages_from_transcript(self) -> None:
        session = "s-historia"
        directory = self.ws / ".agent" / "transcripts"
        directory.mkdir(parents=True)
        events = [
            {"at": 1, "kind": "task_start", "data": {"task": "przeczytaj a.txt"}},
            {
                "at": 2,
                "kind": "provider_decision",
                "data": {
                    "step": 1,
                    "tool": "fs.read",
                    "args": {"path": "a.txt"},
                    "finish": False,
                    "thought": "czytam plik",
                },
            },
            {
                "at": 3,
                "kind": "tool_result",
                "data": {
                    "step": 1,
                    "tool": "fs.read",
                    "ok": True,
                    "code": "",
                    "bytes": 4,
                    "output": {"content": "alfa"},
                },
            },
            {
                "at": 4,
                "kind": "provider_decision",
                "data": {
                    "step": 2,
                    "tool": "",
                    "args": {},
                    "finish": True,
                    "thought": "w pliku jest alfa",
                },
            },
            {"at": 5, "kind": "task_end", "data": {"status": "DONE"}},
        ]
        path = directory / (session + ".jsonl")
        path.write_text(
            "\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8"
        )

        messages = sessions_mod.load_history(self.ws, session)
        self.assertEqual(
            [message["role"] for message in messages],
            ["user", "assistant", "user", "assistant"],
        )
        self.assertEqual(messages[0]["content"], "przeczytaj a.txt")
        self.assertEqual(messages[1]["content"], "czytam plik")
        self.assertIn("alfa", messages[2]["content"])
        self.assertTrue(messages[2]["content"].startswith("[OBSERVATION]"))
        self.assertEqual(messages[3]["content"], "w pliku jest alfa")

    def test_missing_transcript_is_empty_history_not_an_error(self) -> None:
        self.assertEqual(sessions_mod.load_history(self.ws, "s-brak"), [])

    def _write_pack(self, session: str, *, results: int) -> None:
        directory = self.ws / ".agent" / "transcripts"
        directory.mkdir(parents=True, exist_ok=True)
        events = [
            {"at": 1, "kind": "task_start", "data": {"task": "dwa zapisy"}},
            {
                "at": 2,
                "kind": "provider_decision",
                "data": {
                    "step": 1,
                    "tool": "fs.write",
                    "args": {"path": "a.txt", "content": "alfa"},
                    "finish": False,
                    "thought": "zapisuje",
                    "calls": [
                        {"name": "fs.write", "args": {"path": "a.txt"}, "id": "call-1"},
                        {"name": "fs.write", "args": {"path": "b.txt"}, "id": "call-2"},
                    ],
                },
            },
        ]
        for position in range(results):
            events.append(
                {
                    "at": 3 + position,
                    "kind": "tool_result",
                    "data": {
                        "step": 1 + position,
                        "tool": "fs.write",
                        "ok": True,
                        "code": "",
                        "bytes": 1,
                        "output": {"path": "f{}.txt".format(position + 1)},
                    },
                }
            )
        events.append({"at": 9, "kind": "task_end", "data": {"status": "UNKNOWN"}})
        path = directory / (session + ".jsonl")
        path.write_text(
            "\n".join(json.dumps(event) for event in events) + "\n", encoding="utf-8"
        )

    def test_interrupted_pack_gets_synthetic_tool_response(self) -> None:
        session = "s-przerwana-paczka"
        self._write_pack(session, results=1)

        messages = sessions_mod.load_history(self.ws, session)
        self.assertEqual(
            [message["role"] for message in messages],
            ["user", "assistant", "tool", "tool"],
        )
        assistant = messages[1]
        self.assertEqual(
            [call["id"] for call in assistant["tool_calls"]], ["call-1", "call-2"]
        )
        responses = [message["tool_call_id"] for message in messages[2:]]
        self.assertEqual(
            set(responses),
            {call["id"] for call in assistant["tool_calls"]},
            "kazde id musi miec odpowiedz",
        )
        self.assertEqual(len(responses), 2, "brak duplikatu istniejacej odpowiedzi")
        self.assertEqual(
            json.loads(messages[3]["content"]),
            {"ok": False, "code": "INTERRUPTED"},
        )

    def test_complete_pack_has_no_synthetic_response(self) -> None:
        session = "s-pelna-paczka"
        self._write_pack(session, results=2)

        messages = sessions_mod.load_history(self.ws, session)
        self.assertEqual(
            [message["role"] for message in messages],
            ["user", "assistant", "tool", "tool"],
        )
        self.assertNotIn("INTERRUPTED", json.dumps(messages))
        self.assertEqual(
            [message["tool_call_id"] for message in messages[2:]], ["call-1", "call-2"]
        )


if __name__ == "__main__":
    unittest.main()
