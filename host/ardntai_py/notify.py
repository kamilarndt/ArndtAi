"""Drain powiadomien: `notify.send` dociera do czlowieka (T26, #31).

Perimetr (Rust) zapisuje `notify.send` tylko do
`.agent/outbox/notifications.log` — wiersz `[ts] channel=<kanal> <tresc>`.
Ten modul czyta outbox i dostarcza wpisy wybranym backendem:

- `log` (domyslny) — czytelny wydruk, kompatybilny wstecz,
- `desktop` — `notify-send` (Linux), best-effort: brak binarki = SKIP
  z wpisem, nie blad,
- `mail` — `smtplib` ze stdlib; konfig w `<ws>/.agent/notify.json`
  (`smtp_host`/`smtp_port`/`user`/`pass_file` albo `password`/`from`/
  `to`/`to_allowlist`); odbiorca spoza allowlisty = odmowa PRZED wysylka;
  brak konfigu = SKIP.

Dostarczone (i odmowione — decyzja finalna) laduje w
`.agent/outbox/delivered.jsonl` jako `{id, backend, decision, ...}`, gdzie
`id = sha256(wiersz)`. Rerun pomija juz oznaczone, wiec jest idempotentny;
SKIP nie jest oznaczany (rerun probuje ponownie). Kazde dostarczenie pisze
te wpisy `notify_delivered` (`backend`, `id`, `decision`: delivered / skip /
denied) do transkryptu sesji `notify-drain`. Haslo nigdy nie trafia na
stdout, do logow ani do transkryptu (redakcja + ostatnia linia obrony przez
`SessionLog(secret=...)`).

Zly wiersz outboxu nie blokuje reszty: liczony jako `bad`, reszta idzie
dalej. Zero sieci w testach: `drain()` przyjmuje `smtp_cls` (stub zamiast
`smtplib.SMTP`) i `notify_send` (jawna sciezka albo `None` = brak binarki).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import smtplib
import subprocess
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

from . import loop as loop_mod
from . import provider as provider_mod

OUTBOX_NAME = "notifications.log"
DELIVERED_NAME = "delivered.jsonl"
CONFIG_NAME = "notify.json"
DRAIN_SESSION = "notify-drain"
REDACTED = "[REDACTED]"

BACKENDS = ("log", "desktop", "mail")
ALL_BACKENDS = ("log", "desktop", "mail")

#: Format perimetru: `[ts] channel=<kanal> <tresc>` (`app/src/tools.rs`).
LINE_RE = re.compile(
    r"^\[(?P<ts>[^\]]*)\]\s+channel=(?P<channel>\S+)\s+(?P<message>[\s\S]*)$"
)

MAX_PASS_FILE_BYTES = 4096


class NotifyConfigError(Exception):
    """Zly konfig `.agent/notify.json` (mundurowy blad, bez hasla w tresci)."""


def parse_line(raw: str) -> dict | None:
    """Wiersz outboxu -> `{ts, channel, message}` albo `None` (zly wiersz)."""
    match = LINE_RE.match(raw.strip())
    if not match:
        return None
    message = match.group("message").strip()
    if not message:
        return None
    return {
        "ts": match.group("ts"),
        "channel": match.group("channel"),
        "message": message,
    }


def entry_id(raw_line: str) -> str:
    """Stabilne id wpisu: sha256 calego wiersza (rerun daje to samo)."""
    return hashlib.sha256(raw_line.strip().encode("utf-8")).hexdigest()


def _outbox_path(workspace: Path) -> Path:
    return Path(workspace) / ".agent" / "outbox" / OUTBOX_NAME


def _delivered_path(workspace: Path) -> Path:
    return Path(workspace) / ".agent" / "outbox" / DELIVERED_NAME


def _config_path(workspace: Path) -> Path:
    return Path(workspace) / ".agent" / CONFIG_NAME


def load_delivered(workspace: Path) -> set[tuple[str, str]]:
    """Zbior `(id, backend)` juz rozstrzygnietych (delivered/denied)."""
    path = _delivered_path(workspace)
    done: set[tuple[str, str]] = set()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return done
    for raw in text.splitlines():
        try:
            record = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(record, dict) and record.get("id") and record.get("backend"):
            done.add((str(record["id"]), str(record["backend"])))
    return done


def record_decision(
    workspace: Path,
    item_id: str,
    backend: str,
    decision: str,
    channel: str = "",
) -> None:
    """Dopisz finalna decyzje (delivered/denied) do `delivered.jsonl`."""
    path = _delivered_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": item_id,
        "backend": backend,
        "decision": decision,
        "channel": channel,
        "at": loop_mod.store_mod.now_ts(),
    }
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def redact_secret(text: str, secret: str | None) -> str:
    """Redakcja hasla SMTP przed stdout/logiem (ostatnia linia obrony)."""
    if not secret or not isinstance(text, str):
        return text if isinstance(text, str) else str(text)
    return text.replace(secret, REDACTED)


def load_config(workspace: Path) -> tuple[dict | None, str | None, str | None]:
    """Konfig maila -> `(cfg, password, nota)`.

    Brak pliku = `(None, None, "brak konfigu ...")` (SKIP, nie blad).
    Zly JSON / brak pol = `NotifyConfigError` (SKIP z powodem, tez nie blad
    drenu — dren nie moze pasc przez konfig). Haslo z `pass_file`
    (wzgledem katalogu konfigu, czyli `.agent`) wygrywa z inline `password`; w nocie NIGDY nie ma
    wartosci hasla.
    """
    path = _config_path(workspace)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None, None, "brak konfigu {}".format(path.name)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        raise NotifyConfigError("zly JSON w {}".format(path.name))
    if not isinstance(data, dict):
        raise NotifyConfigError("konfig {} musi byc obiektem".format(path.name))
    password: str | None = None
    pass_file = data.get("pass_file")
    if pass_file:
        secret_path = (path.parent / str(pass_file)).resolve()
        try:
            if secret_path.stat().st_size > MAX_PASS_FILE_BYTES:
                raise NotifyConfigError(
                    "pass_file za duzy (limit {} B)".format(MAX_PASS_FILE_BYTES)
                )
            password = secret_path.read_text(encoding="utf-8").strip() or None
        except OSError:
            raise NotifyConfigError("nie mozna odczytac pass_file")
    if password is None and data.get("password"):
        password = str(data["password"])
    cfg = {
        "smtp_host": str(data.get("smtp_host") or ""),
        "smtp_port": int(data.get("smtp_port") or 25),
        "user": str(data.get("user") or ""),
        "from": str(data.get("from") or ""),
        "to": str(data.get("to") or ""),
        "to_allowlist": list(data.get("to_allowlist") or []),
    }
    if not cfg["smtp_host"] or not cfg["to"]:
        raise NotifyConfigError("konfig wymaga smtp_host i to")
    return cfg, password, None


def _deliver_log(
    entry: dict, out: Callable[[str], None]
) -> tuple[str, str]:
    out(
        "NOTIFY [{}] ({}): {}".format(entry["ts"], entry["channel"], entry["message"])
    )
    return "delivered", "log"


def _deliver_desktop(
    entry: dict,
    *,
    notify_send: str | None | object = "auto",
) -> tuple[str, str]:
    """`notify-send`, best-effort: brak binarki / blad = SKIP, nie wyjatki."""
    binary = notify_send
    if binary == "auto":
        binary = shutil.which("notify-send")
    if not binary:
        return "skip", "brak notify-send"
    try:
        proc = subprocess.run(
            [
                str(binary),
                "ArndtAI",
                "({}) {}".format(entry["channel"], entry["message"]),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return "skip", "notify-send: {}".format(exc)
    if proc.returncode != 0:
        return "skip", "notify-send exit {}".format(proc.returncode)
    return "delivered", "desktop"


def _deliver_mail(
    entry: dict,
    cfg: dict | None,
    password: str | None,
    *,
    smtp_cls=None,
) -> tuple[str, str]:
    """Wysylka przez `smtplib`; allowlista sprawdzana PRZED jakakolwiek siecia."""
    if cfg is None:
        return "skip", "brak konfigu notify.json"
    allowlist = cfg.get("to_allowlist") or []
    if cfg["to"] not in allowlist:
        return "denied", "odbiorca spoza allowlisty"
    cls = smtp_cls or smtplib.SMTP
    message = EmailMessage()
    message["From"] = cfg["from"] or cfg["user"] or "ardntai@localhost"
    message["To"] = cfg["to"]
    message["Subject"] = "ArndtAI [{}] {}".format(entry["channel"], entry["ts"])
    message.set_content(entry["message"])
    try:
        client = cls(cfg["smtp_host"], cfg["smtp_port"], timeout=10)
    except Exception as exc:  # noqa: BLE001 — best-effort: SKIP, nie blad drenu
        return "skip", "smtp connect: {}".format(exc)
    try:
        if cfg.get("user") and password:
            client.login(cfg["user"], password)
        client.sendmail(message["From"], [cfg["to"]], message.as_string())
    except Exception as exc:  # noqa: BLE001 — jak wyzej
        return "skip", "smtp send: {}".format(exc)
    finally:
        try:
            client.quit()
        except Exception:  # noqa: BLE001, S110 — zamkniecie nie moze maskowac wyniku
            pass
    return "delivered", "mail"


def drain(
    workspace: Path,
    backends: tuple[str, ...] | list[str] = ("log",),
    *,
    out: Callable[[str], None] | None = None,
    smtp_cls=None,
    notify_send: str | None | object = "auto",
    emit_transcript: bool = True,
) -> dict:
    """Oproznij outbox wybranymi backendami; zwroc podsumowanie.

    Idempotentny: wpisy `(id, backend)` z `delivered.jsonl` sa pomijane
    (`SKIP already`). Zly wiersz outboxu liczy sie jako `bad` i nie blokuje
    reszty. Brak outboxu = puste podsumowanie, exit 0.
    """
    workspace = Path(workspace)
    emit = out or (lambda line: print(line, flush=True))
    wanted = list(backends)
    if wanted == ["all"]:
        wanted = list(ALL_BACKENDS)
    for name in wanted:
        if name not in BACKENDS:
            raise NotifyConfigError("nieznany backend: {!r}".format(name))

    summary: dict = {
        "backend": wanted,
        "total": 0,
        "delivered": 0,
        "skipped": 0,
        "denied": 0,
        "bad": 0,
    }
    try:
        lines = _outbox_path(workspace).read_text(encoding="utf-8").splitlines()
    except OSError:
        emit("drain: brak outboxu (nic do dostarczenia)")
        return summary

    done = load_delivered(workspace)
    try:
        cfg, password, _note = load_config(workspace)
    except NotifyConfigError as exc:
        cfg, password = None, None
        cfg_error = str(exc)
    else:
        cfg_error = None

    log = None
    if emit_transcript:
        log = loop_mod.SessionLog(workspace, DRAIN_SESSION, secret=password)

    for lineno, raw in enumerate(lines, start=1):
        if not raw.strip():
            continue
        entry = parse_line(raw)
        if entry is None:
            summary["bad"] += 1
            emit("BAD linia {}: niepoprawny format (pomijam)".format(lineno))
            continue
        summary["total"] += 1
        item_id = entry_id(raw)
        for backend in wanted:
            if (item_id, backend) in done:
                summary["skipped"] += 1
                emit("SKIP {} {} (already)".format(backend, item_id[:8]))
                continue
            if backend == "log":
                decision, reason = _deliver_log(entry, emit)
            elif backend == "desktop":
                decision, reason = _deliver_desktop(entry, notify_send=notify_send)
            else:
                if cfg is None and cfg_error is not None:
                    decision, reason = "skip", cfg_error
                else:
                    decision, reason = _deliver_mail(
                        entry, cfg, password, smtp_cls=smtp_cls
                    )
            reason = redact_secret(reason, password)
            if decision == "delivered":
                summary["delivered"] += 1
                record_decision(workspace, item_id, backend, decision, entry["channel"])
                done.add((item_id, backend))
                emit("DELIVERED {} {}".format(backend, item_id[:8]))
            elif decision == "denied":
                summary["denied"] += 1
                record_decision(workspace, item_id, backend, decision, entry["channel"])
                done.add((item_id, backend))
                emit("DENIED {} {} ({})".format(backend, item_id[:8], reason))
            else:
                summary["skipped"] += 1
                emit("SKIP {} {} ({})".format(backend, item_id[:8], reason))
            if log is not None:
                # SessionLog redaguje sekret jeszcze raz (defense in depth);
                # haslo nigdy tu nie trafia jawnie.
                log.event(
                    "notify_delivered",
                    backend=provider_mod.redact_obj(backend, password),
                    id=item_id,
                    decision=decision,
                    channel=provider_mod.redact_obj(entry["channel"], password),
                    reason=provider_mod.redact_obj(reason, password),
                )
    emit(
        "DRAIN backend={} total={} delivered={} skipped={} denied={} bad={}".format(
            ",".join(wanted),
            summary["total"],
            summary["delivered"],
            summary["skipped"],
            summary["denied"],
            summary["bad"],
        )
    )
    return summary
