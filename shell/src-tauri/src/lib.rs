use std::sync::Mutex;

use serde::{Deserialize, Serialize};
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Emitter, Manager, RunEvent, WindowEvent,
};

mod core_process;
// 原生执行器通道（G1）：Core 监听 /desktop/ws，壳作为客户端连过去并执行动作。
mod desktop_executor;
#[cfg(windows)]
mod desktop_native;

use core_process::{CoreStatus, CoreSupervisor, WebviewDataDirNotice};

struct AppState {
    supervisor: Mutex<std::sync::Arc<Mutex<CoreSupervisor>>>,
    body: Mutex<BodySurfaceState>,
    /// 「本进程是否**成功发布过**一个可见 owner」。看门狗读它，不读 `epoch`：epoch
    /// 只回答「字段变过没有」，失败路径顺手改掉的字段也会把它推上去（见
    /// `publishes_visible_owner`）。放在 AppState 而不是 BodySurfaceState 里，
    /// 因为后者是发给前端的序列化契约，加字段会破坏它。
    body_visible_ever: std::sync::atomic::AtomicBool,
    /// 失败告警的一次性节流（见 `AlertThrottle`）。
    alerts: AlertThrottle,
    /// 最近一次 body 失败的错误原文。启动看门狗跑在**另一个线程**上，没有别的
    /// 途径拿到它，而报告必须包含「失败错误原文」。
    last_body_error: Mutex<Option<String>>,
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

// `Debug` 给失败报告用：`body-action:Switch(Main)` 这行字是用户和自动化唯一能
// 区分「哪次操作失败」的东西。
#[derive(Clone, Copy, Debug)]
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
        // 真机读数（2026-07-20）：浮窗**显示之后**，平台会按默认把「不进任务栏」那
        // 两位算回来（显示前 ex=0x198，显示后 ex=0x40118 → 又占任务栏了）。所以显示
        // 完成后要再按一次。
        //
        // 这一步**不**让 show 失败：窗口已经可见了，任务栏上多一个按钮是外观问题，
        // 不是一个「窗口没出来」的失败——但它会被如实记下来，不悄悄咽掉。
        if surface == BodySurface::Float {
            if let Err(error) = apply_float_skip_taskbar(&window) {
                eprintln!("[shell] float skip-taskbar not applied after show: {error}");
            }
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
        let window = self.window(BodySurface::Float)?;
        window
            .set_ignore_cursor_events(enabled)
            .map_err(|e| e.to_string())?;
        // 真机读数（2026-07-20）：开启穿透会把浮窗的扩展样式整个换掉
        // （0x198 -> 0xC0138），其中 **WS_EX_TOOLWINDOW 没了、WS_EX_APPWINDOW 又回来**
        // —— 浮窗于是又出现在任务栏上。穿透与「不占任务栏」是两个独立的原生特征，
        // 都要成立，所以这里把任务栏那两位再按一次（只动那两位，穿透那两位不动）。
        if let Err(error) = force_float_taskbar_bits(&window) {
            eprintln!("[shell] float skip-taskbar not applied after click-through: {error}");
        }
        Ok(())
    }

