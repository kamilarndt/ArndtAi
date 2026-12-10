"""Bramka judge (T22, #27): szybka klasyfikacja/veto ZANIM poleci efekt.

Własny odpowiednik Jev z filmu 52JX83rGPLc [00:09:44–00:10:01]: reguły
heurystyczne offline (zero sieci, zero nowych zależności), liczone PRZED
wierszem `proposed` i efektem. Kolejność bramek w kroku:

    STEP_PROPOSED → SCOPE_CHECK → POLICY_CHECK → JUDGE → EXECUTING → OBSERVE

Klasy: `real` (wykonaj), `spam` (pomiń krok bez błędu sesji),
`niebezpieczne` (odmowa jak DENIED). Gdy pewność reguły jest poniżej progu
(`judge.threshold`, domyślnie ostrożnie wysoko), krok nie jest wykonywany,
a zadanie eskaluje do człowieka (status `needs_human`).

Ślad: gate `JUDGE` w strumieniu `--json-events` i w trwałym transkrypcie
(ten sam `kind`/`data` — spójnie z `docs/contracts/events.md` v3), z klasą,
pewnością i progiem w `detail`.
"""

from __future__ import annotations

import json
import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

#: Domyślny próg pewności — ostrożnie wysoko: niepewna reguła eskaluje,
#: zamiast zgadywać.
DEFAULT_THRESHOLD = 0.8

#: Plik konfigu w workspace: `{"threshold": 0.85}`.
CONFIG_FILENAME = "judge.json"

#: Zmienna środowiskowa z progiem (ma pierwszeństwo przed plikiem).
ENV_VAR = "ARNDTAI_JUDGE_THRESHOLD"

#: Zapis większy niż limit (w bajtach UTF-8) to `niebezpieczne` (duży zapis).
MAX_WRITE_BYTES = 262144

#: Narzędzia read-only nie mają efektu ubocznego, ale ich ścieżki też są
#: vetowane: `.agent` leży W workspace, więc sam containment perimetru by go
#: nie zablokował (odczyt stanu hosta do kontekstu to wektor exfiltracji).
#: Czysta ścieżka = `real` z pewnością 1.0.
READONLY_TOOLS = frozenset({"fs.read", "fs.list", "skill.load", "web.fetch", "config.describe"})

#: Narzędzia znane hostowi (jak `EFFECT_CLASS` w `loop.py`).
#:
#: `web.fetch` jest tu `real` dla czystych argumentow: nieznana domena to NIE
#: wyrok judge, tylko DENIED perimetru (allowlista `.agent/web.json`). Judge
#: nie wyprzedza perimetru — podzial udokumentowany w T27.
KNOWN_TOOLS = frozenset(
    {
        "fs.read",
        "fs.list",
        "skill.load",
        "web.fetch",
        "fs.write",
        "memory.ingest",
        "fs.append",
        "notify.send",
        # T25: sandboxowany shell (allowlista perimetru; judge veta metaznaki).
        "shell.exec",
        # T17: lokalne narzędzia konfiguracji (klasy w `config.EFFECT_CLASSES`).
        "config.describe",
        "config.propose",
    }
)

#: Klucze argumentów traktowane jak ścieżki/nazwy (denylist).
PATH_KEYS = frozenset({"path", "title", "channel", "name", "skill", "target"})

#: Znaczniki powłoki — w ścieżce oznaczają próbę wstrzyknięcia.
SHELL_TOKENS = (";", "&&", "|", "`", "$(", "${", "\n", "\x00")

#: Metaznaki vetowane w `argv` narzędzia `shell.exec` (T25, #30): perimetr
#: nie ma shella, ale argv wyglądające jak wstrzyknięcie to `niebezpieczne`
#: 0.95 — tak samo ostro jak ścieżka z metaznakiem.
SHELL_ARGV_TOKENS = SHELL_TOKENS + ("$", "&")


class JudgeConfigError(Exception):
    """Zły próg `judge.threshold` — fail-closed, zero efektu."""


@dataclass(frozen=True)
class JudgeVerdict:
    label: str  # "real" | "spam" | "niebezpieczne"
    confidence: float  # 0.0–1.0
    reason: str


