use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Emitter, Manager, RunEvent, WindowEvent,
};

mod core_process;

use core_process::{CoreStatus, CoreSupervisor};

struct AppState {
    supervisor: Mutex<CoreSupervisor>,
    body: Mutex<BodySurfaceState>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
enum BodySurface {
    Main,
    Float,
    Hidden,
}

impl BodySurface {
    fn label(self) -> Option<&'static str> {
        match self {
            Self::Main => Some("main"),
            Self::Float => Some("float"),
            Self::Hidden => None,
        }
    }

    fn other(self) -> Self {
        match self {
            Self::Main => Self::Float,
            Self::Float => Self::Main,
            Self::Hidden => Self::Hidden,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
struct BodySurfaceState {
    primary: BodySurface,
    epoch: u64,
    // These flags describe the desktop float, including while it is parked.
    click_through: bool,
    always_on_top: bool,
}

impl Default for BodySurfaceState {
    fn default() -> Self {
        Self {
            primary: BodySurface::Hidden,
            epoch: 0,
            click_through: false,
            always_on_top: true,
        }
    }
}

#[derive(Clone, Copy)]
enum BodyAction {
    Status,
    Switch(BodySurface),
    ToggleFloat,
    Close(BodySurface),
    ClickThrough(bool),
    AlwaysOnTop(bool),
}

// Successful show/hide operations must include a native visibility readback.
trait BodyWindows {
    fn show(&self, surface: BodySurface) -> Result<(), String>;
    fn hide(&self, surface: BodySurface) -> Result<(), String>;
    fn set_click_through(&self, enabled: bool) -> Result<(), String>;
    fn set_always_on_top(&self, enabled: bool) -> Result<(), String>;
    fn focus_main(&self);
}

impl BodySurfaceState {
    fn apply(&mut self, windows: &impl BodyWindows, action: BodyAction) -> Result<(), String> {
        let before = *self;
        let result = match action {
            BodyAction::Status => Ok(()),
            BodyAction::Switch(target) => self.switch(windows, target),
            BodyAction::ToggleFloat => self.switch(
                windows,
                if self.primary == BodySurface::Float {
                    BodySurface::Main
                } else {
                    BodySurface::Float
                },
            ),
            BodyAction::Close(surface) => {
                if surface == self.primary {
                    self.switch(windows, surface.other())
                } else {
                    windows.hide(surface)
                }
            }
            BodyAction::ClickThrough(enabled) => {
                if enabled && self.primary != BodySurface::Float {
                    Err("click-through requires the desktop float to be primary".into())
                } else {
                    windows.set_click_through(enabled).map(|()| {
                        self.click_through = enabled;
                    })
                }
            }
            BodyAction::AlwaysOnTop(enabled) => windows.set_always_on_top(enabled).map(|()| {
                self.always_on_top = enabled;
            }),
        };
        if *self != before {
            self.epoch += 1;
        }
        result
    }

    fn switch(&mut self, windows: &impl BodyWindows, target: BodySurface) -> Result<(), String> {
        let previous = self.primary;
        let attempt = (|| {
            if target != BodySurface::Float {
                windows.set_click_through(false)?;
                self.click_through = false;
            } else {
                windows.set_always_on_top(self.always_on_top)?;
            }
            if target == BodySurface::Hidden {
                // Retire the non-owner first so a failed hide keeps the old lease usable.
                let first = if previous == BodySurface::Hidden {
                    BodySurface::Float
                } else {
                    previous.other()
                };
                windows.hide(first)?;
                windows.hide(first.other())?;
            } else {
                windows.show(target)?;
                windows.hide(target.other())?;
            }
            Ok::<(), String>(())
        })();

        if let Err(error) = attempt {
            // No new owner is published until both native operations succeed.
            // Restore the old owner even if an API failed after partially taking effect.
            let rollback = if previous == BodySurface::Hidden {
                let main = windows.hide(BodySurface::Main);
                let float = windows.hide(BodySurface::Float);
                main.and(float)
            } else {
                let shown = windows.show(previous);
                let retired = windows.hide(previous.other());
                shown.and(retired)
            };
            if let Err(rollback_error) = rollback {
                // Revoke the lease if neither native visibility can be guaranteed.
                self.primary = BodySurface::Hidden;
                let _ = windows.hide(BodySurface::Main);
                let _ = windows.hide(BodySurface::Float);
                return Err(format!(
                    "{error}; rollback failed: {rollback_error}; body lease revoked"
                ));
            }
            return Err(error);
        }

        self.primary = target;
        if target == BodySurface::Main {
            // Focus failure cannot invalidate an otherwise confirmed visible owner.
            windows.focus_main();
        }
        Ok(())
    }
}

struct NativeBodyWindows<'a>(&'a tauri::AppHandle);

impl NativeBodyWindows<'_> {
    fn window(&self, surface: BodySurface) -> Result<tauri::WebviewWindow, String> {
        let label = surface.label().ok_or("hidden has no native window")?;
        self.0
            .get_webview_window(label)
            .ok_or_else(|| format!("{label} window missing"))
    }
}

impl BodyWindows for NativeBodyWindows<'_> {
    fn show(&self, surface: BodySurface) -> Result<(), String> {
        let window = self.window(surface)?;
        window.unminimize().map_err(|e| e.to_string())?;
        window.show().map_err(|e| e.to_string())?;
        if !window.is_visible().map_err(|e| e.to_string())?
            || window.is_minimized().map_err(|e| e.to_string())?
        {
            return Err(format!("{} window did not become visible", window.label()));
        }
        Ok(())
    }

