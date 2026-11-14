// 原生桌面动作的 Windows 实现（G1）。
//
// 四个动作的边界与 Core 侧 ports/desktop.py 的声明一致：种类是封闭集合，参数带上限。
// Core 已经校验过一次，这里再校验一次，因为执行器是真正动键鼠的那一端。
//
// 用到的系统能力：
//
// * 外部窗口枚举与聚焦：EnumWindows + GetWindowTextW + SetForegroundWindow，
//   最小化时先 ShowWindow(SW_RESTORE)。
// * 按键注入：SendInput 的键盘事件。
// * 文字输入：SendInput 的 KEYEVENTF_UNICODE，逐字符发送，不受输入法状态影响。
// * 屏幕抓取：GetDC(NULL) 取整个虚拟桌面，BitBlt 到内存位图，按 PNG 编码。
//
// 阻塞行为：四个动作都是同步的系统调用，调用方（通道任务）在独立线程上执行它们，
// 不占用界面线程。

use base64::Engine;
use serde_json::{json, Value};
use windows_sys::Win32::Foundation::HWND;
use windows_sys::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC, GetDIBits,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, CAPTUREBLT, DIB_RGB_COLORS,
    SRCCOPY,
};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE,
    VIRTUAL_KEY,
};

use crate::desktop_executor::{ActionReply, ActionRequest};

/// 与 Core 侧一致的上限。参数越界以具名理由拒绝，不做截断。
const MAX_WINDOW_TITLE_CHARS: usize = 200;
const MAX_KEYS: usize = 8;
const MAX_KEY_CHARS: usize = 32;
const MAX_TYPE_CHARS: usize = 2000;

pub fn execute(request: &ActionRequest) -> ActionReply {
    // action_id 回显在结果里：审计面按它对账「这一次是哪一个请求」，
    // 与 Core 侧的幂等表用同一个键。
    let action_id = request.action_id.clone();
    let mut reply = dispatch(request);
    if let Value::Object(map) = &mut reply.data {
        map.insert("action_id".to_string(), Value::String(action_id));
    } else if reply.ok {
        reply.data = json!({ "action_id": action_id });
    }
    reply
}

fn dispatch(request: &ActionRequest) -> ActionReply {
    match request.kind.as_str() {
        "focus_window" => match window_title(&request.payload) {
            Err(detail) => ActionReply::failed(&request.request_id, &detail),
            Ok(title) => match focus_window(&title) {
                Ok(value) => ActionReply {
                    request_id: request.request_id.clone(),
                    ok: true,
                    detail: "applied".to_string(),
                    data: value,
                },
                Err(detail) => ActionReply::failed(&request.request_id, &detail),
            },
        },
        "press_keys" => match key_sequence(&request.payload) {
            Err(detail) => ActionReply::failed(&request.request_id, &detail),
            Ok(keys) => match press_keys(&keys) {
                Ok(count) => ActionReply {
                    request_id: request.request_id.clone(),
                    ok: true,
                    detail: "applied".to_string(),
                    data: json!({ "keys": count }),
                },
                Err(detail) => ActionReply::failed(&request.request_id, &detail),
            },
        },
        "type_text" => match type_text_payload(&request.payload) {
            Err(detail) => ActionReply::failed(&request.request_id, &detail),
            Ok(text) => match type_text(&text) {
                Ok(count) => ActionReply {
                    request_id: request.request_id.clone(),
                    ok: true,
                    detail: "applied".to_string(),
                    data: json!({ "chars": count }),
                },
                Err(detail) => ActionReply::failed(&request.request_id, &detail),
            },
        },
        "screenshot" => match capture_screen() {
            Err(detail) => ActionReply::failed(&request.request_id, &detail),
            Ok((png, width, height)) => ActionReply {
                request_id: request.request_id.clone(),
                ok: true,
                detail: "applied".to_string(),
                data: json!({
                    "media_type": "image/png",
                    "width": width,
                    "height": height,
                    "image_base64": base64::engine::general_purpose::STANDARD.encode(png),
                }),
            },
        },
        other => ActionReply::failed(&request.request_id, &format!("unknown_kind:{other}")),
    }
}

fn window_title(payload: &Value) -> Result<String, String> {
    let title = payload
        .get("title")
        .and_then(Value::as_str)
        .unwrap_or("")
        .trim()
        .to_string();
    if title.is_empty() {
        return Err("missing_window_title".to_string());
    }
    if title.chars().count() > MAX_WINDOW_TITLE_CHARS {
        return Err("window_title_too_long".to_string());
    }
    Ok(title)
}

fn key_sequence(payload: &Value) -> Result<Vec<String>, String> {
    let raw = payload
        .get("keys")
        .and_then(Value::as_array)
        .ok_or_else(|| "missing_keys".to_string())?;
    if raw.is_empty() {
        return Err("missing_keys".to_string());
    }
    if raw.len() > MAX_KEYS {
        return Err("too_many_keys".to_string());
    }
    let mut keys = Vec::with_capacity(raw.len());
    for item in raw {
        let name = item.as_str().unwrap_or("").trim().to_string();
        if name.is_empty() {
            return Err("empty_key".to_string());
        }
        if name.chars().count() > MAX_KEY_CHARS {
            return Err("key_name_too_long".to_string());
        }
        keys.push(name);
    }
    Ok(keys)
}

