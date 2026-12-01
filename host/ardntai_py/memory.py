"""Pamiec v1 hosta: sekcje, budzet tokenow, proweniencja, FTS (T5, #7).

Poziomy (zgodnie ze spec 2026-11-27):

- `lite`  — `profile.md` + `memory/project.md`,
- `pro`   — wyzej + vault drugiego mozgu + `memory/facts.md` +
  `memory/episodes.md`,
- `ultra` — wyzej + `memory/graph.md`.

Vault to katalog `.agent-memory/vault/` zapisywany przez `memory.ingest`
w rdzeniu: `index.md` plus notatki `.md` (bez podkatalogow). Sekcja `vault`
najpierw pokazuje `index.md`, potem notatki od najnowszej. Czytanie jest
zawężone: sam katalog vaulta musi być realnym katalogiem (symlink daje zero
sekcji), a symlinki plików i pliki poza realnym vaultem są pomijane (`lstat`,
`resolve`, `O_NOFOLLOW`); liczba notatek to `MAX_NOTES`, plik to najwyżej
`MAX_NOTE_BYTES`, a odczyt kończy się z budżetem.

Sekcje maja priorytet: `profile` (nigdy nie ucinany) > `project` > `vault` >
`facts` > `episodes` > `graph` > `fts`. Budzet jest szacowany jako
`ceil(chars / 4)`.
Przepelnienie usuwa najpierw cala sekcje o najnizszym priorytecie; `profile`
zostaje nawet wowczas, gdy sam przekracza budzet.

Fakt ma `source_session`, `date` i `confidence`. Ten sam `key` to jeden fakt:
nowszy (data) zastepuje starszy, rowna data z wyzsza pewnoscia wygrywa,
identyczny tekst nie tworzy duplikatu.

`select(sections, budget)` jest czysta funkcja (bez I/O) — to seam testowy
budzetu i priorytetu. `context_sections(task, workspace)` dokłada pliki i FTS.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import stat
import time
from dataclasses import dataclass, replace
from pathlib import Path

DEFAULT_BUDGET_TOKENS = 1200

LEVELS = ("lite", "pro", "ultra")

#: Plik sekcji wzgledem workspace.
SECTION_FILES = {
    "profile": "profile.md",
    "project": "memory/project.md",
    "facts": "memory/facts.md",
    "episodes": "memory/episodes.md",
    "graph": "memory/graph.md",
}

#: Im nizszy numer, tym wazniejsza sekcja.
PRIORITY = {
    "profile": 0,
    "project": 1,
    "vault": 2,
    "facts": 3,
    "episodes": 4,
    "graph": 5,
    "fts": 6,
}

#: Sekcje obecne na danym poziomie (poza FTS, ktory zalezy od zapytania).
LEVEL_SECTIONS = {
    "lite": ("profile", "project"),
    "pro": ("profile", "project", "vault", "facts", "episodes"),
    "ultra": ("profile", "project", "vault", "facts", "episodes", "graph"),
}

#: Katalog drugiego mozgu zapisywany przez `memory.ingest` w rdzeniu.
VAULT_DIR = ".agent-memory/vault"
VAULT_INDEX = "index.md"

#: Twarde limity sekcji vault: liczba notatek i bajty jednego pliku.
MAX_NOTES = 200
MAX_NOTE_BYTES = 256 * 1024

#: Miejsce na naglowek sekcji (notatki, tokeny) i naglowki notatek.
VAULT_HEADER_RESERVE = 160

#: Budzet nie uciania zadnej sekcji z tej listy.
NEVER_CUT = frozenset({"profile"})

FACT_RE = re.compile(
    r"^- \*\*(?P<key>.+?)\*\* — (?P<text>.*)"
    r" \((?P<meta>source_session=[^)]*)\)$"
)


class MemoryError(Exception):
    """Zly poziom pamieci albo nieczytelny plik pamieci."""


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
class Fact:
    key: str
    text: str
    source_session: str = ""
    date: str = ""
    confidence: float = 0.0

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "text": self.text,
            "source_session": self.source_session,
            "date": self.date,
            "confidence": self.confidence,
        }


# ---------------------------------------------------------------------------
# Budzet
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """Szacunek: 4 znaki = 1 token (bez tokenizera, deterministycznie)."""
    return int(math.ceil(len(text) / 4.0))


def make_section(name: str, text: str) -> Section:
    if name not in PRIORITY:
        raise MemoryError("nieznana sekcja pamieci {!r}".format(name))
    return Section(name=name, text=text, priority=PRIORITY[name], tokens=estimate_tokens(text))


def _order(section: Section) -> tuple[int, str]:
    return (section.priority, section.name)


def select(sections: list[Section], budget: int) -> list[Section]:
    """Wybiera sekcje mieszczace sie w budzecie — czysta, deterministyczna.

    1. `profile` zostaje zawsze, nawet gdy sam przekracza budzet.
    2. przepelnienie usuwa najpierw cala sekcje o najnizszym priorytecie,
    3. dopiero gdy zostaje sam `profile`, budzet moze byc przekroczony.
    """
    if budget < 0:
        raise MemoryError("budzet tokenow nie moze byc ujemny")
    kept = sorted(sections, key=_order)
    used = sum(section.tokens for section in kept)
    while used > budget:
        victims = [section for section in kept if section.name not in NEVER_CUT]
        if not victims:
            break  # zostal sam profil — jego nigdy nie ucinamy
        victim = max(victims, key=_order)  # najwyzszy PRIORITY = najmniej wazna
        kept.remove(victim)
        used -= victim.tokens
    return sorted(kept, key=_order)


# ---------------------------------------------------------------------------
# Pliki pamieci
# ---------------------------------------------------------------------------


def read_text(path: Path) -> str | None:
    """Tresc pliku pamieci albo `None`; brak/nie-UTF8 pliku nie jest bledem."""
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def profile_text(workspace: Path | str) -> str | None:
    return read_text(Path(workspace) / SECTION_FILES["profile"])


def _open_vault(workspace: Path | str) -> int | None:
    """Otwiera realny katalog vaulta bez podazania za symlinkami.

    `lstat` wymaga katalogu (nie symlinku), `resolve()` musi wskazac dokladnie
    `<realny workspace>/.agent-memory/vault` (wiec symlink vaulta albo rodzica
    jest odrzucany), a `O_DIRECTORY|O_NOFOLLOW` zamyka wyscig; `fstat` pilnuje,
    ze otwarty fd to ten sam inode, ktory sprawdzil `lstat`. Zwraca fd do
    zamkniecia przez wywolujacego albo `None`.
    """
    path = Path(workspace) / VAULT_DIR
    try:
        checked = os.lstat(path)
    except OSError:
        return None
    if stat.S_ISLNK(checked.st_mode) or not stat.S_ISDIR(checked.st_mode):
        return None
    try:
        real_workspace = Path(workspace).resolve(strict=True)
        real_vault = path.resolve(strict=True)
    except OSError:
        return None
    if real_vault != real_workspace / VAULT_DIR:
        return None  # vault albo jego rodzic ucieka poza realny workspace
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        opened = os.fstat(fd)
    except OSError:
        os.close(fd)
        return None
    if (opened.st_dev, opened.st_ino) != (checked.st_dev, checked.st_ino):
        os.close(fd)
        return None
    return fd


def _vault_note_names(fd: int) -> list[tuple[str, int]]:
    """Nazwy notatek `.md` z fd katalogu, od najnowszej, max `MAX_NOTES`.

    `lstat(dir_fd=fd)` odrzuca symlinki i podkatalogi; mtime z przyszlosci
    jest przycinany do `now`.
    """
    try:
        names = os.listdir(fd)
    except OSError:
        return []
    now = time.time_ns()
    notes: list[tuple[str, int]] = []
    for name in names:
        if name == VAULT_INDEX or not name.lower().endswith(".md"):
            continue
        try:
            st = os.lstat(name, dir_fd=fd)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        notes.append((name, min(st.st_mtime_ns, now)))
    notes.sort(key=lambda item: (-item[1], item[0]))
    return notes[:MAX_NOTES]


def _read_note_at(fd: int, name: str, max_bytes: int) -> str | None:
    """Czytaj plik z fd katalogu, bez symlinkow i najwyzej `max_bytes`.

    `lstat(dir_fd=fd)` odrzuca symlinki, `O_NOFOLLOW` zamyka wyscig, a odczyt
    jest ograniczony budzetem. Nie-UTF8 plik (poza obcieciem granicy znaku)
    jest pomijany.
    """
    try:
        if not stat.S_ISREG(os.lstat(name, dir_fd=fd).st_mode):
            return None
    except OSError:
        return None
    try:
        note_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    except OSError:
        return None
    chunks: list[bytes] = []
    total = 0
    try:
        while total < max_bytes:
            chunk = os.read(note_fd, max_bytes - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError:
        return None
    finally:
        os.close(note_fd)
    data = b"".join(chunks)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        if len(data) < max_bytes or exc.end < len(data) - 3:
            return None  # naprawde nie-UTF8, nie obciecie na granicy znaku
        text = data.decode("utf-8", errors="ignore")
    return text.strip() or None


def vault_section(
    workspace: Path | str, *, budget: int = DEFAULT_BUDGET_TOKENS
) -> Section | None:
    """Sekcja `vault`: `index.md`, potem notatki od najnowszej.

    Brak vaulta, vault-symlink, pusty vault, symlinki i pliki nie-UTF8 sa
    pomijane — drugi mozg nie moze wywrocic zadania. Czytamy tylko do
    wyczerpania `budget` (bajty = `min(MAX_NOTE_BYTES, pozostale_znaki + 1)`),
    wiec duzy plik nie zuzywa pamieci ponad budzet. Naglowek podaje liczbe
    notatek i szacunek tokenow tresci.
    """
    if budget <= 0:
        return None
    fd = _open_vault(workspace)
    if fd is None:
        return None
    try:
        remaining = max(0, budget * 4 - VAULT_HEADER_RESERVE)
        parts: list[str] = []
        index_text = _read_note_at(
            fd, VAULT_INDEX, min(MAX_NOTE_BYTES, remaining + 1)
        )
        if index_text:
            chunk = index_text[:remaining]
            parts.append(chunk)
            remaining -= len(chunk)

        notes = 0
        truncated = False
        for name, _mtime in _vault_note_names(fd):
            if remaining <= 0:
                break
            heading = "## {}".format(name)
            text = _read_note_at(fd, name, min(MAX_NOTE_BYTES, remaining + 1))
            if not text:
                continue
            avail = remaining - len(heading) - 2
            if avail <= 0:
                break
            chunk = text[:avail]
            if len(text) > avail:
                chunk += "…"
                truncated = True
            parts.append(heading)
            parts.append(chunk)
            remaining -= len(heading) + 2 + len(chunk)
            notes += 1
            if truncated:
                break
    finally:
        os.close(fd)
    if not parts:
        return None
    body = "\n\n".join(parts)
    header = "# Second brain vault ({} notatek, ~{} tokenow)".format(
        notes, estimate_tokens(body)
    )
    return make_section("vault", header + "\n\n" + body)


def _sections_from_files(
    workspace: Path, level: str, budget: int = DEFAULT_BUDGET_TOKENS
) -> list[Section]:
    if level not in LEVELS:
        raise MemoryError(
            "zly poziom pamieci {!r} (dozwolone: {})".format(level, ", ".join(LEVELS))
        )
    workspace = Path(workspace)
    sections: list[Section] = []
    used = 0
    for name in LEVEL_SECTIONS[level]:
        if name == "vault":
            vault = vault_section(workspace, budget=max(0, budget - used))
            if vault is not None:
                sections.append(vault)
                used += vault.tokens
            continue
        text = read_text(workspace / SECTION_FILES[name])
        if text:
            section = make_section(name, text)
            sections.append(section)
            used += section.tokens
    return sections


# ---------------------------------------------------------------------------
# FTS5 po transkryptach hosta
# ---------------------------------------------------------------------------


def _query_terms(query: str) -> list[str]:
    return [term for term in re.findall(r"\w+", query, re.UNICODE) if term]


def search_transcripts(
    workspace: Path | str, query: str, *, limit: int = 5
) -> str | None:
    """Szuka slow w `.agent/transcripts/*.jsonl` przez SQLite FTS5.

    Brak transkryptow, brak FTS5 albo puste zapytanie to `None` — pamiec nie
    moze wywrocic zadania z powodu dodatku. Kazdy trafiony wiersz to
    `[sesja] kind: tresc` (przyciety), zeby sekcja byla czytelna.
    """
    terms = _query_terms(query or "")
    if not terms:
        return None
    files = sorted((Path(workspace) / ".agent" / "transcripts").glob("*.jsonl"))
    if not files:
        return None
    match = " OR ".join('"{}"'.format(term.replace('"', '""')) for term in terms)
    hits: list[str] = []
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE search USING fts5(session, kind, body)"
            )
            for path in files:
                session = path.stem
                try:
                    lines = path.read_text(encoding="utf-8").splitlines()
                except (OSError, UnicodeDecodeError):
                    continue
                for line in lines:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        event = {"kind": "line", "body": line}
                    kind = str(event.get("kind", ""))
                    body = " ".join(
                        str(value)
                        for key, value in sorted(event.items())
                        if key not in ("kind", "at")
                    )
                    conn.execute(
                        "INSERT INTO search(session, kind, body) VALUES(?, ?, ?)",
                        (session, kind, body),
                    )
            rows = conn.execute(
                "SELECT session, kind, body FROM search WHERE search MATCH ?"
                " LIMIT ?",
                (match, limit),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    for session, kind, body in rows:
        hits.append("[{}] {}: {}".format(session, kind, body[:200]))
    return "\n".join(hits) or None


# ---------------------------------------------------------------------------
# Sekcje kontekstu
# ---------------------------------------------------------------------------


def context_sections(
    task: str,
    workspace: Path | str,
    *,
    level: str = "lite",
    budget: int = DEFAULT_BUDGET_TOKENS,
    query: str | None = None,
) -> list[Section]:
    """Sekcje kontekstu dla zadania, po budzecie i priorytecie.

    `profile.md` jest zawsze brany, gdy istnieje; brak plikow daje pusta liste
    (bez bledu). FTS jest dokladany na poziomie `pro`/`ultra`, a vault czyta
    tylko do pozostalego budzetu.
    """
    sections = _sections_from_files(Path(workspace), level, budget)
    if level in ("pro", "ultra"):
        found = search_transcripts(workspace, query if query is not None else task)
        if found:
            sections.append(make_section("fts", found))
    return select(sections, budget)


# ---------------------------------------------------------------------------
# Fakty: proweniencja i supersede
# ---------------------------------------------------------------------------


def _auto_key(text: str) -> str:
    key = re.sub(r"\s+", " ", text.strip().lower())
    return key[:80] or "fact"


def _clean(value: str) -> str:
    return " ".join(str(value).replace("**", "").split())


def render_fact(fact: Fact) -> str:
    meta = "source_session={}, date={}, confidence={:.2f}".format(
        _clean(fact.source_session), _clean(fact.date), float(fact.confidence)
    )
    return "- **{}** — {} ({})".format(_clean(fact.key), _clean(fact.text), meta)


def render_facts(facts: list[Fact]) -> str:
    return "\n".join(render_fact(fact) for fact in facts)


def _parse_meta(raw: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for piece in raw.split(","):
        key, sep, value = piece.strip().partition("=")
        if sep:
            meta[key.strip()] = value.strip()
    return meta


def parse_facts(text: str) -> list[Fact]:
    """Parsuje `memory/facts.md`; linie bez metadanych tez sa faktami."""
    facts: list[Fact] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or not line.startswith("- "):
            continue
        match = FACT_RE.match(line)
        if match:
            meta = _parse_meta(match.group("meta"))
            try:
                confidence = float(meta.get("confidence", "0") or "0")
            except ValueError:
                confidence = 0.0
            facts.append(
                Fact(
                    key=_clean(match.group("key")),
                    text=_clean(match.group("text")),
                    source_session=meta.get("source_session", ""),
                    date=meta.get("date", ""),
                    confidence=confidence,
                )
            )
        else:
            body = line[2:].strip()
            facts.append(Fact(key=_auto_key(body), text=body))
    return facts


def _newer_wins(old: Fact, new: Fact) -> bool:
    if new.date != old.date:
        return new.date > old.date
    if _clean(new.text) == _clean(old.text):
        return False  # identyczny fakt: duplikat, nie supersede
    return new.confidence > old.confidence


def supersede(facts: list[Fact], new: Fact) -> list[Fact]:
    """Jeden fakt na `key`: nowszy zastepuje starszy, bez duplikatow."""
    if not new.key.strip():
        new = replace(new, key=_auto_key(new.text))
    result: list[Fact] = []
    seen = False
    for old in facts:
        if old.key != new.key:
            result.append(old)
            continue
        if seen:
            continue  # stare duplikaty tego samego klucza znikaja
        seen = True
        result.append(new if _newer_wins(old, new) else old)
    if not seen:
        result.append(new)
    return result


def load_facts(workspace: Path | str) -> list[Fact]:
    return parse_facts(read_text(Path(workspace) / SECTION_FILES["facts"]) or "")


def add_fact(workspace: Path | str, fact: Fact) -> list[Fact]:
    """Dopisuje fakt z supersede i zapisuje `memory/facts.md`."""
    workspace = Path(workspace)
    facts = supersede(load_facts(workspace), fact)
    path = workspace / SECTION_FILES["facts"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_facts(facts) + "\n", encoding="utf-8")
    return facts
