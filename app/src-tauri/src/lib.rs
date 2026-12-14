mod engine;

use std::sync::Arc;

use engine::Engine;
use serde_json::Value;
use tauri::{AppHandle, Manager, RunEvent, State};

/// Send one request to the engine and wait for its reply. Long jobs return a job id at once and report
/// their progress through `engine-event`.
#[tauri::command]
async fn engine_call(engine: State<'_, Arc<Engine>>, method: String, params: Option<Value>) -> Result<Value, String> {
    engine.call(&method, params.unwrap_or(Value::Null)).await
}

#[tauri::command]
fn engine_restart(app: AppHandle, engine: State<'_, Arc<Engine>>) -> Result<(), String> {
    engine.start(&app)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(Arc::new(Engine::new()))
        .setup(|app| {
            if cfg!(debug_assertions) {
                app.handle().plugin(tauri_plugin_log::Builder::default().level(log::LevelFilter::Info).build())?;
            }
            let engine = app.state::<Arc<Engine>>();
            if let Err(e) = engine.start(app.handle()) {
                log::error!("{e}");
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![engine_call, engine_restart])
        .build(tauri::generate_context!())
        .expect("error while building the skillcheck app");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<Arc<Engine>>().stop();
        }
    });
}
