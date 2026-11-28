"""Karta persony (T6, #8): cztery pola, `character_book`, kotwica.

Format: **JSON** `personality/card.json`. Wybor swiadomy: karta ma pole
zagniezdzone (`character_book` to lista obiektow), a JSON waliduje sie bez
parsera i bez nowych zaleznosci; Markdown z sekcjami wymagalby wlasnej
gramatyki dla listy wpisow i priorytetow. Pola sa te same co w CCv2 tylko
w potrzebnym podzbiorze — bez CHARX, `tags` i dekoratorow.

Karta::

    {
      "description": "kto to jest",
      "personality": "jak mowi i dziala",
      "scenario": "gdzie i po co rozmawia",
      "first_mes": "pierwsza wiadomosc",
      "mes_example": "przyklad rejestru",
      "character_book": [
        {"keywords": ["pamiec"], "content": "...", "priority": 2,
         "token_budget": 80}
      ]
    }

`description`, `personality` i `scenario` sa stale obecne w `sections()`.
`first_mes` i `mes_example` wchodza tylko na starcie (tura 0). Wpis
`character_book` wchodzi, gdy ktorys z jego `keywords` trafi w zadanie albo
w ostatnie tury (`recent`), z dopasowaniem po granicy slowa.

Budzet tokenow to `ceil(znaki / 4)`. Przeplenienie usuwa cala sekcje o
najnizszym priorytecie (wyzszy numer = mniej wazna), ale `description` nie
jest usuwany nigdy. W karcie wyzszy `priority` znaczy wazniejszy — sekcja
dostaje `6 - priority`, wiec konwencja sekcji zostaje ta sama co w `memory`.

Kotwica: poczawszy od tury `anchor_every` (domyslnie 8, 0 wylacza), `sections`
dokłada na koniec sekcje `anchor` z `description` + `personality`. To tani
odpowiednik `post_history_instructions` przeciw dryfowi persony. `turn_sections`
zwraca tylko to, co dokłada sie w danej turze (wpisy ksiazki + kotwica); sluzy
do testu A/B „bez kotwicy persona znika po N turach”.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_ANCHOR_TURNS = 8
DEFAULT_BUDGET_TOKENS = 600

#: Domyslna karta w workspace, potem przyklad z repo (obok `host/`).
CARD_RELATIVE = Path("personality") / "card.json"
REPO_CARD = Path(__file__).resolve().parents[2] / "personality" / "card.json"

STRING_FIELDS = ("description", "personality", "scenario", "first_mes", "mes_example")
CARD_KEYS = set(STRING_FIELDS) | {"character_book"}
ENTRY_KEYS = {"keywords", "content", "priority", "token_budget"}

#: Im nizszy numer, tym wazniejsza sekcja (jak w `memory.py`).
PRIORITY = {
    "description": 0,
    "personality": 1,
    "scenario": 2,
    "anchor": 3,
    "first_mes": 4,
    "mes_example": 5,
    "book": 6,
}

#: Tych sekcji budzet nie usuwa nigdy.
NEVER_CUT = frozenset({"description"})

_ANCHOR_ORDER = ("description", "personality")


class CardError(Exception):
    """Karta nie da sie zaladowac — czytelny blad, nie traceback Pythona."""


@dataclass(frozen=True)
class Section:
    name: str
    text: str
    priority: int
    tokens: int

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "priority": self.priority,
            "tokens": self.tokens,
            "text": self.text,
        }


@dataclass(frozen=True)
class BookEntry:
    keywords: tuple[str, ...]
    content: str
    priority: int = 0
    token_budget: int | None = None

    def matches(self, haystack: str) -> bool:
        for keyword in self.keywords:
            pattern = r"(?<!\w){}(?!\w)".format(re.escape(keyword.lower()))
            if re.search(pattern, haystack, re.UNICODE):
                return True
        return False

    def as_dict(self) -> dict:
        return {
            "keywords": list(self.keywords),
            "content": self.content,
            "priority": self.priority,
            "token_budget": self.token_budget,
        }


@dataclass(frozen=True)
class Card:
    description: str = ""
    personality: str = ""
    scenario: str = ""
    first_mes: str = ""
    mes_example: str = ""
    character_book: tuple[BookEntry, ...] = ()
    path: Path | None = None

    # -- sekcje ---------------------------------------------------------

    def sections(
        self,
        task: str,
        budget: int = DEFAULT_BUDGET_TOKENS,
        *,
        turn: int = 0,
        anchor_every: int = DEFAULT_ANCHOR_TURNS,
        recent: Iterable[str] | str = (),
    ) -> list[Section]:
        """Pelny kontekst persony dla zadania, po budzecie.

        Stale: `description`, `personality`, `scenario`. Na starcie (tura 0)
        dochodza `first_mes` i `mes_example`; wpisy `character_book` wchodza
        warunkowo; od tury `anchor_every` na koniec dochodzi `anchor`.
        """
        _check_turn(turn)
        candidates = self._permanent(turn=turn)
        candidates.extend(self._book_sections(task, recent))
        anchor = self._anchor(turn=turn, anchor_every=anchor_every)
        if anchor is not None:
            candidates.append(anchor)
        return select(candidates, budget)

    def turn_sections(
        self,
        task: str,
        budget: int = DEFAULT_BUDGET_TOKENS,
        *,
        turn: int,
        anchor_every: int = DEFAULT_ANCHOR_TURNS,
        recent: Iterable[str] | str = (),
    ) -> list[Section]:
        """Tylko to, co dokłada sie w turze: ksiazka + (gdy pora) kotwica.

        Bez stalych pol — to model okna, w ktorym poczatkowa persona juz
        wypadla. Test A/B: `anchor_every=0` daje pusta liste po N turach,
        `anchor_every=N` daje `anchor` z persona.
        """
        _check_turn(turn)
        candidates = self._book_sections(task, recent)
        anchor = self._anchor(turn=turn, anchor_every=anchor_every)
        if anchor is not None:
            candidates.append(anchor)
        return select(candidates, budget)

    def _permanent(self, *, turn: int) -> list[Section]:
        sections: list[Section] = []
        for name in ("description", "personality", "scenario"):
            text = getattr(self, name)
            if text:
                sections.append(_section(name, text))
        if turn == 0:
            for name in ("first_mes", "mes_example"):
                text = getattr(self, name)
                if text:
                    sections.append(_section(name, text))
        return sections

    def _book_sections(
        self, task: str, recent: Iterable[str] | str
    ) -> list[Section]:
        haystack = _haystack(task, recent)
        if not haystack:
            return []
        sections: list[Section] = []
        for index, entry in enumerate(self.character_book):
            if not entry.matches(haystack):
                continue
            content = entry.content
            limit = entry.token_budget
            if limit is not None:
                content = content[: limit * 4].rstrip()
                if not content:
                    continue
            sections.append(
                Section(
                    name="book[{}]".format(index),
                    text=content,
                    priority=PRIORITY["book"] - entry.priority,
                    tokens=estimate_tokens(content),
                )
            )
        return sections

    def _anchor(self, *, turn: int, anchor_every: int) -> Section | None:
        if turn <= 0 or anchor_every <= 0 or turn % anchor_every != 0:
            return None
        parts = [getattr(self, name) for name in _ANCHOR_ORDER]
        text = "\n\n".join(part for part in parts if part)
        return _section("anchor", text) if text else None

    def as_dict(self) -> dict:
        return {
            "description": self.description,
            "personality": self.personality,
            "scenario": self.scenario,
            "first_mes": self.first_mes,
            "mes_example": self.mes_example,
            "character_book": [entry.as_dict() for entry in self.character_book],
            "path": str(self.path) if self.path else None,
        }


# ---------------------------------------------------------------------------
# Budzet
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """Szacunek: 4 znaki = 1 token (bez tokenizera, deterministycznie)."""
    return int(math.ceil(len(text) / 4.0))


def _section(name: str, text: str) -> Section:
    return Section(
        name=name,
        text=text,
        priority=PRIORITY[name],
        tokens=estimate_tokens(text),
    )


def select(sections: Sequence[Section], budget: int) -> list[Section]:
    """Budzet i priorytet — czysta, deterministyczna funkcja.

    1. `description` zostaje zawsze, nawet ponad budzet.
    2. Przeplenienie usuwa cala sekcje o najwyzszym numerze priorytetu
       (najmniej wazna); kolejnosc wejscia jest zachowana.
    """
    if budget < 0:
        raise CardError("budzet tokenow nie moze byc ujemny")
    kept = list(sections)
    used = sum(section.tokens for section in kept)
    while used > budget:
        victims = [section for section in kept if section.name not in NEVER_CUT]
        if not victims:
            break
        victim = max(victims, key=lambda section: (section.priority, section.name))
        kept.remove(victim)
        used -= victim.tokens
    return kept


# ---------------------------------------------------------------------------
# Parsowanie karty
# ---------------------------------------------------------------------------


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CardError(message)


def _check_turn(turn: int) -> None:
    _require(
        isinstance(turn, int) and not isinstance(turn, bool) and turn >= 0,
        "numer tury musi byc nieujemna liczba calkowita, nie {!r}".format(turn),
    )


def _text(raw: dict, name: str, label: str) -> str:
    value = raw.get(name, "")
    _require(
        isinstance(value, str),
        "{}: pole '{}' musi byc napisem".format(label, name),
    )
    return value.strip()


def _parse_entry(raw, index: int, label: str) -> BookEntry:
    where = "{}: character_book[{}]".format(label, index)
    _require(isinstance(raw, dict), where + " musi byc obiektem")
    unknown = sorted(set(raw) - ENTRY_KEYS)
    _require(
        not unknown,
        "{}: nieznane pola {} (dozwolone: {})".format(
            where, ", ".join(unknown), ", ".join(sorted(ENTRY_KEYS))
        ),
    )

    keywords = raw.get("keywords")
    _require(isinstance(keywords, list) and keywords, where + ": 'keywords' musi byc niepusta lista")
    parsed_keywords: list[str] = []
    for position, keyword in enumerate(keywords, start=1):
        _require(
            isinstance(keyword, str) and keyword.strip() != "",
            "{}: 'keywords[{}]' musi byc niepustym napisem".format(where, position),
        )
        parsed_keywords.append(keyword.strip())

    content = raw.get("content")
    _require(
        isinstance(content, str) and content.strip() != "",
        where + ": 'content' musi byc niepustym napisem",
    )

    priority = raw.get("priority", 0)
    _require(
        isinstance(priority, int) and not isinstance(priority, bool),
        where + ": 'priority' musi byc liczba calkowita",
    )

    token_budget = raw.get("token_budget")
    _require(
        token_budget is None
        or (
            isinstance(token_budget, int)
            and not isinstance(token_budget, bool)
            and token_budget > 0
        ),
        where + ": 'token_budget' musi byc dodatnia liczba calkowita",
    )

    return BookEntry(
        keywords=tuple(parsed_keywords),
        content=content.strip(),
        priority=priority,
        token_budget=token_budget,
    )


def parse_card(raw, *, path: Path | None = None, label: str = "karta") -> Card:
    """Waliduje juz sparsowany JSON i zwraca `Card`."""
    _require(isinstance(raw, dict), "{}: tresc musi byc obiektem JSON".format(label))

    unknown = sorted(set(raw) - CARD_KEYS)
    _require(
        not unknown,
        "{}: nieznane pola {} (dozwolone: {})".format(
            label, ", ".join(unknown), ", ".join(sorted(CARD_KEYS))
        ),
    )

    fields = {name: _text(raw, name, label) for name in STRING_FIELDS}

    book_raw = raw.get("character_book", [])
    _require(
        isinstance(book_raw, list),
        "{}: 'character_book' musi byc lista".format(label),
    )
    entries = tuple(
        _parse_entry(entry, index, label) for index, entry in enumerate(book_raw)
    )

    return Card(
        description=fields["description"],
        personality=fields["personality"],
        scenario=fields["scenario"],
        first_mes=fields["first_mes"],
        mes_example=fields["mes_example"],
        character_book=entries,
        path=path,
    )


def load_card(path: Path | str) -> Card:
    """Wczytuje i waliduje karte. Kazdy blad to `CardError`."""
    path = Path(path)
    label = "karta {}".format(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CardError("{}: nie mozna odczytac: {}".format(label, exc)) from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CardError("{}: niepoprawny JSON: {}".format(label, exc)) from exc
    return parse_card(raw, path=path, label=label)


def default_card_path(workspace: Path | str | None = None) -> Path | None:
    """`personality/card.json` z workspace, potem przyklad z repo."""
    candidates: list[Path] = []
    if workspace is not None:
        candidates.append(Path(workspace) / CARD_RELATIVE)
    candidates.append(REPO_CARD)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_workspace_card(workspace: Path | str | None = None) -> Card | None:
    """Karta domyslna albo `None`; zepsuta karta to `CardError`."""
    path = default_card_path(workspace)
    return load_card(path) if path is not None else None


def load_card_or_empty(path: Path | str | None) -> Card:
    """Brak karty = pusta karta; istniejacy, ale zepsuty plik to `CardError`."""
    if path is None:
        return Card()
    path = Path(path)
    if not path.exists():
        return Card()
    return load_card(path)


def empty_card() -> Card:
    return Card()


# ---------------------------------------------------------------------------
# Pomocnicze
# ---------------------------------------------------------------------------


def _haystack(task: str, recent: Iterable[str] | str) -> str:
    if isinstance(recent, str):
        recent = [recent]
    chunks = [str(task or "")]
    chunks.extend(str(item or "") for item in recent)
    return " ".join(chunk for chunk in chunks if chunk).lower()


def has_persona(sections: Sequence[Section]) -> bool:
    """Czy w sekcjach jest tekst persony (stale pola albo kotwica)."""
    return any(
        section.name in ("description", "personality", "scenario", "anchor")
        for section in sections
    )


def render_sections(sections: Sequence[Section]) -> str:
    return "\n\n".join(section.text for section in sections)
