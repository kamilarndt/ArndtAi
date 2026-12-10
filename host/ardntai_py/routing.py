"""Tiered model routing + budżet sesji (T18, #23).

Film 52JX83rGPLc [00:17:05–00:17:12] (tokenomics): tanie/szybkie vs mocne
per zadanie, wybór jawny, budżet pod kontrolą. Tylko stdlib, zero sieci
w testach (stub providera zamiast HTTP).

Trzy rodzaje zadań:

- `read` — tylko odczyt (`fs.read`, `fs.list`, `skill.load`) → tani/szybki,
- `write` — jakikolwiek zapis → domyślny,
- `critical` — review-accept / hill-climb (`criterion`) → mocny.

Brak konfigu = dzisiejsze zachowanie (wszystko `mock`, powód `default`).
Konfig: `<ws>/.agent/routing.json` albo sekcja `routing` w profilu:

    {"rules": {"read": {"provider": "mock", "model": "cheap", "max_steps": 8},
               "write": {"provider": "mock", "model": "default"},
               "critical": {"provider": "openai", "model": "strong"}},
     "budget_tokens": 50000,
     "fallback": {"provider": "mock", "model": "mock-cheap"}}

Zły JSON / zły kształt to `RoutingError` (fail-closed, CLI: exit 2).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import provider as provider_mod

#: Narzędzia czysto odczytowe — zadanie złożone tylko z nich to `read`.
READ_TOOLS = frozenset({"fs.read", "fs.list", "skill.load"})

#: Domyślna trasa bez konfigu: dzisiejsze zachowanie (mock, bez cięć).
DEFAULT_ROUTE = {"provider": "mock", "model": "mock", "max_steps": None}

#: Szacunkowa cena za 1000 tokenów (wejście+wyjście razem, USD) — tylko rząd
#: wielkości do licznika sesji, nie faktura. Nieznany model = 0.0.
PRICE_PER_1K = {
    "mock": 0.0,
    "mock-cheap": 0.0,
    "cheap": 0.0005,
    "default": 0.002,
    "strong": 0.01,
    "deepseek-v4.1-flash": 0.001,
}

ROUTING_FILE = Path(".agent") / "routing.json"

VALID_KINDS = ("read", "write", "critical")


class RoutingError(Exception):
    """Zły konfig routingu — fail-closed, żaden efekt nie powstaje."""


@dataclass
class Route:
    """Wybrana trasa: skąd decyzja, jakim modelem i dlaczego."""

    kind: str
    provider: str
    model: str
    max_steps: int | None = None
    reason: str = "default"
    fallback: dict | None = None

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "provider": self.provider,
            "model": self.model,
            "max_steps": self.max_steps,
            "reason": self.reason,
        }


@dataclass
class RoutingPolicy:
    """Sparsowane reguły z `routing.json` albo z profilu."""

    rules: dict = field(default_factory=dict)
    budget_tokens: int | None = None
    fallback: dict | None = None
    source: str = "default"

    def route_for(self, kind: str, critical: bool = False) -> Route:
        """Trasa dla rodzaju zadania; `critical=True` wymusza mocną."""
        want = "critical" if critical else kind
        if want not in VALID_KINDS:
            want = "write"
        rule = self.rules.get(want) or {}
        base = dict(DEFAULT_ROUTE)
        base.update({k: rule[k] for k in ("provider", "model", "max_steps") if k in rule})
        reason = (
            "default (brak konfigu)"
            if self.source == "default"
            else "{}:{} z {}".format(want, base["model"], self.source)
        )
        return Route(
            kind=want,
            provider=str(base["provider"]),
            model=str(base["model"]),
            max_steps=base["max_steps"],
            reason=reason,
            fallback=self.fallback,
        )


def _check_rule(name: str, rule: Any) -> dict:
    if not isinstance(rule, dict):
        raise RoutingError("regula {!r} musi byc obiektem".format(name))
    known = {"provider", "model", "max_steps"}
    extra = set(rule) - known
    if extra:
        raise RoutingError("regula {!r} ma nieznane pola: {}".format(name, sorted(extra)))
    out: dict = {}
    if "provider" in rule:
        if rule["provider"] not in ("mock", "openai"):
            raise RoutingError(
                "regula {!r}: provider musi byc mock|openai".format(name)
            )
        out["provider"] = rule["provider"]
    if "model" in rule:
        if not isinstance(rule["model"], str) or not rule["model"].strip():
            raise RoutingError("regula {!r}: model musi byc niepustym stringiem".format(name))
        out["model"] = rule["model"].strip()
    if "max_steps" in rule:
        value = rule["max_steps"]
        if value is not None and (not isinstance(value, int) or value < 1):
            raise RoutingError("regula {!r}: max_steps musi byc int >= 1 albo null".format(name))
        out["max_steps"] = value
    return out


def policy_from_dict(data: Any, source: str) -> RoutingPolicy:
    """Walidacja fail-closed: zły kształt to `RoutingError`, nie domyślny."""
    if not isinstance(data, dict):
        raise RoutingError("routing w {} musi byc obiektem".format(source))
    extra = set(data) - {"rules", "budget_tokens", "fallback"}
    if extra:
        raise RoutingError("routing w {} ma nieznane pola: {}".format(source, sorted(extra)))
    raw_rules = data.get("rules", {})
    if not isinstance(raw_rules, dict):
        raise RoutingError("routing.rules w {} musi byc obiektem".format(source))
    rules = {}
    for name in VALID_KINDS:
        if name in raw_rules:
            rules[name] = _check_rule(name, raw_rules[name])
    unknown = set(raw_rules) - set(VALID_KINDS)
    if unknown:
        raise RoutingError("routing.rules w {} ma nieznane rodzaje: {}".format(source, sorted(unknown)))
    budget = data.get("budget_tokens")
    if budget is not None and (not isinstance(budget, int) or isinstance(budget, bool) or budget < 1):
        raise RoutingError("budget_tokens w {} musi byc int >= 1".format(source))
    fallback = data.get("fallback")
    if fallback is not None:
        fallback = _check_rule("fallback", fallback)
    return RoutingPolicy(rules=rules, budget_tokens=budget, fallback=fallback, source=source)


def load_policy(
    workspace: Path,
    explicit: str | Path | None = None,
    profile: Any | None = None,
) -> RoutingPolicy:
    """Kolejność: `--routing-file` → `<ws>/.agent/routing.json` → profil → domyślny.

    Brak pliku = dzisiejsze zachowanie (nie błąd). Zepsuty plik = błąd.
    """
    candidates: list[tuple[Path, str]] = []
    if explicit is not None:
        candidates.append((Path(explicit), "plik {}".format(explicit)))
    else:
        candidates.append((Path(workspace) / ROUTING_FILE, ".agent/routing.json"))
    for path, label in candidates:
        if not path.exists():
            continue
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RoutingError("nie mozna odczytac {}: {}".format(label, exc)) from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RoutingError("zly JSON w {}: {}".format(label, exc.msg)) from exc
        return policy_from_dict(data, label)
    routing = getattr(profile, "routing", None) if profile is not None else None
    if isinstance(routing, dict) and routing:
        return policy_from_dict(routing, "profil {}".format(getattr(profile, "name", "?")))
    return RoutingPolicy(source="default")


def classify_tools(tools: list[str], critical: bool = False) -> str:
    """Rodzaj zadania po narzędziach planu: tylko odczyt → `read`.

    `critical=True` (hill-climb, review-accept) wymusza `critical`.
    """
    if critical:
        return "critical"
    names = [str(tool) for tool in tools]
    if names and all(name in READ_TOOLS for name in names):
        return "read"
    return "write"


def classify_task_text(task: str, critical: bool = False) -> str:
    """Heurystyka dla ścieżki agentowej (bez planu): odczyt po czasowniku.

    Deterministyczna, bez modelu: zadanie zaczynające się od czasownika
    odczytu (`read`/`pokaz`/`lista`/`wypisz`/`sprawdz`) to `read`, reszta
    to `write`. Ścieżka planowa (`classify_tools`) zawsze wygrywa, gdy plan
    jest znany.
    """
    if critical:
        return "critical"
    first = (task or "").strip().split(None, 1)
    verb = first[0].lower().rstrip(":") if first else ""
    if verb in ("read", "czytaj", "pokaz", "pokaż", "lista", "wypisz", "sprawdz", "sprawdź", "list"):
        return "read"
    return "write"


@dataclass
class UsageLedger:
    """Licznik sesji: tokeny i szacunkowy koszt z `usage` providera."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    model: str = "mock"

    def add(self, usage: dict, model: str | None = None) -> None:
        """Sumuje `usage` jednej decyzji; nie-liczby ignorowane (nie crash)."""
        if not isinstance(usage, dict):
            return
        if model:
            self.model = model
        prompt = usage.get("prompt_tokens", 0)
        completion = usage.get("completion_tokens", 0)
        total = usage.get("total_tokens", 0)
        for value in (prompt, completion, total):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return
        self.prompt_tokens += int(prompt)
        self.completion_tokens += int(completion)
        if total:
            self.total_tokens += int(total)
        else:
            self.total_tokens += int(prompt) + int(completion)
        price = PRICE_PER_1K.get(self.model, 0.0)
        self.cost_usd = round(self.total_tokens / 1000.0 * price, 6)

    def over_budget(self, budget_tokens: int | None) -> bool:
        return budget_tokens is not None and self.total_tokens > budget_tokens

    def as_dict(self, budget_tokens: int | None = None) -> dict:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "model": self.model,
            "budget_tokens": budget_tokens,
            "over_budget": self.over_budget(budget_tokens),
        }


