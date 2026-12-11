<div align="center">

# 🌅 Zorya Clavigera

*Zorya 是斯拉夫神话中守护晨昏的星，Clavigera 在拉丁语里意为「持钥者」——*
*一把交给用户的、关于长期相处的钥匙。*

**本地优先的数字伴侣 · 工程代号 Sora / 早空**

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)
![Core v0.1.1](https://img.shields.io/badge/core-v0.1.1-2f6f4f)
![Shell v0.1.0](https://img.shields.io/badge/shell-v0.1.0-24c8db?logo=tauri&logoColor=white)
![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)
![SQLite](https://img.shields.io/badge/Storage-SQLite-003b57?logo=sqlite&logoColor=white)
![Windows](https://img.shields.io/badge/Platform-Windows-0078d4?logo=windows&logoColor=white)
![Award](https://img.shields.io/badge/%E7%AC%AC3%E5%B1%8A%E5%85%A8%E5%9B%BD%E5%A4%A7%E5%AD%A6%E7%94%9F%E6%95%B0%E6%99%BA%E9%93%BE%E5%BA%94%E7%94%A8%E5%A4%A7%E8%B5%9B-%E4%BA%8C%E7%AD%89%E5%A5%96-gold)

</div>

> 2026 年（第 3 届）全国大学生数智链应用大赛二等奖，证书编号 2026000762 —— [证书核验](https://github.com/zaojiankongli/certificates/blob/main/2026000762_%E4%BA%8C%E7%AD%89%E5%A5%96.jpg)

Zorya Clavigera 是一个**完全运行在你自己电脑上的数字伴侣**。对话、记忆、情绪、关系与主动行为都存在本地数据库里；未配置任何 Provider 时，核心进程不会发起一次外部请求。Chat、TTS、ASR、Embedding、Vision、Omni 全部按配置启用，离线状态下对话与记忆逻辑照常运行。

它想验证的事情只有一件：**一段长期相处的关系，能否在诚实的工程里成立**——角色能被经历改变，能记住承诺，也允许沉默、不同意和忘记细节，不用持续输出伪造「活着」。

<details open>
<summary><b>目录</b></summary>

- [亮点](#亮点)
- [架构](#架构)
- [不可绕过的边界](#不可绕过的边界)
- [快速开始](#快速开始)
- [测试与门禁](#测试与门禁)
- [设计原则](#设计原则)
- [文档地图](#文档地图)
- [项目状态](#项目状态)
- [开发约定](#开发约定)

</details>

## 亮点

| 能力 | 在项目中的位置 |
| --- | --- |
| 🧠 **连续记忆** | 观察、事实、推断与角色理解分开存储；检索经过十维 `MemoryScope` 与 `AccessEngine` 过滤，结果标注来源，遗忘留下墓碑；独立库 `memory-independent.db` 与 `state.db` 分离存放 |
| 🫂 **关系与情绪** | 情绪、关系、目标、内在生活与主动性由 Core 的状态机和规则驱动；跨日共同事件累积为 Episode，写入共同历史 |
| 💬 **可靠回合** | 对话持久化，支持取消与重启恢复；工具调用需要批准，结果附带证据链，由统一认知提交保证跨模块状态一致 |
| 📡 **多渠道在场** | Tauri 桌面壳提供主窗、浮窗与托盘；OneBot 适配器接入 QQ，私聊与群组各自维护关系与记忆作用域 |
| 🎙 **语音与形象** | MiMo TTS 整段合成与 ASR 端口已有真实调用记录；形象通过 `AvatarRenderer` 接口替换，Core 只输出语义化的 Presentation |
| 🔐 **本地与可控** | 默认零 Provider；密钥以 DPAPI 当前用户加密保存，privacy 保险库使用密码派生密钥；删除、导出、锁定、备份与实例迁移都是内置流程 |

## 架构

```mermaid
flowchart TB
    subgraph SH["Shell · Tauri 2 + Vue 3 + TypeScript"]
        UI["主窗 · 浮窗 · 托盘"]
        AV["AvatarRenderer<br/>形象渲染"]
    end

    subgraph CO["Core · Python 3.12 + asyncio"]
        RT["回合 Runtime<br/>取消 · 恢复 · 工具批准"]
        DM["Companion Domain<br/>身份 · 记忆 · 情绪 · 关系 · 主动性"]
        GW["Gateway<br/>OneBot / QQ 频道"]
    end

    subgraph ST["本地数据"]
        DB[("SQLite<br/>state.db + memory-independent.db")]
        OB[("对象仓<br/>音频 · 图片 · 导出包")]
    end

    PV["Provider 适配器<br/>Chat · TTS · ASR · Embedding · Vision"]

    UI -->|"回环 WebSocket<br/>首条消息完成鉴权"| RT
    RT --> DM
    GW --> DM
    DM --> DB
    DM --> OB
    DM -.->|"语义 Presentation"| AV
    DM -.->|"仅按配置启用"| PV

    style SH fill:#eef2ff,stroke:#818cf8
    style CO fill:#ecfdf5,stroke:#34d399
    style ST fill:#fff7ed,stroke:#fb923c
    style PV fill:#f8fafc,stroke:#94a3b8
```

Core 内部严格分层，上层只能 import 同层或更低层，由 `tests/test_architecture_layers.py` 静态检查（函数内延迟 import 也算，例外必须登记理由且只减不增）：

```text
L0  config / protocol
L1  ports / store / continuity
L2  cognition / presence / inner / persona / gateway / memory
L3  capability / application
L4  runtime
L5  ipc
L6  app
```

## 不可绕过的边界

- **SQLite 是单机事实库**，对象仓只存字节；每张表在源码里只有一条 `CREATE TABLE`，迁移与建表共用同一个入口。
- **鉴权是连接建立后的第一条 `auth` 消息**；token 不进 URL，也不写日志。
- **记忆、情绪与关系状态只由 Core 持有**，界面与 Provider 不得私自保存。
- **记忆检索必须经过 `AccessEngine` 与 `Projection`**，不允许绕过作用域与隐私级别直接读表。
- **用户数据写在 `%LOCALAPPDATA%\Sora\`**，安装目录保持只读；独立记忆库不在 `state.db` 的迁移清单内，备份与恢复要同时覆盖两个库。

## 快速开始

> 当前开发与打包面向 Windows：DPAPI、NSIS 与脚本链依赖 Windows 系统组件。
> 需要 Python 3.12、[uv](https://docs.astral.sh/uv/)；Node.js 与 pnpm 可由 corepack 提供。

**1. 安装 Core 依赖**

```powershell
cd core
uv sync --extra dev --extra vector
```

**2. 启动完整桌面应用**

```powershell
# 仓库根目录
powershell -ExecutionPolicy Bypass -File .\run-app-current-core.ps1
```

脚本会把 `SORA_CORE_CMD` 指向当前源码运行的 Core，避免误用旧的冻结包。手动方式：`cd shell; pnpm install; pnpm tauri dev`。

<details>
<summary>只跑 Core（协议调试或无界面环境）</summary>

```powershell
cd core
uv run sora-core --host 127.0.0.1 --port 8787
```

`--help` 列出全部参数，包括数据目录与实例迁移子命令（`--migrate-prepare` / `--migrate-accept`）。
</details>

## 测试与门禁

| 命令 | 覆盖 | 位置 |
| --- | --- | --- |
| `uv run pytest` | 全量单元测试与结构门禁 | `core/` |
| `uv run ruff check .` | Python lint | `core/` |
| `pnpm build` / `pnpm lint` | 类型检查、构建、ESLint | `shell/` |
| `run-gates.ps1`（加 `-Full` 追加全量 pytest） | 集中门禁入口，输出写到 `output/gates/` | 仓库根 |
| `uv run python scripts/perf_all.py` | 性能与规模测量（报告引用 SQL 语句条数与执行计划，不用毫秒） | `core/` |

结构门禁各有对应测试文件，定位入口写在 [AGENTS.md](AGENTS.md)：分层 import、IPC 命令注册表、建表单源、CoreContext 属性名单、架构文档与依赖/数据表同步、评测代码从生产入口不可达、脚本运行方式一致。提交前可安装钩子：

```powershell
cd core
uv run python scripts/install_hooks.py
```

## 设计原则

1. **连续性优先**——身份、记忆、关系和承诺必须跨轮次、跨日、跨重启保持一致。
2. **证据优先**——观察、事实、推断和想象分开保存，摘要不能冒充证据。
3. **用户自主权优先**——数据、删除、导出、锁定、Provider 与主动行为都由用户控制。
4. **真实相处优先**——允许沉默、不同意、忘记细节与拥有自己的活动。
5. **能力可替换**——模型、语音、向量库、对象存储与形象都通过适配器接入，不污染领域核心。
6. **先做可验证的最小闭环**——对话、状态、记忆、取消、恢复可靠之后再扩展。

## 文档地图

冲突时按 **产品规格 > 架构约定 > 路线图 > 专题文档 > 实现切片记录** 处理。交付状态只在路线图中维护，其余文档引用链接。

| 顺序 | 文档 | 回答的问题 |
| ---: | --- | --- |
| 1 | [产品规格](docs/spec/desktop-companion-revival.md) | 早空是什么、如何相处、哪些行为不允许 |
| 2 | [架构与技术选型](docs/spec/companion-architecture-v2.md) | 怎么分层、选哪些依赖、如何扩展 |
| 3 | [实施与分发计划](docs/spec/sora-overall-plan.md) | 先做什么、每阶段交付什么、怎样验收 |

更多入口见 [docs/README.md](docs/README.md)。

<details>
<summary>仓库目录结构</summary>

| 路径 | 内容 |
| --- | --- |
| `core/src/sora` | Python Core：领域逻辑、存储、IPC、Gateway |
| `core/scripts` | 构建、评测、e2e 与性能测量脚本 |
| `shell` | Tauri 2 桌面外壳与 Vue 3 界面 |
| `packages/protocol` | IPC schema、fixtures 与生成的 TypeScript 类型 |
| `tests` | pytest 测试与结构门禁 |
| `docs` | 规格、架构约定、路线图与切片记录 |
| `evals` | 记忆质量与规模评测 |
| `installer` | NSIS 安装器骨架 |
| `tools` | Live2D 模型画廊等辅助工具 |

</details>

## 项目状态

可运行基线已成型：Core 对话与记忆闭环、统一认知提交、共同历史、Vault、OneBot 频道、安装与迁移演练、本机性能打磨——均为本机验证，切片记录见 `docs/compose/spec/`。

| 范围 | 状态 |
| --- | --- |
| 对话 / 记忆 / 认知提交 / 关系 | 本机运行，纵向验收进行中 |
| 语音播放链 / 真实形象资产 | 端口与真实调用记录已有，壳内体验未验收 |
| 隐私保险库 | 本机验证通过；真实双机密钥恢复未做 |
| 分发 | 冻结包与 NSIS 本机安装卸载通过；干净 Windows、生产签名、实际更新渠道未做 |
| 长期相处质量 | 已有短时 soak 与测量记录；跨日 / 30 / 90 天真实试用未做 |

文档中的「规则实现」「端口 / 探针」「本地检查记录」只代表各自范围内的证据，任何一项都不等于发布验收。

## 开发约定

- **Provider 环境变量只有一个声明源**：`core/src/sora/provider_env.py`。改完后运行 `scripts/generate_provider_env.py` 重新生成桌面壳注入白名单与设置页表单；两份生成物标注 DO NOT EDIT，有测试拦截任何一面与声明源不一致。
- **新 IPC 命令只加注册表**：写在 `ipc/handlers/<域>.py` 的 `HANDLERS` 里，不在 `handle_command` 里加分支。
- **增删 Python 运行依赖、新增或改名数据表**时，同步更新架构文档对应章节，`test_adr_packages.py` 与 `test_adr_tables.py` 会拦住漂移。
- **密钥类变量**（名称含 KEY、TOKEN、SECRET、PASSWORD）以 DPAPI 当前用户加密写盘；密钥不进数据库、IPC 与日志。
- **临时与测量产物**只放在被忽略的目录（`output/`、`.scratch/`、`artifacts/`），仓库不保存可再生的快照。
- 完成定义、性能测量口径与更多约定见 [AGENTS.md](AGENTS.md)。

---

<p align="center">Zorya Clavigera —— 让陪伴发生在本机，让记忆交还给用户。</p>
