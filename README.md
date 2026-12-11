# Zorya Clavigera

**本地优先的数字伴侣：Python 3.12 Core 负责记忆、情绪与关系，Tauri 2 + Vue 3 负责桌面表现，全部数据留在用户自己的电脑上。**

Zorya Clavigera（仓库内工程代号 Sora / 早空）要回答的问题是：一段长期关系能否在真实工程里成立。角色身份、记忆、承诺与关系状态需要跨对话、跨日期、跨重启保持一致，能够被经历改变，同时由用户掌握删除、导出与服务边界。

未配置 Provider 时，Core 不会连接任何外部服务。Chat、TTS、ASR、Embedding、Vision、Omni 全部按配置启用，离线状态下对话、记忆与关系逻辑照常运行。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 连续对话 | 持久化回合、取消与重启恢复、工具批准与结果证据；界面通过本地回环 WebSocket 接入 |
| 事实记忆 | 观察、事实、推断与角色理解分开保存；检索经过十维 `MemoryScope` 与权限过滤，结果标注来源，遗忘留下墓碑 |
| 独立记忆库 | 记忆写在 `memory-independent.db`，与主库 `state.db` 分离；备份与恢复需要同时覆盖两者 |
| 主观生活 | 情绪、关系、目标、内在生活、共同活动与主动性由 Core 的状态与规则驱动；允许沉默、忘记与拒绝 |
| 多渠道在场 | Tauri 桌面壳之外，OneBot 适配器接入 QQ 频道；群组与私聊各自维护关系与记忆作用域 |
| 语音与形象 | MiMo TTS 与 ASR 已有端口和真实调用记录；虚拟形象通过 `AvatarRenderer` 接口替换，Core 只输出语义化的 Presentation |
| 数据控制 | 密钥类配置以 DPAPI 当前用户加密保存；privacy 保险库使用密码派生密钥；对象仓提供加密原语 |

## 架构

```mermaid
flowchart LR
    A[Tauri 2 桌面壳<br/>Vue 3 + TypeScript] -->|回环 WebSocket<br/>首条消息完成鉴权| B[Python Core<br/>3.12 + asyncio]
    B --> C[领域逻辑<br/>身份 记忆 情绪 关系 主动性]
    B --> D[(SQLite 事实库<br/>+ 对象仓)]
    B --> E[Provider 适配器<br/>Chat TTS ASR Embedding Vision]
    B --> F[OneBot 频道<br/>QQ 私聊与群组]
```

Core 内部分层，上层代码只能向同层或更低层 import，由 `tests/test_architecture_layers.py` 静态检查：

```text
L0 config / protocol
L1 ports / store / continuity
L2 cognition / presence / inner / persona / gateway
L3 capability / application
L4 runtime
L5 ipc
L6 app
```

几条不允许绕过的边界：

- 鉴权是连接建立后的第一条 `auth` 消息；token 不进入 URL，也不写入日志。
- 记忆、情绪与关系状态只能由 Core 持有，界面与 Provider 不得私自保存。
- 记忆检索必须经过 `AccessEngine` 与 `Projection`，不允许跳过作用域直接读表。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `core/` | Python Core，源码在 `core/src/sora`，依赖与运行配置在 `core/pyproject.toml` |
| `core/scripts/` | 构建、评测、e2e 与性能测量脚本 |
| `shell/` | Tauri 2 桌面外壳与 Vue 3 界面 |
| `packages/protocol/` | IPC schema、fixtures 与生成的 TypeScript 类型 |
| `tests/` | pytest 测试与结构门禁 |
| `docs/` | 产品规格、架构约定、路线图与实现切片记录 |
| `evals/` | 记忆质量与规模评测 |
| `installer/` | NSIS 安装器骨架 |
| `tools/` | Live2D 模型画廊等辅助工具 |

## 环境要求

当前开发与打包面向 Windows，以下能力依赖 Windows 系统组件：DPAPI 密钥加密、NSIS 安装器与 PowerShell 脚本。

- Python 3.12 与 [uv](https://docs.astral.sh/uv/)
- Node.js 与 pnpm（可由 corepack 提供）
- Rust 工具链与 Tauri 2 的平台构建依赖，仅构建桌面外壳时需要

## 快速开始

单独运行 Core：

```powershell
cd core
uv sync --extra dev --extra vector
uv run sora-core --host 127.0.0.1 --port 8787
```

`uv run sora-core --help` 列出全部参数，包括数据目录、端口与实例迁移子命令。

从仓库根目录启动完整桌面应用：

```powershell
powershell -ExecutionPolicy Bypass -File .\run-app-current-core.ps1
```

这个脚本会把 `SORA_CORE_CMD` 指向当前源码构建的 Core，避免桌面壳启动过期的冻结包。手动启动的方式：

```powershell
cd shell
pnpm install
pnpm tauri dev
```

用户数据默认写入 `%LOCALAPPDATA%\Sora\`，程序不写安装目录。

## 测试与门禁

Python Core：

```powershell
cd core
uv run pytest
uv run ruff check .
```

桌面外壳：

```powershell
cd shell
pnpm build
pnpm lint
```

集中执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\run-gates.ps1        # 定向门禁
powershell -ExecutionPolicy Bypass -File .\run-gates.ps1 -Full  # 追加全量 pytest
```

结构改动都有对应的 pytest 门禁：分层 import、IPC 命令注册表、建表单源、CoreContext 属性名单、架构文档与依赖/数据表同步、评测代码从生产入口不可达。条目清单与例外登记方式见 [AGENTS.md](AGENTS.md) 的「结构门禁」一节。

## 文档阅读顺序

入口是 [docs/README.md](docs/README.md)，三份权威文档按以下顺序阅读：

1. [产品规格](docs/spec/desktop-companion-revival.md)：相处体验与行为边界
2. [架构与技术选型](docs/spec/companion-architecture-v2.md)：分层、依赖、进程与扩展方式
3. [实施与分发计划](docs/spec/sora-overall-plan.md)：阶段顺序、验收口径与交付状态

内容冲突时按 产品规格 > 架构约定 > 路线图 > 专题文档 > 实现切片记录处理。交付状态只在实施与分发计划中维护，其他文档用链接引用。

## 开发约定

- 所有 Provider 环境变量的唯一声明在 `core/src/sora/provider_env.py`。修改后运行 `scripts/generate_provider_env.py` 重新生成桌面壳注入白名单与设置页表单，两份产物标注了 DO NOT EDIT，不允许手工修改。
- 密钥类变量（名称含 KEY、TOKEN、SECRET、PASSWORD）以 DPAPI 当前用户加密写盘；密钥不进数据库、IPC 与日志。
- 临时与测量产物一律放在被忽略的目录（`output/`、`.scratch/`、`artifacts/`），不进入提交。
- 工程流程、性能测量口径与完成定义写在 [AGENTS.md](AGENTS.md)，修改代码结构前先读该文件。

## 当前状态

已经形成可运行基线：Core 对话与记忆闭环、统一认知提交、共同历史 Episode、Vault、OneBot 频道、安装与迁移演练，以及本机性能打磨。

以下门槛尚未验收：干净 Windows 环境、生产签名与实际更新渠道、真实双机加密恢复、真实模型长期复跑、跨日持续试用。文档里的规则实现、端口与本地检查记录只说明对应范围内的交付，不代表应用整体验收通过。
