//! Pętla agenta: decyzja -> bramki -> wykonanie -> obserwacja -> warunek stopu.
//!
//! Bramki w kolejności: allowlista narzędzi, scope guard, detektor dryfu.
//! Wywołania narzędzi idą przez perimeter MCP (osobny proces) albo wprocesowo.

use crate::context::{MemoryLevel, Prefix, Session};
use crate::mcp::McpClient;
use crate::provider::{Action, Brain, Turn};
use crate::store::Store;
use crate::tools;
use serde_json::json;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Mutex;

pub struct Config {
    pub workspace: PathBuf,
    pub max_steps: usize,
    pub allowlist: Vec<String>,
    pub provider: Option<String>,
    pub quiet: bool,
    pub mcp: bool,
    pub memory: MemoryLevel,
    /// Wznowienie po `crashu`: sesja i kroki z `.agent/resume` + SQLite.
    pub resume: bool,
    /// Runda 14: model wybrany w pickerze / z `.agent/config`.
    /// `ARNDTAI_MODEL` nadal ma pierwszeństwo w `provider`.
    pub model: Option<String>,
    /// Runda 14: `limit.output` modelu przycięty do `MAX_TOKENS`.
    pub max_tokens: Option<usize>,
    /// Runda 15: tryb zgód `ask` — pytanie przed efektem ubocznym.
    /// `None` = `always-approve` (nic się nie zmienia).
    pub approver: Option<Approver>,
    /// Runda 16: skille wczytane przez `/skill <nazwa>` w TUI (nazwa, treść).
    /// Pełna treść wchodzi do kontekstu tylko tędy albo przez `skill.load`;
    /// w CLI i w testach lista jest pusta.
    pub skill_context: Vec<(String, String)>,
}

/// Prośba o zgodę: narzędzie, argument (ścieżka albo kanał) i krok.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ApprovalRequest {
    pub step: u64,
    pub tool: String,
    pub arg: String,
}

/// Bramka zgód w trybie `ask`. Agent wysyła prośbę i **czeka** na decyzję —
/// TUI rysuje pytanie w composerze, a wątek pętli stoi do odpowiedzi.
pub struct Approver {
    requests: Sender<ApprovalRequest>,
    decisions: Mutex<Receiver<bool>>,
}

impl Approver {
    /// Para końców: agent dostaje [`Approver`], TUI — [`ApprovalHandle`].
    pub fn channel() -> (Approver, ApprovalHandle) {
        let (req_tx, req_rx) = mpsc::channel();
        let (dec_tx, dec_rx) = mpsc::channel();
        (
            Approver {
                requests: req_tx,
                decisions: Mutex::new(dec_rx),
            },
            ApprovalHandle {
                requests: req_rx,
                decisions: dec_tx,
            },
        )
    }

    /// `true` = zgoda. Brak odpowiedzi (TUI padło) to odmowa — bezpieczna
    /// strona: bez zgody nie ma efektu.
    pub(crate) fn ask(&self, request: ApprovalRequest) -> bool {
        if self.requests.send(request).is_err() {
            return false;
        }
        match self.decisions.lock() {
            Ok(rx) => rx.recv().unwrap_or(false),
            Err(_) => false,
        }
    }
}

/// Koniec TUI: odbiera prośby i odsyła decyzję (`true` = zgoda).
pub struct ApprovalHandle {
    requests: Receiver<ApprovalRequest>,
    decisions: Sender<bool>,
}

impl ApprovalHandle {
    /// Prośba czekająca na odpowiedź (bez blokowania).
    pub fn try_recv(&self) -> Option<ApprovalRequest> {
        self.requests.try_recv().ok()
    }

    /// Prośba czekająca na odpowiedź (blokuje) — pętla bez UI i testy.
    #[cfg(test)]
    pub fn recv(&self) -> Option<ApprovalRequest> {
        self.requests.recv().ok()
    }

    pub fn answer(&self, allow: bool) {
        let _ = self.decisions.send(allow);
    }
}

pub struct Report {
    pub status: String,
    pub steps: usize,
    pub tool_calls: usize,
    pub denied: usize,
    pub drift: usize,
    pub reason: String,
    pub session: PathBuf,
}

struct Outcome {
    status: &'static str,
    reason: String,
    /// Tresc zadania — trafia do epizodu pamieci `pro`/`ultra`.
    task: String,
    steps: usize,
    tool_calls: usize,
    denied: usize,
    drift: usize,
}

/// Sekcja kontekstu ze skillami wczytanymi `/skill`: nazwa + treść (limit
/// 8 KB na skill, jak w `skill.load`, z jawnym ostrzeżeniem przy obcięciu).
pub(crate) fn render_skill_context(skills: &[(String, String)]) -> String {
    let mut out = String::from("\n=== SKILLE ZALADOWANE DO KONTEKSTU ===\n");
    for (name, content) in skills {
        let (text, truncated) = crate::skills::clip(content, crate::skills::MAX_CONTENT_BYTES);
        out.push_str(&format!("--- {} ---\n{}\n", name, text.trim_end()));
        if truncated {
            out.push_str(&format!(
                "(tresc obcieta do {} bajtow)\n",
                crate::skills::MAX_CONTENT_BYTES
            ));
        }
    }
    out
}

/// Jeden przebieg na workspace. Plik `.agent/run.lock` trzyma pid; żywy pid
/// blokuje drugi przebieg (dwa writery na jednej sesji to cicha korupcja
/// stanu), a pid po crashu jest sprzatany przy nastepnym starcie.
pub struct WorkspaceLock {
    path: PathBuf,
    ours: bool,
}

impl WorkspaceLock {
    pub fn acquire(workspace: &Path) -> Result<WorkspaceLock, String> {
        let dir = workspace.join(".agent");
        std::fs::create_dir_all(&dir).map_err(|e| format!("brak .agent: {e}"))?;
        let path = dir.join("run.lock");
        for _ in 0..2 {
            match std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&path)
            {
                Ok(mut f) => {
                    use std::io::Write;
                    let _ = writeln!(f, "{}", std::process::id());
                    return Ok(WorkspaceLock { path, ours: true });
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
                    let holder = std::fs::read_to_string(&path).unwrap_or_default();
                    let pid: Option<u32> = holder.trim().parse().ok();
                    let alive = pid
                        .map(|p| Path::new(&format!("/proc/{p}")).exists())
                        .unwrap_or(false);
                    if alive && pid != Some(std::process::id()) {
                        return Err(format!(
                            "workspace zajety przez pid {} (plik .agent/run.lock)",
                            pid.unwrap_or(0)
                        ));
                    }
                    // Smieciowy lock po crashu: usuwamy i probujemy raz jeszcze.
                    let _ = std::fs::remove_file(&path);
                }
                Err(e) => return Err(format!("nie moge zalozyc .agent/run.lock: {e}")),
            }
        }
        Err("nie moge zalozyc .agent/run.lock".to_string())
    }
}

impl Drop for WorkspaceLock {
    fn drop(&mut self) {
        if self.ours {
            let _ = std::fs::remove_file(&self.path);
        }
    }
}

fn emit(cfg: &Config, stage: &str, detail: &str) {
    if !cfg.quiet {
        println!("  [{}] {}", stage, detail);
    }
}

/// Przejscie bramki: to samo co `emit`, ale zostawia slad w transkrypcie
/// (kontrakt v2, `kind: "gate"`). Bez tego trajectory nie ma etapow
/// STEP_PROPOSED/SCOPE_CHECK/POLICY_CHECK/EXECUTING/OBSERVE/STOP_CHECK,
/// a TUI i web ich nie widza.
fn emit_gate(cfg: &Config, session: &Session, stage: &str, detail: &str) {
    emit(cfg, stage, detail);
    session.event("gate", json!({ "stage": stage, "detail": detail }));
}

fn short(text: &str, limit: usize) -> String {
    if text.chars().count() <= limit {
        text.to_string()
    } else {
        let clipped: String = text.chars().take(limit).collect();
        format!("{}...", clipped)
    }
}

/// Komunikat, ktory dostaje model (i transkrypt), gdy efekt mogl zajsc —
/// wspolny z perimetrem (`tools::UNKNOWN_MESSAGE`).
const UNKNOWN_MESSAGE: &str = tools::UNKNOWN_MESSAGE;

/// Czy blad po wywolaniu narzedzia moze znaczyc „efekt juz zaszedl"?
///
/// Dla `Read` nigdy (brak efektu, blad wolno ponowic). Dla reszty: awaria
/// transportu MCP, `IO_ERROR` samego narzedzia, a takze jawny kod perimetru
/// `UNKNOWN` (kontrakt 0.3) albo historyczny `SKIPPED` (0.2). Jawne odmowy
/// (`DENIED`, `SCHEMA_ERROR`, `NOT_FOUND`) to `failed` bez efektu.
fn effect_may_be_unknown(
    class: tools::EffectClass,
    transport_fault: bool,
    code: Option<&str>,
) -> bool {
    !class.may_repeat()
        && (transport_fault || matches!(code, Some("IO_ERROR" | "UNKNOWN" | "SKIPPED")))
}

pub fn run(task: &str, cfg: &Config) -> Report {
    run_with_client(task, cfg, None)
}

