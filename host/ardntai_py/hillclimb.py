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

#: Ocena czyta co najwyzej tyle (pliki wieksze dostaja score 0 bez czytania).
MAX_EVAL_BYTES = 1024 * 1024

#: Najdluzszy dopuszczalny regex w `file_matches` (rowniez anty-ReDoS).
MAX_PATTERN_LEN = 200

#: Heurystyka anty-ReDoS: grupa z kwantyfikatorem w srodku i kwantyfikatorem
#: na zewnatrz (`(a+)+`, `(a{2,5})*`, ...) — klasyczny wykladniczy backtracking.
_RISKY_NESTED = re.compile(r"\([^()]*[+*?{][^()]*\)\s*[+*?{]")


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


def _resolve_within(base: Path, path: str) -> Path:
    """Sciezka kryterium zawarta w workspace albo `CriterionError`.

    Odrzuca sciezki absolutne i uciekajace (`..` poza workspace) PRZED
    czytaniem — parsowanie jest bez efektow, wiec CLI konczy sie exit 2 bez
    odczytu i bez `.agent`. Rozwiazuje tez symlinki (`resolve()`), wiec
    ucieczka symlinkiem tez nie przechodzi.
    """
    if not path or not path.strip():
        raise CriterionError("kryterium wymaga niepustej sciezki")
    candidate = Path(path.strip())
    if candidate.is_absolute():
        raise CriterionError(
            "{!r}: sciezka absolutna poza workspace".format(path)
        )
    root = Path(base).resolve()
    full = (root / candidate).resolve()
    try:
        full.relative_to(root)
    except ValueError:
        raise CriterionError(
            "{!r}: sciezka ucieka poza workspace".format(path)
        ) from None
    return full


def _read_capped(target: Path, path: str) -> tuple[str | None, str]:
    """Tresc pliku albo `(None, powod)`: brak, za duzy (> 1 MB), nie-UTF8."""
    try:
        if target.stat().st_size > MAX_EVAL_BYTES:
            return None, "{}: plik > 1 MB — poza ocena".format(path)
        content = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, "{}: brak pliku ({})".format(path, exc)
    return content, ""


class _FileContains(Criterion):
    def __init__(self, base: Path, path: str, text: str) -> None:
        self.path = path.strip()
        self.root = Path(base).resolve()
        self.target = _resolve_within(base, path)
        self.text = text
        self.name = "file_contains:{}".format(self.path)

    def _escape_check(self) -> str | None:
        """Ponowna kontrola po ewentualnej podmianie symlinka miedzy
        konstrukcja a ocena: ucieczka = score 0, zero odczytu."""
        try:
            if self.target.resolve().relative_to(self.root):
                return None
        except ValueError:
            return "{}: poza workspace".format(self.path)
        except OSError:
            pass
        return None

    def evaluate(self) -> EvalResult:
        problem = self._escape_check()
        if problem is not None:
            return EvalResult(0.0, False, problem)
        content, problem = _read_capped(self.target, self.path)
        if content is None:
            return EvalResult(0.0, False, problem)
        if self.text in content:
            return EvalResult(1.0, True, "{} zawiera {!r}".format(self.path, self.text))
        return EvalResult(0.0, False, "{} nie zawiera {!r}".format(self.path, self.text))


class _FileMatches(Criterion):
    def __init__(self, base: Path, path: str, pattern: str) -> None:
        if len(pattern) > MAX_PATTERN_LEN:
            raise CriterionError(
                "regex ma {} znakow (limit {})".format(len(pattern), MAX_PATTERN_LEN)
            )
        if _RISKY_NESTED.search(pattern):
            raise CriterionError(
                "regex {!r}: zagniezdzony kwantyfikator (ryzyko ReDoS)".format(pattern)
            )
        try:
            self.rx = re.compile(pattern)
        except re.error as exc:
            raise CriterionError("zly regex {!r}: {}".format(pattern, exc)) from exc
        self.path = path.strip()
        self.root = Path(base).resolve()
        self.target = _resolve_within(base, path)
        self.pattern = pattern
        self.name = "file_matches:{}".format(self.path)

    def evaluate(self) -> EvalResult:
        try:
            if self.target.resolve().relative_to(self.root):
                pass
        except ValueError:
            return EvalResult(0.0, False, "{}: poza workspace".format(self.path))
        except OSError:
            pass
        content, problem = _read_capped(self.target, self.path)
        if content is None:
            return EvalResult(0.0, False, problem)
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
    return _FileContains(Path(base), path, text)


def file_matches(base: Path, path: str, pattern: str) -> Criterion:
    """Plik `path` (wzgledem `base`) pasuje do regexu `pattern` (search)."""
    return _FileMatches(Path(base), path, pattern)


def all_of(*criteria: Criterion) -> Criterion:
    """Koniunkcja kryteriow (`all(...)` z opisu zadania)."""
    return _All(list(criteria))


def any_of(*criteria: Criterion) -> Criterion:
    """Alternatywa kryteriow (`any(...)` z opisu zadania)."""
    return _Any(list(criteria))


def _split_top_level(inner: str, spec: str) -> list[str]:
    """Dzieli wnetrze `all()/any()` po `;` na glebokosci 0.

    Nawiasy sa liczone (zagniezdzone `all()/any()` i grupy regexowe dzialaja),
    a `\\;` to escapowany srednik tresci (np. w tekscie albo regexie) — po
    podziale wraca do `;`. Niezbalansowane nawiasy to `CriterionError`.
    """
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    escaped = False
    for char in inner:
        if escaped:
            buf.append(char)
            escaped = False
            continue
        if char == "\\":
            buf.append(char)
            escaped = True
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise CriterionError("{!r}: niezbalansowane nawiasy".format(spec))
        if char == ";" and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(char)
    if depth != 0:
        raise CriterionError("{!r}: niezbalansowane nawiasy".format(spec))
    parts.append("".join(buf))
    return [part.strip() for part in parts if part.strip()]


def parse_criterion(spec: str, base: Path) -> Criterion:
    """`file_contains:<sciezka>:<tekst>` | `file_matches:<sciezka>:<regex>` |
    `all(<spec>;...)` | `any(<spec>;...)`. Srednik na glebokosci 0 rozdziela
    zagniezdzone specy; `\\;` to srednik tresci. Sciezki sa zawierane w
    workspace (absolutne i uciekajace to `CriterionError` przed czytaniem)."""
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
            parts = _split_top_level(inner, spec)
            if not parts:
                raise CriterionError("{!r}: puste wnetrze".format(spec))
            return factory(*[parse_criterion(part, base) for part in parts])
    # Lisc: `\;` to escapowany srednik tresci (splitter go nie ruszyl, zeby
    # nie psuc zagniezdzen; odkrywamy dopiero tutaj). Dla regexu `;` i tak
    # znaczy srednik, dla tekstu — doslowna tresc.
    text = text.replace("\\;", ";")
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
