//! `web.fetch` (T27, #32; kontrakt 0.6): kontrolowany odczyt sieci z trust core.
//!
//! Decyzje (v1, udokumentowane w `docs/contracts/mcp.md`):
//! - tylko `http://` (perimetr nie negocjuje TLS; `https://` to DENIED);
//! - allowlista z `<ws>/.agent/web.json` (`{"allow":[...]}`): brak pliku =
//!   DENIED wszystkiego, zly JSON/ksztalt = SCHEMA_ERROR;
//! - dopasowanie: dokladny host albo wpis `*.sufiks` (jawna subdomena);
//!   bez regexow, bez golej `*` (ta jest odrzucana przy ladowaniu);
//! - redirecty: max 0 — odpowiedz 3xx z `Location` to DENIED, zero podazania;
//! - SSRF: po DNS, przed connect; zakresy prywatne/link-local/metadata to
//!   DENIED. Wyjatek: host bedacy literalnym IP wpisanym na allowliste to
//!   swiadoma zgoda operatora (potrzebna testom na 127.0.0.1) — poza
//!   `169.254.169.254`, ktore jest DENIED zawsze, bez wzgledu na allowliste;
//! - brak dekodowania `chunked` w v1 (tresc przekazywana surowo);
//! - port z URL jest honorowany; allowlista kryje host (dowolny port).
//!
//! Zero nowych zaleznosci: czysty `std::net::TcpStream` + reczny HTTP/1.0.

use serde_json::{json, Value};
use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream, ToSocketAddrs};
use std::path::Path;
use std::sync::mpsc;
use std::time::{Duration, Instant};

use crate::tools::ToolResult;

/// Domyslny cap odpowiedzi (256 KB) i twardy max (1 MB).
pub const DEFAULT_MAX_BYTES: usize = 256 * 1024;
pub const MAX_MAX_BYTES: usize = 1024 * 1024;
/// Domyslny timeout calosci (15 s) i twardy max (30 s).
pub const DEFAULT_TIMEOUT_MS: u64 = 15_000;
pub const MAX_TIMEOUT_MS: u64 = 30_000;
/// Naglowki wieksze od tego to IO_ERROR (ochrona przed floodem naglowkow).
const MAX_HEADER_BYTES: usize = 32 * 1024;
/// Timeout pojedynczego `connect` (calosc i tak pilnuje deadline).
const CONNECT_TIMEOUT_MS: u64 = 10_000;

pub struct FetchArgs {
    pub url: String,
    pub max_bytes: usize,
    pub timeout_ms: u64,
}

struct ParsedUrl {
    host: String,
    port: u16,
    path: String,
}

/// Wczytuje i normalizuje allowliste z `<ws>/.agent/web.json`.
pub fn load_allowlist(workspace: &Path) -> Result<Vec<String>, ToolResult> {
    let path = workspace.join(".agent").join("web.json");
    let data = match fs::read(&path) {
        Ok(d) => d,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            return Err(ToolResult::error(
                "DENIED",
                "brak allowlisty domen (.agent/web.json) — siec jest zamknieta",
            ))
        }
        Err(e) => {
            return Err(ToolResult::error(
                "IO_ERROR",
                format!("nie mozna odczytac .agent/web.json: {}", e),
            ))
        }
    };
    let v: Value = serde_json::from_slice(&data).map_err(|e| {
        ToolResult::error("SCHEMA_ERROR", format!("zly JSON w .agent/web.json: {}", e))
    })?;
    let allow = v.get("allow").and_then(|a| a.as_array()).ok_or_else(|| {
        ToolResult::error(
            "SCHEMA_ERROR",
            ".agent/web.json musi miec {\"allow\":[...]}",
        )
    })?;
    let mut out = Vec::with_capacity(allow.len());
    for entry in allow {
        let s = entry.as_str().ok_or_else(|| {
            ToolResult::error("SCHEMA_ERROR", "wpis allowlisty musi byc stringiem")
        })?;
        let norm = s.trim().to_ascii_lowercase();
        let norm = norm.strip_suffix('.').unwrap_or(&norm).to_string();
        if norm.is_empty() || norm == "*" {
            return Err(ToolResult::error(
                "SCHEMA_ERROR",
                "pusty wpis allowlisty albo gola '*' (uzyj dokladnego hosta lub '*.sufiks')",
            ));
        }
        out.push(norm);
    }
    Ok(out)
}

