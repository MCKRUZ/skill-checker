//! Bridge to the Python engine (`skillcheck serve`).
//!
//! The engine owns all state and does all the work. This side only starts it (with no console window),
//! writes one JSON request per line to its stdin, and routes each stdout line either to the request that is
//! waiting for it (`{"id", "result"|"error"}`) or to the UI as an `engine-event` (`{"event", "data"}`).

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};
use tokio::sync::oneshot;

type Reply = Result<Value, String>;
/// Requests waiting for a reply, each tagged with the engine generation it was sent to.
type Pending = Arc<Mutex<HashMap<u64, (u64, oneshot::Sender<Reply>)>>>;

/// How long the engine gets to cancel its jobs and close its database before its process tree is ended.
const SHUTDOWN_GRACE: Duration = Duration::from_secs(10);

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
    generation: AtomicU64,
}

impl Engine {
    pub fn new() -> Self {
        Self {
            running: Mutex::new(None),
            pending: Arc::new(Mutex::new(HashMap::new())),
            next_id: AtomicU64::new(1),
            generation: AtomicU64::new(0),
        }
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

        let generation = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        let pending = Arc::clone(&self.pending);
        let out_app = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                match parse_line(&line) {
                    Line::Reply { id, reply } => {
                        if let Some((_, tx)) = pending.lock().expect("pending lock").remove(&id) {
                            let _ = tx.send(reply);
                        }
                    }
                    Line::Event(v) => {
                        let _ = out_app.emit("engine-event", v);
                    }
                    Line::Invalid => log::warn!("engine wrote a non-protocol line: {line}"),
                }
            }
            // Only this engine's requests fail; a restarted engine may already have requests of its own.
            for tx in take_generation(&pending, generation) {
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
        let generation = self.generation.load(Ordering::SeqCst);
        self.pending.lock().expect("pending lock").insert(id, (generation, tx));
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
        if let Some(r) = self.running.lock().expect("running lock").take() {
            shutdown(r.child, r.stdin, SHUTDOWN_GRACE);
        }
    }
}

/// Remove and return the reply channels of requests sent to one engine generation.
fn take_generation(pending: &Pending, generation: u64) -> Vec<oneshot::Sender<Reply>> {
    let mut map = pending.lock().expect("pending lock");
    let ids: Vec<u64> = map.iter().filter(|(_, (g, _))| *g == generation).map(|(id, _)| *id).collect();
    ids.into_iter().filter_map(|id| map.remove(&id)).map(|(_, tx)| tx).collect()
}

/// Close the engine's stdin, which asks it to cancel its jobs (ending their process trees) and close its
/// database, and wait up to `grace` for it to exit. Then end its whole process tree: on Windows the virtualenv's
/// python.exe is a launcher with the real interpreter as its child, and `Child::kill` ends only the launcher.
/// Returns true when the engine exited by itself.
fn shutdown(mut child: Child, stdin: ChildStdin, grace: Duration) -> bool {
    drop(stdin);
    let deadline = Instant::now() + grace;
    while Instant::now() < deadline {
        match child.try_wait() {
            Ok(Some(_)) => return true,
            Ok(None) => std::thread::sleep(Duration::from_millis(50)),
            Err(_) => break,
        }
    }
    kill_tree(&mut child);
    let _ = child.wait();
    false
}

fn kill_tree(child: &mut Child) {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let _ = Command::new("taskkill")
            .args(["/T", "/F", "/PID", &child.id().to_string()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }
    let _ = child.kill();
}

/// Which program runs the engine, for every kind of build: `SKILLCHECK_ENGINE_PYTHON` if set, then the bundled
/// `skillcheck-engine` next to the app (the installer, from version 1.0), then this repo's own virtualenv. Until 1.0
/// the app is built for this machine only and runs the engine from the repo, so engine changes need no rebuild.
fn engine_command() -> Result<(PathBuf, Vec<String>), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let dir = exe.parent().ok_or("app folder unknown")?;
    let sidecar = dir.join(if cfg!(windows) { "skillcheck-engine.exe" } else { "skillcheck-engine" });
    let venv = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join(".venv");
    let repo_python = if cfg!(windows) { venv.join("Scripts").join("python.exe") } else { venv.join("bin").join("python") };
    let chosen = std::env::var("SKILLCHECK_ENGINE_PYTHON").ok().map(PathBuf::from);
    choose_engine(chosen, &sidecar, &repo_python, |p: &Path| p.is_file())
}

