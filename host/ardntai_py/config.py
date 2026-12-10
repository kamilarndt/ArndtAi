"""Narzędzia konfiguracji agenta: `config.describe` i `config.propose` (T17, #22).

Agent czyta własną konfigurację i proponuje zmianę (film 52JX83rGPLc, Agent
Access Parity): `describe` zwraca to, co dziś jest rozproszone (model, toolset
z allowlisty, progi pamięci/judge/hill-climb, profil aktywny), a `propose`
zapisuje propozycję jako wpis `pending` do kolejki review (T21, #26) zamiast
wykonywać. Zapis do plików konfiguracji wykonuje **człowiek ręcznie** —
maszyna nigdy nie dotyka plików konfigu (accept wpisu `config.propose`
tylko weryfikuje, czy plik już jest zgodny).

Semantyka:

- `config.describe` — klasa efektu `read`, read-only. Czyta wyłącznie
  workspace i repo (containment jak reszta hosta); dostęp poza workspace
  niemożliwy. Sekrety (klucz providera, hasła SMTP z `notify.json`) są
  redagowane do `[REDACTED]` już u źródła.
- `config.propose` — klasa efektu `non_idempotent` (powtórka zdublowałaby
  wpis w kolejce, więc po crashu jest `unknown`, at-most-once). Nigdy nie
  zmienia plików — jedyny zapis to wpis `pending` w `.agent/review.jsonl`.

Oba narzędzia są wykonywane **lokalnie w hoście** (`StepRunner` woła ten
moduł zamiast `client.call`), więc perimetr (Rust) jest nietknięty. Bramki
są te same co dla reszty: profil → allowlista → schemat → judge → `proposed`
przed efektem → `done` po.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

#: Nazwy narzędzi (jedno źródło prawdy; `loop.EFFECT_CLASS`,
#: `judge.KNOWN_TOOLS` i `profiles.KNOWN_TOOLS` je importują).
DESCRIBE_TOOL = "config.describe"
PROPOSE_TOOL = "config.propose"
TOOL_NAMES = frozenset({DESCRIBE_TOOL, PROPOSE_TOOL})

#: Klasy efektu: describe nie ma efektu (powtórka bezpieczna), propose pisze
#: do kolejki (powtórka zdublowałaby wpis → `unknown`, bez powtórki).
EFFECT_CLASSES = {
    DESCRIBE_TOOL: "read",
    PROPOSE_TOOL: "non_idempotent",
}

#: Schematy wejścia (doklejane do `tools/list` w `run_task`, więc allowlista
#: i walidacja schematem działają jak dla narzędzi perimetru).
TOOL_SCHEMAS = {
    DESCRIBE_TOOL: {
        "description": (
            "zwraca biezaca konfiguracje agenta (model, toolset z allowlisty,"
            " progi pamieci/judge/hill-climb, profil aktywny); read-only,"
            " sekrety zredagowane"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "example": "{}",
    },
    PROPOSE_TOOL: {
        "description": (
            "zapisuje propozycje zmiany konfiguracji jako wpis pending do"
            " kolejki review (bez zmiany plikow); akceptacja to reczna edycja"
            " pliku przez czlowieka"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "wzgledna sciezka pliku konfigu w workspace (poza .agent)",
                },
                "change": {
                    "type": "object",
                    "description": "proponowana zmiana jako obiekt JSON",
                },
                "reason": {
                    "type": "string",
                    "description": "uzasadnienie propozycji",
                },
            },
            "required": ["target", "change"],
            "additionalProperties": False,
        },
        "example": (
            '{"target": "judge.json", "change": {"threshold": 0.85},'
            ' "reason": "mniej falszywych alarmow"}'
        ),
    },
}

#: Katalog repo (rodzic `host/`); konfiguracja pochodzi tylko stąd i z workspace.
REPO_ROOT = Path(__file__).resolve().parents[2]

REDACTED = "[REDACTED]"

#: Klucze, których wartości nigdy nie pokazujemy (klucz providera, hasła SMTP
#: z `notify.json`, tokeny). Dopasowanie po nazwie klucza, case-insensitive.
SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|apikey|secret|token|password|passwd|pwd|smtp|bearer"
    r"|private[_-]?key|access[_-]?key|auth[_-]?key|credentials)",
    re.IGNORECASE,
)

_BEARER_RE = re.compile(r"(Bearer\s+)[^\s\"']+", re.IGNORECASE)


class ConfigError(Exception):
    """Zła propozycja albo nieczytelna konfiguracja; zero efektu."""


def merged_tools(perimeter_tools: dict) -> dict:
    """Allowlista hosta: `tools/list` perimetru + schematy `config.*`.

    Narzędzia lokalne przechodzą te same bramki (profil, allowlista, schemat,
    judge), a `StepRunner` wykonuje je bez `tools/call`.
    """
    tools = dict(perimeter_tools)
    for name in sorted(TOOL_NAMES):
        spec = TOOL_SCHEMAS[name]
        tools[name] = {
            "description": spec["description"],
            "inputSchema": spec["inputSchema"],
            "example": spec.get("example", ""),
        }
    return tools


def _redact_text(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    return _BEARER_RE.sub(r"\1" + REDACTED, text)


def redact_value(key: str, value, secrets: list[str]):
    """Redakcja po nazwie klucza + dosłowne sekrety w tekście."""
    if isinstance(value, str):
        if SECRET_KEY_RE.search(key or ""):
            return REDACTED
        return _redact_text(value, secrets)
    if isinstance(value, list):
        return [redact_value(key, item, secrets) for item in value]
    if isinstance(value, dict):
        return {
            name: redact_value(str(name), item, secrets)
            for name, item in value.items()
        }
    return value


def redact_config(mapping: dict, secrets: list[str]) -> dict:
    """Kopia `mapping` z zredagowanymi sekretami (nazwy kluczy + wartości)."""
    if not isinstance(mapping, dict):
        return {}
    return {
        str(name): redact_value(str(name), value, secrets)
        for name, value in mapping.items()
    }


def _provider_secrets(extra_env: dict | None = None) -> tuple[list[str], str]:
    """Klucz providera (do redakcji) i nazwa modelu — klucz nigdy w opisie."""
    environ = dict(os.environ)
    if extra_env:
        environ.update(extra_env)
    secrets: list[str] = []
    key = str(environ.get("ARNDTAI_API_KEY", "") or "").strip()
    if key:
        secrets.append(key)
    model = str(environ.get("ARNDTAI_MODEL", "") or "").strip()
    if not model:
        try:
            from . import provider as provider_mod

            model = provider_mod.DEFAULT_MODEL
        except Exception:  # noqa: BLE001 — opis ma działać bez providera
            model = "unknown"
    return secrets, model


def _read_json_contained(path: Path, root: Path) -> dict | None:
    """JSON spod `root` (workspace albo repo); poza → `None`, zero odczytu."""
    try:
        resolved = path.resolve()
    except OSError:
        return None
    try:
        if not resolved.is_relative_to(root.resolve()):
            return None
    except (ValueError, OSError):
        return None
    try:
        if not resolved.is_file():
            return None
        return json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None


def _notify_snapshot(workspace: Path, secrets: list[str]) -> dict | None:
    """Zredagowany `notify.json` (T26) albo `None`, gdy go nie ma.

    Szukane tylko w workspace (`notify.json`, `.agent/notify.json` nie —
    to stan, nie konfig; `.agent` jest zarezerwowany). Dostęp poza workspace
    niemożliwy: odczyt idzie przez `_read_json_contained`.
    """
    root = workspace.resolve()
    for candidate in ("notify.json",):
        data = _read_json_contained(root / candidate, root)
        if data is not None:
            return {"file": candidate, "config": redact_config(data, secrets)}
    return None


def describe(
    workspace: Path | str,
    *,
    profile=None,
    tools: dict | None = None,
    memory_level: str = "lite",
    memory_budget: int = 1200,
    persona_budget: int = 600,
    judge_threshold: float = 0.8,
    model: str | None = None,
    max_steps: int = 8,
    max_attempts: int = 3,
    extra_env: dict | None = None,
) -> dict:
    """Bieżącą konfigurację agenta jako dict (sekrety zredagowane u źródła)."""
    root = Path(workspace).resolve()
    secrets, env_model = _provider_secrets(extra_env)
    payload = {
        "v": 1,
        "model": model or env_model,
        "toolset": sorted((tools or {}).keys()),
        "memory": {"level": memory_level, "budget_tokens": memory_budget},
        "persona": {"budget_tokens": persona_budget},
        "judge": {"threshold": judge_threshold},
        "hillclimb": {"max_attempts": max_attempts},
        "steps": {"max_steps": max_steps},
        "profile": None,
        "notify": _notify_snapshot(root, secrets),
        "workspace": str(root),
    }
    if profile is not None:
        payload["profile"] = redact_config(
            {
                "name": profile.name,
                "tools": list(profile.tools),
                "memory": profile.memory,
                "skills": list(getattr(profile, "skills", ()) or ()),
                "persona": getattr(profile, "persona", "") or "",
                "policies": dict(getattr(profile, "policies", {}) or {}),
            },
            secrets,
        )
    return redact_config(payload, secrets)


def _contained_target(workspace: Path, target: str) -> Path:
    """Docelowy plik konfigu: względny, w workspace, poza `.agent`.

    Konfiguracja to tylko workspace (+ repo, które edytuje człowiek sam) —
    symlink/ucieczka poza workspace i cel w `.agent` to `ConfigError`.
    """
    if not isinstance(target, str) or not target.strip():
        raise ConfigError("propozycja: pusty `target`")
    text = target.strip()
    if Path(text).is_absolute():
        raise ConfigError(
            "propozycja: `target` musi byc sciezka wzgledna w workspace"
        )
    if ".." in Path(text).parts:
        raise ConfigError("propozycja: `target` zawiera '..'")
    lowered = [part.casefold() for part in Path(text).parts]
    if ".agent" in lowered:
        raise ConfigError("propozycja: `.agent` to stan hosta, nie konfiguracja")
    try:
        resolved = (workspace.resolve() / text).resolve()
    except OSError as exc:
        raise ConfigError(
            "propozycja: nie mozna zlokalizowac `target`: {}".format(exc)
        ) from exc
    try:
        inside = resolved.is_relative_to(workspace.resolve())
    except (ValueError, OSError):
        inside = False
    if not inside:
        raise ConfigError("propozycja: `target` wyprowadza poza workspace")
    return resolved


def validate_propose_args(args: dict) -> tuple[str, dict, str]:
    """Statyczna walidacja argumentów `config.propose` (przed `proposed`)."""
    if not isinstance(args, dict):
        raise ConfigError("propozycja: `args` musi byc obiektem")
    target = args.get("target")
    change = args.get("change")
    reason = args.get("reason", "")
    if not isinstance(target, str) or not target.strip():
        raise ConfigError("propozycja: brak `target` (plik konfigu w workspace)")
    if not isinstance(change, dict) or not change:
        raise ConfigError("propozycja: `change` musi byc niepustym obiektem")
    if reason is not None and not isinstance(reason, str):
        raise ConfigError("propozycja: `reason` musi byc tekstem")
    return target.strip(), change, (reason or "")


def propose(
    workspace: Path | str,
    session_id: str,
    task_id: str,
    target: str,
    change: dict,
    reason: str = "",
    *,
    source: str = "config.propose",
) -> dict:
    """Dopisz propozycję zmiany konfigu jako `pending` do kolejki review.

    Jedyny zapis to wpis w `.agent/review.jsonl` — pliki konfiguracji nie są
    dotykane (zastosowanie to ręczna edycja przez człowieka, patrz
    `verify_manual_apply`).
    """
    from . import review as review_mod

    root = Path(workspace).resolve()
    _contained_target(root, target)
    if not isinstance(change, dict) or not change:
        raise ConfigError("propozycja: `change` musi byc niepustym obiektem")
    return review_mod.propose(
        root,
        session_id,
        task_id,
        PROPOSE_TOOL,
        {"target": target.strip(), "change": change, "reason": reason or ""},
        source=source,
    )


def verify_manual_apply(workspace: Path | str, entry: dict) -> tuple[bool, str]:
    """Czy człowiek zastosował propozycję ręcznie? (accept nie pisze plików).

    JSON: każdy klucz z `change` równy wartości w pliku. Inne pliki: każda
    wartość z `change` musi wystąpić w treści. Brak pliku albo rozjazd to
    `(False, ...)` — agent niczego nie dopisuje.
    """
    root = Path(workspace).resolve()
    args = entry.get("args") if isinstance(entry, dict) else None
    if not isinstance(args, dict):
        return False, "wpis nie ma `args`: nie wiadomo, co zweryfikowac"
    target = args.get("target")
    change = args.get("change")
    if not isinstance(target, str) or not isinstance(change, dict):
        return False, "wpis nie ma `target`/`change`: nie wiadomo, co zweryfikowac"
    try:
        resolved = _contained_target(root, target)
    except ConfigError as exc:
        return False, str(exc)
    if not resolved.is_file():
        return (
            False,
            "nie zastosowano: {} nie istnieje — zastosuj recznie w pliku".format(
                target
            ),
        )
    try:
        text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return False, "odczyt weryfikacyjny nieudany: {}".format(exc)
    if resolved.suffix == ".json":
        try:
            actual = json.loads(text)
        except json.JSONDecodeError:
            return False, "nie zastosowano: {} to niepoprawny JSON".format(target)
        if not isinstance(actual, dict):
            return False, "nie zastosowano: {} nie jest obiektem JSON".format(target)
        missing = [
            key
            for key, value in change.items()
            if key not in actual or actual[key] != value
        ]
        if missing:
            return (
                False,
                "nie zastosowano: {} nie zawiera {} — zastosuj recznie w pliku".format(
                    target, ", ".join(sorted(map(str, missing)))
                ),
            )
        return True, "plik {} zgodny z propozycja".format(target)
    absent = [str(value) for value in change.values() if str(value) not in text]
    if absent:
        return (
            False,
            "nie zastosowano: {} nie zawiera proponowanej tresci"
            " — zastosuj recznie w pliku".format(target),
        )
    return True, "plik {} zawiera proponowana tresc".format(target)