fn type_text_payload(payload: &Value) -> Result<String, String> {
    let text = payload
        .get("text")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_string();
    if text.is_empty() {
        return Err("missing_text".to_string());
    }
    if text.chars().count() > MAX_TYPE_CHARS {
        return Err("text_too_long".to_string());
    }
    Ok(text)
}

/// 键名表：封闭集合。模型给的名字落不进这张表就拒绝，执行器不猜。
fn virtual_key(name: &str) -> Option<VIRTUAL_KEY> {
    const NAMED: &[(&str, VIRTUAL_KEY)] = &[
        ("enter", 0x0D),
        ("tab", 0x09),
        ("space", 0x20),
        ("escape", 0x1B),
        ("esc", 0x1B),
        ("backspace", 0x08),
        ("delete", 0x2E),
        ("insert", 0x2D),
        ("home", 0x24),
        ("end", 0x23),
        ("pageup", 0x21),
        ("pagedown", 0x22),
        ("left", 0x25),
        ("up", 0x26),
        ("right", 0x27),
        ("down", 0x28),
        ("ctrl", 0x11),
        ("alt", 0x12),
        ("shift", 0x10),
        ("win", 0x5B),
        ("f1", 0x70),
        ("f2", 0x71),
        ("f3", 0x72),
        ("f4", 0x73),
        ("f5", 0x74),
        ("f6", 0x75),
        ("f7", 0x76),
        ("f8", 0x77),
        ("f9", 0x78),
        ("f10", 0x79),
        ("f11", 0x7A),
        ("f12", 0x7B),
    ];
    let lowered = name.to_lowercase();
    if let Some((_, code)) = NAMED.iter().find(|(key, _)| *key == lowered) {
        return Some(*code);
    }
    // 单字符：字母与数字直接映到虚拟键码。
    let mut chars = name.chars();
    let first = chars.next()?;
    if chars.next().is_some() {
        return None;
    }
    let upper = first.to_ascii_uppercase();
    if upper.is_ascii_alphanumeric() {
        return Some(upper as VIRTUAL_KEY);
    }
    None
}

fn focus_window(title: &str) -> Result<Value, String> {
    let target = find_window(title)?;
    unsafe {
        if windows_sys::Win32::UI::WindowsAndMessaging::IsIconic(target) != 0 {
            windows_sys::Win32::UI::WindowsAndMessaging::ShowWindow(
                target,
                windows_sys::Win32::UI::WindowsAndMessaging::SW_RESTORE,
            );
        }
        let raised = windows_sys::Win32::UI::WindowsAndMessaging::SetForegroundWindow(target);
        if raised == 0 {
            // 前台权限给不到时系统会拒绝；这是真实结果，不伪装成成功。
            return Err("focus_refused_by_foreground_lock".to_string());
        }
    }
    Ok(json!({ "title": title }))
}

fn find_window(title: &str) -> Result<HWND, String> {
    struct Search<'a> {
        needle: &'a str,
        found: Option<HWND>,
    }

    unsafe extern "system" fn callback(hwnd: HWND, lparam: isize) -> i32 {
        let search = &mut *(lparam as *mut Search<'_>);
        if windows_sys::Win32::UI::WindowsAndMessaging::IsWindowVisible(hwnd) == 0 {
            return 1;
        }
        let mut buffer = [0u16; 512];
        let length = windows_sys::Win32::UI::WindowsAndMessaging::GetWindowTextW(
            hwnd,
            buffer.as_mut_ptr(),
            buffer.len() as i32,
        );
        if length <= 0 {
            return 1;
        }
        let text = String::from_utf16_lossy(&buffer[..length as usize]);
        if text.to_lowercase().contains(&search.needle.to_lowercase()) {
            search.found = Some(hwnd);
            return 0;
        }
        1
    }

    let mut search = Search {
        needle: title,
        found: None,
    };
    unsafe {
        windows_sys::Win32::UI::WindowsAndMessaging::EnumWindows(
            Some(callback),
            &mut search as *mut Search<'_> as isize,
        );
    }
    search.found.ok_or_else(|| "window_not_found".to_string())
}

fn press_keys(keys: &[String]) -> Result<usize, String> {
    let mut codes = Vec::with_capacity(keys.len());
    for name in keys {
        match virtual_key(name) {
            Some(code) => codes.push(code),
            None => return Err(format!("unknown_key:{name}")),
        }
    }
    let mut inputs: Vec<INPUT> = Vec::with_capacity(codes.len() * 2);
    for code in &codes {
        inputs.push(key_input(*code, false));
    }
    for code in codes.iter().rev() {
        inputs.push(key_input(*code, true));
    }
    let sent = unsafe { SendInput(inputs.len() as u32, inputs.as_ptr(), size_of::<INPUT>() as i32) };
    if sent != inputs.len() as u32 {
        return Err("send_input_rejected".to_string());
    }
    Ok(codes.len())
}