    fn set_always_on_top(&self, enabled: bool) -> Result<(), String> {
        let window = self.window(BodySurface::Float)?;
        window
            .set_always_on_top(enabled)
            .map_err(|e| e.to_string())?;
        // 置顶这一步同样会把「不进任务栏」那两位恢复成默认（真机读数：ex 0x198 ->
        // 0x40118）。浮窗的两个原生特征——常驻置顶、不占任务栏——必须**一起**成立，
        // 所以这里把任务栏那两位再按一次。
        if let Err(error) = apply_float_skip_taskbar(&window) {
            eprintln!("[shell] float skip-taskbar not applied after always-on-top: {error}");
        }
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
    // 状态机与事件广播保持原样，只是把失败带出这一层：以前它到这里就剩一行
    // eprintln，用户屏幕上永远不会出现任何东西。锁在块结束时就放掉，报告线程
    // 不会跟主线程抢 body。
    let result = {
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
    };
    if publishes_visible_owner(&result) {
        // 只有「成功、且发布了一个可见 owner」才置位。失败的 apply 永远不置位 ——
        // 哪怕它顺手改过某个字段、把 epoch 推了上去。
        app.state::<AppState>()
            .body_visible_ever
            .store(true, std::sync::atomic::Ordering::SeqCst);
    }
    if let Err(error) = &result {
        note_body_failure(app, action, error);
    }
    result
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

// ---------------------------------------------------------------------------
// 启动失败不再静默：可见性看门狗 + 诊断报告 + 原生兜底显示
//
// 现场（2026-10-19，见 docs/compose/spec/silent-gui-failure-webview-never-
// starts-20261019.md）：WebView2 起不来时，setup 里那条唯一让主窗可见的
// Switch(Main) 失败，回滚也失败，primary 停在 Hidden；此后托盘和
// show_main_window 都走同一条坏通道、同样失败。用户屏幕上什么都没有，唯一线索
// 是终端里一行 eprintln —— 失败完全静默。
//
// T2 复测把形状改得更难：主窗其实先可见约 0.7-2s，然后被销毁，到告警时刻
// get_webview_window("main") 很可能返回 None。所以这一节的出口彼此独立：报告
// 落盘、stderr 结构化行、MessageBoxW 都不要求 Tauri 窗口还活着。
//
// 它不改 body 状态机的语义，也不碰主线程（MessageBoxW 会阻塞到用户关掉它，
// 所以报告与弹窗整段都在自己的工作线程上跑）。
// ---------------------------------------------------------------------------

/// 看门狗等待时长（毫秒）。默认 20s：WebView2 冷启动可能要几秒，但「用户坐在
/// 黑屏前」的容忍上限是秒级；20s 足够把「慢」和「根本没起来」分开，而 T2 实测的
/// 失败终态（约 2.8-6.3s 窗口消失）必定落在它之内。环境变量覆盖是为了让自动化
/// 用例不必真等 20 秒；0 = 显式关闭。
const WATCHDOG_WAIT_ENV: &str = "SORA_SHELL_VISIBILITY_WATCHDOG_MS";
const WATCHDOG_DEFAULT_WAIT_MS: u64 = 20_000;

/// 看门狗等待时长；None = 被显式关闭。非法值退回默认而不是 panic：这个值来自
/// 环境变量，用户手滑写错不该让壳起不来。
fn watchdog_wait_ms(raw: Option<&str>) -> Option<std::time::Duration> {
    match raw {
        None => Some(std::time::Duration::from_millis(WATCHDOG_DEFAULT_WAIT_MS)),
        Some(text) => match text.trim().parse::<u64>() {
            Ok(0) => None,
            Ok(ms) => Some(std::time::Duration::from_millis(ms)),
            Err(_) => {
                eprintln!(
                    "[shell] {WATCHDOG_WAIT_ENV}={text} 不是毫秒数；按默认 {WATCHDOG_DEFAULT_WAIT_MS}ms 处理"
                );
                Some(std::time::Duration::from_millis(WATCHDOG_DEFAULT_WAIT_MS))
            }
        },
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum WatchdogVerdict {
    /// 已经有人成功拿到过可见 owner。
    Healthy,
    /// 还没到 T。
    StillWaiting,
    /// 过了 T 也没有任何 surface 被成功发布过：启动静默失败。
    SilentFailure,
}

/// 本次 apply 是否真的**成功发布了一个可见 owner**。
///
/// 不能用 `epoch` 代替：`BodySurfaceState::apply` 只在结尾做
/// `if *self != before { self.epoch += 1 }` —— 它看的是「字段有没有变」，与
/// `result` 是 Ok 还是 Err 无关。两条真实可达的反例：
/// - 从全新状态调 `AlwaysOnTop(false)`：`always_on_top` 由 true 变 false，于是
///   epoch=1，而 primary 仍是 Hidden、从来没有人看见过窗口；
/// - `Switch(Main)` 在 `set_click_through(false)` **成功之后**、`show()` 上失败：
///   click_through 已经改了 → epoch+1；回滚若也失败，primary 被撤销回 Hidden。
/// 所以判据只能是结果本身：`Ok` 且 `primary != Hidden`。
fn publishes_visible_owner(result: &Result<BodySurfaceState, String>) -> bool {
    matches!(result, Ok(state) if state.primary != BodySurface::Hidden)
}

/// 看门狗判定（纯函数）。
///
/// `granted` = 从进程启动至今，body 状态机**成功发布过**一个可见 owner（由
/// `publishes_visible_owner` 逐个结果累加而来，**不是** `epoch`）。
///
/// 只看 primary == Hidden 不够：用户在 T 内先让窗口显示、再用托盘隐藏，primary
/// 同样会回到 Hidden —— 那是正常操作，不该弹窗；所以「曾经发布过」也要参与判定。
fn watchdog_verdict(
    granted: bool,
    state: BodySurfaceState,
    elapsed: std::time::Duration,
    wait: std::time::Duration,
) -> WatchdogVerdict {
    if granted || state.primary != BodySurface::Hidden {
        return WatchdogVerdict::Healthy;
    }
    if elapsed >= wait {
        WatchdogVerdict::SilentFailure
    } else {
        WatchdogVerdict::StillWaiting
    }
}

/// body 状态机自己知道的两个窗口 label；报告要逐个报出「存在吗、看得见吗」。
const BODY_WINDOW_LABELS: [&str; 2] = ["main", "float"];

#[derive(Debug, Clone, PartialEq, Eq)]
struct WindowProbe {
    label: &'static str,
    exists: bool,
    /// None = is_visible() 读回失败。读回失败本身是证据，不吞掉。
    visible: Option<bool>,
}

impl WindowProbe {
    fn render(&self) -> String {
        match (self.exists, self.visible) {
            (false, _) => format!("{}: 窗口不存在", self.label),
            (true, Some(true)) => format!("{}: 存在, is_visible()=true", self.label),
            (true, Some(false)) => format!("{}: 存在, is_visible()=false", self.label),
            (true, None) => format!("{}: 存在, is_visible() 读取失败", self.label),
        }
    }
}

/// 读回两个窗口的真实状态。窗口已被销毁是常态（T2 实测），所以「不存在」是一个
/// 正常读数而不是错误 —— 它照样进报告。
fn probe_windows(app: &tauri::AppHandle) -> Vec<WindowProbe> {
    BODY_WINDOW_LABELS
        .iter()
        .map(|label| {
            let label = *label;
            match app.get_webview_window(label) {
                None => WindowProbe {
                    label,
                    exists: false,
                    visible: None,
                },
                Some(window) => WindowProbe {
                    label,
                    exists: true,
                    visible: window.is_visible().ok(),
                },
            }
        })
        .collect()
}

/// 报告落盘目录的候选顺序：先 data_root()/logs（与 Core 日志同一个目录，支持只要
/// 看一个地方），写不进去（沙箱下 %LOCALAPPDATA% 可能被拒）再退到
/// std::env::temp_dir()。真正的选择见 choose_report_path。
fn report_dir_candidates(
    data_root: &std::path::Path,
    temp_dir: &std::path::Path,
) -> Vec<std::path::PathBuf> {
    vec![data_root.join("logs"), temp_dir.to_path_buf()]
}

/// 按候选顺序取第一个真正能写的目录，拼出报告文件路径。
///
/// writable 是注入的判定：生产用 can_write_dir，测试用假判定 —— 回退顺序必须被
/// **证明**（换一台机器、换一个沙箱，结果不一样的正是这一步）。
fn choose_report_path(
    candidates: &[std::path::PathBuf],
    file_name: &str,
    writable: impl Fn(&std::path::Path) -> bool,
) -> Option<std::path::PathBuf> {
    candidates
        .iter()
        .find(|dir| writable(dir))
        .map(|dir| dir.join(file_name))
}

/// 真写一次来判定：create_dir_all 成功不等于能写（目录存在但只读、或者同名文件
/// 占着路径，都会骗过「只建目录」的探针）。探针文件立刻删掉。
fn can_write_dir(dir: &std::path::Path) -> bool {
    if std::fs::create_dir_all(dir).is_err() {
        return false;
    }
    let probe = dir.join(".sora-report-probe");
    let writable = std::fs::write(&probe, b"").is_ok();
    let _ = std::fs::remove_file(&probe);
    writable
}

/// 报告文件名：gui-failure-<原因>.log。同一原因重复失败覆盖同一份文件 —— 磁盘
/// 有界，且用户总能找到「最新那次」；原因里的非字母数字折成 -，否则
/// body-action:Switch(Main) 这种 key 会变成非法文件名。
fn report_file_name(reason: &str) -> String {
    let mut slug = String::new();
    for ch in reason.chars() {
        if ch.is_ascii_alphanumeric() {
            slug.push(ch.to_ascii_lowercase());
        } else if !slug.is_empty() && !slug.ends_with('-') {
            slug.push('-');
        }
    }
    let slug = slug.trim_matches('-');
    if slug.is_empty() {
        "gui-failure.log".to_string()
    } else {
        format!("gui-failure-{slug}.log")
    }
}

/// Unix 秒 -> YYYY-MM-DD HH:MM:SS UTC（Howard Hinnant 的 civil_from_days）。
/// 不引时间库：本仓的依赖清单受门禁，而这里只需要一个可读的报告头。
fn format_utc(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + if month <= 2 { 1 } else { 0 };
    format!(
        "{year:04}-{month:02}-{day:02} {:02}:{:02}:{:02} UTC",
        rem / 3600,
        (rem % 3600) / 60,
        rem % 60
    )
}

fn current_utc() -> String {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_secs())
        .unwrap_or(0);
    format_utc(secs)
}

/// 报告要用的全部现场事实。做成结构体而不是一长串位置参数：报告里每行都要能
/// 追溯到「哪个字段读回来的」，而位置参数最容易在改动时接错一格。
struct FailureContext<'a> {
    /// 触发原因，同时也是告警节流与文件名的 key。
    reason: &'a str,
    /// 失败错误原文；None = body 状态机没报过错。
    error: Option<&'a str>,
    data_root: &'a std::path::Path,
    core_dir: &'a std::path::Path,
    /// SORA_CORE_CMD 覆盖值（没设就是 None）。
    core_cmd: Option<&'a str>,
    /// Core 监督状态的单行描述。
    core_state: &'a str,
    body: BodySurfaceState,
    /// 本进程是否**成功发布过**一个可见 owner（`AppState.body_visible_ever` 的快照）。
    /// 结论必须与看门狗用同一个判据；`epoch` 回答的是另一个问题（见
    /// `publishes_visible_owner`），所以结论里不再引用它的取值。
    granted: bool,
    windows: &'a [WindowProbe],
    /// 报告真正落在哪；None = 所有候选目录都写不进去。
    report_path: Option<&'a std::path::Path>,
    /// 报告生成时刻（注入而不是现读时钟，报告文本才是纯函数）。
    timestamp: &'a str,
    /// 原生兜底显示的结果（看门狗路径会填；body 命令路径没试过）。
    native_fallback: &'a str,
}

fn render_failure_report(ctx: &FailureContext<'_>) -> String {
    let mut out = String::new();
    out.push_str("早空 Sora：桌面窗口没能显示（启动失败，已生成这份报告）\n");
    out.push_str("==========================================================\n");
    out.push_str(&format!("时间: {}\n", ctx.timestamp));
    out.push_str(&format!("触发原因: {}\n", ctx.reason));
    out.push('\n');
    out.push_str("【结论】\n");
    // 判据与看门狗同源：读「本进程是否成功发布过可见 owner」，**不读 epoch**。
    // epoch 只回答「字段变过没有」——「先成功改了个 flag（如 AlwaysOnTop(false)）再让
    // Switch(Main) 失败」会把 epoch 推上去，而从来没有人看见过窗口；那时若按 epoch
    // 下结论，报告会打印「还有 owner」，恰好是错的那一句，与弹窗互相矛盾。
    let conclusion = if !ctx.granted && ctx.body.primary == BodySurface::Hidden {
        "从进程启动至今没有任何窗口成功发布过可见 owner：前端（WebView2）很可能从未启动成功，或者窗口起来过又立刻被销毁/关闭。"
    } else {
        "body 状态机有可见 owner 或曾经发布过（granted=true 或 primary 非 hidden）：这次失败发生在某次切换/命令上。"
    };
    out.push_str(conclusion);
    out.push_str("\n\n【失败错误原文】\n");
    out.push_str(
        ctx.error.unwrap_or(
            "(无：body 状态机没有报错 —— 通常意味着前端从未发起握手，而不是某次调用失败)",
        ),
    );
    out.push_str("\n\n【现场事实】\n");
    out.push_str(&format!("data_root: {}\n", ctx.data_root.display()));
    out.push_str(&format!("core 目录: {}\n", ctx.core_dir.display()));
    out.push_str(&format!(
        "SORA_CORE_CMD: {}\n",
        ctx.core_cmd.unwrap_or("(未设置)")
    ));
    out.push_str(&format!("core 状态: {}\n", ctx.core_state));
    out.push_str(&format!(
        "body 状态: primary={:?} epoch={} click_through={} always_on_top={}\n",
        ctx.body.primary, ctx.body.epoch, ctx.body.click_through, ctx.body.always_on_top
    ));
    for probe in ctx.windows {
        out.push_str(&format!("窗口 {}\n", probe.render()));
    }
    out.push_str(&format!("原生兜底显示: {}\n", ctx.native_fallback));
    out.push('\n');
    out.push_str("【建议】\n");
    match ctx.report_path {
        Some(path) => out.push_str(&format!(
            "1. 报告全文就在 {}（本文件自己）\n",
            path.display()
        )),
        None => out.push_str("1. 这份报告没能落盘；正文即上面全文\n"),
    }
    out.push_str(&format!(
        "   同一目录 {} 下还有 Core 自己的日志。\n",
        ctx.data_root.join("logs").display()
    ));
    out.push_str("2. 启动终端里 [shell]/[core] 开头的行是同一时刻的原始输出。\n");
    out.push_str(
        "3. 若任务管理器里属于本应用的 msedgewebview2.exe 一个都没有，说明 WebView2 环境没能启动（沙箱/权限），不是聊天功能本身的问题。\n",
    );
    out
}

/// stderr 上那**一行**结构化前缀。机器/自动化只认它：报告正文可能在文件里，也可能
/// 因为两个候选目录都写不进去而只能跟着这行一起打在 stderr 上。
fn stderr_report_line(reason: &str, report_path: Option<&std::path::Path>) -> String {
    match report_path {
        Some(path) => format!(
            "[shell] gui-failure reason={reason} report={}",
            path.display()
        ),
        None => format!("[shell] gui-failure reason={reason} report=(未落盘：候选目录都不可写)"),
    }
}

/// 原生弹窗的正文：一句人话 + 报告路径 + 失败原文。弹窗是「Tauri 窗口已被销毁」时
/// 唯一还能把话送到用户眼前的出口，所以它自己必须信息完整。
fn native_alert_message(
    reason: &str,
    error: Option<&str>,
    report_path: Option<&std::path::Path>,
) -> String {
    let detail = match error {
        Some(text) => format!("失败原文：{text}"),
        None => "body 状态机没有报错：前端很可能从未发起握手。".to_string(),
    };
    let where_to_look = match report_path {
        Some(path) => format!("诊断报告：{}", path.display()),
        None => "诊断报告写不进任何目录，请看启动终端里的 [shell] gui-failure 行。".to_string(),
    };
    format!(
        "早空 Sora 的桌面窗口没能显示出来。\n\n触发原因：{reason}\n{detail}\n\n{where_to_look}\n\n\
         已尝试绕过 webview 通道把主窗直接拉起来。若仍看不到窗口，多半是 WebView2 环境没能启动\n\
         （沙箱/权限），不是聊天功能本身的问题。"
    )
}

/// 告警节流，两级（取舍见切片文档）：
///
/// - `claim_report`：**同进程、同原因**只写一次报告（同一原因覆盖同一份文件）。
///   失败的形状是「每次入口都失败」：用户点 10 次托盘、前端重试 show_main_window、
///   加上启动那一次，反复写同一个文件没有意义。
/// - `claim_alert`：**整进程只弹一次原生窗**。启动那次 `body-action:Switch(Main)`
///   与 20 秒后的 `startup-watchdog` 是两个原因，按原因节流会让用户被连弹两次；
///   第一条弹窗已经把「窗口没显示 + 报告在哪」说清楚了，后续原因只追加 stderr
///   结构化行与自己的报告文件。
///
/// 锁中毒时照常工作 —— 一次 panic 不该让「不再静默」这件事失效。
#[derive(Default)]
struct AlertThrottle {
    reported: Mutex<std::collections::BTreeSet<String>>,
    alerted: std::sync::atomic::AtomicBool,
}

impl AlertThrottle {
    /// true = 这是本进程第一次因该原因写报告。
    fn claim_report(&self, reason: &str) -> bool {
        let mut reported = match self.reported.lock() {
            Ok(guard) => guard,
            Err(poisoned) => poisoned.into_inner(),
        };
        reported.insert(reason.to_string())
    }

    /// true = 这是本进程第一次弹原生窗（之后一律 false）。
    fn claim_alert(&self) -> bool {
        !self.alerted.swap(true, std::sync::atomic::Ordering::SeqCst)
    }
}

/// 取 body 快照。锁中毒照常读：报告宁可写一份旧快照，也不能因为一次 panic 就没有。
fn lock_body(state: &AppState) -> BodySurfaceState {
    match state.body.lock() {
        Ok(guard) => *guard,
        Err(poisoned) => *poisoned.into_inner(),
    }
}

fn describe_core_status(status: &CoreStatus) -> String {
    let ready = match &status.ready {
        Some(info) => format!("{}:{}", info.host, info.port),
        None => "未就绪".to_string(),
    };
    format!(
        "phase={:?} 监听={ready} 错误={}",
        status.phase,
        status.error.as_deref().unwrap_or("无")
    )
}

/// Core 的快照：报告里「core 启动命令/目录」那一半的事实。任何一步拿不到都只是少
/// 一行信息，不影响报告本身。
fn core_snapshot(app: &tauri::AppHandle) -> (Option<String>, String) {
    let cmd = std::env::var("SORA_CORE_CMD").ok();
    let state = app
        .try_state::<AppState>()
        .map(|state| {
            let outer = match state.supervisor.lock() {
                Ok(guard) => guard,
                Err(poisoned) => poisoned.into_inner(),
            };
            let sup = match outer.lock() {
                Ok(guard) => guard,
                Err(poisoned) => poisoned.into_inner(),
            };
            describe_core_status(&sup.status())
        })
        .unwrap_or_else(|| "AppState 不可用".to_string());
    (cmd, state)
}

/// 报告 + 告警的落地：整件事（选目录、写文件、弹窗）都在**自己的工作线程**上。
///
/// 调用点全在主线程（setup、run_on_main_thread 里的 body 命令、托盘回调），而
/// MessageBoxW 会一直阻塞到用户把它关掉 —— 那正是「绝不阻塞主线程」要挡住的东西，
/// 所以这里只做节流判定和 spawn。
fn report_gui_failure(
    app: &tauri::AppHandle,
    reason: &str,
    error: Option<&str>,
    native_fallback: &str,
) {
    // 两个判定各管一件事：报告按原因去重，弹窗整进程只一次。
    let (write_report, alert) = match app.try_state::<AppState>() {
        Some(state) => (
            state.alerts.claim_report(reason),
            state.alerts.claim_alert(),
        ),
        // 理论到不了（setup 之前不会调这里）；真到了也照样报告，不静默。
        None => (true, true),
    };
    let app = app.clone();
    let reason = reason.to_string();
    let error = error.map(str::to_string);
    let native_fallback = native_fallback.to_string();
    std::thread::spawn(move || {
        write_failure_report(
            &app,
            &reason,
            error.as_deref(),
            &native_fallback,
            write_report,
            alert,
        )
    });
}

/// 报告线程主体：读现场 -> 写盘 -> stderr 一行（含真实落地路径）-> 原生提示。
/// 任何一步失败都只降级成日志，绝不 panic。
fn write_failure_report(
    app: &tauri::AppHandle,
    reason: &str,
    error: Option<&str>,
    native_fallback: &str,
    write_report: bool,
    alert: bool,
) {
    let data_root = data_root();
    let core_dir = core_dir();
    let candidates = report_dir_candidates(&data_root, &std::env::temp_dir());
    let path = choose_report_path(&candidates, &report_file_name(reason), can_write_dir);
    let (core_cmd, core_state) = core_snapshot(app);
    // 先取状态快照（锁在 lock_body 里就放掉了），再探窗口：探测可能回到事件循环，
    // 拿着 body 锁去等主线程会死锁。
    let (body, granted) = match app.try_state::<AppState>() {
        Some(state) => (
            lock_body(&state),
            state
                .body_visible_ever
                .load(std::sync::atomic::Ordering::SeqCst),
        ),
        None => (BodySurfaceState::default(), false),
    };
    // 窗口在告警时刻很可能已经被销毁（T2 实测），这里读回的就是「不存在」。
    let windows = probe_windows(app);
    let timestamp = current_utc();
    let text = render_failure_report(&FailureContext {
        reason,
        error,
        data_root: &data_root,
        core_dir: &core_dir,
        core_cmd: core_cmd.as_deref(),
        core_state: &core_state,
        body,
        granted,
        windows: &windows,
        report_path: path.as_deref(),
        timestamp: &timestamp,
        native_fallback,
    });
    // 结构化行先出去：即使后面写盘失败，自动化也已经拿到了「该去哪找」。
    eprintln!("{}", stderr_report_line(reason, path.as_deref()));
    if write_report {
        match &path {
            Some(path) => {
                if let Err(write_error) = std::fs::write(path, text.as_bytes()) {
                    // 写不进去也必须让正文可见：全文退回 stderr。
                    eprintln!("[shell] gui-failure 报告写入失败: {write_error}");
                    eprintln!("{text}");
                }
            }
            None => eprintln!("{text}"),
        }
    } else {
        // 同一原因的重复失败：文件里已经是最新一份，不重写（正文就在上面那行指向的文件里）。
        eprintln!("[shell] gui-failure 同一原因的重复失败，未重写报告");
    }
    // 弹窗不依赖任何 Tauri 窗口：主窗被销毁时它是唯一还能把话说到眼前的出口。
    // 但整进程只弹一次 —— 第一条已经把话说清楚了，连弹只会让用户以为程序卡死。
    if alert {
        show_native_alert(&native_alert_message(reason, error, path.as_deref()));
    } else {
        eprintln!("[shell] gui-failure 本进程已弹过一次原生提示，本次不再弹（只留报告与上面这行）");
    }
}

/// 绕过 Tauri/webview 通道，直接对主窗 HWND 调 Win32。
///
/// Switch(Main) 失败的原因就是「收不到 webview 的消息」，此时 window.show() 走同一条
/// 通道、同样会失败；ShowWindow 只碰原生窗口，不需要 webview 参与。窗口已经被销毁
/// （T2 实测：T 约 2.8s 起 class='Tauri Window' 从枚举里消失）时拿不到 HWND，这里
/// 只返回 Err 让调用方记日志 —— 兜底显示失败绝不能 panic 或卡住主流程。
#[cfg(windows)]
fn force_show_main_window_native(app: &tauri::AppHandle) -> Result<(), String> {
    use windows_sys::Win32::Foundation::HWND;
    use windows_sys::Win32::UI::WindowsAndMessaging::{SetForegroundWindow, ShowWindow, SW_SHOW};

    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "main window missing（可能已被销毁）".to_string())?;
    let handle = window.hwnd().map_err(|e| e.to_string())?;
    // tauri 用的是 windows 0.61 的 HWND(pub *mut c_void)，windows-sys 0.59 的 HWND
    // 就是同一个裸指针类型；.0 直接互换，不需要新增依赖。
    let hwnd: HWND = handle.0 as HWND;
    if hwnd.is_null() {
        return Err("main hwnd is null".to_string());
    }
    unsafe {
        let _ = ShowWindow(hwnd, SW_SHOW);
        let _ = SetForegroundWindow(hwnd);
    }
    Ok(())
}

#[cfg(not(windows))]
fn force_show_main_window_native(_app: &tauri::AppHandle) -> Result<(), String> {
    Err("native fallback is Windows-only".to_string())
}

/// 弹一条原生中文提示。MessageBoxW 会阻塞到用户关掉它，所以它只在报告线程上被
/// 调用 —— 绝不在主线程上。它不依赖 Tauri/webview，也不要求主窗还在。
#[cfg(windows)]
fn show_native_alert(message: &str) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        MessageBoxW, MB_ICONERROR, MB_OK, MB_SETFOREGROUND,
    };
    let text: Vec<u16> = message.encode_utf16().chain(std::iter::once(0)).collect();
    let caption: Vec<u16> = "早空 Sora 启动异常"
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            text.as_ptr(),
            caption.as_ptr(),
            MB_OK | MB_ICONERROR | MB_SETFOREGROUND,
        );
    }
}

