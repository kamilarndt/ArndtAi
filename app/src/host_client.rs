//! Klient hosta Pythona dla TUI (T8b, #10).
//!
//! Host (`host/run.py`) mówi kontraktem `docs/contracts/events.md` v3:
//! w trybie `--json-events` każda linia stdout to `{at,kind,data}`, a zadania
//! przyjmuje liniami na stdin (`--stdin-tasks`). Ten moduł jest jedynym
//! miejscem, które zna proces hosta: spawn, czytanie stdout w wątku, wysyłka
//! zadania i sprzątanie dziecka. TUI dostaje te same `serde_json::Value`, co
//! dziś z `context::set_event_sink`, więc renderer zostaje bez zmian.
//!
//! Kolejność: `ARNDTAI_HOST_CMD` (tokeny rozdzielone spacją) →
//! `python3` i `host/run.py` **tylko z katalogu bieżącego** (inne położenie
//! wymaga jawnej komendy; brak szukania w górę od CWD).
//! Argumenty dokładamy zawsze: `-w <ws> --json-events --stdin-tasks
//! --provider <p> --max-steps <n>`.

use serde_json::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStderr, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex};
use std::time::Duration;

/// Zmienna nadpisująca komendę hosta (np. `python3 /tmp/moj-host.py`).
pub const HOST_ENV: &str = "ARNDTAI_HOST_CMD";

/// Domyślny provider trybu hosta, gdy TUI nie dostało `--provider`.
pub const DEFAULT_PROVIDER: &str = "openai";

/// Co przychodzi z hosta. `Event` to poprawna linia JSONL kontraktu.
#[derive(Debug)]
pub enum HostMessage {
    Event(Value),
    InvalidLine(String),
    Eof,
    ReadError(String),
}

/// Uruchomiony host: dziecko + kanał na eventy + zamknięcie stdin.
pub struct HostClient {
    child: Child,
    stdin: Option<ChildStdin>,
    rx: Receiver<HostMessage>,
    command_line: String,
    stderr_tail: Arc<Mutex<Vec<String>>>,
}

impl HostClient {
    /// Start hosta dla `workspace`. `host_cmd` to `ARNDTAI_HOST_CMD` albo
    /// `--host-cmd` z TUI; `None` znaczy domyślne `python3 host/run.py`.
    pub fn spawn(
        workspace: &Path,
        provider: &str,
        max_steps: usize,
        resume: Option<&str>,
        host_cmd: Option<&str>,
    ) -> Result<HostClient, String> {
        let mut argv = resolve_argv(host_cmd)?;
        let workspace = absolute(workspace);
        argv.extend([
            "-w".to_string(),
            workspace.to_string_lossy().to_string(),
            "--json-events".to_string(),
            "--stdin-tasks".to_string(),
            "--provider".to_string(),
            provider.to_string(),
            "--max-steps".to_string(),
            max_steps.to_string(),
        ]);
        if let Some(session) = resume.map(str::trim).filter(|s| !s.is_empty()) {
            argv.push("--session".to_string());
            argv.push(session.to_string());
        }

        let mut command = Command::new(&argv[0]);
        command
            .args(&argv[1..])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let mut child = command.spawn().map_err(|error| {
            format!(
                "nie mozna uruchomic hosta ({}) — sprawdz python3 albo ustaw {}: {}",
                argv[0], HOST_ENV, error
            )
        })?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "host: brak stdout dziecka".to_string())?;
        let stderr = child
            .stderr
            .take()
            .ok_or_else(|| "host: brak stderr dziecka".to_string())?;
        let stdin = child.stdin.take();

        let (tx, rx) = mpsc::channel();
        std::thread::spawn(move || pump_stdout(stdout, tx));
        let stderr_tail = Arc::new(Mutex::new(Vec::new()));
        let tail = Arc::clone(&stderr_tail);
        std::thread::spawn(move || pump_stderr(stderr, tail));