class FallbackChat:
    """RAZ retry na tańszym providerze, potem FAILED z powodem (bez pętli).

    `primary` to provider trasy, `fallback` — tańszy (zwykle mock, zawsze
    dostępny offline). Każdy błąd `ProviderError` (timeout / 5xx / auth /
    zły JSON) próbuje fallback DOKŁADNIE raz; drugi błąd kończy się
    wyjątkiem z powodem obu prób. Brak fallbacku = czysty primary.
    """

    def __init__(self, primary, fallback=None, *, on_retry=None) -> None:
        self.primary = primary
        self.fallback = fallback
        self.on_retry = on_retry
        self.retries = 0
        self.used_fallback = False
        self.profile = getattr(primary, "profile", None)
        self.config = getattr(primary, "config", None)

    @property
    def has_fallback(self) -> bool:
        return self.fallback is not None

    def chat(self, messages: list[dict], tools):
        try:
            return self.primary.chat(messages, tools)
        except provider_mod.ProviderError as first:
            if self.fallback is None:
                raise
            self.retries += 1
            self.used_fallback = True
            if self.on_retry is not None:
                try:
                    self.on_retry(first)
                except Exception:
                    pass
            try:
                return self.fallback.chat(messages, tools)
            except provider_mod.ProviderError as second:
                raise provider_mod.ProviderError(
                    "primary: {}; fallback: {}".format(first, second)
                ) from second