    fn hide(&self, surface: BodySurface) -> Result<(), String> {
        let window = self.window(surface)?;
        window.hide().map_err(|e| e.to_string())?;
        if window.is_visible().map_err(|e| e.to_string())? {
            return Err(format!("{} window did not become hidden", window.label()));
        }
        Ok(())
    }

    fn set_click_through(&self, enabled: bool) -> Result<(), String> {
        // Tauri exposes no getter for cursor-event passthrough.
        self.window(BodySurface::Float)?
            .set_ignore_cursor_events(enabled)
            .map_err(|e| e.to_string())
    }

    fn set_always_on_top(&self, enabled: bool) -> Result<(), String> {
        let window = self.window(BodySurface::Float)?;
        window
            .set_always_on_top(enabled)
            .map_err(|e| e.to_string())?;
        if window.is_always_on_top().map_err(|e| e.to_string())? != enabled {
            return Err("float window did not apply always-on-top".into());
        }
        Ok(())
    }

    fn focus_main(&self) {
        if let Err(error) = self
            .window(BodySurface::Main)
            .and_then(|window| window.set_focus().map_err(|e| e.to_string()))
        {
            eprintln!("[shell] main window focus failed: {error}");
        }
    }
}

fn apply_body_action(
    app: &tauri::AppHandle,
    action: BodyAction,
) -> Result<BodySurfaceState, String> {
    let state = app.state::<AppState>();
    let mut body = state.body.lock().map_err(|e| e.to_string())?;
    let before = *body;
    let result = body.apply(&NativeBodyWindows(app), action);
    let snapshot = *body;
    if snapshot != before {
        if let Err(error) = app.emit("body-surface", snapshot) {
            // Native ownership is already committed; body_status can resynchronize clients.
            eprintln!("[shell] body-surface event failed: {error}");
        }
    }
    result.map(|()| snapshot)
}

async fn dispatch_body_action(
    app: tauri::AppHandle,
    action: BodyAction,
) -> Result<BodySurfaceState, String> {
    let (sender, mut receiver) = tauri::async_runtime::channel(1);
    let handle = app.clone();
    // Serialize commands with tray/close callbacks on the native event thread.
    // This also makes Tauri setters execute before their visibility readbacks.
    app.run_on_main_thread(move || {
        let _ = sender.try_send(apply_body_action(&handle, action));
    })
    .map_err(|e| e.to_string())?;
    receiver.recv().await.ok_or("body action cancelled")?
}

fn handle_body_action(app: &tauri::AppHandle, action: BodyAction) {
    if let Err(error) = apply_body_action(app, action) {
        eprintln!("[shell] body action failed: {error}");
    }
}

#[tauri::command]
async fn body_status(app: tauri::AppHandle) -> Result<BodySurfaceState, String> {
    dispatch_body_action(app, BodyAction::Status).await
}

#[tauri::command]
async fn body_switch(
    app: tauri::AppHandle,
    target: BodySurface,
) -> Result<BodySurfaceState, String> {
    dispatch_body_action(app, BodyAction::Switch(target)).await
}

#[tauri::command]
async fn body_set_click_through(
    app: tauri::AppHandle,
    enabled: bool,
) -> Result<BodySurfaceState, String> {
    dispatch_body_action(app, BodyAction::ClickThrough(enabled)).await
}

