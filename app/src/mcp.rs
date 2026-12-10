//! Perimeter MCP po stdio (JSON-RPC 2.0). Kontrakt: docs/contracts/mcp.md v0.6.
//!
//! Serwer: `ardntai mcp --workspace FOLDER` — życie: initialize (handshake
//! wersji kontraktu) -> tools/list -> tools/call -> shutdown.
//! Klient: uruchamia własny binarny plik jako osobny proces, więc narzędzia
//! nie dzielą pamięci z pętlą agenta.

use crate::tools;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::{self, Receiver};
use std::time::Duration;

pub const PROTOCOL_VERSION: &str = "2024-11-05";
const CALL_TIMEOUT: Duration = Duration::from_secs(30);

// ---------------------------------------------------------------------------
// Serwer
// ---------------------------------------------------------------------------

/// Argumenty `ardntai mcp`. `--stateless` (T3, #5) wylacza wlasny zapis
/// perimetru do `.agent/state.db`: narzedzia i walidacja dzialaja, ale
/// `sessions`/`steps` zostaja puste. Dzieki temu host Pythona jest jedynym
/// writerem stanu (ADR-006). Domyslnie off — stary rdzen bez zmian.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ServeOptions {
    pub workspace: PathBuf,
    pub stateless: bool,
}

pub fn parse_serve_args(args: &[String]) -> Result<ServeOptions, String> {
    let mut workspace = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let mut stateless = false;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "-w" | "--workspace" => match args.get(i + 1) {
                Some(v) => {
                    workspace = PathBuf::from(v);
                    i += 2;
                }
                None => return Err("--workspace wymaga sciezki".to_string()),
            },
            "--stateless" => {
                stateless = true;
                i += 1;
            }
            other => return Err(format!("nieznany argument mcp: {}", other)),
        }
    }
    Ok(ServeOptions {
        workspace,
        stateless,
    })
}

pub fn serve(workspace: PathBuf, stateless: bool) -> i32 {
    let stdin = std::io::stdin();
    let mut stdout = std::io::stdout();

    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(_) => break,
        };
        if line.trim().is_empty() {
            continue;
        }

        let request: Value = match serde_json::from_str(&line) {
            Ok(v) => v,
            Err(e) => {
                let _ = writeln!(
                    stdout,
                    "{}",
                    json!({
                        "jsonrpc": "2.0",
                        "id": Value::Null,
                        "error": { "code": -32700, "message": format!("niepoprawny JSON: {}", e) }
                    })
                );
                let _ = stdout.flush();
                continue;
            }
        };

        let id = request.get("id").cloned();
        let method = request
            .get("method")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string();
        let params = request.get("params").cloned().unwrap_or_else(|| json!({}));

        let (result, error, stop) = handle(&method, &params, &workspace, stateless);

        let message = match (id, error) {
            (Some(id), Some((code, text))) => json!({
                "jsonrpc": "2.0",
                "id": id,
                "error": { "code": code, "message": text }
            }),
            (Some(id), None) => json!({ "jsonrpc": "2.0", "id": id, "result": result }),
            (None, _) => continue, // powiadomienie — bez odpowiedzi
        };

        if writeln!(stdout, "{}", message).is_err() {
            break;
        }
        let _ = stdout.flush();
        if stop {
            break;
        }
    }
    0
}

fn handle(
    method: &str,
    params: &Value,
    workspace: &Path,
    stateless: bool,
) -> (Value, Option<(i64, String)>, bool) {
    match method {
        "initialize" => {
            let requested = params
                .get("protocolVersion")
                .and_then(|v| v.as_str())
                .unwrap_or(PROTOCOL_VERSION);
            (
                json!({
                    "protocolVersion": requested,
                    "contractVersion": tools::CONTRACT_VERSION,
                    "capabilities": { "tools": { "listChanged": false } },
                    "serverInfo": { "name": "ardntai", "version": env!("CARGO_PKG_VERSION") }
                }),
                None,
                false,
            )
        }
        "notifications/initialized" => (Value::Null, None, false),
        "ping" => (json!({}), None, false),
        "tools/list" => (json!({ "tools": tools::list_tools() }), None, false),
        "tools/call" => (call_tool(params, workspace, stateless), None, false),
        "shutdown" => (Value::Null, None, true),
        other => (
            Value::Null,
            Some((-32601, format!("nieznana metoda: {}", other))),
            false,
        ),
    }
}

/// Odtworzenie wyniku z zapisanego kroku (`steps.result_json`).
fn tool_result_from_json(stored: &Value) -> tools::ToolResult {
    let ok = stored.get("ok").and_then(|v| v.as_bool()).unwrap_or(true);
    let code = stored
        .get("code")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let bytes = stored.get("bytes").and_then(|v| v.as_u64()).unwrap_or(0) as usize;
    let output = stored.get("output").cloned().unwrap_or_else(|| json!({}));
    tools::ToolResult {
        ok,
        code,
        output,
        bytes,
    }
}

fn call_tool(params: &Value, workspace: &Path, stateless: bool) -> Value {
    let name = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
    let args = params
        .get("arguments")
        .cloned()
        .unwrap_or_else(|| json!({}));
    let task_id = params.get("task_id").and_then(|v| v.as_str()).unwrap_or("");
    let session_id = params
        .get("session_id")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let step_id = params.get("step_id").and_then(|v| v.as_u64());

    let result = if name.is_empty() {
        tools::ToolResult::error("SCHEMA_ERROR", "brak nazwy narzedzia")
    } else if task_id.is_empty() || session_id.is_empty() || step_id.is_none() {
        tools::ToolResult::error(
            "SCHEMA_ERROR",
            "wywolanie musi zawierac task_id, session_id i step_id",
        )
    } else if stateless {
        // T3 (#5): koperta i schemat sa nadal walidowane (schemat w
        // `tools::call`), ale perimetr nie czyta i nie pisze `store`.
        // Deduplikacja `step_id` nalezy do jedynego writera — hosta.
        tools::call(name, &args, workspace)
    } else {
        stateful_call(name, &args, workspace, session_id, step_id.unwrap_or(0))
    };

    let text = result.output.to_string();
    json!({
        "content": [{ "type": "text", "text": text }],
        "isError": !result.ok,
        "structuredContent": result.output
    })
}

