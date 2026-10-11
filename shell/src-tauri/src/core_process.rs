use std::collections::BTreeMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

use serde::{Deserialize, Serialize};

/// The only env vars the shell will ever inject into the Core process. Users
/// edit them in the app's settings page; they are persisted to a local JSON
/// file under the data root and passed to the child at spawn time. Keys stay
/// out of SQLite, IPC payloads and logs — same trust level as the user setting
/// the variable themselves.
pub const PROVIDER_ENV_ALLOWLIST: [&str; 36] = [
    "SORA_MODEL_PROFILE",
    "SORA_OPENAI_BASE_URL",
    "SORA_OPENAI_MODEL",
    "SORA_OPENAI_API_KEY",
    // Thinking providers bill their chain of thought inside completion_tokens and
    // do not bound it with max_tokens; this opt-in switches it off for controlled
    // calls. Allowlisted so a hand-edited config file survives settings-page saves.
    "SORA_OPENAI_DISABLE_THINKING",
    "SORA_VOICE_PROFILE",
    "SORA_MIMO_API_KEY",
    "SORA_MIMO_BASE_URL",
    "SORA_MIMO_TTS_MODEL",
    "SORA_MIMO_TTS_VOICE",
    "SORA_MIMO_TTS_FORMAT",
    "SORA_EMBEDDING_BASE_URL",
    "SORA_EMBEDDING_MODEL",
    "SORA_EMBEDDING_API_KEY",
    // Eval-script-only today (rerank model for the provider retrieval eval);
    // allowlisted so a hand-edited config file survives settings-page saves.
    "SORA_RERANK_MODEL",
    // System One decision model (spec: system-one-classifier-20261011).
    // Strictly optional; unset/disabled keeps the zero-provider default.
    "SORA_DECISION_PROFILE",
    "SORA_CLEF_ACCOUNT_ID",
    "SORA_CLEF_MODEL",
    "SORA_CLEF_API_TOKEN",
    // Omni voice model, stage 1 chat-audio (spec: omni-voice-plan-20261011).
    // Unconfigured -> profile unavailable, no connection ever attempted.
    "SORA_OMNI_BASE_URL",
    "SORA_OMNI_MODEL",
    "SORA_OMNI_API_KEY",
    "SORA_OMNI_VOICE",
    "SORA_OMNI_FORMAT",
    // Omni realtime session (stage 2). Without these in the allowlist a
    // hand-edited config worked only when Core was launched directly — the
    // shell silently dropped the keys at spawn, which is the worst failure
    // shape: same file, different behavior per launch path (D3).
    "SORA_OMNI_REALTIME_BASE_URL",
    "SORA_OMNI_REALTIME_MODEL",
    "SORA_OMNI_REALTIME_API_KEY",
    "SORA_OMNI_REALTIME_VOICE",
    "SORA_OMNI_REALTIME_INSTRUCTIONS",
    // Push-to-talk ASR (OpenAI-compatible /audio/transcriptions).
    "SORA_ASR_BASE_URL",
    "SORA_ASR_MODEL",
    "SORA_ASR_API_KEY",
    "SORA_ASR_LANGUAGE",
    // Chat-scope budget ceilings (F1); the Python resolver reads env >
    // this file, so the file arm only exists if the shell re-injects it.
    "SORA_CHAT_BUDGET_REQUESTS",
    "SORA_CHAT_BUDGET_INPUT_TOKENS",
    "SORA_CHAT_BUDGET_OUTPUT_TOKENS",
];

pub fn provider_config_path(data_root: &Path) -> PathBuf {
    data_root.join("config").join("provider-env.json")
}

/// Names that must never touch the config file as plaintext; the same
/// KEY/TOKEN/SECRET/PASSWORD pattern drives report redaction on the Core side.
pub fn is_provider_secret_name(name: &str) -> bool {
    let upper = name.to_ascii_uppercase();
    ["KEY", "TOKEN", "SECRET", "PASSWORD"]
        .iter()
        .any(|marker| upper.contains(marker))
}