#[tauri::command]
async fn body_set_always_on_top(
    app: tauri::AppHandle,
    enabled: bool,
) -> Result<BodySurfaceState, String> {
    dispatch_body_action(app, BodyAction::AlwaysOnTop(enabled)).await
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
async fn show_main_window(app: tauri::AppHandle) -> Result<(), String> {
    dispatch_body_action(app, BodyAction::Switch(BodySurface::Main))
        .await
        .map(|_| ())
}

#[tauri::command]
async fn toggle_float_window(app: tauri::AppHandle) -> Result<bool, String> {
    dispatch_body_action(app, BodyAction::ToggleFloat)
        .await
        .map(|state| state.primary == BodySurface::Float)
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
    let (hostport, path) = rest
        .split_once('/')
        .map(|(h, p)| (h, format!("/{p}")))
        .unwrap_or((rest, "/".into()));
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
            body: Mutex::new(BodySurfaceState::default()),
        })
        .invoke_handler(tauri::generate_handler![
            core_status,
            core_restart,
            core_health,
            body_status,
            body_switch,
            body_set_click_through,
            body_set_always_on_top,
            show_main_window,
            toggle_float_window
        ])
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let surface = match window.label() {
                    "main" => BodySurface::Main,
                    "float" => BodySurface::Float,
                    _ => return,
                };
                api.prevent_close();
                handle_body_action(window.app_handle(), BodyAction::Close(surface));
            }
        })
        .setup(|app| {
            let show = MenuItem::with_id(app, "show", "显示主窗", true, None::<&str>)?;
            let float = MenuItem::with_id(app, "float", "显示浮窗", true, None::<&str>)?;
            let recover = MenuItem::with_id(app, "recover", "恢复桌面交互", true, None::<&str>)?;
            let hide = MenuItem::with_id(app, "hide", "隐藏早空", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &float, &recover, &hide, &quit])?;
            let _tray = TrayIconBuilder::with_id("sora-tray")
                .icon(app.default_window_icon().cloned().expect("tray icon"))
                .tooltip("早空 Sora")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        handle_body_action(app, BodyAction::Switch(BodySurface::Main));
                    }
                    "float" => {
                        handle_body_action(app, BodyAction::ToggleFloat);
                    }
                    "recover" => handle_body_action(app, BodyAction::ClickThrough(false)),
                    "hide" => handle_body_action(app, BodyAction::Switch(BodySurface::Hidden)),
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
                        handle_body_action(app, BodyAction::Switch(BodySurface::Main));
                    }
                })
                .build(app)?;
            // Both webviews start hidden; grant the onboarding lease only after showing main.
            handle_body_action(app.handle(), BodyAction::Switch(BodySurface::Main));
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

#[cfg(test)]
mod body_tests {
    use std::cell::{Cell, RefCell};
    use std::collections::VecDeque;

    use super::*;

    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    enum Operation {
        Show(BodySurface),
        Hide(BodySurface),
        ClickThrough(bool),
        AlwaysOnTop(bool),
        FocusMain,
    }

    #[derive(Default)]
    struct FakeWindows {
        visible: Cell<[bool; 2]>,
        click_through: Cell<bool>,
        always_on_top: Cell<bool>,
        operations: RefCell<Vec<Operation>>,
        // Each failure can happen before or after the native side effect.
        failures: RefCell<VecDeque<(Operation, bool)>>,
    }

    impl FakeWindows {
        fn index(surface: BodySurface) -> usize {
            match surface {
                BodySurface::Main => 0,
                BodySurface::Float => 1,
                BodySurface::Hidden => panic!("hidden has no window"),
            }
        }

        fn fail(&self, operation: Operation, after_effect: bool) {
            self.failures
                .borrow_mut()
                .push_back((operation, after_effect));
        }

        fn execute(&self, operation: Operation) -> Result<(), String> {
            self.operations.borrow_mut().push(operation);
            let failure = {
                let mut failures = self.failures.borrow_mut();
                match failures.front() {
                    Some((expected, _)) if *expected == operation => failures.pop_front(),
                    _ => None,
                }
            };
            if !matches!(failure, Some((_, false))) {
                let mut visible = self.visible.get();
                match operation {
                    Operation::Show(surface) => visible[Self::index(surface)] = true,
                    Operation::Hide(surface) => visible[Self::index(surface)] = false,
                    Operation::ClickThrough(enabled) => self.click_through.set(enabled),
                    Operation::AlwaysOnTop(enabled) => self.always_on_top.set(enabled),
                    Operation::FocusMain => {}
                }
                self.visible.set(visible);
            }
            if failure.is_some() {
                Err(format!("injected {operation:?} failure"))
            } else {
                Ok(())
            }
        }