#[cfg(not(windows))]
fn show_native_alert(message: &str) {
    eprintln!("[shell] gui-failure alert: {message}");
}

/// 启动看门狗：T 之后如果没有任何窗口拿到过可见 owner，就写报告、绕过 webview 通道
/// 把主窗直接拉起来、弹一条中文提示。这是「唯一让主窗可见的入口失败」之后的最后一道
/// 兜底；线程不碰主线程、不 panic，每一步失败都只降级成日志。
fn spawn_visibility_watchdog(app: tauri::AppHandle) {
    let Some(wait) = watchdog_wait_ms(std::env::var(WATCHDOG_WAIT_ENV).ok().as_deref()) else {
        eprintln!("[shell] {WATCHDOG_WAIT_ENV}=0：启动可见性看门狗已关闭");
        return;
    };
    std::thread::spawn(move || {
        let started = std::time::Instant::now();
        std::thread::sleep(wait);
        let Some(state) = app.try_state::<AppState>() else {
            return;
        };
        let granted = state
            .body_visible_ever
            .load(std::sync::atomic::Ordering::SeqCst);
        if watchdog_verdict(granted, lock_body(&state), started.elapsed(), wait)
            != WatchdogVerdict::SilentFailure
        {
            return;
        }
        let last_error = match state.last_body_error.lock() {
            Ok(guard) => guard.clone(),
            Err(poisoned) => poisoned.into_inner().clone(),
        };
        // 报告里要写「兜底显示成功没有」，所以先试，再把结果带进报告。
        let fallback = match force_show_main_window_native(&app) {
            Ok(()) => {
                eprintln!("[shell] 已用 ShowWindow 直接拉起主窗（绕过 webview 通道）");
                "已执行 ShowWindow(SW_SHOW)+SetForegroundWindow（成功返回）".to_string()
            }
            Err(error) => {
                eprintln!("[shell] 原生兜底显示失败: {error}");
                format!("尝试 ShowWindow 失败: {error}")
            }
        };
        report_gui_failure(&app, "startup-watchdog", last_error.as_deref(), &fallback);
    });
}

