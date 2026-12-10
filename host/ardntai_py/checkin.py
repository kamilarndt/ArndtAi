"""Raport „praca przede mna" (T24, #29).

Miara z filmu 52JX83rGPLc [00:21:00-00:21:15]: uzyteczna praca wykonana bez
Ciebie. TUI w trybie hosta pokazuje ja na starcie (`--since-checkin`).

Pointer `.agent/last_checkin` to ISO timestamp (UTC, z mikrosekundami)
ostatniego swiadomego spojrzenia. `--since-checkin` skanuje
`state.db`/transkrypty od pointera: lista zdarzen/decyzji/wynikow + licznik
uruchomien w tle (tick/worker/event). `--checkin` przesuwa pointer na teraz.
Oba tryby sa tylko do odczytu wobec sesji: nie tworza sesji ani efektow;
brak stanu to pusta lista, exit 0.

Granica: transkrypty maja rozdzielczosc 1 s (`at` = int), a pointer niesie
mikrosekundy, wiec filtr `at >= since` odcina dokladnie zdarzenia sprzed
chwili checkinu — takze te z tej samej sekundy sciennej. Odwrotna strona
medalu (udokumentowane ryzyko): zdarzenie z tej samej sekundy co checkin,
ale fizycznie po nim, ma ten sam calkowity `at` i tez wypadnie z raportu.
W praktyce checkin dzieli serie pracy, wiec sekunda graniczna jest pusta.

Odczyt jest strumieniowy (linia po linii): w pamieci laduja tylko
dopasowania (cap `MAX_EVENTS`, reszta w `total_events`), wiec wielkie
transkrypty nie rosna w RAM. Licznik tla to suma sygnalow
(tick + worker + event) bez deduplikacji — jeden lancuch moze liczyc sie
w kilku miejscach; to sygnaly, nie unikalne akcje.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import sessions as sessions_mod

POINTER_FILE = Path(".agent") / "last_checkin"

# Kindy, ktore wchodza do raportu (reszta transkryptu to szum techniczny).
REPORT_KINDS = frozenset(
    {
        "task_start",
        "provider_decision",
        "thought",
        "tool_call",
        "tool_result",
        "tool_result_cached",
        "tool_result_unknown",
        "task_end",
        "summary",
        "denied",
        "error",
    }
)

#: Ile pozycji z listy trafia do raportu (reszta liczy sie w `total_events`).
MAX_EVENTS = 50

#: Ile pozycji trafia do podsumowania tekstowego / sekcji TUI.
MAX_TEXT_ROWS = 10


def now_iso() -> str:
    """Teraz w UTC, ISO 8601 z mikrosekundami (`+00:00`, nigdy `Z`).

    Mikrosekundy sa istotne: transkrypty maja `at` z rozdzielczoscia 1 s,
    wiec pointer z sama sekunda nie odroznilby zdarzen sprzed checkinu od
    tych po nim w tej samej sekundzie (dubel granicy, T24 review).
    """
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def read_pointer(workspace: Path) -> str | None:
    """Surowy pointer albo `None`, gdy go nie ma; niczego nie tworzy."""
    try:
        text = (Path(workspace) / POINTER_FILE).read_text(encoding="utf-8")
    except OSError:
        return None
    text = text.strip()
    return text or None


def pointer_epoch(raw: str | None) -> float | None:
    """Pointer jako epoch; `None` = brak pointera albo nieparsowalny."""
    if not raw:
        return None
    candidate = raw.strip()
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def write_pointer(workspace: Path, now: str | None = None) -> str:
    """Przesun pointer na teraz (jedyny zapis tego modulu)."""
    stamp = now or now_iso()
    path = Path(workspace) / POINTER_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(stamp + "\n", encoding="utf-8")
    return stamp


def _at(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _short(text: str, limit: int = 80) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def summarize(kind: str, data: dict) -> str:
    """Jednolinijkowy opis zdarzenia do listy i sekcji TUI."""
    if kind == "task_start":
        return "zadanie: " + _short(data.get("task") or data.get("text") or "")
    if kind in ("provider_decision", "thought"):
        thought = str(data.get("thought") or "").strip()
        if not thought and data.get("tool"):
            thought = "plan: {}".format(data.get("tool"))
        return "decyzja: " + _short(thought or data.get("tool") or "")
    if kind == "tool_call":
        args = data.get("args") if isinstance(data.get("args"), dict) else {}
        detail = str(args.get("path") or args.get("content") or "") if args else ""
        return "wywolanie: {} {}".format(data.get("tool") or "?", _short(detail, 40)).rstrip()
    if kind in ("tool_result", "tool_result_cached", "tool_result_unknown"):
        if data.get("ok") is True:
            return "wynik: {} ok ({} B)".format(data.get("tool") or "?", data.get("bytes") or 0)
        return "wynik: {} {}".format(
            data.get("tool") or "?", data.get("code") or data.get("reason") or "blad"
        )
    if kind in ("task_end", "summary"):
        return "koniec: {}".format(data.get("status") or data.get("host_status") or "?")
    if kind == "denied":
        return "odmowa: {} ({})".format(data.get("tool") or "?", data.get("reason") or "?")
    if kind == "error":
        return "blad: " + _short(data.get("message") or "")
    return _short(kind)


def _iter_transcript_events(path: Path):
    """Zdarzenia z jednego transkryptu, strumieniowo linia po linii.

    Ta sama normalizacja ksztaltow co `sessions.read_events` (platte wpisy
    `SessionLog` vs kontrakt z `data`), ale generator: caly plik nigdy nie
    laduje sie do pamieci, wiec wielkie transkrypty kosztuja O(1) RAM.
    Uszkodzone linie sa pomijane, brak pliku daje pusty strumien.
    """
    try:
        handle = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(value, dict):
                continue
            if not isinstance(value.get("data"), dict):
                value = {
                    "kind": value.get("kind", ""),
                    "at": value.get("at", 0),
                    "data": {
                        key: item
                        for key, item in value.items()
                        if key not in ("kind", "at")
                    },
                }
            yield value


def collect_events(workspace: Path, since: float | None) -> list[dict]:
    """Zdarzenia z transkryptow od `since` (None = od poczatku), od najstarszych.

    Strumieniowo: w pamieci laduja tylko dopasowania (cap `MAX_EVENTS`
    w `report`), licznik `total_events` nie trzyma tresci.
    """
    directory = Path(workspace) / sessions_mod.TRANSCRIPTS
    if not directory.is_dir():
        return []
    try:
        paths = sorted(directory.glob("*.jsonl"))
    except OSError:
        return []
    events: list[dict] = []
    for path in paths:
        for event in _iter_transcript_events(path):
            kind = str(event.get("kind") or "")
            if kind not in REPORT_KINDS:
                continue
            at = _at(event.get("at"))
            if since is not None and (at is None or at < since):
                continue
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            events.append(
                {
                    "at": int(at) if at is not None else 0,
                    "session": path.stem,
                    "kind": kind,
                    "summary": summarize(kind, data),
                }
            )
    events.sort(key=lambda item: (int(item["at"]), str(item["session"]), str(item["kind"])))
    return events


def count_background(workspace: Path, since: float | None) -> dict:
    """Suma sygnalow w tle od `since`: ticki + workery + eventy inboxu.

    Bez deduplikacji: jeden lancuch (np. tick -> worker) liczy sie w kazdym
    miejscu, w ktorym zostawil slad. To sygnaly aktywnosci, nie unikalne
    akcje — taniej niz sledzenie ID lancucha, a do miary „ile sie dzialo"
    wystarcza.
    """
    ticks = 0
    log_path = Path(workspace) / ".agent" / "policies.log"
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        at = _at(entry.get("at"))
        if since is None or (at is not None and at >= since):
            ticks += 1
    inbox_events = 0
    inbox_path = Path(workspace) / ".agent" / "trigger_inbox.jsonl"
    try:
        inbox_lines = inbox_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        inbox_lines = []
    for line in inbox_lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        at = _at(entry.get("at"))
        if since is None or (at is not None and at >= since):
            inbox_events += 1
    workers = 0
    try:
        rows = sessions_mod.list_sessions(workspace)
    except Exception:  # noqa: BLE001 — raport nie moze wysadzic startu TUI
        rows = []
    for row in rows:
        if not str(row.get("id") or "").startswith("worker-"):
            continue
        last_at = row.get("last_at")
        if since is None or (
            isinstance(last_at, (int, float)) and float(last_at) >= since
        ):
            workers += 1
    return {
        "ticks": ticks,
        "workers": workers,
        "events": inbox_events,
        "total": ticks + workers + inbox_events,
    }


def report(workspace: Path) -> dict:
    """Pelny raport: pointer, zdarzenia od pointera, licznik tla. Tylko odczyt."""
    workspace = Path(workspace)
    raw = read_pointer(workspace)
    since = pointer_epoch(raw)
    first = raw is None or since is None
    if first:
        since = None
    events = collect_events(workspace, since)
    background = count_background(workspace, since)
    return {
        "v": 1,
        "pointer": raw,
        "pointer_invalid": bool(raw is not None and pointer_epoch(raw) is None),
        "first_checkin": first,
        "since": since,
        "now": int(time.time()),
        "events": events[:MAX_EVENTS],
        "total_events": len(events),
        "truncated": len(events) > MAX_EVENTS,
        "background": background,
    }


def render_text(payload: dict) -> list[str]:
    """Czytelny tekst raportu (stdout `--since-checkin` bez `--json`)."""
    background = payload.get("background") or {}
    total_bg = int(background.get("total") or 0)
    if payload.get("first_checkin"):
        lines = [
            "praca przede mna: pierwszy check-in — brak pointera (.agent/last_checkin)",
            "hint: python3 host/run.py -w <ws> --checkin",
        ]
    else:
        lines = [
            "praca przede mna (od {}): {} zdarzen, w tle {} (tick {} · worker {} · event {})".format(
                payload.get("pointer"),
                payload.get("total_events"),
                total_bg,
                background.get("ticks"),
                background.get("workers"),
                background.get("events"),
            )
        ]
    for item in (payload.get("events") or [])[:MAX_TEXT_ROWS]:
        lines.append(
            "  {} {} {}".format(
                item.get("session"), item.get("kind"), item.get("summary")
            ).rstrip()
        )
    if payload.get("truncated"):
        lines.append("  … i {} wiecej".format(int(payload.get("total_events") or 0) - MAX_EVENTS))
    if not payload.get("events"):
        lines.append("  (brak zdarzen)")
    return lines
