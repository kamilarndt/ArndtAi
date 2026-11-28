"""Provider OpenAI-compatible: jedno `chat/completions` na decyzję modelu.

Tylko stdlib (`urllib.request`). Klucz jest czytany z `ARNDTAI_API_KEY` albo
z pliku auth OpenCode (`~/.local/share/opencode/auth.json`, wpis
`opencode-go`). Klucz **nigdy** nie trafia do argv, env dziecka (perimetr MCP),
logów ani transkryptu; `redact()` jest ostatnią linią obrony dla komunikatów
błędów.

Kontrakt decyzji:

- `tool_calls[0]` → `Decision(tool=<nazwa>, args=<dict>)`,
- brak `tool_calls`, a treść zawiera JSON `{"thought", "tool", "args"}` →
  ta sama decyzja (fallback dla providerów bez natywnych tool_calls),
- brak jednego i drugiego → `Decision(finish=True, content=<tekst>)`.

Błędy: 401/403 to `ProviderAuthError` (CLI: exit 2, zero efektu), timeout,
sieć, zły JSON i złe argumenty to `ProviderError` (pętla: `FAILED`, zero
efektu dla tej decyzji, bez retry efektu).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

DEFAULT_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
DEFAULT_MODEL = "deepseek-v4.1-flash"
DEFAULT_TIMEOUT = 120.0
DEFAULT_AUTH_FILE = Path("~/.local/share/opencode/auth.json")
AUTH_PROVIDER = "opencode-go"
ENV_KEY = "ARNDTAI_API_KEY"
ENV_AUTH_FILE = "ARNDTAI_AUTH_FILE"
ENV_BASE_URL = "ARNDTAI_BASE_URL"
ENV_MODEL = "ARNDTAI_MODEL"
USER_AGENT = "ardntai/1.0"

REDACTED = "[REDACTED]"
_BEARER = re.compile(r"(Bearer\s+)[^\s\"']+", re.IGNORECASE)


class ProviderError(Exception):
    """Błąd providera: sieć, timeout, HTTP ≠ 401/403, zły JSON odpowiedzi."""

    code_name = "FAILED"


class ProviderAuthError(ProviderError):
    """401/403 albo brak klucza — zero efektu, CLI kończy się kodem 2."""

    code_name = "AUTH"


class ProviderConfigError(ProviderAuthError):
    """Brak klucza albo zła konfiguracja; to błąd użycia, nie sieci."""

    code_name = "CONFIG"


# ---------------------------------------------------------------------------
# Klucz, konfiguracja, redakcja
# ---------------------------------------------------------------------------


def auth_file_path(explicit: str | Path | None = None) -> Path:
    raw = explicit if explicit is not None else os.environ.get(ENV_AUTH_FILE, "")
    value = str(raw).strip()
    return Path(value).expanduser() if value else DEFAULT_AUTH_FILE.expanduser()


def load_api_key(
    auth_file: str | Path | None = None, *, env: dict | None = None
) -> str:
    """`ARNDTAI_API_KEY` → `auth.json["opencode-go"]["key"]`.

    Pusty/whitespace klucz jest traktowany jak brak. Komunikat błędu podaje
    ścieżkę pliku i nazwę zmiennej, nigdy treść klucza.
    """
    environ = os.environ if env is None else env
    direct = str(environ.get(ENV_KEY, "")).strip()
    if direct:
        return direct

    path = auth_file_path(auth_file if auth_file is not None else environ.get(ENV_AUTH_FILE))
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ProviderConfigError(
            "brak klucza providera: ustaw {} albo plik auth {} (wpis '{}')".format(
                ENV_KEY, path, AUTH_PROVIDER
            )
        ) from exc
    except OSError as exc:
        raise ProviderConfigError(
            "nie mozna odczytac pliku auth {}: {}".format(path, exc.strerror or exc)
        ) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProviderConfigError(
            "plik auth {} nie jest JSON-em: {}".format(path, exc.msg)
        ) from exc
    entry = data.get(AUTH_PROVIDER) if isinstance(data, dict) else None
    key = entry.get("key") if isinstance(entry, dict) else None
    if not isinstance(key, str) or not key.strip():
        raise ProviderConfigError(
            "plik auth {} nie ma klucza '{}' w ['{}']['key']".format(
                path, AUTH_PROVIDER, AUTH_PROVIDER
            )
        )
    return key.strip()


def redact(text: str, key: str | None = None) -> str:
    """Usuwa klucz i nagłówki `Bearer …` z tekstu przeznaczonego do logu.

    `key=None` próbuje wziąć klucz z konfiguracji, ale błąd odczytu jest
    ignorowany — redakcja nie może wywrócić raportowania błędu.
    """
    if not isinstance(text, str):
        text = str(text)
    secret = key
    if secret is None:
        try:
            secret = load_api_key()
        except ProviderError:
            secret = None
    if secret:
        text = text.replace(secret, REDACTED)
    return _BEARER.sub(r"\1" + REDACTED, text)


@dataclass(frozen=True)
class ProviderConfig:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    timeout: float = DEFAULT_TIMEOUT

    @classmethod
    def from_env(cls, env: dict | None = None) -> "ProviderConfig":
        environ = os.environ if env is None else env
        base = str(environ.get(ENV_BASE_URL, "")).strip() or DEFAULT_BASE_URL
        model = str(environ.get(ENV_MODEL, "")).strip() or DEFAULT_MODEL
        key = load_api_key(env=environ)
        return cls(
            api_key=key,
            base_url=base.rstrip("/"),
            model=model,
            timeout=DEFAULT_TIMEOUT,
        )

    @property
    def chat_url(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"

    def __repr__(self) -> str:  # nie pozwól, żeby klucz wyciekł do logu
        return "ProviderConfig(base_url={!r}, model={!r}, timeout={!r})".format(
            self.base_url, self.model, self.timeout
        )


class ChatProvider:
    """Cienka wiązka `config` + `chat`, używana przez pętlę hosta."""

    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        self.profile = None
        # OpenCode Go wymaga stabilnego identyfikatora sesji HTTP
        # (`x-opencode-session`), inaczej zwraca 400 MissingSessionID.
        self.http_session = "ardntai-" + uuid.uuid4().hex

    def chat(self, messages: list[dict], tools: dict[str, dict] | list[dict]) -> Decision:
        return chat(
            messages, tools, config=self.config, http_session=self.http_session
        )


# ---------------------------------------------------------------------------
# Decyzja i format narzędzi
# ---------------------------------------------------------------------------


@dataclass
class Decision:
    tool: str | None = None
    args: dict = field(default_factory=dict)
    thought: str = ""
    content: str = ""
    tool_call_id: str | None = None
    usage: dict = field(default_factory=dict)
    finish: bool = False

    def as_dict(self) -> dict:
        return {
            "tool": self.tool,
            "args": self.args,
            "thought": self.thought,
            "tool_call_id": self.tool_call_id,
            "finish": self.finish,
            "usage": self.usage,
        }


def openai_tools(tools: dict[str, dict]) -> list[dict]:
    """`tools/list` (`{name: {description, inputSchema}}`) → format OpenAI."""
    converted: list[dict] = []
    for name, spec in tools.items():
        schema = spec.get("inputSchema") if isinstance(spec, dict) else None
        if not isinstance(schema, dict) or not schema:
            continue
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": str(spec.get("description") or name),
                    "parameters": schema,
                },
            }
        )
    return converted


# ---------------------------------------------------------------------------
# Parsowanie treści (fallback JSON)
# ---------------------------------------------------------------------------


def _json_objects(text: str) -> Iterable[dict]:
    """Kolejne obiekty JSON w treści, także w bloku ```json … ```."""
    candidates: list[str] = []
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        candidates.append(fence.group(1))
    candidates.append(text)
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        for start, char in enumerate(candidate):
            if char != "{":
                continue
            depth = 0
            in_string = False
            escaped = False
            for index in range(start, len(candidate)):
                current = candidate[index]
                if in_string:
                    if escaped:
                        escaped = False
                    elif current == "\\":
                        escaped = True
                    elif current == '"':
                        in_string = False
                    continue
                if current == '"':
                    in_string = True
                elif current == "{":
                    depth += 1
                elif current == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            parsed = json.loads(candidate[start : index + 1])
                        except json.JSONDecodeError:
                            break
                        if isinstance(parsed, dict):
                            yield parsed
                        break


def parse_text_decision(text: str) -> Decision | None:
    """Fallback: JSON `{"thought", "tool", "args"}` w treści odpowiedzi.

    Zwraca `None`, gdy tekst nie jest decyzją (zwykła odpowiedź modelu).
    Wyglądający na decyzję, ale zepsuty JSON to `ProviderError` (malformed).
    """
    if not isinstance(text, str):
        return None
    for payload in _json_objects(text):
        if "tool" not in payload:
            continue
        tool = payload.get("tool")
        if not isinstance(tool, str):
            raise ProviderError("fallback JSON: pole 'tool' musi byc stringiem")
        args = payload.get("args", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError as exc:
                raise ProviderError(
                    "fallback JSON: 'args' nie jest JSON-em: {}".format(exc.msg)
                ) from exc
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ProviderError("fallback JSON: pole 'args' musi byc obiektem")
        thought = payload.get("thought") or payload.get("reason") or ""
        if not isinstance(thought, str):
            thought = str(thought)
        if tool.strip().lower() in ("", "finish", "done", "stop", "end"):
            return Decision(
                finish=True, thought=thought, content=text, args={}
            )
        return Decision(tool=tool.strip(), args=args, thought=thought, content=text)

    stripped = text.lstrip()
    looks_like_decision = '"tool"' in text and (
        stripped.startswith("{") or stripped.startswith("```")
    )
    if looks_like_decision:
        raise ProviderError("fallback JSON jest niepoprawny (malformed)")
    return None


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _read_error(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", "replace")
    except OSError:
        body = ""
    body = " ".join(body.split())
    if len(body) > 300:
        body = body[:300] + "…"
    return body


def chat(
    messages: list[dict],
    tools: dict[str, dict] | list[dict],
    *,
    config: ProviderConfig | None = None,
    opener: Callable[..., Any] | None = None,
    http_session: str | None = None,
) -> Decision:
    """Jedno wywołanie `chat/completions` → `Decision`.

    `tools` może być słownikiem z `tools/list` albo gotową listą OpenAI.
    `opener` istnieje dla testów; domyślnie `urllib.request.urlopen`.
    `http_session` trafia do `x-opencode-session` (OpenCode Go wymaga go do
    routingu; inne serwery OpenAI-compatible ignorują ten nagłówek).
    """
    cfg = config or ProviderConfig.from_env()
    wire_tools = (
        openai_tools(tools) if isinstance(tools, dict) else list(tools or [])
    )
    payload: dict = {"model": cfg.model, "messages": messages}
    if wire_tools:
        payload["tools"] = wire_tools
        payload["tool_choice"] = "auto"

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(cfg.chat_url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", "Bearer " + cfg.api_key)
    request.add_header("Accept", "application/json")
    # Cloudflare na opencode.ai odrzuca domyślny UA Pythona (error 1010).
    request.add_header("User-Agent", USER_AGENT)
    request.add_header(
        "x-opencode-session", http_session or ("ardntai-" + uuid.uuid4().hex)
    )

    urlopen = opener or urllib.request.urlopen
    try:
        with urlopen(request, timeout=cfg.timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = redact(_read_error(exc), cfg.api_key)
        exc.close()
        if exc.code in (401, 403):
            raise ProviderAuthError(
                "provider odrzucil klucz (HTTP {}); sprawdz {} albo plik auth "
                "({})".format(exc.code, ENV_KEY, auth_file_path())
            ) from exc
        raise ProviderError(
            "provider zwrocil HTTP {}{}".format(
                exc.code, ": " + detail if detail else ""
            )
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderError(
            "blad sieci providera ({}): {}".format(cfg.base_url, redact(str(reason), cfg.api_key))
        ) from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError("odpowiedz providera nie jest JSON-em: {}".format(exc)) from exc
    if not isinstance(data, dict):
        raise ProviderError("odpowiedz providera nie jest obiektem JSON")

    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderError("odpowiedz providera bez 'choices'")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise ProviderError("odpowiedz providera bez 'choices[0].message'")

    content = message.get("content") or ""
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    reasoning = message.get("reasoning_content") or ""
    if not isinstance(reasoning, str):
        reasoning = str(reasoning)
    finish_reason = (
        choices[0].get("finish_reason") if isinstance(choices[0], dict) else None
    )
    if finish_reason == "length":
        raise ProviderError("provider ucielo odpowiedz (finish_reason=length)")

    tool_calls = message.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        call = tool_calls[0]
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            raise ProviderError("tool_calls[0] bez 'function'")
        name = function.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ProviderError("tool_calls[0].function.name pusty")
        raw_args = function.get("arguments", {})
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError as exc:
                raise ProviderError(
                    "tool_calls[0].function.arguments nie jest JSON-em: {}".format(exc.msg)
                ) from exc
        else:
            args = raw_args
        if not isinstance(args, dict):
            raise ProviderError("tool_calls[0].function.arguments musi byc obiektem")
        return Decision(
            tool=name.strip(),
            args=args,
            thought=content or reasoning,
            content=content,
            tool_call_id=call.get("id") if isinstance(call.get("id"), str) else None,
            usage=usage,
        )

    decision = parse_text_decision(content or (reasoning if not content.strip() else ""))
    if decision is not None:
        decision.usage = usage
        if decision.tool_call_id is None:
            decision.tool_call_id = None
        return decision
    return Decision(finish=True, content=content, usage=usage)


def __getattr__(name: str):  # pragma: no cover - tylko czytelny alias w testach
    if name == "DEFAULT_AUTH_PATH":
        return DEFAULT_AUTH_FILE
    raise AttributeError(name)
