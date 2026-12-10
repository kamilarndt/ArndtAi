"""T28: auto-konsolidacja pamieci — rollup transkryptow i cap archiwum (#33).

Wszystko deterministyczne (stdlib, gotowe pliki JSONL, bez binarki
perimetru): `--consolidate` nie spawnuje MCP, wiec testy nie potrzebuja
`require_binary`.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from util import WorkspaceCase, run_host

from ardntai_py import consolidate as consolidate_mod
from ardntai_py import memory as memory_mod
from ardntai_py import sessions as sessions_mod


def _write(ws: Path, session: str, events: list[dict]) -> Path:
    directory = ws / ".agent" / "transcripts"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (session + ".jsonl")
    path.write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
        encoding="utf-8",
    )
    return path


def _events(task: str, at: int, extra: list[dict] | None = None) -> list[dict]:
    events = [
        {"at": at, "kind": "task_start", "data": {"task": task}},
        {
            "at": at + 1,
            "kind": "tool_call",
            "data": {"step": 1, "tool": "fs.read", "args": {"path": "a.txt"}},
        },
        {
            "at": at + 2,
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
    ]
    events.extend(extra or [])
    return events


def _done(task: str, at: int, reason: str) -> list[dict]:
    return _events(task, at, [{"at": at + 3, "kind": "task_end", "data": {"status": "DONE", "reason": reason}}])


class RollupTest(WorkspaceCase):
    def test_done_reason_becomes_a_fact_with_session_source(self) -> None:
        _write(self.ws, "s-raport", _done("napisz raport", 100, "raport gotowy, plik out.md"))
        result = consolidate_mod.rollup(self.ws, "s-raport")
        self.assertEqual(result["session"], "s-raport")
        self.assertEqual(result["added"], 1)
        facts = memory_mod.load_facts(self.ws)
        self.assertEqual(len(facts), 1)
        self.assertIn("raport gotowy", facts[0].text)
        self.assertEqual(facts[0].source_session, "session:s-raport")
        self.assertIn("s-raport", facts[0].key)

    def test_denied_becomes_a_fact(self) -> None:
        events = _events("zapisz poza", 200, [
            {"at": 203, "kind": "tool_denied", "data": {"step": 1, "tool": "fs.write", "reason": "poza zakresem"}},
            {"at": 204, "kind": "task_end", "data": {"status": "FAILED", "reason": "odmowa"}},
        ])
        _write(self.ws, "s-odmowa", events)
        result = consolidate_mod.rollup(self.ws, "s-odmowa")
        self.assertEqual(result["added"], 1)
        facts = memory_mod.load_facts(self.ws)
        self.assertEqual(len(facts), 1)
        self.assertIn("fs.write", facts[0].text)
        self.assertIn("poza zakresem", facts[0].text)

    def test_failed_tool_result_becomes_a_fact_with_code(self) -> None:
        events = _events("przeczytaj brak", 300, [
            {
                "at": 303,
                "kind": "tool_result",
                "data": {"step": 2, "tool": "fs.read", "ok": False, "code": "IO_ERROR",
                         "bytes": 0, "output": {"error": "brak pliku"}},
            },
            {"at": 304, "kind": "task_end", "data": {"status": "FAILED", "reason": "brak pliku"}},
        ])
        _write(self.ws, "s-blad", events)
        consolidate_mod.rollup(self.ws, "s-blad")
        facts = memory_mod.load_facts(self.ws)
        self.assertEqual(len(facts), 1)
        self.assertIn("IO_ERROR", facts[0].text)
        self.assertIn("fs.read", facts[0].key)

    def test_provider_error_becomes_a_fact(self) -> None:
        _write(self.ws, "s-prov", [
            {"at": 400, "kind": "task_start", "data": {"task": "model"}},
            {"at": 401, "kind": "provider_error", "data": {"step": 1, "code": "FAILED", "message": "timeout sieci"}},
            {"at": 402, "kind": "task_end", "data": {"status": "FAILED", "reason": "provider"}},
        ])
        consolidate_mod.rollup(self.ws, "s-prov")
        facts = memory_mod.load_facts(self.ws)
        self.assertEqual(len(facts), 1)
        self.assertIn("timeout sieci", facts[0].text)

    def test_missing_session_is_empty_not_an_error(self) -> None:
        result = consolidate_mod.rollup(self.ws, "s-nie-ma")
        self.assertEqual(result["added"], 0)
        self.assertEqual(result["facts"], [])
        self.assertFalse((self.ws / "memory" / "facts.md").exists())

    def test_second_rollup_does_not_duplicate_facts(self) -> None:
        _write(self.ws, "s-raport", _done("napisz raport", 100, "raport gotowy, plik out.md"))
        first = consolidate_mod.rollup(self.ws, "s-raport")
        path = self.ws / "memory" / "facts.md"
        snapshot = path.read_bytes()
        second = consolidate_mod.rollup(self.ws, "s-raport")
        self.assertEqual(first["added"], 1)
        self.assertEqual(second["added"], 0)
        self.assertEqual(path.read_bytes(), snapshot, "drugi rollup nie dopisuje")
        self.assertEqual(len(memory_mod.load_facts(self.ws)), 1)

    def test_rollup_dry_run_writes_nothing(self) -> None:
        _write(self.ws, "s-raport", _done("napisz raport", 100, "raport gotowy"))
        result = consolidate_mod.rollup(self.ws, "s-raport", dry_run=True)
        self.assertEqual(len(result["facts"]), 1, "dry-run widzi kandydata")
        self.assertFalse((self.ws / "memory").exists(), "dry-run nie tworzy memory/")

    def test_done_without_reason_gives_no_fact(self) -> None:
        _write(self.ws, "s-pusty", _events("zadanie", 500, [
            {"at": 503, "kind": "task_end", "data": {"status": "DONE", "reason": ""}},
        ]))
        result = consolidate_mod.rollup(self.ws, "s-pusty")
        self.assertEqual(result["facts"], [])
        self.assertFalse((self.ws / "memory" / "facts.md").exists())


class CapArchiveTest(WorkspaceCase):
    def _three(self) -> None:
        _write(self.ws, "s-old", _done("stare", 100, "ustalenie stare"))
        _write(self.ws, "s-mid", _done("srodkowe", 200, "ustalenie srodkowe"))
        _write(self.ws, "s-new", _done("nowe", 300, "ustalenie nowe"))

    def test_keep_archives_oldest_and_keeps_index(self) -> None:
        self._three()
        summary = consolidate_mod.consolidate_all(self.ws, keep=1, dry_run=False)
        self.assertEqual(summary["sessions"], 3)
        self.assertEqual(sorted(summary["archived"]), ["s-mid", "s-old"])
        self.assertFalse((self.ws / ".agent" / "transcripts" / "s-old.jsonl").exists())
        self.assertTrue((self.ws / ".agent" / "transcripts" / "s-new.jsonl").is_file())
        self.assertTrue((self.ws / ".agent" / "archive" / "s-old.jsonl").is_file())
        index = (self.ws / ".agent" / "archive" / "index.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(index), 2)
        ids = sorted(json.loads(line)["id"] for line in index)
        self.assertEqual(ids, ["s-mid", "s-old"])

    def test_archived_session_is_readable_for_resume(self) -> None:
        self._three()
        consolidate_mod.consolidate_all(self.ws, keep=1, dry_run=False)
        self.assertTrue(sessions_mod.session_exists(self.ws, "s-old"))
        messages = sessions_mod.load_history(self.ws, "s-old")
        self.assertTrue(messages, "archiwum daje historie do --session")
        self.assertEqual(messages[0]["content"], "stare")

    def test_archive_does_not_touch_state_db(self) -> None:
        self._three()
        db = self.ws / ".agent" / "state.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_bytes(b"\x00FAKE-SQLITE\x00")
        before = db.read_bytes()
        consolidate_mod.consolidate_all(self.ws, keep=1, dry_run=False)
        self.assertEqual(db.read_bytes(), before, "SQLite nietkniete")

    def test_dry_run_archives_nothing(self) -> None:
        self._three()
        summary = consolidate_mod.consolidate_all(self.ws, keep=1, dry_run=True)
        self.assertEqual(sorted(summary["archived"]), ["s-mid", "s-old"])
        self.assertFalse((self.ws / ".agent" / "archive").exists(), "dry-run bez archiwum")
        self.assertTrue((self.ws / ".agent" / "transcripts" / "s-old.jsonl").is_file())
        self.assertFalse((self.ws / "memory").exists(), "dry-run bez faktow")

    def test_cli_consolidate_is_zero_and_lists_archive(self) -> None:
        self._three()
        result = run_host(["-w", str(self.ws), "--consolidate", "--keep", "1"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("konsolidacja:", result.stdout)
        self.assertIn("s-old", result.stdout)
        facts = memory_mod.load_facts(self.ws)
        self.assertEqual(len(facts), 3, "rollup przed archiwizacja bierze wszystkie sesje")

    def test_cli_consolidate_empty_workspace_is_zero(self) -> None:
        result = run_host(["-w", str(self.ws), "--consolidate"])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sesje=0", result.stdout)
        self.assertFalse((self.ws / ".agent" / "archive").exists())


if __name__ == "__main__":
    unittest.main()
