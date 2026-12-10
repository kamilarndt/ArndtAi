"""Profile agenta — konfiguracja, ktora ogranicza narzedzia (T7, #9).

Profil to plik JSON::

    {
      "name": "research",
      "tools": ["fs.read", "skill.load"],
      "memory": "pro",
      "skills": ["research"],
      "persona": "Researcher: czyta, nie zmienia plikow.",
      "policies": {"fs.write": "deny"}
    }

Pola `name` i `tools` sa wymagane; `memory` domyslnie `lite`, `skills` domyslnie
puste, `persona` pusta, `policies` pusty obiekt. Walidacja jest fail-closed:
nieznane narzedzie, zly poziom pamieci, zly typ pola, nieznany klucz/wartosc
`policies` albo zepsuty JSON to `ProfileError` z czytelnym komunikatem — nigdy
wyjatek Pythona ani cichy profil bez ograniczen. `policies` jest w v1 tylko
walidowane: realna bramka narzedzi to `tools` (patrz `loop.run_task`).

Profil jest bramka **przed** `tools/call` (patrz `loop.run_task`). Narzedzie
spoza `tools` daje `DENIED` i zero wywolania; brak profilu zostawia zachowanie
sprzed T7 (wszystko, co jest w `tools/list`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

#: Narzedzia znane perimeterowi (jak `EFFECT_CLASS` w `loop.py`). Profil nie
#: moze obiecywac narzedzia, ktorego nie ma — literowka ma byc bledem, nie
#: cichym `DENIED` dopiero w trakcie zadania.
KNOWN_TOOLS = (
    "fs.read",
    "fs.list",
    "web.fetch",
    "fs.write",
    "fs.append",
    "notify.send",
    "skill.load",
    "memory.ingest",
    # T25: sandboxowany shell read-only (klasa `irreversible` w perimetrze).
    "shell.exec",
    # T17: lokalne narzędzia konfiguracji (read-mostly; propose tylko do kolejki).
    "config.describe",
    "config.propose",
)

MEMORY_LEVELS = ("lite", "pro", "ultra")

POLICY_VALUES = ("allow", "deny")

#: Nazwa profilu to jeden segment pliku — bez separatorow i `..`.
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")

PROFILE_KEYS = {"name", "tools", "memory", "skills", "persona", "policies"}

#: Katalog z przykladowymi profilami w repo (obok `host/`).
REPO_PROFILES = Path(__file__).resolve().parents[2] / "profiles"


class ProfileError(Exception):
    """Profil nie da sie zaladowac — zadne narzedzie nie moze byc wolane."""


@dataclass(frozen=True)
class Profile:
    name: str
    tools: tuple[str, ...]
    memory: str = "lite"
    skills: tuple[str, ...] = ()
    persona: str = ""
    policies: dict = field(default_factory=dict)
    path: Path | None = None

    def allows(self, tool: str) -> bool:
        return tool in self.tools

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "tools": list(self.tools),
            "memory": self.memory,
            "skills": list(self.skills),
            "persona": self.persona,
            "policies": dict(self.policies),
            "path": str(self.path) if self.path else None,
        }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ProfileError(message)


def _string_list(value, field_name: str, label: str) -> tuple[str, ...]:
    _require(
        isinstance(value, list),
        "{}: pole '{}' musi byc lista napisow".format(label, field_name),
    )
    out: list[str] = []
    for index, item in enumerate(value, start=1):
        _require(
            isinstance(item, str) and item.strip() != "",
            "{}: '{}'[{}] musi byc niepustym napisem".format(label, field_name, index),
        )
        out.append(item)
    return tuple(out)


def parse_profile(raw, *, path: Path | None = None, label: str = "profil") -> Profile:
    """Waliduje juz sparsowany JSON i zwraca `Profile`."""
    _require(isinstance(raw, dict), "{}: tresc musi byc obiektem JSON".format(label))

    unknown_keys = sorted(set(raw) - PROFILE_KEYS)
    _require(
        not unknown_keys,
        "{}: nieznane pola {} (dozwolone: {})".format(
            label, ", ".join(unknown_keys), ", ".join(sorted(PROFILE_KEYS))
        ),
    )

    name = raw.get("name")
    _require(
        isinstance(name, str) and name.strip() != "",
        "{}: pole 'name' musi byc niepustym napisem".format(label),
    )
    name = name.strip()

    _require("tools" in raw, "{}: brak pola 'tools'".format(label))
    tools = _string_list(raw.get("tools"), "tools", label)
    unknown = [tool for tool in tools if tool not in KNOWN_TOOLS]
    _require(
        not unknown,
        "{}: nieznane narzedzie {} (znane: {})".format(
            label, ", ".join(repr(t) for t in unknown), ", ".join(KNOWN_TOOLS)
        ),
    )
    # Duplikat nie jest bledem, ale nie ma po co trzymac go dwa razy.
    tools = tuple(dict.fromkeys(tools))

    memory = raw.get("memory", "lite")
    _require(
        isinstance(memory, str) and memory in MEMORY_LEVELS,
        "{}: zly poziom pamieci {!r} (dozwolone: {})".format(
            label, memory, ", ".join(MEMORY_LEVELS)
        ),
    )

    skills = _string_list(raw.get("skills", []), "skills", label)

    persona = raw.get("persona", "")
    _require(
        isinstance(persona, str),
        "{}: pole 'persona' musi byc napisem".format(label),
    )

    policies = raw.get("policies", {})
    _require(
        isinstance(policies, dict),
        "{}: pole 'policies' musi byc obiektem".format(label),
    )
    for key, value in policies.items():
        _require(
            isinstance(key, str) and key in KNOWN_TOOLS,
            "{}: 'policies' nieznane narzedzie {!r} (znane: {})".format(
                label, key, ", ".join(KNOWN_TOOLS)
            ),
        )
        _require(
            value in POLICY_VALUES,
            "{}: 'policies[{}]' musi byc 'allow' albo 'deny', nie {!r}".format(
                label, key, value
            ),
        )

    return Profile(
        name=name,
        tools=tools,
        memory=memory,
        skills=skills,
        persona=persona,
        policies=dict(policies),
        path=path,
    )


def load_profile(path: Path | str) -> Profile:
    """Wczytuje i waliduje profil z pliku. Kazdy blad to `ProfileError`."""
    path = Path(path)
    label = "profil {}".format(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProfileError("{}: nie mozna odczytac: {}".format(label, exc)) from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProfileError("{}: niepoprawny JSON: {}".format(label, exc)) from exc
    return parse_profile(raw, path=path, label=label)


def validate_profile_name(name: str) -> str:
    """Nazwa profilu to jeden bezpieczny segment pliku (bez `/` i `..`)."""
    _require(
        isinstance(name, str) and name.strip() != "",
        "nazwa profilu musi byc niepusta",
    )
    name = name.strip()
    _require(
        NAME_RE.match(name) is not None and ".." not in name,
        "nazwa profilu {!r} moze zawierac tylko litery, cyfry, '_', '.' i '-'"
        " (bez '/', '\\' i '..')".format(name),
    )
    return name


def _contained_file(candidate: Path, root: Path, name: str) -> Path | None:
    """Plik po `.resolve()` musi zostac w `root` — symlink nie ucieknie."""
    resolved = candidate.resolve()
    root = root.resolve()
    _require(
        resolved.is_relative_to(root),
        "profil {!r}: sciezka {} wychodzi poza {}".format(name, resolved, root),
    )
    return resolved if resolved.is_file() else None


def resolve_profile_path(name: str, workspace: Path | str) -> Path:
    """`profiles/<nazwa>.json` w workspace, potem przyklady z repo.

    Nazwa jest walidowana jako jeden segment, a zlozona sciezka po
    `.resolve()` musi zostac w katalogu profili — inaczej `ProfileError`.
    """
    name = validate_profile_name(name)
    filename = name + ".json"
    roots = [Path(workspace) / "profiles", REPO_PROFILES]
    checked: list[str] = []
    for root in roots:
        candidate = root / filename
        checked.append(str(candidate))
        found = _contained_file(candidate, root, name)
        if found is not None:
            return found
    raise ProfileError(
        "profil {!r}: brak pliku (szukalem: {})".format(name, ", ".join(checked))
    )


def load_profile_by_name(name: str, workspace: Path | str) -> Profile:
    return load_profile(resolve_profile_path(name, workspace))