        fn assert_owner(&self, state: &BodySurfaceState, owner: BodySurface) {
            assert_eq!(state.primary, owner);
            assert_eq!(
                self.visible.get(),
                [owner == BodySurface::Main, owner == BodySurface::Float]
            );
        }
    }

    impl BodyWindows for FakeWindows {
        fn show(&self, surface: BodySurface) -> Result<(), String> {
            self.execute(Operation::Show(surface))
        }

        fn hide(&self, surface: BodySurface) -> Result<(), String> {
            self.execute(Operation::Hide(surface))
        }

        fn set_click_through(&self, enabled: bool) -> Result<(), String> {
            self.execute(Operation::ClickThrough(enabled))
        }

        fn set_always_on_top(&self, enabled: bool) -> Result<(), String> {
            self.execute(Operation::AlwaysOnTop(enabled))
        }

        fn focus_main(&self) {
            self.execute(Operation::FocusMain).unwrap();
        }
    }

    fn start_main() -> (BodySurfaceState, FakeWindows) {
        let mut state = BodySurfaceState::default();
        let windows = FakeWindows::default();
        state
            .apply(&windows, BodyAction::Switch(BodySurface::Main))
            .unwrap();
        windows.operations.borrow_mut().clear();
        (state, windows)
    }

    #[test]
    fn startup_grants_main_and_serializes_the_public_contract() {
        let (state, windows) = start_main();
        windows.assert_owner(&state, BodySurface::Main);
        assert_eq!(
            serde_json::to_value(state).unwrap(),
            serde_json::json!({
                "primary": "main",
                "epoch": 1,
                "click_through": false,
                "always_on_top": true
            })
        );
        for (value, expected) in [
            ("main", BodySurface::Main),
            ("float", BodySurface::Float),
            ("hidden", BodySurface::Hidden),
        ] {
            assert_eq!(
                serde_json::from_value::<BodySurface>(serde_json::json!(value)).unwrap(),
                expected
            );
        }
        assert!(serde_json::from_value::<BodySurface>(serde_json::json!("other")).is_err());
    }

    #[test]
    fn target_is_shown_before_retiring_previous_owner_without_focusing_float() {
        let (mut state, windows) = start_main();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        windows.assert_owner(&state, BodySurface::Float);
        assert_eq!(state.epoch, 2);
        assert_eq!(
            *windows.operations.borrow(),
            [
                Operation::AlwaysOnTop(true),
                Operation::Show(BodySurface::Float),
                Operation::Hide(BodySurface::Main)
            ]
        );
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        windows.assert_owner(&state, BodySurface::Main);
        assert_eq!(state.epoch, 3);
    }

    #[test]
    fn close_transfers_only_the_primary_and_hidden_releases_both_windows() {
        let (mut state, windows) = start_main();
        state
            .apply(&windows, BodyAction::Close(BodySurface::Float))
            .unwrap();
        assert_eq!(state.epoch, 1);
        windows.assert_owner(&state, BodySurface::Main);
        state
            .apply(&windows, BodyAction::Close(BodySurface::Main))
            .unwrap();
        windows.assert_owner(&state, BodySurface::Float);
        state
            .apply(&windows, BodyAction::Close(BodySurface::Float))
            .unwrap();
        windows.assert_owner(&state, BodySurface::Main);
        state
            .apply(&windows, BodyAction::Switch(BodySurface::Hidden))
            .unwrap();
        windows.assert_owner(&state, BodySurface::Hidden);
        assert_eq!(state.epoch, 4);
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        windows.assert_owner(&state, BodySurface::Float);
    }

    #[test]
    fn failed_show_or_retire_rolls_back_even_after_native_side_effects() {
        for operation in [
            Operation::Show(BodySurface::Float),
            Operation::Hide(BodySurface::Main),
        ] {
            for after_effect in [false, true] {
                let (mut state, windows) = start_main();
                let before = state;
                windows.fail(operation, after_effect);
                assert!(state.apply(&windows, BodyAction::ToggleFloat).is_err());
                assert_eq!(state, before);
                windows.assert_owner(&state, BodySurface::Main);
                assert!(windows.failures.borrow().is_empty());
            }
        }
    }

    #[test]
    fn failed_startup_never_grants_a_main_lease() {
        let mut state = BodySurfaceState::default();
        let windows = FakeWindows::default();
        windows.fail(Operation::Show(BodySurface::Main), true);
        assert!(state
            .apply(&windows, BodyAction::Switch(BodySurface::Main))
            .is_err());
        windows.assert_owner(&state, BodySurface::Hidden);
        assert_eq!(state.epoch, 0);
    }

