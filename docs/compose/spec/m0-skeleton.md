---
feature: m0-skeleton
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: d68fd24c7697f6a552f190b4c992206992a226e2..c8abb1aa1ec3d1369323e7a868a1b4ac5e1f7c85
---

# M0 第一片：骨架 + 协议 + Core Hello

## Report

**What was built** — 在 `.worktrees/m0-skeleton` 建立可运行 monorepo：`core/`（uv + Python 3.12）、`packages/protocol/`（schema/fixtures/TS）、`shell/` 占位、`tests/`。Core 提供 loopback FastAPI/WS，协议 v1 信封，`hello`/`health.get`，零 Provider 健康上报，SQLite `state.db` 初始迁移（幂等），默认数据目录为 `%LOCALAPPDATA%\Sora\{data,cache,logs}`。鉴权仅允许首条 `auth` 消息，token 不进 URL（对齐 ADR-06）。

**Verification** — 在 `core/` 下：
- `uv sync --extra dev`：PASS
- `uv run ruff check src ../tests`：PASS
- `uv run pytest -q`：PASS（11 passed）
- CLI 冒烟：`SORA_CORE_READY` 握手行 + `GET /health` 返回 `status=ok`、`db_ok=true`、全部 provider `disabled`；`state.db` 已创建

**Journey log**
1. 仓库无 commit 时无法建 worktree，先提交了设计文档基线 `d68fd24`。
2. 初版允许 WS URL query token，与 ADR-06 冲突；复审后改为仅首条 `auth` 消息，并加回归测试。
3. `platformdirs.user_data_dir` 在 Windows 不会自动得到 `...\Sora\data` 叶子目录，需在根下显式拼 `data|cache|logs`。
4. `PRAGMA journal_mode=WAL` 不能放在迁移事务内，已移出。
5. 测试需在 `core/` 目录用 `uv run pytest`（读取 `pytest.ini` 的 asyncio auto）。

## [S1] Problem

路线图要求从 M0 开始，但仓库目前只有设计文档，没有可运行的 monorepo、协议契约、Core 进程或数据目录布局。若不先建立可验证骨架，后续 Vault、壳进程、探针和安装包都缺少稳定落点。

本片交付 M0 的最小可运行切片：目录边界、协议版本化、Core hello/health、本地数据目录与 SQLite 初始迁移。不实现完整对话、Provider、Vault 加密、Live2D、音频或 NSIS。

## [S2] Design

### 仓库布局

```text
core/                     Python Core（uv + pyproject + uv.lock）
  src/sora/
    config.py             数据目录、端口、令牌、零 Provider 基线
    protocol/             版本化命令/事件 Pydantic 模型
    store/                SQLite 打开、迁移、health 查询
    ipc/                  loopback WS + 启动令牌认证
    app.py                组装与生命周期
    __main__.py           CLI 入口
packages/protocol/        JSON Schema、fixtures、生成的 TS 类型
shell/                    Tauri 占位（本片不实现窗口逻辑）
tests/                    契约与核心冒烟测试
docs/compose/spec/        Compose 特性文档
```

领域层不 import FastAPI / Tauri；本片已允许 `protocol` 与 `ipc` 依赖 FastAPI，因它们是边界层。

### 数据目录

Core 接受绝对路径；开发默认用 `platformdirs`：

- data: `%LOCALAPPDATA%/Sora/data`（`state.db`）
- cache: `%LOCALAPPDATA%/Sora/cache`
- logs: `%LOCALAPPDATA%/Sora/logs`

CLI：`--data-dir`、`--cache-dir`、`--log-dir`、`--host`（默认 `127.0.0.1`）、`--port`（`0` 表示动态）、`--token`（可选；未给则生成并在 stdout 握手行输出）。

### 协议 v1

信封字段（与架构契约一致）：

```json
{
  "v": 1,
  "revision": 0,
  "type": "<command|event type>",
  "id": "<uuid>",
  "conversation_id": null,
  "run_id": null,
  "seq": 0,
  "state_revision": 0,
  "payload": {}
}
```

本片命令：

| type | payload | 说明 |
|---|---|---|
| `hello` | `{}` | 握手，返回 `hello.ack` |
| `health.get` | `{}` | 返回 Core/DB/协议健康 |

本片事件：

| type | payload |
|---|---|
| `hello.ack` | `{core_version, protocol_v, protocol_revision, data_dir}` |
| `health.state` | `{status, core_version, db_ok, providers, uptime_ms}` |

规则：

- 未知 `v` 主版本拒绝；本片只接受 `v=1`。
- 未认证连接不得返回业务数据；鉴权**仅**通过首条 `auth` 命令（payload.token）。
- **令牌不进 URL**（对齐 ADR-06）：`/ws?token=` 不作为鉴权通道；壳通过 stdio 握手行 `SORA_CORE_READY` 获取 token。
- `providers` 全部为 `disabled`：未配置 Chat/TTS/ASR/Embedding/Vision/Omni。
- 日志不打印完整令牌。

### SQLite 初始迁移

`state.db` 启用 `foreign_keys`、`busy_timeout`、WAL。初始表：

| 表 | 用途 |
|---|---|
| `schema_migrations` | 已应用迁移 ID |
| `app_meta` | core 版本、创建时间、protocol v |
| `messages` | 占位：消息表结构，本片不写业务消息 |
| `events` | 占位：证据事件表结构 |
| `runs` | 应用 run 占位 |

`messages`/`events`/`runs` 仅建立与架构一致的最小列，供后续阶段扩展，不在本片填充对话数据。

### 零 Provider

启动时不创建任何云客户端、不发起模型/TTS/ASR 请求。`health.state.providers` 如实报告 `disabled`。

### 本片明确不做

完整 Tauri 窗口/托盘、Vault 加密、LocalObjectStore 业务、对话循环、Pydantic AI adapter、Live2D、音频、NSIS、sqlite-vec 动态加载（可后续接）、CI 矩阵。

## [S3] Out of Scope

- Vault 密钥包装与锁定
- LocalObjectStore 与资产元数据写入
- 对话/工具/批准/取消
- 壳进程监督与托盘
- 安装包与 WebView2 处理
- 任何真实 Provider 调用

## Tasks

- [x] T1: 建立 monorepo 骨架与 Python 包布局 — acceptance: `core/`、`packages/protocol/`、`shell/`、`tests/` 存在，`uv sync` 成功 (covers: S2)
- [x] T2: 实现 protocol 模型与 fixtures — acceptance: hello/health 信封可序列化，fixtures 与 schema 一致，可生成 TS 类型 (covers: S2)
- [x] T3: 实现 store 与初始迁移 — acceptance: 空目录首次启动创建 `state.db`，迁移可重复应用不报错，health 报告 `db_ok` (covers: S2; depends: T1)
- [x] T4: 实现 IPC hello/health 与零 Provider — acceptance: 无 token 拒绝业务命令；仅首条 `auth` 可鉴权（token 不进 URL）；有 token 可 `hello`/`health.get`；providers 均为 disabled (covers: S2; depends: T2, T3)
- [x] T5: 测试与验证记录 — acceptance: `uv run pytest` 全部通过，记录命令与结果 (covers: S2; depends: T4)
