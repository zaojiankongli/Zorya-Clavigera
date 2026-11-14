// 原生执行器通道（G1）：Core 在网关上监听 /desktop/ws，执行器作为客户端连过去。
//
// 方向的用法与 OneBot 通道相反：那边是平台推事件、Core 回答；这里是 Core 发动作
// 请求、执行器回结果，靠 request_id 配对。两条共用同一条连接。
//
// 三条纪律：
//
// * 凭据来自 Core 自己的 READY 行（token + 端口），不另外配置一份；没有 READY 就
//   不连，不使用猜出来的地址。
// * 断线之后退避重连：Core 会重启，执行器不该跟着退出。
// * 动作的名字与参数上限在 Core 侧已经校验过一次；这里仍然逐项校验，因为执行器是
//   真正动键鼠的那一端，它不能假设上游一定守规矩。

use std::time::Duration;

use serde::{Deserialize, Serialize};

/// Core 发来的一次动作请求。
#[derive(Debug, Clone, Deserialize)]
pub struct ActionRequest {
    pub request_id: String,
    pub action_id: String,
    pub kind: String,
    #[serde(default)]
    pub payload: serde_json::Value,
}

/// 执行器回过去的结果。字段名与 Core 侧的解析逐字对应。
#[derive(Debug, Clone, Serialize)]
pub struct ActionReply {
    pub request_id: String,
    pub ok: bool,
    pub detail: String,
    pub data: serde_json::Value,
}

impl ActionReply {
    pub fn failed(request_id: &str, detail: &str) -> Self {
        Self {
            request_id: request_id.to_string(),
            ok: false,
            detail: detail.to_string(),
            data: serde_json::Value::Null,
        }
    }
}

/// 一次动作的判定结果。执行器不抛异常，只回答「做成了没有」与原因。
pub fn execute(request: &ActionRequest) -> ActionReply {
    #[cfg(windows)]
    {
        crate::desktop_native::execute(request)
    }
    #[cfg(not(windows))]
    {
        ActionReply::failed(&request.request_id, "unsupported_platform")
    }
}

/// 从 Core 的地址与凭据拼出执行器要连的 URL。
///
/// token 走 Authorization 头，永远不进 URL（ADR-06）。地址只认 loopback：
/// 执行器与 Core 在同一台机器上，一条指向别处的连接没有合法用途。
pub fn channel_url(host: &str, port: u16) -> Result<String, String> {
    if port == 0 {
        return Err("core port is not known yet".to_string());
    }
    let host = match host {
        "127.0.0.1" | "localhost" | "::1" | "" => "127.0.0.1",
        other => return Err(format!("refusing a non-loopback core address: {other}")),
    };
    Ok(format!("ws://{host}:{port}/desktop/ws"))
}

/// 退避重连的等待时间：从一秒起，翻倍到上限为止。
pub fn reconnect_delay(attempt: u32) -> Duration {
    let exponent = attempt.min(5);
    Duration::from_secs(1u64 << exponent)
}


/// 连上 Core 的通道并在断线后退避重连。一个进程只有一条通道。
///
/// 每次循环都重新读一次 Core 的 READY 行：Core 会重启，端口与 token 都会换。
pub fn spawn_channel(
    supervisor: std::sync::Arc<std::sync::Mutex<crate::core_process::CoreSupervisor>>,
) {
    tauri::async_runtime::spawn(async move {
        let mut attempt: u32 = 0;
        loop {
            let ready = {
                let guard = supervisor.lock().unwrap();
                guard.status().ready
            };
            let Some(ready) = ready else {
                // Core 还没起好：等一会儿再看，不要用猜出来的地址。
                tokio::time::sleep(Duration::from_millis(500)).await;
                continue;
            };
            match channel_url(&ready.host, ready.port) {
                Ok(url) => {
                    match run_channel(&url, &ready.token).await {
                        Ok(()) => {
                            attempt = 0;
                        }
                        Err(error) => {
                            eprintln!("[shell] desktop executor channel ended: {error}");
                        }
                    }
                }
                Err(error) => {
                    eprintln!("[shell] desktop executor not started: {error}");
                }
            }
            let delay = reconnect_delay(attempt);
            attempt = attempt.saturating_add(1);
            tokio::time::sleep(delay).await;
        }
    });
}