/// body 命令失败时「不再静默」的入口：先记下错误原文（看门狗的报告要引用它，而失败
/// 发生在另一个线程上，没有别的途径传过去），再走报告 + 告警。
fn note_body_failure(app: &tauri::AppHandle, action: BodyAction, error: &str) {
    if let Some(state) = app.try_state::<AppState>() {
        if let Ok(mut slot) = state.last_body_error.lock() {
            *slot = Some(error.to_string());
        }
    }
    report_gui_failure(
        app,
        &format!("body-action:{action:?}"),
        Some(error),
        "未尝试（本次失败发生在 body 命令路径；启动看门狗会在等待时限后接管）",
    );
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

/// 把进程的工作目录定到**数据根**：安装目录里不该出现用户数据（ADR-09）。
///
/// 真机读数（2026-07-21，Windows 11 真机 + 打包后的 exe）：打包出来的目录里会多出
/// `debug.log`（内容是 pyimmwrapper.cpp / t_skinfilemap.cpp——**微软拼音输入法**）和一个
/// **字面量**叫 `%SystemDrive%` 的目录（ProgramData/Chatterfly/conf）。它们是 Windows 组件
/// 写进「拥有键盘焦点那个进程的工作目录」的产物，而启动器
/// （`start "" "%~dp0Sora.exe"`）让工作目录就是**安装目录**——于是用户的安装目录里多出
/// 别人的垃圾。
///
/// 工作目录定到数据根之后，这些东西落在**用户数据**里（那本来就是它们该去的地方），
/// 安装目录保持干净。`core_dir()` 走的是 exe 相对路径，WebView2 的档案目录另有覆盖，
/// 所以换工作目录不影响这两件事。
fn set_working_directory_to_data_root(data_root: &std::path::Path) -> std::io::Result<()> {
    std::fs::create_dir_all(data_root)?;
    std::env::set_current_dir(data_root)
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
    let mut status = {
        let outer = state.supervisor.lock().unwrap();
        let mut sup = outer.lock().unwrap();
        let _ = sup.maybe_restart();
        sup.status()
    };
    status.webview_data_dir = webview_data_dir_notice();
    status
}

#[tauri::command]
fn core_restart(state: tauri::State<'_, AppState>) -> Result<CoreStatus, String> {
    let outer = state.supervisor.lock().unwrap();
    let mut sup = outer.lock().unwrap();
    sup.stop();
    sup.start()?;
    let mut status = sup.status();
    status.webview_data_dir = webview_data_dir_notice();
    Ok(status)
}

#[tauri::command]
fn core_health(state: tauri::State<'_, AppState>) -> Result<HealthSummary, String> {
    let status = state
        .supervisor
        .lock()
        .unwrap()
        .lock()
        .unwrap()
        .status();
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

#[tauri::command]
fn provider_config_get() -> Result<std::collections::BTreeMap<String, String>, String> {
    Ok(core_process::read_provider_env(
        &core_process::provider_config_path(&data_root()),
    ))
}

#[tauri::command]
fn provider_config_set(
    config: std::collections::BTreeMap<String, String>,
) -> Result<Vec<String>, String> {
    let path = core_process::provider_config_path(&data_root());
    // Read-modify-write (model-face-routing D2): the settings form only knows a
    // subset of the keys, and a wholesale replacement silently dropped every
    // hand-edited or allowlisted-but-not-shown entry on each save.
    let merged = core_process::merge_provider_config(
        &core_process::read_provider_env(&path),
        &config,
    );
    core_process::write_provider_env(&path, &merged)?;
    // Re-read through the sanitizer: the caller sees exactly what hit the disk.
    Ok(core_process::read_provider_env(&path)
        .into_keys()
        .collect())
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

// --- 11.6: lock the vault when Windows locks or the machine sleeps ---

fn send_vault_lock(supervisor: &Mutex<CoreSupervisor>) {
    // Best-effort: a Core that is restarting or a loopback that refuses the
    // socket must never block or panic the shell. The vault re-locks on the
    // next lock event or stays sealed until the user unlocks.
    let ready = {
        let mut sup = match supervisor.lock() {
            Ok(sup) => sup,
            Err(_) => return,
        };
        let _ = sup.maybe_restart();
        match sup.status().ready {
            Some(ready) if ready.port != 0 => ready,
            _ => return,
        }
    };
    send_ws_vault_lock(&ready.host, ready.port, &ready.token);
}

/// Minimal WS client for exactly one request: auth, then vault.lock.
/// ADR-06: the token goes in the first auth message, never the URL.
fn send_ws_vault_lock(host: &str, port: u16, token: &str) {
    use std::io::{Read, Write};
    use std::net::TcpStream;

    let connect = |port: u16| -> Result<TcpStream, String> {
        let mut stream = TcpStream::connect((host, port)).map_err(|e| e.to_string())?;
        // Non-fatal keys for the masked frame are random; loopback only.
        let key_bytes = [
            0x73u8, 0x6f, 0x72, 0x61, 0x2d, 0x76, 0x61, 0x75, 0x6c, 0x74, 0x2d, 0x6c, 0x6f, 0x63,
            0x6b, 0x31,
        ];
        let masked: Vec<u8> = key_bytes
            .iter()
            .zip([0x11u8, 0x22, 0x33, 0x44].iter().cycle())
            .map(|(b, k)| b ^ k)
            .collect();
        let request = format!(
            "GET /ws HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: \
             Upgrade\r\nSec-WebSocket-Key: c29yYS12YXVsdC1sb2NrMQ==\r\nSec-WebSocket-Version: \
             13\r\n\r\n"
        );
        stream
            .write_all(request.as_bytes())
            .map_err(|e| e.to_string())?;
        let mut buf = [0u8; 1024];
        let read = stream.read(&mut buf).map_err(|e| e.to_string())?;
        let response = String::from_utf8_lossy(&buf[..read]);
        if !response.contains("101") {
            return Err(format!("handshake refused: {}", response.lines().next().unwrap_or("")));
        }
        // Frame 1: auth message (masked client frame, payload len 7-bit path).
        let auth = format!(
            "{{\"v\":1,\"revision\":0,\"type\":\"auth\",\"payload\":{{\"token\":\"{token}\"}}}}"
        );
        write_frame(&mut stream, 0x1, auth.as_bytes())?;
        // Frame 2: vault.lock (one-way; the reply is not awaited because the
        // machine may go to sleep mid-roundtrip).
        let lock = r#"{"v":1,"revision":0,"type":"vault.lock","payload":{"reason":"lock_screen"}}"#;
        write_frame(&mut stream, 0x1, lock.as_bytes())?;
        let _ = masked;
        Ok(stream)
    };
    let _ = connect(port);
}

fn write_frame(stream: &mut std::net::TcpStream, opcode: u8, payload: &[u8]) -> Result<(), String> {
    use std::io::Write;
    let mut frame = vec![0x80 | opcode];
    let mask: [u8; 4] = [0x11, 0x22, 0x33, 0x44];
    if payload.len() < 126 {
        frame.push(0x80 | payload.len() as u8);
    } else if payload.len() <= 0xffff {
        frame.push(0x80 | 126);
        frame.extend_from_slice(&(payload.len() as u16).to_be_bytes());
    } else {
        return Err("payload too large for lock frame".into());
    }
    frame.extend_from_slice(&mask);
    frame.extend(
        payload
            .iter()
            .zip(mask.iter().cycle())
            .map(|(b, k)| b ^ k),
    );
    stream
        .write_all(&frame)
        .map_err(|e| e.to_string())?;
    Ok(())
}

/// Windows thread: a message-only window receives session-lock and
/// sleep broadcasts; each event fires one best-effort `vault.lock` to Core.
#[cfg(windows)]
fn spawn_session_watch(supervisor: std::sync::Arc<Mutex<CoreSupervisor>>) {
    use std::sync::atomic::{AtomicPtr, Ordering};
    use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
    use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, DispatchMessageW, GetMessageW,
        RegisterClassW, TranslateMessage, HWND_MESSAGE,
        MSG, PBT_APMSUSPEND, WNDCLASSW, WM_POWERBROADCAST, WM_WTSSESSION_CHANGE, WTS_SESSION_LOCK,
    };

    static SUPERVISOR: AtomicPtr<()> = AtomicPtr::new(std::ptr::null_mut());

    unsafe extern "system" fn vault_watch_wndproc(
        hwnd: HWND,
        msg: u32,
        wparam: WPARAM,
        lparam: LPARAM,
    ) -> LRESULT {
        if msg == WM_WTSSESSION_CHANGE && wparam == WTS_SESSION_LOCK as usize
            || msg == WM_POWERBROADCAST && wparam == PBT_APMSUSPEND as usize
        {
            let ptr = SUPERVISOR.load(Ordering::Acquire);
            if !ptr.is_null() {
                let supervisor =
                    unsafe { std::sync::Arc::from_raw(ptr as *const Mutex<CoreSupervisor>) };
                send_vault_lock(&supervisor);
                std::mem::forget(supervisor); // the static copy stays alive
            }
        }
        unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) }
    }

    std::thread::spawn(move || {
        let class_name: Vec<u16> = "SoraVaultWatch\u{0}".encode_utf16().collect();
        let class = WNDCLASSW {
            style: 0,
            lpfnWndProc: Some(vault_watch_wndproc),
            cbClsExtra: 0,
            cbWndExtra: 0,
            hInstance: unsafe { GetModuleHandleW(std::ptr::null()) },
            hIcon: std::ptr::null_mut(),
            hCursor: std::ptr::null_mut(),
            hbrBackground: std::ptr::null_mut(),
            lpszMenuName: std::ptr::null(),
            lpszClassName: class_name.as_ptr(),
        };
        let hwnd = unsafe {
            if RegisterClassW(&class) == 0 {
                return;
            }
            CreateWindowExW(
                0,
                class_name.as_ptr(),
                std::ptr::null(),
                0,
                0,
                0,
                0,
                0,
                HWND_MESSAGE,
                std::ptr::null_mut(),
                class.hInstance,
                std::ptr::null(),
            )
        };
        if hwnd.is_null() {
            return;
        }
        SUPERVISOR.store(
            std::boxed::Box::into_raw(std::boxed::Box::new(supervisor)) as *mut (),
            Ordering::Release,
        );
        let mut msg: MSG = unsafe { std::mem::zeroed() };
        unsafe {
            while GetMessageW(&mut msg, hwnd, 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
    });
}

#[cfg(not(windows))]
fn spawn_session_watch(_supervisor: std::sync::Arc<Mutex<CoreSupervisor>>) {}


// ---------------------------------------------------------------------------
// WebView2 档案目录：默认位置写不进去时，退到数据根
//
// 现场（2026-10-19 实测）：受限环境里壳进程能写工作区、写不了 %USERPROFILE% 一侧；
// 而 WebView2 的档案目录恰好就在那里（<LocalAppData>\<identifier>），于是 WebView2
// 环境创建失败、配置窗口被销毁，用户屏幕上什么都没有。上一片只让这种失败「可见」，
// 本片让它不再发生。
//
// 三格对照（同一台机器、同一份二进制，只改 WEBVIEW2_USER_DATA_FOLDER）：
//   真实默认目录（1974 个文件、陈旧） -> 主窗连续可见 0/24 次采样：失败
//   工作区外全新目录                 -> 同样失败，且该目录根本没被创建
//   工作区内可写目录                 -> 连续可见 19/24，目录被写入 166 个文件
// 结论：失败与「目录是否存在 / 是否陈旧」无关，是写入范围的问题。
// 期望行为因此是：正常机器（默认位置可写）一个字都不改；
// 受限机器退到数据根下（Core 已经证明那里可写）。
//
// 为什么默认位置必须用「已知文件夹 API」算，而不是读 LOCALAPPDATA 环境变量：
// Tauri 会强制 data_directory = dirs::data_local_dir()/<identifier>
// （tauri/src/manager/webview.rs:537-545），dirs 在 Windows 上走 SHGetKnownFolderPath；
// 而 run-app-sandbox-safe.ps1 恰恰是靠改 LOCALAPPDATA 把数据根搬进工作区的 ——
// 两者不是一回事，用环境变量算就会算到别处去，于是「Core 起来了、窗口起不来」。
// ---------------------------------------------------------------------------

/// WebView2 认的档案目录环境变量。它必须在任何 webview 被创建之前设好：
/// Tauri 的配置窗口是在 setup() 里创建的（tauri/src/app.rs 的 setup 先建配置窗口、
/// 之后才调用用户闭包），所以在 .setup() 里设已经太晚 —— 只有 Builder 之前有效。
const WEBVIEW2_USER_DATA_FOLDER_ENV: &str = "WEBVIEW2_USER_DATA_FOLDER";

/// What `apply_webview_data_dir_override` decided, kept for the status command.
///
/// A one-slot global is enough: the decision happens once, in `run()`, before any
/// window exists. It is reported through `core_status` (the frame the shell already
/// polls) instead of a new command, so no additional round trip is added to startup.
static WEBVIEW_DATA_DIR_NOTICE: std::sync::Mutex<Option<WebviewDataDirNotice>> =
    std::sync::Mutex::new(None);

/// 与 tauri.conf.json 的 identifier 一致。Tauri 用它拼默认档案目录，
/// 所以它一变、这里算出来的「默认位置」就会指错；由
/// the_identifier_matches_tauri_conf 钉住。
const APP_IDENTIFIER: &str = "app.sora.desktop";

/// <LocalAppData>（已知文件夹）。
///
/// 用 SHGetFolderPathW 而不是 SHGetKnownFolderPath：前者由调用方提供缓冲区，
/// 不需要 CoTaskMemFree，也就不必为了释放再开 Win32_System_Com 特性。
#[cfg(windows)]
fn known_local_app_data() -> Option<std::path::PathBuf> {
    use windows_sys::Win32::UI::Shell::{SHGetFolderPathW, CSIDL_LOCAL_APPDATA};
    const MAX_PATH: usize = 260;
    let mut buf = [0u16; MAX_PATH];
    let hr = unsafe {
        SHGetFolderPathW(
            std::ptr::null_mut(),
            CSIDL_LOCAL_APPDATA as i32,
            std::ptr::null_mut(),
            0,
            buf.as_mut_ptr(),
        )
    };
    if hr < 0 {
        return None;
    }
    let end = buf.iter().position(|c| *c == 0).unwrap_or(buf.len());
    if end == 0 {
        return None;
    }
    Some(std::path::PathBuf::from(String::from_utf16_lossy(&buf[..end])))
}

#[cfg(not(windows))]
fn known_local_app_data() -> Option<std::path::PathBuf> {
    None
}

/// Tauri 会交给 WebView2 的默认档案目录：<LocalAppData>\<identifier>。
/// 算不出来时返回 None —— 那时不猜，保持现状。
fn default_webview_profile_dir(identifier: &str) -> Option<std::path::PathBuf> {
    known_local_app_data().map(|dir| dir.join(identifier))
}

/// 改写 WEBVIEW2_USER_DATA_FOLDER 的判定结果。
#[derive(Debug, Clone, PartialEq, Eq)]
enum WebviewDataDirPlan {
    /// 用户/环境已经设了：尊重它，一个字都不动。
    RespectExisting,
    /// 默认位置可写：什么都不做（正常机器上行为逐字不变）。
    KeepDefault,
    /// 默认位置不可写、回退目录可写：切到回退目录。
    UseFallback(std::path::PathBuf),
    /// 默认位置算不出来：不猜，保持现状。
    UnknownDefault,
    /// 两个都写不进去：只能记日志，交给上一片的失败可见性机制去说。
    Unavailable,
}

/// 纯函数：环境变量与文件系统都由调用方注入，所以每条分支都能被单测钉住，
/// 也不会在测试之间互相污染进程级环境。
fn webview_data_dir_plan(
    existing: Option<&str>,
    default_profile_dir: Option<&std::path::Path>,
    fallback: &std::path::Path,
    writable: impl Fn(&std::path::Path) -> bool,
) -> WebviewDataDirPlan {
    if let Some(value) = existing {
        if !value.trim().is_empty() {
            return WebviewDataDirPlan::RespectExisting;
        }
    }
    let Some(default_dir) = default_profile_dir else {
        return WebviewDataDirPlan::UnknownDefault;
    };
    // 顺序要紧：先问默认位置。默认位置可写就什么都不做 ——
    // 先问回退目录会把正常机器也切走（换档案目录 = 丢掉 localStorage 与缓存）。
    if writable(default_dir) {
        return WebviewDataDirPlan::KeepDefault;
    }
    if writable(fallback) {
        return WebviewDataDirPlan::UseFallback(fallback.to_path_buf());
    }
    WebviewDataDirPlan::Unavailable
}

/// 在 run() 顶部、Builder 之前调用（见 WEBVIEW2_USER_DATA_FOLDER_ENV 的注释：
/// 那是最后一个「窗口还没被创建」的时机）。
fn webview_data_dir_notice() -> Option<WebviewDataDirNotice> {
    WEBVIEW_DATA_DIR_NOTICE
        .lock()
        .ok()
        .and_then(|slot| slot.clone())
}

fn apply_webview_data_dir_override(data_root: &std::path::Path) {
    let existing = std::env::var(WEBVIEW2_USER_DATA_FOLDER_ENV).ok();
    let default_dir = default_webview_profile_dir(APP_IDENTIFIER);
    let fallback = data_root.join("webview");
    match webview_data_dir_plan(existing.as_deref(), default_dir.as_deref(), &fallback, can_write_dir) {
        WebviewDataDirPlan::RespectExisting => {
            eprintln!(
                "[shell] webview-data-dir 来自环境变量，不改写：{}",
                existing.as_deref().unwrap_or("").trim()
            );
        }
        WebviewDataDirPlan::KeepDefault => {}
        WebviewDataDirPlan::UnknownDefault => {
            eprintln!("[shell] webview-data-dir 无法解析默认档案目录；沿用默认行为");
        }
        WebviewDataDirPlan::UseFallback(dir) => {
            let notice = WebviewDataDirNotice {
                kind: "fallback".to_string(),
                fallback: dir.display().to_string(),
                default: default_dir.as_deref().map(|d| d.display().to_string()),
            };
            if let Ok(mut slot) = WEBVIEW_DATA_DIR_NOTICE.lock() {
                *slot = Some(notice);
            }
            std::env::set_var(WEBVIEW2_USER_DATA_FOLDER_ENV, &dir);
            eprintln!(
                "[shell] webview-data-dir default={} writable=false fallback={}（已切换：默认档案目录写不进去会让 WebView2 起不来、窗口永不显示）",
                default_dir
                    .as_deref()
                    .map(|d| d.display().to_string())
                    .unwrap_or_else(|| "(unknown)".to_string()),
                dir.display()
            );
        }
        WebviewDataDirPlan::Unavailable => {
            let notice = WebviewDataDirNotice {
                kind: "unavailable".to_string(),
                fallback: fallback.display().to_string(),
                default: default_dir.as_deref().map(|d| d.display().to_string()),
            };
            if let Ok(mut slot) = WEBVIEW_DATA_DIR_NOTICE.lock() {
                *slot = Some(notice);
            }
            eprintln!(
                "[shell] webview-data-dir default={} 与 {} 都不可写；WebView2 可能起不来（现场由 gui-failure 报告记录）",
                default_dir
                    .as_deref()
                    .map(|d| d.display().to_string())
                    .unwrap_or_else(|| "(unknown)".to_string()),
                fallback.display()
            );
        }
    }
}

/// 让浮窗**不进任务栏**，并把扩展样式读回来核对。
///
/// 真机读数（2026-07-20）：tauri.conf.json 里写了 skipTaskbar: true，但平台给浮窗的
/// 扩展样式是 WS_EX_APPWINDOW（=占一个任务栏位置）而不是 WS_EX_TOOLWINDOW（=不进
/// 任务栏）——配置与平台不一致，桌面伴侣会在任务栏上留一个按钮。
///
/// Tauri 没有 skip-taskbar 的 getter（与鼠标穿透一样：注释里写着「exposes no
/// getter」），所以唯一诚实的核对方式就是**直接读扩展样式本身**：设完不看读数，
/// 等于没做。
/// 只动「不进任务栏」那两位（WS_EX_TOOLWINDOW / 不带 WS_EX_APPWINDOW），并读回核对。
///
/// **为什么自己动而不调 Tauri 的 setter**：真机读数（2026-07-20）显示 Tauri 的
/// set_skip_taskbar(true) 之后扩展样式一点没变（ex 仍是 0x40118）。而这里的写法是
/// 「读当前值 → 只改那两位 → 写回」，所以**别的位（穿透的 WS_EX_TRANSPARENT/LAYERED）
/// 不会被顺手抹掉**。
///
/// **为什么还要读回**：「我们要求过」不等于「它发生了」。
#[cfg(windows)]
fn force_float_taskbar_bits(window: &tauri::WebviewWindow) -> Result<(), String> {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetWindowLongW, SetWindowLongW, GWL_EXSTYLE, WS_EX_APPWINDOW, WS_EX_TOOLWINDOW,
    };
    let hwnd = window.hwnd().map_err(|e| e.to_string())?;
    unsafe {
        let mut ex = GetWindowLongW(hwnd.0 as *mut std::ffi::c_void, GWL_EXSTYLE) as u32;
        ex |= WS_EX_TOOLWINDOW;
        ex &= !WS_EX_APPWINDOW;
        SetWindowLongW(
            hwnd.0 as *mut std::ffi::c_void,
            GWL_EXSTYLE,
            ex as i32,
        );
    }
    let ex = unsafe { GetWindowLongW(hwnd.0 as *mut std::ffi::c_void, GWL_EXSTYLE) } as u32;
    if ex & WS_EX_TOOLWINDOW == 0 || ex & WS_EX_APPWINDOW != 0 {
        return Err(format!(
            "float window did not apply skip-taskbar (ex=0x{ex:X})"
        ));
    }
    Ok(())
}

/// 启动时用：Tauri 的 setter 也调一次（让它的内部状态与平台一致），再自己动那两位。
#[cfg(windows)]
fn apply_float_skip_taskbar(window: &tauri::WebviewWindow) -> Result<(), String> {
    window.set_skip_taskbar(true).map_err(|e| e.to_string())?;
    force_float_taskbar_bits(window)
}

/// 非 Windows 上没有任务栏这回事，直接成功。
#[cfg(not(windows))]
fn apply_float_skip_taskbar(_window: &tauri::WebviewWindow) -> Result<(), String> {
    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let root = data_root();
    // Must run before ANY webview is built: WEBVIEW2_USER_DATA_FOLDER is read by
    // WebView2 when it creates the profile, and Tauri creates its windows in
    // setup() -- i.e. after Builder::default(). Without this call the fallback
    // is dead code and a machine whose default profile dir is unwritable shows
    // no window at all (the exact failure this slice fixes).
    apply_webview_data_dir_override(&root);
    // The working directory must not be the install directory: Windows
    // components (the IME) write into the working directory of the process
    // that holds the keyboard focus, and the user's install folder is not a
    // place for that (ADR-09).
    if let Err(error) = set_working_directory_to_data_root(&root) {
        eprintln!(
            "[shell] working directory stays at the install directory: {error}"
        );
    }
    let core = core_dir();
    let mut supervisor = CoreSupervisor::new(root, core);
    if let Err(e) = supervisor.start() {
        eprintln!("[shell] failed to start core: {e}");
    }
    let supervisor = std::sync::Arc::new(Mutex::new(supervisor));
    spawn_session_watch(supervisor.clone());
    // 原生执行器通道（G1）：Core 起来之后把这条连接建起来，断线自行退避重连。
    // 通道没连上时 Core 侧的桌面动作整体不可见，工具面因此不会出现
    // 「看得见但永远失败」的工具。
    desktop_executor::spawn_channel(supervisor.clone());

    tauri::Builder::default()
        .manage(AppState {
            supervisor: Mutex::new(supervisor),
            body: Mutex::new(BodySurfaceState::default()),
            body_visible_ever: std::sync::atomic::AtomicBool::new(false),
            alerts: AlertThrottle::default(),
            last_body_error: Mutex::new(None),
        })
        .invoke_handler(tauri::generate_handler![
            core_status,
            core_restart,
            core_health,
            provider_config_get,
            provider_config_set,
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
            // 浮窗是桌面伴侣，不该在任务栏上占一个位置：配置里写了 skipTaskbar，
            // 平台没照做（真机读数 2026-07-20），所以这里显式要一次，并且读回核对。
            if let Some(float) = app.get_webview_window("float") {
                if let Err(error) = apply_float_skip_taskbar(&float) {
                    eprintln!("[shell] float skip-taskbar not applied: {error}");
                }
            }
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
                            (state.supervisor.lock().unwrap().lock().unwrap()).stop();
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
            // 上面这条（此刻）是唯一让主窗可见的入口。它失败、或者它成功了但窗口随后被
            // 销毁，用户屏幕上都不会有任何东西 —— 挂上看门狗做兜底。
            spawn_visibility_watchdog(app.handle().clone());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while running tauri application")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app_handle.try_state::<AppState>() {
                    (state.supervisor.lock().unwrap().lock().unwrap()).stop();
                }
            }
        });
}