/// Secret values are stored as `{"dpapi": "<base64 blob>"}` — raw
/// CryptProtectData with current-user scope, interoperable with the vault's
/// Python helpers (the description string is a label, not entropy).
#[cfg(windows)]
fn dpapi_protect(plain: &str) -> Result<String, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptProtectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    fn wide(text: &str) -> Vec<u16> {
        text.encode_utf16().chain(std::iter::once(0)).collect()
    }

    let data = plain.as_bytes();
    let mut input = data.to_vec();
    let in_blob = CRYPT_INTEGER_BLOB {
        cbData: data.len() as u32,
        pbData: input.as_mut_ptr(),
    };
    let mut out_blob = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let description = wide("sora-provider-env");
    let ok = unsafe {
        CryptProtectData(
            &in_blob,
            description.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 {
        return Err("CryptProtectData failed".to_string());
    }
    let bytes = unsafe { std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize) }.to_vec();
    unsafe { LocalFree(out_blob.pbData as _) };
    use base64::Engine as _;
    Ok(base64::engine::general_purpose::STANDARD.encode(bytes))
}

#[cfg(windows)]
fn dpapi_unprotect(encoded: &str) -> Option<String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    use base64::Engine as _;
    let blob = base64::engine::general_purpose::STANDARD.decode(encoded).ok()?;
    let mut input = blob;
    let in_blob = CRYPT_INTEGER_BLOB {
        cbData: input.len() as u32,
        pbData: input.as_mut_ptr(),
    };
    let mut out_blob = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptUnprotectData(
            &in_blob,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 {
        return None;
    }
    let bytes = unsafe { std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize) }.to_vec();
    unsafe { LocalFree(out_blob.pbData as _) };
    String::from_utf8(bytes).ok()
}

#[cfg(not(windows))]
fn dpapi_unprotect(_encoded: &str) -> Option<String> {
    None // encrypted on Windows; fail closed elsewhere
}

/// Keep only allowlisted keys; resolve values (plain strings pass through,
/// `{"dpapi": ...}` blobs decrypt with current-user DPAPI and unreadable blobs
/// are dropped). A hand-edited file cannot smuggle arbitrary env into Core.
pub fn sanitize_provider_env(raw: &serde_json::Map<String, serde_json::Value>) -> BTreeMap<String, String> {
    PROVIDER_ENV_ALLOWLIST
        .iter()
        .filter_map(|key| {
            let resolved = match raw.get(*key) {
                Some(serde_json::Value::String(text)) => {
                    let trimmed = text.trim();
                    (!trimmed.is_empty()).then(|| trimmed.to_string())
                }
                Some(serde_json::Value::Object(entry)) => {
                    dpapi_unprotect(entry.get("dpapi")?.as_str()?)
                }
                _ => None,
            }?;
            Some(((*key).to_string(), resolved))
        })
        .collect()
}

pub fn read_provider_env(path: &Path) -> BTreeMap<String, String> {
    let Ok(text) = std::fs::read_to_string(path) else {
        return BTreeMap::new();
    };
    let Ok(parsed) = serde_json::from_str::<serde_json::Value>(&text) else {
        return BTreeMap::new();
    };
    match parsed.as_object() {
        Some(map) => sanitize_provider_env(map),
        None => BTreeMap::new(),
    }
}

pub fn write_provider_env(path: &Path, values: &BTreeMap<String, String>) -> Result<(), String> {
    // Secret names are DPAPI-encrypted before they touch the disk; a failed
    // encryption fails the whole save rather than silently writing plaintext.
    let mut raw = serde_json::Map::new();
    for (key, value) in values {
        if !PROVIDER_ENV_ALLOWLIST.contains(&key.as_str()) {
            continue; // unchanged: non-allowlisted names are silently dropped
        }
        let trimmed = value.trim();
        if trimmed.is_empty() {
            continue;
        }
        if is_provider_secret_name(key) {
            let encrypted = dpapi_protect(trimmed)?;
            raw.insert(key.clone(), serde_json::json!({ "dpapi": encrypted }));
        } else {
            raw.insert(key.clone(), serde_json::Value::String(trimmed.to_string()));
        }
    }
    let sanitized = sanitize_provider_env(&raw);
    if sanitized.len() != raw.len() {
        return Err("provider config round-trip lost values; refusing to write".to_string());
    }
    // Write the ENCRYPTED form (`raw`); `sanitized` only proved that every
    // value decrypts cleanly with the current user before we persist it.
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| format!("create config dir failed: {e}"))?;
    }
    let text = serde_json::to_string_pretty(&raw).map_err(|e| e.to_string())?;
    std::fs::write(path, text).map_err(|e| format!("write provider config failed: {e}"))
}

