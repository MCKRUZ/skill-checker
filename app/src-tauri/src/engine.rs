//! Bridge to the Python engine (`skillcheck serve`).
//!
//! The engine owns all state and does all the work. This side only starts it (with no console window),
//! writes one JSON request per line to its stdin, and routes each stdout line either to the request that is
//! waiting for it (`{"id", "result"|"error"}`) or to the UI as an `engine-event` (`{"event", "data"}`).

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};
use tokio::sync::oneshot;

type Reply = Result<Value, String>;
type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Reply>>>>;

#[derive(Debug, PartialEq)]
pub enum Line {
    Reply { id: u64, reply: Reply },
    Event(Value),
    Invalid,
}

/// Classify one line the engine wrote to stdout.
pub fn parse_line(line: &str) -> Line {
    let Ok(v) = serde_json::from_str::<Value>(line.trim()) else {
        return Line::Invalid;
    };
    if let Some(id) = v.get("id").and_then(Value::as_u64) {
        let reply = match v.get("error") {
            Some(err) => Err(err
                .get("message")
                .and_then(Value::as_str)
                .map(str::to_owned)
                .unwrap_or_else(|| err.to_string())),
            None => Ok(v.get("result").cloned().unwrap_or(Value::Null)),
        };
        return Line::Reply { id, reply };
    }
    if v.get("event").and_then(Value::as_str).is_some() {
        return Line::Event(v);
    }
    Line::Invalid
}

struct Running {
    child: Child,
    stdin: ChildStdin,
}

pub struct Engine {
    running: Mutex<Option<Running>>,
    pending: Pending,
    next_id: AtomicU64,
}

impl Engine {
    pub fn new() -> Self {
        Self { running: Mutex::new(None), pending: Arc::new(Mutex::new(HashMap::new())), next_id: AtomicU64::new(1) }
    }

    pub fn start(&self, app: &AppHandle) -> Result<(), String> {
        self.stop();
        let (program, args) = engine_command()?;
        let mut cmd = Command::new(&program);
        cmd.args(&args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8");
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = cmd.spawn().map_err(|e| format!("Could not start the engine ({}): {e}", program.display()))?;
        let stdout = child.stdout.take().ok_or("engine stdout unavailable")?;
        let stderr = child.stderr.take().ok_or("engine stderr unavailable")?;
        let stdin = child.stdin.take().ok_or("engine stdin unavailable")?;

        let pending = Arc::clone(&self.pending);
        let out_app = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                match parse_line(&line) {
                    Line::Reply { id, reply } => {
                        if let Some(tx) = pending.lock().expect("pending lock").remove(&id) {
                            let _ = tx.send(reply);
                        }
                    }
                    Line::Event(v) => {
                        let _ = out_app.emit("engine-event", v);
                    }
                    Line::Invalid => log::warn!("engine wrote a non-protocol line: {line}"),
                }
            }
            for (_, tx) in pending.lock().expect("pending lock").drain() {
                let _ = tx.send(Err("The engine stopped".into()));
            }
            let _ = out_app.emit("engine-exit", json!({}));
        });
        let err_app = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                log::info!("engine: {line}");
                let _ = err_app.emit("engine-log", json!({ "line": line }));
            }
        });
        *self.running.lock().expect("running lock") = Some(Running { child, stdin });
        Ok(())
    }

    pub async fn call(&self, method: &str, params: Value) -> Reply {
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = oneshot::channel();
        self.pending.lock().expect("pending lock").insert(id, tx);
        let line = json!({ "id": id, "method": method, "params": params }).to_string() + "\n";
        let written = {
            let mut guard = self.running.lock().expect("running lock");
            match guard.as_mut() {
                Some(r) => r.stdin.write_all(line.as_bytes()).and_then(|_| r.stdin.flush()).map_err(|e| e.to_string()),
                None => Err("The engine is not running".into()),
            }
        };
        if let Err(e) = written {
            self.pending.lock().expect("pending lock").remove(&id);
            return Err(e);
        }
        rx.await.map_err(|_| "The engine stopped".to_string())?
    }

    pub fn stop(&self) {
        if let Some(mut r) = self.running.lock().expect("running lock").take() {
            drop(r.stdin); // closing stdin asks the engine to exit cleanly
            let _ = r.child.kill();
            let _ = r.child.wait();
        }
    }
}

/// Which program runs the engine. `SKILLCHECK_ENGINE_PYTHON` overrides; debug builds use the repo's virtualenv;
/// release builds use the bundled `skillcheck-engine` sidecar next to the app executable.
fn engine_command() -> Result<(PathBuf, Vec<String>), String> {
    let serve = || vec!["-m".to_string(), "skillcheck".to_string(), "serve".to_string()];
    if let Ok(py) = std::env::var("SKILLCHECK_ENGINE_PYTHON") {
        return Ok((PathBuf::from(py), serve()));
    }
    if cfg!(debug_assertions) {
        let venv = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join(".venv");
        let py = if cfg!(windows) { venv.join("Scripts").join("python.exe") } else { venv.join("bin").join("python") };
        if py.is_file() {
            return Ok((py, serve()));
        }
    }
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let dir = exe.parent().ok_or("app folder unknown")?;
    let name = if cfg!(windows) { "skillcheck-engine.exe" } else { "skillcheck-engine" };
    let sidecar = dir.join(name);
    if sidecar.is_file() {
        return Ok((sidecar, vec!["serve".to_string()]));
    }
    Err(format!("The skillcheck engine was not found next to {}", exe.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reply_with_result_is_routed_to_its_request() {
        assert_eq!(parse_line(r#"{"id":7,"result":{"ok":true}}"#), Line::Reply { id: 7, reply: Ok(json!({"ok": true})) });
    }

    #[test]
    fn reply_with_error_carries_the_message() {
        assert_eq!(
            parse_line(r#"{"id":3,"error":{"message":"boom"}}"#),
            Line::Reply { id: 3, reply: Err("boom".into()) }
        );
    }

    #[test]
    fn event_lines_go_to_the_ui() {
        let line = r#"{"event":"check.tool_done","data":{"tool":"cisco"}}"#;
        assert_eq!(parse_line(line), Line::Event(serde_json::from_str(line).unwrap()));
    }

    #[test]
    fn anything_else_is_invalid() {
        assert_eq!(parse_line("Traceback (most recent call last):"), Line::Invalid);
        assert_eq!(parse_line(r#"{"hello":1}"#), Line::Invalid);
    }
}