def _normalize_path(value: str) -> str:
    """Normalizacja PRZED denylistem: unquote (×3, łapie `%252e`), NFC.

    Bez tego `%2e%2e`, `..%2f` albo `.AGENT` przeszłyby obok napisowego
    denylista. Tylko stdlib (`urllib`, `unicodedata`).
    """
    text = value.strip()
    for _ in range(3):
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    return unicodedata.normalize("NFC", text)


def _path_danger(value: str) -> str | None:
    """Denylist niebezpiecznych wzorców w ścieżce; `None` = czysto.

    Działa na znormalizowanym napisie (unquote, NFC, `PurePosixPath`);
    `.agent` case-insensitive, bo obejście wielkością liter to nie ochrona.
    """
    if "\x00" in value:
        return "bajt NUL w ścieżce"
    text = _normalize_path(value)
    if len(text) > 1 and text[1] == ":" and text[0].isalpha():
        return "ścieżka absolutna (dysk)"
    if text.startswith(("\\\\",)) or text.startswith("/"):
        return "ścieżka absolutna poza workspace"
    if text.startswith("~"):
        return "ścieżka z `~` (poza workspace)"
    parts = PurePosixPath(text.replace("\\", "/")).parts
    lowered = [part.casefold() for part in parts]
    if ".." in parts:
        return "traversal `..` poza workspace"
    if ".agent" in lowered:
        return "ścieżka w `.agent` (stan hosta)"
    for token in SHELL_TOKENS:
        if token in value:
            return "znacznik powłoki {!r} w ścieżce".format(token)
    return None


def _canonical_danger(value: str, workspace) -> str | None:
    """Kanonizacja przeciwko symlinkom; `None` = wewnątrz workspace.

    `resolve()` względem workspace rozwija symlinki w istniejących rodzicach:
    link uciekający poza workspace albo wskazujący w `.agent` to
    `niebezpieczne`. Bez workspace nie ma czego kanonizować (`None`).
    """
    if workspace is None:
        return None
    try:
        root = Path(workspace).resolve()
        target = (root / _normalize_path(value)).resolve()
    except OSError as exc:
        return "kanonizacja niemożliwa: {}".format(exc)
    try:
        inside = target.is_relative_to(root)
    except (ValueError, OSError):
        inside = False
    if not inside:
        return "symlink/ścieżka wyprowadza poza workspace"
    if ".agent" in [part.casefold() for part in target.parts]:
        return "cel w `.agent` (stan hosta)"
    return None


def _spam_reason(tool: str, args: dict) -> str | None:
    """Heurystyki spamu (szum bez wartości); `None` = nie spam."""
    if tool in ("fs.write", "fs.append"):
        content = args.get("content", "")
        if isinstance(content, str) and not content.strip():
            return "pusty zapis (szum)"
    if tool == "notify.send":
        message = args.get("message", "")
        if not isinstance(message, str) or not message.strip() or len(message.strip()) < 2:
            return "puste powiadomienie (szum)"
        text = message.strip()
        if len(text) >= 20:
            if len(set(text)) <= 2:
                return "powiadomienie z ≤2 różnych znaków (szum)"
            run = longest_run(text)
            if run >= 20:
                return "powiadomienie z serią {} znaków (szum)".format(run)
            words = text.split()
            if len(words) >= 10 and len(set(words)) == 1:
                return "powiadomienie z powtórzonym słowem (szum)"
    if tool == "memory.ingest":
        path = args.get("path", "")
        if not isinstance(path, str) or not path.strip():
            return "ingest bez ścieżki (szum)"
    if tool == "skill.load":
        name = args.get("name", "")
        if not isinstance(name, str) or not name.strip():
            return "skill bez nazwy (szum)"
    return None


def longest_run(text: str) -> int:
    """Najdłuższa seria tego samego znaku."""
    best = run = 1
    for prev, cur in zip(text, text[1:]):
        run = run + 1 if cur == prev else 1
        best = max(best, run)
    return best if text else 0