/// Ten sam przebieg z wstrzyknietym klientem MCP (seam testowy). Produkcyjnie
/// `run` przekazuje `None` i perimetr startuje z wlasnej binarki.
pub fn run_with_client(task: &str, cfg: &Config, injected: Option<McpClient>) -> Report {
    let _lock = match WorkspaceLock::acquire(&cfg.workspace) {
        Ok(lock) => lock,
        Err(message) => {
            if !cfg.quiet {
                eprintln!("{message}");
                eprintln!("Poczekaj, az poprzednie zadanie skonczy, albo usun plik recznie.");
            }
            return Report {
                status: "FAILED_LOCKED".to_string(),
                steps: 0,
                tool_calls: 0,
                denied: 0,
                drift: 0,
                reason: message,
                session: cfg.workspace.join(".agent").join("run.lock"),
            };
        }
    };
    let prefix = Prefix::load(&cfg.workspace, cfg.memory);
    let mut rendered = prefix.render();
    // Runda 16: treść skilli wczytanych `/skill` — tylko one, nigdy cała lista.
    if !cfg.skill_context.is_empty() {
        rendered.push_str(&render_skill_context(&cfg.skill_context));
    }
    // Runda 11 (M1): poziom `pro` (i `ultra`) dokłada do kontekstu trafienia
    // z wlasnej historii — FTS po `transcripts`, nie po plikach JSONL.
    if matches!(cfg.memory, MemoryLevel::Pro | MemoryLevel::Ultra) {
        rendered.push_str(&history_section(&cfg.workspace, task));
    }
    let transport = if cfg.mcp { "mcp" } else { "wprocesowy" };

    // F8: wznowienie musi trafic w te sama sesje, inaczej (session_id, step_id)
    // nigdy sie nie spotka i `done` nie zostanie odczytane.
    let resume_id = if cfg.resume {
        crate::read_resume_pointer(&cfg.workspace)
    } else {
        None
    };
    if cfg.resume && resume_id.is_none() {
        let session = Session::start(&cfg.workspace, task);
        session.event(
            "error",
            json!({ "message": "brak .agent/resume — nie ma czego wznawiac" }),
        );
        return finish(
            cfg,
            &session,
            transport,
            Outcome {
                task: task.to_string(),
                status: "FAILED_ERROR",
                reason: "brak .agent/resume — nie ma czego wznawiac".to_string(),
                steps: 0,
                tool_calls: 0,
                denied: 0,
                drift: 0,
            },
        );
    }
    let session = match resume_id {
        Some(id) => Session::resume(&cfg.workspace, &id),
        None => Session::start(&cfg.workspace, task),
    };
    crate::write_resume_pointer(&cfg.workspace, &session.id);

    // Faza B: SQLite store — idempotencja + resume. Brak store = praca bez
    // persistencji (ostrzezenie, nie twardy blad, zeby demo nie padalo).
    let store = Store::for_workspace(&cfg.workspace);
    let store_ok = match store
        .init()
        .and_then(|_| store.create_session(&session.id, task))
    {
        Ok(()) => true,
        Err(e) => {
            eprintln!("ostrzezenie: SQLite niedostepny ({}), lece bez resume", e);
            false
        }
    };

    if store_ok {
        // Runda 11 (M1): wiersz zadania. `--resume` trafia w ten sam `id` i
        // status wraca na `running`, tekst zadania zostaje pierwotny.
        if let Err(e) = store.start_task(&session.id, &session.id, task) {
            session.event("store_error", json!({ "stage": "task", "message": e }));
        }
        session.event(
            "store",
            json!({
                "path": ".agent/state.db",
                "journal_mode": store.journal_mode().unwrap_or_else(|e| format!("error: {}", e)),
                "busy_timeout": store.busy_timeout().unwrap_or(-1),
            }),
        );
    }

    // Runda 10: granica tury. Nowa tura liczy kroki od `max(step_id)+1`, a tura
    // przerwana crashem jest kontynuowana od swojego pierwszego kroku — tylko
    // w jej obrebie wolno odtworzyc wynik i tylko tam `step_id` jest zajęty.
    let mut turn_no: i64 = 0;
    let mut turn_base: u64 = 0;
    if store_ok {
        match store.open_turn(&session.id) {
            Ok(turn) => {
                turn_no = turn.turn_no;
                turn_base = turn.base_step;
            }
            Err(e) => {
                session.event("store_error", json!({ "stage": "turn", "message": e }));
            }
        }
    }

    let mut brain = Brain::from_env_full(
        cfg.provider.as_deref(),
        task,
        &cfg.allowlist,
        cfg.model.as_deref(),
        cfg.max_tokens,
    );
    // Runda 16: lista `- nazwa: opis` (maks. 20) idzie do promptu systemowego;
    // mock jej nie wysyła, więc dla trybu offline to pusty krok.
    brain.set_skills(crate::skills::prompt_lines(&crate::skills::discover(
        &cfg.workspace,
    )));
    let brain_label = brain.label();
    let brain_note = brain.note().map(|s| s.to_string());
    if !cfg.quiet {
        println!("ArndtAi — agent wykonawczy");
        println!("Zadanie: {}", task);
        println!("Folder: {}", cfg.workspace.display());
        println!("Mozg: {}", brain_label);
        if let Some(note) = brain_note.as_deref() {
            println!("Uwaga: {}", note);
        }
        println!("Perimetr: {}", transport);
        println!("Poziom pamieci: {}", cfg.memory.as_str());
        println!();
    }

    let mut client = if injected.is_some() {
        injected
    } else if cfg.mcp {
        match McpClient::spawn(&cfg.workspace) {
            Ok(c) => Some(c),
            Err(e) => {
                let reason = format!("perimeter MCP nie wystartowal: {}", e);
                emit(cfg, "FAILED_ERROR", &reason);
                session.event("error", json!({ "message": reason.clone() }));
                if store_ok && turn_no > 0 {
                    let _ = store.close_turn(&session.id, turn_no);
                }
                return finish(
                    cfg,
                    &session,
                    transport,
                    Outcome {
                        task: task.to_string(),
                        status: "FAILED_ERROR",
                        reason,
                        steps: 0,
                        tool_calls: 0,
                        denied: 0,
                        drift: 0,
                    },
                );
            }
        }
    } else {
        None
    };

    let allowlist = cfg.allowlist.clone();
    let mut turns: Vec<Turn> = Vec::new();
    let mut steps: usize = 0;
    let mut tool_calls: usize = 0;
    let mut denied: usize = 0;
    let mut drift: usize = 0;
    let mut streak: usize = 0;
    // Odcisk (tool+args) ostatnich wykonanych wywolan; okno = biezace + 3 poprzednie.
    let mut recent: Vec<String> = Vec::new();

    let mut outcome: Outcome = 'steps: loop {
        if steps >= cfg.max_steps {
            break 'steps Outcome {
                task: task.to_string(),
                status: "FAILED_BUDGET",
                reason: format!("budzet krokow wyczerpany ({})", cfg.max_steps),
                steps,
                tool_calls,
                denied,
                drift,
            };
        }
        steps += 1;
        // Numer kroku jest ciagly w obrebie sesji (runda 10); `steps` liczy
        // tylko biezaca ture i nadal pilnuje budzetu `--steps`.
        // `turn_base` to pierwszy `step_id` tej tury, `steps` jest 1-based.
        let step_no = turn_base.saturating_sub(1) + steps as u64;

        emit_gate(cfg, &session, "RECEIVED", &format!("krok {}", step_no));
        // Runda 21: przyrosty strumienia idą do TUI osobnym kanałem (poza
        // transkryptem); bez odbiorcy callback nie powstaje i nic nie drukujemy.
        let mut on_delta = |channel: crate::provider::Channel, text: &str| {
            crate::provider::publish_delta(step_no, channel, text);
        };
        let progress: Option<crate::provider::DeltaSink<'_>> =
            if crate::provider::delta_sink_active() {
                Some(&mut on_delta)
            } else {
                None
            };
        let result = brain.next(task, &rendered, &turns, progress);
        // Runda 12: kazda proba naprawy zostaje w transkrypcie (JSONL + SQLite),
        // takze wtedy, gdy zadanie konczy sie DONE.
        for notice in brain.take_repairs() {
            emit(cfg, "REPAIR", &notice);
            session.event("repair", json!({ "step": step_no, "detail": notice }));
        }
        let decision = match result {
            Ok(d) => d,
            Err(e) => {
                emit(cfg, "FAILED_ERROR", &e);
                session.event("error", json!({ "message": e.clone() }));
                break 'steps Outcome {
                    task: task.to_string(),
                    status: "FAILED_ERROR",
                    reason: e,
                    steps,
                    tool_calls,
                    denied,
                    drift,
                };
            }
        };
        emit_gate(cfg, &session, "PLANNING", &decision.thought);
        session.event(
            "thought",
            json!({ "step": step_no, "thought": decision.thought }),
        );

        match decision.action {
            Action::Finish { summary } => {
                emit(cfg, "DONE", &summary);
                break 'steps Outcome {
                    task: task.to_string(),
                    status: "DONE",
                    reason: summary,
                    steps,
                    tool_calls,
                    denied,
                    drift,
                };
            }
            Action::Tool { name, args } => {
                emit_gate(cfg, &session, "STEP_PROPOSED", &name);
                // T3 (#5): klasa efektu jest czescia decyzji o retry i trafia
                // do eventow v3 (`tool_call`/`tool_result`).
                let effect = tools::effect_class(&name);
                emit_gate(cfg, &session, "POLICY_CHECK", &name);
                let allowed = allowlist.iter().any(|a| a == &name);

                emit_gate(cfg, &session, "SCOPE_CHECK", &name);
                let scope_error = match tools::path_arg(&args) {
                    Some(rel) => tools::resolve(&cfg.workspace, &rel)
                        .err()
                        .map(|e| e.summary()),
                    None => None,
                };

                // Runda 9: dryf liczy sie tylko dla narzedzi zmieniajacych stan.
                // `fs.read` jest read-only — nie wchodzi do okna i nie moze
                // wywolac odmowy; dla niego odmowe daje tylko scope guard.
                let mutating = tools::is_mutating(&name);
                let fingerprint = format!("{}|{}", name, args);
                // F11: dryf to powtorzenie odcisku w oknie ostatnich 4 mutacji,
                // nie tylko bezposrednio po poprzedniej (A,B,A,B tez jest dryfem).
                let repeats = recent.iter().filter(|f| *f == &fingerprint).count() + 1;
                let is_drift = mutating && repeats >= 2;

                let denial = if !allowed {
                    Some(format!("{} nie jest na allowliscie", name))
                } else if let Some(e) = scope_error {
                    Some(format!("{} odrzucone przez bramke zakresu: {}", name, e))
                } else if is_drift {
                    Some(format!(
                        "{} powtarza odcisk (tool+args) w oknie 4 wywolan bez zmiany (dryf)",
                        name
                    ))
                } else {
                    None
                };

                if let Some(message) = denial {
                    denied += 1;
                    streak += 1;
                    if is_drift {
                        drift += 1;
                    }
                    emit_gate(cfg, &session, "OBSERVE", &format!("odmowa: {}", message));
                    session.event(
                        "denied",
                        json!({ "step": step_no, "tool": name, "reason": message, "drift": is_drift }),
                    );
                    turns.push(Turn {
                        role: "tool".to_string(),
                        content: format!("{} ok=false -> {}", name, message),
                    });
                    if streak >= 3 {
                        break 'steps Outcome {
                            task: task.to_string(),
                            status: "FAILED_STALLED",
                            reason: format!("{} odmow z rzedu", streak),
                            steps,
                            tool_calls,
                            denied,
                            drift,
                        };
                    }
                    continue 'steps;
                }

                // Runda 15: tryb `ask`. Pytanie stoi PRZED zapisem `proposed`,
                // żeby odmowa nie zostawiła kroku, który po crashu wygląda jak
                // przerwany przebieg. Odmowa liczy się do licznika odmów, ale
                // nie do serii `FAILED_STALLED` — użytkownik ma prawo odmówić
                // i nie zabija to sesji.
                if let Some(approver) = cfg.approver.as_ref() {
                    if tools::is_mutating(&name) {
                        let arg = tools::path_arg(&args)
                            .or_else(|| {
                                args.get("channel")
                                    .and_then(|v| v.as_str())
                                    .map(|s| s.to_string())
                            })
                            .unwrap_or_default();
                        let allowed_now = approver.ask(ApprovalRequest {
                            step: step_no,
                            tool: name.clone(),
                            arg: arg.clone(),
                        });
                        if !allowed_now {
                            denied += 1;
                            let message = format!("{}: odmowa uzytkownika (tryb ask)", name);
                            emit_gate(cfg, &session, "OBSERVE", &format!("odmowa: {}", message));
                            session.event(
                                "denied",
                                json!({
                                    "step": step_no,
                                    "tool": name,
                                    "reason": "USER_DENIED",
                                    "drift": false
                                }),
                            );
                            turns.push(Turn {
                                role: "tool".to_string(),
                                content: format!(
                                    "{} ok=false -> USER_DENIED: uzytkownik nie zezwolil na {}",
                                    name, arg
                                ),
                            });
                            continue 'steps;
                        }
                    }
                }

                // F2/F4/F8: przed efektem ubocznym krok jest `proposed`; jesli
                // wiersz juz istnieje — replay wyniku albo skip po crashu.
                let step_id = step_no;
                let args_json = args.to_string();
                let mut replay: Option<String> = None;
                // T3: krok, ktorego efekt mogl zajsc, ale wynik przepadl —
                // zatrzymuje przebieg statusem `UNKNOWN`, bez powtorki.
                // Niesie narzedzie i klase Z WIERSZA, nie z biezacej akcji:
                // model mogl zmienic zdanie, a niepewny jest stary efekt.
                let mut unknown_leftover: Option<(String, tools::EffectClass, String)> = None;
                // T0: blad stanu przed efektem zatrzymuje krok. Bez wiersza
                // `proposed` nie ma dowodu, ze efekt wolno wykonac.
                let mut store_failure: Option<String> = None;
                // Przy transporcie MCP kroki zapisuje serwer perimetru (ten sam
                // `state.db`); rdzen nie dubluje wlasnego `proposed`, bo to
                // wygladaloby jak crash i krok zostalby pominiety.
                if store_ok && !cfg.mcp {
                    // Najpierw czytamy wiersz SPRZED tego przebiegu: swiezo
                    // wstawiony `proposed` nie jest crashem.
                    let prior = store.fetch_step(&session.id, step_id);
                    match prior {
                        Ok(Some(row)) => {
                            let same = row.tool == name && row.args_json == args_json;
                            // Klasa nalezy do ZAPISANEGO kroku: to jego efekt
                            // jest niepewny, nawet gdy model proponuje inne
                            // narzedzie pod tym samym `step_id`.
                            let row_effect = tools::effect_class(&row.tool);
                            if row.status == "done" && same {
                                replay = Some(row.result_json.unwrap_or_else(|| "{}".to_string()));
                            } else if (row.status == "proposed" || row.status == "abandoned")
                                && row_effect.retry_after_crash()
                                && same
                            {
                                // At-least-once dla read/idempotent: krok wolno
                                // wykonac ponownie. `abandoned` trzeba najpierw
                                // otworzyc, bo `complete` bierze tylko `proposed`.
                                if row.status == "abandoned" {
                                    if let Err(e) = store.reopen(&session.id, step_id) {
                                        session.event(
                                            "store_error",
                                            json!({ "stage": "reopen", "message": e.clone() }),
                                        );
                                        store_failure = Some(e);
                                    }
                                }
                            } else if (row.status == "proposed" || row.status == "abandoned")
                                && row_effect.retry_after_crash()
                                && !same
                            {
                                // Bezpieczna klasa, ale inny tool/args pod tym
                                // samym `step_id`: to blad klienta, nie crash.
                                store_failure = Some(format!(
                                    "step_id {} jest juz uzyty z innymi argumentami (tool={})",
                                    step_id, row.tool
                                ));
                            } else if row.status == "proposed" || row.status == "abandoned" {
                                // At-most-once dla non_idempotent/irreversible
                                // (albo innego narzedzia pod tym samym krokiem).
                                let note = json!({
                                    "reason": "crash_before_result",
                                    "effect_class": row_effect.as_str(),
                                    "tool": row.tool,
                                })
                                .to_string();
                                if row.status == "proposed" {
                                    if let Err(e) = store.mark_unknown(&session.id, step_id, &note)
                                    {
                                        session.event(
                                            "store_error",
                                            json!({ "stage": "unknown", "message": e }),
                                        );
                                    }
                                }
                                unknown_leftover = Some((
                                    row.tool.clone(),
                                    row_effect,
                                    format!("krok {} przerwany przed wynikiem", step_id),
                                ));
                            } else if row.status == "unknown" && same {
                                unknown_leftover = Some((
                                    row.tool.clone(),
                                    row_effect,
                                    format!("krok {} ma juz status unknown", step_id),
                                ));
                            } else if !same {
                                store_failure = Some(format!(
                                    "step_id {} jest juz uzyty z innymi argumentami (tool={})",
                                    step_id, row.tool
                                ));
                            } else {
                                store_failure = Some(format!(
                                    "krok {} ma nieobslugiwany status '{}' — nie powtarzam",
                                    step_id, row.status
                                ));
                            }
                        }
                        Ok(None) => {
                            if let Err(e) = store.proposed(&session.id, step_id, &name, &args_json)
                            {
                                store_failure = Some(e);
                            }
                        }
                        Err(e) => store_failure = Some(e),
                    }
                }

                if let Some(failure) = store_failure {
                    emit(cfg, "FAILED_STORE", &failure);
                    session.event(
                        "store_error",
                        json!({ "stage": "proposed", "message": failure.clone() }),
                    );
                    break 'steps Outcome {
                        task: task.to_string(),
                        status: "FAILED_STORE",
                        reason: format!("stan niedostepny: {}", failure),
                        steps,
                        tool_calls,
                        denied,
                        drift,
                    };
                }

                if let Some((leftover_tool, leftover_class, detail)) = unknown_leftover {
                    emit_gate(
                        cfg,
                        &session,
                        "OBSERVE",
                        &format!("{} unknown — nie powtarzam", leftover_tool),
                    );
                    session.event(
                        "tool_result_unknown",
                        json!({
                            "step": step_no,
                            "tool": leftover_tool,
                            "effect_class": leftover_class.as_str(),
                            "reason": "crash_before_result",
                            "message": UNKNOWN_MESSAGE,
                        }),
                    );
                    turns.push(Turn {
                        role: "tool".to_string(),
                        content: format!("{} ok=false -> {}", leftover_tool, UNKNOWN_MESSAGE),
                    });
                    break 'steps Outcome {
                        task: task.to_string(),
                        status: "UNKNOWN",
                        reason: format!("{}: {} ({})", leftover_tool, UNKNOWN_MESSAGE, detail),
                        steps,
                        tool_calls,
                        denied,
                        drift,
                    };
                }

                if let Some(cached) = replay {
                    emit_gate(
                        cfg,
                        &session,
                        "OBSERVE",
                        &format!("{} cached (krok {} juz wykonany)", name, step_id),
                    );
                    session.event(
                        "tool_result_cached",
                        json!({ "step": step_no, "tool": name, "result": cached }),
                    );
                    turns.push(Turn {
                        role: "tool".to_string(),
                        content: format!("{} ok=true -> {} (z zapisanego kroku)", name, cached),
                    });
                    continue 'steps;
                }

                emit_gate(cfg, &session, "EXECUTING", &name);
                session.event(
                    "tool_call",
                    json!({
                        "step": step_no,
                        "tool": name,
                        "args": args,
                        "effect_class": effect.as_str(),
                    }),
                );

                let ctx = tools::CallCtx {
                    task_id: session.id.clone(),
                    session_id: session.id.clone(),
                    step_id: step_no,
                };
                let (result, transport_fault) = match client.as_mut() {
                    Some(c) => match c.call(&name, &args, &ctx) {
                        Ok(r) => (r, false),
                        // Kod bledu MCP (SCHEMA_ERROR, TIMEOUT, -32603) nie moze
                        // zginac w generycznym IO_ERROR. Rodzaj bledu decyduje,
                        // czy efekt mogl zajsc (T3).
                        Err(e) => {
                            let fault = e.is_transport_fault();
                            (e.into_tool_result(), fault)
                        }
                    },
                    None => (tools::call(&name, &args, &cfg.workspace), false),
                };
                // T3 (#5): blad transportu/IO_ERROR po efekcie dla klasy innej
                // niz Read to `unknown`, nie `failed` — efekt mogl zajsc.
                let unknown_now =
                    effect_may_be_unknown(effect, transport_fault, result.code.as_deref());

                if store_ok && !cfg.mcp {
                    if unknown_now {
                        let note = json!({
                            "reason": "effect_may_have_happened",
                            "effect_class": effect.as_str(),
                            "code": result.code,
                        })
                        .to_string();
                        if let Err(e) = store.mark_unknown(&session.id, step_id, &note) {
                            // Nie udalo sie zapisac `unknown` — status zadania
                            // i tak nie klamie `DONE`/`failed`.
                            session
                                .event("store_error", json!({ "stage": "unknown", "message": e }));
                        }
                    } else {
                        let result_json = json!({
                            "ok": result.ok,
                            "code": result.code,
                            "bytes": result.bytes,
                            "output": result.output,
                        })
                        .to_string();
                        let persisted = if name == "notify.send" && result.ok {
                            store.complete_with_outbox(
                                &session.id,
                                step_id,
                                &result_json,
                                &args_json,
                            )
                        } else {
                            store.complete(&session.id, step_id, &result_json)
                        };
                        if let Err(e) = persisted {
                            session.event(
                                "store_error",
                                json!({ "stage": "complete", "message": e.clone() }),
                            );
                            break 'steps Outcome {
                                task: task.to_string(),
                                status: "DONE_UNVERIFIED",
                                reason: format!(
                                    "efekt wykonany, ale wynik niezapisany (unknown): {}",
                                    e
                                ),
                                steps,
                                tool_calls,
                                denied,
                                drift,
                            };
                        }
                    }
                }
                tool_calls += 1;
                // Tylko mutacje trafiaja do okna dryfu; odczyty go nie zapychaja.
                if mutating {
                    recent.push(fingerprint);
                    if recent.len() > 3 {
                        recent.remove(0);
                    }
                }
                if result.ok {
                    streak = 0;
                } else {
                    streak += 1;
                }

                emit_gate(
                    cfg,
                    &session,
                    "OBSERVE",
                    &format!(
                        "{} ok={} ({} bajtow) effect={}",
                        name,
                        result.ok,
                        result.bytes,
                        effect.as_str()
                    ),
                );
                session.event(
                    "tool_result",
                    json!({
                        "step": step_no,
                        "tool": name,
                        "ok": result.ok,
                        "code": result.code,
                        "bytes": result.bytes,
                        "output": result.output,
                        "effect_class": effect.as_str(),
                    }),
                );
                let turn_text = if unknown_now {
                    format!("{} ok=false -> {}", name, UNKNOWN_MESSAGE)
                } else {
                    format!(
                        "{} ok={} -> {}",
                        name,
                        result.ok,
                        short(&result.summary(), 600)
                    )
                };
                turns.push(Turn {
                    role: "tool".to_string(),
                    content: turn_text,
                });

                if unknown_now {
                    // Model dostaje wprost „nie powtarzaj”, a przebieg konczy
                    // sie `UNKNOWN`: efekt mogl zajsc, wiec `DONE`/`failed`
                    // bylyby klamstwem.
                    session.event(
                        "tool_result_unknown",
                        json!({
                            "step": step_no,
                            "tool": name,
                            "effect_class": effect.as_str(),
                            "code": result.code,
                            "reason": "effect_may_have_happened",
                            "message": UNKNOWN_MESSAGE,
                        }),
                    );
                    break 'steps Outcome {
                        task: task.to_string(),
                        status: "UNKNOWN",
                        reason: format!(
                            "{} ok=false -> {}: {}",
                            name,
                            UNKNOWN_MESSAGE,
                            short(&result.summary(), 300)
                        ),
                        steps,
                        tool_calls,
                        denied,
                        drift,
                    };
                }

                if streak >= 3 {
                    break 'steps Outcome {
                        task: task.to_string(),
                        status: "FAILED_STALLED",
                        reason: format!("{} nieudanych krokow z rzedu", streak),
                        steps,
                        tool_calls,
                        denied,
                        drift,
                    };
                }
                emit_gate(cfg, &session, "STOP_CHECK", "kontynuuje");
            }
        }
    };

    if !store_ok && outcome.status == "DONE" {
        outcome.status = "DONE_UNVERIFIED";
        outcome.reason = format!(
            "{} (store niedostepny — brak dowodu krokow)",
            outcome.reason
        );
    }

    if let Some(mut c) = client.take() {
        c.shutdown();
    }

    // Tura zamknieta = jej kroki staja sie historia. Wznowienie po tym miejscu
    // zaczyna nowa ture od `max(step_id)+1`, bez replayu.
    if store_ok && turn_no > 0 {
        if let Err(e) = store.close_turn(&session.id, turn_no) {
            session.event("store_error", json!({ "stage": "turn_done", "message": e }));
        }
    }

    finish(cfg, &session, transport, outcome)
}

