use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Manager, RunEvent, WindowEvent,
};

mod core_process;

use core_process::{CoreStatus, CoreSupervisor};

struct AppState {
    supervisor: Mutex<CoreSupervisor>,
}

#[derive(Serialize, Deserialize)]
struct HealthSummary {
    status: String,
    core_version: String,
    db_ok: bool,
    providers: serde_json::Value,
    uptime_ms: u64,
}

fn data_root() -> std::path::PathBuf {
    if let Ok(root) = std::env::var("SORA_DATA_ROOT") {
        return std::path::PathBuf::from(root);
    }
    // %LOCALAPPDATA%\Sora
    if let Ok(local) = std::env::var("LOCALAPPDATA") {
        return std::path::PathBuf::from(local).join("Sora");
    }
    std::env::temp_dir().join("Sora")
}

fn core_dir() -> std::path::PathBuf {
    if let Ok(dir) = std::env::var("SORA_CORE_DIR") {
        return std::path::PathBuf::from(dir);
    }
    // installed layout: sora-shell.exe and core/ share the install dir
    // (%LOCALAPPDATA%\Sora\app\sora-shell.exe + app\core\dist\sora-core)
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join("core");
            if candidate.join("dist").join("sora-core").exists() {
                return candidate;
            }
        }
    }
    // dev: shell/src-tauri -> shell -> repo root -> core
    std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("..")
        .join("..")
        .join("core")
        .canonicalize()
        .unwrap_or_else(|_| std::path::PathBuf::from("../core"))
}

#[tauri::command]
fn show_main_window(app: tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.set_focus();
    }
}

#[tauri::command]
fn toggle_float_window(app: tauri::AppHandle) -> Result<bool, String> {
    if let Some(win) = app.get_webview_window("float") {
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
            return Ok(false);
        }
        let _ = win.show();
        let _ = win.set_focus();
        return Ok(true);
    }
    Err("float window missing".into())
}

#[tauri::command]
fn core_status(state: tauri::State<'_, AppState>) -> CoreStatus {
    let mut sup = state.supervisor.lock().unwrap();
    let _ = sup.maybe_restart();
    sup.status()
}

#[tauri::command]
fn core_restart(state: tauri::State<'_, AppState>) -> Result<CoreStatus, String> {
    let mut sup = state.supervisor.lock().unwrap();
    sup.stop();
    sup.start()?;
    Ok(sup.status())
}

#[tauri::command]
fn core_health(state: tauri::State<'_, AppState>) -> Result<HealthSummary, String> {
    let status = state.supervisor.lock().unwrap().status();
    let ready = status.ready.ok_or("core not ready")?;
    // Port is recorded on READY line after core binds; fall back to probing common default is avoided.
    if ready.port == 0 {
        return Err("core port unknown".into());
    }
    let url = format!("http://{}:{}/health", ready.host, ready.port);
    let body = ureq_get(&url)?;
    let parsed: HealthSummary =
        serde_json::from_str(&body).map_err(|e| format!("bad health json: {e}"))?;
    Ok(parsed)
}

fn ureq_get(url: &str) -> Result<String, String> {
    // Minimal blocking HTTP GET without extra deps (loopback only).
    use std::io::{Read, Write};
    use std::net::TcpStream;

    let rest = url
        .strip_prefix("http://")
        .ok_or_else(|| "only http supported".to_string())?;
    let (hostport, path) = rest.split_once('/').map(|(h, p)| (h, format!("/{p}"))).unwrap_or((rest, "/".into()));
    let (host, port) = hostport
        .split_once(':')
        .map(|(h, p)| (h.to_string(), p.parse::<u16>().unwrap_or(80)))
        .unwrap_or((hostport.to_string(), 80));
    let mut stream = TcpStream::connect((host.as_str(), port)).map_err(|e| e.to_string())?;
    stream
        .write_all(
            format!("GET {path} HTTP/1.1\r\nHost: {hostport}\r\nConnection: close\r\n\r\n")
                .as_bytes(),
        )
        .map_err(|e| e.to_string())?;
    let mut buf = String::new();
    stream.read_to_string(&mut buf).map_err(|e| e.to_string())?;
    let body = buf
        .split_once("\r\n\r\n")
        .map(|(_, b)| b.to_string())
        .unwrap_or_default();
    Ok(body)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let root = data_root();
    let core = core_dir();
    let mut supervisor = CoreSupervisor::new(root, core);
    if let Err(e) = supervisor.start() {
        eprintln!("[shell] failed to start core: {e}");
    }

    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(AppState {
            supervisor: Mutex::new(supervisor),
        })
        .invoke_handler(tauri::generate_handler![
            core_status,
            core_restart,
            core_health,
            show_main_window,
            toggle_float_window
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                // Hide to tray instead of quitting; explicit tray Exit quits.
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .setup(|app| {
            let show = MenuItem::with_id(app, "show", "显示主窗", true, None::<&str>)?;
            let float = MenuItem::with_id(app, "float", "显示浮窗", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &float, &quit])?;
            let _tray = TrayIconBuilder::with_id("sora-tray")
                .icon(app.default_window_icon().cloned().expect("tray icon"))
                .tooltip("早空 Sora")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                    "float" => {
                        if let Some(win) = app.get_webview_window("float") {
                            if win.is_visible().unwrap_or(false) {
                                let _ = win.hide();
                            } else {
                                let _ = win.show();
                                let _ = win.set_focus();
                            }
                        }
                    }
                    "quit" => {
                        if let Some(state) = app.try_state::<AppState>() {
                            state.supervisor.lock().unwrap().stop();
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let tauri::tray::TrayIconEvent::Click {
                        button: tauri::tray::MouseButton::Left,
                        button_state: tauri::tray::MouseButtonState::Up,
                        ..
                    } = event
                    {
                        let app = tray.app_handle();
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                })
                .build(app)?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while running tauri application")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app_handle.try_state::<AppState>() {
                    state.supervisor.lock().unwrap().stop();
                }
            }
        });
}
