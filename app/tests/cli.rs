//! Testy CLI z zewnatrz: uruchamiaja prawdziwa binarke i patrza na jej wyjscie.
//!
//! F23: `skills` i `status` mialy zaszyty poziom pamieci `lite`; teraz maja
//! respektowac `--memory <lite|pro|ultra>` tak samo jak `run`.

use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

struct Out {
    stdout: String,
    stderr: String,
    code: i32,
}

fn temp_dir(tag: &str) -> PathBuf {
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let dir = std::env::temp_dir().join(format!(
        "arndtai-cli-{}-{}-{}",
        tag,
        std::process::id(),
        stamp
    ));
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn run(dir: &Path, args: &[&str]) -> Out {
    run_env(dir, args, &[])
}

fn run_env(dir: &Path, args: &[&str], envs: &[(&str, &str)]) -> Out {
    let mut cmd = Command::new(bin_path());
    cmd.args(args)
        .current_dir(dir)
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("OPENAI_API_KEY")
        .env_remove("ARNDTAI_API_KEY")
        .env_remove("ARNDTAI_BASE_URL")
        .env_remove("ARNDTAI_MODEL");
    for (key, value) in envs {
        cmd.env(key, value);
    }
    let out = cmd.output().expect("binarka arndtai powinna sie uruchomic");
    Out {
        stdout: String::from_utf8_lossy(&out.stdout).to_string(),
        stderr: String::from_utf8_lossy(&out.stderr).to_string(),
        code: out.status.code().unwrap_or(-1),
    }
}

/// Sciezka do zbudowanej binarki. `CARGO_BIN_EXE_<nazwa>` bywa niedostepne
/// przy kompilacji testu, wiec bierzemy je w czasie wykonania, a potem
/// sasiada katalogu `deps/`.
fn bin_path() -> PathBuf {
    if let Ok(p) = std::env::var("CARGO_BIN_EXE_ardntai") {
        return PathBuf::from(p);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent().and_then(|d| d.parent()) {
            let candidate = dir.join("ardntai");
            if candidate.is_file() {
                return candidate;
            }
        }
    }
    PathBuf::from("target/debug/ardntai")
}

#[test]
fn status_with_memory_pro_prints_pro() {
    let dir = temp_dir("status-pro");
    std::fs::create_dir_all(dir.join("memory")).unwrap();
    std::fs::write(dir.join("memory").join("facts.md"), "Fakt: 42.").unwrap();

    let out = run(&dir, &["status", "--memory", "pro"]);
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);
    assert!(
        out.stdout.contains("Poziom pamieci: pro"),
        "status --memory pro ma wypisac 'pro', bylo:\n{}",
        out.stdout
    );
    assert!(
        out.stdout.contains("memory/facts.md"),
        "poziom pro widzi facts.md, bylo:\n{}",
        out.stdout
    );

    // Kontrola: bez flagi nadal dziala poziom domyslny (lite), ktory nie czyta faktow.
    let default = run(&dir, &["status"]);
    assert_eq!(default.code, 0, "stderr: {}", default.stderr);
    assert!(
        default.stdout.contains("Poziom pamieci: lite"),
        "domyslnie ma byc lite, bylo:\n{}",
        default.stdout
    );
    assert!(
        !default.stdout.contains("memory/facts.md"),
        "lite nie czyta facts.md, bylo:\n{}",
        default.stdout
    );

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn status_accepts_memory_equals_form() {
    let dir = temp_dir("status-eq");
    let out = run(&dir, &["status", "--memory=ultra"]);
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);
    assert!(
        out.stdout.contains("Poziom pamieci: ultra"),
        "bylo:\n{}",
        out.stdout
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn skills_follow_the_memory_flag() {
    let dir = temp_dir("skills-pro");
    std::fs::create_dir_all(dir.join("memory")).unwrap();
    std::fs::write(dir.join("memory").join("facts.md"), "Fakt: 7.").unwrap();

    let lite = run(&dir, &["skills"]);
    assert_eq!(lite.code, 0, "stderr: {}", lite.stderr);
    assert!(
        lite.stdout.contains("Poziom pamieci: lite"),
        "bylo:\n{}",
        lite.stdout
    );

    let pro = run(&dir, &["skills", "--memory", "pro"]);
    assert_eq!(pro.code, 0, "stderr: {}", pro.stderr);
    assert!(
        pro.stdout.contains("Poziom pamieci: pro"),
        "skills --memory pro ma wypisac 'pro', bylo:\n{}",
        pro.stdout
    );
    assert!(
        pro.stdout.contains("memory/facts.md"),
        "poziom pro widzi facts.md, bylo:\n{}",
        pro.stdout
    );

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn unknown_memory_level_is_rejected() {
    let dir = temp_dir("status-bad");
    for cmd in ["status", "skills"] {
        let out = run(&dir, &[cmd, "--memory", "bogus"]);
        assert_eq!(
            out.code, 2,
            "{} ma zwrocic kod 2, stdout:\n{}",
            cmd, out.stdout
        );
        assert!(
            out.stderr.contains("lite, pro, ultra"),
            "{} ma powiedziec, jakie poziomy sa dozwolone, stderr:\n{}",
            cmd,
            out.stderr
        );
        assert!(
            !out.stdout.contains("Poziom pamieci:"),
            "{} nie moze wypisac stanu przy blednym argumencie, stdout:\n{}",
            cmd,
            out.stdout
        );
    }
    let _ = std::fs::remove_dir_all(&dir);
}

// ── Runda 12: ucięty JSON nie zabija zadania ────────────────────────────────
//
// Prawdziwy model zastepuje serwer HTTP na localhost: liczy zadania i oddaje
// odpowiedzi po kolei, wiec test widzi, ile razy agent naprawde zapytal model.

const CUT_ANSWER: &str =
    "{\"thought\":\"pisze\",\"tool\":\"fs.write\",\"args\":{\"path\":\"a.txt\",\"content\":\"urwane";
const CUT_ANSWER_2: &str = "{\"thought\":\"jeszcze-raz\"";
const FINISH_ANSWER: &str = "{\"thought\":\"gotowe\",\"finish\":\"notatka zapisana\"}";

/// Odpowiedź atrapy zależna od żądania: `stream: true` dostaje SSE
/// (`data: {...delta...}`, potem `data: [DONE]`), a próba bez strumienia
/// zwykły JSON. Ten sam `answer` w obu wariantach, więc testy liczą żądania,
/// a nie format — tak jak w rundzie 21 czyta je `provider.rs`.
fn sse_or_json(request: &str, answer: &str) -> (String, &'static str) {
    if request.contains("\"stream\":true") {
        let chunk = serde_json::json!({
            "choices": [{ "delta": { "content": answer } }]
        })
        .to_string();
        (
            format!("data: {}\n\ndata: [DONE]\n\n", chunk),
            "text/event-stream",
        )
    } else {
        let body = serde_json::json!({
            "choices": [{ "message": { "content": answer } }]
        })
        .to_string();
        (body, "application/json")
    }
}

fn fake_model(answers: Vec<String>) -> (String, Arc<AtomicUsize>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("wolny port na localhost");
    let addr = listener.local_addr().unwrap();
    let hits = Arc::new(AtomicUsize::new(0));
    let counter = Arc::clone(&hits);
    std::thread::spawn(move || {
        for answer in answers {
            let (mut stream, _) = match listener.accept() {
                Ok(pair) => pair,
                Err(_) => return,
            };
            let request = read_http_body(&mut stream);
            let (body, content_type) = sse_or_json(&request, &answer);
            let head = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                content_type,
                body.len()
            );
            let _ = stream.write_all(head.as_bytes());
            let _ = stream.write_all(body.as_bytes());
            let _ = stream.flush();
            counter.fetch_add(1, Ordering::SeqCst);
        }
    });
    (format!("http://{}", addr), hits)
}

/// Czyta całe żądanie HTTP i zwraca jego ciało (JSON). Wariant `capturing`
/// potrzebuje treści, żeby sprawdzić, co naprawdę poszło do providera.
fn read_http_body(stream: &mut std::net::TcpStream) -> String {
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        let n = match stream.read(&mut chunk) {
            Ok(0) => return String::new(),
            Ok(n) => n,
            Err(_) => return String::new(),
        };
        buf.extend_from_slice(&chunk[..n]);
        if let Some(pos) = find_bytes(&buf, b"\r\n\r\n") {
            let head = String::from_utf8_lossy(&buf[..pos]).to_lowercase();
            let len = head
                .lines()
                .find_map(|l| l.strip_prefix("content-length:"))
                .and_then(|v| v.trim().parse::<usize>().ok())
                .unwrap_or(0);
            while buf.len() < pos + 4 + len {
                match stream.read(&mut chunk) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => buf.extend_from_slice(&chunk[..n]),
                }
            }
            let body = &buf[pos + 4..];
            return String::from_utf8_lossy(body).to_string();
        }
    }
}