def wrap_with_fallback(primary, fallback, *, on_retry=None):
    """`FallbackChat`, gdy fallback istnieje; inaczej goły primary."""
    if fallback is None:
        return primary
    return FallbackChat(primary, fallback, on_retry=on_retry)


class MockFallback:
    """Zapasowy provider offline: zawsze dostępny, zero sieci i klucza.

    Używany jako `fallback` w `FallbackChat`, gdy trasa nie ma tańszego
    modelu — zamyka turę jako finish bez efektu, zamiast wieszać zadanie.
    """

    profile = None
    config = None

    def __init__(self, model: str = "mock") -> None:
        self.model = model
        self.calls = 0

    def chat(self, messages: list[dict], tools):
        self.calls += 1
        return provider_mod.Decision(
            finish=True,
            content="fallback mock: zamkniete bez modelu",
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        )


def build_provider(rule: dict | None, env: dict | None = None):
    """Provider z reguły trasy: `mock` → offline stub, `openai` → HTTP."""
    rule = rule or {}
    if rule.get("provider", "mock") == "mock":
        return MockFallback(model=str(rule.get("model") or "mock"))
    cfg = provider_mod.ProviderConfig.from_env(env)
    if rule.get("model"):
        cfg = replace(cfg, model=str(rule["model"]))
    return provider_mod.ChatProvider(cfg)


def resolve_for_task(policy: "RoutingPolicy", task: str, plan, critical: bool = False) -> Route:
    """Jedno miejsce wyboru trasy: plan (gdy znany) > heurystyka tekstu."""
    if plan is not None:
        kind = classify_tools([action.tool for action in plan], critical=critical)
    else:
        kind = classify_task_text(task, critical=critical)
    return policy.route_for(kind)
