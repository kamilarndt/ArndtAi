"""Karta persony (T6, #8): cztery pola, `character_book`, budzet.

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

`description` jest wymagany (pusta karta `{}` to blad walidacji, nie pusta
persona). `description`, `personality` i `scenario` sa stale obecne i budzet
nie usuwa ich nigdy. `first_mes` i `mes_example` wchodza na starcie (tura 0).
Wpis `character_book` wchodzi, gdy ktorys z jego `keywords` trafi w zadanie
albo w ostatnie tury (`recent`), z dopasowaniem po granicy slowa i bez
wzgledu na wielkosc liter.

Budzet tokenow to `ceil(znaki / 4)`. Przeplenienie tnie najpierw
`mes_example`, potem wpisy `character_book`, potem `first_mes`; stale pola
persony zostaja nawet wowczas, gdy same przekraczaja budzet. W karcie wyzszy
`priority` znaczy wazniejszy — sekcja dostaje `4 - priority` (co najwyzej 4),
wiec wpis o wysokim priorytecie przezywa dluzej, ale `mes_example` (5)
i tak wypada pierwszy.

Sciezka `--persona` jest zawierana: po `.resolve()` musi zostac w
`<workspace>/personality` albo `<repo>/personality`. Wzgledna sciezka jest
liczona od workspace. Domyslna karta zawsze pochodzi z repo — agent nie moze
przepisac sobie persony plikiem w workspace. `--persona-file` to zaufane
wejscie i moze wskazac dowolna sciezke.

Persona jest zawsze-on. Kotwica persony wroci, gdy pojawi sie kompakcja
historii; dzis `description`/`personality`/`scenario` sa wstrzykiwane co ture,
wiec duplikowanie ich kosztowaloby tokeny bez zysku.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_BUDGET_TOKENS = 600

#: Katalog persony w workspace i przyklad w repo (obok `host/`).
CARD_RELATIVE = Path("personality") / "card.json"
REPO_PERSONALITY = Path(__file__).resolve().parents[2] / "personality"
REPO_CARD = REPO_PERSONALITY / "card.json"

STRING_FIELDS = ("description", "personality", "scenario", "first_mes", "mes_example")
CARD_KEYS = set(STRING_FIELDS) | {"character_book"}
ENTRY_KEYS = {"keywords", "content", "priority", "token_budget"}

#: Im nizszy numer, tym wazniejsza sekcja. `mes_example` (5) wypada pierwszy,
#: potem ksiazka (3-4), potem `first_mes` (2); stale pola 0-2 sa chronione.
PRIORITY = {
    "description": 0,
    "personality": 1,
    "scenario": 2,
    "first_mes": 2,
    "book": 4,
    "mes_example": 5,
}

#: Budzet nie usuwa zadnej z tych sekcji — persona jest zawsze-on.
NEVER_CUT = frozenset({"description", "personality", "scenario"})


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

    def sections(
        self,
        task: str,
        budget: int = DEFAULT_BUDGET_TOKENS,
        *,
        turn: int = 0,
        recent: Iterable[str] | str = (),
    ) -> list[Section]:
        """Kontekst persony dla zadania, po budzecie.

        Stale: `description`, `personality`, `scenario` (nigdy nie ucinane).
        Na starcie (tura 0) dochodza `first_mes` i `mes_example`; wpisy
        `character_book` wchodza warunkowo, gdy trafia slowo kluczowe.
        """
        _check_turn(turn)
        candidates = self._permanent(turn=turn)
        candidates.extend(self._book_sections(task, recent))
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
                    # Wpis o wyzszym priorytecie dostaje nizszy numer (3 albo
                    # 4), ale zawsze miesci sie w 3-4 — czyli ponizej
                    # `mes_example` (5) i powyzej `first_mes` (2). Kolejnosc
                    # ciecia jest stala: mes_example → ksiazka → first_mes.
                    priority=max(
                        3, min(PRIORITY["book"], PRIORITY["book"] - entry.priority)
                    ),
                    tokens=estimate_tokens(content),
                )
            )
        return sections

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

    1. `description`, `personality` i `scenario` zostaja zawsze, nawet ponad
       budzet (persona jest zawsze-on).
    2. Przeplenienie usuwa najpierw `mes_example`, potem wpisy
       `character_book`, potem `first_mes`; kolejnosc wejscia jest zachowana.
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
    _require(
        isinstance(keywords, list) and keywords,
        where + ": 'keywords' musi byc niepusta lista",
    )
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
    """Waliduje juz sparsowany JSON i zwraca `Card`.

    `description` jest wymagany i niepusty — pusta karta `{}` to blad, nie
    persona bez tresci.
    """
    _require(isinstance(raw, dict), "{}: tresc musi byc obiektem JSON".format(label))

    unknown = sorted(set(raw) - CARD_KEYS)
    _require(
        not unknown,
        "{}: nieznane pola {} (dozwolone: {})".format(
            label, ", ".join(unknown), ", ".join(sorted(CARD_KEYS))
        ),
    )

    _require("description" in raw, "{}: brak pola 'description'".format(label))
    fields = {name: _text(raw, name, label) for name in STRING_FIELDS}
    _require(
        fields["description"] != "",
        "{}: pole 'description' nie moze byc puste".format(label),
    )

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


# ---------------------------------------------------------------------------
# Sciezka karty: containment
# ---------------------------------------------------------------------------


def _roots(workspace: Path | str) -> list[Path]:
    return [
        (Path(workspace).resolve() / "personality"),
        REPO_PERSONALITY.resolve(),
    ]


def resolve_card_path(name: str, workspace: Path | str) -> Path:
    """`--persona`: plik musi zostac w `workspace/personality` albo repo.

    Wzgledna sciezka jest liczona od workspace (nie od CWD). Sciezka
    absolutna jest dozwolona tylko wowczas, gdy po `.resolve()` wpada
    w jeden z dwoch katalogow persony; symlink uciekajacy poza root jest
    odrzucany. Brak pliku tez jest `CardError`.
    """
    _require(isinstance(name, str) and name.strip() != "", "nazwa karty jest pusta")
    workspace = Path(workspace).resolve()
    roots = _roots(workspace)
    raw = Path(name.strip())

    if raw.is_absolute():
        candidates = [raw]
    else:
        candidates = [
            workspace / raw,
            workspace / "personality" / raw,
            REPO_PERSONALITY / raw,
        ]

    saw_outside = False
    saw_inside = False
    existing_outside = False
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError as exc:
            raise CardError(
                "karta {!r}: nie mozna rozwiazac sciezki: {}".format(name, exc)
            ) from exc
        if not any(resolved.is_relative_to(root) for root in roots):
            saw_outside = True
            if resolved.exists():
                existing_outside = True
            continue
        saw_inside = True
        if resolved.is_file():
            return resolved

    if existing_outside or (saw_outside and not saw_inside):
        raise CardError(
            "karta {!r}: sciezka poza dozwolonymi katalogami personality ({})".format(
                name, ", ".join(str(root) for root in roots)
            )
        )
    raise CardError(
        "karta {!r}: brak pliku (szukalem w {} i {})".format(
            name, workspace / "personality", REPO_PERSONALITY
        )
    )


def load_persona(name: str, workspace: Path | str) -> Card:
    """Karta `--persona` po containment, gotowa do uzycia."""
    return load_card(resolve_card_path(name, workspace))


def default_card_path() -> Path | None:
    """Domyslna karta zawsze z repo — workspace nie nadpisuje persony."""
    return REPO_CARD if REPO_CARD.is_file() else None


# ---------------------------------------------------------------------------
# Pomocnicze
# ---------------------------------------------------------------------------


def _haystack(task: str, recent: Iterable[str] | str) -> str:
    if isinstance(recent, str):
        recent = [recent]
    chunks = [str(task or "")]
    chunks.extend(str(item or "") for item in recent)
    return " ".join(chunk for chunk in chunks if chunk).lower()