    #[test]
    fn failed_rollback_revokes_lease_and_can_be_recovered_from_tray() {
        let (mut state, windows) = start_main();
        windows.fail(Operation::Hide(BodySurface::Main), false);
        windows.fail(Operation::Hide(BodySurface::Float), false);
        let error = state.apply(&windows, BodyAction::ToggleFloat).unwrap_err();
        assert!(error.contains("body lease revoked"));
        windows.assert_owner(&state, BodySurface::Hidden);
        assert_eq!(state.epoch, 2);
        state
            .apply(&windows, BodyAction::Switch(BodySurface::Main))
            .unwrap();
        windows.assert_owner(&state, BodySurface::Main);
        assert_eq!(state.epoch, 3);
    }

    #[test]
    fn failed_hide_restores_previous_visible_owner() {
        let (mut state, windows) = start_main();
        windows.fail(Operation::Hide(BodySurface::Main), true);
        assert!(state
            .apply(&windows, BodyAction::Switch(BodySurface::Hidden))
            .is_err());
        windows.assert_owner(&state, BodySurface::Main);
        assert_eq!(state.epoch, 1);
    }

    #[test]
    fn click_through_requires_float_and_is_cleared_by_recovery_or_leaving_float() {
        let (mut state, windows) = start_main();
        assert!(state
            .apply(&windows, BodyAction::ClickThrough(true))
            .is_err());
        assert_eq!(state.epoch, 1);
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        state
            .apply(&windows, BodyAction::ClickThrough(true))
            .unwrap();
        assert!(state.click_through && windows.click_through.get());
        assert_eq!(state.epoch, 3);
        state
            .apply(&windows, BodyAction::ClickThrough(false))
            .unwrap();
        assert!(!state.click_through && !windows.click_through.get());
        state
            .apply(&windows, BodyAction::ClickThrough(true))
            .unwrap();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        windows.assert_owner(&state, BodySurface::Main);
        assert!(!state.click_through && !windows.click_through.get());
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        state
            .apply(&windows, BodyAction::ClickThrough(true))
            .unwrap();
        state
            .apply(&windows, BodyAction::Switch(BodySurface::Hidden))
            .unwrap();
        assert!(!state.click_through && !windows.click_through.get());
        windows.assert_owner(&state, BodySurface::Hidden);
    }

    #[test]
    fn flag_failures_do_not_publish_unconfirmed_settings() {
        let (mut state, windows) = start_main();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        let before = state;
        windows.fail(Operation::ClickThrough(true), false);
        assert!(state
            .apply(&windows, BodyAction::ClickThrough(true))
            .is_err());
        assert_eq!(state, before);
        windows.fail(Operation::AlwaysOnTop(false), false);
        assert!(state
            .apply(&windows, BodyAction::AlwaysOnTop(false))
            .is_err());
        assert_eq!(state, before);
        state
            .apply(&windows, BodyAction::AlwaysOnTop(false))
            .unwrap();
        assert!(!state.always_on_top && !windows.always_on_top.get());
        assert_eq!(state.epoch, before.epoch + 1);
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        assert!(!state.always_on_top && !windows.always_on_top.get());
    }

    #[test]
    fn failed_transfer_still_publishes_a_successful_click_through_reset() {
        let (mut state, windows) = start_main();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        state
            .apply(&windows, BodyAction::ClickThrough(true))
            .unwrap();
        let epoch = state.epoch;
        windows.fail(Operation::Hide(BodySurface::Float), false);
        assert!(state
            .apply(&windows, BodyAction::Switch(BodySurface::Main))
            .is_err());
        windows.assert_owner(&state, BodySurface::Float);
        assert!(!state.click_through && !windows.click_through.get());
        assert_eq!(state.epoch, epoch + 1);
    }

    #[test]
    fn no_op_commands_do_not_advance_the_epoch() {
        let (mut state, windows) = start_main();
        let before = state;
        state.apply(&windows, BodyAction::Status).unwrap();
        state
            .apply(&windows, BodyAction::Switch(BodySurface::Main))
            .unwrap();
        state
            .apply(&windows, BodyAction::ClickThrough(false))
            .unwrap();
        state
            .apply(&windows, BodyAction::AlwaysOnTop(true))
            .unwrap();
        assert_eq!(state, before);
    }
}