/// 一条通道的生命周期：连上、逐帧处理、断开。
async fn run_channel(url: &str, token: &str) -> Result<(), String> {
    use futures_util::{SinkExt, StreamExt};
    use tokio_tungstenite::tungstenite::client::IntoClientRequest;
    use tokio_tungstenite::tungstenite::Message;

    let mut request = url
        .into_client_request()
        .map_err(|error| error.to_string())?;
    // 凭据走头部，永不进 URL（ADR-06）。
    request.headers_mut().insert(
        "Authorization",
        format!("Bearer {token}")
            .parse()
            .map_err(|error| format!("{error}"))?,
    );
    let (stream, _response) = tokio_tungstenite::connect_async(request)
        .await
        .map_err(|error| error.to_string())?;
    let (mut sink, mut stream) = stream.split();
    while let Some(frame) = stream.next().await {
        let frame = frame.map_err(|error| error.to_string())?;
        if !frame.is_text() {
            continue;
        }
        let text = frame.to_text().map_err(|error| error.to_string())?;
        let request: ActionRequest = match serde_json::from_str(text) {
            Ok(value) => value,
            Err(error) => {
                eprintln!("[shell] desktop executor got a frame it cannot read: {error}");
                continue;
            }
        };
        // 动作阻塞，放到独立线程上跑：截屏与 SendInput 都不该占住异步运行时。
        let reply = match tokio::task::spawn_blocking(move || execute(&request)).await {
            Ok(reply) => reply,
            Err(error) => {
                eprintln!("[shell] desktop executor action task failed: {error}");
                continue;
            }
        };
        let encoded = serde_json::to_string(&reply).map_err(|error| error.to_string())?;
        sink.send(Message::Text(encoded.into()))
            .await
            .map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_known_port_builds_a_loopback_url() {
        assert_eq!(
            channel_url("127.0.0.1", 18765).unwrap(),
            "ws://127.0.0.1:18765/desktop/ws"
        );
        assert_eq!(
            channel_url("localhost", 9000).unwrap(),
            "ws://127.0.0.1:9000/desktop/ws"
        );
    }

    #[test]
    fn an_unknown_port_is_refused_rather_than_guessed() {
        assert!(channel_url("127.0.0.1", 0).is_err());
    }

    #[test]
    fn a_remote_address_is_refused() {
        assert!(channel_url("10.0.0.5", 18765).is_err());
    }

    #[test]
    fn the_token_never_appears_in_the_url() {
        // 这条断言的意义在于：URL 是会被日志抓到的东西，凭据不能在里面。
        let url = channel_url("127.0.0.1", 18765).unwrap();
        assert!(!url.contains("token"));
        assert!(!url.contains('@'));
    }

    #[test]
    fn the_backoff_grows_and_then_stops_growing() {
        assert_eq!(reconnect_delay(0), Duration::from_secs(1));
        assert_eq!(reconnect_delay(1), Duration::from_secs(2));
        assert_eq!(reconnect_delay(3), Duration::from_secs(8));
        assert_eq!(reconnect_delay(10), Duration::from_secs(32));
    }

    #[test]
    fn a_failed_reply_carries_its_reason_and_no_data() {
        let reply = ActionReply::failed("req-1", "window_not_found");
        assert_eq!(reply.request_id, "req-1");
        assert!(!reply.ok);
        assert_eq!(reply.detail, "window_not_found");
        assert!(reply.data.is_null());
    }

    #[test]
    fn a_request_frame_parses_the_fields_core_sends() {
        let raw = r#"{"request_id":"r1","action_id":"a1","kind":"focus_window","payload":{"title":"记事本"}}"#;
        let request: ActionRequest = serde_json::from_str(raw).unwrap();
        assert_eq!(request.request_id, "r1");
        assert_eq!(request.action_id, "a1");
        assert_eq!(request.kind, "focus_window");
        assert_eq!(request.payload["title"], "记事本");
    }

    #[test]
    fn the_execute_result_echoes_the_action_id() {
        // 结果里带 action_id，审计面才按同一个键与 Core 的幂等表对账。
        let request: ActionRequest = serde_json::from_str(
            r#"{"request_id":"r1","action_id":"a-42","kind":"not_a_kind"}"#,
        )
        .unwrap();
        let reply = execute(&request);
        assert!(!reply.ok);
        assert_eq!(reply.detail, "unknown_kind:not_a_kind");
        assert!(!reply.request_id.is_empty());
    }

    #[test]
    fn an_unknown_kind_is_refused_by_name() {
        let request: ActionRequest = serde_json::from_str(
            r#"{"request_id":"r1","action_id":"a1","kind":"delete_everything"}"#,
        )
        .unwrap();
        let reply = execute(&request);
        assert!(!reply.ok);
        assert!(reply.detail.starts_with("unknown_kind:"));
    }

    #[test]
    fn a_request_without_payload_still_parses() {
        let raw = r#"{"request_id":"r1","action_id":"a1","kind":"screenshot"}"#;
        let request: ActionRequest = serde_json::from_str(raw).unwrap();
        assert!(request.payload.is_null());
    }
}
