"""Testy drenu powiadomien (T26, #31): stdlib, zero sieci, zero binarki.

`drain()` przyjmuje `smtp_cls` (stub zamiast `smtplib.SMTP`) i `notify_send`
(jawna sciezka / `None` = brak binarki), wiec testy maila i desktopu nie
dotykaja sieci ani systemu. Testy CLI ida przez `run_host`, ale dren nie
spawnuje perimetru — binarka nie jest potrzebna.
"""

from __future__ import annotations

import json
import os
import stat
import unittest
from pathlib import Path

from ardntai_py import notify as notify_mod

from util import WorkspaceCase, host_env, run_host


OUTBOX_LINES = [
    "[1700000000] channel=default hej swiecie",
    "[1700000001] channel=alerts cos waznego",
]

WS_WITH_BIN = "ardntai-t26-"


class FakeSMTP:
    """Stub `smtplib.SMTP`: zero sieci, zapisuje co by wyslal."""

    instances: list = []

    def __init__(self, host, port, timeout=None) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.logins: list[tuple] = []
        self.sent: list[tuple] = []
        self.quitted = False
        FakeSMTP.instances.append(self)

    def login(self, user, password) -> None:
        self.logins.append((user, password))

    def sendmail(self, frm, to, msg) -> None:
        self.sent.append((frm, to, msg))

    def quit(self) -> None:
        self.quitted = True


class FailingSMTP(FakeSMTP):
    def sendmail(self, frm, to, msg) -> None:
        raise ConnectionRefusedError("pudlo")


def seed_outbox(ws: Path, lines: list[str] | None = None) -> Path:
    outbox = ws / ".agent" / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    (outbox / "notifications.log").write_text(
        "\n".join(lines if lines is not None else OUTBOX_LINES) + "\n",
        encoding="utf-8",
    )
    return outbox


def seed_config(ws: Path, password: str = "s3kret-h4slo", **over: object) -> Path:
    agent = ws / ".agent"
    agent.mkdir(parents=True, exist_ok=True)
    secret = agent / "smtp-pass.txt"
    secret.write_text(password + "\n", encoding="utf-8")
    cfg = {
        "smtp_host": "poczta.example",
        "smtp_port": 587,
        "user": "agent@example.com",
        "pass_file": "smtp-pass.txt",
        "from": "agent@example.com",
        "to": "czlowiek@example.com",
        "to_allowlist": ["czlowiek@example.com"],
    }
    cfg.update(over)
    (agent / "notify.json").write_text(json.dumps(cfg), encoding="utf-8")
    return agent / "notify.json"


def read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class ParseTest(unittest.TestCase):
    def test_format_perymetru(self) -> None:
        entry = notify_mod.parse_line("[123] channel=default hej")
        assert entry is not None
        self.assertEqual(
            entry, {"ts": "123", "channel": "default", "message": "hej"}
        )

    def test_zle_wiersze_to_none(self) -> None:
        for raw in ("", "zwykly tekst", "[123] bez kanalu", "[x] channel=a   "):
            self.assertIsNone(notify_mod.parse_line(raw), raw)


class DrainLogTest(WorkspaceCase):
    def test_dostarcza_i_drukuje_czytelnie(self) -> None:
        seed_outbox(self.ws)
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["log"], out=lines.append, emit_transcript=True
        )
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["delivered"], 2)
        self.assertEqual(summary["bad"], 0)
        printed = "\n".join(lines)
        self.assertIn("hej swiecie", printed)
        self.assertIn("cos waznego", printed)

    def test_rerun_idempotentny(self) -> None:
        seed_outbox(self.ws)
        first = notify_mod.drain(
            self.ws, ["log"], out=lambda line: None, emit_transcript=False
        )
        delivered_path = self.ws / ".agent" / "outbox" / "delivered.jsonl"
        before = delivered_path.read_text(encoding="utf-8")
        second = notify_mod.drain(
            self.ws, ["log"], out=lambda line: None, emit_transcript=False
        )
        self.assertEqual(first["delivered"], 2)
        self.assertEqual(second["delivered"], 0)
        self.assertEqual(second["skipped"], 2)
        self.assertEqual(delivered_path.read_text(encoding="utf-8"), before)

    def test_zly_wiersz_nie_blokuje_reszty(self) -> None:
        seed_outbox(
            self.ws,
            ["[1] channel=a pierwsza", "TO NIE JEST WPIS", "[2] channel=b druga"],
        )
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["log"], out=lines.append, emit_transcript=False
        )
        self.assertEqual(summary["bad"], 1)
        self.assertEqual(summary["delivered"], 2)
        printed = "\n".join(lines)
        self.assertIn("pierwsza", printed)
        self.assertIn("druga", printed)

    def test_brak_outboxu_to_zero(self) -> None:
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["log"], out=lines.append, emit_transcript=False
        )
        self.assertEqual(
            summary, {"backend": ["log"], "total": 0, "delivered": 0,
                      "skipped": 0, "denied": 0, "bad": 0}
        )

    def test_wpis_notify_delivered_w_transkrypcie(self) -> None:
        seed_outbox(self.ws)
        notify_mod.drain(self.ws, ["log"], out=lambda line: None)
        transcript = self.ws / ".agent" / "transcripts" / "notify-drain.jsonl"
        rows = read_jsonl(transcript)
        kinds = [row["kind"] for row in rows]
        self.assertIn("notify_delivered", kinds)
        first = next(row for row in rows if row["kind"] == "notify_delivered")
        self.assertEqual(first["backend"], "log")
        self.assertEqual(first["decision"], "delivered")
        self.assertIn("id", first)


