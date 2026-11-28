"""Klient MCP po stdio (JSON-RPC 2.0) do trust core.

Trust core to osobny proces: `ardntai mcp --workspace FOLDER --stateless`
(Rust). Ten moduł zna tylko kontrakt: `initialize` (handshake wersji),
`tools/list` (schematy), `tools/call` (koperta task_id/session_id/step_id),
`shutdown`.

`--stateless` jest domyślnie włączony (T3b): perimetr nie czyta i nie pisze
`steps`, więc host jest jedynym writerem i woła go z tym samym `session_id`,
pod którym sam zapisuje. Jeden krok = jeden wiersz `steps`, zero sesji
`task='mcp'`.

Zasady, które ten klient trzyma:

- Każde wywołanie niesie `task_id`, `session_id`, `step_id` — bez tego
  perimetr odrzuca wywołanie.
- Argumenty są walidowane **przed** wysłaniem, schematem z `tools/list`.
  Niezgodność to `SCHEMA_ERROR` po stronie hosta, więc efekt nie powstaje.
- Błąd transportu (timeout, zerwane stdio, JSON-RPC `error`) wraca jako
  `ToolResult` z kodem z `docs/contracts/mcp.md`, nie jako wyjątek, który
  zabiłby pętlę.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
CALL_TIMEOUT = 30.0
DEFAULT_BIN = Path("app") / "target" / "debug" / "ardntai"

#: Kody z `docs/contracts/mcp.md`.
CODES = {"DENIED", "NOT_FOUND", "IO_ERROR", "TIMEOUT", "SCHEMA_ERROR"}


@dataclass
class ToolResult:
    """Wynik narzędzia — ten sam kształt, co `ToolResult` w Rust."""

    ok: bool
    code: str | None = None
    output: dict = field(default_factory=dict)
    bytes: int = 0
    #: Prawda, gdy wynik powstał z awarii transportu (timeout, zerwane stdio,
    #: błąd JSON-RPC), a nie z odpowiedzi narzędzia. Wtedy host nie wie, czy
    #: efekt zaszedł — dla efektów innych niż `read` to `unknown`.
    transport: bool = False

    def summary(self, limit: int | None = None) -> str:
        if self.ok:
            text = json.dumps(self.output, ensure_ascii=False, sort_keys=False)
        else:
            message = self.output.get("message", "") if isinstance(self.output, dict) else ""
            text = "{}: {}".format(self.code or "ERROR", message)
        if limit is not None and len(text) > limit:
            return text[:limit] + "…"
        return text

    @classmethod
    def error(
        cls, code: str, message: str, *, transport: bool = False
    ) -> "ToolResult":
        return cls(
            ok=False,
            code=code,
            output={"error": code, "message": message},
            bytes=0,
            transport=transport,
        )


class McpError(Exception):
    """Błąd warstwy transportu; `code` trafia do raportu i do `ToolResult`."""

    code_name = "IO_ERROR"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.code_name

    def into_tool_result(self) -> ToolResult:
        # Awaria transportu: narzędzie mogło zdążyć wykonać efekt.
        return ToolResult.error(self.code, self.message, transport=True)


class McpTimeout(McpError):
    code_name = "TIMEOUT"


class McpTransport(McpError):
    code_name = "IO_ERROR"


class McpRpc(McpError):
    def __init__(self, rpc_code: int, message: str) -> None:
        super().__init__("blad JSON-RPC {}: {}".format(rpc_code, message), str(rpc_code))
        self.rpc_code = rpc_code


# ---------------------------------------------------------------------------
# Walidacja argumentów schematem z tools/list
# ---------------------------------------------------------------------------


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return True  # nieznany typ schematu: nie blokuj, perimetr waliduje dalej


def validate_arguments(schema: dict | None, args: Any) -> list[str]:
    """Minimalny walidator JSON Schema używany przez `tools/list`.

    Obsługuje `type`, `properties`, `required`, `additionalProperties: false`,
    `maxLength`, `enum`, `minimum`/`maximum`. Nic więcej nie jest potrzebne,
    żeby złapać niezgodność wcześniej niż perimetr.

    Zwraca listę błędów (pusta = zgodne).
    """
    errors: list[str] = []
    if not isinstance(schema, dict) or not schema:
        return ["brak schematu narzedzia w tools/list"]
    if not isinstance(args, dict):
        return ["argumenty musza byc obiektem JSON"]

    required = schema.get("required") or []
    for key in required:
        if key not in args:
            errors.append("brak wymaganego pola '{}'".format(key))

    properties = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in properties:
                errors.append("pole '{}' nie jest dozwolone przez schemat".format(key))

    for key, value in args.items():
        spec = properties.get(key)
        if not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        if expected and not _type_ok(value, expected):
            errors.append(
                "pole '{}' ma typ {}, oczekiwano {}".format(
                    key, type(value).__name__, expected
                )
            )
            continue
        if "maxLength" in spec and isinstance(value, str) and len(value) > spec["maxLength"]:
            errors.append(
                "pole '{}' dluzsze niz {} znakow".format(key, spec["maxLength"])
            )
        if "enum" in spec and value not in spec["enum"]:
            errors.append("pole '{}' poza enum".format(key))
        if "minimum" in spec and isinstance(value, (int, float)) and value < spec["minimum"]:
            errors.append("pole '{}' mniejsze niz {}".format(key, spec["minimum"]))
        if "maximum" in spec and isinstance(value, (int, float)) and value > spec["maximum"]:
            errors.append("pole '{}' wieksze niz {}".format(key, spec["maximum"]))
    return errors


def contract_compatible(reported: str, expected: str = "0.3") -> bool:
    """Zgodność kontraktu po major version.

    Negocjacja `initialize` akceptuje starszy minor (0.2), żeby dało się
    rozpoznać stary perimetr i powiedzieć to wprost. To NIE znaczy, że host
    z nim pracuje: host wymaga perimetru 0.3+ (T3), bo spawnuje go z
    `--stateless`; starsza binarka odrzuca flagę i start kończy się
    `McpTransport` z wymogiem wersji. Różny major to jawne zerwanie.
    """

    def major(version: str) -> str:
        return version.split(".", 1)[0]

    if not reported:
        return False
    return major(reported) == major(expected)


# ---------------------------------------------------------------------------
# Klient
# ---------------------------------------------------------------------------


def resolve_binary(explicit: str | None = None, repo_root: Path | None = None) -> Path:
    """`--bin` → `ARNDTAI_BIN` → `app/target/debug/ardntai` w korzeniu repo."""
    tried: list[str] = []
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env = os.environ.get("ARNDTAI_BIN", "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    root = repo_root or Path(__file__).resolve().parents[2]
    candidates.append(root / DEFAULT_BIN)
    for candidate in candidates:
        tried.append(str(candidate))
        if candidate.is_file():
            return candidate
    raise McpTransport(
        "nie mozna znalezc binarki perimetru; sprawdzilem: {}. "
        "Zbuduj `cd app && cargo build` albo ustaw ARNDTAI_BIN.".format(", ".join(tried))
    )


SECRET_ENV = "ARNDTAI_API_KEY"


def child_env(environ: dict | None = None) -> dict:
    """Env procesu perimetru bez klucza providera (nigdy do dziecka)."""
    env = dict(os.environ if environ is None else environ)
    env.pop(SECRET_ENV, None)
    return env


class McpClient:
    """Jeden proces trust core, jedno stdio, sekwencyjne wywołania."""

    def __init__(
        self, binary: Path, workspace: Path, *, stateless: bool = True
    ) -> None:
        self.binary = Path(binary)
        self.workspace = Path(workspace)
        self.stateless = stateless
        self.contract_version: str | None = None
        self.server_info: dict = {}
        self._next_id = 0
        self._responses: "queue.Queue[str | None]" = queue.Queue()
        self._stderr: list[str] = []
        self._stdin = None
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._err_reader: threading.Thread | None = None

    # -- cykl życia --------------------------------------------------------

    @classmethod
    def spawn(
        cls,
        workspace: Path,
        binary: Path | None = None,
        *,
        expected_contract: str = "0.3",
        stateless: bool = True,
    ) -> "McpClient":
        client = cls(binary or resolve_binary(), workspace, stateless=stateless)
        client.start(expected_contract=expected_contract)
        return client

    def start(self, *, expected_contract: str = "0.3") -> None:
        argv = [str(self.binary), "mcp", "--workspace", str(self.workspace)]
        if self.stateless:
            argv.append("--stateless")
        try:
            self._proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
                env=child_env(),
            )
        except OSError as exc:
            raise McpTransport(
                "nie mozna uruchomic serwera MCP ({}): {}".format(self.binary, exc)
            ) from exc
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._stdin = self._proc.stdin
        self._reader = threading.Thread(target=self._pump_stdout, daemon=True)
        self._reader.start()
        self._err_reader = threading.Thread(target=self._pump_stderr, daemon=True)
        self._err_reader.start()

        try:
            info = self.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "clientInfo": {"name": "ardntai-py", "version": "0.1.0"},
                },
            )
        except McpError as exc:
            tail = "; ".join(self.stderr_tail(3))
            self.close()
            raise McpTransport(
                "handshake MCP nieudany: {}. Host wymaga perimetru 0.3+ "
                "(T3, `--stateless`); starsza binarka odrzuca te flage{}.".format(
                    exc.message, ": " + tail if tail else ""
                )
            ) from exc
        reported = str(info.get("contractVersion", ""))
        if not contract_compatible(reported, expected_contract):
            self.close()
            raise McpTransport(
                "serwer MCP zglasza kontrakt '{}', host wymaga '{}' "
                "((T3, `--stateless`); zgodnosc po major)".format(
                    reported, expected_contract
                )
            )
        self.contract_version = reported
        self.server_info = info.get("serverInfo") or {}
        # Powiadomienie: serwer nie odpowiada, więc nie czekamy na odpowiedź.
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    def _pump_stdout(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            self._responses.put(line)
        self._responses.put(None)

    def _pump_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        for line in self._proc.stderr:
            self._stderr.append(line.rstrip("\n"))
            if len(self._stderr) > 200:
                del self._stderr[:100]

    def stderr_tail(self, lines: int = 5) -> list[str]:
        return self._stderr[-lines:]

    def shutdown(self) -> None:
        if self._stdin is None:
            return
        try:
            self.request("shutdown", {}, timeout=2.0)
        except McpError:
            pass
        self.close()

    def close(self) -> None:
        if self._stdin is not None:
            try:
                self._stdin.close()
            except OSError:
                pass
            self._stdin = None
        if self._proc is not None:
            try:
                self._proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=2.0)
            for stream in (self._proc.stdout, self._proc.stderr):
                try:
                    if stream is not None:
                        stream.close()
                except OSError:
                    pass
            self._proc = None

    def __enter__(self) -> "McpClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.shutdown()

    # -- transport ---------------------------------------------------------

    def _send(self, message: dict) -> None:
        if self._stdin is None:
            raise McpTransport("stdin serwera MCP zamkniety")
        try:
            self._stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self._stdin.flush()
        except (OSError, ValueError) as exc:
            raise McpTransport("zapis do serwera MCP: {}".format(exc)) from exc

    def request(self, method: str, params: dict, *, timeout: float = CALL_TIMEOUT) -> Any:
        self._next_id += 1
        request_id = self._next_id
        started = time.perf_counter()
        self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        while True:
            remaining = timeout - (time.perf_counter() - started)
            if remaining <= 0:
                raise McpTimeout(
                    "TIMEOUT: serwer MCP nie odpowiedzial w {} s".format(timeout)
                )
            try:
                line = self._responses.get(timeout=remaining)
            except queue.Empty:
                raise McpTimeout(
                    "TIMEOUT: serwer MCP nie odpowiedzial w {} s".format(timeout)
                ) from None
            if line is None:
                tail = "; ".join(self.stderr_tail(3))
                raise McpTransport(
                    "serwer MCP zamknal stdout{}".format(": " + tail if tail else "")
                )
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                raise McpTransport("niepoprawna odpowiedz MCP: {}".format(exc)) from exc
            # Powiadomienia serwera nie mają `id` — pomijamy.
            if message.get("id") != request_id:
                continue
            if "error" in message:
                error = message.get("error") or {}
                raise McpRpc(int(error.get("code", 0)), str(error.get("message", "")))
            return message.get("result")

    # -- API kontraktu -----------------------------------------------------

    def list_tools(self) -> dict[str, dict]:
        """`{name: {description, inputSchema, example}}` z `tools/list`."""
        result = self.request("tools/list", {}) or {}
        tools = result.get("tools") or []
        parsed: dict[str, dict] = {}
        for tool in tools:
            name = tool.get("name")
            if not isinstance(name, str) or not name:
                continue
            schema = tool.get("inputSchema")
            if not isinstance(schema, dict) or not schema:
                # Kontrakt wymaga schematu: narzędzie bez niego nie wchodzi
                # na allowlistę, bo nie da się walidować jego argumentów.
                continue
            parsed[name] = {
                "description": tool.get("description", ""),
                "inputSchema": schema,
                "example": tool.get("example"),
            }
        return parsed

    def call(
        self,
        name: str,
        args: dict,
        *,
        task_id: str,
        session_id: str,
        step_id: int,
        timeout: float = CALL_TIMEOUT,
    ) -> ToolResult:
        try:
            raw = self.request(
                "tools/call",
                {
                    "name": name,
                    "arguments": args,
                    "task_id": task_id,
                    "session_id": session_id,
                    "step_id": step_id,
                },
                timeout=timeout,
            )
        except McpError as exc:
            # Błąd transportu wraca jako wynik z kodem — pętla nie panikuje.
            return exc.into_tool_result()
        if not isinstance(raw, dict):
            return ToolResult.error("IO_ERROR", "odpowiedz tools/call nie jest obiektem")
        is_error = bool(raw.get("isError"))
        output = raw.get("structuredContent")
        if not isinstance(output, dict):
            output = {}
        code = output.get("error") if isinstance(output.get("error"), str) else None
        size = (
            output.get("size")
            or output.get("bytes_written")
            or output.get("bytes")
            or 0
        )
        return ToolResult(
            ok=not is_error,
            code=code,
            output=output,
            bytes=int(size) if isinstance(size, (int, float)) else 0,
        )


def main(argv: list[str] | None = None) -> int:
    """Diagnostyka: `python3 -m ardntai_py.mcp <workspace>` listuje narzędzia."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("uzycie: python3 -m ardntai_py.mcp <workspace>", file=sys.stderr)
        return 2
    with McpClient.spawn(Path(args[0])) as client:
        tools = client.list_tools()
        print("contract={} server={}".format(client.contract_version, client.server_info))
        for name, spec in tools.items():
            print("{} {}".format(name, json.dumps(spec["inputSchema"], ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