/// Merge a settings-form payload into the on-disk config (model-face-routing
/// D2). The form only knows a subset of the keys; a wholesale replacement
/// silently dropped every hand-edited or allowlisted-but-not-shown entry on
/// each save. Semantics: payload keys overwrite, empty string deletes the
/// key, unmentioned keys survive untouched.
pub fn merge_provider_config(
    existing: &BTreeMap<String, String>,
    payload: &BTreeMap<String, String>,
) -> BTreeMap<String, String> {
    let mut merged = existing.clone();
    for (key, value) in payload {
        if value.trim().is_empty() {
            merged.remove(key);
        } else {
            merged.insert(key.clone(), value.clone());
        }
    }
    merged
}

/// Windows keeps the user's *current* env in the registry; a long-lived shell
/// inherits a snapshot from its own launch, so variables set afterwards are
/// invisible to `std::env` (reported as "第一次启动读不到环境变量"). Read the
/// allowlisted keys straight from HKCU/HKLM so a freshly saved system variable
/// reaches Core on the next spawn without restarting the whole shell.
#[cfg(windows)]
pub fn registry_provider_env() -> BTreeMap<String, String> {
    use winreg::enums::{HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, RegType};
    use winreg::RegKey;

    let roots = [
        RegKey::predef(HKEY_CURRENT_USER).open_subkey("Environment"),
        RegKey::predef(HKEY_LOCAL_MACHINE)
            .open_subkey("SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment"),
    ];
    let mut out = BTreeMap::new();
    for key in PROVIDER_ENV_ALLOWLIST {
        for root in roots.iter().flatten() {
            let value = root.get_raw_value(key).ok().and_then(|raw| match raw.vtype {
                RegType::REG_SZ | RegType::REG_EXPAND_SZ => {
                    String::from_utf8(raw.bytes).ok().map(|s| {
                        s.trim_end_matches('\0').trim().to_string()
                    })
                }
                _ => None,
            });
            // HKCU shadows HKLM; first non-empty hit wins.
            if let Some(v) = value.filter(|v| !v.is_empty()) {
                out.insert(key.to_string(), v);
                break;
            }
        }
    }
    out
}

#[cfg(not(windows))]
pub fn registry_provider_env() -> BTreeMap<String, String> {
    BTreeMap::new()
}

