use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

use serde::{Deserialize, Serialize};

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
}