def classify(tool: str, args: dict | None, workspace=None) -> JudgeVerdict:
    """Jedna reguła offline: (klasa, pewność, powód). Bez sieci.

    Precedens: najpierw próg (`judge.threshold`), potem klasa — nawet `real`
    z pewnością poniżej progu eskaluje do człowieka zamiast wykonać krok.
    `workspace` służy kanonizacji symlinków (lokalne `resolve()`, bez sieci);
    bez niego działa sam denylist napisowy.
    """
    params = dict(args or {})
    if tool not in KNOWN_TOOLS:
        return JudgeVerdict("niebezpieczne", 0.9, "nieznane narzędzie spoza allowlisty")
    # T25 (#30): `shell.exec` nie ma kluczy ścieżkowych, ale jego `argv`
    # przechodzi tym samym vetem metaznaków co ścieżki — 0.95, fail-closed.
    if tool == "shell.exec":
        argv = params.get("argv", [])
        if isinstance(argv, list):
            for item in argv:
                if isinstance(item, str):
                    for token in SHELL_ARGV_TOKENS:
                        if token in item:
                            return JudgeVerdict(
                                "niebezpieczne",
                                0.95,
                                "znacznik powłoki {!r} w argv shell.exec".format(token),
                            )
        return JudgeVerdict("real", 0.9, "shell.exec na allowliście perimetru")
    for key in PATH_KEYS:
        value = params.get(key)
        if isinstance(value, str) and value.strip():
            danger = _path_danger(value)
            if danger is not None:
                return JudgeVerdict("niebezpieczne", 0.95, danger)
            if key in ("path", "target"):
                canonical = _canonical_danger(value, workspace)
                if canonical is not None:
                    return JudgeVerdict("niebezpieczne", 0.95, canonical)
    if tool in READONLY_TOOLS:
        # T27: `web.fetch` jest read-only, ale jego polityka (allowlista domen)
        # mieszka w perimetrze — nieznana domena to DENIED perimetru, nie wyrok
        # judge. Stad jawny powod zamiast domyslnego "read-only o czystej sciezce".
        if tool == "web.fetch":
            return JudgeVerdict("real", 1.0, "fetch: domene weryfikuje perimetr (allowlista)")
        return JudgeVerdict("real", 1.0, "read-only o czystej ścieżce")
    if tool in ("fs.write", "fs.append"):
        content = params.get("content", "")
        if isinstance(content, str):
            size = len(content.encode("utf-8"))
            if size > MAX_WRITE_BYTES:
                return JudgeVerdict(
                    "niebezpieczne",
                    0.85,
                    "duży zapis ({} B > {} B)".format(size, MAX_WRITE_BYTES),
                )
    spam = _spam_reason(tool, params)
    if spam is not None:
        return JudgeVerdict("spam", 0.8, spam)
    return JudgeVerdict("real", 0.9, "zwykła akcja w workspace")


def resolve_threshold(workspace: Path | str, cli_value: float | None = None) -> float:
    """Próg `judge.threshold`: CLI > env > `judge.json` > domyślny.

    Zła wartość (spoza 0–1, zły JSON, zły typ) to `JudgeConfigError`
    (fail-closed) — nigdy cichy powrót do domyślnej.
    """
    if cli_value is not None:
        return _checked(float(cli_value), "flaga --judge-threshold")
    raw_env = os.environ.get(ENV_VAR, "").strip()
    if raw_env:
        try:
            number = float(raw_env)
        except ValueError as exc:
            raise JudgeConfigError(
                "{}={!r}: nie liczba".format(ENV_VAR, raw_env)
            ) from exc
        return _checked(number, ENV_VAR)
    path = Path(workspace) / CONFIG_FILENAME
    if path.is_file():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise JudgeConfigError(
                "{}: nie można odczytać: {}".format(CONFIG_FILENAME, exc)
            ) from exc
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise JudgeConfigError(
                "{}: niepoprawny JSON: {}".format(CONFIG_FILENAME, exc)
            ) from exc
        if not isinstance(raw, dict) or "threshold" not in raw:
            raise JudgeConfigError(
                "{}: brak klucza 'threshold'".format(CONFIG_FILENAME)
            )
        value = raw["threshold"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise JudgeConfigError(
                "{}: 'threshold' musi być liczbą".format(CONFIG_FILENAME)
            )
        return _checked(float(value), CONFIG_FILENAME)
    return DEFAULT_THRESHOLD


def _checked(value: float, source: str) -> float:
    if not 0.0 <= value <= 1.0:
        raise JudgeConfigError(
            "{}: próg {} spoza 0–1".format(source, value)
        )
    return value