/// `fake_model`, który dodatkowo zapisuje ciała żądań — test sprawdza
/// `max_tokens` z `.agent/config` na lokalnym atrapie providera.
fn fake_model_capturing(
    answers: Vec<String>,
) -> (String, Arc<AtomicUsize>, Arc<Mutex<Vec<String>>>) {
    let listener = TcpListener::bind("127.0.0.1:0").expect("wolny port na localhost");
    let addr = listener.local_addr().unwrap();
    let hits = Arc::new(AtomicUsize::new(0));
    let bodies: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
    let counter = Arc::clone(&hits);
    let log = Arc::clone(&bodies);
    std::thread::spawn(move || {
        for answer in answers {
            let (mut stream, _) = match listener.accept() {
                Ok(pair) => pair,
                Err(_) => return,
            };
            let body = read_http_body(&mut stream);
            log.lock().unwrap().push(body.clone());
            let (reply, content_type) = sse_or_json(&body, &answer);
            let head = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                content_type,
                reply.len()
            );
            let _ = stream.write_all(head.as_bytes());
            let _ = stream.write_all(reply.as_bytes());
            let _ = stream.flush();
            counter.fetch_add(1, Ordering::SeqCst);
        }
    });
    (format!("http://{}", addr), hits, bodies)
}

/// Czyta naglowki i cale cialo zadania, zeby curl dostal odpowiedz dopiero po
/// wyslaniu JSON-a.
fn read_http_request(stream: &mut std::net::TcpStream) -> std::io::Result<()> {
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        let n = stream.read(&mut chunk)?;
        if n == 0 {
            return Ok(());
        }
        buf.extend_from_slice(&chunk[..n]);
        if let Some(pos) = find_bytes(&buf, b"\r\n\r\n") {
            let head = String::from_utf8_lossy(&buf[..pos]).to_lowercase();
            let len = head
                .lines()
                .find_map(|l| l.strip_prefix("content-length:"))
                .and_then(|v| v.trim().parse::<usize>().ok())
                .unwrap_or(0);
            let mut left = len.saturating_sub(buf.len() - (pos + 4));
            while left > 0 {
                let n = stream.read(&mut chunk)?;
                if n == 0 {
                    break;
                }
                left = left.saturating_sub(n);
            }
            return Ok(());
        }
    }
}

fn find_bytes(hay: &[u8], needle: &[u8]) -> Option<usize> {
    hay.windows(needle.len()).position(|w| w == needle)
}

/// Caly transkrypt sesji z `.agent/sessions` sklejony w jeden tekst.
fn transcript(dir: &Path) -> String {
    let mut text = String::new();
    if let Ok(entries) = std::fs::read_dir(dir.join(".agent").join("sessions")) {
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|e| e.to_str()) == Some("jsonl") {
                if let Ok(content) = std::fs::read_to_string(&path) {
                    text.push_str(&content);
                }
            }
        }
    }
    text
}

// ── Runda 13: podmiana binarki w trakcie pracy ──────────────────────────────
//
// Proces, ktorego plik podmieniono, widzi wlasna sciezke z sufiksem
// `" (deleted)"`. Perimetr MCP musi wtedy trafic na prawdziwy plik (albo na
// `ARNDTAI_SELF`), a nie wywalic sie na `No such file or directory`.

/// Uruchamia wskazana binarke (kopie), nie `bin_path()`.
///
/// `ETXTBSY` (Text file busy) zdarza sie, gdy kopia jest jeszcze otwarta do
/// zapisu w innym watku testowym — ponawiamy chwile, zamiast robic test flaky.
fn run_bin(bin: &Path, dir: &Path, args: &[&str]) -> Out {
    let mut attempt = 0;
    let out = loop {
        match Command::new(bin)
            .args(args)
            .current_dir(dir)
            .env_remove("ANTHROPIC_API_KEY")
            .env_remove("OPENAI_API_KEY")
            .env_remove("ARNDTAI_API_KEY")
            .env_remove("ARNDTAI_BASE_URL")
            .env_remove("ARNDTAI_SELF")
            .output()
        {
            Ok(out) => break out,
            Err(e) if e.raw_os_error() == Some(26) && attempt < 20 => {
                attempt += 1;
                std::thread::sleep(std::time::Duration::from_millis(25));
            }
            Err(e) => panic!("binarka arndtai powinna sie uruchomic: {e:?}"),
        }
    };
    Out {
        stdout: String::from_utf8_lossy(&out.stdout).to_string(),
        stderr: String::from_utf8_lossy(&out.stderr).to_string(),
        code: out.status.code().unwrap_or(-1),
    }
}

#[test]
fn replaced_binary_still_has_a_perimeter() {
    let dir = temp_dir("self-replace");
    let ws = dir.join("ws");
    std::fs::create_dir_all(&ws).unwrap();

    // Kopia pod wlasna nazwa: to jej sciezke proces uznaje za `current_exe`.
    let copy = dir.join("ardntai");
    std::fs::copy(bin_path(), &copy).expect("kopia binarki");

    let first = run_bin(
        &copy,
        &ws,
        &["run", "write a.txt :: alfa", "--provider", "mock", "-q"],
    );
    assert_eq!(
        first.code, 0,
        "pierwsze zadanie ma przejsc, stderr:\n{}",
        first.stderr
    );
    let before = transcript(&ws);
    assert!(
        before.contains("\"kind\":\"tool_result\""),
        "perimetr musi wykonac narzedzie:\n{}",
        before
    );

    // Podmiana binarki tak jak `cargo build`: kopia na bok, `rm`, nowy plik.
    let aside = dir.join("ardntai.bak");
    std::fs::copy(&copy, &aside).unwrap();
    std::fs::remove_file(&copy).unwrap();
    std::fs::copy(&aside, &copy).unwrap();

    // Ta sama sesja (`--resume`), wiec licznik i transkrypt ida dalej.
    let second = run_bin(
        &copy,
        &ws,
        &[
            "run",
            "write b.txt :: beta",
            "--provider",
            "mock",
            "--resume",
            "-q",
        ],
    );
    let both = format!("{}\n{}", second.stdout, second.stderr);
    assert_eq!(second.code, 0, "drugie zadanie ma przejsc:\n{}", both);
    assert!(
        !both.contains("No such file or directory"),
        "podmiana binarki nie moze zabrac perimetru:\n{}",
        both
    );
    assert!(
        !both.contains("perimeter MCP nie wystartowal"),
        "perimetr musi wstac po podmianie:\n{}",
        both
    );

    let after = transcript(&ws);
    assert!(
        after.contains("\"status\":\"DONE\""),
        "druga tura musi skonczyc sie DONE:\n{}",
        after
    );
    assert!(
        after.contains("b.txt"),
        "narzedzie drugiej tury tez ma zadzialac:\n{}",
        after
    );

    let _ = std::fs::remove_dir_all(&dir);
}