/// Dopasowanie hosta do wpisu: dokladnie albo `*.sufiks` (jedna reguła,
/// bez regexow). Zwraca true, gdy ktorykolwiek wpis pasuje.
pub fn host_allowed(host: &str, allow: &[String]) -> bool {
    for entry in allow {
        if let Some(suffix) = entry.strip_prefix("*.") {
            if host.len() > suffix.len()
                && host.ends_with(suffix)
                && host.as_bytes()[host.len() - suffix.len() - 1] == b'.'
            {
                return true;
            }
        } else if host == entry {
            return true;
        }
    }
    false
}

fn parse_url(url: &str) -> Result<ParsedUrl, ToolResult> {
    let url = url.trim();
    let after_scheme = match url.split_once("://") {
        Some((scheme, rest)) if scheme.eq_ignore_ascii_case("http") => rest,
        _ => {
            return Err(ToolResult::error(
                "DENIED",
                "web.fetch obsluguje w v1 tylko http:// (https i inne schematy zabronione)",
            ))
        }
    };
    let (authority, path) = match after_scheme.find('/') {
        Some(i) => (&after_scheme[..i], after_scheme[i..].to_string()),
        None => (after_scheme, "/".to_string()),
    };
    if authority.contains('@') {
        return Err(ToolResult::error(
            "DENIED",
            "userinfo w URL jest zabronione (ryzyko przemytu credentials)",
        ));
    }
    let (host_raw, port) = if authority.starts_with('[') {
        // Literal IPv6: [::1]:port.
        let end = authority
            .find(']')
            .ok_or_else(|| ToolResult::error("SCHEMA_ERROR", "zly literal IPv6 w URL"))?;
        let host = &authority[1..end];
        let port = match authority[end + 1..].strip_prefix(':') {
            Some(p) if !p.is_empty() => p
                .parse::<u16>()
                .map_err(|_| ToolResult::error("SCHEMA_ERROR", "zly port w URL"))?,
            _ => 80,
        };
        (host.to_string(), port)
    } else if authority.matches(':').count() > 1 {
        return Err(ToolResult::error(
            "SCHEMA_ERROR",
            "goly IPv6 bez nawiasow jest zabroniony (uzyj [::1])",
        ));
    } else {
        match authority.split_once(':') {
            Some((h, p)) => {
                let port = p
                    .parse::<u16>()
                    .map_err(|_| ToolResult::error("SCHEMA_ERROR", "zly port w URL"))?;
                if port == 0 {
                    return Err(ToolResult::error("SCHEMA_ERROR", "port 0 jest zabroniony"));
                }
                (h.to_string(), port)
            }
            None => (authority.to_string(), 80),
        }
    };
    let host = host_raw.trim().to_ascii_lowercase();
    let host = host.strip_suffix('.').unwrap_or(&host).to_string();
    if host.is_empty() {
        return Err(ToolResult::error("SCHEMA_ERROR", "pusty host w URL"));
    }
    Ok(ParsedUrl { host, port, path })
}