/// Sekcja kontekstu dla poziomu `pro`: trafienia FTS z wlasnej historii.
/// Puste (brak bazy, brak trafien, puste zapytanie) = pusty napis, bez bledu.
fn history_section(workspace: &Path, task: &str) -> String {
    let store = Store::for_workspace(workspace);
    let hits = store
        .init()
        .and_then(|_| store.search_transcripts(task))
        .unwrap_or_default();
    if hits.is_empty() {
        return String::new();
    }
    let mut out = String::from("\n=== PAMIEC: TRAFIENIA Z HISTORII (FTS) ===\n");
    for hit in hits {
        out.push_str(&format!(
            "- sesja {} krok {}: {}\n",
            hit.session_id, hit.step, hit.snippet
        ));
    }
    out
}

/// Status zadania w `tasks` jezykiem trzech wynikow (ADR-006):
/// `done` / `failed` / `unknown`. `unknown` znaczy „efekt mogl zajsc" i nie
/// wolno go pokazywac jako `failed`.
fn task_status(report_status: &str) -> &'static str {
    match report_status {
        "DONE" => "done",
        "UNKNOWN" | "DONE_UNVERIFIED" => "unknown",
        _ => "failed",
    }
}

/// Jeden wiersz epizodu: czas, status, skala i tresc zadania.
///
/// To nie jest ekstrakcja faktow (ta wymaga modelu) — to surowy slad, po ktorym
/// `pro`/`ultra` moga szukac wlasnej historii bez czytania calej sesji.
fn record_episode(cfg: &Config, outcome: &Outcome) {
    use std::io::Write;
    let dir = cfg.workspace.join(".agent-memory");
    if std::fs::create_dir_all(&dir).is_err() {
        return;
    }
    let stamp = crate::context::now_ts();
    let line = format!(
        "- {} · {} · kroki {} · narzedzia {} · odmowy {} · {}\n",
        stamp,
        outcome.status,
        outcome.steps,
        outcome.tool_calls,
        outcome.denied,
        short(&outcome.task, 160),
    );
    let path = dir.join("episodes.md");
    let fresh = !path.exists();
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
    {
        if fresh {
            let _ = f.write_all(b"# Epizody (poziom pro/ultra)\n\n");
        }
        let _ = f.write_all(line.as_bytes());
    }
}

