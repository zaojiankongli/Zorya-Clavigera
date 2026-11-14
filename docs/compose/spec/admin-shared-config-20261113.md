# 浏览器管理端与桌面端共用本机配置（2026-11-13）

- 状态：实现完成，真实 Core 端到端验证通过，真实浏览器窗口验收未做。
- 上游：`docs/compose/spec/admin-split-20261113.md`（分离）、
  `docs/compose/spec/admin-shared-config-contract-20261113.md`（接口约定）。

## 1. 需求与现状

浏览器管理端写入的配置要能作用到桌面端 Core。两端都部署在本机，配置文件本来就是
同一份 `%LOCALAPPDATA%\Sora\config\provider-env.json`。

缺口在于桌面端经 Tauri IPC 读写它（`provider_config_get` / `provider_config_set`，
Rust 命令在 `shell/src-tauri/src/lib.rs:1126`），而 `ProviderConfig.vue:115` 与
`ChannelsPanel.vue:62` 在 `!isTauri()` 时直接停用。浏览器管理端因此只能显示
「请在桌面应用内配置」。其余管理项走 WS 命令直接改 Core 状态，天然共用同一份数据，
本轮只处理配置文件这条特例。

## 2. Core 侧三个端点

`core/src/sora/gateway/admin.py` 在既有 `/admin/session` 之外新增：

| 端点 | 行为 |
|---|---|
| `GET /admin/provider-config` | 返回解密后的配置，只含 `allowlisted_keys()` 里的键 |
| `POST /admin/provider-config` | 按 Rust `merge_provider_config` 语义写入同一份文件 |
| `POST /admin/restart` | 让 uvicorn 优雅退出，壳重新拉起 Core |

三者与 `/admin/session` 共用回环来源与 Host 校验，并额外要求请求头
`X-Sora-Admin-Token` 与会话令牌逐字相等。浏览器对同源 POST 会附 `Origin`，
因此校验放行「没有 Origin」与「Origin 等于本服务自身」两种情形，跨源一律拒绝。

写入只接受 `sora.provider_env.allowlisted_keys()` 里的键；空字符串删除该键，
未提及的键原样保留。密钥名（`config.is_provider_secret_name`）用
`config.encode_provider_secret()` 加密成 `{"dpapi": "<base64>"}`，与
`shell/src-tauri/src/core_process.rs` 的 `write_provider_env` 逐字同形。
整份文件用同目录临时文件加 `os.replace` 原子替换，不带 BOM。

`create_ipc_app_over` 增加可选 `restart_fn`，`app.py` 传入一个回调把
`uvicorn.Server.should_exit` 置真。响应先回页面，退出延后 0.2 秒；壳的
`CoreSupervisor.maybe_restart()`（`core_process.rs:657`）重新拉起 Core，
新进程按白名单重读配置文件并注入环境变量。

## 3. 前端适配

`adminBridge.ts` 增加 `providerConfigGet` / `providerConfigSet` / `restartCore`
三个方法，从 `/admin/session` 已取到的令牌出发带 `X-Sora-Admin-Token` 请求头。
WS 断开后自动重新取会话并连回去，因为 Core 重启后令牌会变。

`ProviderConfig.vue` 与 `ChannelsPanel.vue` 各增加可选 `backend` prop。
管理端传入基于 bridge 的实现；桌面端不传，三处 `invoke` 分支逐字保留。
早退判定改为「`isTauri()` 为假且没有传入 `backend`」。
管理端顶栏「重新载入」只刷新页面；重启 Core 是配置保存路径专属动作，两者分开。

## 4. Verification

真实 Core 进程的端到端探针（`SORA_DATA_ROOT` 指向新建目录，不碰真实配置）：

```text
READY port=55404
session token matches READY: True
cross-origin POST -> 403 local_bridge_only
same-origin POST -> 200 keys= [SORA_OPENAI_API_KEY, SORA_OPENAI_MODEL]
plain key on disk: probe-model
secret shape on disk: [dpapi]
plaintext secret absent: True
GET config model: probe-model
desktop-side read: probe-model sk-probe-456
POST /admin/restart -> 200 restarting
core exited after restart: 0
```