/// Sciezka z wlasnym stanem perimetru (stary rdzen): bramka `proposed`/`done`
/// w `.agent/state.db`, potem efekt i zapis wyniku.
///
/// T3 (#5): klasa efektu pochodzi z ZAPISANEGO wiersza (`row.tool`). Krok
/// `read`/`idempotent` przerwany przed wynikiem wolno wykonac ponownie;
/// `non_idempotent`/`irreversible` konczy sie wynikiem `UNKNOWN`, bez efektu.
fn stateful_call(
    name: &str,
    args: &Value,
    workspace: &Path,
    session_id: &str,
    step: u64,
) -> tools::ToolResult {
    // F3: retry po tym samym `step_id` nie moze wykonac efektu drugi raz
    // (poza klasami bezpiecznymi — patrz nizej).
    let store = crate::store::Store::for_workspace(workspace);
    let gate = store.init().and_then(|_| {
        store.create_session(session_id, "mcp")?;
        store.fetch_step(session_id, step)
    });
    let args_json = args.to_string();
    match gate {
        Ok(Some(row)) if row.status == "done" => {
            if row.tool != name || row.args_json != args_json {
                // Ten sam `step_id` z innymi argumentami to blad klienta:
                // wykonanie daloby drugi, nieidempotentny efekt.
                tools::ToolResult::error(
                    "DENIED",
                    format!(
                        "step_id {} jest juz uzyty z innymi argumentami (tool={})",
                        step, row.tool
                    ),
                )
            } else {
                let stored: Value = row
                    .result_json
                    .and_then(|raw| serde_json::from_str(&raw).ok())
                    .unwrap_or_else(|| json!({ "ok": true, "output": {}, "bytes": 0 }));
                tool_result_from_json(&stored)
            }
        }
        Ok(Some(row)) if row.status == "proposed" || row.status == "abandoned" => {
            let class = tools::effect_class(&row.tool);
            let same = row.tool == name && row.args_json == args_json;
            if class.retry_after_crash() {
                if !same {
                    tools::ToolResult::error(
                        "DENIED",
                        format!(
                            "step_id {} jest juz uzyty z innymi argumentami (tool={})",
                            step, row.tool
                        ),
                    )
                } else if row.status == "abandoned" {
                    match store.reopen(session_id, step) {
                        Ok(()) => run_and_persist(&store, name, args, workspace, session_id, step),
                        Err(e) => tools::ToolResult::error(
                            "IO_ERROR",
                            format!("nie mozna otworzyc kroku do powtorki: {}", e),
                        ),
                    }
                } else {
                    // `proposed`: wiersz juz istnieje, efekt wolno wykonac.
                    run_and_persist(&store, name, args, workspace, session_id, step)
                }
            } else {
                // At-most-once: efekt mogl zajsc, wiec `UNKNOWN`, nie `SKIPPED`
                // (SKIPPED sugerowaloby, ze nic sie nie stalo).
                let note = json!({
                    "reason": "crash_before_result",
                    "effect_class": class.as_str(),
                    "tool": row.tool,
                })
                .to_string();
                if row.status == "proposed" {
                    let _ = store.mark_unknown(session_id, step, &note);
                }
                tools::ToolResult::error(
                    "UNKNOWN",
                    format!(
                        "krok {} przerwany przed wynikiem ({}) — {}",
                        step,
                        class.as_str(),
                        tools::UNKNOWN_MESSAGE
                    ),
                )
            }
        }
        Ok(Some(row)) => tools::ToolResult::error(
            "DENIED",
            format!(
                "krok {} ma nieobslugiwany status '{}' — nie powtarzam",
                step, row.status
            ),
        ),
        Err(e) => tools::ToolResult::error(
            "IO_ERROR",
            format!("stan niedostepny, efekt nie wykonany: {}", e),
        ),
        _ => {
            // T0: bez wiersza `proposed` nie ma dowodu, ze efekt wolno
            // wykonac — blad zapisu zatrzymuje krok.
            if let Err(e) = store.proposed(session_id, step, name, &args_json) {
                tools::ToolResult::error(
                    "IO_ERROR",
                    format!("nie zapisano kroku proposed, efekt nie wykonany: {}", e),
                )
            } else {
                run_and_persist(&store, name, args, workspace, session_id, step)
            }
        }
    }
}

/// Efekt + zapis wyniku w tej samej bramce stanu (wiersz `proposed` istnieje).
fn run_and_persist(
    store: &crate::store::Store,
    name: &str,
    args: &Value,
    workspace: &Path,
    session_id: &str,
    step: u64,
) -> tools::ToolResult {
    let r = tools::call(name, args, workspace);
    let result_json = json!({
        "ok": r.ok,
        "code": r.code,
        "bytes": r.bytes,
        "output": r.output,
    })
    .to_string();
    let persisted = if name == "notify.send" && r.ok {
        store.complete_with_outbox(session_id, step, &result_json, &args.to_string())
    } else {
        store.complete(session_id, step, &result_json)
    };
    match persisted {
        Ok(()) => r,
        Err(e) => tools::ToolResult::error(
            "IO_ERROR",
            format!("efekt wykonany, ale wynik niezapisany (unknown): {}", e),
        ),
    }
}

// ---------------------------------------------------------------------------
// Klient
// ---------------------------------------------------------------------------

/// Narzedzie z `tools/list` w formie, ktorej klient uzywa do walidacji.
///
/// `schema` to `inputSchema` wystawiony przez serwer — jedyne zrodlo prawdy
/// o argumentach. Klient nie zna schematow z kompilacji, bo narzedzia moga
/// pochodzic z innego procesu (a docelowo z innego runtime'u).
#[derive(Debug, Clone, PartialEq)]
pub struct ToolSpec {
    pub name: String,
    pub schema: Value,
}

/// Buduje liste specyfikacji z odpowiedzi `tools/list`.
///
/// Brak `inputSchema` przy narzedziu to niepelna lista, nie cicha luka:
/// bez schematu klient nie moze odroznic poprawnego wywolania od rozjazdu,
/// wiec perimetr nie startuje (blad jest jawny w `spawn`). Pusty schemat
/// (`{}`, `{"type":"integer"}`) takze jest bledem — `validate` przepuscilby
/// wtedy dowolne argumenty, czyli wylaczyl walidacje po cichu.
fn parse_tool_specs(result: &Value) -> Result<Vec<ToolSpec>, McpError> {
    let tools = result
        .get("tools")
        .and_then(|v| v.as_array())
        .ok_or_else(|| McpError::InvalidJson("tools/list bez tablicy 'tools'".to_string()))?;
    let specs = tools
        .iter()
        .map(|tool| {
            let name = tool
                .get("name")
                .and_then(|v| v.as_str())
                .ok_or_else(|| McpError::Schema("narzedzie z tools/list bez 'name'".to_string()))?;
            let schema = tool
                .get("inputSchema")
                .filter(|v| v.is_object())
                .cloned()
                .ok_or_else(|| {
                    McpError::Schema(format!(
                        "narzedzie '{}' z tools/list nie ma obiektowego inputSchema",
                        name
                    ))
                })?;
            let usable = schema.get("type").and_then(Value::as_str) == Some("object")
                || schema
                    .get("properties")
                    .and_then(Value::as_object)
                    .is_some_and(|props| !props.is_empty());
            if !usable {
                return Err(McpError::Schema(format!(
                    "narzedzie '{}' ma pusty inputSchema — walidacja bylaby wylaczona",
                    name
                )));
            }
            Ok(ToolSpec {
                name: name.to_string(),
                schema,
            })
        })
        .collect::<Result<Vec<_>, McpError>>()?;
    if specs.is_empty() {
        return Err(McpError::Schema(
            "tools/list nie zawiera zadnego narzedzia".to_string(),
        ));
    }
    Ok(specs)
}

