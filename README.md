# Zorya Clavigera

Zorya Clavigera 是本地数字伴侣项目，仓库内的工程代号为 Sora / 早空。Python 3.12 编写核心进程，Tauri 2 与 Vue 3 构成桌面外壳。对话、记忆、情绪、关系与主动行为保存在用户本机，未配置任何 Provider 时不会连接外部服务。

## 项目目标

- 连续性：身份、经历、事实、承诺与关系跨轮次、跨日和重启保留。
- 可解释：观察、事实、推断与角色理解分别记录，检索结果标明来源。
- 用户掌控：删除、导出、锁定、Provider 配置与主动行为由用户决定。
- 能力可替换：Chat、TTS、ASR、Embedding、Vision 与虚拟形象通过适配器接入。
- 本地优先：默认零 Provider，按需启用外部服务。

## 结构

```mermaid
flowchart TB
    Shell[Tauri 2 + Vue 3 + TypeScript] -->|loopback WebSocket 与 auth 消息| Core[Python Core]
    Core --> Domain[身份 / 记忆 / 情绪 / 关系 / 主动性]
    Core --> Storage[(SQLite 事实库与对象仓)]
    Core --> Adapter[Chat / TTS / ASR / Embedding / Vision 适配器]
```

| 路径 | 内容 |
| --- | --- |
| `core/` | Python 核心、领域逻辑、SQLite 存储与 IPC 服务 |
| `shell/` | Tauri 2 桌面外壳与 Vue 3 界面 |
| `packages/protocol/` | IPC schema 与 TypeScript 类型 |
| `tests/` | pytest 测试与结构门禁 |
| `docs/` | 产品规格、架构约定、路线图与实现切片记录 |
| `evals/` | 记忆质量与规模评测脚本 |
| `installer/` | NSIS 安装器骨架 |

## 环境要求

- Python 3.12 与 [uv](https://docs.astral.sh/uv/)
- Node.js 与 pnpm（可由 corepack 提供）
- Rust 与 Tauri 2 所需的平台构建工具，仅在构建桌面外壳时需要

## 本地运行

核心进程：

```powershell
cd core
uv sync --extra dev --extra vector
uv run sora-core --help
uv run sora-core --host 127.0.0.1 --port 8787
```

桌面外壳：

```powershell
cd shell
pnpm install
pnpm dev
```

Core 监听本机回环地址，鉴权通过第一条 `auth` 消息完成，token 不进入 URL 与日志。完整参数列表由 `uv run sora-core --help` 给出。

## 测试与门禁

```powershell
cd core
uv run pytest
uv run ruff check .

cd ../shell
pnpm build
pnpm lint
```

仓库根目录提供集中执行脚本：

```powershell
powershell -ExecutionPolicy Bypass -File .\run-gates.ps1
powershell -ExecutionPolicy Bypass -File .\run-gates.ps1 -Full
```

项目约定、结构门禁与交付定义写在 [AGENTS.md](AGENTS.md)。修改代码结构前先读该文件。

## 文档

入口是 [文档总入口](docs/README.md)，其中按优先级链接三份权威文档：

- [产品规格](docs/spec/desktop-companion-revival.md)：相处体验与行为边界
- [架构与技术选型](docs/spec/companion-architecture-v2.md)：分层、包、进程与扩展方式
- [实施与分发计划](docs/spec/sora-overall-plan.md)：阶段顺序、验收口径与当前状态

交付状态只在实施与分发计划中维护，其他文档只链接到它。

## 数据与隐私

SQLite 是单机事实库，对象仓只保存字节。独立记忆库 `memory-independent.db` 与 `state.db` 分开存放，备份与恢复需要覆盖两者。密钥类配置以 DPAPI 当前用户方式加密保存，privacy 保险库使用密码派生密钥。记忆检索统一经过 `AccessEngine` 与 `Projection`，界面与 Provider 不持有记忆、情绪或关系状态。

## 当前边界

工程仍在推进中。干净 Windows 环境、生产签名与实际更新渠道、真实双机加密恢复、真实模型长期复跑以及跨日持续试用尚未完成验收。文档中的规则实现、端口与本地检查记录不代表应用验收通过。