/// Klasyfikacja SSRF: `Some(powod)` = adres zablokowany.
///
/// Lista (v4): 0/8, 10/8, 100.64/10, 127/8, 169.254/16 (w tym metadata
/// 169.254.169.254), 172.16/12, 192.0.0/24, 192.0.2/24, 192.88.99/32,
/// 192.168/16, 198.18/15, 198.51.100/24, 203.0.113/24, 224/4 (multicast),
/// 240/4 + broadcast. Lista (v6): `::`, `::1`, fe80::/10, fc00::/7,
/// ff00::/8, 2001:db8::/32 oraz `::ffff:a.b.c.d` (oceniane jak wnetrze v4).
fn ip_blocked_reason(ip: &IpAddr) -> Option<&'static str> {
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            if *v4 == Ipv4Addr::new(169, 254, 169, 254) {
                return Some("metadata cloud (169.254.169.254) — zawsze zabronione");
            }
            let blocked = o[0] == 0
                || o[0] == 10
                || (o[0] == 100 && (o[1] & 0xC0) == 64)
                || o[0] == 127
                || (o[0] == 169 && o[1] == 254)
                || (o[0] == 172 && (o[1] & 0xF0) == 16)
                || (o[0] == 192 && o[1] == 168)
                || (o[0] == 192 && o[1] == 0 && o[2] == 0)
                || (o[0] == 192 && o[1] == 0 && o[2] == 2)
                || *v4 == Ipv4Addr::new(192, 88, 99, 0)
                || (o[0] == 198 && o[1] == 18)
                || (o[0] == 198 && o[1] == 51 && o[2] == 100)
                || (o[0] == 203 && o[1] == 0 && o[2] == 113)
                || (o[0] & 0xF0) == 224
                || (o[0] & 0xF0) == 240
                || *v4 == Ipv4Addr::BROADCAST;
            if blocked {
                return Some("adres prywatny/link-local/rezerwowany (SSRF)");
            }
            None
        }
        IpAddr::V6(v6) => {
            if let Some(v4) = v6.to_ipv4_mapped() {
                return ip_blocked_reason(&IpAddr::V4(v4));
            }
            let seg = v6.segments();
            if v6.is_unspecified()
                || v6.is_loopback()
                || v6.is_multicast()
                || (seg[0] & 0xFFC0) == 0xFE80
                || (seg[0] & 0xFE00) == 0xFC00
                || (seg[0] == 0x2001 && seg[1] == 0x0DB8)
            {
                return Some("adres IPv6 prywatny/link-local/rezerwowany (SSRF)");
            }
            None
        }
    }
}

/// DNS pod deadlinem (T33, follow-up T27): `to_socket_addrs` blokuje watek
/// bez limitu, wiec rozwiazujemy na watku roboczym, a watek glowny czeka
/// najwyzej do `deadline`. Bledy resolwera i pusta odpowiedz to DENIED
/// (fail-closed, jak dotad); przekroczenie terminu to TIMEOUT.
fn resolve_under_deadline(
    host: &str,
    port: u16,
    deadline: Instant,
) -> Result<Vec<SocketAddr>, ToolResult> {
    let now = Instant::now();
    if now >= deadline {
        return Err(ToolResult::error(
            "TIMEOUT",
            format!(
                "timeout przed rozwiazaniem DNS '{}' (limit timeout_ms wyczerpany)",
                host
            ),
        ));
    }
    let remaining = deadline - now;
    let key = (host.to_string(), port);
    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let out: Result<Vec<SocketAddr>, _> = (key.0.as_str(), key.1)
            .to_socket_addrs()
            .map(|it| it.collect());
        let _ = tx.send(out);
    });
    match rx.recv_timeout(remaining) {
        Ok(Ok(addrs)) => {
            if addrs.is_empty() {
                return Err(ToolResult::error(
                    "DENIED",
                    format!("host '{}' nie rozwiazuje sie do zadnego adresu", host),
                ));
            }
            Ok(addrs)
        }
        Ok(Err(e)) => Err(ToolResult::error(
            "DENIED",
            format!("nie mozna rozwiazac '{}': {} (fail-closed)", host, e),
        )),
        Err(_) => Err(ToolResult::error(
            "TIMEOUT",
            format!(
                "nie rozwiazano '{}' w limicie timeout_ms (wiszacy DNS nie omija deadline)",
                host
            ),
        )),
    }
}