/// Negocjacja kontraktu MCP: ten sam major i minor serwera nie nowszy niz
/// klienta. Serwer `0.1` wspolpracuje z klientem `0.2` (klient zna wszystkie
/// narzedzia starszej wersji), ale `1.0` albo `0.4` to inny kontrakt.
fn contract_compatible(server: &str, client: &str) -> bool {
    match (parse_version(server), parse_version(client)) {
        (Some((server_major, server_minor)), Some((client_major, client_minor))) => {
            server_major == client_major && server_minor <= client_minor
        }
        _ => false,
    }
}

fn parse_version(version: &str) -> Option<(u32, u32)> {
    let mut parts = version.trim().split('.');
    let major = parts.next()?.parse().ok()?;
    let minor = parts.next()?.parse().ok()?;
    Some((major, minor))
}

/// Blad warstwy transportu MCP. Kazdy wariant ma kod, ktory trafia do
/// `ToolResult::error` — blad serwera nie moze zamykac petli panika.
#[derive(Debug, Clone)]
pub enum McpError {
    /// Brak odpowiedzi w oknie `CALL_TIMEOUT`.
    Timeout(Duration),
    /// Linia odpowiedzi nie jest poprawnym JSON-em.
    InvalidJson(String),
    /// Poprawna koperta JSON-RPC z polem `error`.
    Rpc { code: i64, message: String },
    /// Rozjazd kontraktu narzedzi: nieznane narzedzie albo argumenty
    /// niezgodne z `inputSchema` z `tools/list`. Wywolanie nie zostalo wyslane.
    Schema(String),
    /// Awaria zapisu/czytania po naszej stronie (stdin zamkniety itp.).
    Transport(String),
}

impl McpError {
    /// Kod kontraktu (`docs/contracts/mcp.md`); kod JSON-RPC jest zachowany.
    pub fn code(&self) -> String {
        match self {
            McpError::Timeout(_) => "TIMEOUT".to_string(),
            McpError::InvalidJson(_) | McpError::Transport(_) => "IO_ERROR".to_string(),
            McpError::Rpc { code, .. } => code.to_string(),
            McpError::Schema(_) => "SCHEMA_ERROR".to_string(),
        }
    }

    /// Komunikat bez kodu — kod jest osobno w [`McpError::code`], inaczej
    /// `ToolResult::summary` doklejalby go drugi raz („SCHEMA_ERROR: SCHEMA_ERROR: …”).
    pub fn message(&self) -> String {
        match self {
            McpError::Timeout(d) => {
                format!("serwer MCP nie odpowiedzial w {} s", d.as_secs_f32())
            }
            McpError::InvalidJson(e) => format!("niepoprawna odpowiedz MCP: {}", e),
            McpError::Rpc { code, message } => format!("blad JSON-RPC {}: {}", code, message),
            McpError::Schema(e) => e.clone(),
            McpError::Transport(e) => e.clone(),
        }
    }

    /// Czy blad jest awaria transportu, a nie odpowiedzia narzedzia?
    ///
    /// T3 (#5): po takim bledzie nie wiadomo, czy serwer zdazyl wykonac efekt,
    /// wiec dla klasy innej niz `Read` wynik kroku to `unknown`, nie `failed`.
    pub fn is_transport_fault(&self) -> bool {
        matches!(
            self,
            McpError::Timeout(_)
                | McpError::InvalidJson(_)
                | McpError::Rpc { .. }
                | McpError::Transport(_)
        )
    }

    /// Jedyna droga wyjscia bledu na zewnatrz klienta.
    pub fn into_tool_result(self) -> tools::ToolResult {
        tools::ToolResult::error(&self.code(), self.message())
    }
}

impl std::fmt::Display for McpError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message())
    }
}

/// Odpowiedz serwera: JSON-RPC z polem `error` to blad, nie wynik.
fn parse_response(line: &str) -> Result<Value, McpError> {
    let response: Value =
        serde_json::from_str(line.trim()).map_err(|e| McpError::InvalidJson(e.to_string()))?;
    if let Some(err) = response.get("error") {
        let code = err.get("code").and_then(|v| v.as_i64()).unwrap_or(0);
        let message = err.get("message").and_then(|v| v.as_str()).unwrap_or("");
        return Err(McpError::Rpc {
            code,
            message: message.to_string(),
        });
    }
    Ok(response)
}

/// Czeka na odpowiedz nie dluzej niz `timeout`.
fn wait_response(rx: &Receiver<String>, timeout: Duration) -> Result<Value, McpError> {
    let line = rx
        .recv_timeout(timeout)
        .map_err(|_| McpError::Timeout(timeout))?;
    parse_response(&line)
}

pub struct McpClient {
    child: Child,
    stdin: Option<ChildStdin>,
    rx: Receiver<String>,
    next_id: u64,
    /// Mapa nazwa -> `inputSchema` pobrana przy handshake (T1, #3).
    tools: HashMap<String, Value>,
}

// ---------------------------------------------------------------------------
// Wlasna sciezka (runda 13)
// ---------------------------------------------------------------------------

/// Linux dopisuje `" (deleted)"` do sciezki z `/proc/self/exe`, gdy plik
/// binarki zostal podmieniony (albo usuniety) w trakcie dzialania procesu.
/// To nie jest prawdziwa sciezka — `Command::new` dostalby nieistniejacy plik.
pub fn strip_deleted_suffix(path: &str) -> &str {
    path.strip_suffix(" (deleted)").unwrap_or(path)
}