/// Priority for injected vars: config file (UI) > env the shell itself
/// inherited (explicit dev exports live there) > fresh registry values.
/// Keys removed here fall through to the inherited process env automatically.
pub fn merged_provider_env(
    file: BTreeMap<String, String>,
    registry: BTreeMap<String, String>,
    process_has: impl Fn(&str) -> bool,
) -> BTreeMap<String, String> {
    let mut out = registry;
    for key in PROVIDER_ENV_ALLOWLIST {
        if process_has(key) {
            out.remove(key);
        }
    }
    for (key, value) in file {
        out.insert(key, value);
    }
    out
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CorePhase {
    Idle,
    Starting,
    Ready,
    Failed,
    Stopped,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CoreReadyInfo {
    pub version: String,
    pub protocol_v: u32,
    pub token: String,
    pub host: String,
    pub port: u16,
    pub data_dir: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CoreStatus {
    pub phase: CorePhase,
    pub ready: Option<CoreReadyInfo>,
    pub error: Option<String>,
    pub restarts: u32,
}

pub struct CoreSupervisor {
    child: Option<Child>,
    status: CoreStatus,
    max_restarts: u32,
    data_root: PathBuf,
    core_dir: PathBuf,
}

/// Parse `SORA_CORE_READY version=0.1.0 protocol_v=1 token=abc data_dir=C:\... migrations=0001_initial`
pub fn parse_ready_line(line: &str) -> Option<CoreReadyInfo> {
    let line = line.trim();
    if !line.starts_with("SORA_CORE_READY") {
        return None;
    }
    let mut version = String::new();
    let mut protocol_v = 0u32;
    let mut token = String::new();
    let mut data_dir = String::new();
    let mut host = "127.0.0.1".to_string();
    let mut port = 0u16;
    let rest = line.strip_prefix("SORA_CORE_READY")?.trim();
    let mut i = 0;
    let bytes = rest.as_bytes();
    while i < bytes.len() {
        while i < bytes.len() && bytes[i] == b' ' {
            i += 1;
        }
        let key_start = i;
        while i < bytes.len() && bytes[i] != b'=' {
            i += 1;
        }
        if i >= bytes.len() {
            break;
        }
        let key = &rest[key_start..i];
        i += 1; // skip '='
        let val_start = i;
        if key == "data_dir" {
            if let Some(pos) = rest[i..].find(" migrations=") {
                data_dir = rest[i..i + pos].to_string();
                i += pos;
            } else {
                data_dir = rest[i..].to_string();
                i = bytes.len();
            }
        } else {
            while i < bytes.len() && bytes[i] != b' ' {
                i += 1;
            }
            let val = &rest[val_start..i];
            match key {
                "version" => version = val.to_string(),
                "protocol_v" => protocol_v = val.parse().unwrap_or(0),
                "token" => token = val.to_string(),
                "host" => host = val.to_string(),
                "port" => port = val.parse().unwrap_or(0),
                _ => {}
            }
        }
    }
    if token.is_empty() || version.is_empty() || port == 0 {
        return None;
    }
    Some(CoreReadyInfo {
        version,
        protocol_v,
        token,
        host,
        port,
        data_dir,
    })
}

impl CoreSupervisor {
    pub fn new(data_root: PathBuf, core_dir: PathBuf) -> Self {
        Self {
            child: None,
            status: CoreStatus {
                phase: CorePhase::Idle,
                ready: None,
                error: None,
                restarts: 0,
            },
            max_restarts: 3,
            data_root,
            core_dir,
        }
    }

    pub fn status(&self) -> CoreStatus {
        self.status.clone()
    }

    pub fn start(&mut self) -> Result<(), String> {
        if self.child.is_some() {
            return Ok(());
        }
        self.status.phase = CorePhase::Starting;
        self.status.error = None;
        self.status.ready = None;

        let data_dir = self.data_root.join("data");
        let cache_dir = self.data_root.join("cache");
        let logs_dir = self.data_root.join("logs");
        std::fs::create_dir_all(&data_dir).map_err(|e| e.to_string())?;
        std::fs::create_dir_all(&cache_dir).map_err(|e| e.to_string())?;
        std::fs::create_dir_all(&logs_dir).map_err(|e| e.to_string())?;

        let (program, args) = self.build_command(&data_dir, &cache_dir, &logs_dir)?;
        let mut cmd = Command::new(program);
        cmd.args(args)
            .current_dir(&self.core_dir)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        // Avoid flashing a console window for the Python child when possible.
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        // Provider config saved from the settings page rides in as ordinary
        // env vars; re-read on every start so "save + restart" applies it.
        // Registry values fill the gap for vars set after the shell launched.
        let file_env = read_provider_env(&provider_config_path(&self.data_root));
        cmd.envs(merged_provider_env(file_env, registry_provider_env(), |key| {
            std::env::var_os(key).is_some()
        }));

        let mut child = cmd.spawn().map_err(|e| format!("spawn core failed: {e}"))?;
        let stdout = child.stdout.take().ok_or("core stdout missing")?;
        let stderr = child.stderr.take().ok_or("core stderr missing")?;

        let (tx, rx) = mpsc::channel::<String>();
        thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        thread::spawn(move || {
            let reader = BufReader::new(stderr);
            for line in reader.lines().map_while(Result::ok) {
                eprintln!("[core] {line}");
            }
        });

        // Wait for READY with timeout.
        let deadline = std::time::Instant::now() + Duration::from_secs(20);
        loop {
            match rx.recv_timeout(Duration::from_millis(200)) {
                Ok(line) => {
                    if let Some(info) = parse_ready_line(&line) {
                        self.status.ready = Some(info);
                        self.status.phase = CorePhase::Ready;
                        self.child = Some(child);
                        println!("[shell] core ready");
                        return Ok(());
                    }
                }
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    if std::time::Instant::now() > deadline {
                        let _ = child.kill();
                        self.status.phase = CorePhase::Failed;
                        self.status.error = Some("timeout waiting for SORA_CORE_READY".into());
                        return Err(self.status.error.clone().unwrap());
                    }
                    // Check if process already died.
                    if let Some(code) = child.try_wait().ok().flatten() {
                        self.status.phase = CorePhase::Failed;
                        self.status.error = Some(format!("core exited early: {code}"));
                        return Err(self.status.error.clone().unwrap());
                    }
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => {
                    self.status.phase = CorePhase::Failed;
                    self.status.error = Some("core stdout closed before READY".into());
                    let _ = child.kill();
                    return Err(self.status.error.clone().unwrap());
                }
            }
        }
    }

    fn build_command(
        &self,
        data_dir: &Path,
        cache_dir: &Path,
        logs_dir: &Path,
    ) -> Result<(String, Vec<String>), String> {
        let data = data_dir.to_string_lossy().to_string();
        let cache = cache_dir.to_string_lossy().to_string();
        let logs = logs_dir.to_string_lossy().to_string();
        let cli_flags: Vec<String> = vec![
            "--data-dir".into(),
            data,
            "--cache-dir".into(),
            cache,
            "--log-dir".into(),
            logs,
            "--host".into(),
            "127.0.0.1".into(),
            "--port".into(),
            "0".into(),
        ];

        if let Ok(cmd) = std::env::var("SORA_CORE_CMD") {
            let mut parts = cmd.split_whitespace().map(|s| s.to_string()).collect::<Vec<_>>();
            if parts.is_empty() {
                return Err("SORA_CORE_CMD empty".into());
            }
            let program = parts.remove(0);
            let mut args = parts;
            args.extend(cli_flags);
            return Ok((program, args));
        }

        // Prefer PyInstaller onedir (ADR-09) when present.
        let frozen = self.core_dir.join("dist").join("sora-core").join(if cfg!(windows) {
            "sora-core.exe"
        } else {
            "sora-core"
        });
        if frozen.is_file() {
            return Ok((frozen.to_string_lossy().to_string(), cli_flags));
        }

        // Dev default: uv run --project <core_dir> python -m sora ...
        let uv = if cfg!(windows) { "uv.exe" } else { "uv" }.to_string();
        let core_dir = self.core_dir.to_string_lossy().to_string();
        let mut args: Vec<String> = vec![
            "run".into(),
            "--project".into(),
            core_dir,
            "python".into(),
            "-m".into(),
            "sora".into(),
        ];
        args.extend(cli_flags);
        Ok((uv, args))
    }

    pub fn stop(&mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        self.status.phase = CorePhase::Stopped;
    }

    pub fn maybe_restart(&mut self) -> Result<(), String> {
        // Called when child exited unexpectedly.
        if self.child.is_none() {
            return Ok(());
        }
        let dead = match self.child.as_mut() {
            Some(c) => c.try_wait().ok().flatten().is_some(),
            None => false,
        };
        if !dead {
            return Ok(());
        }
        self.child = None;
        if self.status.restarts >= self.max_restarts {
            self.status.phase = CorePhase::Failed;
            self.status.error = Some("core crashed too many times".into());
            return Err(self.status.error.clone().unwrap());
        }
        self.status.restarts += 1;
        thread::sleep(Duration::from_millis(500 * u64::from(self.status.restarts)));
        self.start()
    }
}

impl Drop for CoreSupervisor {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_ready_basic() {
        let line = r"SORA_CORE_READY version=0.1.0 protocol_v=1 token=abc123 host=127.0.0.1 port=18765 data_dir=C:\Users\x\Sora\data migrations=0001_initial,0002_assets";
        let info = parse_ready_line(line).expect("parse");
        assert_eq!(info.version, "0.1.0");
        assert_eq!(info.protocol_v, 1);
        assert_eq!(info.token, "abc123");
        assert_eq!(info.host, "127.0.0.1");
        assert_eq!(info.port, 18765);
        assert_eq!(info.data_dir, r"C:\Users\x\Sora\data");
    }

    #[test]
    fn parse_ready_rejects_other_lines() {
        assert!(parse_ready_line("INFO starting").is_none());
        assert!(parse_ready_line("SORA_CORE_READY version=0.1.0 protocol_v=1").is_none());
        assert!(parse_ready_line("SORA_CORE_READY version=0.1.0 protocol_v=1 token=x host=127.0.0.1 port=0 data_dir=/tmp").is_none());
    }

    #[test]
    fn provider_env_sanitizer_keeps_only_allowlisted_nonempty_strings() {
        let raw: serde_json::Map<String, serde_json::Value> = serde_json::from_value(
            serde_json::json!({
                "SORA_MODEL_PROFILE": "openai-compatible-default",
                "SORA_MIMO_API_KEY": "  k  ",
                "SORA_OPENAI_API_KEY": "",
                "SORA_EMBEDDING_MODEL": 42,
                "PATH": "C:\\Windows",
                "SORA_EVIL": "x"
            }),
        )
        .expect("json");
        let clean = sanitize_provider_env(&raw);
        assert_eq!(clean.get("SORA_MODEL_PROFILE").map(String::as_str), Some("openai-compatible-default"));
        assert_eq!(clean.get("SORA_MIMO_API_KEY").map(String::as_str), Some("k"));
        assert!(!clean.contains_key("SORA_OPENAI_API_KEY"));
        assert!(!clean.contains_key("SORA_EMBEDDING_MODEL"));
        assert!(!clean.contains_key("PATH"));
        assert!(!clean.contains_key("SORA_EVIL"));
    }

    #[test]
    fn provider_env_roundtrip_and_missing_file() {
        let dir = std::env::temp_dir().join(format!("sora-provider-env-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let path = dir.join("config").join("provider-env.json");

        assert!(read_provider_env(&path).is_empty());

        let mut values = BTreeMap::new();
        values.insert("SORA_OPENAI_API_KEY".to_string(), "sk-test".to_string());
        values.insert("SORA_MODEL_PROFILE".to_string(), "openai-compatible-default".to_string());
        values.insert("SORA_EVIL".to_string(), "nope".to_string());
        write_provider_env(&path, &values).expect("write");

        let loaded = read_provider_env(&path);
        assert_eq!(loaded.len(), 2);
        assert_eq!(loaded.get("SORA_OPENAI_API_KEY").map(String::as_str), Some("sk-test"));
        assert!(!loaded.contains_key("SORA_EVIL"));

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn secret_names_match_the_redaction_pattern() {
        assert!(is_provider_secret_name("SORA_OPENAI_API_KEY"));
        assert!(is_provider_secret_name("SORA_MIMO_API_KEY"));
        assert!(is_provider_secret_name("SORA_VAULT_TOKEN"));
        assert!(!is_provider_secret_name("SORA_OPENAI_BASE_URL"));
        assert!(!is_provider_secret_name("SORA_MODEL_PROFILE"));
    }

    // model-face-routing D2/D3: save is merge semantics and the allowlist
    // covers every provider the Python side can read from this file.
    #[test]
    fn merge_provider_config_keeps_unmentioned_and_deletes_on_empty() {
        let existing = BTreeMap::from([
            ("SORA_MODEL_PROFILE".to_string(), "openai-compatible-default".to_string()),
            ("SORA_OPENAI_API_KEY".to_string(), "sk-keep".to_string()),
            ("SORA_OMNI_REALTIME_API_KEY".to_string(), "sk-call".to_string()),
            ("SORA_ASR_MODEL".to_string(), "whisper-1".to_string()),
            ("SORA_CHAT_BUDGET_REQUESTS".to_string(), "150".to_string()),
        ]);
        let payload = BTreeMap::from([
            // overwrite same-name
            ("SORA_MODEL_PROFILE".to_string(), "omni-compatible".to_string()),
            // empty string = explicit delete
            ("SORA_OPENAI_API_KEY".to_string(), "  ".to_string()),
        ]);
        let merged = merge_provider_config(&existing, &payload);
        assert_eq!(merged.get("SORA_MODEL_PROFILE").map(String::as_str), Some("omni-compatible"));
        assert!(!merged.contains_key("SORA_OPENAI_API_KEY"));
        // unmentioned keys survive (the whole point of D2)
        assert_eq!(merged.get("SORA_OMNI_REALTIME_API_KEY").map(String::as_str), Some("sk-call"));
        assert_eq!(merged.get("SORA_ASR_MODEL").map(String::as_str), Some("whisper-1"));
        assert_eq!(merged.get("SORA_CHAT_BUDGET_REQUESTS").map(String::as_str), Some("150"));
    }

    #[test]
    fn allowlist_covers_realtime_asr_and_budget_keys() {
        for key in [
            "SORA_OMNI_REALTIME_API_KEY",
            "SORA_OMNI_REALTIME_BASE_URL",
            "SORA_OMNI_REALTIME_MODEL",
            "SORA_OMNI_REALTIME_VOICE",
            "SORA_ASR_API_KEY",
            "SORA_ASR_BASE_URL",
            "SORA_ASR_MODEL",
            "SORA_ASR_LANGUAGE",
            "SORA_CHAT_BUDGET_REQUESTS",
            "SORA_CHAT_BUDGET_INPUT_TOKENS",
            "SORA_CHAT_BUDGET_OUTPUT_TOKENS",
            "SORA_OMNI_FORMAT",
            "SORA_MIMO_TTS_FORMAT",
        ] {
            assert!(
                PROVIDER_ENV_ALLOWLIST.contains(&key),
                "allowlist missing {key}"
            );
        }
    }

    #[cfg(windows)]
    #[test]
    fn secrets_are_encrypted_at_rest_and_roundtrip() {
        let dir = std::env::temp_dir().join(format!("sora-provider-dpapi-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let path = dir.join("config").join("provider-env.json");

        let mut values = BTreeMap::new();
        values.insert("SORA_OPENAI_API_KEY".to_string(), "sk-round-trip".to_string());
        values.insert("SORA_OPENAI_BASE_URL".to_string(), "https://gateway.invalid/v1".to_string());
        write_provider_env(&path, &values).expect("write");

        // The plaintext secret must not exist anywhere in the on-disk file.
        let on_disk = std::fs::read_to_string(&path).expect("read file");
        assert!(!on_disk.contains("sk-round-trip"));
        assert!(on_disk.contains("dpapi"));
        assert!(on_disk.contains("https://gateway.invalid/v1")); // non-secret stays readable

        let loaded = read_provider_env(&path);
        assert_eq!(loaded.get("SORA_OPENAI_API_KEY").map(String::as_str), Some("sk-round-trip"));
        assert_eq!(loaded.get("SORA_OPENAI_BASE_URL").map(String::as_str), Some("https://gateway.invalid/v1"));

        // A corrupted blob drops its value (fail closed) without losing others.
        let tampered = on_disk.replace("sk-round-trip", ""); // no-op; corrupt the blob instead
        let mut json_value: serde_json::Value = serde_json::from_str(&tampered).expect("json");
        json_value["SORA_OPENAI_API_KEY"] = serde_json::json!({ "dpapi": "bm90LWEtYmxvYg==" });
        std::fs::write(&path, serde_json::to_string(&json_value).unwrap()).expect("write tampered");
        let loaded = read_provider_env(&path);
        assert!(!loaded.contains_key("SORA_OPENAI_API_KEY"));
        assert_eq!(loaded.get("SORA_OPENAI_BASE_URL").map(String::as_str), Some("https://gateway.invalid/v1"));

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn provider_env_merge_prefers_file_then_process_then_registry() {
        let mut file = BTreeMap::new();
        file.insert("SORA_VOICE_PROFILE".to_string(), "mimo-tts-template".to_string());
        let mut registry = BTreeMap::new();
        registry.insert("SORA_VOICE_PROFILE".to_string(), "disabled".to_string());
        registry.insert("SORA_OPENAI_API_KEY".to_string(), "reg-key".to_string());
        registry.insert("SORA_MIMO_API_KEY".to_string(), "mimo-key".to_string());

        // The process inherited SORA_MIMO_API_KEY at shell launch: it must win
        // over the (older) registry value, so the key is dropped from the
        // injected map and the inherited value passes through untouched.
        let merged = merged_provider_env(file.clone(), registry.clone(), |key| {
            key == "SORA_MIMO_API_KEY"
        });
        assert_eq!(merged.get("SORA_VOICE_PROFILE").map(String::as_str), Some("mimo-tts-template"));
        assert_eq!(merged.get("SORA_OPENAI_API_KEY").map(String::as_str), Some("reg-key"));
        assert!(!merged.contains_key("SORA_MIMO_API_KEY"));

        // Without process env, the file alone silences the registry entry.
        let merged = merged_provider_env(file, registry, |_| false);
        assert_eq!(merged.get("SORA_VOICE_PROFILE").map(String::as_str), Some("mimo-tts-template"));
    }
}