fn choose_engine(
    chosen: Option<PathBuf>,
    sidecar: &Path,
    repo_python: &Path,
    is_file: impl Fn(&Path) -> bool,
) -> Result<(PathBuf, Vec<String>), String> {
    let serve = || vec!["-m".to_string(), "skillcheck".to_string(), "serve".to_string()];
    if let Some(py) = chosen {
        return Ok((py, serve()));
    }
    if is_file(sidecar) {
        return Ok((sidecar.to_path_buf(), vec!["serve".to_string()]));
    }
    if is_file(repo_python) {
        return Ok((repo_python.to_path_buf(), serve()));
    }
    Err(format!(
        "The skillcheck engine was not found: neither {} nor {} exists.",
        sidecar.display(),
        repo_python.display()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn found(paths: &[&str]) -> impl Fn(&Path) -> bool {
        let set: Vec<PathBuf> = paths.iter().map(PathBuf::from).collect();
        move |p: &Path| set.iter().any(|q| q == p)
    }

    #[test]
    fn a_bundled_engine_next_to_the_app_comes_first() {
        let pick = choose_engine(None, Path::new("app/skillcheck-engine.exe"), Path::new("repo/python.exe"),
                                 found(&["app/skillcheck-engine.exe", "repo/python.exe"]));
        assert_eq!(pick, Ok((PathBuf::from("app/skillcheck-engine.exe"), vec!["serve".to_string()])));
    }

    #[test]
    fn without_a_bundled_engine_the_projects_own_python_runs_it() {
        let pick = choose_engine(None, Path::new("app/skillcheck-engine.exe"), Path::new("repo/python.exe"),
                                 found(&["repo/python.exe"]));
        assert_eq!(pick.map(|(py, args)| (py, args.join(" "))),
                   Ok((PathBuf::from("repo/python.exe"), "-m skillcheck serve".to_string())));
    }

    #[test]
    fn the_override_wins_and_nothing_found_names_both_places() {
        let pick = choose_engine(Some(PathBuf::from("my/python.exe")), Path::new("app/skillcheck-engine.exe"),
                                 Path::new("repo/python.exe"), found(&["app/skillcheck-engine.exe"]));
        assert_eq!(pick.unwrap().0, PathBuf::from("my/python.exe"));
        let none = choose_engine(None, Path::new("app/skillcheck-engine.exe"), Path::new("repo/python.exe"), found(&[]));
        let message = none.unwrap_err();
        assert!(message.contains("skillcheck-engine.exe") && message.contains("repo/python.exe"), "{message}");
    }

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
    fn only_the_stopped_engines_requests_are_failed() {
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));
        let (old_tx, _old_rx) = oneshot::channel();
        let (new_tx, _new_rx) = oneshot::channel();
        pending.lock().unwrap().insert(1, (1, old_tx));
        pending.lock().unwrap().insert(2, (2, new_tx));
        assert_eq!(take_generation(&pending, 1).len(), 1);
        assert!(pending.lock().unwrap().contains_key(&2));
    }

    #[cfg(windows)]
    fn piped(program: &str, args: &[&str]) -> (Child, ChildStdin) {
        use std::os::windows::process::CommandExt;
        let mut child = Command::new(program)
            .args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(0x0800_0000)
            .spawn()
            .expect("spawn");
        let stdin = child.stdin.take().unwrap();
        (child, stdin)
    }

    #[cfg(windows)]
    #[test]
    fn an_engine_that_exits_when_stdin_closes_is_not_killed() {
        let (child, stdin) = piped("findstr", &["x"]);
        assert!(shutdown(child, stdin, Duration::from_secs(10)));
    }

    #[cfg(windows)]
    #[test]
    fn an_engine_that_ignores_stdin_is_ended_after_the_grace_period() {
        let (child, stdin) = piped("cmd", &["/c", "ping -n 30 127.0.0.1"]);
        let started = Instant::now();
        assert!(!shutdown(child, stdin, Duration::from_millis(300)));
        assert!(started.elapsed() < Duration::from_secs(10));
    }

    #[test]
    fn anything_else_is_invalid() {
        assert_eq!(parse_line("Traceback (most recent call last):"), Line::Invalid);
        assert_eq!(parse_line(r#"{"hello":1}"#), Line::Invalid);
    }
}