/// Wybiera sciezke do wlasnej binarki z podanych kandydatow.
///
/// Kolejnosc: `current_exe` (po odcieciu `" (deleted)"`) -> `ARNDTAI_SELF` ->
/// `ardntai` w katalogach z `PATH`. Pierwszy istniejący plik wygrywa. Blad
/// niesie liste sprawdzonych sciezek i zdanie wyjasnienia, bo bez tego komunikat
/// „No such file or directory" nic nie mowi.
pub fn resolve_from(
    exe: Option<&str>,
    self_env: Option<&str>,
    path_dirs: &[PathBuf],
) -> Result<PathBuf, String> {
    let mut tried: Vec<String> = Vec::new();
    let mut replaced = false;

    match exe {
        Some(raw) => {
            let stripped = strip_deleted_suffix(raw);
            replaced = stripped != raw;
            let candidate = PathBuf::from(stripped);
            tried.push(candidate.display().to_string());
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
        None => tried.push("current_exe: nieznana".to_string()),
    }

    match self_env.map(str::trim).filter(|v| !v.is_empty()) {
        Some(value) => {
            let candidate = PathBuf::from(value);
            tried.push(format!("{} (ARNDTAI_SELF)", candidate.display()));
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
        None => tried.push("ARNDTAI_SELF: nie ustawiona".to_string()),
    }

    for dir in path_dirs {
        let candidate = dir.join("ardntai");
        if candidate.is_file() {
            return Ok(candidate);
        }
    }
    tried.push("PATH: brak ardtai".to_string());

    let hint = if replaced {
        "; binarka zostala podmieniona w trakcie dzialania procesu"
    } else {
        ""
    };
    Err(format!(
        "nie mozna ustalic wlasnej sciezki{}; sprawdzilem: {}",
        hint,
        tried.join(", ")
    ))
}

/// Sciezka do siebie wzięta z prawdziwego srodowiska (patrz [`resolve_from`]).
pub fn resolve_self_exe() -> Result<PathBuf, String> {
    let exe = std::env::current_exe()
        .ok()
        .map(|p| p.to_string_lossy().to_string());
    let self_env = std::env::var("ARNDTAI_SELF").ok();
    let path_dirs: Vec<PathBuf> = std::env::var_os("PATH")
        .map(|value| std::env::split_paths(&value).collect())
        .unwrap_or_default();
    resolve_from(exe.as_deref(), self_env.as_deref(), &path_dirs)
}

impl McpClient {
    pub fn spawn(workspace: &Path) -> Result<McpClient, String> {
        let exe = resolve_self_exe()?;
        McpClient::spawn_at(&exe, workspace)
    }

    /// Start perimetru z jawnie wskazanej binarki (testy, embedding).
    ///
    /// Po handshake klient pobiera `tools/list` i trzyma schematy: brak listy
    /// albo niepelny schemat to blad startu, nie cicha luka w walidacji.
    pub fn spawn_at(exe: &Path, workspace: &Path) -> Result<McpClient, String> {
        let mut child = Command::new(exe)
            .arg("mcp")
            .arg("--workspace")
            .arg(workspace)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| {
                // `NotFound` po udanym `is_file()` znaczy, że plik znikł między
                // sprawdzeniem a `exec` — czyli podmiana binarki w trakcie pracy.
                let hint = if e.kind() == std::io::ErrorKind::NotFound {
                    "; binarka zostala podmieniona albo usunieta w trakcie dzialania procesu — ustaw ARNDTAI_SELF na nowa sciezke"
                } else {
                    ""
                };
                format!(
                    "nie mozna uruchomic serwera MCP ({}): {}{}",
                    exe.display(),
                    e,
                    hint
                )
            })?;

        let stdin = child.stdin.take().ok_or("serwer MCP nie ma stdin")?;
        let stdout: ChildStdout = child.stdout.take().ok_or("serwer MCP nie ma stdout")?;

        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines() {
                match line {
                    Ok(l) => {
                        if tx.send(l).is_err() {
                            break;
                        }
                    }
                    Err(_) => break,
                }
            }
        });

        let mut client = McpClient {
            child,
            stdin: Some(stdin),
            rx,
            next_id: 0,
            tools: HashMap::new(),
        };

        let info = client
            .request(
                "initialize",
                json!({
                    "protocolVersion": PROTOCOL_VERSION,
                    "clientInfo": { "name": "ardntai-agent", "version": env!("CARGO_PKG_VERSION") }
                }),
            )
            .map_err(|e| e.to_string())?;
        let version = info
            .get("contractVersion")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        if !contract_compatible(version, tools::CONTRACT_VERSION) {
            return Err(format!(
                "serwer MCP zglasza kontrakt '{}', klient obsluguje '{}' (ten sam major, minor serwera <= minor klienta)",
                version,
                tools::CONTRACT_VERSION
            ));
        }

        // T1 (#3): bez schematow nie ma czego walidowac — perimetr nie startuje.
        let specs = client
            .fetch_tools()
            .map_err(|e| format!("perimetr MCP bez listy narzedzi: {}", e.message()))?;
        client.tools = specs
            .into_iter()
            .map(|spec| (spec.name, spec.schema))
            .collect();
        Ok(client)
    }

    fn request(&mut self, method: &str, params: Value) -> Result<Value, McpError> {
        self.next_id += 1;
        let message = json!({
            "jsonrpc": "2.0",
            "id": self.next_id,
            "method": method,
            "params": params
        });
        {
            let stdin = self
                .stdin
                .as_mut()
                .ok_or_else(|| McpError::Transport("stdin serwera MCP zamkniety".to_string()))?;
            writeln!(stdin, "{}", message)
                .map_err(|e| McpError::Transport(format!("zapis do serwera MCP: {}", e)))?;
            stdin
                .flush()
                .map_err(|e| McpError::Transport(format!("flush do serwera MCP: {}", e)))?;
        }
        let response = wait_response(&self.rx, CALL_TIMEOUT)?;
        Ok(response.get("result").cloned().unwrap_or(Value::Null))
    }

    /// Pobiera `tools/list` i zwraca pelne specyfikacje (nazwa + schemat).
    ///
    /// Swiezy odczyt trafia tez do mapy walidacyjnej klienta, wiec `call`
    /// porownuje argumenty z tym, co serwer wlasnie zglosil.
    pub fn list_tools(&mut self) -> Result<Vec<ToolSpec>, String> {
        let specs = self.fetch_tools().map_err(|e| e.message())?;
        self.tools = specs
            .iter()
            .map(|spec| (spec.name.clone(), spec.schema.clone()))
            .collect();
        Ok(specs)
    }

    /// `tools/list` bez aktualizacji mapy — uzywane przy handshake.
    fn fetch_tools(&mut self) -> Result<Vec<ToolSpec>, McpError> {
        let result = self.request("tools/list", json!({}))?;
        parse_tool_specs(&result)
    }

    /// Wysyla `tools/call`. Argumenty sa najpierw sprawdzane z `inputSchema`
    /// z `tools/list`; rozjazd to `SCHEMA_ERROR` bez wyslania prosby.
    pub fn call(
        &mut self,
        name: &str,
        args: &Value,
        ctx: &tools::CallCtx,
    ) -> Result<tools::ToolResult, McpError> {
        let schema = match self.tools.get(name) {
            Some(schema) => schema.clone(),
            None => {
                return Err(McpError::Schema(format!(
                    "nieznane narzedzie '{}': nie ma go w tools/list",
                    name
                )))
            }
        };
        if let Err(why) = crate::schema::validate(&schema, args) {
            return Err(McpError::Schema(format!(
                "argumenty '{}' nie pasuja do inputSchema z tools/list: {}",
                name, why
            )));
        }

        let result = self.request(
            "tools/call",
            json!({
                "name": name,
                "arguments": args,
                "task_id": ctx.task_id,
                "session_id": ctx.session_id,
                "step_id": ctx.step_id
            }),
        )?;
        let is_error = result
            .get("isError")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let output = result
            .get("structuredContent")
            .cloned()
            .unwrap_or(Value::Null);
        let code = output
            .get("error")
            .and_then(|v| v.as_str())
            .map(|s| s.to_string());
        let bytes = bytes_from_output(&output);
        Ok(tools::ToolResult {
            ok: !is_error,
            code,
            output,
            bytes,
        })
    }

    pub fn shutdown(&mut self) {
        if self.stdin.is_none() {
            return;
        }
        let _ = self.request("shutdown", json!({}));
        self.stdin = None;
        let _ = self.child.wait();
    }
}

/// Rozmiar wyniku z `structuredContent`: `size` (fs.read), `bytes_written`
/// (fs.write/fs.append) albo `bytes` (skill.load). Runda 17: brak ostatniego
/// pola pokazywal `skill.load ok=true (0 bajtow)` mimo wczytanej tresci.
fn bytes_from_output(output: &Value) -> usize {
    output
        .get("size")
        .and_then(|v| v.as_u64())
        .or_else(|| output.get("bytes_written").and_then(|v| v.as_u64()))
        .or_else(|| output.get("bytes").and_then(|v| v.as_u64()))
        .unwrap_or(0) as usize
}