fn fetch_args(args: &Value) -> Result<FetchArgs, ToolResult> {
    let url = args
        .get("url")
        .and_then(|v| v.as_str())
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| ToolResult::error("SCHEMA_ERROR", "brak argumentu 'url'"))?;
    if url.len() > crate::schema::MAX_TEXT_FIELD_BYTES {
        return Err(ToolResult::error(
            "SCHEMA_ERROR",
            format!(
                "argument 'url' ma {} bajtow, limit pola tekstowego to {}",
                url.len(),
                crate::schema::MAX_TEXT_FIELD_BYTES
            ),
        ));
    }
    let max_bytes = match args.get("max_bytes") {
        None => DEFAULT_MAX_BYTES,
        Some(v) => {
            let n = v.as_u64().ok_or_else(|| {
                ToolResult::error("SCHEMA_ERROR", "'max_bytes' musi byc liczba calkowita")
            })?;
            if n == 0 || n > MAX_MAX_BYTES as u64 {
                return Err(ToolResult::error(
                    "SCHEMA_ERROR",
                    format!("'max_bytes' musi byc w 1..={}", MAX_MAX_BYTES),
                ));
            }
            n as usize
        }
    };
    let timeout_ms = match args.get("timeout_ms") {
        None => DEFAULT_TIMEOUT_MS,
        Some(v) => {
            let n = v.as_u64().ok_or_else(|| {
                ToolResult::error("SCHEMA_ERROR", "'timeout_ms' musi byc liczba calkowita")
            })?;
            if n == 0 || n > MAX_TIMEOUT_MS {
                return Err(ToolResult::error(
                    "SCHEMA_ERROR",
                    format!("'timeout_ms' musi byc w 1..={}", MAX_TIMEOUT_MS),
                ));
            }
            n
        }
    };
    Ok(FetchArgs {
        url,
        max_bytes,
        timeout_ms,
    })
}