        Ok(HostClient {
            child,
            stdin,
            rx,
            command_line: argv.join(" "),
            stderr_tail,
        })
    }

    /// Pełna komenda startowa — pokazywana w scrollbacku i diagnostyce.
    pub fn command_line(&self) -> &str {
        &self.command_line
    }

    /// Jedna linia zadania na stdin hosta (bez znaku nowej linii) + flush.
    pub fn send_task(&mut self, task: &str) -> Result<(), String> {
        let task = task.trim();
        if task.is_empty() {
            return Err("host: puste zadanie".to_string());
        }
        let Some(stdin) = self.stdin.as_mut() else {
            return Err("host: stdin zamkniety — nie mozna wyslac zadania".to_string());
        };
        writeln!(stdin, "{}", task)
            .and_then(|_| stdin.flush())
            .map_err(|error| format!("host: nie mozna wyslac zadania: {}", error))
    }

    /// Koniec zadań bez zabijania hosta: host wykona ostatnią linię, wyśle
    /// `summary` i zakończy się sam.
    pub fn close_stdin(&mut self) {
        self.stdin = None;
    }

    pub fn try_recv(&self) -> Option<HostMessage> {
        self.rx.try_recv().ok()
    }

    /// Czekanie z terminem (tryb bez TTY i testy). `None` = termin minął.
    pub fn recv_timeout(&self, timeout: Duration) -> Option<HostMessage> {
        self.rx.recv_timeout(timeout).ok()
    }

    /// Kod wyjścia po EOF; `None`, gdy proces nie dał się odczekać.
    pub fn wait_code(&mut self) -> Option<i32> {
        self.stdin = None;
        self.child.wait().ok().and_then(|status| status.code())
    }

    /// Ostatnie linie stderr (logi bramek hosta; przydatne przy błędzie).
    pub fn stderr_tail(&self) -> Vec<String> {
        self.stderr_tail
            .lock()
            .map(|lines| lines.clone())
            .unwrap_or_default()
    }

    /// Zamknięcie dziecka: stdin, kill, wait. Bez tego `/quit` zostawia proces.
    pub fn shutdown(&mut self) {
        self.stdin = None;
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for HostClient {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn pump_stdout(stdout: ChildStdout, tx: mpsc::Sender<HostMessage>) {
    let reader = BufReader::new(stdout);
    for line in reader.lines() {
        match line {
            Ok(line) => {
                if line.trim().is_empty() {
                    continue;
                }
                match serde_json::from_str::<Value>(&line) {
                    Ok(value) => {
                        if tx.send(HostMessage::Event(value)).is_err() {
                            return;
                        }
                    }
                    Err(_) => {
                        if tx.send(HostMessage::InvalidLine(line)).is_err() {
                            return;
                        }
                    }
                }
            }
            Err(error) => {
                let _ = tx.send(HostMessage::ReadError(error.to_string()));
                break;
            }
        }
    }
    let _ = tx.send(HostMessage::Eof);
}

/// Stderr hosta musi być opróżniany, inaczej pełna rura zatrzymuje dziecko.
/// Czytamy bajty (`read_until`) i dekodujemy `lossy`: pojedynczy nie-UTF8
/// bajt nie może przerwać pompy i zablokować hosta. Ostatnie 20 linii
/// zostaje do komunikatu błędu w TUI.
fn pump_stderr(stderr: ChildStderr, tail: Arc<Mutex<Vec<String>>>) {
    let mut reader = BufReader::new(stderr);
    let mut buffer = Vec::new();
    loop {
        buffer.clear();
        match reader.read_until(b'\n', &mut buffer) {
            Ok(0) => break,
            Ok(_) => {
                let line = String::from_utf8_lossy(&buffer);
                let line = line.trim_end_matches(['\r', '\n']).to_string();
                if let Ok(mut lines) = tail.lock() {
                    lines.push(line);
                    if lines.len() > 20 {
                        lines.remove(0);
                    }
                }
            }
            // Przerwany syscall ponawiamy; inny błąd rury kończy tylko pompę,
            // bo eventy i tak idą stdout.
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }
}

/// Komenda hosta z `--host-cmd` / `ARNDTAI_HOST_CMD` albo domyślna.
/// Wspólna dla `spawn` i `list_sessions`, żeby lista czytała ten sam host.
fn resolve_argv(host_cmd: Option<&str>) -> Result<Vec<String>, String> {
    let argv = match host_cmd
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| {
            std::env::var(HOST_ENV)
                .ok()
                .map(|value| value.trim().to_string())
                .filter(|value| !value.is_empty())
        }) {
        Some(cmd) => split_command(&cmd),
        None => default_command(),
    };
    if argv.is_empty() {
        return Err("host: pusta komenda (ARNDTAI_HOST_CMD / --host-cmd)".to_string());
    }
    Ok(argv)
}

/// Sesje hosta bez uruchamiania pętli: `host/run.py -w <ws> --list-sessions --json`.
///
/// Wywołanie jest synchroniczne i tylko czyta `.agent/state.db` oraz
/// transkrypty — host nie tworzy stanu. Błąd to czytelny komunikat, nie panic:
/// TUI pokazuje pustą listę i wpis w scrollbacku.
pub fn list_sessions(workspace: &Path, host_cmd: Option<&str>) -> Result<Vec<Value>, String> {
    let mut argv = resolve_argv(host_cmd)?;
    let workspace = absolute(workspace);
    argv.extend([
        "-w".to_string(),
        workspace.to_string_lossy().to_string(),
        "--list-sessions".to_string(),
        "--json".to_string(),
    ]);
    let output = Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .output()
        .map_err(|error| {
            format!(
                "nie mozna odczytac sesji hosta ({}) — sprawdz python3 albo ustaw {}: {}",
                argv[0], HOST_ENV, error
            )
        })?;
    if !output.status.success() {
        let tail = String::from_utf8_lossy(&output.stderr);
        let tail = tail.trim();
        return Err(format!(
            "host --list-sessions zakonczyl sie kodem {:?}{}",
            output.status.code(),
            if tail.is_empty() {
                String::new()
            } else {
                format!(": {}", tail)
            }
        ));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let text = text.trim();
    if text.is_empty() {
        return Ok(Vec::new());
    }
    serde_json::from_str::<Vec<Value>>(text).map_err(|error| {
        format!(
            "host --list-sessions nie zwrocil listy JSON: {} (ogon: {})",
            error,
            clip(text, 120)
        )
    })
}

/// Raport „praca przede mna" (T24, #29): `host/run.py -w <ws>
/// --since-checkin --json`. Tylko odczyt — host nie tworzy sesji; brak stanu
/// to pusty raport, nie blad. Bledny host to czytelny komunikat, nie panic.
pub fn since_checkin(workspace: &Path, host_cmd: Option<&str>) -> Result<Value, String> {
    let mut argv = resolve_argv(host_cmd)?;
    let workspace = absolute(workspace);
    argv.extend([
        "-w".to_string(),
        workspace.to_string_lossy().to_string(),
        "--since-checkin".to_string(),
        "--json".to_string(),
    ]);
    let output = Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .output()
        .map_err(|error| {
            format!(
                "nie mozna odczytac raportu hosta ({}) — sprawdz python3 albo ustaw {}: {}",
                argv[0], HOST_ENV, error
            )
        })?;
    if !output.status.success() {
        let tail = String::from_utf8_lossy(&output.stderr);
        let tail = tail.trim();
        return Err(format!(
            "host --since-checkin zakonczyl sie kodem {:?}{}",
            output.status.code(),
            if tail.is_empty() {
                String::new()
            } else {
                format!(": {}", tail)
            }
        ));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let text = text.trim();
    if text.is_empty() {
        return Ok(Value::Null);
    }
    serde_json::from_str::<Value>(text).map_err(|error| {
        format!(
            "host --since-checkin nie zwrocil raportu JSON: {} (ogon: {})",
            error,
            clip(text, 120)
        )
    })
}

/// Jawne pokwitowanie: `host/run.py -w <ws> --checkin` przesuwa pointer
/// `.agent/last_checkin` na teraz. Wywolywane tylko z `/checkin` — wyjscie
/// z TUI pointera nie rusza.
pub fn mark_checkin(workspace: &Path, host_cmd: Option<&str>) -> Result<String, String> {
    let mut argv = resolve_argv(host_cmd)?;
    let workspace = absolute(workspace);
    argv.extend([
        "-w".to_string(),
        workspace.to_string_lossy().to_string(),
        "--checkin".to_string(),
    ]);
    let output = Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .output()
        .map_err(|error| {
            format!(
                "nie mozna zapisac checkinu ({}) — sprawdz python3 albo ustaw {}: {}",
                argv[0], HOST_ENV, error
            )
        })?;
    if !output.status.success() {
        let tail = String::from_utf8_lossy(&output.stderr);
        return Err(format!(
            "host --checkin zakonczyl sie kodem {:?}: {}",
            output.status.code(),
            tail.trim()
        ));
    }
    Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
}

fn clip(text: &str, limit: usize) -> String {
    text.chars().take(limit).collect()
}

/// Komenda kolejki review (T21): `host/run.py -w <ws> --review-*`.
///
/// Synchroniczna jak `list_sessions`: TUI woła to z `/review`, `/accept`,
/// `/reject` w trybie hosta. `args` to flaga review z parametrami
/// (np. `["--review-accept", "r-ab12", "--review-reason", "ok"]`).
/// Zwraca stdout albo czytelny błąd — efekt (accept) dzieje się w hoście.
pub fn review_run(
    workspace: &Path,
    host_cmd: Option<&str>,
    args: &[&str],
) -> Result<String, String> {
    let mut argv = resolve_argv(host_cmd)?;
    let workspace = absolute(workspace);
    argv.extend(["-w".to_string(), workspace.to_string_lossy().to_string()]);
    argv.extend(args.iter().map(|part| part.to_string()));
    let output = Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .output()
        .map_err(|error| {
            format!(
                "nie mozna wykonac komendy review hosta ({}) — sprawdz python3 albo ustaw {}: {}",
                argv[0], HOST_ENV, error
            )
        })?;
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let stdout = String::from_utf8_lossy(&output.stdout);
        let detail = if stdout.trim().is_empty() {
            stderr.trim().to_string()
        } else {
            stdout.trim().to_string()
        };
        return Err(format!(
            "host {} zakonczyl sie kodem {:?}{}",
            args.first().unwrap_or(&"?"),
            output.status.code(),
            if detail.is_empty() {
                String::new()
            } else {
                format!(": {}", detail)
            }
        ));
    }
    Ok(String::from_utf8_lossy(&output.stdout).trim().to_string())
}

fn default_command() -> Vec<String> {
    vec![
        "python3".to_string(),
        host_script().to_string_lossy().to_string(),
    ]
}

/// `host/run.py` **tylko z katalogu bieżącego**. Szukanie w górę od CWD
/// uruchamiałoby skrypt z niezaufanego katalogu nadrzędnego; inne położenie
/// wymaga jawnego `--host-cmd`/`ARNDTAI_HOST_CMD`.
fn host_script() -> PathBuf {
    if let Ok(dir) = std::env::current_dir() {
        let candidate = dir.join("host").join("run.py");
        if candidate.is_file() {
            return candidate;
        }
    }
    PathBuf::from("host").join("run.py")
}

/// Tokeny rozdzielone spacją, bez shella i bez cudzysłowów: ścieżka ze spacją
/// wymaga wrappera (np. skryptu `.sh`) wskazanego przez `--host-cmd`.
fn split_command(cmd: &str) -> Vec<String> {
    cmd.split_whitespace()
        .map(|part| part.to_string())
        .collect()
}

fn absolute(path: &Path) -> PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> String {
        PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("tests")
            .join("fixtures")
            .join("fake_host.py")
            .to_string_lossy()
            .to_string()
    }

    fn temp_workspace(tag: &str) -> PathBuf {
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        let dir = std::env::temp_dir().join(format!(
            "arndtai-host-client-{}-{}-{}",
            tag,
            std::process::id(),
            stamp
        ));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn fake_host_emits_six_kinds_and_echoes_the_task() {
        let workspace = temp_workspace("echo");
        let cmd = format!("python3 {}", fixture());
        let mut client =
            HostClient::spawn(&workspace, "mock", 3, None, Some(&cmd)).expect("atrapa startuje");
        client.send_task("write a.txt :: alfa").unwrap();
        client.close_stdin();

        let mut kinds: Vec<String> = Vec::new();
        let mut echoed = None;
        let deadline = std::time::Instant::now() + Duration::from_secs(20);
        while std::time::Instant::now() < deadline {
            match client.recv_timeout(Duration::from_millis(500)) {
                Some(HostMessage::Event(value)) => {
                    let kind = value
                        .get("kind")
                        .and_then(|v| v.as_str())
                        .unwrap_or("")
                        .to_string();
                    if kind == "task" {
                        echoed = value
                            .get("data")
                            .and_then(|d| d.get("text"))
                            .and_then(|v| v.as_str())
                            .map(|s| s.to_string());
                    }
                    kinds.push(kind);
                }
                Some(HostMessage::Eof) => break,
                Some(HostMessage::InvalidLine(line)) => {
                    panic!("stdout atrapy nie jest JSONL: {}", line)
                }
                Some(HostMessage::ReadError(error)) => panic!("blad odczytu: {}", error),
                None => {}
            }
        }
        for expected in [
            "store",
            "thought",
            "tool_call",
            "tool_result",
            "task",
            "summary",
        ] {
            assert!(
                kinds.iter().any(|kind| kind == expected),
                "brak eventu {}; dostalem {:?}",
                expected,
                kinds
            );
        }
        assert_eq!(
            echoed.as_deref(),
            Some("write a.txt :: alfa"),
            "host musi odeslac zadanie ze stdin jako event task"
        );
        assert_eq!(kinds.last().map(String::as_str), Some("summary"));
        // Atrapa pisze na stderr bajt nie-UTF8; pompa `read_until` + `lossy`
        // musi dojść do końca, a nie zatrzymać się na błędzie dekodowania.
        let mut tail = Vec::new();
        let tail_deadline = std::time::Instant::now() + Duration::from_secs(2);
        while tail.is_empty() && std::time::Instant::now() < tail_deadline {
            tail = client.stderr_tail();
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(
            tail.iter().any(|line| line.contains("atrapa:")),
            "stderr z nie-UTF8 musi trafic do stderr_tail, dostalem {:?}",
            tail
        );
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn list_sessions_reads_host_json_without_starting_the_loop() {
        let workspace = temp_workspace("sessions");
        let cmd = format!("python3 {}", fixture());
        let rows = list_sessions(&workspace, Some(&cmd)).expect("lista sesji");
        assert_eq!(rows.len(), 2, "atrapa zwraca dwie sesje");
        assert_eq!(rows[0]["id"], "s-t8c-new");
        assert_eq!(rows[0]["steps"], 2, "kroki (decyzje) z hosta");
        assert_eq!(rows[0]["tool_calls"], 2, "narzedzia rozdzielnie od krokow");
        assert_eq!(rows[1]["status"], "FAILED");
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn spawn_with_resume_passes_the_session_id() {
        let workspace = temp_workspace("resume");
        let cmd = format!("python3 {}", fixture());
        let client = HostClient::spawn(&workspace, "mock", 3, Some("s-abc"), Some(&cmd))
            .expect("atrapa startuje");
        assert!(
            client.command_line().contains("--session s-abc"),
            "wznowienie musi wskazac sesje: {}",
            client.command_line()
        );
        drop(client);
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn since_checkin_reads_the_focus_report_as_json() {
        let workspace = temp_workspace("focus");
        let cmd = format!("python3 {}", fixture());
        let report = since_checkin(&workspace, Some(&cmd)).expect("raport przede mna");
        assert_eq!(report["total_events"], 2);
        assert_eq!(report["background"]["total"], 2);
        assert_eq!(report["background"]["ticks"], 1);
        assert_eq!(report["events"][0]["kind"], "task_end");
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn mark_checkin_returns_the_pointer_confirmation() {
        let workspace = temp_workspace("checkin");
        let cmd = format!("python3 {}", fixture());
        let out = mark_checkin(&workspace, Some(&cmd)).expect("checkin");
        assert!(out.starts_with("checkin:"), "jawne pokwitowanie: {}", out);
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn missing_command_is_a_readable_error_not_a_panic() {
        let workspace = temp_workspace("missing");
        let error = HostClient::spawn(
            &workspace,
            "mock",
            3,
            None,
            Some("/nonexistent/ardntai-host-t8b"),
        )
        .err()
        .expect("brak programu musi byc bledem");
        assert!(
            error.contains("nie mozna uruchomic hosta"),
            "komunikat ma mowic co sie stalo: {}",
            error
        );
        assert!(
            error.contains(HOST_ENV),
            "komunikat wskazuje zmienna: {}",
            error
        );
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn review_run_passes_workspace_and_flags_to_the_host() {
        // `echo` jako host: synchroniczne wywołanie ma zwrócić dokładny argv.
        let workspace = temp_workspace("review");
        let out = review_run(&workspace, Some("echo"), &["--review-list"])
            .expect("echo zawsze odpowiada");
        assert_eq!(
            out,
            format!("-w {} --review-list", workspace.to_string_lossy()),
            "host musi dostac -w <ws> i flage w tej kolejnosci"
        );
        let _ = std::fs::remove_dir_all(&workspace);
    }

    #[test]
    fn review_run_reports_a_failing_host_instead_of_panicking() {
        let workspace = temp_workspace("review-fail");
        let error = review_run(
            &workspace,
            Some("/nonexistent/ardntai-host-t21"),
            &["--review-list"],
        )
        .expect_err("brak programu musi byc bledem");
        assert!(
            error.contains(HOST_ENV),
            "komunikat wskazuje zmienna: {}",
            error
        );
        let _ = std::fs::remove_dir_all(&workspace);
    }
}