/// Gdy sciezka z `current_exe` nie istnieje (plik naprawde znikl), proces ma
/// uzyc `ARNDTAI_SELF` i dalej miec perimetr.
#[test]
fn deleted_binary_falls_back_to_self_env() {
    let dir = temp_dir("self-env");
    let ws = dir.join("ws");
    std::fs::create_dir_all(&ws).unwrap();

    let copy = dir.join("ardntai");
    std::fs::copy(bin_path(), &copy).expect("kopia binarki");
    // Nowa lokalizacja poza katalogiem kopii; `ARNDTAI_SELF` wskazuje na nia.
    let fresh = dir.join("nowa").join("ardntai");
    std::fs::create_dir_all(fresh.parent().unwrap()).unwrap();
    std::fs::copy(bin_path(), &fresh).unwrap();

    // Pierwszy przebieg z kopii, zeby sesja istniala.
    let first = run_bin(
        &copy,
        &ws,
        &["run", "write a.txt :: alfa", "--provider", "mock", "-q"],
    );
    assert_eq!(first.code, 0, "stderr:\n{}", first.stderr);

    let out = Command::new(&copy)
        .args([
            "run",
            "write c.txt :: gamma",
            "--provider",
            "mock",
            "--resume",
            "-q",
        ])
        .current_dir(&ws)
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("OPENAI_API_KEY")
        .env_remove("ARNDTAI_API_KEY")
        .env_remove("ARNDTAI_BASE_URL")
        .env("ARNDTAI_SELF", &fresh)
        .output()
        .expect("binarka powinna sie uruchomic");
    let both = format!(
        "{}\n{}",
        String::from_utf8_lossy(&out.stdout),
        String::from_utf8_lossy(&out.stderr)
    );
    assert_eq!(out.status.code(), Some(0), "fallback ma dzialac:\n{}", both);
    assert!(
        !both.contains("perimeter MCP nie wystartowal"),
        "ARNDTAI_SELF musi ratowac perimetr:\n{}",
        both
    );

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn truncated_answer_is_repaired_and_the_task_finishes() {
    let dir = temp_dir("repair-ok");
    let (base, hits) = fake_model(vec![CUT_ANSWER.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &[
            "run",
            "zapisz notatke",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "zadanie ma sie skonczyc DONE, stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert_eq!(
        hits.load(Ordering::SeqCst),
        2,
        "jedno zadanie + dokladnie jedna proba naprawy"
    );
    let text = transcript(&dir);
    assert!(
        text.contains("\"kind\":\"repair\""),
        "transkrypt ma pokazac probe naprawy:\n{}",
        text
    );
    assert!(
        text.contains("\"status\":\"DONE\""),
        "zadanie ma konczyc sie DONE:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn valid_first_answer_does_not_cost_a_second_request() {
    let dir = temp_dir("repair-none");
    let (base, hits) = fake_model(vec![FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &[
            "run",
            "zapisz notatke",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert_eq!(hits.load(Ordering::SeqCst), 1, "bez bledu nie ma retry");
    let text = transcript(&dir);
    assert!(
        !text.contains("\"kind\":\"repair\""),
        "poprawna odpowiedz nie moze dopisywac naprawy:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn two_truncated_answers_fail_with_the_tail_of_the_answer() {
    let dir = temp_dir("repair-fail");
    let (base, hits) = fake_model(vec![CUT_ANSWER.to_string(), CUT_ANSWER_2.to_string()]);
    let out = run_env(
        &dir,
        &["run", "zapisz notatke", "--provider", "openai", "--no-mcp"],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        hits.load(Ordering::SeqCst),
        2,
        "dokladnie jedna proba naprawy, nie petla"
    );
    assert_eq!(out.code, 1, "realny blad konczy sie kodem 1");
    assert!(
        out.stdout.contains("FAILED_ERROR"),
        "status zostaje FAILED_ERROR, stdout:\n{}",
        out.stdout
    );
    assert!(
        out.stdout.contains("proba 2/2") && out.stdout.contains("ogon odpowiedzi:"),
        "komunikat musi miec numer proby i ogon odpowiedzi, stdout:\n{}",
        out.stdout
    );
    assert!(
        out.stdout.contains("jeszcze-raz"),
        "ogon ma pokazac koncowke drugiej odpowiedzi, stdout:\n{}",
        out.stdout
    );
    let text = transcript(&dir);
    assert!(
        text.contains("\"kind\":\"error\""),
        "blad musi trafic do transkryptu:\n{}",
        text
    );
    assert!(
        text.contains("ogon odpowiedzi:") && text.contains("jeszcze-raz"),
        "ogon odpowiedzi musi byc w JSONL:\n{}",
        text
    );
    assert!(
        text.contains("\"status\":\"FAILED_ERROR\""),
        "status sesji zostaje FAILED_ERROR:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

// ── Runda 15: limit odpowiedzi z `.agent/config` ───────────────────────────

/// `max_tokens = 1024` w configu naprawdę idzie w żądaniu do providera.
#[test]
fn config_max_tokens_goes_into_the_request() {
    let dir = temp_dir("tokens-1024");
    std::fs::create_dir_all(dir.join(".agent")).unwrap();
    std::fs::write(
        dir.join(".agent").join("config"),
        "max_tokens = 1024\ntheme = jasny\n",
    )
    .unwrap();
    let (base, hits, bodies) = fake_model_capturing(vec![FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &[
            "run",
            "zapisz notatke",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "zadanie ma sie skonczyc DONE, stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert_eq!(hits.load(Ordering::SeqCst), 1);
    let body = bodies.lock().unwrap().first().cloned().unwrap_or_default();
    let json: serde_json::Value = serde_json::from_str(&body).expect("cialo to JSON");
    assert_eq!(
        json["max_tokens"], 1024,
        "limit z configu musi byc w zadaniu, cialo: {body}"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// Bez wpisu w configu zostaje dotychczasowe 4096 — testy rundy 12/14 się nie
/// zmieniają.
#[test]
fn default_max_tokens_stays_at_4096() {
    let dir = temp_dir("tokens-default");
    let (base, _hits, bodies) = fake_model_capturing(vec![FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &[
            "run",
            "zapisz notatke",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    let body = bodies.lock().unwrap().first().cloned().unwrap_or_default();
    let json: serde_json::Value = serde_json::from_str(&body).expect("cialo to JSON");
    assert_eq!(json["max_tokens"], 4096, "cialo: {body}");
    let _ = std::fs::remove_dir_all(&dir);
}

// ── Runda 16: skille ────────────────────────────────────────────────────────

/// Dwa skille w workspace: jeden poprawny, jeden z zepsutym nagłówkiem.
fn seed_skills(dir: &Path) {
    let raport = dir.join("skills").join("raport");
    std::fs::create_dir_all(&raport).unwrap();
    std::fs::write(
        raport.join("SKILL.md"),
        "---\nname: raport\ndescription: dzienny raport z postepu\nwhen: gdy trzeba podsumowac dzien\n---\nZawsze podaj trzy liczby.\n",
    )
    .unwrap();
    let zepsuty = dir.join("skills").join("zepsuty");
    std::fs::create_dir_all(&zepsuty).unwrap();
    std::fs::write(
        zepsuty.join("SKILL.md"),
        "---\nname: zepsuty\nto nie jest yaml\n---\ntresc\n",
    )
    .unwrap();
}

/// `ardntai skills` pokazuje listę z katalogiem źródłowym i znacznikiem
/// zepsutego nagłówka (ten sam format co modal `/skills`).
#[test]
fn skills_command_lists_discovered_skills_with_their_source() {
    let dir = temp_dir("skills-cli");
    seed_skills(&dir);
    let cfg_dir = dir.join("config");
    std::fs::create_dir_all(&cfg_dir).unwrap();
    let out = run_env(
        &dir,
        &["skills"],
        &[
            ("XDG_CONFIG_HOME", cfg_dir.to_str().unwrap()),
            ("ARNDTAI_APP_DIR", dir.join("app").to_str().unwrap()),
        ],
    );
    assert_eq!(out.code, 0, "stderr:\n{}", out.stderr);
    let text = &out.stdout;
    assert!(
        text.contains("Skille (2)"),
        "dwa skille na liscie:\n{}",
        text
    );
    assert!(text.contains("raport"), "{}", text);
    assert!(
        text.contains("dzienny raport z postepu"),
        "opis z naglowka:\n{}",
        text
    );
    assert!(
        text.contains("zrodlo: workspace"),
        "katalog zrodlowy musi byc widoczny:\n{}",
        text
    );
    assert!(
        text.contains("kiedy: gdy trzeba podsumowac dzien"),
        "pole when z naglowka:\n{}",
        text
    );
    assert!(
        text.contains("blad naglowka"),
        "zepsuty naglowek oznaczony, nie wywalony:\n{}",
        text
    );
    assert!(
        text.contains("Lista w promptcie: 1 pozycji"),
        "zepsuty nie wchodzi do listy w promptcie:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

const SKILL_ANSWER: &str =
    "{\"thought\":\"laduje skill\",\"tool\":\"skill.load\",\"args\":{\"name\":\"raport\"}}";
const SKILL_404_ANSWER: &str =
    "{\"thought\":\"zly skill\",\"tool\":\"skill.load\",\"args\":{\"name\":\"nie-ma\"}}";

/// Runda 17: `skill.load` przez MCP raportowal `0 bajtow`, bo klient czytal
/// tylko `size`/`bytes_written`. Ten test idzie prawdziwym perimetrem MCP
/// (bez `--no-mcp`) i patrzy na linie `[OBSERVE]`.
#[test]
fn skill_load_reports_the_real_byte_count_through_mcp() {
    let dir = temp_dir("skills-bytes");
    seed_skills(&dir);
    let (base, _hits) = fake_model(vec![SKILL_ANSWER.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &["run", "zrob raport", "--provider", "openai"],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    let expected = format!(
        "skill.load ok=true ({} bajtow)",
        "Zawsze podaj trzy liczby.".len()
    );
    assert!(
        out.stdout.contains(&expected),
        "licznik musi pokazac rozmiar tresci ({expected}):\n{}",
        out.stdout
    );
    assert!(
        !out.stdout.contains("skill.load ok=true (0 bajtow)"),
        "zero bajtow to objaw naprawionego bledu:\n{}",
        out.stdout
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// Lista skilli w promptcie systemowym, a treść — dopiero po `skill.load`.
/// Sprawdzane na lokalnym atrapie providera: dwa żądania, oba ciała.
#[test]
fn skill_list_and_loaded_content_reach_the_request() {
    let dir = temp_dir("skills-e2e");
    seed_skills(&dir);
    let (base, hits, bodies) =
        fake_model_capturing(vec![SKILL_ANSWER.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env(
        &dir,
        &[
            "run",
            "zrob raport",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert_eq!(
        hits.load(Ordering::SeqCst),
        2,
        "jedno wywolanie narzedzia + finish"
    );
    let bodies = bodies.lock().unwrap().clone();
    assert_eq!(bodies.len(), 2);
    assert!(
        bodies[0].contains("- raport: dzienny raport z postepu"),
        "lista `- nazwa: opis` musi byc w pierwszym zadaniu:\n{}",
        bodies[0]
    );
    assert!(
        !bodies[0].contains("Zawsze podaj trzy liczby."),
        "pelna tresc nie moze isc bez prosby:\n{}",
        bodies[0]
    );
    assert!(
        bodies[1].contains("Zawsze podaj trzy liczby."),
        "po skill.load tresc jest w zadaniu:\n{}",
        bodies[1]
    );
    let text = transcript(&dir);
    assert!(
        text.contains("\"tool\":\"skill.load\""),
        "wywolanie w transkrypcie:\n{}",
        text
    );
    assert!(
        text.contains("\"status\":\"DONE\""),
        "zadanie konczy sie czysto:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// `skill.load` poza listą to `NOT_FOUND` — bramka perimetru, nie crash.
#[test]
fn skill_load_outside_the_list_is_not_found() {
    let dir = temp_dir("skills-404");
    std::fs::create_dir_all(dir.join("skills")).unwrap();
    let (base, _hits) = fake_model(vec![
        SKILL_404_ANSWER.to_string(),
        FINISH_ANSWER.to_string(),
    ]);
    let out = run_env(
        &dir,
        &[
            "run",
            "sprobuj nie-ma",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    let text = transcript(&dir);
    assert!(
        text.contains("NOT_FOUND"),
        "brak skilla na liscie musi dac NOT_FOUND:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

// ── M1: utrata procesu w środku pracy (kill -9) ────────────────────────────
//
// Sygnał nie daje procesowi szansy na posprzątanie: ginie bufor, transakcja
// i perimetr. Kontrakt (`docs/contracts/events.md`) mówi, że krok `proposed`
// bez wyniku po wznowieniu jest `abandoned` i nie wykonuje się drugi raz,
// a krok `done` idzie z zapisanego wyniku. Do tej pory pilnowały tego testy
// jednostkowe; te dwa widzą to na prawdziwej binarce i prawdziwym SIGKILL.

/// Uruchamia binarkę jako dziecko (bez czekania), z tym samym czyszczeniem
/// środowiska co `run_env`, żeby żaden prawdziwy klucz nie wyciekł do testu.
fn spawn_bin(dir: &Path, args: &[&str], envs: &[(&str, &str)]) -> std::process::Child {
    let mut cmd = Command::new(bin_path());
    cmd.args(args)
        .current_dir(dir)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("OPENAI_API_KEY")
        .env_remove("ARNDTAI_API_KEY")
        .env_remove("ARNDTAI_BASE_URL")
        .env_remove("ARNDTAI_MODEL");
    for (key, value) in envs {
        cmd.env(key, value);
    }
    cmd.spawn().expect("binarka arndtai powinna sie uruchomic")
}

/// To samo co `run_env`, ale z limitem czasu: proces, który zawisł na
/// niepominiętym kroku, daje czytelny błąd zamiast wiszącego `cargo test`.
fn run_env_within(
    dir: &Path,
    args: &[&str],
    envs: &[(&str, &str)],
    limit: std::time::Duration,
) -> Out {
    let mut cmd = Command::new(bin_path());
    cmd.args(args)
        .current_dir(dir)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .env_remove("ANTHROPIC_API_KEY")
        .env_remove("OPENAI_API_KEY")
        .env_remove("ARNDTAI_API_KEY")
        .env_remove("ARNDTAI_BASE_URL")
        .env_remove("ARNDTAI_MODEL");
    for (key, value) in envs {
        cmd.env(key, value);
    }
    let mut child = cmd.spawn().expect("binarka arndtai powinna sie uruchomic");
    let started = std::time::Instant::now();
    loop {
        match child.try_wait().expect("try_wait") {
            Some(status) => {
                let mut stdout = String::new();
                let mut stderr = String::new();
                if let Some(mut pipe) = child.stdout.take() {
                    let _ = pipe.read_to_string(&mut stdout);
                }
                if let Some(mut pipe) = child.stderr.take() {
                    let _ = pipe.read_to_string(&mut stderr);
                }
                return Out {
                    stdout,
                    stderr,
                    code: status.code().unwrap_or(-1),
                };
            }
            None if started.elapsed() > limit => {
                let _ = child.kill();
                let _ = child.wait();
                panic!(
                    "proces nie skonczyl w {:?} — krok nie zostal pominiety",
                    limit
                );
            }
            None => std::thread::sleep(std::time::Duration::from_millis(20)),
        }
    }
}

/// Czeka, aż transkrypt sesji zawiera fragment. Panikuje po `timeout`, bo
/// test, który wisi, nie mówi nic o przyczynie.
fn wait_for_transcript(dir: &Path, needle: &str, timeout: std::time::Duration) {
    let started = std::time::Instant::now();
    loop {
        if transcript(dir).contains(needle) {
            return;
        }
        if started.elapsed() > timeout {
            panic!(
                "transkrypt nie zawiera {:?} po {:?}:\n{}",
                needle,
                timeout,
                transcript(dir)
            );
        }
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// Model, który odpowiada na pierwsze żądanie, a na drugie nie odpowiada
/// wcale — proces zostaje zablokowany na czytaniu odpowiedzi providera.
/// Tak wygląda prawdziwa utrata procesu w środku tury.
fn fake_model_then_hang(answer: String) -> String {
    let listener = TcpListener::bind("127.0.0.1:0").expect("wolny port na localhost");
    let addr = listener.local_addr().unwrap();
    std::thread::spawn(move || {
        if let Ok((mut stream, _)) = listener.accept() {
            let request = read_http_body(&mut stream);
            let (body, content_type) = sse_or_json(&request, &answer);
            let head = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                content_type,
                body.len()
            );
            let _ = stream.write_all(head.as_bytes());
            let _ = stream.write_all(body.as_bytes());
            let _ = stream.flush();
        }
        if let Ok((mut stream, _)) = listener.accept() {
            let _ = read_http_request(&mut stream);
            // Milczy do konca testu: proces czeka na odpowiedz, az go zabijemy.
            std::thread::sleep(std::time::Duration::from_secs(30));
            drop(stream);
        }
    });
    format!("http://{}", addr)
}

/// Krok `done` nie może wykonać się drugi raz po restarcie: plik zostaje
/// z jedną porcją treści, a krok wraca z zapisanego wyniku (`cached`).
#[test]
fn killing_the_process_while_the_model_thinks_does_not_repeat_the_step() {
    let dir = temp_dir("kill-model");
    let ws = dir.join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    let append = "{\"thought\":\"dopisuje\",\"tool\":\"fs.append\",\"args\":{\"path\":\"a.txt\",\"content\":\"raz\"}}";
    let base = fake_model_then_hang(append.to_string());
    let mut child = spawn_bin(
        &ws,
        &[
            "run",
            "dopisz raz",
            "--provider",
            "openai",
            "--no-mcp",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );

    wait_for_transcript(
        &ws,
        "\"kind\":\"tool_result\"",
        std::time::Duration::from_secs(10),
    );
    // Krok jest `done`, a proces czeka na drugą odpowiedź modelu — tu ginie.
    child.kill().expect("SIGKILL na dziecku");
    let _ = child.wait();
    assert_eq!(
        std::fs::read_to_string(ws.join("a.txt")).unwrap(),
        "raz",
        "efekt kroku jest zapisany przed zabiciem"
    );

    // Plik chowamy: gdyby wznowienie wykonało krok ponownie, `a.txt` powstałby
    // od nowa. To jedyny sposób, by odróżnić powtórkę od zapisanego wyniku.
    std::fs::rename(ws.join("a.txt"), ws.join("a.txt.bak")).unwrap();

    let (resume_base, _) = fake_model(vec![append.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env_within(
        &ws,
        &[
            "run",
            "dopisz raz",
            "--provider",
            "openai",
            "--no-mcp",
            "--resume",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", resume_base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(
        out.code, 0,
        "wznowienie ma się skończyć DONE, stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        !ws.join("a.txt").exists(),
        "krok `done` nie może wykonać efektu drugi raz (at-most-once):\n{}",
        transcript(&ws)
    );
    assert_eq!(
        std::fs::read_to_string(ws.join("a.txt.bak")).unwrap(),
        "raz",
        "efekt z pierwszego biegu zostaje nietknięty"
    );
    assert!(
        transcript(&ws).contains("\"kind\":\"tool_result_cached\""),
        "wznowienie ma wziąć wynik z zapisanego kroku:\n{}",
        transcript(&ws)
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// Ta sama próba przez perimetr MCP (ścieżka domyślna): serwer trzyma własną
/// bramkę na tej samej `state.db`, więc po SIGKILL wznowiony krok `done`
/// wraca z zapisanym wynikiem, a nie drugim efektem.
#[test]
fn mcp_resume_replays_a_done_step_without_reexecuting_it() {
    let dir = temp_dir("kill-model-mcp");
    let ws = dir.join("ws");
    std::fs::create_dir_all(&ws).unwrap();
    let append = "{\"thought\":\"dopisuje\",\"tool\":\"fs.append\",\"args\":{\"path\":\"a.txt\",\"content\":\"raz\"}}";
    let base = fake_model_then_hang(append.to_string());
    let mut child = spawn_bin(
        &ws,
        &["run", "dopisz raz", "--provider", "openai", "-q"],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    wait_for_transcript(
        &ws,
        "\"kind\":\"tool_result\"",
        std::time::Duration::from_secs(10),
    );
    child.kill().expect("SIGKILL na dziecku");
    let _ = child.wait();
    assert_eq!(
        std::fs::read_to_string(ws.join("a.txt")).unwrap(),
        "raz",
        "efekt kroku jest zapisany przed zabiciem"
    );
    std::fs::rename(ws.join("a.txt"), ws.join("a.txt.bak")).unwrap();

    let (resume_base, _) = fake_model(vec![append.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env_within(
        &ws,
        &[
            "run",
            "dopisz raz",
            "--provider",
            "openai",
            "--resume",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", resume_base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(
        out.code, 0,
        "wznowienie ma się skończyć DONE, stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        !ws.join("a.txt").exists(),
        "perimetr MCP nie może wykonać efektu drugi raz:\n{}",
        transcript(&ws)
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// Krok `proposed` bez wyniku po SIGKILL w środku narzędzia. Od T3 klasa
/// decyduje o wznowieniu: `notify.send` jest `non_idempotent`, więc krok
/// kończy się `unknown` (exit 3) bez drugiego otwarcia FIFO; `fs.read`
/// i `fs.write` wolno by było powtórzyć.
#[test]
fn killing_the_process_inside_a_non_idempotent_tool_reports_unknown() {
    let dir = temp_dir("kill-tool");
    let ws = dir.join("ws");
    std::fs::create_dir_all(ws.join(".agent").join("outbox")).unwrap();
    let fifo = ws.join(".agent").join("outbox").join("notifications.log");
    let made = Command::new("mkfifo")
        .arg(&fifo)
        .status()
        .expect("mkfifo powinien byc dostepny");
    assert!(made.success(), "mkfifo musi utworzyc fifo");

    let notify =
        "{\"thought\":\"powiadamiam\",\"tool\":\"notify.send\",\"args\":{\"message\":\"raz\"}}";
    let (base, _) = fake_model(vec![notify.to_string()]);
    let mut child = spawn_bin(
        &ws,
        &["run", "powiadom", "--provider", "openai", "--no-mcp", "-q"],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
    );
    wait_for_transcript(
        &ws,
        "\"kind\":\"tool_call\"",
        std::time::Duration::from_secs(10),
    );
    // Zaraz po `tool_call` notify blokuje się na FIFO; krok jest `proposed`.
    child.kill().expect("SIGKILL na dziecku");
    let _ = child.wait();

    let (resume_base, _) = fake_model(vec![notify.to_string(), FINISH_ANSWER.to_string()]);
    let out = run_env_within(
        &ws,
        &[
            "run",
            "powiadom",
            "--provider",
            "openai",
            "--no-mcp",
            "--resume",
            "-q",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", resume_base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    let both = format!("{}\n{}", out.stdout, out.stderr);
    assert_eq!(
        out.code, 3,
        "unknown to trzeci wynik, nie failed:\n{}",
        both
    );
    let text = transcript(&ws);
    assert!(
        text.contains("\"kind\":\"tool_result_unknown\""),
        "krok nieidempotentny po crashu ma byc unknown:\n{}",
        text
    );
    assert!(
        text.contains("crash_before_result") && text.contains("nie powtarzaj"),
        "unknown ma powod i zakaz powtorki:\n{}",
        text
    );
    assert!(
        !text.contains("\"kind\":\"tool_result\""),
        "zabity krok nie moze wykonac sie drugi raz:\n{}",
        text
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// Kontrakt eventow v2: kazde przejscie bramki zostawia `kind: "gate"` w JSONL.
#[test]
fn gate_stages_are_written_to_the_transcript() {
    let gate_dir = temp_dir("gates");
    let (gate_base, _) = fake_model(vec![
        r#"{"thought":"pisze","tool":"fs.write","args":{"path":"a.txt","content":"x"}}"#
            .to_string(),
        r#"{"thought":"gotowe","finish":"x zapisany"}"#.to_string(),
    ]);
    let out = run_env_within(
        &gate_dir,
        &[
            "run",
            "zapis a.txt",
            "-w",
            gate_dir.to_str().unwrap(),
            "--provider",
            "openai",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", gate_base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(
        out.code, 0,
        "stdout: {}\nstderr: {}",
        out.stdout, out.stderr
    );
    let text = transcript(&gate_dir);
    let mut stages = Vec::new();
    for line in text.lines() {
        let ev: serde_json::Value = serde_json::from_str(line).expect("linia JSON");
        if ev["kind"] == "gate" {
            stages.push(ev["data"]["stage"].as_str().unwrap_or("?").to_string());
        }
    }
    for want in [
        "RECEIVED",
        "PLANNING",
        "STEP_PROPOSED",
        "SCOPE_CHECK",
        "POLICY_CHECK",
        "EXECUTING",
        "OBSERVE",
        "STOP_CHECK",
    ] {
        assert!(
            stages.iter().any(|s| s == want),
            "brak etapu {want} w transkrypcie; sa: {stages:?}"
        );
    }
    let pos = |name: &str| stages.iter().position(|s| s == name).unwrap();
    assert!(
        pos("STEP_PROPOSED") < pos("POLICY_CHECK"),
        "kolejnosc: {stages:?}"
    );
    assert!(
        pos("POLICY_CHECK") < pos("EXECUTING"),
        "kolejnosc: {stages:?}"
    );
    assert!(pos("EXECUTING") < pos("OBSERVE"), "kolejnosc: {stages:?}");
    let _ = std::fs::remove_dir_all(&gate_dir);
}

/// Poziom `pro`/`ultra` dopisuje epizod do `.agent-memory/episodes.md`:
/// czas, status, kroki, narzedzia i tresc zadania. `lite` nie pisze nic
/// (spec 02: Lite = tylko raw + search).
#[test]
fn pro_memory_records_an_episode_and_lite_does_not() {
    let dir = temp_dir("episodes");
    let (base, _) = fake_model(vec![
        r#"{"thought":"pisze","tool":"fs.write","args":{"path":"a.txt","content":"x"}}"#
            .to_string(),
        r#"{"thought":"gotowe","finish":"a.txt zapisany"}"#.to_string(),
    ]);
    let out = run_env_within(
        &dir,
        &[
            "run",
            "zapis a.txt",
            "-w",
            dir.to_str().unwrap(),
            "--provider",
            "openai",
            "--memory",
            "pro",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(
        out.code, 0,
        "stdout: {}\nstderr: {}",
        out.stdout, out.stderr
    );
    let episodes = std::fs::read_to_string(dir.join(".agent-memory").join("episodes.md"))
        .expect("pro ma zapisac epizod");
    assert!(
        episodes.contains("zapis a.txt"),
        "epizod bez zadania: {episodes}"
    );
    assert!(episodes.contains("DONE"), "epizod bez statusu: {episodes}");

    let lite_dir = temp_dir("episodes-lite");
    let (lite_base, _) = fake_model(vec![
        r#"{"thought":"gotowe","finish":"nic nie robilem"}"#.to_string()
    ]);
    let lite = run_env_within(
        &lite_dir,
        &[
            "run",
            "nic",
            "-w",
            lite_dir.to_str().unwrap(),
            "--provider",
            "openai",
            "--memory",
            "lite",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", lite_base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(lite.code, 0, "stdout: {}", lite.stdout);
    assert!(
        !lite_dir.join(".agent-memory").join("episodes.md").exists(),
        "lite nie moze pisac epizodow"
    );
    let _ = std::fs::remove_dir_all(&dir);
    let _ = std::fs::remove_dir_all(&lite_dir);
}

/// Dwa writery na jednym workspace to cicha korupcja stanu (audyt ryzyka):
/// drugi przebieg musi odmowic, a smieciowy lock po crashu nie moze blokowac
/// na zawsze.
#[test]
fn a_live_lock_blocks_a_second_run_and_a_stale_one_does_not() {
    let lock_dir = temp_dir("lock");
    let agent_dir = lock_dir.join(".agent");
    std::fs::create_dir_all(&agent_dir).unwrap();
    let lock = agent_dir.join("run.lock");
    let me = std::process::id();
    std::fs::write(&lock, format!("{me}\n")).unwrap();

    let busy = run(
        &lock_dir,
        &["run", "write a.txt :: x", "-w", lock_dir.to_str().unwrap()],
    );
    assert_eq!(
        busy.code, 2,
        "stdout: {}\nstderr: {}",
        busy.stdout, busy.stderr
    );
    let text = format!("{}{}", busy.stdout, busy.stderr);
    assert!(
        text.contains("zajet") || text.contains("zajęt"),
        "brak komunikatu o locku: {text}"
    );
    assert!(
        !lock_dir.join("a.txt").exists(),
        "zablokowany przebieg nie moze pisac"
    );

    std::fs::write(&lock, "999999999\n").unwrap();
    let ok = run(
        &lock_dir,
        &["run", "write a.txt :: x", "-w", lock_dir.to_str().unwrap()],
    );
    assert_eq!(ok.code, 0, "stdout: {}\nstderr: {}", ok.stdout, ok.stderr);
    assert!(
        lock_dir.join("a.txt").exists(),
        "po smieciowym locku zadanie ma przejsc"
    );
    assert!(!lock.exists(), "lock musi byc zdjety po przebiegu");
    let _ = std::fs::remove_dir_all(&lock_dir);
}

/// Fakty: `ultra` dopytuje model po zadaniu i zapisuje trwale fakty;
/// `pro` bez `--facts` nie dopytuje (koszt), a powtorka nie duplikuje wiersza.
#[test]
fn ultra_memory_extracts_facts_and_does_not_duplicate_them() {
    let dir = temp_dir("facts");
    let (base, hits) = fake_model(vec![
        r#"{"thought":"pisze","tool":"fs.write","args":{"path":"a.txt","content":"x"}}"#
            .to_string(),
        r#"{"thought":"gotowe","finish":"a.txt zapisany"}"#.to_string(),
        r#"{"facts":["Kamil woli odpowiedzi po polsku.","Projekt ArndtAi trzyma kod w app/."]}"#
            .to_string(),
        r#"{"thought":"gotowe","finish":"a.txt zapisany"}"#.to_string(),
        r#"{"facts":["Kamil woli odpowiedzi po polsku."]}"#.to_string(),
    ]);
    let envs = [
        ("ARNDTAI_API_KEY", "test-key"),
        ("ARNDTAI_BASE_URL", base.as_str()),
    ];
    for _ in 0..2 {
        let out = run_env_within(
            &dir,
            &[
                "run",
                "zapis a.txt",
                "-w",
                dir.to_str().unwrap(),
                "--provider",
                "openai",
                "--memory",
                "ultra",
            ],
            &envs,
            std::time::Duration::from_secs(30),
        );
        assert_eq!(
            out.code, 0,
            "stdout: {}\nstderr: {}",
            out.stdout, out.stderr
        );
    }
    let facts = std::fs::read_to_string(dir.join(".agent-memory").join("facts.md"))
        .expect("ultra ma zapisac fakty");
    let polsku = facts.matches("Kamil woli odpowiedzi po polsku.").count();
    assert_eq!(polsku, 1, "duplikat faktu w pliku:\n{facts}");
    assert!(
        facts.contains("ArndtAi trzyma kod w app/"),
        "brak drugiego faktu:\n{facts}"
    );
    assert!(
        hits.load(Ordering::SeqCst) >= 4,
        "model ma byc pytany o fakty"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// `pro` bez `--facts` nie placi za ekstrakcje: model dostaje tylko zadanie.
#[test]
fn pro_memory_does_not_extract_facts_without_the_flag() {
    let dir = temp_dir("facts-pro");
    let (base, _) = fake_model(vec![r#"{"thought":"gotowe","finish":"nic"}"#.to_string()]);
    let out = run_env_within(
        &dir,
        &[
            "run",
            "nic",
            "-w",
            dir.to_str().unwrap(),
            "--provider",
            "openai",
            "--memory",
            "pro",
        ],
        &[
            ("ARNDTAI_API_KEY", "test-key"),
            ("ARNDTAI_BASE_URL", base.as_str()),
        ],
        std::time::Duration::from_secs(30),
    );
    assert_eq!(out.code, 0, "stdout: {}", out.stdout);
    assert!(
        !dir.join(".agent-memory").join("facts.md").exists(),
        "pro bez --facts nie moze pytac o fakty"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// `tick --run` uruchamia `action` jako sesję `worker-<reguła>-*` i nie czeka.
#[test]
fn tick_run_starts_a_worker_session_with_the_policy_prefix() {
    let dir = temp_dir("worker");
    let ws = dir.join("ws");
    std::fs::create_dir_all(ws.join("policies")).unwrap();
    std::fs::create_dir_all(ws.join(".agent").join("sessions")).unwrap();
    // Sesja z porażką, żeby reguła `session_failed` miała wyzwalacz.
    std::fs::write(
        ws.join(".agent").join("sessions").join("100.jsonl"),
        "{\"at\":100,\"kind\":\"summary\",\"data\":{\"status\":\"FAILED_ERROR\",\"denied\":0}}\n",
    )
    .unwrap();
    std::fs::write(
        ws.join("policies").join("failed.json"),
        r#"{"name":"failed","when":"session_failed","cooldown_hours":1,"action":"write w.txt :: worker","note":"padlo"}"#,
    )
    .unwrap();

    let out = run(&ws, &["tick", "--run"]);
    assert_eq!(
        out.code, 0,
        "stdout: {}\nstderr: {}",
        out.stdout, out.stderr
    );

    let mut worker: Option<std::path::PathBuf> = None;
    for _ in 0..100 {
        if let Some(found) = std::fs::read_dir(ws.join(".agent").join("sessions"))
            .unwrap()
            .flatten()
            .map(|e| e.path())
            .find(|p| {
                p.file_name()
                    .and_then(|n| n.to_str())
                    .map(|n| n.starts_with("worker-failed-"))
                    .unwrap_or(false)
            })
        {
            worker = Some(found);
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    let worker = worker.expect("ma powstac sesja worker-failed-*");
    // Plik powstaje przed zapisem pierwszej linii; na wolnym CI odczyt
    // od razu po `read_dir` bywa pusty. Czekamy na tresc, nie na plik.
    let raw = {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
        loop {
            let raw = std::fs::read_to_string(&worker).unwrap_or_default();
            if raw.contains("worker") {
                break raw;
            }
            assert!(
                std::time::Instant::now() <= deadline,
                "transkrypt workera pusty po 5 s: {:?}",
                worker
            );
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    };
    assert!(raw.contains("worker"), "transkrypt: {raw}");
    let _ = std::fs::remove_dir_all(&dir);
}

/// Eval gate: przypadek zgodny z oczekiwaniem daje exit 0, niezgodny exit 1.
#[test]
fn eval_reports_pass_and_fail_with_exit_codes() {
    let dir = temp_dir("eval-cli");
    let cases = dir.join("evals").join("cases");
    std::fs::create_dir_all(&cases).unwrap();
    std::fs::write(
        cases.join("dobry.json"),
        r#"{"name":"dobry","task":"write a.txt :: alfa","expect":{"a.txt":"alfa"}}"#,
    )
    .unwrap();
    let good = run(&dir, &["eval"]);
    assert_eq!(
        good.code, 0,
        "stdout: {}\nstderr: {}",
        good.stdout, good.stderr
    );
    assert!(
        good.stdout.contains("pass^1 = 1/1"),
        "stdout: {}",
        good.stdout
    );

    std::fs::write(
        cases.join("zly.json"),
        r#"{"name":"zly","task":"write a.txt :: alfa","expect":{"a.txt":"beta"}}"#,
    )
    .unwrap();
    let bad = run(&dir, &["eval"]);
    assert_eq!(
        bad.code, 1,
        "stdout: {}\nstderr: {}",
        bad.stdout, bad.stderr
    );
    assert!(bad.stdout.contains("FAIL zly"), "stdout: {}", bad.stdout);
    let _ = std::fs::remove_dir_all(&dir);
}

/// Bez przypadków bramka nie przechodzi (brak dowodu to nie dowód).
#[test]
fn eval_without_cases_fails() {
    let dir = temp_dir("eval-puste");
    std::fs::create_dir_all(dir.join("evals").join("cases")).unwrap();
    let out = run(&dir, &["eval"]);
    assert_eq!(out.code, 1);
    assert!(
        out.stderr.contains("brak dowodu") || out.stderr.contains("puste"),
        "stderr: {}",
        out.stderr
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// `--version` i `-V` musza wypisac wersje z Cargo.toml i skonczyc kodem 0,
/// zamiast potraktowac flage jak tresc zadania (tak bylo do 2026-11-19).
#[test]
fn version_flags_print_the_crate_version() {
    let dir = temp_dir("version");
    for flag in ["--version", "-V"] {
        let out = run(&dir, &[flag]);
        assert_eq!(out.code, 0, "{flag} stderr: {}", out.stderr);
        let text = format!("{}{}", out.stdout, out.stderr);
        assert!(
            text.contains(env!("CARGO_PKG_VERSION")),
            "{flag} ma pokazac wersje {}: {text}",
            env!("CARGO_PKG_VERSION")
        );
        assert!(
            !text.contains("Zadanie:"),
            "{flag} nie moze byc tresciа zadania: {text}"
        );
    }
    let _ = std::fs::remove_dir_all(&dir);
}

/// `--screenshot` to komenda, ktora Craft Anything uruchamia po kazdym
/// budowaniu: musi zapisac prawdziwy, niepusty PNG i skonczyc sie kodem 0
/// bez terminala i bez okna. Sprawdzamy tez, ze po zrzucie nie zostaje
/// jednorazowy workspace `.agent/screenshot-ws`.
#[test]
fn screenshot_option_writes_a_non_blank_png() {
    let dir = temp_dir("screenshot");
    let out = run(&dir, &["--screenshot", "ekran.png"]);
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);

    let bytes = std::fs::read(dir.join("ekran.png")).expect("zrzut powinien powstac");
    assert_eq!(
        &bytes[..8],
        &[0x89, b'P', b'N', b'G', 0x0d, 0x0a, 0x1a, 0x0a]
    );
    let width = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
    let height = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
    assert_eq!(
        (width, height),
        (960, 608),
        "domyslny kadr to 120x38 znakow"
    );
    assert!(bytes.len() > 10_000, "zrzut nie moze byc pusty");

    assert!(
        !dir.join(".agent").join("screenshot-ws").exists(),
        "workspace zrzutu ma byc usuniety"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T4: probe stosuje Landlock na cwd i probuje otworzyc podana sciezke.
/// Kod 0 = dozwolone, 3 = odmowa jadra, 77 = brak Landlock w jadrze.
/// Testy akceptacyjne przechodza na maszynie z ABI >= 1; na jadrze bez
/// Landlock kazdy z nich konczy sie czytelnym SKIP-em, nie falszywym PASS.
const NO_LANDLOCK: i32 = 77;

fn skip_without_landlock(out: &Out, name: &str) -> bool {
    if out.code == NO_LANDLOCK {
        eprintln!("SKIP {name}: jadro bez Landlock (probe zwrocil 77)");
        return true;
    }
    false
}

#[test]
fn sandbox_probe_allows_a_file_in_the_workspace() {
    let dir = temp_dir("sandbox-allow");
    std::fs::write(dir.join("w.txt"), "ok").unwrap();
    let out = run(&dir, &["sandbox-probe", "w.txt"]);
    if skip_without_landlock(&out, "sandbox_probe_allows_a_file_in_the_workspace") {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);
    // G34 obiecuje rw: probe robi create+write+unlink w workspace, więc po
    // sukcesie nie ma prawa zostać plik kontrolny.
    let leftovers: Vec<String> = std::fs::read_dir(&dir)
        .unwrap()
        .filter_map(|e| e.ok())
        .filter_map(|e| e.file_name().into_string().ok())
        .filter(|n| n.starts_with(".sandbox-probe-"))
        .collect();
    assert!(
        leftovers.is_empty(),
        "probe zostawil pliki kontrolne: {:?}",
        leftovers
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn sandbox_probe_reports_a_missing_file_as_4() {
    let dir = temp_dir("sandbox-missing");
    let out = run(&dir, &["sandbox-probe", "nie-ma.txt"]);
    if skip_without_landlock(&out, "sandbox_probe_reports_a_missing_file_as_4") {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 4, "stderr: {} stdout: {}", out.stderr, out.stdout);
    assert!(out.stderr.contains("not found"), "stderr: {}", out.stderr);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn sandbox_probe_reports_other_io_errors_as_5() {
    let dir = temp_dir("sandbox-io");
    std::fs::write(dir.join("w.txt"), "ok").unwrap();
    // ENOTDIR: komponent sciezki jest plikiem, nie katalogiem.
    let out = run(&dir, &["sandbox-probe", "w.txt/x"]);
    if skip_without_landlock(&out, "sandbox_probe_reports_other_io_errors_as_5") {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 5, "stderr: {} stdout: {}", out.stderr, out.stdout);
    assert!(out.stderr.contains("io error"), "stderr: {}", out.stderr);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn mcp_refuses_home_and_root_workspace() {
    let dir = temp_dir("sandbox-ws");
    let root = run(&dir, &["mcp", "-w", "/"]);
    assert_eq!(root.code, 2, "stderr: {}", root.stderr);
    assert!(
        root.stderr.contains("niedozwolony workspace")
            && root.stderr.contains("katalogiem systemowym"),
        "stderr: {}",
        root.stderr
    );

    for bad in ["/etc/ssl", "/usr/lib"] {
        let out = run(&dir, &["mcp", "-w", bad]);
        assert_eq!(out.code, 2, "{} -> stderr: {}", bad, out.stderr);
        assert!(
            out.stderr.contains("katalogiem systemowym"),
            "{} -> stderr: {}",
            bad,
            out.stderr
        );
    }
    // Pozytyw: zwykly katalog projektu w /tmp ma byc przyjety (0 albo SKIP 77).
    let ok = run(&dir, &["mcp", "-w", dir.to_str().unwrap()]);
    if !skip_without_landlock(&ok, "mcp_refuses_home_and_root_workspace (pozytyw)") {
        assert_eq!(ok.code, 0, "stderr: {}", ok.stderr);
        assert!(ok.stderr.contains("Landlock ABI"), "stderr: {}", ok.stderr);
    }

    if let Ok(home) = std::env::var("HOME") {
        if !home.trim().is_empty() {
            let out = run(&dir, &["mcp", "-w", &home]);
            assert_eq!(out.code, 2, "stderr: {}", out.stderr);
            assert!(
                out.stderr.contains("niedozwolony workspace")
                    && out.stderr.contains("katalogiem domowym"),
                "stderr: {}",
                out.stderr
            );
            // Probe ma te sama bramke: cwd = $HOME to tez odmowa (exit 2).
            let home_dir = std::path::Path::new(&home);
            if home_dir.is_dir() {
                let probe = run(home_dir, &["sandbox-probe", "x"]);
                assert_eq!(probe.code, 2, "stderr: {}", probe.stderr);
                assert!(probe.stderr.contains("katalogiem domowym"));
            }
        }
    }
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn mcp_creates_a_missing_workspace_and_starts() {
    let dir = temp_dir("sandbox-mkws");
    let ws = dir.join("nowy");
    let out = run(&dir, &["mcp", "-w", ws.to_str().unwrap()]);
    assert!(ws.is_dir(), "mcp ma utworzyc brakujacy workspace");
    if skip_without_landlock(&out, "mcp_creates_a_missing_workspace_and_starts") {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);
    assert!(
        out.stderr.contains("Landlock ABI"),
        "stderr: {}",
        out.stderr
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn sandbox_probe_denies_etc_hostname() {
    let dir = temp_dir("sandbox-etc");
    let out = run(&dir, &["sandbox-probe", "/etc/hostname"]);
    if skip_without_landlock(&out, "sandbox_probe_denies_etc_hostname") {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 3, "stderr: {} stdout: {}", out.stderr, out.stdout);
    assert!(out.stderr.contains("denied"), "stderr: {}", out.stderr);
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn sandbox_probe_denies_a_symlink_pointing_outside_the_workspace() {
    let dir = temp_dir("sandbox-symlink");
    let link = dir.join("link");
    std::os::unix::fs::symlink("/etc/hostname", &link).unwrap();
    let out = run(&dir, &["sandbox-probe", "link"]);
    if skip_without_landlock(
        &out,
        "sandbox_probe_denies_a_symlink_pointing_outside_the_workspace",
    ) {
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert_eq!(out.code, 3, "stderr: {} stdout: {}", out.stderr, out.stdout);
    assert!(out.stderr.contains("denied"), "stderr: {}", out.stderr);
    let _ = std::fs::remove_dir_all(&dir);
}

/// Rozmiar kadru z argumentu (`83x38`) i blad bez sciezki — oba wchodza przez
/// to samo wejscie CLI, wiec testuja `size_arg` oraz kod wyjscia 2.
#[test]
fn screenshot_option_takes_a_custom_size_and_rejects_a_missing_path() {
    let dir = temp_dir("screenshot-size");
    let out = run(&dir, &["--screenshot", "waski.png", "83x38"]);
    assert_eq!(out.code, 0, "stderr: {}", out.stderr);

    let bytes = std::fs::read(dir.join("waski.png")).expect("zrzut powinien powstac");
    let width = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
    let height = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
    assert_eq!(
        (width, height),
        (83 * 8, 38 * 16),
        "83 kolumny x 38 wierszy"
    );

    let missing = run(&dir, &["--screenshot"]);
    assert_eq!(missing.code, 2, "brak sciezki to blad uzycia");
    assert!(
        missing.stderr.contains("wymaga sciezki"),
        "stderr: {}",
        missing.stderr
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T3 (#5): `mcp --stateless` to prawdziwy proces bez `store` — narzedzie
/// dziala, powtorka `step_id` nie jest deduplikowana (to rola hosta), a
/// `.agent/state.db` nie powstaje. Na jadrze bez Landlocka test jest SKIP.
#[test]
fn mcp_stateless_executes_without_creating_a_state_database() {
    use std::process::Stdio;

    let dir = temp_dir("mcp-stateless");
    let mut child = Command::new(bin_path())
        .args(["mcp", "--stateless", "-w", dir.to_str().unwrap()])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("serwer mcp powinien wystartowac");
    let requests = [
        r#"{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}"#.to_string(),
        r#"{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"fs.write","arguments":{"path":"a.txt","content":"pierwszy"},"task_id":"t1","session_id":"s1","step_id":1}}"#.to_string(),
        // Ten sam `step_id`: bez stanu perimetr nie ma czym rozpoznac replayu.
        r#"{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"fs.write","arguments":{"path":"a.txt","content":"drugi"},"task_id":"t1","session_id":"s1","step_id":1}}"#.to_string(),
        // Notify pisze outbox (efekt narzedzia) — to jeszcze nie stan perimetru.
        r#"{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"notify.send","arguments":{"message":"hej"},"task_id":"t1","session_id":"s1","step_id":2}}"#.to_string(),
        r#"{"jsonrpc":"2.0","id":5,"method":"shutdown","params":{}}"#.to_string(),
    ];
    {
        let stdin = child.stdin.as_mut().expect("stdin serwera");
        for request in &requests {
            writeln!(stdin, "{}", request).expect("zapis do serwera mcp");
        }
    }
    drop(child.stdin.take());
    let out = child.wait_with_output().expect("serwer mcp konczy sie");
    let stderr = String::from_utf8_lossy(&out.stderr);
    if out.status.code() == Some(NO_LANDLOCK) {
        eprintln!(
            "SKIP mcp_stateless_executes_without_creating_a_state_database: jadro bez Landlocka"
        );
        let _ = std::fs::remove_dir_all(&dir);
        return;
    }
    assert!(
        out.status.success(),
        "exit={:?} stderr: {}",
        out.status.code(),
        stderr
    );
    let stdout = String::from_utf8_lossy(&out.stdout);
    assert_eq!(
        stdout.matches("\"isError\":false").count(),
        3,
        "dwa zapisy z tym samym step_id i notify musza dojsc do narzedzia: {}",
        stdout
    );
    assert_eq!(
        std::fs::read_to_string(dir.join("a.txt")).unwrap(),
        "drugi",
        "stateless wykonuje kazde wywolanie; dedup nalezy do jedynego writera"
    );
    assert!(
        dir.join(".agent")
            .join("outbox")
            .join("notifications.log")
            .exists(),
        "outbox to efekt notify, nie stan perimetru"
    );
    assert!(
        !dir.join(".agent").join("state.db").exists(),
        "--stateless nie moze utworzyc .agent/state.db ani zadnych wierszy"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T3 (#5): `UNKNOWN` to trzeci wynik, nie `FAILED_*` — CLI wychodzi kodem 3
/// (jak host Pythona), a zwykla porazka nadal kodem 1.
#[test]
fn unknown_status_exits_with_3_and_failed_stays_1() {
    let dir = temp_dir("exit-unknown");
    std::fs::create_dir_all(dir.join(".agent").join("outbox").join("notifications.log")).unwrap();
    let unknown = run(
        &dir,
        &["run", "notify hej", "--provider", "mock", "--no-mcp"],
    );
    assert_eq!(
        unknown.code, 3,
        "stdout:\n{}\nstderr:\n{}",
        unknown.stdout, unknown.stderr
    );
    assert!(
        unknown.stdout.contains("Status: UNKNOWN"),
        "stdout musi nazwac trzeci wynik:\n{}",
        unknown.stdout
    );
    assert!(
        unknown.stdout.contains("nie powtarzaj"),
        "powod musi mowic modelowi, czego nie robic:\n{}",
        unknown.stdout
    );

    let failed_dir = temp_dir("exit-failed");
    let failed = run(
        &failed_dir,
        &[
            "run",
            "read ../a; read ../b; read ../c",
            "--provider",
            "mock",
            "--no-mcp",
        ],
    );
    assert_eq!(
        failed.code, 1,
        "trzy odmowy to FAILED_STALLED, nie UNKNOWN:\n{}\n{}",
        failed.stdout, failed.stderr
    );
    assert!(failed.stdout.contains("FAILED_STALLED"));
    let _ = std::fs::remove_dir_all(&dir);
    let _ = std::fs::remove_dir_all(&failed_dir);
}

/// T8b: `tui --host` na atrapie hosta. Brak TTY => tryb liniowy: spawn,
/// jedno zadanie, `summary` i EOF. Test pilnuje, że nie ma paniki i że
/// zadanie naprawdę poszło na stdin hosta (atrapa odsyła je jako `task`).
#[test]
fn tui_host_mode_runs_a_fake_host_to_eof_without_panic() {
    let dir = temp_dir("tui-host-fake");
    let script = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("fake_host.py");
    let cmd = format!("python3 {}", script.display());
    let out = run_env(
        &dir,
        &["tui", "--host", "--host-cmd", &cmd, "write a.txt :: alfa"],
        &[],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        out.stdout.contains("zadanie: write a.txt :: alfa"),
        "atrapa musi odeslac zadanie z stdin:\n{}",
        out.stdout
    );
    assert!(
        out.stdout.contains("status: DONE"),
        "summary hosta musi dojsc do CLI:\n{}",
        out.stdout
    );
    assert!(out.stderr.contains("host: python3"), "{}", out.stderr);
    assert!(
        !out.stderr.contains("panicked"),
        "tryb hosta nie moze panikowac na EOF:\n{}",
        out.stderr
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T8b: `ARNDTAI_HOST_CMD` działa bez `--host-cmd` (i nie wymaga dwóch flag).
#[test]
fn tui_host_mode_uses_the_ardntai_host_cmd_env() {
    let dir = temp_dir("tui-host-env");
    let script = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("fake_host.py");
    let cmd = format!("python3 {}", script.display());
    let out = run_env(
        &dir,
        &["tui", "--host", "read a.txt"],
        &[("ARNDTAI_HOST_CMD", &cmd)],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        out.stdout.contains("zadanie: read a.txt"),
        "env musi wskazac atrape hosta:\n{}",
        out.stdout
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T8b: realny host Pythona (offline, mock) musi przyjąć całe argv:
/// `--provider mock`, `--stdin-tasks`, `--max-steps 3` i zadanie ze stdin.
#[test]
fn tui_host_mode_runs_the_real_python_host_with_host_args() {
    let dir = temp_dir("tui-host-real");
    let script = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("katalog repo")
        .join("host")
        .join("run.py");
    let cmd = format!("python3 {}", script.display());
    let out = run_env(
        &dir,
        &[
            "tui",
            "--host",
            "--provider",
            "mock",
            "--steps",
            "3",
            "write a.txt :: alfa; read a.txt",
        ],
        &[("ARNDTAI_HOST_CMD", &cmd)],
    );
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        out.stdout
            .contains("zadanie: write a.txt :: alfa; read a.txt"),
        "host musi przyjac zadanie ze stdin:\n{}",
        out.stdout
    );
    assert!(
        out.stdout.contains("status: DONE (kroki 2, narzedzia 2)"),
        "host ma wykonac plan mock w dwoch krokach:\n{}",
        out.stdout
    );
    assert_eq!(
        std::fs::read_to_string(dir.join("a.txt")).unwrap_or_default(),
        "alfa",
        "efekt hosta ma byc na dysku"
    );
    for arg in [
        "--json-events",
        "--stdin-tasks",
        "--provider mock",
        "--max-steps 3",
    ] {
        assert!(
            out.stderr.contains(arg),
            "argv hosta musi zawierac {}:\n{}",
            arg,
            out.stderr
        );
    }
    let _ = std::fs::remove_dir_all(&dir);
}

/// T8b: `--host-cmd` bez `--host` włącza tryb hosta (jedna flaga wystarczy).
#[test]
fn tui_host_cmd_implies_host_mode() {
    let dir = temp_dir("tui-host-implies");
    let script = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests")
        .join("fixtures")
        .join("fake_host.py");
    let cmd = format!("python3 {}", script.display());
    let out = run_env(&dir, &["tui", "--host-cmd", &cmd, "read a.txt"], &[]);
    assert_eq!(
        out.code, 0,
        "stdout:\n{}\nstderr:\n{}",
        out.stdout, out.stderr
    );
    assert!(
        out.stdout.contains("zadanie: read a.txt"),
        "--host-cmd musi sam wlaczyc tryb hosta:\n{}",
        out.stdout
    );
    let _ = std::fs::remove_dir_all(&dir);
}

/// T8b: brak python3/hosta to czytelny komunikat i exit 2, nie panic.
#[test]
fn tui_host_mode_without_host_is_a_readable_error() {
    let dir = temp_dir("tui-host-missing");
    let out = run_env(
        &dir,
        &[
            "tui",
            "--host",
            "--host-cmd",
            "/nonexistent/ardntai-host-t8b",
            "cokolwiek",
        ],
        &[],
    );
    assert_eq!(out.code, 2, "stderr:\n{}", out.stderr);
    assert!(
        out.stderr.contains("nie mozna uruchomic hosta"),
        "komunikat musi mowic, ze host nie wystartowal:\n{}",
        out.stderr
    );
    assert!(
        out.stderr.contains("ARNDTAI_HOST_CMD"),
        "komunikat wskazuje, jak nadpisac komende:\n{}",
        out.stderr
    );
    assert!(
        !out.stderr.contains("panicked"),
        "brak hosta nie moze panikowac:\n{}",
        out.stderr
    );
    let _ = std::fs::remove_dir_all(&dir);
}