「desktop-side read」用独立进程调 `provider_env_file_settings()` 读取同一份文件，
模拟桌面端 Core 启动时的读取：明文键与解密后的密钥都读到了。

`tests/test_admin_provider_config.py` 11 条覆盖：令牌校验、跨源拒绝、同源放行、
明文键往返、密钥 DPAPI 形状与明文不出现在文件里、空字符串删除与未提及键保留、
非白名单键忽略、畸形 body、重启端点两条路径、无 BOM 原子写。
`tests/test_admin_session.py` 同步更新 Origin 校验断言并加同源放行一条。

整合阶段另跑 `ruff` / `doc_claims` / `shell_lint` / `shell_build` /
`acceptance_smoke` / `vue-tsc --noEmit` / `pnpm lint` 与相关 pytest，读数见最终门禁。

### 4.1 真实桌面端会话的验证（2026-11-14）

用 `SORA_DATA_ROOT` 指向新建目录、`SORA_CORE_CMD` 指向 venv python、`SORA_ADMIN_DIST`
指向 `shell/dist`，从 `pnpm tauri dev` 启动了真实 Tauri 壳与 Core。日志里有
`WebSocket /ws [accepted]` 与 `GET /health 200 OK`，交互端页面已加载。

```text
health before: voice_profile= disabled
write voice profile -> 200, keys 含 SORA_VOICE_PROFILE
POST /admin/restart -> 200 restarting
Tauri 壳重新拉起 Core：端口 59748 -> 56114 -> 57702
health after:  voice_profile= "mimo-tts-template"
config after:  SORA_VOICE_PROFILE= "mimo-tts-template"
```

桌面端 Core 的 `/health` 读到了浏览器管理端写入的档位，这条链路完整跑通。
`model_profile` 仍显示 `offline-v1` 与它不冲突：`/health` 的 `model_profile` 是
`model.profile_id`（实际加载的模型实例，缺 API key 时退回离线档位），而
`voice_profile` 直接来自 `voice_profile_from_env()`，反映档位配置本身。

日志里反复出现的 `WebSocket /desktop/ws 403` 是桌面执行器通道未配
`SORA_DESKTOP_EXECUTOR_TOKEN` 时的预期拒绝，默认关行为。

## 5. 诚实清单

- 管理端浏览器页面已在真实 Chromium 里操作过，包括点保存与 Core 重启后的自动恢复；
  详见 `docs/compose/spec/admin-browser-e2e-20261114.md`。QQ 身份采纳按钮仍没有在
  浏览器里点击过（需要一个待采纳的 openid）。
- Rust 侧 `read_provider_env` 读回 Core 写的 DPAPI blob 未做真实运行验证：两端都调用
  同一个 Windows DPAPI 且磁盘形状一致，`cargo test` 未针对该文件新增用例。
  真实桌面端会话里写入的两个键都是明文，密钥链路只在 `tests/test_admin_provider_config.py`
  与独立进程的 `provider_env_file_settings()` 里验过。
- 真实桌面端会话用的是新建数据根与 venv python 源码启动，没有用冻结产物，
  也没有碰 `%LOCALAPPDATA%\Sora` 下的真实配置与数据库。
- 桌面端设置页已经不再渲染 `ProviderConfig` / `ChannelsPanel`（分离后移走了），
  桌面端改配置需要点「管理」打开浏览器管理端。这是分离设计的直接结果。
- 重启会中断当前正在进行的对话，与桌面端设置页「重新启动」同一效果；
  管理端 WS 断开后按 900ms 延迟重连，Core 启动慢于这个间隔时会显示连接断开，
  需要手动刷新页面。
- `/admin/session` 对 loopback 无鉴权返回令牌，与既有 `/health` 同一信任级别；
  令牌头用于阻止本机其它源发起写入，网络身份边界仍由 loopback 承担。
- `ProjectPanel` / `InitiativesPanel` / `SkillsPanel` / `SettingsPanel` 在管理端
  仍只做只读摘要，本轮未接入完整交互。
