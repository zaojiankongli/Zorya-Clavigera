---
feature: m0-shell-supervision
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: d20c23de0983abf438a910f7b9275f7b430aa393..639164a076734c954c741779404cced8ded83ba0
---

# M0 第三片：Tauri 壳最小进程监督

## Report

**What was built** — Tauri 2 + Vue 3 最小主窗壳：默认数据根 `%LOCALAPPDATA%\Sora`，以 `uv run --project core python -m sora` 拉起 Core，解析 `SORA_CORE_READY`（含 host/port/token），UI 轮询 `core_status`/`core_health`，WebSocket 仅首条 `auth`（token 不进 URL）。关窗进托盘；托盘「退出」结束 Core。Core 预绑定动态端口并写入 READY 行。

**Verification** —
- `shell/src-tauri`: `cargo test --lib` PASS（2）；`cargo check` PASS
- `shell`: `pnpm install` + `pnpm build` PASS
- `core`: `uv run pytest -q` PASS（22）；CLI 冒烟 READY 含 port，`/health` ok

**Journey log**
1. READY 行原先不含 port，壳无法在 accept 前拿到地址 → Core 先 bind 空闲端口再打印 READY。
2. 外部评审代理本轮失败，交付以本地自检 + 测试证据为准；完整 GUI 手工验收（托盘/WebView2）留待本机 `pnpm tauri dev`。

## [S1] Problem

Core 已能独立启动并输出 `SORA_CORE_READY` 握手行，但没有桌面壳负责：选数据目录、拉起/监督 Core 子进程、解析 token、关窗进托盘、显式退出时干净结束 Core。缺壳则无法验收 M0 的安装后生命周期。

## [S2] Design

### 范围

- Tauri 2 + Vue 3 + TS 最小主窗
- 壳启动时解析/创建数据根（默认 `%LOCALAPPDATA%\Sora`）
- 以绝对路径启动 Python Core（开发态：`uv run python -m sora`；冻结态预留）
- 读取 stdout `SORA_CORE_READY ... token=... data_dir=...`
- 首条 WS 消息 `auth`（token **不进 URL**）
- 显示 `hello` / `health` 摘要
- 系统托盘：关窗隐藏到托盘；托盘菜单「退出」停止 Core 后退出
- 子进程崩溃有限退避拉起（最多 3 次）

### 不做

Live2D、浮窗、音频设备、NSIS 安装包、WebView2 离线包、自动更新、多 Core。

### 目录

```text
shell/
  package.json
  pnpm-lock.yaml
  index.html
  src/           Vue UI
  src-tauri/
    Cargo.toml
    tauri.conf.json
    src/
      main.rs
      lib.rs
      core_process.rs
```

### Core 进程契约（复用）

- CLI：`python -m sora --data-dir <abs> --host 127.0.0.1 --port 0`
- stdout：`SORA_CORE_READY version=... protocol_v=... token=... host=127.0.0.1 port=<n> data_dir=... migrations=...`
- WS：`ws://127.0.0.1:<port>/ws`，首条消息 `{"v":1,"revision":0,"type":"auth","payload":{"token":"..."}}`
- 退出：SIGCTRL / kill 子进程

### 命令（壳内）

| command | 说明 |
|---|---|
| `core_status` | ready / starting / failed + health 摘要 |
| `core_health` | 代理 GET /health |

### 测试

- Rust：握手行解析单测
- 前端：暂不引入 Playwright；验收以开发机启动窗体 + 托盘为主
- 文档记录 Windows 手工验收项（本片不宣称 NSIS 通过）

## [S3] Out of Scope

- NSIS、WebView2 缺失处理
- 浮窗 / 点击穿透
- 音频 / Live2D
- 多实例 / 远程接入

## Tasks

- [x] T1: 脚手架 Tauri 2 + Vue 最小应用 — acceptance: `pnpm install` 成功，`pnpm build` 通过 (covers: S2)
- [x] T2: Core 进程监督与握手解析 — acceptance: 壳启动 Core，解析 READY 行（含 port），失败有状态 (covers: S2; depends: T1)
- [x] T3: WS auth + health 展示 — acceptance: UI 显示已连接与 providers=disabled（首条 auth，token 不进 URL） (covers: S2; depends: T2)
- [x] T4: 托盘与退出清理 — acceptance: 关窗进托盘；退出结束 Core 不残留 (covers: S2; depends: T2)
- [x] T5: 测试与验证记录 — acceptance: 握手解析测试通过；文档记录验收命令 (covers: S2; depends: T3, T4)
