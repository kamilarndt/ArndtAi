"""Raport „praca przede mna" (T24, #29): pointer, lista od pointera, licznik tla.

Tylko stdlib; e2e z prawdziwym perimetrem wymaga binarki (`require_binary`),
reszta pisze transkrypty recznie i nie potrzebuje perimetru.
"""

from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ardntai_py import checkin as checkin_mod
from tests.util import WorkspaceCase, require_binary, run_host


def write_transcript(ws: Path, session: str, kinds: list[tuple]) -> None:
    directory = ws / ".agent" / "transcripts"
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / (session + ".jsonl"), "w", encoding="utf-8") as handle:
        for at, kind, data in kinds:
            handle.write(
                json.dumps({"at": at, "kind": kind, "data": data}, ensure_ascii=False)
                + "\n"
            )


class PointerTest(WorkspaceCase):
    def test_brak_pointera_to_pierwszy_checkin(self) -> None:
        self.assertIsNone(checkin_mod.read_pointer(self.ws))
        self.assertIsNone(checkin_mod.pointer_epoch(None))
        payload = checkin_mod.report(self.ws)
        self.assertTrue(payload["first_checkin"])
        self.assertIsNone(payload["pointer"])
        self.assertFalse(payload["pointer_invalid"])

    def test_checkin_zapisuje_iso_a_odczyt_je_parsuje(self) -> None:
        stamp = checkin_mod.write_pointer(self.ws)
        self.assertEqual(checkin_mod.read_pointer(self.ws), stamp)
        self.assertIn(".", stamp, "pointer niesie mikrosekundy (granica bez dubla)")
        epoch = checkin_mod.pointer_epoch(stamp)
        self.assertIsNotNone(epoch)
        self.assertAlmostEqual(epoch, time.time(), delta=120)
        self.assertFalse(checkin_mod.report(self.ws)["first_checkin"])

    def test_pointer_z_mikrosekundami_parsuje_sie_z_ulamek(self) -> None:
        epoch = checkin_mod.pointer_epoch("1970-01-01T00:00:10.500000+00:00")
        self.assertAlmostEqual(epoch, 10.5, places=3)

    def test_zepsuty_pointer_to_pierwszy_checkin_z_flaga(self) -> None:
        path = self.ws / ".agent" / "last_checkin"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("nie-data\n", encoding="utf-8")
        payload = checkin_mod.report(self.ws)
        self.assertTrue(payload["first_checkin"])
        self.assertTrue(payload["pointer_invalid"])
        self.assertEqual(payload["pointer"], "nie-data")

    def test_format_z_przyjmuje_utc(self) -> None:
        epoch = checkin_mod.pointer_epoch("2026-12-10T15:00:00Z")
        self.assertIsNotNone(epoch)
        self.assertGreater(epoch, 0)