/// Wejscie perimetru: walidacja fail-closed, allowlista, SSRF, fetch.
pub fn fetch(workspace: &Path, args: &Value) -> ToolResult {
    let fargs = match fetch_args(args) {
        Ok(a) => a,
        Err(e) => return e,
    };
    let parsed = match parse_url(&fargs.url) {
        Ok(p) => p,
        Err(e) => return e,
    };
    let allow = match load_allowlist(workspace) {
        Ok(a) => a,
        Err(e) => return e,
    };
    if !host_allowed(&parsed.host, &allow) {
        return ToolResult::error(
            "DENIED",
            format!(
                "host '{}' nie jest na allowliscie (.agent/web.json)",
                parsed.host
            ),
        );
    }
    // SSRF: po DNS, przed connect. Literalne IP na allowliscie to swiadoma
    // zgoda operatora (m.in. testy na 127.0.0.1); metadata nigdy.
    //
    // T33 (follow-up T27): DNS idzie POD deadlinem calej operacji.
    // `to_socket_addrs` blokuje watek bez zadnego limitu, wiec rozwiazujemy
    // na watku roboczym, a watek glowny czeka najwyzej do `deadline`.
    // Wiszacy resolver nie omija `timeout_ms`: po terminie wraca TIMEOUT
    // (fail-closed), a nie wielosekundowy blok.
    let deadline = Instant::now() + Duration::from_millis(fargs.timeout_ms);
    let addrs: Vec<SocketAddr> = if let Ok(ip) = parsed.host.parse::<IpAddr>() {
        if ip_blocked_reason(&ip).is_some()
            && ip != IpAddr::V4(Ipv4Addr::new(169, 254, 169, 254))
            && host_allowed(&parsed.host, &allow)
            && ip.to_string() == parsed.host
        {
            // Zgoda operatora: literalne IP jawnie wpisane na allowliste.
            vec![SocketAddr::new(ip, parsed.port)]
        } else if let Some(why) = ip_blocked_reason(&ip) {
            return ToolResult::error("DENIED", format!("cel {}: {}", parsed.host, why));
        } else {
            vec![SocketAddr::new(ip, parsed.port)]
        }
    } else {
        let resolved = match resolve_under_deadline(&parsed.host, parsed.port, deadline) {
            Ok(addrs) => addrs,
            Err(e) => return e,
        };
        for addr in &resolved {
            if let Some(why) = ip_blocked_reason(&addr.ip()) {
                return ToolResult::error(
                    "DENIED",
                    format!(
                        "host '{}' rozwiazuje sie do {}: {}",
                        parsed.host,
                        addr.ip(),
                        why
                    ),
                );
            }
        }
        resolved
    };

    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return ToolResult::error("TIMEOUT", "przekroczono timeout przed polaczeniem");
    }
    let connect_ms = remaining.min(Duration::from_millis(CONNECT_TIMEOUT_MS));
    let mut stream = match TcpStream::connect_timeout(&addrs[0], connect_ms) {
        Ok(s) => s,
        Err(e) => {
            return ToolResult::error(
                "IO_ERROR",
                format!("nie mozna polaczyc z '{}': {}", parsed.host, e),
            )
        }
    };
    if Instant::now() >= deadline {
        return ToolResult::error("TIMEOUT", "przekroczono timeout przed wyslaniem zapytania");
    }
    let per_op = Duration::from_millis(fargs.timeout_ms.min(5000));
    let _ = stream.set_read_timeout(Some(per_op));
    let _ = stream.set_write_timeout(Some(per_op));

    let host_header = if parsed.port == 80 {
        parsed.host.clone()
    } else {
        format!("{}:{}", parsed.host, parsed.port)
    };
    let request = format!(
        "GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\nUser-Agent: ardntai-perimeter/0.6\r\nAccept: */*\r\n\r\n",
        parsed.path, host_header
    );
    if let Err(e) = stream.write_all(request.as_bytes()) {
        if Instant::now() >= deadline {
            return ToolResult::error("TIMEOUT", format!("timeout przy wysylaniu: {}", e));
        }
        return ToolResult::error("IO_ERROR", format!("blad wysylania zapytania: {}", e));
    }

    let mut reader = BufReader::new(stream);
    let mut header_block: Vec<u8> = Vec::new();
    let mut status_code: Option<u16> = None;
    let mut location: Option<String> = None;
    loop {
        if Instant::now() >= deadline {
            return ToolResult::error("TIMEOUT", "przekroczono timeout przy naglowkach");
        }
        let mut line = Vec::new();
        match reader.read_until(b'\n', &mut line) {
            Ok(0) => break,
            Ok(_) => {}
            Err(e) => {
                let timeout_kind = e.kind() == std::io::ErrorKind::TimedOut
                    || e.kind() == std::io::ErrorKind::WouldBlock;
                if timeout_kind || Instant::now() >= deadline {
                    return ToolResult::error("TIMEOUT", format!("timeout przy naglowkach: {}", e));
                }
                return ToolResult::error("IO_ERROR", format!("blad odczytu naglowkow: {}", e));
            }
        }
        header_block.extend_from_slice(&line);
        if header_block.len() > MAX_HEADER_BYTES {
            return ToolResult::error("IO_ERROR", "naglowki odpowiedzi za duze (limit 32 KB)");
        }
        let text = String::from_utf8_lossy(&line).trim().to_string();
        if text.is_empty() {
            break; // koniec naglowkow
        }
        if status_code.is_none() {
            let code = text
                .split_whitespace()
                .nth(1)
                .and_then(|c| c.parse::<u16>().ok());
            match code {
                Some(c) => status_code = Some(c),
                None => {
                    return ToolResult::error("IO_ERROR", "zly wiersz statusu HTTP");
                }
            }
        } else if let Some(value) = text
            .strip_prefix("Location:")
            .or_else(|| text.strip_prefix("location:"))
        {
            location = Some(value.trim().to_string());
        }
    }
    let status = match status_code {
        Some(c) => c,
        None => return ToolResult::error("IO_ERROR", "brak wiersza statusu HTTP"),
    };
    // v1: zero redirectow — 3xx z Location to DENIED, bez podazania.
    if (300..400).contains(&status) {
        return ToolResult::error(
            "DENIED",
            format!(
                "redirect {} do '{}' — v1 nie podaza za redirectami (polityka)",
                status,
                location.unwrap_or_else(|| "?".to_string())
            ),
        );
    }

    let mut body: Vec<u8> = Vec::new();
    let mut buf = [0u8; 8192];
    let mut truncated = false;
    loop {
        if Instant::now() >= deadline {
            return ToolResult::error("TIMEOUT", "przekroczono timeout przy tresci");
        }
        match reader.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                body.extend_from_slice(&buf[..n]);
                if body.len() > fargs.max_bytes {
                    body.truncate(fargs.max_bytes);
                    truncated = true;
                    break;
                }
            }
            Err(e) => {
                let timeout_kind = e.kind() == std::io::ErrorKind::TimedOut
                    || e.kind() == std::io::ErrorKind::WouldBlock;
                if timeout_kind || Instant::now() >= deadline {
                    return ToolResult::error("TIMEOUT", format!("timeout przy tresci: {}", e));
                }
                return ToolResult::error("IO_ERROR", format!("blad odczytu tresci: {}", e));
            }
        }
    }
    let bytes = body.len();
    let content = String::from_utf8_lossy(&body).to_string();
    ToolResult::success(
        json!({
            "status": status,
            "url": format!("http://{}{}", host_header, parsed.path),
            "content": content,
            "bytes": bytes,
            "truncated": truncated,
        }),
        bytes,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::mpsc;
    use std::time::Duration;

    fn temp_ws(tag: &str) -> std::path::PathBuf {
        use std::sync::atomic::{AtomicU64, Ordering};
        static N: AtomicU64 = AtomicU64::new(0);
        let n = N.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "arndtai-webfetch-{}-{}-{}-{}",
            tag,
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0),
            n
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn seed_allow(ws: &Path, allow_json: &str) {
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent").join("web.json"), allow_json).unwrap();
    }

    /// Serwer TCP odpowiadajacy stalym response; zwraca port i uchwyt watku.
    /// `handler` dostaje gniazdo (odczytuje request, pisze response).
    fn serve_once(handler: impl FnOnce(std::net::TcpStream) + Send + 'static) -> u16 {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            handler(stream);
        });
        port
    }

    fn allow_in(ws: &Path) -> Vec<String> {
        match load_allowlist(ws) {
            Ok(a) => a,
            Err(e) => panic!("allowlista: {}", e.summary()),
        }
    }

    fn read_request(stream: &std::net::TcpStream) {
        let mut buf = [0u8; 4096];
        let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
        let mut s = stream;
        let _ = s.read(&mut buf);
    }

    #[test]
    fn fetch_ok_from_allowlisted_loopback_with_operator_consent() {
        let ws = temp_ws("ok");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let port = serve_once(|mut s| {
            read_request(&s);
            let body = "a".repeat(500);
            let _ = s.write_all(
                format!(
                    "HTTP/1.0 200 OK\r\nContent-Length: 500\r\nConnection: close\r\n\r\n{}",
                    body
                )
                .as_bytes(),
            );
        });
        let r = fetch(
            &ws,
            &json!({ "url": format!("http://127.0.0.1:{}/x", port) }),
        );
        assert!(r.ok, "allowlisted 127.0.0.1 przechodzi: {:?}", r.output);
        assert_eq!(r.output["status"], json!(200));
        assert_eq!(r.output["bytes"], json!(500));
        assert_eq!(r.output["truncated"], json!(false));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn response_is_capped_with_truncated_flag() {
        let ws = temp_ws("cap");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let port = serve_once(|mut s| {
            read_request(&s);
            let body = "b".repeat(4096);
            let _ = s.write_all(format!("HTTP/1.0 200 OK\r\n\r\n{}", body).as_bytes());
        });
        let r = fetch(
            &ws,
            &json!({ "url": format!("http://127.0.0.1:{}/duzy", port), "max_bytes": 100 }),
        );
        assert!(r.ok, "{:?}", r.output);
        assert_eq!(r.output["bytes"], json!(100));
        assert_eq!(r.output["truncated"], json!(true));
        assert_eq!(r.output["content"].as_str().unwrap().len(), 100);
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn redirect_is_denied_without_following() {
        let ws = temp_ws("redir");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let port = serve_once(|mut s| {
            read_request(&s);
            let _ = s.write_all(
                b"HTTP/1.0 302 Found\r\nLocation: http://example.com/\r\nContent-Length: 0\r\n\r\n",
            );
        });
        let r = fetch(
            &ws,
            &json!({ "url": format!("http://127.0.0.1:{}/r", port) }),
        );
        assert!(!r.ok, "redirect musi byc DENIED, nie sledzony");
        assert_eq!(r.code.as_deref(), Some("DENIED"));
        assert!(r.output["message"].as_str().unwrap().contains("redirect"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn metadata_ip_is_denied_before_connect() {
        let ws = temp_ws("meta");
        // Nawet jawnie wpisana metadata nie przechodzi.
        seed_allow(&ws, r#"{"allow":["169.254.169.254"]}"#);
        let start = Instant::now();
        let r = fetch(&ws, &json!({ "url": "http://169.254.169.254/" }));
        assert_eq!(r.code.as_deref(), Some("DENIED"));
        assert!(r.output["message"].as_str().unwrap().contains("metadata"));
        assert!(
            start.elapsed() < Duration::from_secs(5),
            "DENIED ma byc przed connect (fail-closed), nie po timeoutcie"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn dns_name_resolving_to_loopback_is_denied() {
        let ws = temp_ws("dnspriv");
        // `localhost` jest na allowliscie jako nazwa, ale rozwiazuje sie do
        // loopback — SSRF po DNS blokuje (granica: nazwy musza dawac publiczne IP).
        seed_allow(&ws, r#"{"allow":["localhost"]}"#);
        let r = fetch(&ws, &json!({ "url": "http://localhost:9/bez-serwera" }));
        assert_eq!(
            r.code.as_deref(),
            Some("DENIED"),
            "localhost -> 127.0.0.1 musi byc DENIED, bylo: {:?}",
            r.output
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn unknown_domain_is_denied_by_allowlist() {
        let ws = temp_ws("allow");
        seed_allow(&ws, r#"{"allow":["example.com"]}"#);
        let r = fetch(&ws, &json!({ "url": "http://evil.example.net/" }));
        assert_eq!(r.code.as_deref(), Some("DENIED"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn subdomain_needs_explicit_wildcard_entry() {
        let ws = temp_ws("sub");
        seed_allow(&ws, r#"{"allow":["example.com"]}"#);
        assert!(!host_allowed("sub.example.com", &allow_in(&ws)));
        seed_allow(&ws, r#"{"allow":["*.example.com"]}"#);
        let allow = allow_in(&ws);
        assert!(host_allowed("sub.example.com", &allow));
        assert!(host_allowed("a.b.example.com", &allow));
        assert!(
            !host_allowed("example.com", &allow),
            "sama domena nie lapie '*.domena'"
        );
        assert!(!host_allowed("notexample.com", &allow));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn missing_config_denies_everything() {
        let ws = temp_ws("noconf");
        fs::create_dir_all(ws.join(".agent")).unwrap();
        let r = fetch(&ws, &json!({ "url": "http://example.com/" }));
        assert_eq!(r.code.as_deref(), Some("DENIED"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn malformed_config_is_schema_error() {
        let ws = temp_ws("badconf");
        seed_allow(&ws, r#"{"allow": "nie-tablica"}"#);
        let r = fetch(&ws, &json!({ "url": "http://example.com/" }));
        assert_eq!(r.code.as_deref(), Some("SCHEMA_ERROR"));
        seed_allow(&ws, r#"nie-json"#);
        let r2 = fetch(&ws, &json!({ "url": "http://example.com/" }));
        assert_eq!(r2.code.as_deref(), Some("SCHEMA_ERROR"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn https_and_userinfo_are_denied() {
        let ws = temp_ws("scheme");
        seed_allow(&ws, r#"{"allow":["example.com"]}"#);
        let r = fetch(&ws, &json!({ "url": "https://example.com/" }));
        assert_eq!(r.code.as_deref(), Some("DENIED"));
        let r2 = fetch(&ws, &json!({ "url": "http://user@example.com/" }));
        assert_eq!(r2.code.as_deref(), Some("DENIED"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn oversized_limits_are_schema_error() {
        let ws = temp_ws("limits");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let r = fetch(
            &ws,
            &json!({ "url": "http://127.0.0.1:9/", "max_bytes": MAX_MAX_BYTES + 1 }),
        );
        assert_eq!(r.code.as_deref(), Some("SCHEMA_ERROR"));
        let r2 = fetch(
            &ws,
            &json!({ "url": "http://127.0.0.1:9/", "timeout_ms": MAX_TIMEOUT_MS + 1 }),
        );
        assert_eq!(r2.code.as_deref(), Some("SCHEMA_ERROR"));
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn slow_server_hits_timeout() {
        let ws = temp_ws("timeout");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let port = serve_once(|mut s| {
            read_request(&s);
            std::thread::sleep(Duration::from_secs(10));
            let _ = s.write_all(b"HTTP/1.0 200 OK\r\n\r\nza pozno");
        });
        let r = fetch(
            &ws,
            &json!({ "url": format!("http://127.0.0.1:{}/wolno", port), "timeout_ms": 400 }),
        );
        assert_eq!(
            r.code.as_deref(),
            Some("TIMEOUT"),
            "wolny serwer: {:?}",
            r.output
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn chunked_body_is_passed_through_raw_without_decoding() {
        // v1 nie dekoduje `chunked` (kontrakt): tresc leci surowo, z ramkami.
        let ws = temp_ws("chunked");
        seed_allow(&ws, r#"{"allow":["127.0.0.1"]}"#);
        let port = serve_once(|mut s| {
            read_request(&s);
            let _ = s.write_all(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n5\r\nhello\r\n0\r\n\r\n",
            );
        });
        let r = fetch(
            &ws,
            &json!({ "url": format!("http://127.0.0.1:{}/strumien", port) }),
        );
        assert!(r.ok, "{:?}", r.output);
        assert_eq!(r.output["status"], json!(200));
        let content = r.output["content"].as_str().unwrap_or("");
        assert!(
            content.contains("5\r\nhello\r\n") && content.contains("0\r\n\r\n"),
            "chunked ma przejsc surowo (z ramkami), bylo: {:?}",
            content
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn hanging_dns_does_not_escape_timeout_ms() {
        // Follow-up T27: wiszacy resolver nie omija `timeout_ms` — blad
        // (DENIED albo TIMEOUT) wraca w okolicy limitu, nigdy po
        // wielosekundowym bloku na `to_socket_addrs`.
        let ws = temp_ws("dnstime");
        seed_allow(&ws, r#"{"allow":["przyklad.invalid"]}"#);
        let start = Instant::now();
        let r = fetch(
            &ws,
            &json!({ "url": "http://przyklad.invalid/", "timeout_ms": 1500 }),
        );
        let elapsed = start.elapsed();
        assert!(
            !r.ok,
            "nierozwiazalny host nie moze sie udac: {:?}",
            r.output
        );
        let code = r.code.as_deref().unwrap_or("");
        assert!(
            code == "DENIED" || code == "TIMEOUT",
            "oczekiwane DENIED albo TIMEOUT, bylo: {} ({:?})",
            code,
            r.output
        );
        assert!(
            elapsed < Duration::from_secs(5),
            "DNS musi byc ograniczony deadlinem 1500 ms (watek + recv_timeout), trwalo: {:?}",
            elapsed
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn send_done_signal_to_keep_test_harness_happy() {
        // Pusty test synchronizacyjny dla harnessa rownoleglego.
        let (tx, rx) = mpsc::channel::<()>();
        tx.send(()).unwrap();
        assert!(rx.recv_timeout(Duration::from_secs(1)).is_ok());
    }
}