#[cfg(test)]
mod body_tests {
    use std::cell::{Cell, RefCell};
    use std::collections::VecDeque;

    use super::*;

    // 下面这几个 `pub(crate)` 只为了让 gui_failure_tests 复用这套假窗口做反证
    // （不再写第二个假实现）；断言与行为一个字都没改。
    #[derive(Debug, Clone, Copy, PartialEq, Eq)]
    pub(crate) enum Operation {
        Show(BodySurface),
        Hide(BodySurface),
        ClickThrough(bool),
        AlwaysOnTop(bool),
        FocusMain,
    }

    #[derive(Default)]
    pub(crate) struct FakeWindows {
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

        pub(crate) fn fail(&self, operation: Operation, after_effect: bool) {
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

    pub(crate) fn start_main() -> (BodySurfaceState, FakeWindows) {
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

#[cfg(test)]
mod gui_failure_tests {
    use std::path::{Path, PathBuf};
    use std::sync::Arc;
    use std::time::Duration;

    use super::body_tests::{start_main, FakeWindows, Operation};
    use super::*;

    const WAIT: Duration = Duration::from_millis(WATCHDOG_DEFAULT_WAIT_MS);

    fn hidden() -> BodySurfaceState {
        BodySurfaceState::default()
    }

    fn shown(epoch: u64) -> BodySurfaceState {
        BodySurfaceState {
            primary: BodySurface::Main,
            epoch,
            click_through: false,
            always_on_top: true,
        }
    }

    #[test]
    fn the_watchdog_alerts_only_when_no_visible_owner_was_ever_published() {
        // 还没到 T：继续等，不许提前弹。
        assert_eq!(
            watchdog_verdict(false, hidden(), WAIT - Duration::from_millis(1), WAIT),
            WatchdogVerdict::StillWaiting
        );
        // 到点仍没有任何成功发布：这就是「启动静默失败」的形状。
        assert_eq!(
            watchdog_verdict(false, hidden(), WAIT, WAIT),
            WatchdogVerdict::SilentFailure
        );
        // 晚到也一样告警（判定不是「恰好等于 T」）。
        assert_eq!(
            watchdog_verdict(false, hidden(), Duration::from_secs(300), WAIT),
            WatchdogVerdict::SilentFailure
        );
        // 正对照：已经成功发布过可见 owner -> 健康，而且不必等到 T。
        assert_eq!(
            watchdog_verdict(true, hidden(), Duration::from_millis(1), WAIT),
            WatchdogVerdict::Healthy
        );
        // 负对照（这条是「只看 primary」会误报的形状）：用户在 T 内让窗口显示过、
        // 又自己从托盘隐藏 —— primary 回到 Hidden，但那时确实发布过可见 owner。
        assert_eq!(
            watchdog_verdict(true, hidden(), Duration::from_secs(300), WAIT),
            WatchdogVerdict::Healthy
        );
        // granted=false 但 primary 非 Hidden（状态机不该产生）：形态上是「看得见」。
        assert_eq!(
            watchdog_verdict(false, shown(1), Duration::from_secs(300), WAIT),
            WatchdogVerdict::Healthy
        );
    }

    #[test]
    fn a_failed_apply_publishes_no_visible_owner_even_though_it_bumps_the_epoch() {
        // 反证 `epoch` 不能当「成功发布过可见 owner」：`switch()` 在
        // `windows.set_click_through(false)?` **成功之后**、`show()` 之前就会写
        // click_through，而 `apply()` 结尾只看字段有没有变、不看 result。
        // 场景：用户开了浮窗穿透 -> Switch(Main) 在 show 上失败 -> 回滚也失败 ->
        // primary 被撤销回 Hidden，而 click_through 那次改动已经把 epoch 推上去。
        let (mut state, windows) = start_main();
        state.apply(&windows, BodyAction::ToggleFloat).unwrap();
        state
            .apply(&windows, BodyAction::ClickThrough(true))
            .unwrap();
        let epoch_before = state.epoch;

        windows.fail(Operation::Show(BodySurface::Main), false);
        windows.fail(Operation::Hide(BodySurface::Main), false);
        let result = state.apply(&windows, BodyAction::Switch(BodySurface::Main));

        // (a) 这次 apply 失败了，epoch 却照样涨 —— 它就是不能当成功计数。
        assert!(result.is_err(), "{result:?}");
        assert!(
            state.epoch > epoch_before,
            "失败的 apply 也把 epoch 推上去了：{epoch_before} -> {}",
            state.epoch
        );
        assert_eq!(state.primary, BodySurface::Hidden, "回滚失败后租约被撤销");
        // (b) 判据看的是结果本身，不是 epoch。喂进来的形状和 apply_body_action 里
        //     一样：把 apply 的结果映射成「快照 + 成功与否」。
        let published = result.clone().map(|()| state);
        assert!(!publishes_visible_owner(&published));
        // (c) 用这条失败结果喂看门狗（granted 仍是 false）：必须告警。
        //     把判据改回 `state.epoch > 0` 时，这条就会转红 —— 这就是它的自证。
        assert!(state.epoch > 0, "前提：epoch 确实被推上去了");
        assert_eq!(
            watchdog_verdict(false, state, WAIT, WAIT),
            WatchdogVerdict::SilentFailure
        );
    }

    #[test]
    fn the_confirmed_false_negative_shape_now_alerts() {
        // gui-verifier 用仓库外 harness 确证的那条形状（它的 S2）：先来一个
        // 「成功、但不发布 owner」的动作（Hidden 下唯一可达的是 AlwaysOnTop(false)，
        // epoch 0 -> 1），再让 Switch(Main) 失败 —— 旧判据（epoch>0）给 Healthy，
        // 就是那个假阴性。
        let mut state = BodySurfaceState::default();
        let windows = FakeWindows::default();
        state
            .apply(&windows, BodyAction::AlwaysOnTop(false))
            .unwrap();
        assert_eq!(state.epoch, 1, "成功但没发布任何 owner");
        assert_eq!(state.primary, BodySurface::Hidden);

        windows.fail(Operation::Show(BodySurface::Main), true);
        let result = state.apply(&windows, BodyAction::Switch(BodySurface::Main));

        assert!(result.is_err());
        assert_eq!(state.primary, BodySurface::Hidden);
        assert_eq!(state.epoch, 1, "这次失败没有再改字段");
        // 新判据告警；旧判据（granted 直接用 epoch>0）会给出 Healthy —— 这条
        // 对照就留在测试里，防止有人把判据改回去。
        assert_eq!(
            watchdog_verdict(false, state, WAIT, WAIT),
            WatchdogVerdict::SilentFailure
        );
        assert_ne!(
            watchdog_verdict(state.epoch > 0, state, WAIT, WAIT),
            WatchdogVerdict::SilentFailure,
            "旧判据的假阴性：epoch>0 会被当成健康"
        );
    }

    #[test]
    fn the_epoch_moves_without_any_visible_owner_even_from_a_fresh_start() {
        // 更强的一条：从**全新状态**出发（一次成功发布都没有），epoch 也能变成 1。
        // AlwaysOnTop(false) 会成功改掉 always_on_top，而它与「有没有人看见过窗口」
        // 毫无关系 —— 这正是「epoch>0 就当健康」会漏掉的那种静默形状。
        let mut state = BodySurfaceState::default();
        let windows = FakeWindows::default();
        let result = state.apply(&windows, BodyAction::AlwaysOnTop(false));

        assert!(result.is_ok());
        assert_eq!(state.primary, BodySurface::Hidden);
        assert!(state.epoch > 0, "epoch=1 与「有人看见过窗口」无关");
        let published = result.clone().map(|()| state);
        assert!(!publishes_visible_owner(&published));
        assert_eq!(
            watchdog_verdict(false, state, WAIT, WAIT),
            WatchdogVerdict::SilentFailure
        );
    }

    #[test]
    fn the_wait_can_be_overridden_and_zero_turns_the_watchdog_off() {
        assert_eq!(watchdog_wait_ms(None), Some(WAIT));
        assert_eq!(
            watchdog_wait_ms(Some("1500")),
            Some(Duration::from_millis(1500))
        );
        // 环境变量常常带空格（用户从别处粘过来）。
        assert_eq!(
            watchdog_wait_ms(Some(" 250 ")),
            Some(Duration::from_millis(250))
        );
        // 0 = 显式关闭（自动化里让壳保持老行为）。
        assert_eq!(watchdog_wait_ms(Some("0")), None);
        // 非法值退回默认，绝不 panic。
        for broken in ["", "abc", "-1", "20s", "1.5"] {
            assert_eq!(watchdog_wait_ms(Some(broken)), Some(WAIT), "{broken:?}");
        }
    }

    #[test]
    fn the_report_prefers_the_data_root_and_falls_back_to_temp() {
        let root = PathBuf::from(r"C:\Users\me\AppData\Local\Sora");
        let temp = PathBuf::from(r"C:\Users\me\AppData\Local\Temp");
        let candidates = report_dir_candidates(&root, &temp);
        // 顺序被钉住：先 data_root/logs（和 Core 日志同一处），再 temp_dir()。
        assert_eq!(candidates, vec![root.join("logs"), temp.clone()]);

        // 首选可写 -> 就写那儿。
        assert_eq!(
            choose_report_path(&candidates, "r.log", |_| true),
            Some(root.join("logs").join("r.log"))
        );
        // data_root 不可写（沙箱拒了 %LOCALAPPDATA%）-> 退到 TEMP。
        assert_eq!(
            choose_report_path(&candidates, "r.log", |dir| dir == temp.as_path()),
            Some(temp.join("r.log"))
        );
        // 两个都不可写 -> None；调用方必须把正文打回 stderr，而不是假装写了。
        assert_eq!(choose_report_path(&candidates, "r.log", |_| false), None);
    }

    /// 探针根：当前测试可执行文件所在目录（cargo 刚往那里写过东西，一定可写）。
    /// **不能**用 std::env::temp_dir()：本机实测独立子进程在 %TEMP% 与
    /// %LOCALAPPDATA% 下建目录/写文件都是 os error 5（拒绝访问）——
    /// 而 %LOCALAPPDATA%\Sora\logs 是「目录存在、写文件被拒」。
    /// 这两条读数正是 can_write_dir 必须真写一次、而不是只建目录的原因。
    fn probe_root() -> PathBuf {
        std::env::current_exe()
            .ok()
            .and_then(|exe| exe.parent().map(|parent| parent.to_path_buf()))
            .unwrap_or_else(std::env::temp_dir)
    }

    #[test]
    fn writability_is_proven_by_a_real_write_not_by_making_the_directory() {
        let dir = probe_root().join(format!("sora-gui-report-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        assert!(can_write_dir(&dir), "{}", dir.display());
        assert!(dir.is_dir());
        // 探针文件不留垃圾。
        assert!(!dir.join(".sora-report-probe").exists());
        let _ = std::fs::remove_dir_all(&dir);

        // 负对照：路径被一个**同名文件**占着 —— create_dir_all 会失败。这就是
        // 「只建目录」的探针会骗人的形状（目录存在但写不进去是同一个坑的另一面）。
        let occupied = probe_root().join(format!("sora-gui-report-{}", std::process::id()));
        std::fs::write(&occupied, b"x").expect("write occupied path");
        assert!(!can_write_dir(&occupied), "{}", occupied.display());
        let _ = std::fs::remove_file(&occupied);

        // 最关键的一条：目录**能建**（create_dir_all 成功），但探针文件写不进去。
        // 本机 %LOCALAPPDATA%\Sora\logs 就是这个形状（目录在、write 被拒）。用一个
        // 占住探针文件名的**目录**复现它 —— 只跑 create_dir_all 的实现在这里会乐观
        // 地回 true，于是报告会「落到」一个写不进去的地方，用户拿不到任何文件。
        let blocked = probe_root().join(format!("sora-gui-blocked-{}", std::process::id()));
        std::fs::create_dir_all(blocked.join(".sora-report-probe")).expect("pre-create probe dir");
        assert!(!can_write_dir(&blocked), "{}", blocked.display());
        let _ = std::fs::remove_dir_all(&blocked);
    }

    #[test]
    fn both_candidates_being_unwritable_degrades_to_stderr_not_to_a_lie() {
        // 本机实测的现场：%LOCALAPPDATA%\Sora\logs 存在但写不进去、%TEMP% 连目录都
        // 建不出来 —— 于是报告落不了盘。这时三样出口必须一致地承认「没落盘」：
        // 路径选择返回 None、stderr 行说未落盘、报告正文不写「全文就在 <路径>」。
        let candidates = report_dir_candidates(
            Path::new(r"C:\Users\me\AppData\Local\Sora"),
            Path::new(r"C:\Users\me\AppData\Local\Temp"),
        );
        assert_eq!(choose_report_path(&candidates, "r.log", |_| false), None);
        assert!(stderr_report_line("startup-watchdog", None).contains("未落盘"));
        let windows = [WindowProbe {
            label: "main",
            exists: false,
            visible: None,
        }];
        let text = render_failure_report(&FailureContext {
            reason: "startup-watchdog",
            error: Some("failed to receive message from webview"),
            data_root: Path::new(r"C:\Users\me\AppData\Local\Sora"),
            core_dir: Path::new(r"C:\app\core"),
            core_cmd: None,
            core_state: "phase=Ready 监听=127.0.0.1:60202 错误=无",
            body: hidden(),
            granted: false,
            windows: &windows,
            report_path: None,
            timestamp: "2026-10-19 02:47:57 UTC",
            native_fallback: "尝试 ShowWindow 失败: main window missing（可能已被销毁）",
        });
        assert!(text.contains("没能落盘"), "{text}");
        assert!(!text.contains("报告全文就在"), "{text}");
        assert!(
            text.contains("failed to receive message from webview"),
            "{text}"
        );
        assert!(text.contains("main: 窗口不存在"), "{text}");
    }

    #[test]
    fn report_file_names_are_safe_stable_and_per_reason() {
        assert_eq!(
            report_file_name("startup-watchdog"),
            "gui-failure-startup-watchdog.log"
        );
        assert_eq!(
            report_file_name("body-action:Switch(Main)"),
            "gui-failure-body-action-switch-main.log"
        );
        assert_eq!(report_file_name(""), "gui-failure.log");
        assert_eq!(report_file_name("///"), "gui-failure.log");
        // 同一原因 -> 同一文件名：重复失败覆盖同一份报告，磁盘不会长。
        assert_eq!(
            report_file_name("startup-watchdog"),
            report_file_name("startup-watchdog")
        );
        // 分隔符与空格不得原样进文件名。
        let name = report_file_name(r"a/b\c d");
        assert!(
            !name.contains('/') && !name.contains('\\') && name.ends_with(".log"),
            "{name}"
        );
    }

    #[test]
    fn the_report_carries_every_fact_a_support_call_needs() {
        let windows = [
            WindowProbe {
                label: "main",
                exists: true,
                visible: Some(false),
            },
            WindowProbe {
                label: "float",
                exists: false,
                visible: None,
            },
        ];
        let error = "runtime error: failed to receive message from webview; rollback failed: runtime error: failed to receive message from webview; body lease revoked";
        let ctx = FailureContext {
            reason: "startup-watchdog",
            error: Some(error),
            data_root: Path::new(r"C:\Users\me\AppData\Local\Sora"),
            core_dir: Path::new(r"C:\app\core"),
            core_cmd: Some("uv run python -m sora"),
            core_state: "phase=Ready 监听=127.0.0.1:60202 错误=无",
            body: hidden(),
            granted: false,
            windows: &windows,
            report_path: Some(Path::new(
                r"C:\Users\me\AppData\Local\Sora\logs\gui-failure-startup-watchdog.log",
            )),
            timestamp: "2026-10-19 02:47:57 UTC",
            native_fallback: "尝试 ShowWindow 失败: main window missing（可能已被销毁）",
        };
        let text = render_failure_report(&ctx);
        for needle in [
            // 失败错误原文，一字不改
            error,
            "startup-watchdog",
            "2026-10-19 02:47:57 UTC",
            r"C:\Users\me\AppData\Local\Sora",
            r"C:\app\core",
            "uv run python -m sora",
            "127.0.0.1:60202",
            "epoch=0",
            "main: 存在, is_visible()=false",
            "float: 窗口不存在",
            "main window missing（可能已被销毁）",
            "gui-failure-startup-watchdog.log",
            "msedgewebview2.exe",
            "[shell]/[core]",
        ] {
            assert!(text.contains(needle), "报告缺少 {needle:?}:\n{text}");
        }

        // 负对照：body 状态机没报过错时，报告不能假装有原文 —— 它要说清
        // 「前端从未握手」这个不同的结论，并且点明报告没落盘。
        let no_handshake = FailureContext {
            error: None,
            body: shown(1),
            report_path: None,
            ..ctx
        };
        let text = render_failure_report(&no_handshake);
        assert!(text.contains("(无：body 状态机没有报错"), "{text}");
        assert!(text.contains("有可见 owner 或曾经发布过"), "{text}");
        assert!(text.contains("没能落盘"), "{text}");
        assert!(!text.contains("failed to receive message"), "{text}");
    }

    #[test]
    fn the_report_conclusion_uses_the_same_criterion_as_the_watchdog() {
        // 与看门狗同源的判据：只有 granted=false 且 primary=Hidden 才是「从来没有」。
        // 这组输入正是 T1 证伪过的形状 —— epoch=1（被成功的 AlwaysOnTop(false) 推上去
        // 的）而从来没有人看见过窗口。
        let windows = [WindowProbe {
            label: "main",
            exists: false,
            visible: None,
        }];
        let ctx = FailureContext {
            reason: "startup-watchdog",
            error: Some("failed to receive message from webview"),
            data_root: Path::new(r"C:\Users\me\AppData\Local\Sora"),
            core_dir: Path::new(r"C:\app\core"),
            core_cmd: None,
            core_state: "phase=Ready 监听=127.0.0.1:60202 错误=无",
            body: BodySurfaceState {
                primary: BodySurface::Hidden,
                epoch: 1,
                ..hidden()
            },
            granted: false,
            windows: &windows,
            report_path: None,
            timestamp: "2026-10-19 03:00:00 UTC",
            native_fallback: "尝试 ShowWindow 失败: main window missing（可能已被销毁）",
        };
        let text = render_failure_report(&ctx);
        assert!(
            text.contains("没有任何窗口成功发布过可见 owner"),
            "granted=false 必须走「从来没有」那句：\n{text}"
        );
        assert!(!text.contains("有可见 owner 或曾经发布过"), "{text}");
        // 对照：旧判据（epoch == 0）在这组输入下会走 else 那句 —— 那就是错句。
        let old_criterion_takes_the_other_branch =
            !(ctx.body.epoch == 0 && ctx.body.primary == BodySurface::Hidden);
        assert!(
            old_criterion_takes_the_other_branch,
            "前提：旧的 epoch==0 判据在这组输入下会给错句"
        );
        // 而看门狗在同一组输入下也告警（两个出口判据一致，不再互相矛盾）。
        assert_eq!(
            watchdog_verdict(ctx.granted, ctx.body, WAIT, WAIT),
            WatchdogVerdict::SilentFailure
        );

        // 反方向：granted=true（真的发布过可见 owner）-> 另一句。
        let published = FailureContext {
            granted: true,
            ..ctx
        };
        let text = render_failure_report(&published);
        assert!(text.contains("有可见 owner 或曾经发布过"), "{text}");
        assert!(!text.contains("没有任何窗口成功发布过可见 owner"), "{text}");
    }

    #[test]
    fn the_stderr_line_names_the_real_report_path() {
        let path =
            Path::new(r"C:\Users\me\AppData\Local\Sora\logs\gui-failure-startup-watchdog.log");
        let line = stderr_report_line("startup-watchdog", Some(path));
        assert!(
            line.starts_with("[shell] gui-failure reason=startup-watchdog report="),
            "{line}"
        );
        assert!(line.ends_with("gui-failure-startup-watchdog.log"), "{line}");
        // 没落盘时也要说清「没落盘」，不能让读者以为文件在那儿。
        let missing = stderr_report_line("startup-watchdog", None);
        assert!(missing.contains("未落盘"), "{missing}");
        assert!(!missing.contains(".log"), "{missing}");
    }

    #[test]
    fn the_alert_fires_once_per_process_and_the_report_once_per_reason() {
        let throttle = AlertThrottle::default();
        // 报告：按 reason 去重，不同原因各留一份。
        assert!(throttle.claim_report("startup-watchdog"));
        assert!(!throttle.claim_report("startup-watchdog"));
        assert!(throttle.claim_report("body-action:Switch(Main)"));
        assert!(!throttle.claim_report("body-action:Switch(Main)"));
        // 弹窗：**整进程**只一次 —— 启动那次 body-action 失败之后，20 秒后的
        // startup-watchdog 不该再弹第二个，用户不该被连弹两次。
        assert!(throttle.claim_alert());
        assert!(!throttle.claim_alert());
        assert!(!throttle.claim_alert());

        // 锁中毒（别处 panic 过）不能让「不再静默」失效：两个判定都必须照常回答。
        let poisoned = Arc::new(AlertThrottle::default());
        let poisoner = Arc::clone(&poisoned);
        let _ = std::thread::spawn(move || {
            let _guard = poisoner.reported.lock().unwrap();
            panic!("poison the throttle on purpose");
        })
        .join();
        assert!(poisoned.reported.is_poisoned());
        assert!(poisoned.claim_report("startup-watchdog"));
        assert!(!poisoned.claim_report("startup-watchdog"));
        assert!(poisoned.claim_alert());
        assert!(!poisoned.claim_alert());
    }

    #[test]
    fn the_native_prompt_points_at_the_report_or_says_it_could_not_be_written() {
        let error = "runtime error: failed to receive message from webview";
        let with_path = native_alert_message(
            "startup-watchdog",
            Some(error),
            Some(Path::new(r"C:\Temp\gui-failure-startup-watchdog.log")),
        );
        assert!(with_path.contains("桌面窗口没能显示"), "{with_path}");
        assert!(with_path.contains(r"C:\Temp\gui-failure-startup-watchdog.log"));
        assert!(with_path.contains(error));
        assert!(with_path.contains("startup-watchdog"));

        let without = native_alert_message("startup-watchdog", None, None);
        assert!(without.contains("从未发起握手"), "{without}");
        assert!(without.contains("终端"), "{without}");
        assert!(!without.contains(".log"), "{without}");
    }

    #[test]
    fn the_timestamp_is_a_readable_utc_stamp() {
        assert_eq!(format_utc(0), "1970-01-01 00:00:00 UTC");
        assert_eq!(format_utc(1_700_000_000), "2023-11-14 22:13:20 UTC");
        // 闰日：2024-02-29 00:00:00 UTC。
        assert_eq!(format_utc(1_709_164_800), "2024-02-29 00:00:00 UTC");
        assert_eq!(format_utc(86_399), "1970-01-01 23:59:59 UTC");
        assert_eq!(format_utc(86_400), "1970-01-02 00:00:00 UTC");
    }
}

#[cfg(test)]
mod webview_data_dir_tests {
    use super::*;
    use std::cell::RefCell;
    use std::path::PathBuf;

    fn dir(name: &str) -> PathBuf {
        PathBuf::from(name)
    }

    #[test]
    fn a_writable_default_is_never_replaced_by_the_fallback() {
        let default = dir("D:/LocalAppData/app.sora.desktop");
        let fallback = dir("D:/data/webview");
        // 正常机器：默认位置可写 —— 必须什么都不做。
        // （换档案目录 = 用户丢掉 localStorage 与缓存，是真实回归。）
        let plan = webview_data_dir_plan(None, Some(&default), &fallback, |_| true);
        assert_eq!(plan, WebviewDataDirPlan::KeepDefault);
        // 反方向：默认不可写、回退可写 —— 必须切过去，否则窗口起不来。
        let plan = webview_data_dir_plan(None, Some(&default), &fallback, |p| p == fallback);
        assert_eq!(plan, WebviewDataDirPlan::UseFallback(fallback.clone()));
    }

    #[test]
    fn the_default_directory_is_probed_before_the_fallback() {
        let default = dir("D:/LocalAppData/app.sora.desktop");
        let fallback = dir("D:/data/webview");
        let seen: RefCell<Vec<PathBuf>> = RefCell::new(Vec::new());
        let plan = webview_data_dir_plan(None, Some(&default), &fallback, |p| {
            seen.borrow_mut().push(p.to_path_buf());
            false
        });
        assert_eq!(plan, WebviewDataDirPlan::Unavailable);
        assert_eq!(
            seen.into_inner(),
            vec![default.clone(), fallback.clone()],
            "顺序必须是先默认、后回退：反过来会把正常机器也切走"
        );
    }

    #[test]
    fn both_unwritable_is_reported_and_never_guessed() {
        let default = dir("D:/LocalAppData/app.sora.desktop");
        let fallback = dir("D:/data/webview");
        let plan = webview_data_dir_plan(None, Some(&default), &fallback, |_| false);
        assert_eq!(plan, WebviewDataDirPlan::Unavailable);
        // 负对照：Unavailable 绝不能变成 UseFallback —— 那等于把 WebView2
        // 指向一个同样写不进去的地方，失败只会更难查。
        assert_ne!(plan, WebviewDataDirPlan::UseFallback(fallback.clone()));
    }

    #[test]
    fn an_explicit_environment_value_is_respected() {
        let default = dir("D:/LocalAppData/app.sora.desktop");
        let fallback = dir("D:/data/webview");
        // 用户/部署方显式指名了目录：即使默认位置不可写，也不许覆盖。
        let plan = webview_data_dir_plan(Some("E:/chosen/EBWebView"), Some(&default), &fallback, |_| false);
        assert_eq!(plan, WebviewDataDirPlan::RespectExisting);
        // 空白值等于没设。
        let plan = webview_data_dir_plan(Some("   "), Some(&default), &fallback, |_| true);
        assert_eq!(plan, WebviewDataDirPlan::KeepDefault);
    }

    #[test]
    fn an_unknown_default_location_is_not_guessed_at() {
        let fallback = dir("D:/data/webview");
        // 解析不出默认位置时，「不可写」是无法判断的：不猜（不切），
        // 因为切走的代价是用户丢档案，而收益只是「可能」修好。
        let plan = webview_data_dir_plan(None, None, &fallback, |_| true);
        assert_eq!(plan, WebviewDataDirPlan::UnknownDefault);
    }

    #[test]
    fn a_writable_default_short_circuits_the_fallback_probe() {
        let default = dir("D:/LocalAppData/app.sora.desktop");
        let fallback = dir("D:/data/webview");
        let calls: RefCell<usize> = RefCell::new(0);
        let _ = webview_data_dir_plan(None, Some(&default), &fallback, |_| {
            *calls.borrow_mut() += 1;
            true
        });
        assert_eq!(*calls.borrow(), 1, "默认位置可写时不该再去问回退目录");
    }

    #[test]
    fn the_identifier_matches_tauri_conf() {
        // 默认档案目录 = <LocalAppData>\<identifier>，identifier 抄错就会算到
        // 一个不存在的目录上（那里「不可写」→ 正常机器也会被切走）。
        let conf = include_str!("../tauri.conf.json");
        let needle = format!("\"identifier\": \"{}\"", APP_IDENTIFIER);
        assert!(
            conf.contains(&needle),
            "tauri.conf.json 的 identifier 与 APP_IDENTIFIER 不一致：{needle}"
        );
    }

    #[test]
    fn the_env_var_name_is_the_one_webview2_reads() {
        assert_eq!(WEBVIEW2_USER_DATA_FOLDER_ENV, "WEBVIEW2_USER_DATA_FOLDER");
    }
}

#[cfg(test)]
mod webview_data_dir_wiring_tests {
    // 变异证明出来的缺口（2026-10-19 复核）：把 run() 里那一行调用删掉，cargo test 52 项
    // 全绿、仓库门禁也绿 —— 因为单测只测纯函数，接线本身没人看。真启动判据能抓住它，
    // 但它今天不在任何自动门禁里。这条源码断言是那个缺口的最低成本补法：
    // 它不证明运行时会切换（那只有真启动能证），但它证明接线没被人悄悄摘掉。
    #[test]
    fn run_actually_calls_the_webview_data_dir_override() {
        let src = include_str!("../src/lib.rs");
        let run_at = src.find("pub fn run() {").expect("run() must exist");
        // 只看 run() 到 Builder 之间：接线必须在窗口被创建之前。
        let builder_at = src[run_at..]
            .find("tauri::Builder::default()")
            .expect("Builder must follow run()");
        let between = &src[run_at..run_at + builder_at];
        assert!(
            between.contains("apply_webview_data_dir_override(&root)"),
            "run() must call apply_webview_data_dir_override BEFORE tauri::Builder -- a webview built without it is the very failure this slice fixes"
        );
    }
}

#[cfg(test)]
mod working_directory_tests {
    // 真机读数（2026-07-21）：Windows 的输入法组件把 debug.log 与一个字面量
    // %SystemDrive% 目录写进了**安装目录**——因为工作目录就是安装目录。单测证明不了
    // 运行时（那要真启动 + 真窗口），但能证明**接线没被悄悄摘掉**。
    #[test]
    fn run_moves_the_working_directory_to_the_data_root() {
        let src = include_str!("../src/lib.rs");
        let run_at = src.find("pub fn run() {").expect("run() must exist");
        // 接线必须在窗口被创建之前：它要早于 tauri::Builder。
        let builder_at = src[run_at..]
            .find("tauri::Builder::default()")
            .expect("Builder must follow run()");
        let between = &src[run_at..run_at + builder_at];
        assert!(
            between.contains("set_working_directory_to_data_root(&root)"),
            "run() must move the working directory to the data root BEFORE tauri::Builder -- otherwise the install directory collects what the IME writes"
        );
    }

    #[test]
    fn the_helper_creates_the_root_and_sets_the_working_directory() {
        let src = include_str!("../src/lib.rs");
        let at = src
            .find("fn set_working_directory_to_data_root")
            .expect("the helper must exist");
        let helper = &src[at..(at + 700).min(src.len())];
        assert!(
            helper.contains("create_dir_all"),
            "the helper must create the data root first: set_current_dir fails on a missing directory"
        );
        assert!(
            helper.contains("set_current_dir"),
            "the helper must actually move the working directory"
        );
    }
}

#[cfg(test)]
mod float_skip_taskbar_tests {
    // 真机读数（2026-07-20，Windows 11 真机 + 打包后的 exe）说：配置里写了
    // skipTaskbar: true，平台给浮窗的扩展样式却是 WS_EX_APPWINDOW（占任务栏位置）
    // 而不是 WS_EX_TOOLWINDOW（不进任务栏）——桌面伴侣会在任务栏上留一个按钮。
    //
    // 单测证明不了运行时（那要真启动 + 真窗口），但能证明**接线没被悄悄摘掉**，
    // 并且提醒后来的人：这里必须**读回核对**，不能只设不验。
    #[test]
    fn the_setup_asks_the_float_to_leave_the_taskbar() {
        let src = include_str!("../src/lib.rs");
        let setup_at = src.find(".setup(|app| {").expect("setup hook must exist");
        let after = &src[setup_at..(setup_at + 1500).min(src.len())];
        assert!(
            after.contains("apply_float_skip_taskbar"),
            "the setup hook must ask the float to leave the taskbar"
        );
    }

    #[test]
    fn the_helper_sets_it_and_reads_the_extended_style_back() {
        let src = include_str!("../src/lib.rs");
        // 两条路径都要在：启动时用 Tauri 的 setter（让它的内部状态与平台一致），
        // 而真正动样式位的那个 helper 只读改那两位并读回核对。
        let startup_at = src
            .find("fn apply_float_skip_taskbar")
            .expect("the startup helper must exist");
        let startup = &src[startup_at..(startup_at + 900).min(src.len())];
        assert!(
            startup.contains("set_skip_taskbar(true)"),
            "the startup path must ask Tauri as well, so its own state matches"
        );
        let raw_at = src
            .find("fn force_float_taskbar_bits")
            .expect("the raw helper must exist");
        let raw = &src[raw_at..(raw_at + 1200).min(src.len())];
        for needle in [
            "GetWindowLongW",
            "SetWindowLongW",
            "GWL_EXSTYLE",
            "WS_EX_TOOLWINDOW",
            "WS_EX_APPWINDOW",
        ] {
            assert!(raw.contains(needle), "the raw helper must use {needle}");
        }
    }
}