class DrainDesktopTest(WorkspaceCase):
    def test_brak_binarki_to_skip(self) -> None:
        seed_outbox(self.ws)
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws,
            ["desktop"],
            out=lines.append,
            notify_send=None,
            emit_transcript=False,
        )
        self.assertEqual(summary["delivered"], 0)
        self.assertEqual(summary["skipped"], 2)
        self.assertIn("brak notify-send", "\n".join(lines))
        # SKIP nie jest finalny: brak wpisu, rerun sprobuje ponownie.
        self.assertFalse(
            (self.ws / ".agent" / "outbox" / "delivered.jsonl").exists()
        )

    def test_stub_notify_send_dostarcza(self) -> None:
        seed_outbox(self.ws)
        stub = self.ws / "bin" / "notify-send"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        summary = notify_mod.drain(
            self.ws,
            ["desktop"],
            out=lambda line: None,
            notify_send=str(stub),
            emit_transcript=False,
        )
        self.assertEqual(summary["delivered"], 2)


class DrainMailTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        FakeSMTP.instances.clear()

    def test_wysylka_przez_stub(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws)
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["delivered"], 2)
        self.assertEqual(len(FakeSMTP.instances), 2)
        first = FakeSMTP.instances[0]
        self.assertEqual((first.host, first.port), ("poczta.example", 587))
        self.assertEqual(first.logins, [("agent@example.com", "s3kret-h4slo")])
        self.assertEqual(first.sent[0][1], ["czlowiek@example.com"])
        self.assertIn("hej swiecie", first.sent[0][2])
        self.assertTrue(first.quitted)

    def test_spoza_allowlisty_odmowa_przed_wysylka(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, to="obcy@example.com")
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["denied"], 2)
        self.assertEqual(summary["delivered"], 0)
        # Odmowa przed wysylka: stub w ogole nie polaczony.
        self.assertEqual(FakeSMTP.instances, [])
        rows = read_jsonl(self.ws / ".agent" / "outbox" / "delivered.jsonl")
        self.assertTrue(all(row["decision"] == "denied" for row in rows))

    def test_brak_konfigu_to_skip(self) -> None:
        seed_outbox(self.ws)
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(FakeSMTP.instances, [])
        self.assertIn("brak konfigu", "\n".join(lines))

    def test_blad_smtp_to_skip(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws)
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=FailingSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(summary["delivered"], 0)

    def test_haslo_nigdzie_nie_wycieka(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, password="T4jne-h4slo-xyz")
        lines: list[str] = []
        notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=True,
        )
        notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=True,
        )
        blob = "\n".join(lines)
        self.assertNotIn("T4jne-h4slo-xyz", blob)
        for path in (
            self.ws / ".agent" / "outbox" / "delivered.jsonl",
            self.ws / ".agent" / "transcripts" / "notify-drain.jsonl",
        ):
            self.assertNotIn("T4jne-h4slo-xyz", path.read_text(encoding="utf-8"))


class DrainCliTest(WorkspaceCase):
    def test_cli_log_end_to_end(self) -> None:
        seed_outbox(self.ws)
        proc = run_host(
            ["-w", str(self.ws), "--notify-drain"], env=host_env()
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("hej swiecie", proc.stdout)
        self.assertIn("DRAIN", proc.stdout)
        again = run_host(["-w", str(self.ws), "--notify-drain"], env=host_env())
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("already", again.stdout)

    def test_cli_backend_bez_flagi_to_blad(self) -> None:
        proc = run_host(
            ["-w", str(self.ws), "--backend", "mail"], env=host_env()
        )
        self.assertEqual(proc.returncode, 2)

    def test_cli_wszystkie_backendy(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, smtp_host="127.0.0.1", smtp_port=9)
        env = host_env()
        path_dir = self.ws / "nosen"
        path_dir.mkdir(parents=True, exist_ok=True)
        env["PATH"] = str(path_dir) + os.pathsep + env.get("PATH", "")
        proc = run_host(
            ["-w", str(self.ws), "--notify-drain", "--backend", "all"],
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # log dostarcza, desktop SKIP (brak binarki), mail SKIP (port 9
        # zamkniety, zero sieci) — dren nie pada.
        self.assertIn("DRAIN", proc.stdout)


if __name__ == "__main__":
    unittest.main()
