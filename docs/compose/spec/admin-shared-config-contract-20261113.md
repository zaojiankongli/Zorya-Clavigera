# 浏览器管理端与桌面端共用本机配置的实现约定（2026-11-13）

## 1. 需求与现状

浏览器管理端写入的配置要能作用到桌面端 Core。两端都部署在本机，配置文件本来就是同一份
`%LOCALAPPDATA%\Sora\config\provider-env.json`。缺口在于桌面端经 Tauri IPC 读写它
（`provider_config_get` / `provider_config_set`，Rust 命令在 shell/src-tauri/src/lib.rs:1126），
浏览器里 `isTauri()` 为假，两个组件直接停用。

其余管理项（自主、记忆、渠道状态等）走 WS 命令直接改 Core 状态，天然共用同一份数据；
本轮只处理 Provider 配置文件这条特例。

## 2. 接口约定

三个新端点与 `/admin/session` 共用同一组边界：回环来源、同源 `Origin` 放行、跨源拒绝、
`request.url.hostname` 属于 `{127.0.0.1, localhost}`，并额外要求请求头
`X-Sora-Admin-Token` 与 `holder.current.token` 逐字相等。全部响应带 `Cache-Control: no-store`。
校验失败返回 403 `local_bridge_only`（令牌不符返回 401 `unauthorized`）。

`GET /admin/provider-config` → `{"values": {key: plaintext}}`。
只返回 `sora.provider_env.allowlisted_keys()` 里的键，密钥值已用当前用户 DPAPI 解密。

`POST /admin/provider-config` → 请求体 `{"values": {key: value}}`，响应 `{"keys": [...]}`。
只接受白名单内的键，其余忽略。合并语义与 Rust `merge_provider_config` 一致：
payload 里的键覆盖原值，空字符串删除该键，未提及的键原样保留。
密钥名（`config.is_provider_secret_name`）写入前用 `config.encode_provider_secret()` 加密，
其余键写明文；磁盘上的格式与 Rust `write_provider_env` 逐字相同（`{"dpapi": "<base64>"}`）。
写文件用同目录临时文件加 `os.replace` 原子替换。

`POST /admin/restart` → `{"status": "restarting"}`。
让 uvicorn 的 `should_exit` 置真，Core 优雅退出；Tauri 壳的
`CoreSupervisor.maybe_restart()`（shell/src-tauri/src/core_process.rs:657）会重新拉起 Core，
新进程按白名单重新读取配置文件并注入环境变量。响应先返回，退出延后 0.2 秒。

## 3. 前端接口

`shell/src/lib/adminBridge.ts` 的 `AdminBridge` 增加三个方法：

```ts
providerConfigGet(): Promise<Record<string, string>>;
providerConfigSet(values: Record<string, string>): Promise<string[]>;
restartCore(): Promise<void>;
```

三个方法都从 `/admin/session` 已取到的 token 出发，请求头带 `X-Sora-Admin-Token`。

`ProviderConfig.vue` 增加可选 prop：

```ts
backend?: { get(): Promise<Record<string, string>>; set(v: Record<string, string>): Promise<unknown> };
```

传入时 `load()` / `save()` 走 `backend.get()` / `backend.set()`；未传入时保持现有
`invoke("provider_config_get")` / `invoke("provider_config_set")` 路径不变。
`ChannelsPanel.vue` 的 `adopt()` 同样接受可选 `backend?: { set(...) }`，未传入时保持
原有 `invoke` 路径。`restart` prop 在管理端指向 `bridge.restartCore()`，桌面端仍指向
Tauri 的 `core_restart`。

## 4. 写范围

| 责任 | 文件 |
|---|---|
| lead | `core/src/sora/gateway/admin.py`、`core/src/sora/ipc/server.py`、`core/src/sora/app.py`、`shell/src/lib/adminBridge.ts`、`tests/test_admin_provider_config.py`、文档 |
| 子任务 | `shell/src/components/ProviderConfig.vue`、`shell/src/components/ChannelsPanel.vue`、`shell/src/admin/useAdminSession.ts`、`shell/src/AdminApp.vue` |

## 5. 验收要点

- 浏览器管理端写入一个非密钥键，磁盘文件里出现该键，桌面端 Rust 侧能读回。
- 写入密钥键，磁盘上是 `{"dpapi": ...}`，`provider_env_file_settings()` 能解密。
- 空字符串删除键、未提及键保留。
- 非白名单键被忽略。
- 缺失令牌、带 Origin、非回环 Host 均被拒。
- 桌面端 Tauri 路径（不传 backend）行为不变：`vue-tsc` / `pnpm lint` / `cargo test`。

## 6. 诚实边界

重启会中断当前正在进行的对话，与桌面端设置页「重新启动」按钮同一效果；管理端 WS 断开后自动重新取会话并连回去。
`/admin/session` 对 loopback 无鉴权返回 token，与既有 `/health` 同一信任级别；
令牌头用于阻止本机其它源发起写入，网络身份边界仍由 loopback 承担。