fn finish(cfg: &Config, session: &Session, transport: &str, mut outcome: Outcome) -> Report {
    // T0: jesli zapis transkryptu sie nie powiodl, status nie moze klamac
    // `DONE`. Sprawdzamy przed i po `summary`, bo sam summary tez moze paść.
    let mut transcript_lost = session.transcript_failed();
    if transcript_lost {
        if outcome.status == "DONE" {
            outcome.status = "DONE_UNVERIFIED";
        }
        outcome.reason = format!("{} (transcript_write_failed)", outcome.reason);
    }
    session.event(
        "summary",
        json!({
            "status": outcome.status,
            "steps": outcome.steps,
            "tool_calls": outcome.tool_calls,
            "denied": outcome.denied,
            "drift": outcome.drift,
            "reason": outcome.reason,
        }),
    );
    if !transcript_lost && session.transcript_failed() {
        transcript_lost = true;
        if outcome.status == "DONE" {
            outcome.status = "DONE_UNVERIFIED";
        }
        outcome.reason = format!("{} (transcript_write_failed)", outcome.reason);
    }
    if transcript_lost && !cfg.quiet {
        eprintln!("ostrzezenie: zapis transkryptu nie powiodl sie — raport nie jest kompletny");
    }
    // Runda 11 (M1): zadanie dostaje status koncowy razem z podsumowaniem.
    // Brak wiersza (np. przebieg bez store) nie jest bledem przebiegu.
    let store = Store::for_workspace(&cfg.workspace);
    let _ = store.set_task_status(&session.id, task_status(outcome.status));
    // Poziom `pro`/`ultra` zostawia epizod w `.agent-memory/episodes.md`.
    // Lite nie pisze (spec 02: tylko raw + search).
    if matches!(cfg.memory, MemoryLevel::Pro | MemoryLevel::Ultra) {
        record_episode(cfg, &outcome);
    }
    if !cfg.quiet {
        println!();
        println!("Status: {}", outcome.status);
        println!("Kroki: {}", outcome.steps);
        println!("Narzedzia: {}", outcome.tool_calls);
        println!("Odmowy: {}", outcome.denied);
        println!("Dryf: {}", outcome.drift);
        println!("Powod: {}", outcome.reason);
        println!("Perimetr: {}", transport);
        println!("Transkrypt: {}", session.file.display());
    }
    Report {
        status: outcome.status.to_string(),
        steps: outcome.steps,
        tool_calls: outcome.tool_calls,
        denied: outcome.denied,
        drift: outcome.drift,
        reason: outcome.reason,
        session: session.file.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::store::Store;
    use std::fs;

    fn unique_suffix() -> String {
        use std::time::{SystemTime, UNIX_EPOCH};
        let n = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        format!("{}-{}", n, std::process::id())
    }

    fn temp_ws(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "arndtai-agent-{}-{}-{}",
            tag,
            std::process::id(),
            unique_suffix()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn config(workspace: &Path, resume: bool) -> Config {
        Config {
            workspace: workspace.to_path_buf(),
            max_steps: 8,
            allowlist: tools::NAMES.iter().map(|n| n.to_string()).collect(),
            provider: Some("mock".to_string()),
            quiet: true,
            mcp: false,
            memory: MemoryLevel::Lite,
            resume,
            model: None,
            max_tokens: None,
            approver: None,
            skill_context: Vec::new(),
        }
    }

    fn transcript_has(session_file: &PathBuf, needle: &str) -> bool {
        fs::read_to_string(session_file)
            .map(|s| s.contains(needle))
            .unwrap_or(false)
    }

    fn events_of(session_file: &PathBuf) -> Vec<serde_json::Value> {
        fs::read_to_string(session_file)
            .unwrap_or_default()
            .lines()
            .filter_map(|line| serde_json::from_str(line).ok())
            .collect()
    }

    fn tool_call_steps(session_file: &PathBuf) -> Vec<u64> {
        events_of(session_file)
            .iter()
            .filter(|e| e["kind"] == json!("tool_call"))
            .filter_map(|e| e["data"]["step"].as_u64())
            .collect()
    }

    fn has_kind(session_file: &PathBuf, kind: &str) -> bool {
        events_of(session_file)
            .iter()
            .any(|e| e["kind"] == json!(kind))
    }

    #[test]
    fn a_store_failure_before_the_effect_aborts_the_step() {
        let ws = temp_ws("store-proposed-fail");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-store-fail", "write out.txt :: alfa")
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-store-fail").unwrap();
        crate::store::test_faults::fail_next_proposed_for("sesja-store-fail");

        let report = run("write out.txt :: alfa", &config(&ws, true));
        assert_eq!(report.status, "FAILED_STORE", "{}", report.reason);
        assert!(
            !ws.join("out.txt").exists(),
            "bez wiersza `proposed` nie wolno wykonac efektu"
        );
        assert!(
            transcript_has(&report.session, "store_error"),
            "awaria stanu musi byc widoczna w transkrypcie"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn a_store_failure_after_the_effect_reports_unknown_and_does_not_repeat() {
        let ws = temp_ws("store-complete-fail");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-complete-fail", "write out.txt :: alfa")
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-complete-fail").unwrap();
        crate::store::test_faults::fail_next_complete_for("sesja-complete-fail");

        let report = run("write out.txt :: alfa", &config(&ws, true));
        assert_eq!(report.status, "DONE_UNVERIFIED", "{}", report.reason);
        assert_eq!(
            fs::read_to_string(ws.join("out.txt")).unwrap(),
            "alfa",
            "efekt zaszedl przed bledem zapisu"
        );
        let steps = store.steps_for_session("sesja-complete-fail").unwrap();
        assert_eq!(
            steps[0].status, "proposed",
            "wynik nie zostal zapisany, wiec krok zostaje proposed"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn a_store_read_failure_aborts_before_the_effect() {
        let ws = temp_ws("store-fetch-fail");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-fetch-fail", "write out.txt :: alfa")
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-fetch-fail").unwrap();
        crate::store::test_faults::fail_next_fetch_for("sesja-fetch-fail");

        let report = run("write out.txt :: alfa", &config(&ws, true));
        assert_eq!(report.status, "FAILED_STORE", "{}", report.reason);
        assert!(
            !ws.join("out.txt").exists(),
            "bez odczytu stanu nie wolno wykonac efektu"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn step_is_persisted_after_run() {
        let ws = temp_ws("persist");
        let report = run("write out.txt :: alfa", &config(&ws, false));
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert_eq!(fs::read_to_string(ws.join("out.txt")).unwrap(), "alfa");

        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).expect("wskaznik .agent/resume");
        let steps = store.steps_for_session(&id).unwrap();
        assert_eq!(steps.len(), 1, "krok musi trafic do tabeli steps");
        assert_eq!(steps[0].status, "done");
        assert!(
            steps[0].result_json.is_some(),
            "wynik kroku musi byc zapisany"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// At-most-once w obrebie jednej tury (runda 10 tez): tura przerwana
    /// crashem wznawia sie od swojego `base_step`, krok `done` jest odtwarzany
    /// z zapisanego wyniku bez powtarzania efektu.
    #[test]
    fn crashed_turn_replays_its_done_step_without_repeating_effect() {
        let ws = temp_ws("resume-done");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-crash", "write out.txt :: alfa")
            .unwrap();
        let turn = store.open_turn("sesja-crash").unwrap();
        assert_eq!(turn.base_step, 1, "pierwsza tura startuje od kroku 1");
        store
            .proposed(
                "sesja-crash",
                1,
                "fs.write",
                &json!({"content":"alfa","path":"out.txt"}).to_string(),
            )
            .unwrap();
        store.complete("sesja-crash", 1, "{\"ok\":true}").unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-crash").unwrap();

        let report = run("write out.txt :: alfa", &config(&ws, true));
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert!(
            !ws.join("out.txt").exists(),
            "krok `done` nie moze wykonac efektu drugi raz (at-most-once)"
        );
        assert!(
            transcript_has(&report.session, "tool_result_cached"),
            "w tej samej turze wynik idzie z zapisanego kroku"
        );
        let steps = store.steps_for_session("sesja-crash").unwrap();
        assert_eq!(steps.len(), 1, "bez duplikatu kroku");
        assert_eq!(
            store.turns_for_session("sesja-crash").unwrap()[0].status,
            "done",
            "tura zamknieta po przebiegu"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3 (#5): `fs.write` jest idempotentny (pełna treść + rename), więc krok
    /// przerwany przed wynikiem wolno wykonać ponownie — plik powstaje raz,
    /// bez duplikatu treści. Dotyczy `proposed` po crashu i `abandoned`.
    #[test]
    fn crashed_write_is_retried_without_duplicating_content() {
        for (tag, seed_abandoned) in [("proposed", false), ("abandoned", true)] {
            let ws = temp_ws(&format!("resume-write-{tag}"));
            let session = format!("sesja-write-{tag}");
            let store = Store::for_workspace(&ws);
            store.init().unwrap();
            store
                .create_session(&session, "write out.txt :: alfa")
                .unwrap();
            store.open_turn(&session).unwrap();
            store
                .proposed(
                    &session,
                    1,
                    "fs.write",
                    &json!({"content":"alfa","path":"out.txt"}).to_string(),
                )
                .unwrap();
            if seed_abandoned {
                store
                    .mark_abandoned(&session, 1, "{\"skipped\":\"crash\"}")
                    .unwrap();
            }
            fs::create_dir_all(ws.join(".agent")).unwrap();
            fs::write(ws.join(".agent/resume"), &session).unwrap();

            let report = run("write out.txt :: alfa", &config(&ws, true));
            assert_eq!(report.status, "DONE", "{}", report.reason);
            assert_eq!(
                fs::read_to_string(ws.join("out.txt")).unwrap(),
                "alfa",
                "krok idempotentny po crashu wolno powtorzyc ({tag})"
            );
            let steps = store.steps_for_session(&session).unwrap();
            assert_eq!(steps.len(), 1, "bez duplikatu kroku");
            assert_eq!(steps[0].status, "done");
            assert!(
                !has_kind(&report.session, "tool_result_unknown"),
                "idempotentny zapis nie jest unknown"
            );
            let _ = fs::remove_dir_all(&ws);
        }
    }

    /// Runda 10: po zakonczonej turze to samo wywolanie z innymi argumentami
    /// jest nowym krokiem (bez DENIED), a nie powtorka historii.
    #[test]
    fn new_turn_can_reuse_a_call_with_other_arguments() {
        let ws = temp_ws("args-after-history");
        let first = run("write a.txt :: alfa", &config(&ws, false));
        assert_eq!(first.status, "DONE", "{}", first.reason);
        let second = run("write a.txt :: beta", &config(&ws, true));
        assert_eq!(second.status, "DONE", "{}", second.reason);
        assert_eq!(second.denied, 0, "historia nie moze dawac DENIED");
        assert_eq!(fs::read_to_string(ws.join("a.txt")).unwrap(), "beta");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).unwrap();
        let ids: Vec<i64> = store
            .steps_for_session(&id)
            .unwrap()
            .iter()
            .map(|r| r.step_id)
            .collect();
        assert_eq!(ids, vec![1, 2], "nowy krok dostaje nowy numer");
        let _ = fs::remove_dir_all(&ws);
    }

    /// Runda 9: odczyt nie jest dryfem. Ta sama sekwencja na tym samym pliku
    /// (`fs.read -> fs.write -> fs.read`) musi przejsc bez odmowy.
    #[test]
    fn read_write_read_has_no_drift() {
        let ws = temp_ws("read-write-read");
        fs::write(ws.join("a.txt"), "alfa").unwrap();
        let report = run(
            "read a.txt; write a.txt :: beta; read a.txt",
            &config(&ws, false),
        );
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert_eq!(report.denied, 0, "zadnej odmowy dryfu");
        assert_eq!(report.drift, 0, "dryf: 0");
        assert_eq!(
            report.tool_calls, 3,
            "wszystkie trzy odczyty/zapis przeszly"
        );
        assert_eq!(fs::read_to_string(ws.join("a.txt")).unwrap(), "beta");
        let _ = fs::remove_dir_all(&ws);
    }

    /// Mutacja powtorzona w oknie 4 nadal jest dryfem.
    #[test]
    fn drift_detects_alternating_mutation_in_window() {
        let ws = temp_ws("drift-window");
        let report = run(
            "write a.txt :: 1; write b.txt :: 2; write a.txt :: 1; write b.txt :: 2",
            &config(&ws, false),
        );
        assert!(
            report.drift >= 1,
            "A,B,A,B mutacji musi byc dryfem (drift={})",
            report.drift
        );
        assert!(
            report.tool_calls < 4,
            "dryf musi zatrzymac powtorzone wywolanie (tool_calls={})",
            report.tool_calls
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// Ten sam zapis dwa razy w oknie: odmowa, plik zostaje z pierwszego razu.
    #[test]
    fn repeated_write_is_still_drift() {
        let ws = temp_ws("write-drift");
        let report = run(
            "write a.txt :: alfa; write a.txt :: alfa",
            &config(&ws, false),
        );
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert_eq!(report.drift, 1, "powtorzona mutacja to dryf");
        assert_eq!(report.denied, 1);
        assert_eq!(report.tool_calls, 1, "drugi zapis nie wykonuje sie");
        assert_eq!(fs::read_to_string(ws.join("a.txt")).unwrap(), "alfa");
        let _ = fs::remove_dir_all(&ws);
    }

    /// `fs.append` to mutacja: dwa razy ta sama tresc = dryf, ale append + read
    /// (nawet na tym samym pliku) = brak dryfu.
    #[test]
    fn append_twice_drifts_but_append_then_read_does_not() {
        let ws = temp_ws("append-drift");
        let drifty = run("append a.txt :: x; append a.txt :: x", &config(&ws, false));
        assert_eq!(drifty.status, "DONE", "{}", drifty.reason);
        assert_eq!(drifty.drift, 1, "powtorzony append to mutacja");
        assert_eq!(drifty.tool_calls, 1, "drugi append nie wykonuje sie");
        assert_eq!(fs::read_to_string(ws.join("a.txt")).unwrap(), "x");

        let ws2 = temp_ws("append-read");
        let clean = run("append b.txt :: y; read b.txt", &config(&ws2, false));
        assert_eq!(clean.status, "DONE", "{}", clean.reason);
        assert_eq!(clean.denied, 0, "brak odmowy");
        assert_eq!(clean.drift, 0, "append + read to nie dryf");
        assert_eq!(fs::read_to_string(ws2.join("b.txt")).unwrap(), "y");
        let _ = fs::remove_dir_all(&ws);
        let _ = fs::remove_dir_all(&ws2);
    }

    /// `fs.append` poza workspace: odmowa scope guardu, plik nie powstaje.
    #[test]
    fn append_outside_workspace_is_denied_and_creates_nothing() {
        let ws = temp_ws("append-scope");
        let name = format!("escape-{}.txt", unique_suffix());
        let task = format!("append ../{} :: nie powinno powstac", name);
        let report = run(&task, &config(&ws, false));
        assert!(report.denied >= 1, "scope guard musi odmowic");
        assert_eq!(report.drift, 0, "to bramka zakresu, nie dryf");
        assert!(
            !ws.parent().unwrap().join(&name).exists(),
            "plik poza workspace nie moze powstac"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    #[test]
    fn notify_writes_outbox_row_in_step_transaction() {
        let ws = temp_ws("outbox");
        let report = run("notify hej", &config(&ws, false));
        assert_eq!(report.status, "DONE", "{}", report.reason);
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).unwrap();
        let rows = store.outbox_for_session(&id).unwrap();
        assert_eq!(rows.len(), 1, "notify.send musi trafic do tabeli outbox");
        assert!(rows[0].contains("hej"));
        let steps = store.steps_for_session(&id).unwrap();
        assert_eq!(steps[0].status, "done");
        assert_eq!(steps[0].tool, "notify.send");
        let _ = fs::remove_dir_all(&ws);
    }

    /// Runda 10: nowa tura po zakonczonej turze nie zaczyna sie od kroku 1.
    /// Pierwszy krok = `max(step_id w sesji) + 1`, w SQLite i w evencie JSONL.
    #[test]
    fn new_turn_continues_the_session_numbering() {
        let ws = temp_ws("turn-numbering");
        let first = run(
            "read a.txt; write a.txt :: beta; read a.txt",
            &config(&ws, false),
        );
        assert_eq!(first.status, "DONE", "{}", first.reason);
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).expect("wskaznik sesji");
        let ids = |s: &Store| {
            s.steps_for_session(&id)
                .unwrap()
                .iter()
                .map(|r| r.step_id)
                .collect::<Vec<_>>()
        };
        assert_eq!(ids(&store), vec![1, 2, 3], "pierwsza tura: kroki 1..3");

        let second = run("read a.txt", &config(&ws, true));
        assert_eq!(second.status, "DONE", "{}", second.reason);
        assert_eq!(
            ids(&store),
            vec![1, 2, 3, 4],
            "pierwszy krok nowej tury to max+1"
        );
        assert_eq!(
            tool_call_steps(&second.session).last().copied(),
            Some(4),
            "event JSONL liczy dalej, bez powrotu do 1"
        );
        assert!(
            !has_kind(&second.session, "tool_result_cached"),
            "kroki z poprzedniej tury nie moga byc odtwarzane"
        );
    }

    /// Runda 10: powtorzone wywolanie z poprzedniej tury wykonuje sie naprawde —
    /// swiezy `fs.read` widzi aktualna tresc, nie zapamietany blad.
    #[test]
    fn old_result_is_not_replayed_in_a_new_turn() {
        let ws = temp_ws("fresh-read");
        let first = run("read a.txt", &config(&ws, false));
        assert_eq!(first.status, "DONE", "{}", first.reason);
        assert!(!ws.join("a.txt").exists(), "pierwszy odczyt: brak pliku");
        fs::write(ws.join("a.txt"), "swieza tresc").unwrap();

        let second = run("read a.txt", &config(&ws, true));
        assert_eq!(second.status, "DONE", "{}", second.reason);
        let events = events_of(&second.session);
        let last = events
            .iter()
            .rev()
            .find(|e| e["kind"] == json!("tool_result"))
            .expect("wynik fs.read");
        assert_eq!(
            last["data"]["ok"],
            json!(true),
            "odczyt musi widziec plik: {}",
            last
        );
        assert!(
            last["data"]["output"]["content"]
                .as_str()
                .unwrap_or("")
                .contains("swieza tresc"),
            "wynik musi byc swiezy: {}",
            last
        );
        assert!(
            !has_kind(&second.session, "tool_result_cached"),
            "poprzednia tura to historia, nie cache"
        );
    }

    /// Runda 10: `--resume` po zapisie dopisuje obie tury do tego samego pliku.
    #[test]
    fn resume_after_append_keeps_both_turns() {
        let ws = temp_ws("resume-append");
        let first = run("append a.txt :: alfa", &config(&ws, false));
        assert_eq!(first.status, "DONE", "{}", first.reason);
        let second = run("append a.txt :: beta", &config(&ws, true));
        assert_eq!(second.status, "DONE", "{}", second.reason);
        assert_eq!(fs::read_to_string(ws.join("a.txt")).unwrap(), "alfabeta");
        assert_eq!(second.denied, 0, "zero odmow");
        assert_eq!(second.drift, 0, "dryf: 0");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).unwrap();
        let ids: Vec<i64> = store
            .steps_for_session(&id)
            .unwrap()
            .iter()
            .map(|r| r.step_id)
            .collect();
        assert_eq!(ids, vec![1, 2], "dopisanie z nowej tury to nowy krok");
        let _ = fs::remove_dir_all(&ws);
    }

    /// Ta sama tura nie moze wygenerowac dwoch roznych wywolan z jednym `step_id`
    /// (ta regula zostaje w mocy — patrz `mcp::tests::repeated_step_id_...`).
    #[test]
    fn one_turn_never_reuses_a_step_id() {
        let ws = temp_ws("unique-ids");
        let report = run(
            "write a.txt :: 1; write b.txt :: 2; append c.txt :: 3",
            &config(&ws, false),
        );
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert_eq!(tool_call_steps(&report.session), vec![1, 2, 3]);
        let _ = fs::remove_dir_all(&ws);
    }

    /// Runda 11 (M1): poziom `pro` dokłada do kontekstu trafienia z historii
    /// (FTS po `transcripts`); puste zapytanie nie dokłada nic i nie bladzi.
    #[test]
    fn pro_level_appends_history_hits_to_context() {
        let ws = temp_ws("pro-historia");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .append_transcript(
                "stara-sesja",
                Some(2),
                "tool_result",
                "{\"kind\":\"tool_result\",\"data\":{\"output\":\"raport kwartalny gotowy\"}}",
            )
            .unwrap();

        let section = history_section(&ws, "pokaz raport");
        assert!(
            section.contains("TRAFIENIA Z HISTORII"),
            "sekcja historii: {section}"
        );
        assert!(section.contains("stara-sesja"), "skad trafienie: {section}");
        assert!(history_section(&ws, ":: ;").is_empty(), "puste zapytanie");
        let _ = fs::remove_dir_all(&ws);
    }

    // ── Runda 15: tryb `ask` ───────────────────────────────────────────────

    /// Odmowa użytkownika: efekt nie powstaje, transkrypt ma `USER_DENIED`,
    /// licznik odmów rośnie, a sesja nie kończy się `FAILED_STALLED`.
    #[test]
    fn ask_mode_user_denial_blocks_the_effect() {
        let ws = temp_ws("ask-deny");
        let (approver, handle) = Approver::channel();
        let asked = std::thread::spawn(move || {
            let mut seen = Vec::new();
            while let Some(request) = handle.recv() {
                seen.push(request.clone());
                // `n`: odmowa. Jedna prośba wystarcza — dalej mock kończy.
                handle.answer(false);
                if !seen.is_empty() {
                    break;
                }
            }
            seen
        });
        let mut cfg = config(&ws, false);
        cfg.approver = Some(approver);
        let report = run("write nota.txt :: tresc", &cfg);
        let seen = asked.join().unwrap();

        assert_eq!(seen.len(), 1, "jedna prosba o zgode na fs.write");
        assert_eq!(seen[0].tool, "fs.write");
        assert_eq!(seen[0].arg, "nota.txt");
        assert!(
            !ws.join("nota.txt").exists(),
            "odmowa nie moze utworzyc pliku"
        );
        assert_eq!(report.denied, 1, "licznik odmow rosnie");
        assert_eq!(report.tool_calls, 0, "narzedzie nie poszlo");
        assert_eq!(
            report.status, "DONE",
            "odmowa nie zabija sesji: {}",
            report.reason
        );
        assert!(
            transcript_has(&report.session, "USER_DENIED"),
            "transkrypt musi miec powod USER_DENIED"
        );
        assert!(
            events_of(&report.session).iter().any(
                |e| e["kind"] == json!("denied") && e["data"]["reason"] == json!("USER_DENIED")
            ),
            "zdarzenie `denied` z reason USER_DENIED"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// Zgoda: ten sam przebieg, plik powstaje, licznik odmów zostaje na zerze.
    #[test]
    fn ask_mode_user_approval_runs_the_tool() {
        let ws = temp_ws("ask-allow");
        let (approver, handle) = Approver::channel();
        let asked = std::thread::spawn(move || {
            let request = handle.recv();
            handle.answer(true);
            request
        });
        let mut cfg = config(&ws, false);
        cfg.approver = Some(approver);
        let report = run("write nota.txt :: tresc", &cfg);
        let request = asked.join().unwrap().expect("prosba o zgode");

        assert_eq!(request.tool, "fs.write");
        assert_eq!(
            fs::read_to_string(ws.join("nota.txt")).unwrap(),
            "tresc",
            "zgoda wykonuje efekt"
        );
        assert_eq!(report.denied, 0, "zgoda to nie odmowa");
        assert_eq!(report.tool_calls, 1);
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert!(!transcript_has(&report.session, "USER_DENIED"));
        let _ = fs::remove_dir_all(&ws);
    }

    /// `fs.read` nie ma efektu ubocznego — w trybie `ask` nie pyta o zgodę.
    #[test]
    fn ask_mode_does_not_ask_about_read_only_tools() {
        let ws = temp_ws("ask-read");
        fs::write(ws.join("a.txt"), "alfa").unwrap();
        let (approver, handle) = Approver::channel();
        let mut cfg = config(&ws, false);
        cfg.approver = Some(approver);
        // Bez odpowiedzi: gdyby agent zapytał o `fs.read`, `run` stanąłby na
        // bramce i test nie doszedłby do asercji.
        let report = run("read a.txt", &cfg);
        assert!(handle.try_recv().is_none(), "fs.read nie pyta o zgode");
        assert_eq!(report.denied, 0);
        assert_eq!(report.tool_calls, 1);
        assert_eq!(report.status, "DONE", "{}", report.reason);
        let _ = fs::remove_dir_all(&ws);
    }

    // ── T3 (#5): klasy efektu, `unknown` i retry ───────────────────────────

    /// Test JEDNOSTKOWY predykatu klasyfikacji (nie dowod end-to-end —
    /// te sa `transport_fault_after_the_effect_...` i
    /// `io_error_after_a_non_idempotent_tool_...`). Pilnuje tabeli decyzji.
    #[test]
    fn unknown_classification_is_read_safe_and_conservative_for_effects() {
        use tools::EffectClass::{Idempotent, Irreversible, NonIdempotent, Read};

        assert!(
            !effect_may_be_unknown(Read, true, Some("IO_ERROR")),
            "odczyt nie ma efektu — blad to failed, nie unknown"
        );
        assert!(
            effect_may_be_unknown(NonIdempotent, true, None),
            "awaria transportu przy append: efekt mogl zajsc"
        );
        assert!(
            effect_may_be_unknown(Idempotent, false, Some("IO_ERROR")),
            "IO_ERROR narzedzia tez moze znaczyc efekt po efekcie"
        );
        assert!(
            effect_may_be_unknown(NonIdempotent, false, Some("UNKNOWN")),
            "perimetr 0.3 mowi wprost UNKNOWN — rdzen nie moze tego zgubic"
        );
        assert!(
            effect_may_be_unknown(NonIdempotent, false, Some("SKIPPED")),
            "historyczny SKIPPED z perimetru 0.2 znaczy to samo"
        );
        assert!(
            !effect_may_be_unknown(Read, false, Some("UNKNOWN")),
            "nawet jawny UNKNOWN przy odczycie nie wymaga unknown w rdzeniu"
        );
        assert!(effect_may_be_unknown(Irreversible, true, None));
        assert!(
            !effect_may_be_unknown(Idempotent, false, Some("DENIED")),
            "jawna odmowa to failed bez efektu"
        );
        assert!(!effect_may_be_unknown(
            NonIdempotent,
            false,
            Some("SCHEMA_ERROR")
        ));
        assert!(!effect_may_be_unknown(NonIdempotent, false, None));
        // Crash: read/idempotent wolno powtorzyc, reszta to unknown.
        assert!(Read.retry_after_crash());
        assert!(Idempotent.retry_after_crash());
        assert!(!NonIdempotent.retry_after_crash());
        assert!(!Irreversible.retry_after_crash());
    }

    /// Blad `fs.read` nie konczy sesji jako `unknown` — kolejny krok moze
    /// sprobowac jeszcze raz (tu: drugi odczyt tego samego, nieistniejacego pliku).
    #[test]
    fn read_error_can_be_retried_and_is_not_unknown() {
        let ws = temp_ws("read-retry");
        let report = run("read brak.txt; read brak.txt", &config(&ws, false));
        assert_eq!(report.status, "DONE", "{}", report.reason);
        assert_eq!(report.tool_calls, 2, "oba odczyty poszly");
        assert!(
            !has_kind(&report.session, "tool_result_unknown"),
            "odczyt nie moze produkowac unknown"
        );

        let results: Vec<_> = events_of(&report.session)
            .into_iter()
            .filter(|e| e["kind"] == json!("tool_result"))
            .collect();
        assert_eq!(results.len(), 2);
        for result in &results {
            assert_eq!(result["data"]["ok"], json!(false), "{}", result);
            assert_eq!(
                result["data"]["effect_class"],
                json!("read"),
                "event v3 niesie klase efektu: {}",
                result
            );
        }

        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).unwrap();
        let steps = store.steps_for_session(&id).unwrap();
        assert_eq!(steps.len(), 2, "kazda proba to osobny krok");
        assert!(steps.iter().all(|s| s.status == "done"));
        let _ = fs::remove_dir_all(&ws);
    }

    /// `fs.append` przerwany crashem: krok jest `unknown`, efekt nie jest
    /// powtorzony, a model widzi wprost „nie powtarzaj”.
    #[test]
    fn append_after_crash_is_unknown_and_is_not_repeated() {
        let ws = temp_ws("append-crash-unknown");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-append-crash", "append out.txt :: alfa")
            .unwrap();
        store.open_turn("sesja-append-crash").unwrap();
        store
            .proposed(
                "sesja-append-crash",
                1,
                "fs.append",
                &json!({"path": "out.txt", "content": "alfa"}).to_string(),
            )
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-append-crash").unwrap();

        let report = run("append out.txt :: alfa", &config(&ws, true));
        assert_eq!(report.status, "UNKNOWN", "{}", report.reason);
        assert!(
            !ws.join("out.txt").exists(),
            "krok po crashu nie moze wykonac efektu (at-most-once)"
        );
        assert!(
            report.reason.contains("nie powtarzaj"),
            "powod musi mowic modelowi, czego nie robic: {}",
            report.reason
        );
        assert!(
            transcript_has(&report.session, "tool_result_unknown"),
            "transkrypt musi niesc zdarzenie unknown"
        );
        assert!(
            transcript_has(&report.session, "nie powtarzaj"),
            "komunikat dla modelu musi byc zapisany"
        );
        assert!(
            !has_kind(&report.session, "tool_call"),
            "nie ma wywolania narzedzia po crashu"
        );
        let unknown_event = events_of(&report.session)
            .into_iter()
            .find(|e| e["kind"] == json!("tool_result_unknown"))
            .expect("event tool_result_unknown");
        assert_eq!(
            unknown_event["data"]["effect_class"],
            json!("non_idempotent")
        );

        let steps = store.steps_for_session("sesja-append-crash").unwrap();
        assert_eq!(steps[0].status, "unknown");
        let note = steps[0].result_json.as_deref().unwrap_or("");
        assert!(
            note.contains("\"effect_class\":\"non_idempotent\"")
                && note.contains("\"tool\":\"fs.append\""),
            "nota unknown musi niesc klase i narzedzie z wiersza: {}",
            note
        );
        assert_eq!(
            store.task("sesja-append-crash").unwrap().unwrap().status,
            "unknown",
            "zadanie nie moze klamac `failed`, gdy efekt mogl zajsc"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3 (#5): klasa pochodzi z zapisanego wiersza, nie z biezacej propozycji.
    /// Model moze pod tym samym `step_id` zaproponowac `fs.read`, ale niepewny
    /// jest stary `fs.append` — wynik to `unknown` z klasa `non_idempotent`.
    #[test]
    fn crash_class_comes_from_the_stored_row_not_the_new_action() {
        let ws = temp_ws("crash-row-class");
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-row-class", "read out.txt")
            .unwrap();
        store.open_turn("sesja-row-class").unwrap();
        store
            .proposed(
                "sesja-row-class",
                1,
                "fs.append",
                &json!({"path": "out.txt", "content": "alfa"}).to_string(),
            )
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-row-class").unwrap();

        let report = run("read out.txt", &config(&ws, true));
        assert_eq!(report.status, "UNKNOWN", "{}", report.reason);
        assert!(
            !transcript_has(&report.session, "tool_result_skipped"),
            "to nie jest stare `abandoned`, tylko niepewny efekt"
        );
        assert!(
            !has_kind(&report.session, "tool_call"),
            "inna propozycja nie moze wykonac starego efektu"
        );
        let unknown_event = events_of(&report.session)
            .into_iter()
            .find(|e| e["kind"] == json!("tool_result_unknown"))
            .expect("event tool_result_unknown");
        assert_eq!(unknown_event["data"]["tool"], json!("fs.append"));
        assert_eq!(
            unknown_event["data"]["effect_class"],
            json!("non_idempotent"),
            "klasa z wiersza, nie z biezacego fs.read"
        );

        let steps = store.steps_for_session("sesja-row-class").unwrap();
        assert_eq!(steps[0].status, "unknown");
        let note = steps[0].result_json.as_deref().unwrap_or("");
        assert!(
            note.contains("\"effect_class\":\"non_idempotent\"")
                && note.contains("\"tool\":\"fs.append\""),
            "result_json musi opisac stary krok: {}",
            note
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3 (#5): `fs.append` jest nieidempotentny, `memory.ingest` jest
    /// idempotentny (nadpisuje notatke, index jest dedupowany) — klasa steruje
    /// retry po crashu, nie nazwa „ingest”.
    #[test]
    fn ingest_after_crash_is_retried_because_it_overwrites() {
        let ws = temp_ws("ingest-crash");
        fs::write(ws.join("nota.md"), "tresc").unwrap();
        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        store
            .create_session("sesja-ingest", "ingest nota.md :: Nota")
            .unwrap();
        store.open_turn("sesja-ingest").unwrap();
        store
            .proposed(
                "sesja-ingest",
                1,
                "memory.ingest",
                &json!({"path": "nota.md", "title": "Nota"}).to_string(),
            )
            .unwrap();
        fs::create_dir_all(ws.join(".agent")).unwrap();
        fs::write(ws.join(".agent/resume"), "sesja-ingest").unwrap();

        let report = run("ingest nota.md :: Nota", &config(&ws, true));
        assert_eq!(report.status, "DONE", "{}", report.reason);
        let index = fs::read_to_string(ws.join(".agent-memory/vault/index.md")).unwrap();
        assert_eq!(
            index.matches("[Nota](nota.md)").count(),
            1,
            "powtorka ingestu nie dubluje wpisu: {}",
            index
        );
        let steps = store.steps_for_session("sesja-ingest").unwrap();
        assert_eq!(steps[0].status, "done");
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3 (#5) end-to-end: transport pada PO efekcie. Fake serwer MCP wykonuje
    /// dopisanie do pliku i konczy proces bez odpowiedzi, wiec klient dostaje
    /// blad transportu. Petla musi uznac krok za `unknown`, nie `failed`,
    /// i nie powtorzyc efektu.
    #[test]
    fn transport_fault_after_the_effect_is_unknown_and_does_not_repeat() {
        use std::os::unix::fs::PermissionsExt;

        let ws = temp_ws("transport-unknown");
        let script = ws.join("fake-mcp.sh");
        let body = r#"#!/bin/sh
while IFS= read -r line; do
  case "$line" in
    *'"method":"initialize"'*) printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","contractVersion":"0.2"}}' ;;
    *'"method":"tools/list"'*) printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"fs.append","inputSchema":{"type":"object","properties":{"path":{"type":"string"},"content":{"type":"string"}},"required":["path","content"]}}]}}' ;;
    *'"method":"tools/call"'*) printf '%s' 'dopisek' >> "__WS__/out.txt"; exit 0 ;;
  esac
done
"#
        .replace("__WS__", ws.to_str().unwrap());
        fs::write(&script, body).unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();

        let client = McpClient::spawn_at(&script, &ws).expect("fake serwer MCP");
        let mut cfg = config(&ws, false);
        cfg.mcp = true;
        let report = run_with_client("append out.txt :: dopisek", &cfg, Some(client));

        assert_eq!(report.status, "UNKNOWN", "{}", report.reason);
        assert!(
            report.reason.contains("nie powtarzaj"),
            "powod: {}",
            report.reason
        );
        assert_eq!(
            fs::read_to_string(ws.join("out.txt")).unwrap(),
            "dopisek",
            "efekt zaszedl dokladnie raz"
        );
        assert_eq!(
            tool_call_steps(&report.session),
            vec![1],
            "brak powtorki po bledzie transportu"
        );
        let unknown_event = events_of(&report.session)
            .into_iter()
            .find(|e| e["kind"] == json!("tool_result_unknown"))
            .expect("event tool_result_unknown");
        assert_eq!(
            unknown_event["data"]["effect_class"],
            json!("non_idempotent")
        );
        assert_eq!(
            unknown_event["data"]["reason"],
            json!("effect_may_have_happened")
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// T3 (#5): perimetr 0.3 moze sam zwrocic kod `UNKNOWN` (np. po crashu
    /// `fs.append`). Rdzen musi to rozpoznac jako „nie powtarzaj”, a nie
    /// zamienic na `failed` — inaczej model powtorzy efekt pod nowym krokiem.
    #[test]
    fn perimeter_unknown_code_is_unknown_not_failed() {
        use std::os::unix::fs::PermissionsExt;

        let ws = temp_ws("perimeter-unknown");
        let script = ws.join("fake-mcp.sh");
        let body = r#"#!/bin/sh
while IFS= read -r line; do
  case "$line" in
    *'"method":"initialize"'*) printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05","contractVersion":"0.3"}}' ;;
    *'"method":"tools/list"'*) printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"fs.append","inputSchema":{"type":"object","properties":{"path":{"type":"string"},"content":{"type":"string"}},"required":["path","content"]}}]}}' ;;
    *'"method":"tools/call"'*) printf '%s\n' '{"jsonrpc":"2.0","id":3,"result":{"isError":true,"structuredContent":{"error":"UNKNOWN","message":"krok przerwany — unknown — nie powtarzaj"}}}' ;;
    *'"method":"shutdown"'*) printf '%s\n' '{"jsonrpc":"2.0","id":4,"result":null}'; exit 0 ;;
  esac
done
"#
        .to_string();
        fs::write(&script, body).unwrap();
        fs::set_permissions(&script, fs::Permissions::from_mode(0o755)).unwrap();

        let client = McpClient::spawn_at(&script, &ws).expect("fake serwer MCP");
        let mut cfg = config(&ws, false);
        cfg.mcp = true;
        let report = run_with_client("append out.txt :: dopisek", &cfg, Some(client));

        assert_eq!(report.status, "UNKNOWN", "{}", report.reason);
        assert!(
            report.reason.contains("nie powtarzaj"),
            "powod: {}",
            report.reason
        );
        assert!(
            !ws.join("out.txt").exists(),
            "UNKNOWN z perimetru nie moze wywolac narzedzia drugi raz"
        );
        assert_eq!(tool_call_steps(&report.session), vec![1]);
        let unknown_event = events_of(&report.session)
            .into_iter()
            .find(|e| e["kind"] == json!("tool_result_unknown"))
            .expect("event tool_result_unknown");
        assert_eq!(unknown_event["data"]["code"], json!("UNKNOWN"));
        assert_eq!(
            unknown_event["data"]["reason"],
            json!("effect_may_have_happened")
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// `IO_ERROR` narzedzia po efekcie (append/notify) to `unknown`, nie
    /// `failed` — i nie ma drugiego wywolania.
    #[test]
    fn io_error_after_a_non_idempotent_tool_is_unknown_not_failed() {
        let ws = temp_ws("notify-io-unknown");
        // Plik outboxu jest katalogiem: zapis konczy sie IO_ERROR po stronie
        // narzedzia, choc z zewnatrz nie wiadomo, czy cokolwiek trafilo.
        fs::create_dir_all(ws.join(".agent").join("outbox").join("notifications.log")).unwrap();

        let report = run("notify hej", &config(&ws, false));
        assert_eq!(report.status, "UNKNOWN", "{}", report.reason);
        assert!(
            report.reason.contains("nie powtarzaj"),
            "powod: {}",
            report.reason
        );
        assert_eq!(
            tool_call_steps(&report.session),
            vec![1],
            "brak powtorki po bledzie — dokladnie jedno wywolanie"
        );
        assert!(
            transcript_has(&report.session, "tool_result_unknown"),
            "unknown musi byc widoczne w transkrypcie"
        );

        let store = Store::for_workspace(&ws);
        store.init().unwrap();
        let id = crate::read_resume_pointer(&ws).unwrap();
        let steps = store.steps_for_session(&id).unwrap();
        assert_eq!(steps[0].status, "unknown", "krok nie jest failed");
        assert_eq!(
            store.task(&id).unwrap().unwrap().status,
            "unknown",
            "zadanie ma trzy wyniki, nie dwa"
        );
        let _ = fs::remove_dir_all(&ws);
    }

    /// Minimalny konsument v2: zna tylko `kind` i pola z v2. Nieznany `kind`
    /// pomija, nieznane pola ignoruje — dokladnie tak, jak frontend Fazy C.
    /// Zwraca widok, ktory v2 umie zbudowac z transkryptu v3.
    fn v2_view(events: &[serde_json::Value]) -> (String, u64, u64) {
        let known = [
            "task",
            "thought",
            "tool_call",
            "tool_result",
            "tool_result_cached",
            "tool_result_skipped",
            "denied",
            "store",
            "store_error",
            "error",
            "repair",
            "gate",
            "summary",
        ];
        let (mut status, mut steps, mut tools) = (String::new(), 0u64, 0u64);
        for event in events {
            let kind = event["kind"].as_str().unwrap_or("");
            if !known.contains(&kind) {
                continue; // v2 pomija nieznany kind (np. tool_result_unknown)
            }
            let data = &event["data"];
            match kind {
                "thought" => steps += 1,
                "tool_result" | "tool_result_cached" | "tool_result_skipped" => tools += 1,
                "summary" => {
                    status = data["status"].as_str().unwrap_or("").to_string();
                    steps = data["steps"].as_u64().unwrap_or(steps);
                    tools = data["tool_calls"].as_u64().unwrap_or(tools);
                }
                _ => {}
            }
        }
        (status, steps, tools)
    }

    /// Eventy v3: `tool_call`/`tool_result` niosa `effect_class`, a PRAWDZIWY
    /// konsument v2 (powyzej) czyta je dalej bez bledu — nowe pole i nowy
    /// `kind` sa pomijalne, nie zmieniaja znaczenia starych pol.
    #[test]
    fn v3_events_carry_effect_class_and_stay_readable_for_v2() {
        let ws = temp_ws("events-v3");
        let report = run("write a.txt :: alfa", &config(&ws, false));
        assert_eq!(report.status, "DONE", "{}", report.reason);

        let events = events_of(&report.session);
        let call = events
            .iter()
            .find(|e| e["kind"] == json!("tool_call"))
            .expect("tool_call");
        assert_eq!(call["data"]["effect_class"], json!("idempotent"));
        assert_eq!(call["data"]["tool"], json!("fs.write"));
        assert!(call["data"]["args"].is_object(), "stare pole zostaje");

        let result = events
            .iter()
            .find(|e| e["kind"] == json!("tool_result"))
            .expect("tool_result");
        assert_eq!(result["data"]["effect_class"], json!("idempotent"));
        assert!(
            result["data"]["step"].as_u64().is_some(),
            "stare pole `step`"
        );
        assert!(result["data"]["ok"].is_boolean(), "stare pole `ok`");

        // Ten sam transkrypt widziany oczami v2 daje pelny, poprawny obraz.
        let (status, steps, tools) = v2_view(&events);
        assert_eq!((status.as_str(), steps, tools), ("DONE", 2, 1));

        // Transkrypt z `tool_result_unknown`: v2 go pomija i nadal czyta
        // `summary` (status `UNKNOWN` to dla niego zwykly string).
        let unknown_ws = temp_ws("events-v3-unknown");
        fs::create_dir_all(
            unknown_ws
                .join(".agent")
                .join("outbox")
                .join("notifications.log"),
        )
        .unwrap();
        let unknown = run("notify hej", &config(&unknown_ws, false));
        assert_eq!(unknown.status, "UNKNOWN", "{}", unknown.reason);
        let unknown_events = events_of(&unknown.session);
        assert!(
            has_kind(&unknown.session, "tool_result_unknown"),
            "v3 ma nowy kind"
        );
        let (status, steps, tools) = v2_view(&unknown_events);
        assert_eq!(
            (status.as_str(), steps, tools),
            ("UNKNOWN", 1, 1),
            "v2 czyta v3 bez bledu, tylko bez rozroznienia unknown"
        );
        let _ = fs::remove_dir_all(&ws);
        let _ = fs::remove_dir_all(&unknown_ws);
    }
}