class ReportTest(WorkspaceCase):
    def test_lista_od_pointera_pomija_starsze(self) -> None:
        write_transcript(
            self.ws,
            "s-1",
            [
                (100, "task_start", {"task": "stare"}),
                (100, "task_end", {"status": "DONE"}),
                (200, "task_start", {"task": "nowe"}),
                (200, "tool_call", {"step": 1, "tool": "fs.read", "args": {"path": "a"}}),
                (200, "task_end", {"status": "DONE"}),
            ],
        )
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:02:30+00:00")  # epoch 150
        payload = checkin_mod.report(self.ws)
        self.assertFalse(payload["first_checkin"])
        self.assertEqual(payload["total_events"], 3)
        self.assertTrue(all(item["at"] >= 150 for item in payload["events"]))
        kinds = [item["kind"] for item in payload["events"]]
        self.assertIn("tool_call", kinds)
        self.assertNotIn("denied", kinds)

    def test_licznik_tla_ticki_workery_eventy(self) -> None:
        agent = self.ws / ".agent"
        agent.mkdir(parents=True, exist_ok=True)
        (agent / "policies.log").write_text(
            json.dumps({"at": 100, "policy": "a", "effect": "SUPPRESS"}) + "\n"
            + json.dumps({"at": 300, "policy": "a", "effect": "SPAWN"}) + "\n",
            encoding="utf-8",
        )
        (agent / "trigger_inbox.jsonl").write_text(
            json.dumps({"at": 300, "kind": "denied", "tool": "x", "reason": "y"}) + "\n",
            encoding="utf-8",
        )
        write_transcript(
            self.ws, "worker-a-1-2", [(300, "task_end", {"status": "DONE"})]
        )
        write_transcript(self.ws, "s-1", [(300, "task_end", {"status": "DONE"})])
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:03:20+00:00")  # epoch 200
        background = checkin_mod.report(self.ws)["background"]
        self.assertEqual(background["ticks"], 1)
        self.assertEqual(background["events"], 1)
        self.assertEqual(background["workers"], 1)
        self.assertEqual(background["total"], 3)

    def test_mikrosekundy_tna_zdarzenia_sprzed_checkinu_w_tej_samej_sekundzie(
        self,
    ) -> None:
        # Pointer 10.5: eventy z sekundy 10 (przed checkinem) odpadaja,
        # event z sekundy 11 wchodzi dokladnie raz — bez dubla granicy.
        write_transcript(
            self.ws,
            "s-1",
            [
                (10, "task_start", {"task": "przed"}),
                (10, "task_end", {"status": "DONE"}),
                (11, "task_start", {"task": "po"}),
                (11, "task_end", {"status": "DONE"}),
            ],
        )
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:00:10.500000+00:00")
        payload = checkin_mod.report(self.ws)
        self.assertFalse(payload["first_checkin"])
        self.assertEqual(payload["total_events"], 2)
        self.assertTrue(all(item["at"] == 11 for item in payload["events"]))
        summaries = [item["summary"] for item in payload["events"]]
        self.assertTrue(any("po" in s for s in summaries))
        self.assertFalse(any("przed" in s for s in summaries))

    def test_calkowity_pointer_wlacza_zdarzenie_z_granicy_raz(self) -> None:
        # Kompatybilnosc wstecz: pointer bez ulamka, event dokladnie
        # na granicy wchodzi dokladnie raz (filtr `>=`, brak duplikatow).
        write_transcript(
            self.ws, "s-1", [(150, "task_end", {"status": "DONE"})]
        )
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:02:30+00:00")
        payload = checkin_mod.report(self.ws)
        self.assertEqual(payload["total_events"], 1)
        self.assertEqual(payload["events"][0]["at"], 150)

    def test_tlo_to_suma_sygnalow_bez_dedupu(self) -> None:
        # Ten sam lancuch: tick SPAWN + sesja workera + wpis w inboxie
        # liczy sie trzy razy — to sygnaly, nie unikalne akcje.
        agent = self.ws / ".agent"
        agent.mkdir(parents=True, exist_ok=True)
        (agent / "policies.log").write_text(
            json.dumps(
                {"at": 300, "policy": "p", "effect": "SPAWN", "session": "worker-p-9-9"}
            )
            + "\n",
            encoding="utf-8",
        )
        (agent / "trigger_inbox.jsonl").write_text(
            json.dumps({"at": 300, "kind": "tick", "policy": "p"}) + "\n",
            encoding="utf-8",
        )
        write_transcript(self.ws, "worker-p-9-9", [(300, "task_end", {"status": "DONE"})])
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:03:20+00:00")
        background = checkin_mod.report(self.ws)["background"]
        self.assertEqual(background["ticks"], 1)
        self.assertEqual(background["workers"], 1)
        self.assertEqual(background["events"], 1)
        self.assertEqual(
            background["total"],
            background["ticks"] + background["workers"] + background["events"],
        )
        self.assertEqual(background["total"], 3)

    def test_raport_niesie_wersje(self) -> None:
        self.assertEqual(checkin_mod.report(self.ws)["v"], 1)
        proc = run_host(["-w", str(self.ws), "--since-checkin", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["v"], 1)

    def test_duzy_transkrypt_strumieniowo_szybko(self) -> None:
        # ~2 MB transkryptu, prawie wszystko sprzed pointera: odczyt
        # linia po linii, w pamieci tylko dopasowania.
        directory = self.ws / ".agent" / "transcripts"
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / "big.jsonl", "w", encoding="utf-8") as handle:
            for index in range(20000):
                handle.write(
                    json.dumps(
                        {"at": 100, "kind": "thought", "data": {"thought": "x" * 60}},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            for _ in range(3):
                handle.write(
                    json.dumps(
                        {"at": 300, "kind": "task_end", "data": {"status": "DONE"}},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        checkin_mod.write_pointer(self.ws, "1970-01-01T00:03:20+00:00")
        started = time.monotonic()
        payload = checkin_mod.report(self.ws)
        elapsed = time.monotonic() - started
        self.assertEqual(payload["total_events"], 3)
        self.assertLess(elapsed, 10, "strumien ma byc szybki, nie ladowac pliku")

    def test_brak_stanu_to_pusta_lista_exit_0(self) -> None:
        proc = run_host(["-w", str(self.ws), "--since-checkin"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("pierwszy check-in", proc.stdout)
        self.assertFalse((self.ws / ".agent").exists())
        proc = run_host(["-w", str(self.ws), "--since-checkin", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["events"], [])
        self.assertEqual(payload["background"]["total"], 0)

    def test_since_checkin_nie_tworzy_sesji(self) -> None:
        before = sorted((self.ws / ".agent").rglob("*")) if (self.ws / ".agent").exists() else []
        proc = run_host(["-w", str(self.ws), "--since-checkin", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        after = sorted((self.ws / ".agent").rglob("*")) if (self.ws / ".agent").exists() else []
        self.assertEqual(before, after)

    def test_checkin_przesuwa_pointer(self) -> None:
        proc = run_host(["-w", str(self.ws), "--checkin"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("checkin:", proc.stdout)
        stamp = checkin_mod.read_pointer(self.ws)
        self.assertIsNotNone(stamp)
        self.assertAlmostEqual(checkin_mod.pointer_epoch(stamp), time.time(), delta=120)

    def test_e2e_zadanie_laduje_w_raporcie_po_checkinie(self) -> None:
        case = self
        require_binary(case)
        proc = run_host(
            ["-w", str(self.ws), "write a.txt :: alfa"],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = run_host(["-w", str(self.ws), "--checkin"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Pointer ma mikrosekundy: zadanie musi zaczac sie w pozniejszej
        # sekundzie sciennej, inaczej jego eventy dziela sekunde z checkinem
        # i (udokumentowane ryzyko) wypadna z raportu. Czekamy < 1 s.
        stamp_epoch = checkin_mod.pointer_epoch(checkin_mod.read_pointer(self.ws))
        deadline = time.time() + 5
        while int(time.time()) <= int(stamp_epoch) and time.time() < deadline:
            time.sleep(0.05)
        proc = run_host(["-w", str(self.ws), "write b.txt :: beta"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = run_host(["-w", str(self.ws), "--since-checkin", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["first_checkin"])
        kinds = [item["kind"] for item in payload["events"]]
        self.assertIn("task_start", kinds)
        self.assertIn("task_end", kinds)
        summaries = " ".join(item["summary"] for item in payload["events"])
        self.assertIn("b.txt", summaries)


if __name__ == "__main__":
    unittest.main()
