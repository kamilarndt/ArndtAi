"""Testy drenu powiadomien (T26, #31): stdlib, zero sieci, zero binarki.

`drain()` przyjmuje `smtp_cls` (stub zamiast `smtplib.SMTP`) i `notify_send`
(jawna sciezka / `None` = brak binarki), wiec testy maila i desktopu nie
dotykaja sieci ani systemu. Testy CLI ida przez `run_host`, ale dren nie
spawnuje perimetru — binarka nie jest potrzebna.
"""

from __future__ import annotations

import fcntl
import json
import stat
import threading
import unittest
from pathlib import Path
from unittest import mock

from ardntai_py import notify as notify_mod
from ardntai_py import sessions as sessions_mod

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
        self.tls_contexts: list = []
        self.quitted = False
        FakeSMTP.instances.append(self)

    def starttls(self, context=None) -> None:
        self.tls_contexts.append(context)

    def login(self, user, password) -> None:
        self.logins.append((user, password))

    def sendmail(self, frm, to, msg) -> None:
        self.sent.append((frm, to, msg))

    def quit(self) -> None:
        self.quitted = True


class NoStarttlsSMTP(FakeSMTP):
    """Serwer bez STARTTLS: `starttls` rzuca jak `smtplib.SMTPNotSupportedError`."""

    def starttls(self, context=None) -> None:
        raise RuntimeError("STARTTLS not supported")


class PlainSMTP:
    """Stub bez `starttls` w ogole (serwer plaintext-only, np. lokalny dev)."""

    instances: list = []

    def __init__(self, host, port, timeout=None) -> None:
        self.sent: list[tuple] = []
        PlainSMTP.instances.append(self)

    def login(self, user, password) -> None:
        pass

    def sendmail(self, frm, to, msg) -> None:
        self.sent.append((frm, to, msg))

    def quit(self) -> None:
        pass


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
                      "skipped": 0, "denied": 0, "bad": 0, "locked": False}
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

    def test_tresc_po_podwojnym_myslniku(self) -> None:
        seed_outbox(self.ws, ["[1] channel=a --rf --danger"])
        with mock.patch.object(
            notify_mod.subprocess, "run"
        ) as run:
            run.return_value = mock.Mock(returncode=0)
            summary = notify_mod.drain(
                self.ws,
                ["desktop"],
                out=lambda line: None,
                notify_send="/usr/bin/notify-send",
                emit_transcript=False,
            )
        self.assertEqual(summary["delivered"], 1)
        argv = run.call_args[0][0]
        self.assertEqual(argv[:3], ["/usr/bin/notify-send", "ArndtAI", "--"])
        self.assertEqual(argv[3], "(a) --rf --danger")


class DrainMailTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        FakeSMTP.instances.clear()
        PlainSMTP.instances.clear()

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
        # TLS przed loginem: starttls z kontekstem weryfikujacym certyfikat.
        self.assertEqual(len(first.tls_contexts), 1)
        self.assertIsNotNone(first.tls_contexts[0])
        self.assertEqual(first.logins, [("agent@example.com", "s3kret-h4slo")])
        self.assertEqual(first.sent[0][1], ["czlowiek@example.com"])
        self.assertIn("hej swiecie", first.sent[0][2])
        self.assertTrue(first.quitted)

    def test_bez_starttls_to_denied_przed_loginem(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws)
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=NoStarttlsSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["denied"], 2)
        self.assertEqual(summary["delivered"], 0)
        # Ani login, ani tresc nie wyszly: zero wysylki po odmowie TLS.
        for instance in FakeSMTP.instances:
            self.assertEqual(instance.logins, [])
            self.assertEqual(instance.sent, [])
        self.assertIn("STARTTLS", "\n".join(lines))

    def test_localhost_only_zwalnia_lokalny_bez_tls(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, smtp_host="127.0.0.1", smtp_tls="localhost-only")
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=PlainSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["delivered"], 2)
        total_sent = sum(len(inst.sent) for inst in PlainSMTP.instances)
        self.assertEqual(total_sent, 2)

    def test_localhost_only_zdalny_bez_tls_to_denied(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, smtp_tls="localhost-only")
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=NoStarttlsSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["denied"], 2)
        self.assertEqual(summary["delivered"], 0)

    def test_zly_tryb_tls_to_skip(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, smtp_tls="never")
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(FakeSMTP.instances, [])
        self.assertIn("smtp_tls", "\n".join(lines))

    def test_zly_port_to_skip(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, smtp_port="abc")
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(FakeSMTP.instances, [])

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


class DrainPassFileTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        FakeSMTP.instances.clear()
    def test_symlink_poza_agent_to_denied_bez_odczytu(self) -> None:
        seed_outbox(self.ws)
        canary = self.ws / "canary-secret.txt"
        canary.write_text("KANAREK-TAJNY-xyz\n", encoding="utf-8")
        agent = self.ws / ".agent"
        (agent / "evil-pass").symlink_to(canary)
        seed_config(self.ws, pass_file="evil-pass")
        lines: list[str] = []
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lines.append,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["denied"], 2)
        self.assertEqual(summary["delivered"], 0)
        self.assertEqual(FakeSMTP.instances, [])
        blob = "\n".join(lines)
        self.assertIn("containment", blob)
        # Zero odczytu: kanarek w zadnym wyjsciu ani pliku drenu.
        self.assertNotIn("KANAREK-TAJNY-xyz", blob)
        for path in (
            self.ws / ".agent" / "outbox" / "delivered.jsonl",
            self.ws / ".agent" / "transcripts" / "notify-drain.jsonl",
        ):
            if path.is_file():
                self.assertNotIn(
                    "KANAREK-TAJNY-xyz", path.read_text(encoding="utf-8")
                )
        rows = read_jsonl(self.ws / ".agent" / "outbox" / "delivered.jsonl")
        self.assertTrue(all(row["decision"] == "denied" for row in rows))

    def test_escape_kropka_kropka_to_denied(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws, pass_file="../../x")
        summary = notify_mod.drain(
            self.ws, ["mail"], out=lambda line: None,
            smtp_cls=FakeSMTP, emit_transcript=False,
        )
        self.assertEqual(summary["denied"], 2)
        self.assertEqual(FakeSMTP.instances, [])


class DrainLockTest(WorkspaceCase):
    def test_drugi_dren_widzi_lock(self) -> None:
        seed_outbox(self.ws)
        outbox_log = self.ws / ".agent" / "outbox" / "notifications.log"
        holder = open(outbox_log, "r", encoding="utf-8")
        self.addCleanup(holder.close)
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        summary = notify_mod.drain(
            self.ws, ["log"], out=lambda line: None, emit_transcript=False
        )
        self.assertTrue(summary["locked"])
        self.assertEqual(summary["delivered"], 0)
        self.assertEqual(summary["total"], 0)

    def test_wspolbiezne_dreny_nie_dubluja(self) -> None:
        seed_outbox(self.ws)
        results: list[dict] = []
        errors: list[BaseException] = []

        def run() -> None:
            try:
                results.append(
                    notify_mod.drain(
                        self.ws, ["log"],
                        out=lambda line: None, emit_transcript=False,
                    )
                )
            except BaseException as exc:  # noqa: BLE001 — zebrac, nie zgubic
                errors.append(exc)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        # Dokladnie jeden wygral (drugi ma locked albo zastal juz oznaczone).
        self.assertEqual(
            sum(r["delivered"] for r in results), 2,
            [ (r["delivered"], r["locked"], r["skipped"]) for r in results ],
        )
        rows = read_jsonl(self.ws / ".agent" / "outbox" / "delivered.jsonl")
        self.assertEqual(len(rows), 2)


class DrainAllTest(WorkspaceCase):
    def setUp(self) -> None:
        super().setUp()
        FakeSMTP.instances.clear()

    def _stub_desktop(self) -> str:
        stub = self.ws / "bin" / "notify-send"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return str(stub)

    def test_all_liczy_per_backend(self) -> None:
        seed_outbox(self.ws)
        seed_config(self.ws)
        summary = notify_mod.drain(
            self.ws, ["all"], out=lambda line: None,
            smtp_cls=FakeSMTP, notify_send=self._stub_desktop(),
            emit_transcript=False,
        )
        self.assertEqual(summary["backend"], ["log", "desktop", "mail"])
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["delivered"], 6)
        self.assertEqual(summary["skipped"], 0)
        self.assertEqual(summary["denied"], 0)
        self.assertEqual(summary["bad"], 0)
        per_backend: dict[str, int] = {}
        for row in read_jsonl(self.ws / ".agent" / "outbox" / "delivered.jsonl"):
            per_backend[row["backend"]] = per_backend.get(row["backend"], 0) + 1
        self.assertEqual(per_backend, {"log": 2, "desktop": 2, "mail": 2})

    def test_all_mieszane_decyzje(self) -> None:
        seed_outbox(self.ws)
        # Brak konfigu (mail SKIP) i brak binarki (desktop SKIP), log dostarcza.
        summary = notify_mod.drain(
            self.ws, ["all"], out=lambda line: None,
            smtp_cls=FakeSMTP, notify_send=None, emit_transcript=False,
        )
        self.assertEqual(summary["delivered"], 2)
        self.assertEqual(summary["skipped"], 4)
        self.assertEqual(summary["denied"], 0)

    def test_dren_niewidoczny_na_liscie_sesji(self) -> None:
        seed_outbox(self.ws)
        notify_mod.drain(self.ws, ["log"], out=lambda line: None)
        self.assertTrue(
            (self.ws / ".agent" / "transcripts" / "notify-drain.jsonl").is_file()
        )
        ids = [row["id"] for row in sessions_mod.list_sessions(self.ws)]
        self.assertNotIn("notify-drain", ids)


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
        # Tylko pusty katalog na PATH: notify-send na pewno nie istnieje.
        env["PATH"] = str(path_dir)
        proc = run_host(
            ["-w", str(self.ws), "--notify-drain", "--backend", "all"],
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # log dostarcza 2, desktop SKIP 2 (brak binarki), mail SKIP 2 (port 9
        # zamkniety, zero sieci) — dren nie pada.
        self.assertIn(
            "DRAIN backend=log,desktop,mail total=2 delivered=2 "
            "skipped=4 denied=0 bad=0",
            proc.stdout,
        )


if __name__ == "__main__":
    unittest.main()
