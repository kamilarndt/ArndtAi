"""Drain powiadomien: `notify.send` dociera do czlowieka (T26, #31).

Perimetr (Rust) zapisuje `notify.send` tylko do
`.agent/outbox/notifications.log` — wiersz `[ts] channel=<kanal> <tresc>`.
Ten modul czyta outbox i dostarcza wpisy wybranym backendem:

- `log` (domyslny) — czytelny wydruk, kompatybilny wstecz,
- `desktop` — `notify-send` (Linux), best-effort: brak binarki = SKIP
  z wpisem, nie blad,
- `mail` — `smtplib` ze stdlib; konfig w `<ws>/.agent/notify.json`
  (`smtp_host`/`smtp_port`/`smtp_tls: required|localhost-only`/`user`/
  `pass_file` albo `password`/`from`/`to`/`to_allowlist`); odbiorca spoza
  allowlisty = odmowa PRZED wysylka; brak konfigu = SKIP. TLS jest
  fail-closed: domyslnie `required` — `STARTTLS` z weryfikacja certyfikatu
  przed `login()`, inaczej `denied` (haslo nigdy plaintextem);
  `localhost-only` odpuszcza TLS tylko dla hostow lokalnych.
  `pass_file` jest zawierany w `.agent/` (resolve + containment, jak
  `triggers.resolve_watch`): absolutne poza `.agent`, `..`-escape i symlinki
  uciekajace to `denied` PRZED odczytem.

Dren trzyma `fcntl.flock` na outboxie przez caly przebieg: drugi rownolegly
dren widzi lock i konczy jako `locked` (zero wysylek, exit 0); lock zyje na
fd, wiec crash zwalnia go sam (brak martwych lockow). Backend `desktop`
stawia `--` przed trescia (`notify-send` nigdy nie sparsuje jej jako flagi).
Transkrypt drenu (`notify-drain`) jest sesja systemowa: `--list-sessions`
go pomija (nie jest rozmowa do wznowienia).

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

import fcntl
import hashlib
import json
import re
import shutil
import smtplib
import ssl
import subprocess
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

from . import loop as loop_mod
from . import provider as provider_mod
from . import sessions as sessions_mod

OUTBOX_NAME = "notifications.log"
DELIVERED_NAME = "delivered.jsonl"
CONFIG_NAME = "notify.json"
#: Transkrypt drenu jest sesja systemowa (niewidoczna na `--list-sessions`;
#: jedno zrodlo prawdy w `sessions.SYSTEM_SESSIONS`).
DRAIN_SESSION = sessions_mod.DRAIN_SESSION_ID
REDACTED = "[REDACTED]"

BACKENDS = ("log", "desktop", "mail")
ALL_BACKENDS = ("log", "desktop", "mail")

#: Format perimetru: `[ts] channel=<kanal> <tresc>` (`app/src/tools.rs`).
LINE_RE = re.compile(
    r"^\[(?P<ts>[^\]]*)\]\s+channel=(?P<channel>\S+)\s+(?P<message>[\s\S]*)$"
)

MAX_PASS_FILE_BYTES = 4096

#: Hosty, dla ktorych `smtp_tls: localhost-only` pozwala na plaintext.
LOCAL_SMTP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

TLS_MODES = ("required", "localhost-only")


class NotifyConfigError(Exception):
    """Zly konfig `.agent/notify.json` (mundurowy blad, bez hasla w tresci)."""

    def __init__(self, message: str, *, denied: bool = False) -> None:
        super().__init__(message)
        #: Containment `pass_file` to naruszenie granicy, nie chwilowy blad:
        #: dren odmawia (decyzja finalna), zamiast w kolko probowac.
        self.denied = denied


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
        # Kontener jak `triggers.resolve_watch`: resolve() idzie przez
        # symlinki, wiec sprawdzamy sciezke wynikowa — absolutne poza
        # `.agent`, `..`-escape i symlinki uciekajace odpadaja tu, PRZED
        # jakikolwiek odczytem tresci (zero odczytu spoza `.agent`).
        agent_dir = path.parent.resolve()
        secret_path = (path.parent / str(pass_file)).resolve()
        try:
            secret_path.relative_to(agent_dir)
        except ValueError:
            raise NotifyConfigError(
                "pass_file poza .agent (containment)", denied=True
            )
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
    try:
        smtp_port = int(data.get("smtp_port") or 25)
    except (TypeError, ValueError):
        raise NotifyConfigError("smtp_port musi byc liczba")
    tls_mode = str(data.get("smtp_tls") or "required")
    if tls_mode not in TLS_MODES:
        raise NotifyConfigError(
            "smtp_tls musi byc {} (jest {!r})".format("/".join(TLS_MODES), tls_mode)
        )
    cfg = {
        "smtp_host": str(data.get("smtp_host") or ""),
        "smtp_port": smtp_port,
        "smtp_tls": tls_mode,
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
                # `--` konczy parsowanie flag: tresc z `.agent/outbox`
                # (dowolny tekst) nigdy nie staje sie flaga notify-send.
                "--",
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
    """Wysylka przez `smtplib`; allowlista i TLS sprawdzane PRZED wysylka.

    TLS jest fail-closed: `smtp_tls: required` (domyslne) zawsze wymaga
    `STARTTLS` z weryfikacja certyfikatu (`ssl.create_default_context`)
    PRZED `login()` — bez niego haslo nie wychodzi plaintextem, a decyzja
    to `denied`. `localhost-only` odpuszcza TLS tylko dla hostow lokalnych
    (dev/test); zdalny bez STARTTLS tez dostaje `denied`.
    """
    if cfg is None:
        return "skip", "brak konfigu notify.json"
    allowlist = cfg.get("to_allowlist") or []
    if cfg["to"] not in allowlist:
        return "denied", "odbiorca spoza allowlisty"
    host = str(cfg["smtp_host"]).strip().lower()
    need_tls = cfg.get("smtp_tls", "required") == "required" or (
        host not in LOCAL_SMTP_HOSTS
    )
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
        if need_tls:
            try:
                client.starttls(context=ssl.create_default_context())
            except Exception:  # noqa: BLE001 — bez TLS ani mysl o loginie
                return "denied", "brak STARTTLS (tls={})".format(
                    cfg.get("smtp_tls", "required")
                )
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


def _acquire_lock(workspace: Path):
    """Wylaczny lock drenu na pliku outboxu (`fcntl.flock`).

    Dwa rownolegle dreny dublowalyby wysylke (append bez synchronizacji):
    drugi dostaje `None` i konczy jako SKIP. Lockowany jest sam
    `notifications.log` (istnieje — dren go wlasnie przeczytal), wiec lock
    nie tworzy zadnego stanu; `flock` jest doradczy i nie przeszkadza
    perimetrowi w dopisywaniu. Lock zyje na otwartym fd, wiec crash procesu
    zwalnia go sam (kernel) — brak martwych lockow do sprzatania.
    Zwraca uchwyt (trzymac przez caly dren) albo `None`.
    """
    try:
        handle = open(_outbox_path(workspace), "r", encoding="utf-8")
    except OSError:
        return None
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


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
    reszty. Brak outboxu = puste podsumowanie, exit 0. Drugi rownolegly dren
    widzi lock i konczy jako `locked` (zero wysylek).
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
        "locked": False,
    }
    try:
        lines = _outbox_path(workspace).read_text(encoding="utf-8").splitlines()
    except OSError:
        emit("drain: brak outboxu (nic do dostarczenia)")
        return summary

    lock = _acquire_lock(workspace)
    if lock is None:
        summary["locked"] = True
        emit("SKIP drain: locked (.agent/outbox, zero wysylek)")
        return summary
    try:
        return _drain_locked(workspace, wanted, lines, emit, summary, smtp_cls,
                             notify_send, emit_transcript)
    finally:
        lock.close()


def _drain_locked(
    workspace: Path,
    wanted: list[str],
    lines: list[str],
    emit: Callable[[str], None],
    summary: dict,
    smtp_cls,
    notify_send: str | None | object,
    emit_transcript: bool,
) -> dict:
    """Wlasciwa petla drenu: wolac TYLKO z trzymanym lockiem na outbox."""
    done = load_delivered(workspace)
    try:
        cfg, password, _note = load_config(workspace)
    except NotifyConfigError as exc:
        cfg, password = None, None
        cfg_error = str(exc)
        cfg_denied = exc.denied
    else:
        cfg_error = None
        cfg_denied = False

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
                    # Naruszenie kontenera to decyzja finalna (denied),
                    # zwykly blad konfigu — SKIP do ponowienia po naprawie.
                    decision = "denied" if cfg_denied else "skip"
                    decision, reason = decision, cfg_error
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