fn key_input(code: VIRTUAL_KEY, up: bool) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: code,
                wScan: 0,
                dwFlags: if up { KEYEVENTF_KEYUP } else { 0 },
                time: 0,
                dwExtraInfo: 0,
            },
        },
    }
}

fn type_text(text: &str) -> Result<usize, String> {
    let units: Vec<u16> = text.encode_utf16().collect();
    let mut inputs: Vec<INPUT> = Vec::with_capacity(units.len() * 2);
    for unit in &units {
        inputs.push(unicode_input(*unit, false));
        inputs.push(unicode_input(*unit, true));
    }
    let sent = unsafe { SendInput(inputs.len() as u32, inputs.as_ptr(), size_of::<INPUT>() as i32) };
    if sent != inputs.len() as u32 {
        return Err("send_input_rejected".to_string());
    }
    Ok(text.chars().count())
}

fn unicode_input(unit: u16, up: bool) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT {
                wVk: 0,
                wScan: unit,
                dwFlags: KEYEVENTF_UNICODE | if up { KEYEVENTF_KEYUP } else { 0 },
                time: 0,
                dwExtraInfo: 0,
            },
        },
    }
}

/// 抓整个虚拟桌面并按 PNG 编码。
fn capture_screen() -> Result<(Vec<u8>, u32, u32), String> {
    unsafe {
        let screen = GetDC(std::ptr::null_mut());
        if screen.is_null() {
            return Err("screen_dc_unavailable".to_string());
        }
        let width = windows_sys::Win32::UI::WindowsAndMessaging::GetSystemMetrics(
            windows_sys::Win32::UI::WindowsAndMessaging::SM_CXVIRTUALSCREEN,
        );
        let height = windows_sys::Win32::UI::WindowsAndMessaging::GetSystemMetrics(
            windows_sys::Win32::UI::WindowsAndMessaging::SM_CYVIRTUALSCREEN,
        );
        if width <= 0 || height <= 0 {
            ReleaseDC(std::ptr::null_mut(), screen);
            return Err("screen_size_unavailable".to_string());
        }
        let memory = CreateCompatibleDC(screen);
        let bitmap = CreateCompatibleBitmap(screen, width, height);
        if memory.is_null() || bitmap.is_null() {
            ReleaseDC(std::ptr::null_mut(), screen);
            return Err("capture_surface_unavailable".to_string());
        }
        let previous = SelectObject(memory, bitmap);
        let copied = BitBlt(memory, 0, 0, width, height, screen, 0, 0, SRCCOPY | CAPTUREBLT);
        if copied == 0 {
            SelectObject(memory, previous);
            DeleteObject(bitmap);
            DeleteDC(memory);
            ReleaseDC(std::ptr::null_mut(), screen);
            return Err("bitblt_failed".to_string());
        }
        let pixels = read_pixels(memory, bitmap, width, height);
        SelectObject(memory, previous);
        DeleteObject(bitmap);
        DeleteDC(memory);
        ReleaseDC(std::ptr::null_mut(), screen);
        let pixels = pixels?;
        let png = encode_png(&pixels, width as u32, height as u32)?;
        Ok((png, width as u32, height as u32))
    }
}

unsafe fn read_pixels(
    memory: windows_sys::Win32::Graphics::Gdi::HDC,
    bitmap: windows_sys::Win32::Graphics::Gdi::HBITMAP,
    width: i32,
    height: i32,
) -> Result<Vec<u8>, String> {
    let mut info: BITMAPINFO = std::mem::zeroed();
    info.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
    info.bmiHeader.biWidth = width;
    // 负高度表示自上而下的行序：PNG 需要这个方向，省掉一次整体翻转。
    info.bmiHeader.biHeight = -height;
    info.bmiHeader.biPlanes = 1;
    info.bmiHeader.biBitCount = 32;
    info.bmiHeader.biCompression = BI_RGB as u32;
    let mut buffer = vec![0u8; (width as usize) * (height as usize) * 4];
    let lines = GetDIBits(
        memory,
        bitmap,
        0,
        height as u32,
        buffer.as_mut_ptr() as *mut _,
        &mut info,
        DIB_RGB_COLORS,
    );
    if lines == 0 {
        return Err("getdibits_failed".to_string());
    }
    Ok(buffer)
}

/// BGRA → RGBA，然后按 PNG 编码。
fn encode_png(bgra: &[u8], width: u32, height: u32) -> Result<Vec<u8>, String> {
    let mut rgba = Vec::with_capacity(bgra.len());
    for chunk in bgra.chunks_exact(4) {
        rgba.push(chunk[2]);
        rgba.push(chunk[1]);
        rgba.push(chunk[0]);
        rgba.push(255);
    }
    let buffer = image::RgbaImage::from_raw(width, height, rgba)
        .ok_or_else(|| "image_buffer_mismatch".to_string())?;
    let mut png = Vec::new();
    image::DynamicImage::ImageRgba8(buffer)
        .write_to(&mut std::io::Cursor::new(&mut png), image::ImageFormat::Png)
        .map_err(|error| format!("png_encode_failed:{error}"))?;
    Ok(png)
}
