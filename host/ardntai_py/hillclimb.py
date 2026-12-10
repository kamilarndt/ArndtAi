"""Ograniczona petla hill-climb (T23, #28): proba -> ocena -> poprawka do progu.

Semantyka z filmu 52JX83rGPLc [00:12:09-00:12:25]: zamiast jednej proby agent
iteruje do mierzalnego progu. Jedna proba to normalna tura z pelnym journalem
(at-most-once per proba): nieudane proby nie kasuja plikow, tylko dokumentuja
stan w transkrypcie (`hillclimb_attempt` z `attempt`/`score`).

Kryterium jest jawne w zadaniu (flaga `--criterion`), nigdy zgadywane przez
model. Bez kryterium zachowanie hosta nie zmienia sie (jedna proba).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


class CriterionError(Exception):
    """Zly opis kryterium — blad uzycia (exit 2), zero efektu."""


@dataclass
class EvalResult:
    """Wynik jednej oceny: `score` w [0, 1], `passed` = prog spelniony."""

    score: float
    passed: bool
    detail: str = ""

    def __post_init__(self) -> None:
        self.score = max(0.0, min(1.0, float(self.score)))
        self.passed = bool(self.passed)


class Criterion:
    """Jawny, mierzalny prog. `evaluate` czyta stan, niczego nie zmienia."""

    name: str = "criterion"

    def evaluate(self) -> EvalResult:
        raise NotImplementedError


class _FileContains(Criterion):
    def __init__(self, base: Path, path: str, text: str) -> None:
        self.base = base
        self.path = path
        self.text = text
        self.name = "file_contains:{}".format(path)

    def evaluate(self) -> EvalResult:
        try:
            content = (self.base / self.path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return EvalResult(0.0, False, "{}: brak pliku ({})".format(self.path, exc))
        if self.text in content:
            return EvalResult(1.0, True, "{} zawiera {!r}".format(self.path, self.text))
        return EvalResult(0.0, False, "{} nie zawiera {!r}".format(self.path, self.text))


class _FileMatches(Criterion):
    def __init__(self, base: Path, path: str, pattern: str) -> None:
        try:
            self.rx = re.compile(pattern)
        except re.error as exc:
            raise CriterionError("zly regex {!r}: {}".format(pattern, exc)) from exc
        self.base = base
        self.path = path
        self.pattern = pattern
        self.name = "file_matches:{}".format(path)

    def evaluate(self) -> EvalResult:
        try:
            content = (self.base / self.path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return EvalResult(0.0, False, "{}: brak pliku ({})".format(self.path, exc))
        if self.rx.search(content):
            return EvalResult(
                1.0, True, "{} pasuje do /{}/".format(self.path, self.pattern)
            )
        return EvalResult(
            0.0, False, "{} nie pasuje do /{}/".format(self.path, self.pattern)
        )


class _All(Criterion):
    """`all(...)`: prog spelniony, gdy spelnione sa wszystkie; score = srednia."""

    def __init__(self, criteria: list[Criterion]) -> None:
        if not criteria:
            raise CriterionError("all() wymaga co najmniej jednego kryterium")
        self.criteria = list(criteria)
        self.name = "all({})".format(", ".join(c.name for c in self.criteria))

    def evaluate(self) -> EvalResult:
        results = [c.evaluate() for c in self.criteria]
        score = sum(r.score for r in results) / len(results)
        passed = all(r.passed for r in results)
        return EvalResult(
            score, passed, "; ".join(r.detail for r in results)
        )


class _Any(Criterion):
    """`any(...)`: prog spelniony, gdy spelnione jest ktorekolwiek; score = max."""

    def __init__(self, criteria: list[Criterion]) -> None:
        if not criteria:
            raise CriterionError("any() wymaga co najmniej jednego kryterium")
        self.criteria = list(criteria)
        self.name = "any({})".format(", ".join(c.name for c in self.criteria))

    def evaluate(self) -> EvalResult:
        results = [c.evaluate() for c in self.criteria]
        score = max(r.score for r in results)
        passed = any(r.passed for r in results)
        return EvalResult(
            score, passed, "; ".join(r.detail for r in results)
        )


def file_contains(base: Path, path: str, text: str) -> Criterion:
    """Plik `path` (wzgledem `base`) zawiera `text`."""
    if not path:
        raise CriterionError("file_contains wymaga niepustej sciezki")
    return _FileContains(Path(base), path, text)


def file_matches(base: Path, path: str, pattern: str) -> Criterion:
    """Plik `path` (wzgledem `base`) pasuje do regexu `pattern` (search)."""
    if not path:
        raise CriterionError("file_matches wymaga niepustej sciezki")
    return _FileMatches(Path(base), path, pattern)


def all_of(*criteria: Criterion) -> Criterion:
    """Koniunkcja kryteriow (`all(...)` z opisu zadania)."""
    return _All(list(criteria))


def any_of(*criteria: Criterion) -> Criterion:
    """Alternatywa kryteriow (`any(...)` z opisu zadania)."""
    return _Any(list(criteria))


def parse_criterion(spec: str, base: Path) -> Criterion:
    """`file_contains:<sciezka>:<tekst>` | `file_matches:<sciezka>:<regex>` |
    `all(<spec>;...)` | `any(<spec>;...)`. Srednik rozdziela zagniezdzone specy."""
    text = (spec or "").strip()
    if not text:
        raise CriterionError("puste kryterium")
    lowered = text.lower()
    for combinator, factory in (("all(", all_of), ("any(", any_of)):
        if lowered.startswith(combinator):
            if not text.endswith(")"):
                raise CriterionError(
                    "{!r}: {}(...) musi konczyc sie ')'".format(spec, combinator[:-1])
                )
            inner = text[len(combinator) : -1]
            parts = [p.strip() for p in inner.split(";") if p.strip()]
            if not parts:
                raise CriterionError("{!r}: puste wnetrze".format(spec))
            return factory(*[parse_criterion(part, base) for part in parts])
    kind, sep, rest = text.partition(":")
    if not sep:
        raise CriterionError(
            "{!r}: oczekiwano 'file_contains:<sciezka>:<tekst>' albo"
            " 'file_matches:<sciezka>:<regex>'".format(spec)
        )
    path, psep, payload = rest.partition(":")
    if not psep or not path.strip():
        raise CriterionError("{!r}: brak sciezki albo wartosci po ':'".format(spec))
    path = path.strip()
    if kind == "file_contains":
        return file_contains(base, path, payload)
    if kind == "file_matches":
        return file_matches(base, path, payload)
    raise CriterionError(
        "{!r}: nieznane kryterium '{}' (file_contains|file_matches|all|any)".format(
            spec, kind
        )
    )


def parse_criteria(specs: list[str] | None, base: Path) -> Criterion | None:
    """Wiele flag `--criterion` laczy sie koniunkcja (`all`). Brak flag = None
    (jedna proba, zachowanie sprzed T23)."""
    specs = [s for s in (specs or []) if s and s.strip()]
    if not specs:
        return None
    parsed = [parse_criterion(spec, base) for spec in specs]
    if len(parsed) == 1:
        return parsed[0]
    return all_of(*parsed)


@dataclass
class AttemptRecord:
    attempt: int
    score: float
    passed: bool
    detail: str = ""


@dataclass
class HillResult:
    passed: bool
    attempts: list[AttemptRecord] = field(default_factory=list)

    @property
    def tries(self) -> int:
        return len(self.attempts)

    @property
    def last_score(self) -> float:
        return self.attempts[-1].score if self.attempts else 0.0


def run(
    criterion: Criterion,
    attempt_fn: Callable[[int], None],
    max_attempts: int = 3,
    on_attempt: Callable[[AttemptRecord], None] | None = None,
) -> HillResult:
    """Proba -> ocena -> (poprawka) do progu albo wyczerpania `max_attempts`.

    `attempt_fn(n)` wykonuje probe nr `n` (1-based) i zwraca sterowanie;
    ocena czyta stan po probie. Stop na pierwszym `passed`. Wyjatek z
    `attempt_fn` przerywa petle i przechodzi do wolajacego (zadna proba nie
    jest ukrywana ani powtarzana po cichu). Bez skutkow ubocznych poza tymi,
    ktore robi samo `attempt_fn` i `on_attempt`.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts musi byc >= 1")
    attempts: list[AttemptRecord] = []
    for number in range(1, max_attempts + 1):
        attempt_fn(number)
        result = criterion.evaluate()
        record = AttemptRecord(
            attempt=number,
            score=result.score,
            passed=result.passed,
            detail=result.detail,
        )
        attempts.append(record)
        if on_attempt is not None:
            on_attempt(record)
        if result.passed:
            return HillResult(passed=True, attempts=attempts)
    return HillResult(passed=False, attempts=attempts)