impl Drop for McpClient {
    fn drop(&mut self) {
        self.stdin = None;
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::path::PathBuf;

    fn temp_ws(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "arndtai-mcp-{}-{}-{}",
            tag,
            std::process::id(),
            now_stamp()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn now_stamp() -> u128 {
        use std::time::{SystemTime, UNIX_EPOCH};
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0)
    }

    fn params(content: &str) -> Value {
        json!({
            "name": "fs.write",
            "arguments": { "path": "x.txt", "content": content },
            "task_id": "t1",
            "session_id": "s1",
            "step_id": 1
        })
    }

    #[test]
    fn a_broken_state_database_blocks_the_effect_before_it_runs() {
        let ws = temp_ws("broken-store");
        // Katalog zamiast pliku bazy: `Store::init` nie moze otworzyc stanu.
        fs::create_dir_all(ws.join(".agent").join("state.db")).unwrap();

        let result = call_tool(&params("nie-powinno-powstac"), &ws, false);
        assert_eq!(result["isError"], json!(true), "{}", result);
        assert!(
            !ws.join("x.txt").exists(),
            "bez stanu nie wolno wykonac efektu"
        );
        assert!(
            result["structuredContent"]["message"]
                .as_str()
                .unwrap_or("")
                .contains("stan niedostepny"),
            "blad stanu musi byc widoczny dla modelu: {}",
            result
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn a_failed_complete_reports_unknown_and_idempotent_retry_is_safe() {
        let ws = temp_ws("complete-fail");
        // Unikalna sesja: `test_faults` sa globalne w procesie, a inne testy
        // uzywaja "s1" — wspolny klucz kradlby wymuszona awarie.
        let session = format!("s-complete-fail-{}", now_stamp());
        let mut call = params("efekt");
        call["session_id"] = json!(session);
        crate::store::test_faults::fail_next_complete_for(&session);

        let result = call_tool(&call, &ws, false);
        assert_eq!(result["isError"], json!(true), "{}", result);
        assert!(
            ws.join("x.txt").exists(),
            "efekt zaszedl przed bledem zapisu wyniku"
        );
        assert!(
            result["structuredContent"]["message"]
                .as_str()
                .unwrap_or("")
                .contains("unknown"),
            "model musi dostac 'unknown', nie 'nie udalo sie': {}",
            result
        );
        let store = crate::store::Store::for_workspace(&ws);
        let row = store.fetch_step(&session, 1).unwrap().unwrap();
        assert_eq!(row.status, "proposed", "wynik nie zostal zapisany");

        // T3: `fs.write` jest idempotentny (pelna tresc + rename), wiec retry
        // tego samego kroku wolno wykonac — plik ma te sama tresc, bez duplikatu.
        let retry = call_tool(&call, &ws, false);
        assert_eq!(retry["isError"], json!(false), "{}", retry);
        assert_eq!(
            fs::read_to_string(ws.join("x.txt")).unwrap(),
            "efekt",
            "idempotentna powtorka nie dubluje tresci"
        );
        let row = store.fetch_step(&session, 1).unwrap().unwrap();
        assert_eq!(row.status, "done");
        assert!(row.result_json.is_some());
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3: `fs.append` po crashu (wiersz `proposed`) to `UNKNOWN`, nie
    /// `SKIPPED` — efekt mogl zajsc, wiec nie ma wykonania ani drugiego wpisu.
    #[test]
    fn proposed_append_reports_unknown_and_does_not_run() {
        let ws = temp_ws("append-proposed");
        let store = crate::store::Store::for_workspace(&ws);
        store.init().unwrap();
        store.create_session("s-append", "mcp").unwrap();
        store
            .proposed(
                "s-append",
                1,
                "fs.append",
                &json!({"path":"out.txt","content":"alfa"}).to_string(),
            )
            .unwrap();

        let mut call = params("alfa");
        call["name"] = json!("fs.append");
        call["arguments"] = json!({"path":"out.txt","content":"alfa"});
        call["session_id"] = json!("s-append");
        let result = call_tool(&call, &ws, false);
        assert_eq!(result["isError"], json!(true), "{}", result);
        assert_eq!(
            result["structuredContent"]["error"],
            json!("UNKNOWN"),
            "to nie jest SKIPPED: {}",
            result
        );
        assert!(
            result["structuredContent"]["message"]
                .as_str()
                .unwrap_or("")
                .contains("nie powtarzaj"),
            "{}",
            result
        );
        assert!(
            !ws.join("out.txt").exists(),
            "nieidempotentny efekt nie moze sie wykonac po crashu"
        );
        let row = store.fetch_step("s-append", 1).unwrap().unwrap();
        assert_eq!(row.status, "unknown");
        assert!(row.result_json.unwrap().contains("non_idempotent"));
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3: `abandoned` + klasa `read` (stare wiersze) wraca do `proposed`
    /// przez `reopen` i wykonuje sie ponownie — odczyt nie ma efektu.
    #[test]
    fn abandoned_read_is_reopened_and_executed() {
        let ws = temp_ws("read-abandoned");
        fs::write(ws.join("a.txt"), "tresc").unwrap();
        let store = crate::store::Store::for_workspace(&ws);
        store.init().unwrap();
        store.create_session("s-read", "mcp").unwrap();
        store
            .proposed("s-read", 1, "fs.read", &json!({"path":"a.txt"}).to_string())
            .unwrap();
        store.mark_abandoned("s-read", 1, "{}").unwrap();

        let mut call = params("x");
        call["name"] = json!("fs.read");
        call["arguments"] = json!({"path":"a.txt"});
        call["session_id"] = json!("s-read");
        let result = call_tool(&call, &ws, false);
        assert_eq!(result["isError"], json!(false), "{}", result);
        assert_eq!(
            result["structuredContent"]["content"],
            json!("tresc"),
            "odczyt dziala po reopen"
        );
        let row = store.fetch_step("s-read", 1).unwrap().unwrap();
        assert_eq!(row.status, "done");
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn repeated_step_id_does_not_repeat_side_effect() {
        let ws = temp_ws("dedup");
        let first = call_tool(&params("pierwszy"), &ws, false);
        assert_eq!(first["isError"], json!(false), "{}", first);
        assert_eq!(fs::read_to_string(ws.join("x.txt")).unwrap(), "pierwszy");

        // Retry tego samego step_id: zwraca zapisany wynik, zero efektu.
        let retry = call_tool(&params("pierwszy"), &ws, false);
        assert_eq!(retry["isError"], json!(false), "{}", retry);
        assert_eq!(
            first["structuredContent"], retry["structuredContent"],
            "retry musi zwrocic zapisany wynik"
        );

        // Ten sam step_id z innymi argumentami: odmowa, nie drugi efekt.
        let reused = call_tool(&params("drugi"), &ws, false);
        assert_eq!(reused["isError"], json!(true), "{}", reused);
        assert!(reused["structuredContent"]["message"]
            .as_str()
            .unwrap()
            .contains("step_id"));
        assert_eq!(
            fs::read_to_string(ws.join("x.txt")).unwrap(),
            "pierwszy",
            "powtorka step_id nie moze nadpisac efektu"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    // F22: sciezki bledow klienta MCP. Kazda konczy sie `ToolResult::error`
    // z kodem, bez paniki — zaden blad serwera nie moze wysadzic petli.

    #[test]
    fn json_rpc_error_response_becomes_tool_error_with_code() {
        let line = r#"{"jsonrpc":"2.0","id":7,"error":{"code":-32603,"message":"boom"}}"#;
        let err = parse_response(line).expect_err("koperta z `error` musi byc bledem");
        assert_eq!(err.code(), "-32603");

        let result = err.into_tool_result();
        assert!(!result.ok);
        assert_eq!(result.code.as_deref(), Some("-32603"));
        assert_eq!(result.output["error"], json!("-32603"));
        assert!(
            result.output["message"].as_str().unwrap().contains("boom"),
            "{}",
            result.output
        );
        assert_eq!(result.bytes, 0);
    }

    #[test]
    fn response_that_is_not_json_is_an_error_not_a_panic() {
        let err = parse_response("<html>502 Bad Gateway</html>")
            .expect_err("nie-JSON musi byc bledem, nie panika");
        assert_eq!(err.code(), "IO_ERROR");

        let result = err.into_tool_result();
        assert!(!result.ok);
        assert_eq!(result.code.as_deref(), Some("IO_ERROR"));
        assert!(
            result.output["message"]
                .as_str()
                .unwrap()
                .contains("niepoprawna odpowiedz"),
            "{}",
            result.output
        );
    }

    // ── T1 (#3): klient konsumuje schematy z `tools/list` ───────────────────
    //
    // Walidacja musi wydarzyc sie po stronie klienta, przed wyslaniem
    // `tools/call`: rozjazd schematu to `SCHEMA_ERROR` bez efektu.

    /// Binarka `ardntai` z katalogu `target/debug` — testy jednostkowe dziela
    /// go z testami integracyjnymi. Sciezka `CARGO_BIN_EXE_*` bywa ustawiona
    /// roznie (lokalnie i w CI), wiec bierzemy pierwsza ISTNIEJACA kandydatke,
    /// a nie zgadujemy jednej.
    fn built_binary() -> PathBuf {
        let mut candidates: Vec<PathBuf> = Vec::new();
        if let Ok(p) = std::env::var("CARGO_BIN_EXE_ardntai") {
            candidates.push(PathBuf::from(p));
        }
        if let Ok(exe) = std::env::current_exe() {
            for up in 1..=3 {
                if let Some(dir) = exe.ancestors().nth(up) {
                    candidates.push(dir.join("ardntai"));
                }
            }
        }
        let manifest = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        candidates.push(manifest.join("target/debug/ardntai"));
        candidates.push(manifest.join("target/release/ardntai"));
        for candidate in &candidates {
            if candidate.is_file() {
                return candidate.clone();
            }
        }
        panic!(
            "brak binarki ardntai; sprawdzono: {:?} — uruchom `cargo build`",
            candidates
        );
    }

    fn spawn_client(ws: &Path) -> McpClient {
        McpClient::spawn_at(&built_binary(), ws).expect("klient MCP powinien wystartowac")
    }

    fn call_ctx(step_id: u64) -> tools::CallCtx {
        tools::CallCtx {
            task_id: "t1".to_string(),
            session_id: "t1".to_string(),
            step_id,
        }
    }

    /// `call` zwraca `Err` dla rozjazdu schematu; `ToolResult` nie ma `Debug`,
    /// wiec rozwijamy wynik recznie, zeby porazka mowila, co przyszlo.
    fn expect_call_error(result: Result<tools::ToolResult, McpError>) -> McpError {
        match result {
            Ok(r) => panic!("oczekiwano bledu, dostalem wynik: {}", r.output),
            Err(e) => e,
        }
    }

    #[test]
    fn initialize_reports_contract_version_0_6() {
        let (result, error, _) = handle(
            "initialize",
            &json!({ "protocolVersion": PROTOCOL_VERSION }),
            Path::new("."),
            false,
        );
        assert!(error.is_none(), "initialize nie moze zwracac bledu");
        assert_eq!(
            result["contractVersion"],
            json!("0.6"),
            "kontrakt dokumentu to 0.6; kod musi mowic to samo"
        );
    }

    #[test]
    fn client_lists_tools_with_their_schemas() {
        let ws = temp_ws("client-list");
        let mut client = spawn_client(&ws);

        let specs = client.list_tools().expect("tools/list musi sie udac");
        let write = specs
            .iter()
            .find(|s| s.name == "fs.write")
            .expect("tools/list musi zawierac fs.write");
        assert_eq!(
            write.schema["required"],
            json!(["path", "content"]),
            "klient musi dostac inputSchema, nie tylko nazwe: {:?}",
            write.schema
        );

        client.shutdown();
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn client_rejects_write_without_content_without_touching_the_server() {
        let ws = temp_ws("client-missing");
        let mut client = spawn_client(&ws);

        let err =
            expect_call_error(client.call("fs.write", &json!({ "path": "x.txt" }), &call_ctx(1)));
        assert_eq!(err.code(), "SCHEMA_ERROR");
        assert!(
            err.message().contains("content"),
            "komunikat musi wskazac pole: {}",
            err.message()
        );
        assert!(
            !ws.join("x.txt").exists(),
            "rozjazd schematu nie moze wykonac efektu"
        );
        assert!(
            !ws.join(".agent").exists(),
            "walidacja klienta musi byc przed tools/call (serwer tworzy stan)"
        );

        let result = err.into_tool_result();
        assert!(!result.ok);
        assert_eq!(result.code.as_deref(), Some("SCHEMA_ERROR"));
        assert_eq!(
            result.summary().matches("SCHEMA_ERROR").count(),
            1,
            "kod ma byc raz, w polu code: {}",
            result.summary()
        );

        client.shutdown();
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn client_rejects_unknown_tool_with_schema_error() {
        let ws = temp_ws("client-unknown");
        let mut client = spawn_client(&ws);

        let err =
            expect_call_error(client.call("fs.nope", &json!({ "path": "x.txt" }), &call_ctx(1)));
        assert_eq!(err.code(), "SCHEMA_ERROR");
        assert!(
            err.message().contains("fs.nope"),
            "komunikat musi nazwac narzedzie: {}",
            err.message()
        );
        assert!(
            !ws.join(".agent").exists(),
            "nieznane narzedzie nie moze dojsc do serwera"
        );

        client.shutdown();
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn client_still_executes_a_valid_write() {
        let ws = temp_ws("client-write");
        let mut client = spawn_client(&ws);

        let result = client
            .call(
                "fs.write",
                &json!({ "path": "x.txt", "content": "przez klienta" }),
                &call_ctx(1),
            )
            .expect("poprawne argumenty musza przejsc walidacje");
        assert!(result.ok, "{:?}", result.output);
        assert_eq!(
            fs::read_to_string(ws.join("x.txt")).unwrap(),
            "przez klienta"
        );

        client.shutdown();
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn tools_list_entry_without_schema_is_a_startup_error() {
        let err = parse_tool_specs(&json!({
            "tools": [{ "name": "fs.write", "description": "bez schematu" }]
        }))
        .expect_err("brak inputSchema to niepelna lista, nie cicha luka");
        assert!(
            err.message().contains("fs.write") && err.message().contains("inputSchema"),
            "{}",
            err.message()
        );
    }

    #[test]
    fn tools_list_entry_with_empty_schema_is_a_startup_error() {
        for schema in [
            json!({}),
            json!({ "type": "integer" }),
            json!({ "properties": {} }),
        ] {
            let err = parse_tool_specs(&json!({
                "tools": [{ "name": "fs.write", "inputSchema": schema }]
            }))
            .expect_err("pusty schemat wylaczylby walidacje po cichu");
            assert!(
                err.message().contains("fs.write") && err.message().contains("pusty inputSchema"),
                "{}",
                err.message()
            );
        }
        // Sam `type: object` (narzedzie bez argumentow) jest poprawnym schematem.
        let specs = parse_tool_specs(&json!({
            "tools": [{ "name": "ping", "inputSchema": { "type": "object" } }]
        }))
        .expect("schemat obiektowy bez properties jest poprawny");
        assert_eq!(specs.len(), 1);
    }

    #[test]
    fn tools_list_without_tools_is_a_startup_error() {
        let err = parse_tool_specs(&json!({ "tools": [] }))
            .expect_err("perimetr bez narzedzi nie ma czego walidowac");
        assert!(
            err.message().contains("zadnego narzedzia"),
            "{}",
            err.message()
        );
    }

    #[test]
    fn contract_version_negotiation_accepts_older_minor_only() {
        assert!(contract_compatible("0.2", "0.2"), "ta sama wersja");
        assert!(
            contract_compatible("0.1", "0.2"),
            "serwer 0.1 ma byc akceptowany przez klienta 0.2"
        );
        assert!(
            contract_compatible("0.2", "0.3"),
            "klient 0.3 akceptuje perimetr 0.2 (UNKNOWN/SKIPPED tylko jako nowszy kod)"
        );
        assert!(
            contract_compatible("0.3", "0.4"),
            "klient 0.4 akceptuje perimetr 0.3 (nowe narzedzie tylko po stronie klienta)"
        );
        assert!(
            contract_compatible("0.4", "0.5"),
            "klient 0.5 akceptuje perimetr 0.4 (ten sam major, minor serwera <= klienta)"
        );
        assert!(
            contract_compatible("0.5", "0.6"),
            "klient 0.6 akceptuje perimetr 0.5 z T25 (shell.exec bez zmian semantyki)"
        );
        assert!(
            !contract_compatible("0.6", "0.5"),
            "klient 0.5 nie zna web.fetch z 0.6"
        );
        assert!(
            !contract_compatible("1.0", "0.2"),
            "inny major to inny kontrakt"
        );
        assert!(
            !contract_compatible("0.3", "0.2"),
            "serwer nowszy od klienta moze znac narzedzia, ktorych nie znamy"
        );
        assert!(
            contract_compatible("0.2.1", "0.2"),
            "patch jest ignorowany przy negocjacji"
        );
        assert!(!contract_compatible("", "0.2"));
        assert!(!contract_compatible("x", "0.2"));
    }

    #[test]
    fn strip_deleted_suffix_drops_linux_marker_only() {
        assert_eq!(strip_deleted_suffix("/x/ardntai (deleted)"), "/x/ardntai");
        assert_eq!(strip_deleted_suffix("/x/ardntai"), "/x/ardntai");
        assert_eq!(
            strip_deleted_suffix("/x/ardntai (deleted) (deleted)"),
            "/x/ardntai (deleted)",
            "odcinamy jeden sufiks, nie wszystkie"
        );
        assert_eq!(
            strip_deleted_suffix("/x/my (deleted) app"),
            "/x/my (deleted) app"
        );
    }

    /// Scenariusz z rundy 13: plik podmieniony w trakcie pracy procesu, wiec
    /// `current_exe` daje sciezke z `" (deleted)"`, a plik pod nia nie istnieje.
    /// Fallback `ARNDTAI_SELF` musi wskazac nowa binarke.
    #[test]
    fn replaced_binary_falls_back_to_self_env() {
        let dir = temp_ws("selfenv");
        let fresh = dir.join("ardntai-new");
        fs::write(&fresh, b"binarka").unwrap();

        let deleted = format!("{} (deleted)", dir.join("ardntai").display());
        let picked = resolve_from(Some(&deleted), Some(&fresh.to_string_lossy()), &[])
            .expect("ARNDTAI_SELF ma uratowac proces po podmianie binarki");
        assert_eq!(picked, fresh);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_binary_falls_back_to_path() {
        let dir = temp_ws("selfpath");
        let bin_dir = dir.join("bin");
        fs::create_dir_all(&bin_dir).unwrap();
        let in_path = bin_dir.join("ardntai");
        fs::write(&in_path, b"binarka").unwrap();

        let deleted = format!("{} (deleted)", dir.join("ardntai").display());
        let picked = resolve_from(Some(&deleted), None, &[dir.join("pusty"), bin_dir.clone()])
            .expect("PATH ma byc ostatnim fallbackiem");
        assert_eq!(picked, in_path);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn all_fallbacks_missing_reports_paths_and_reason() {
        let dir = temp_ws("selfmiss");
        let deleted = format!("{} (deleted)", dir.join("ardntai").display());
        let err = resolve_from(Some(&deleted), None, &[dir.join("pusty")])
            .expect_err("bez zadnego kandydata musi byc blad");
        assert!(
            err.contains(&dir.join("ardntai").display().to_string()),
            "komunikat musi podac sciezke, ktorej probowano: {err}"
        );
        assert!(
            err.contains("podmieniona w trakcie dzialania procesu"),
            "komunikat musi wyjasnic przyczyne: {err}"
        );
        assert!(
            err.contains("ARNDTAI_SELF"),
            "musi wymienic fallbacki: {err}"
        );

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn existing_exe_wins_over_env() {
        let dir = temp_ws("selfwin");
        let real = dir.join("ardntai");
        fs::write(&real, b"binarka").unwrap();
        let other = dir.join("inna");
        fs::write(&other, b"binarka").unwrap();

        let picked = resolve_from(
            Some(&real.to_string_lossy()),
            Some(&other.to_string_lossy()),
            &[],
        )
        .expect("istniejacy current_exe ma wygrac");
        assert_eq!(picked, real);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn silent_server_is_a_timeout_error_not_a_panic() {
        // Kanal bez nadawcy danych: `wait_response` czeka do konca timeoutu.
        let (_tx, rx) = mpsc::channel::<String>();
        let started = std::time::Instant::now();
        let err = wait_response(&rx, Duration::from_millis(80))
            .expect_err("brak odpowiedzi musi byc timeoutem");
        assert!(
            started.elapsed() < Duration::from_secs(5),
            "timeout musi byc ograniczony parametrem, nie stalym 30 s"
        );
        assert_eq!(err.code(), "TIMEOUT");

        let result = err.into_tool_result();
        assert!(!result.ok);
        assert_eq!(result.code.as_deref(), Some("TIMEOUT"));
    }

    #[test]
    fn call_without_envelope_is_rejected() {
        let ws = temp_ws("envelope");
        let mut p = params("x");
        p.as_object_mut().unwrap().remove("step_id");
        let out = call_tool(&p, &ws, false);
        assert_eq!(out["isError"], json!(true));
        assert!(out["structuredContent"]["message"]
            .as_str()
            .unwrap()
            .contains("step_id"));
        let _ = fs::remove_dir_all(&ws);
    }

    /// Runda 17: `skill.load` raportuje rozmiar polem `bytes`, nie `size`
    /// ani `bytes_written` — klient MCP musi je przeczytac z wyniku.
    #[test]
    fn skill_load_bytes_are_read_from_the_result_envelope() {
        assert_eq!(
            bytes_from_output(&json!({ "content": "x", "bytes": 331, "truncated": false })),
            331
        );
        assert_eq!(bytes_from_output(&json!({ "bytes": 0 })), 0);
        assert_eq!(bytes_from_output(&json!({ "size": 12 })), 12);
        assert_eq!(bytes_from_output(&json!({ "bytes_written": 7 })), 7);
        assert_eq!(bytes_from_output(&json!({})), 0);
    }

    // ── T3 (#5): `--stateless` i klasy bledow transportu ───────────────────

    #[test]
    fn mcp_args_default_to_stateful_and_accept_stateless_flag() {
        let args: Vec<String> = Vec::new();
        let options = parse_serve_args(&args).expect("puste argumenty sa poprawne");
        assert!(!options.stateless, "domyslnie perimetr pilnuje stanu");

        let with_flag: Vec<String> = ["--stateless", "-w", "/tmp/ws"]
            .iter()
            .map(|s| s.to_string())
            .collect();
        let options = parse_serve_args(&with_flag).expect("--stateless i --workspace");
        assert!(options.stateless, "flaga jawna wlacza tryb bez stanu");
        assert_eq!(options.workspace, PathBuf::from("/tmp/ws"));

        let bad: Vec<String> = vec!["--nope".to_string()];
        assert!(
            parse_serve_args(&bad).unwrap_err().contains("--nope"),
            "nieznany argument musi byc bledem, nie cichym skipem"
        );
    }

    /// Tryb bezstanowy: narzedzie dziala, koperta i schemat sa walidowane,
    /// a `.agent/state.db` (ani katalog `.agent`) nie powstaje.
    #[test]
    fn stateless_call_executes_the_tool_and_creates_no_state_database() {
        let ws = temp_ws("stateless-write");
        let result = call_tool(&params("bezstanowo"), &ws, true);
        assert_eq!(result["isError"], json!(false), "{}", result);
        assert_eq!(
            fs::read_to_string(ws.join("x.txt")).unwrap(),
            "bezstanowo",
            "narzedzie musi wykonac efekt"
        );
        assert!(
            !ws.join(".agent").join("state.db").exists(),
            "stateless nie moze utworzyc .agent/state.db ani zadnych wierszy"
        );

        // Notify pisze outbox (to efekt narzedzia), ale nadal zero store:
        // `.agent` moze powstac, `state.db` nie.
        let out = call_tool(
            &json!({
                "name": "notify.send",
                "arguments": { "message": "hej" },
                "task_id": "t1",
                "session_id": "s1",
                "step_id": 2
            }),
            &ws,
            true,
        );
        assert_eq!(out["isError"], json!(false), "{}", out);
        assert!(
            ws.join(".agent")
                .join("outbox")
                .join("notifications.log")
                .exists(),
            "outbox to efekt narzedzia, nie stan perimetru"
        );
        assert!(
            !ws.join(".agent").join("state.db").exists(),
            "nawet po notify nie ma bazy stanu"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// Stateless nadal odrzuca zla koperty i zle argumenty — bez efektu
    /// i bez bazy stanu.
    #[test]
    fn stateless_still_validates_the_envelope_and_the_schema() {
        let ws = temp_ws("stateless-validate");

        let mut missing_step = params("nie-powinno-powstac");
        missing_step.as_object_mut().unwrap().remove("step_id");
        let out = call_tool(&missing_step, &ws, true);
        assert_eq!(out["isError"], json!(true), "{}", out);
        assert!(
            out["structuredContent"]["message"]
                .as_str()
                .unwrap_or("")
                .contains("step_id"),
            "koperta musi byc sprawdzona: {}",
            out
        );
        assert!(!ws.join("x.txt").exists());

        let bad_schema = json!({
            "name": "fs.write",
            "arguments": { "path": "x.txt" },
            "task_id": "t1",
            "session_id": "s1",
            "step_id": 1
        });
        let out = call_tool(&bad_schema, &ws, true);
        assert_eq!(out["isError"], json!(true), "{}", out);
        assert_eq!(
            out["structuredContent"]["error"],
            json!("SCHEMA_ERROR"),
            "schemat z tools/list nadal obowiazuje: {}",
            out
        );
        assert!(!ws.join("x.txt").exists());

        let unknown = json!({
            "name": "fs.nope",
            "arguments": {},
            "task_id": "t1",
            "session_id": "s1",
            "step_id": 1
        });
        let out = call_tool(&unknown, &ws, true);
        assert_eq!(out["isError"], json!(true), "{}", out);
        assert!(
            !ws.join(".agent").join("state.db").exists(),
            "odrzucone wywolania nie moga tworzyc stanu"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// Bez stanu nie ma deduplikacji po `step_id` — to zadanie jedynego
    /// writera (hosta). Powtorka wykonuje efekt, bo perimetr nie ma czym
    /// odroznic replayu od nowego kroku.
    #[test]
    fn stateless_does_not_deduplicate_step_ids() {
        let ws = temp_ws("stateless-nodedup");
        let first = call_tool(&params("pierwszy"), &ws, true);
        assert_eq!(first["isError"], json!(false), "{}", first);
        let second = call_tool(&params("drugi"), &ws, true);
        assert_eq!(second["isError"], json!(false), "{}", second);
        assert_eq!(
            fs::read_to_string(ws.join("x.txt")).unwrap(),
            "drugi",
            "stateless wykonuje kazde wywolanie; dedup nalezy do hosta"
        );
        assert!(!ws.join(".agent").join("state.db").exists());
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn transport_faults_are_flagged_for_unknown_classification() {
        assert!(McpError::Timeout(Duration::from_secs(1)).is_transport_fault());
        assert!(McpError::Transport("stdio".to_string()).is_transport_fault());
        assert!(McpError::InvalidJson("x".to_string()).is_transport_fault());
        assert!(McpError::Rpc {
            code: -32603,
            message: "boom".to_string()
        }
        .is_transport_fault());
        assert!(
            !McpError::Schema("inputSchema".to_string()).is_transport_fault(),
            "rozjazd schematu to blad klienta, nie transportu"
        );
    }
}
