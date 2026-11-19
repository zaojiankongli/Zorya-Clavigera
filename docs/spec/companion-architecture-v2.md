---
feature: companion-architecture-v2
status: selected-for-validation
authority: canonical-architecture-contract
updated: 2026-10-12
revision: v2.2 (implementation alignment, see §0)
platform: windows-x64-first
---

# Sora / 早空：架构与技术选型 v2

[设计总入口](../README.md)定义文档层级与冲突处理规则。

## 0. v2.2 实现核对（2026-10-12）

v2 写于实现之前（2026-09-17）。一个月的实现后，有几条选型被代码事实替代了，
但文档还写着"采用"，后来的作者会照着去引入根本没在用的包。v2.2 只做一件事：
**让本文件描述真实运行的系统**。下表每一行都已对照 `core/pyproject.toml`、
`shell/package.json` 与源码 import 核实；被替代的选型保留原文的备选地位，
并写明回到它的条件。

| 条目 | v2 原文 | 实际（v2.2 起为契约） | 为什么 / 何时重评 |
|---|---|---|---|
| ADR-02 模型运行 | Pydantic AI slim 采用 | 生产路径是自写的 `OpenAICompatibleModel`（httpx，`ports/model.py`）；`pydantic-ai-slim` 降为可选 extra `ai`，仅供 `pydantic-ai-test` profile | 只需要 OpenAI 兼容的流式、工具调用、usage、取消；自写约 230 行可控且无额外依赖树。需要延迟工具/批准恢复的通用实现、或接入非 OpenAI 协议厂商时重评 |
| 迁移 | Alembic | 手写有序迁移：`store/db.py` 的 `MIGRATION_IDS` + `apply_migrations`（单事务、`BEGIN IMMEDIATE`、`schema_migrations` 表），新表经 `register_tables` 声明 | 只有一个 SQLite 文件、只升不降（回滚 = 恢复备份，见 ADR-09）；Alembic 的分支/降级能力用不上。需要多后端或自动差异生成时重评 |
| 调度 | APScheduler 3.x + 内存 job store | `asyncio` 任务循环（`app.py` 的 `_pump_forever` 心跳/快照泵）+ `ProducerRegistry`（`application/producers.py`）；业务日程仍在 SQLite | 当前只有固定周期 tick；没有 cron 表达式或大量独立日程。出现按日历时刻触发的业务日程（提醒、仪式）且需要错过补偿时重评，并保持"业务表是唯一权威" |
| 配置 | pydantic-settings + tomllib/tomlkit | 环境变量 + `<数据根>/config/provider-env.json`（`sora.config`），优先级 环境变量 > 配置文件 > 注册表 | 配置项少且由壳白名单注入；无 TOML 文件 |
| 机密 | keyring | DPAPI current-user 加密后写入磁盘（`{"dpapi": "<b64>"}`，Python/Rust 共用格式，`continuity/vault.py`）；Vault 另用 `cryptography`（AES-GCM/scrypt），可选 `sqlcipher3` | 需要壳（Rust）与 Core（Python）读同一份密钥；DPAPI blob 两侧都能解 |
| OpenAI SDK | `openai` 由适配层使用 | 不依赖 `openai` 包（仅随可选 `pydantic-ai-slim[openai]` 间接安装） | 同 ADR-02 |
| 中文 FTS | jieba 预分词 | 逐字切分：`cognition/store.py::preprocess_chinese` 在每个 CJK 字后插空格，FTS5 `unicode61`；预处理带版本号 | 零依赖、索引与查询两侧天然一致；召回质量由向量与查询改写补。词级短语精度成为评测瓶颈时重评 jieba |
| 前端状态/UI | Pinia + Naive UI | 无 Pinia、无组件库：Vue 组合式函数（`shell/src/composables/useCompanion.ts`）+ 手写组件 + `@lucide/vue` | UI 快照少，组合式函数够用；"UI 不拥有角色状态"的约束不变 |
| 前端测试 | Vitest + Vue Test Utils + Playwright | 只有 Playwright 浏览器 e2e（真实 Core + 真实 WS），无组件单测 | e2e 覆盖主要旅程；出现大量纯 UI 逻辑时加 Vitest |
| §4.1 模块布局 | `domain/ adapters/ self/ ...` | 见修订后的 §4.1（实际包与分层门禁） | — |
| §4.2 单写入协调者 | Core 是 SQLite 唯一写入协调者 | 进程级唯一写入者：只有 Core 进程写库；进程内**没有**统一写队列，各 Store 共享一个 `AsyncEngine`、事务短，由 SQLite WAL + `busy_timeout=5000` 串行化，冲突敏感点（迁移、记忆提交）用 `BEGIN IMMEDIATE` 或局部 `asyncio.Lock` | 单进程、写事务短，目前无 `SQLITE_BUSY` 报告。出现 BUSY 或长写事务时再加进程内写队列 |
| §7 命令分发 | "versioned commands" | `ipc/handlers/<域>.py` 各自导出 `HANDLERS`，`handle_command` 只查表；见 §7 | v2.1 R1 完成 |

防再漂移：`tests/test_architecture_layers.py` 固定 §4.1 的分层方向与"评测代码不在生产
import 路径上"；`tests/test_adr_packages.py` 要求 §3.1 表中标为采用的包都真实声明在
`core/pyproject.toml` 里。改选型时先改本文件，测试会逼你改。

## 1. 决策边界

本次允许调整原技术栈，硬约束是 SQLite 基础存储、可选本地向量、保留 Milvus 扩展。
产品目标仍是持续相处的伴侣：稳定身份、长期记忆、自己的活动、共同经历、关系变化和语音表现。
不以减少模块数量为目标，也不把所有可能的扩展提前安装。

本文件是当前技术契约；[产品规格](desktop-companion-revival.md)定义体验，
[实施路线图](sora-overall-plan.md)定义顺序。旧版总计划已清理，不再作为技术依据。
认知模块不再由本文的几行高层描述代替，详见
[认知架构](cognitive-architecture-v1.md)与[记忆架构 v2](memory-architecture-v2.md)。
二进制资源不全部塞入 SQLite，也不默认运行对象存储服务，详见
[资产存储架构](asset-storage-architecture-v1.md)。
敏感本地数据、备份、锁定和长期容量分别见
[隐私保险库](privacy-vault-v1.md)与[保留容量](retention-capacity-v1.md)。
身体、共处和跨设备身份连续性分别见
[身体与在场](embodiment-presence-v1.md)、
[共同注意与共处](joint-attention-copresence-v1.md)和
[实例身份迁移](instance-continuity-migration-v1.md)。
人格包保留为内容素材，其旧预算、固定话术比例和触发字段不覆盖本文件。

选型状态分为：

- **采用**：作为实现基线，进入锁文件；不代表完整应用已经验证。
- **有条件采用**：有明确原型验收，失败使用指定备选。
- **预留**：定义接口与测试替身，不安装运行依赖。
- **不采用**：当前收益不足，达到列出的条件才重评。

默认边界：Windows x64、单用户、单一活跃角色、云模型可选、本地状态、默认不发送遥测。
Windows ARM64、macOS/Linux 和移动端是后续平台，不承诺同一安装包覆盖。
“本地状态”不等于“模型请求不出机”；云端、远端向量和远端工具分别配置。
初始安装没有启用的 Chat/TTS/ASR/Embedding/Vision/Omni 云 Provider。
内置模板只帮助填写配置，未被用户选择和授权前不得连接网络。

## 2. 核心选型与替代方案

### ADR-01：Python 核心 + Tauri 桌面壳

| 候选 | 决定 | 理由与代价 |
|---|---|---|
| Tauri 2 + Vue 3 + Python | 有条件采用 | Web 表现与 Python 模型生态分离；Rust 只负责平台能力。代价是三套构建工具和 WebView2 回归 |
| Electron + Vue 3 + Python | 首要桌面备选 | Chromium 随应用发布，壳统一 TS；仍需 Python 打包。接受浏览器随包更新和资源成本才改选 |
| PySide6 / Qt | 不作默认 | 适合原生 UI 与 Qt 熟练团队；Live2D Web 路线仍需 Qt WebEngine，不能仅按语言数量判断更简单 |
| 全 TypeScript 核心 | 暂不采用 | 云 API 路线可行，但本项目计划本地语音、embedding 和模型扩展；换语言并不自动消除原生依赖 |

Tauri 的采用条件：目标模型渲染、透明浮窗、音频、混合 DPI 与安装后启动探针通过。
若可复现阻塞在 Tauri 内无法解决，而相同场景在 Electron 通过，再改壳；领域核心与协议不变。
不宣称 Tauri 加上 Python 后总内存必然低于其他路线。[S1][S2]

### ADR-02：Pydantic AI slim 负责模型运行，领域核心负责伴侣

> **v2.2 修订**：生产路径已改为自写 `OpenAICompatibleModel`，Pydantic AI 降为可选测试 profile（见 §0）。
> 下表保留为决策记录；"领域核心负责伴侣、角色类型不依赖框架消息类"的约束不变且仍然成立。

| 候选 | 决定 | 适用边界 |
|---|---|---|
| `pydantic-ai-slim[openai]` | 采用 | 类型化输入输出、工具循环、流式事件、延迟工具与批准恢复；其他 provider extra 按需安装 |
| 直接 SDK + 全自研 tool loop | 备选 | 框架成为具体兼容障碍时替换；不在首版重复实现所有流式、工具与验证逻辑 |
| LangGraph | 预留任务运行器 | 多分支任务需要节点级检查点、重放、复杂人工中断时评估；不让图状态替代角色记忆 |
| LiteLLM / 额外模型代理服务 | 不作首版必需 | 只有大量供应商路由、统一配额或集中网关成为真实需求时引入 |
| CrewAI 等多角色编排 | 不采用为人格骨架 | 当前需要同一个持续角色，不需要多个角色轮流接管她的表达 |

Pydantic AI 的延迟工具可以先结束运行，保存消息历史，再带批准结果开启后续运行。
这不是任意执行位置的自动崩溃恢复；操作日志、批准有效期、幂等与未知结果处理仍由应用负责。
LangGraph 的 checkpoint 与跨线程 store 是另一层能力，不能把两者等同。[S3][S4]

角色相关类型不得依赖 Pydantic AI 的消息内部类。SDK 消息只作为带运行时版本的执行附件保存；
用户消息、角色状态、记忆、承诺、权限是应用自己的数据模型。
不默认加载 Logfire/exporter；遥测和价格元数据联网更新都要经过应用配置，
不能因为框架带有可观测性接口就悄悄开启外发。

### ADR-03：本地模块化单体，而不是首版分布式服务

核心进程内用 `asyncio`，模块通过明确的命令与事件协作。
第一版不安装 Redis、Kafka、Celery、Temporal，不单设独立“情绪服务”或“关系服务”。
需要本地重模型时，才启动可回收的 worker 进程；需要远端服务时，替换 adapter。
SQLite 不放在共享盘供多个机器共同写入。

## 3. 包与版本基线

下表记录 2026-09-16 的候选/实测版本，不把“最新”当兼容性保证。
Python 运行时探针使用 3.12.10；发布时选择同系列经过回归的安全补丁版本。
后端采用 `uv`、`pyproject.toml`、`uv.lock`；前端采用 `pnpm`、`pnpm-lock.yaml`；
Rust 使用 `Cargo.lock` 与构建时固定的 toolchain。禁止三个生态自动漂移到 latest。

### 3.1 核心运行包

| 用途 | 选择 | 状态 / 边界 |
|---|---|---|
v2.2：本表只列真实依赖；"状态"列以 **采用** / **可选** / **未采用** 开头，
`tests/test_adr_packages.py` 据此核对 `core/pyproject.toml`。

| 用途 | 选择 | 状态 / 边界 |
|---|---|---|
| 领域类型与协议 | `pydantic` | 采用。业务对象与传输对象分开 |
| 模型运行 | 自写 OpenAICompatibleModel（基于 `httpx`） | 采用。流式、工具调用、usage、取消；无自动重试（见 §0） |
| 模型运行（测试 profile） | `pydantic-ai-slim` | 可选（extra `ai`）。仅 `pydantic-ai-test` profile 使用 |
| OpenAI 兼容 SDK | `openai` | 未采用。不由 Core 直接依赖 |
| 本地 API | `fastapi`、`uvicorn`、`websockets` | 采用。单 worker，loopback |
| 持久化 | `sqlalchemy`、`aiosqlite` | 采用。只用 Core（`text()` 手写 SQL），不用 ORM 映射 |
| 加密库 | `cryptography` | 采用。Vault 的 AES-GCM / scrypt / HKDF |
| 加密数据库 | `sqlcipher3` | 可选。不在锁文件里，按需安装（见 AGENTS.md） |
| 迁移 | `alembic` | 未采用。手写有序迁移（见 §0） |
| 调度 | `apscheduler` | 未采用。asyncio 任务循环 + ProducerRegistry（见 §0） |
| 配置 | `pydantic-settings`、`tomlkit` | 未采用。环境变量 + provider-env.json（见 §0） |
| 机密 | `keyring` | 未采用。DPAPI 加密后写入磁盘（见 §0） |
| 路径 | `platformdirs` | 采用 |
| 应用 HTTP | `httpx` | 采用 |
| 时区 | `tzdata` | 采用。配合标准库 `zoneinfo`；保存 UTC 与用户时区 |
| 本地向量 | `sqlite-vec` | 可选（extra `vector`）。异步连接加载、KNN、重连与删除已测 |

（v2 原文：Pydantic AI 依赖还包含 `httpx2`、`pydantic-graph`、OpenTelemetry API 等，
"slim"不是零依赖。这也是生产路径改用自写适配器的理由之一。）
不再叠加通用 retry 包：网络重试只由指定一层负责，模型校验重试另设有限次数。
外部副作用工具不得因为网络失败被整个回合盲目重跑。

中文 FTS 用逐字切分（`preprocess_chinese`，带 `PREPROCESS_VERSION`）做索引与查询两侧一致的预处理；
v2 原定的 `jieba` 未采用（见 §0）。正规化和别名规则要版本化。
这不解决语义召回，因此语义检索在 M2 内落地，不再推迟到最后。
文本处理不引入大型 RAG 框架；普通消息、文档内容与屏幕观察分开进入检索。

### 3.2 前端与开发包

| 用途 | 选择 | 决定 |
|---|---|---|
| Node | 24 LTS 系列 | 已查官方发布元数据；按构建镜像锁具体补丁 |
| Vue / 构建 | Vue 3.5、Vite 8、`@vitejs/plugin-vue` | 版本元数据匹配，未做应用构建；M0 固定经过构建的组合 |
| TypeScript | 5.9.3 起步，`vue-tsc` | 不因已有更新主版本就直接切换；先确保 Vue 与插件工具链一致 |
| 状态 | Vue 组合式函数（v2 原定 Pinia，未采用） | 仅 UI 快照、焦点、播放队列；不拥有情绪、记忆或关系状态 |
| UI 组件 | 手写组件 + `@lucide/vue`（v2 原定 Naive UI，未采用） | 角色舞台单独渲染；引入组件库前先在 §0 记录 |
| 内容渲染 | 先纯文本；需要时 `markdown-it` + DOMPurify | 外部内容不交给未处理的 HTML 渲染 |
| 测试 | Playwright（真实 Core + 真实 WS 的浏览器 e2e）；Vitest 未采用 | 原生浮窗/托盘/DPI 另做 Windows 验收 |
| Python 质量 | pytest、pytest-asyncio、Ruff（Pyright 未接入） | 确定性单元测试优先，真实模型评测不作为每次提交必跑 |
| 打包 | PyInstaller 6.22.3 + Tauri NSIS | 后端 onedir，前端/Rust 安装器；Nuitka 只作为有实测依据的备选 |

不根据文档表格直接生成互不兼容的 semver 范围；M0 用实际安装/构建生成锁文件。
本次探针的 `requirements.lock` 只证明一组 Python 依赖，不冒充产品完整锁文件。
#### 3.2.1 壳的 Rust 依赖

Rust 侧的依赖以 `shell/src-tauri/Cargo.toml` 为唯一声明，`Cargo.lock` 锁版本。
下表只列与架构判断有关的那几条；新增依赖时同步改这里。

| 用途 | 选择 | 决定与边界 |
|---|---|---|
| 桌面壳 | `tauri` 2 | 窗口、托盘、进程监督；不做业务逻辑 |
| 序列化 | `serde`、`serde_json` | 与 Core 的 IPC 帧形状逐字对应 |
| 注册表读取 | `winreg` | Provider 环境变量的兜底来源（仅 Windows） |
| 凭据与摘要 | `base64` | Provider 密钥文件的 DPAPI 包装与既有传输格式 |
| 系统调用 | `windows-sys` | 电源、远程桌面、窗口消息、GDI、键盘鼠标输入 |
| 影像编码 | `image`（`png` 特性） | 屏幕抓取按 PNG 编码；只用编码，不用解码 |
| 执行器通道 | `tokio-tungstenite`、`futures-util`、`tokio` | 原生执行器作为客户端连到 Core 的 `/desktop/ws`。手写 WebSocket 握手与帧解析是禁止的做法，因此引入成熟实现；`tokio` 只开 `time` 与 `rt` 两个特性 |

G1 的原生执行器（`shell/src-tauri/src/desktop_executor.rs` 与
`desktop_native.rs`）是引入后三条依赖的唯一消费者。它们不改变 §4.2 的进程分布：
执行器跑在 Tauri 主进程里，仍不保存第二份角色状态，也不运行模型循环。

### 3.3 按需能力包

| 可选能力 | 初始选择 | 默认包是否携带 |
|---|---|---|
| Milvus | `pymilvus`，按目标服务器版本锁定 | 否；有 profile 时安装独立依赖组 |
| 其他模型 | Pydantic AI 对应 provider extra | 否；不预装全部厂商 SDK |
| 本地 embedding | ONNX Runtime + 经中文测试的模型/Tokenizer adapter | 否；模型与推理进程可单独安装 |
| 本地 ASR | `faster-whisper` CPU 模式先验证 | 否；CTranslate2/PyAV/权重单独打包，不默认加 CUDA |
| 云 TTS 模板 | Xiaomi MiMo `mimo-v2.5-tts`，音色 `冰糖` | 内置模板但初始未启用、不内置 Key；当前限时免费，费用状态不能写死 |
| 自定义 TTS | `SpeechSynthesizer` provider profiles | 支持云/本地；统一输出 PCM frame，用户选择与配置 |
| 本地 TTS | `sherpa-onnx` adapter | 否；音质与模型许可按所选权重单独验收 |
| Omni | `VoiceSession` provider profiles | 默认关闭且不预装；用户自行配置 endpoint/model/key |
| VAD | Silero 路线，优先复用语音 worker 的 ONNX runtime | 首版按键说话不需要；自动轮次检测时加入 |
| 外部工具 | 官方 Python `mcp` SDK | 否；X3 接入时固定协议和版本 |
| 网页浏览 | `playwright` 独立工具 worker | 否；浏览器安装不是聊天核心的依赖 |
| 复杂音频编排 | Pipecat 作为后续 `VoiceSession` adapter 候选 | 不与主 Agent 重复拥有对话；多路实时音频需要时再引入 |

`faster-whisper` 支持 CPU/GPU 路线，但 GPU 有独立运行库要求；
不把其转写接口等同于已解决低延迟全双工对话。[S16]
MiMo 模板适配与 Omni 可选会话的详细契约见 [语音架构](voice-architecture-v1.md)。
本地 TTS、Pipecat 和 LiveKit 的支持范围另见 [S17]；首版不为单机语音引入媒体服务器。
模型名称、音色与硬件方案在 M3 用统一中文样本实测后锁定，而不是在此凭印象指定“最好”。

### 3.4 直接读环境变量的开关

Provider 相关的变量（密钥、模型、音色、通道凭据）由 `core/src/sora/provider_env.py` 声明，
并生成设置页表单，见项目约定里的「Provider 配置与生成物」。下面这些不在设置页里，
只能从环境变量或本机配置文件给；`tests/test_documented_switches.py` 两边核对，
新加一个直接读环境变量的开关而不写进这张表会红。

| 变量 | 取值 | 默认 | 作用 |
|---|---|---|---|
| `SORA_DATA_ROOT` | 路径 | 每用户数据目录 | 数据根；测试与多副本靠它隔离 |
| `SORA_DB_KEY` | 十六进制页面密钥 | 无 | 数据库页面密钥，隐私库与明文库都用它判断是否需要钥匙 |
| `SORA_SEALED_BOOT` | `1`/`true`/`yes`/`on` 开，其余关 | 开 | 封印启动：没有钥匙时先起服务、把建库推迟到解锁之后 |
| `SORA_AUTONOMY_ENABLED` | `1`/`true`/`yes`/`on` 开 | 关 | 生活心跳总开关；关时自主循环整个不存在，她只在被叫到时回应 |
| `SORA_SQLITE_VEC` | `1`/`true`/`yes`/`on` 开 | 关 | 向量扩展开关；关掉之后只有词面与时间窗两条检索通道 |
| `SORA_VECTOR_RETRIEVAL` | `1`/`true`/`yes`/`on` 开 | 关 | 向量检索总开关（2026-11-17 陪伴型决定默认关）；关时解析态停发 embedding configured，不构建适配器，记忆走词面+时间窗+结构化断言 |
| `SORA_MEMORY_INJECT` | `1`/`true`/`yes`/`on` 开 | 关 | 回合提示词是否注入当前记忆 provider 的召回内容 |
| `SORA_MEMORY_MIN_CONFIDENCE` | 0 到 1 的浮点数 | `0.45` | 公开知识注入的最低置信度；低于阈值的条目留在记忆里，不进入提示词 |
| `SORA_BILIBILI_COOKIE` | B 站 Cookie 字符串 | 空 | B 站接口请求携带的登录 Cookie；没有它时会员/收费视频按跳过处理并记录原因 |
| `SORA_TEXT_WINDOW_S` | 秒数 | 2.5 | 纯文本回合的开窗秒数；0 关闭 |
| `SORA_ONEBOT_GROUP_ALLOWLIST` | 逗号分隔的群号 | 空（不限制） | 群聊白名单：非空时只处理这些群的事件，其余群的消息与观众池一律丢弃 |
| `SORA_SALIENCE_WEIGHTS` | JSON 对象，键必须是默认权重表里的名字 | 空（用默认权重） | 覆盖显著度权重；未知键或非数字直接报错 |
| `SORA_CADENCE` | `companion` / `stage` | `companion` | 节奏：陪同还是舞台（决定发言上限、冷却与时段划分） |
| `SORA_PACING` | `off`/`0`/`false`/`instant`，`park`/`always`/`deterministic` | 规律节奏 | 回复节奏；`off` 关闭等待，舞台与陪同各有自己的取值 |
| `SORA_AUDIENCE` | 只有 `answer` 算开 | 关 | 她是否回答观众的消息 |
| `SORA_PERCEPTION` | 真值开关 | 关 | 连续抓屏（经审核的动作路径），关闭时没有任何屏幕内容进入上下文 |
| `SORA_SEMANTIC_EXTRACTION` | 非空即开 | 关 | 语义抽取；需要 embedding 与标定过的余弦下限，未标定就不启用 |
| `SORA_PERSONA_PROFILE` | 档案标识 | 默认档案 | 角色档案选择；认不出来时记下降级原因并回到默认 |
| `SORA_INNER_SHARE_MIN_AGE_HOURS` | 小时数 | 代码常量 | 她自己的念头要放多久才允许分享 |
| `SORA_SLOW_NOTICE_S` | 秒数 | 10 | 多慢算慢，用于回合中的提示 |
| `SORA_ADMIN_DIST` | 路径 | 依次探测 | 管理页静态资源目录，开发时指到构建产物 |
| `SORA_NODE` | 路径 | 从 PATH 找 | node 可执行文件位置，供壳构建与门禁使用 |
| `SORA_PNPM` | 路径 | PATH 与 corepack | pnpm 入口，同上 |

下面这些读的是**本机配置文件**（键名与环境变量同名，环境变量优先），设置页里同样没有它们：

| 变量 | 取值 | 默认 | 作用 |
|---|---|---|---|
| `SORA_GATEWAY_ENABLED` | 真值 | 关 | 是否开本地网关（观众与频道接入的入口） |
| `SORA_GATEWAY_PORT` | 端口号 | 18791 | 网关监听端口 |
| `SORA_GATEWAY_TIMEOUT_S` | 秒数 | 60 | 网关等待一次投递的期限 |
| `SORA_GATEWAY_TOKEN` | 字符串 | 空 | 网关自己的接入口令 |
| `SORA_GATEWAY_ALLOWLIST` | JSON 数组 | `[]` | 允许接入的来源 |
| `SORA_AUDIENCE_MEMORY` | 真值 | 关 | 是否记住观众身份（装了群聊适配器之后的一次明确声明） |
| `SORA_CHESS_ENGINE` | 引擎路径 | 空 | 棋类引擎；没配就没有代理，端口整体拒绝 |

**内部与测试专用**（不进上面两张表）：`SORA_PNPM_SHIM_NODE` 与 `SORA_PNPM_SHIM_CJS` 是转发脚本
自己读的两个变量；`SORA_CORE_READY`、`SORA_CONVERSION_CRASH_AT` 只在测试与注入场景里设置；
`SORA_BUDGET_` 是解析预算上限时的前缀；Provider 字段（`SORA_MODEL_PROFILE`、`SORA_VOICE_PROFILE`、
`SORA_VISION_PROFILE`、`SORA_OPENAI_*`、`SORA_ONEBOT_ALLOWED_SENDERS`、`SORA_MIMO_API_KEY` 等）
由 `provider_env.py` 声明并进设置页表单。
## 4. 模块、进程与状态归属

### 4.1 模块布局

v2.2：下面是实际的包结构（v2 原文的 `domain/ adapters/ self/` 从未建立）。
分层从低到高；**只允许向同层或更低层 import**，由 `tests/test_architecture_layers.py`
静态检查（含函数内延迟 import，不含 `if TYPE_CHECKING:`）。例外写在该测试的
`ALLOWED_UPWARD` 里并附理由，只减不增。

```text
core/src/sora/
  # L0 基础
  config.py  protocol/  vector_math.py  scratch.py  subproc.py
  # L1 基础设施（端口与存储）
  ports/        model, embedding, voice, omni, decision, clock 等端口及其 adapter
  store/        engine/迁移（db.py）、备份、对象仓、向量、sqlcipher 驱动
  continuity/   vault（DPAPI/AES-GCM）、lineage、migration
  # L2 领域
  cognition/    事实、检索、情绪、关系、反思、世界学习、模拟
  memory/       MemoryPort、native 与 independent 两套 provider、十维作用域、图与迁移
  presence/     表现、时间仪式、她的生活、needs
  inner/        内在生活、共同文化
  persona/      人格内容包与组装
  gateway/      外部渠道网关（HTTP loopback 入口 + adapters/ 原生平台适配器）
  # L3 应用服务
  capability/   能力目录、模型面、工具注册表、技能
  application/  对话、活动/步骤、自主、生产者、共同项目、onboarding、vault 服务
  # L4 回合编排
  runtime/      RunController、prompt 贡献者、上下文预算、history 视图、计时
  # L5 传输
  ipc/          server.py（WS/鉴权/查表分发）+ handlers/<域>.py（每域一个 HANDLERS 表）
  # L6 组合根
  app.py  __main__.py
  # 离线工具（不在任何层，生产代码不得 import）
  evaluation*.py  quality_diagnostics.py  reporting.py  performance.py  **/*_eval.py
shell/
  src-tauri/       process supervision, windows, tray, native capabilities
  src/             views, composables, audio capture/playback, avatar adapter
packages/protocol/ generated TS types/schema fixtures
tests/             unit, contracts, integration, evaluation scenarios
```

领域层不 import FastAPI、Pydantic AI、Milvus 或 Tauri。无需为每张表建立一个抽象仓储，
只在可替换基础设施边界定义端口；内部简单业务直接使用本地应用服务。
离线评测模块放在包内是为了脚本与测试方便，但必须从 `sora.__main__` 不可达，
这样冻结的 Core 不携带评测数据，生产代码也不会开始依赖评测夹具（同一测试检查）。

### 4.2 进程分布

| 进程/组件 | 拥有的职责 | 不承担的职责 |
|---|---|---|
| Tauri 主进程 | 窗口/托盘、单实例、启动退出、原生工具入口、安装更新 | 不保存第二份关系状态，不运行模型循环 |
| 主窗与浮窗 WebView | 展示同一核心快照；音频录制/播放由一个指定窗口持有 | 不各自创建后台生活，不重复播放音频 |
| Python Core | 角色状态、对话、活动、调度；唯一写 SQLite 的进程 | 不在事件循环执行重推理或长时间阻塞 IO |
| 可选模型 worker | 本地 embedding/ASR/TTS 等 CPU/GPU 工作，可按需卸载 | 不直接修改角色主库 |
| 可选工具 worker | 浏览器或第三方工具隔离与超时 | 不绕过核心授权，不把进程隔离称为完整安全沙箱 |
| 远端 Milvus/模型 | 通过 adapter 提供单项能力 | 不成为 SQLite 之外的角色事实权威 |

一个用户交互回合拥有角色发言权；背景任务可以并行读取快照、提出候选变更。
提交时检查 `state_revision` 与来源事件；过期结论重算或丢弃。
状态写事务很短，不能等 LLM 返回时一直持有 SQLite 事务。
v2.2：进程内没有统一写队列。各 Store 共享一个 `AsyncEngine`，写入由 SQLite WAL 与
`busy_timeout=5000` 串行化；迁移与记忆提交等冲突敏感点用 `BEGIN IMMEDIATE` 或局部
`asyncio.Lock`。"写事务短"因此是正确性前提而非优化：一旦出现 `SQLITE_BUSY` 或长写事务，
先加进程内写队列，再谈其他手段。
队列有容量限制，后台任务有并发上限；语音和用户打断优先于反思与索引重建。

### 4.3 四类状态

1. **角色状态**：身份/偏好、当前关注点、心境/情绪原因、关系约定、活动进度；SQLite 权威。
2. **执行状态**：run、模型消息附件、工具批准、取消/超时、任务结果；可恢复但不作为人格。
3. **检索状态**：FTS、embedding 缓存、向量索引、同步游标；可重建。
4. **表现状态**：正在听/思考/说话、动画与音频队列；断连后从核心重新同步。

不是所有事件都用于完整事件溯源。主库保存当前快照与有界变更日志；
已经完成的外部工具不能通过“重放角色事件”再次执行。

## 5. SQLite、向量与 Milvus

### ADR-04：SQLite 永远是当前单机产品的事实库

`state.db`：消息、事件、记忆、身份偏好、关系约定、共同活动、任务与审计。
本地向量放 `indexes/<space_id>/vectors.db`，删除该目录只影响召回速度/质量，不丢失角色。

表组（v2.2 起与实际 schema 绑定：第三列由 `tests/test_adr_tables.py` 对照一次全新迁移出的库
核对——列出的表必须存在、库里每张表都必须出现在第三列、"未建"行的原建议表名必须不存在）：

| 原建议表组 | 目的 | 实际 |
|---|---|---|
| messages, events | 原始 Evidence，事件时间/写入时间、来源、证据范围、可靠性 | `conversations`, `messages`, `events`, `evidence_events`, `interaction_evidence` |
| companion_state, state_changes | 当前状态版本、有来源的增量 | 按域分开：`cognitive_state`（全局修订号）+ `commit_traces`、`mood_state`、`emotion_episodes`、`relationship_state`/`relationship_events`、`self_identity`/`self_narrative_events`、`identity_versions`/`identity_drifts` |
| memory_* | Episode、Appraisal、Assertion、Intention、Procedure、Link、Access、Trace | `assertions`, `assertion_sources`, `assertion_salience`, `assertion_fts`, `assertion_search`（FTS5）, `confidence_claims`, `episodes`, `episode_evidence`, `appraisals`, `prospective_intentions`, `entities`, `entity_aliases`, `working_memory`, `attention_focus`, `reflections`, `memory_context_state`, `memory_retrieval_traces`, `assertion_retrieval_stats`, `memory_scope_map`（记忆作用域映射，2026-11-18 补）, `native_memory_suppressions`（native provider 的抑制主题，2026-11-18 补） |
| commitments, relationship_agreements | 约定内容、触发情境、是否完成、协商历史 | `relationship_agreements`；承诺并入 `prospective_intentions` |
| activities, shared_projects, artifacts | 目标、进度、双方贡献、产物、未决问题、分歧 | `shared_projects`, `project_artifacts`, `project_contributions`, `project_questions`, `project_decisions`, `project_disagreements`, `project_next_steps`, `companion_project_consents`, `activity_steps`, `activity_attempts`, `activity_budget_entries`, `shared_activities`, `shared_activity_contributions`, `goals`, `goal_steps`, `initiative_candidates`, `autonomy_config_events` |
| body_state, joint_sessions, copresence_sessions | 唯一身体状态、共同注意与共处会话 | `companion_life_state`（作息/可用性）, `life_day_events`（她一天的事实记录）, `companion_curiosity`（她想知道的事，队列）, `life_activities`, `companion_needs`, `joint_attention_sessions`, `joint_ack_evidence`, `copresence_sessions` |
| temporal_landmarks, rituals, experienced_intervals | 叙事时间、仪式与真实运行经历 | `temporal_landmarks`, `rituals`, `ritual_occurrences`, `experienced_intervals` |
| capabilities, skills, competence_profiles | 可用能力、技能版本与验证证据 | `capabilities`, `competence_profiles`, `skill_trials`；技能正文是文件（`<数据根>/skills/`），不入库 |
| lineage, instances, branches, writer_state | 身份谱系、设备实例、分叉与写入权 | 未建：谱系/实例/分支/写入纪元是 `app_meta` 中 `lineage.` 前缀的键（`LineageRegistry`），随备份一起走 |
| inner_life, culture_items, play_sessions | 私密内在活动、共同文化和游戏 | `inner_thoughts`, `share_decisions`, `culture_items`, `play_sessions`, `play_branches`, `simulations`, `simulation_branches`, `diary_entries`（她自己的日记，一天一篇；ADR 未预见，2026-10-22 补） |
| interests, world_claim_reviews, viewpoints | 外部学习、兴趣队列、观点及反方 | `interests`, `world_claims`, `viewpoints`, `companion_interests`（她自己的兴趣）, `share_learning_tasks`（B站分享学习任务，2026-11-19 补）, `knowledge_candidates`（知识候选与审核状态，2026-11-19 补） |
| runs, tool_operations, approvals | 应用 run ID、操作键、批准范围、结果状态 | `runs`, `tool_operations`（批准 = `state='proposed'`，无单独表） |
| schedule_definitions, job_occurrences | 业务日程与唯一触发记录 | 未建：调度是 asyncio 循环 + ProducerRegistry（§0），没有持久化作业表 |
| embedding_spaces, embedding_cache | 模型修订、维度、距离度量、预处理版本、标准 float32 BLOB | `embedding_spaces`, `embedding_cache` |
| index_outbox, index_progress, deletion_tombstones | 派生索引同步、迁移与删除收敛 | `index_outbox`, `index_progress`, `memory_tombstones`（§5.2 的墓碑；索引入队与重建都查它） |
| assets, asset_references, object_operations | 本地对象元数据、所有者引用和跨文件/DB恢复状态 | `assets`, `asset_references`, `asset_variants`, `object_operations` |
| （ADR 未预见） | 观众识别：来过几次、怎么称呼，不含任何一条留言内容 | `audience_identities`（G7；默认关，只存计数与显示名） |
| （ADR 未预见） | 曲库：歌词时间轴与伴奏引用（伴奏字节在对象仓） | `songs`（G4） |
| （ADR 未预见） | 关怀与保留策略 | `care_preferences`, `care_resources`, `retention_policies`, `retention_actions` |
| （基础设施） | 迁移账本与键值元数据 | `schema_migrations`, `app_meta` |

独立记忆 provider（`SORA_MEMORY_PROVIDER=independent`）使用独立数据库 `memory-independent.db`，其表（`memory_events`、`memory_items`、`memory_versions`、`memory_embeddings`、`memory_traces`、`memory_quality_metrics`、`memory_short_term`、`memory_consolidation_queue`、`memory_conflicts`、`memory_people`、`memory_shared_events`、`memory_narratives`、`memory_suppressions`、`memory_forget_queue`）由 provider 自建，不进入 `state.db` 的迁移清单；备份与恢复需要同时覆盖该文件（2026-11-18）。

SQLite 启用 `foreign_keys`、合理 `busy_timeout`，通过测试选择 WAL/checkpoint 策略；
单写入协调者不等于只允许一个读取连接。备份使用 SQLite backup API 或受控一致性快照，
不能在 WAL 活跃时只复制一个 `.db` 文件。[S5]

SQLite 保存结构化事实与资产元数据；较大二进制使用本地内容寻址文件仓。
MinIO/S3 是可选 `ObjectStore` adapter，不进入基础安装，也不成为角色事实权威。

### ADR-05：本地默认 sqlite-vec，但功能可以完全关闭

| 方案 | 决策与说明 |
|---|---|
| SQLite + FTS5，无向量 | 必须可用的基础与故障降级路径；明确告知语义召回未启用 |
| `asg017/sqlite-vec` / Python `sqlite-vec` | 优先本地 adapter；0.1.9 Win x64 已做最小运行验证，pre-v1 必须锁版本 |
| `sqliteai/sqlite-vector` / Python `sqliteai-vector` | 本地备选；1.1.2 元数据为 Apache-2.0；不要误装另一个 `sqlite-vector` 同名包 |
| 远端 Milvus | 正式预留，M2 契约稳定后走 X1 真实 adapter，不改角色/检索调用方 |
| Milvus Lite | 不随基础包分发；当前源码与旧官网的 Windows 支持说明不同，不能沿用“一概不支持”结论 |

sqlite-vec 使用每连接加载的扩展；SQLAlchemy asyncio 通过连接事件桥接到驱动加载，
加载后关闭扩展加载开关，路径来自受信资源清单。迁移和重连也执行同一策略。
sqliteai-vector 另有每连接初始化及量化索引刷新规则，不能仅换 import 当作同一实现。[S6][S7]

向量扩展不生成 embedding。首次选择 embedding provider 后才建立对应空间；
未下载本地模型且未配置云 embedding 时，保持 FTS 可用，不偷偷发送文本给其他供应商。

### 5.1 VectorIndex 契约

```text
IndexTarget = (profile_id, space_id, generation)
ensure_space(target, space_spec) -> capabilities
upsert(target, records[id, revision, vector, filter_fields])
delete(target, ids)
search(target, query_vector, top_k, filter_spec) -> hits
health(target) -> availability, index_generation
drop_space(target)
```

`space_spec` 至少包含模型 ID 与修订、维度、距离、归一化、切块与预处理版本。
`profile_id` 区分本地/远端具体实例，`generation` 区分同一模型空间的活动和影子索引。
应用的 `index_progress` 按整个 IndexTarget 保存已确认游标；不把后端健康检查当成同步完成证明。
`Hit` 返回 `memory_id, source_revision, raw_score, metric`；不返回权威正文。
过滤只支持声明过的领域字段与操作符；adapter 将其翻译成各家查询，业务层不拼 Milvus 表达式。
不假定不同后端的分数可直接相加。混合检索先各取候选，再用名次融合和业务规则排序。
业务 `RankingSignal` 必须排在来源/删除/时序/精确性过滤和融合相关性之后；显式 salience 仅用于已许可候选间的次级排序，不与 confidence 或 cosine 合成原始加权分，也不能增加候选。
业务 rank signal 是可注入的独立维度，必须排在来源/删除/时序/精确性和相关性策略之后；显式 salience 只能打破融合相关性名次，不与置信度或 cosine 混成一个分数，也不能增加策略未许可的候选。

标准契约测试覆盖建空间、幂等 upsert、同 ID 更新、删除、过滤、维度错误与超时；
不能只用能返回结果的 mock 证明 Milvus 已支持。

### 5.2 写入、检索与迁移

1. 消息/事实与 FTS 在同一 SQLite 事务提交，同时写入 outbox。
2. 后台生成 embedding，只有来源 revision 仍有效才保存缓存与排队索引操作。
3. adapter 按空间和记录维持写入顺序、幂等键与重试边界；同步结果更新游标。
4. FTS/向量命中都回查 SQLite 的当前版本、删除状态和访问范围，再提供给模型。
5. 必须记住的称呼、当下约定、正在做的事情单独装入上下文，不依赖语义搜索偶然命中。

换向量库：建影子索引 -> 从缓存回填 -> 追平 outbox -> 固定测试集核对 ->
一次本地事务切换活动 generation -> 保留可回退索引，随后清理。
回填从一致性快照和 outbox 水位开始；活动与构建中的 generation 分别消费增量，
所有目标确认之前不清理仍需回放的 outbox。切换时短暂串行化写入并校验最终水位，
确保回填期间的新建、更新和删除没有漏掉；不能只比较两边记录总数。
换 embedding 模型/维度时新建空间并重新编码，旧空间不能混用新向量。

删除时同时处理正文、FTS、缓存、来源相连的派生记忆，并记录不含正文的墓碑与远端删除任务。
检索立即以 SQLite 过滤失效项；远端删除未确认时显示待同步，不宣称远端已经擦除。
迟到生成/索引任务必须检查墓碑，避免删除后重新写回。
备份恢复会恢复旧数据，因此恢复时说明快照日期并处理删除记录，不把逻辑删除宣传为物理安全擦除。

“忘记”与“删除原始记录”明确区分：前者默认将相关来源片段排除出后续上下文和再次抽取，
可以保留仅供用户查看的本地历史；后者同时清除选定来源正文。界面显示本次影响范围。
两者都递增 `context_revision`，中止使用旧上下文的生成/语音，作废尚未执行的相关批准，
清理含已失效内容的 SDK 恢复附件，并从允许使用的消息重新建立上下文。
不能把保存的 `all_messages` 原样恢复后再次读回已遗忘内容；已执行工具不因重建而重跑。
不可安全局部清理的摘要/附件整体失效后重建。旧历史被排除后不自动重新抽取，
除非用户以后重新明确提供该信息；备份中的副本受单独的保留/清理策略管理。

### 5.3 Milvus 扩展

通过 `pymilvus` 连接显式配置的 server/collection/profile，客户端与服务器版本成对测试。[S8]
首个 adapter 若使用同步客户端，调用放在有界线程执行器并设截止时间，
不能在 Core 的 asyncio 线程里等待 gRPC；异步客户端须单独通过同一契约测试。
`state.db` 不迁到 Milvus；只同步选定记录的向量、ID、版本和最少过滤字段。
远端不可用时不阻断聊天、角色状态或本地 FTS；首次启用明确显示出机的数据类型。
后端的一致性选项不能替代 SQLite 与索引之间的 outbox 协议。
未来多设备写入需要单独的同步/冲突设计，不靠“接了 Milvus”自动实现。

## 6. 模型、任务与扩展

### 6.1 模型路由

定义 `ConversationModel`、`ExtractionModel`、`EmbeddingProvider`、`VisionProvider`、
`SpeechRecognizer`、`SpeechSynthesizer`、`VoiceSession`，不做一个声称支持全部能力的万能 provider。

模型 profile 声明文本/工具/结构化/视觉/音频能力、上下文限制、重试/超时与预算。
首个对话 profile 固定模型版本与人格参数；后台抽取可以用另一模型，但不能接管角色语气。
OpenAI 兼容地址只承诺通过适配测试的能力，不由 `base_url` 推断完整兼容。
新增厂商先测试最小聊天、工具循环、错误类型、取消、流式与用量缺失情况。

预算分用户对话、后台反思、语音与 embedding，先限制无收益后台运行。
主对话失败在状态层可见；不能靠让角色突然冷淡来隐藏错误或账单限制。
未配置某个模型或没有权限时，相关动作排队/跳过，而非自动切换其他外发服务。

### 6.2 工具执行与恢复

所有工具有注册 schema、风险、超时、幂等性及取消语义。
状态：`proposed -> awaiting_approval -> running -> succeeded/failed/cancelled/unknown`。
模型输出是提议，核心决定是否允许；用户批准绑定规范化参数摘要、操作 ID 和有效期。

Pydantic AI 暂停后的 SDK run ID 与恢复 run ID 可以不同，
用应用 `operation_id` / `conversation_id` 串联，不强行复用 SDK 的 run ID。[S3]
批准结果与工具操作转换通过唯一键/条件更新保证只领取一次。
断电发生在外部执行完成、结果尚未记录之间时，操作标为 `unknown`；
可查询外部结果的先核对，不可核对的交给用户确认，不承诺跨系统 exactly-once。

需要节点级自动恢复时，在 `TaskRunner` 端口后换 LangGraph 等运行器，
只迁移执行附件，不迁移人格和事实表。

### 6.3 扩展边界

| 端口 | 首版 | 将来替换 | 契约重点 |
|---|---|---|---|
| `VectorIndex` | Disabled / sqlite-vec | Milvus、其他本地索引 | 空间、版本、过滤、删除、距离语义 |
| `EmbeddingProvider` | 显式配置的云或本地 adapter | 其他模型/ONNX worker | 维度、模型修订、批处理与缓存 |
| `ConversationModel` | Pydantic AI adapter | 原生 SDK adapter | 流式事件、工具、取消、用量 |
| `TaskRunner` | 轻量应用任务 + 延迟工具 | LangGraph / durable engine | 操作日志、恢复、幂等 |
| `SpeechSynthesizer` | Disabled，用户选择 profile | MiMo 模板、自定义云 TTS、sherpa-onnx | 文本不变、音色/风格、PCM 流、取消 |
| `VoiceSession` | chained voice | 用户配置的 Omni、Pipecat | 同一角色状态、能力探针、轮次与打断 |
| `AvatarRenderer` | Live2D adapter | VRM/Three.js、静态角色 | 语义动作、口型、资源释放 |
| `BodySurface` | 主窗/浮窗单一 primary view | 新表现载体 | desired presentation、shell ack、lease、取消 |
| `PresenceSource` | 手动状态/空闲信号 | 应用类别、用户主动分享屏幕 | 来源、有效期、是否是推断 |
| `ToolProvider` | 内建工具 | MCP / 独立 worker | schema、权限、运行上下文 |
| `CapabilityRegistry` | 内建能力 manifest | MCP、独立 Worker | 版本、权限、验证、可用性 |
| `LineageStore` | 单机 active writer | 未来同步/迁移协调 | instance、branch、handoff、fork detection |

首版使用内建 adapter 注册表与配置选择，不扫描用户目录并自动执行任意 Python 插件。
冻结运行时不能假定支持现场 `pip install`；可选组件采用构建时 extras 或独立 worker 包。
内容包是数据，代码插件是程序，两者分开。manifest 包含 ID、API 版本、运行平台、
入口、能力、资源哈希与所需权限；元数据声明不是安全沙箱。
只先定义已知边界，不设计通用插件市场、任意脚本语言或万能数据库接口。

## 7. IPC 与生命周期

### ADR-06：保留 loopback WS，不为未来手机先建公网网关

FastAPI + Uvicorn 单进程、单 worker，绑定 `127.0.0.1` 动态端口。
壳通过受控启动通道获取地址，传入每次启动令牌；没有认证前不发送快照、不接受业务命令。
浏览器来源明确允许，令牌不放 URL/日志。正常运行不启用开发 reload。
stdio 只用于启动握手或 worker 控制，日志单独输出，避免协议和日志混流。
当前 Core 的 stdout 仅输出 READY，Uvicorn access/error 日志均走 stderr；
握手后壳不再读取 stdout 时，健康检查不得因写日志产生管道错误。

协议最少字段：

```json
{
  "v": 1,
  "revision": 0,
  "type": "conversation.delta",
  "id": "event-uuid",
  "reply_to": null,
  "conversation_id": "conversation-uuid",
  "run_id": "application-run-uuid",
  "seq": 7,
  "state_revision": 12,
  "payload": {}
}
```

命令 `id` 必须为 UUID。直接应答（包括认证应答和业务错误）的 `reply_to`
填写对应命令的 `id`；广播、delta 等非直接应答事件为空。壳以 `reply_to` 关联请求，
不能只按事件类型匹配，以免并发同类型命令串答；请求结束、超时或断线时释放等待监听器。
`reply_to` 是可选兼容字段，新壳与同包 Core 一起升级；当前不承诺新壳与缺少该字段的旧 Core 混用。

持久事件有可恢复游标；文本 delta 的序号按 run 排序，不假装所有 token 都是永久领域事件。

原生通道（SnowLuma/OneBot v11，QQ 官方机器人适配器已于 2026-11-17 移除）与这条壳—Core 的 WS 是
**两个不同的接入面**：前者在网关 HTTP 服务上另开 `/onebot/ws`，由
SnowLuma 的 wsClient 主动连入；鉴权沿用 OneBot 标准的
`Authorization: Bearer <token>` 头，令牌同样不进 URL/日志/IPC，只接受
loopback 来源，默认不启用。壳—Core 的首条 `auth` 消息与 `reply_to` 关联
规则不变；OneBot 事件进入同一个 Core 的 claim/运行时，不另建记忆或
情绪状态。QQ 协议实现由 SnowLuma 承担，Core 不复制第二套 QQ 协议。
断连后先拿权威快照和已完成消息，再恢复支持的事件游标；
无法续传的生成标记 interrupted，不能把缺失 token 拼成完整回复。
`cancel`、批准、快照同步、二进制音频各有协议；不把 PCM 大块音频塞进 JSON 文本事件。

Pydantic JSON Schema 生成前端类型与 fixtures；`v` 为主版本，`revision` 为兼容修订。
未知主版本拒绝，新增可选字段按握手能力位协商，不把新增必填字段当兼容变更。
壳负责单实例与子进程；关窗口进托盘，显式退出才结束核心。
更新前停止新任务、取消可取消工作、记录未完成状态、关闭数据库，再退出子进程。
休眠恢复时重建日程，合并过期后台任务，不逐分钟补跑 LLM。
真实工具没有运行就不记为完成；虚拟精力/作息可以根据经过时间重算。

v2.2：调度是 `asyncio` 任务循环，没有 APScheduler。`app.py` 启动心跳（自主开启时）与
生活快照泵两个周期任务（`_pump_forever`），心跳遍历 `ProducerRegistry` 中的生产者；
单个生产者异常不中断 tick。业务日程仍以 SQLite 为唯一权威。
将来出现按日历时刻触发的日程时，原方案仍是首选：从业务表重建 job，每次触发用
`(schedule_id, scheduled_at)` 唯一键去重，区分提醒过期、后台合并和必须提示的遗漏，
避免持久 job store 与业务表两套权威。[S9]

命令分发（v2.1 R1，2026-10-12 完成）：每个域一个 `ipc/handlers/<域>.py`，导出
`HANDLERS: dict[CommandType, handler]`；`server.handle_command` 只做协议版本检查与查表，
两个域声明同一命令时启动即失败。新命令 = 在所属域的表里加一项；
`tests/test_ipc_dispatch.py` 要求每个 `CommandType` 都有处理器，且 `handle_command`
里不再出现按类型分支。

### ADR-06a：管理端由 Core 在 loopback 托管

管理端是浏览器打开的独立网页，与 Tauri 交互端分开部署。Core 在同一 loopback HTTP
服务上托管 `admin.html` 与 `assets/`，并以同源、回环来源为条件提供 `GET /admin/session`；
ws 鉴权令牌经该端点的响应体交付，带 `Cache-Control: no-store`，不进 URL、不进日志，
不建公网网关。页面从 `window.location` 自取主机名与端口，用同一令牌按 ADR-06 的首条
`auth` 消息接入 WS。交互端只留聊天，靠 `core_status` 的 `ready.port` 打开 `/admin`；
管理端产物来自 `pnpm build` 生成的 `shell/dist`，产物缺失时返回 `admin_not_built`。
Provider 配置经同源 `/admin/provider-config` 读写数据根下同一份 `provider-env.json`：
密钥以当前用户 DPAPI 加密，形状与 Tauri 壳的 `write_provider_env` 一致；保存后
`/admin/restart` 让 Core 优雅退出，壳重新拉起并按白名单注入新配置。交互端与
管理端因此共用一份本机配置，浏览器里写入的值在桌面端生效。

## 8. 语音与角色表现

### ADR-07：MiMo TTS 默认，Omni 自配置，两者共享同一角色核心

M3 链式路线：按键录音 -> ASR -> 同一对话核心 -> 分句 TTS -> 播放与口型。
音频事件带 `utterance_id`、序号、采样率、格式和时间戳；
打断时取消生成/TTS、清空播放器队列，后到的旧 utterance 数据不再播放。
初始 TTS 为 Disabled。应用提供 Xiaomi MiMo `mimo-v2.5-tts` + `冰糖`模板，
用户主动选择并提供自己的 API Key 后才创建 profile 和调用。
MiMo 当前标注为限时免费，应用显示核查日期，不承诺永久免费。
默认关闭目标文本润色，语音服务只能表演已经确定的角色文本，不能擅自改台词。[S18]

链式与 Omni 实时语音都放在接口后；Omni 没有免费默认方案时不配置、不连接、不下载。
用户自定义 Omni profile 后，必须先通过音频、转录、打断、工具等能力探针。
不能让 Omni 另持有一套未经同步的记忆与人格，也不能绕过 Core 的工具批准。

先用一个配置明确的 ASR profile 和 MiMo TTS profile 完成链路，不强行要求聊天网关支持音频。
本地能力作为独立包。音色、中文自然度、短句停顿和尾音通过试听选择，
没有用户目标音色与目标硬件数据前不作“最佳模型”的结论。
自动 VAD、回声消除、设备切换、边听边说是后续明确验收项，不由按键原型自动覆盖。
完整 profile、音频 frame、费用、隐私、音色克隆与 Omni 生命周期见
[语音架构 v1](voice-architecture-v1.md)。

### ADR-08：优先官方 Cubism Web SDK + 薄渲染 adapter

旧计划中的“pixi + live2d”不再作为未定版本的默认组合。
先核对模型格式、导出版本与可用动作；采用同一发布的 Core/Framework/shaders，
由 Vue 组件管理 canvas 生命周期，adapter 提供 load/expression/motion/lipSync/dispose。
旧格式不兼容时用可授权的测试模型验证现代路线，不为了旧资产拖住全部架构。[S10]

Pixi 只有在确实需要复杂 2D 场景组合且封装/模型回归通过时加入；
主窗与浮窗共享语义状态，不强求跨 WebView 共享同一个 GPU 实例。
隐藏视图停止渲染，主窗默认不重复加载第二个角色舞台。
音频播放只有一个 owner。窗口透明、点击穿透和模型命中测试分别验收。
SDK、封装和模型素材分别登记来源与许可；不把一个 MIT 封装的许可等同于所有资产许可。

## 9. 安装、更新和分发

### ADR-09：PyInstaller onedir + NSIS，模型与程序分包

| 包层 | 内容 | 更新方式 |
|---|---|---|
| 基础应用 | 壳、Web UI、冻结 Python 核心、必要 DLL | 首期按同一应用版本整体安装/升级 |
| 本地检索组件 | sqlite-vec 扩展与 adapter，或禁用 | 基础发行构建可含扩展，但功能默认由配置选择 |
| 可选推理组件 | ASR/TTS/embedding worker 与运行库 | 独立兼容版本，不默认附带 GPU 运行库 |
| 角色/模型资源 | Live2D、声音与 embedding 权重 | manifest + 哈希 + 原子安装，不随每次代码更新重下 |
| 用户数据 | 数据库、偏好、作品、日志 | 永不写入安装目录；卸载是否删除单独询问 |

PyInstaller onedir 保持依赖目录便于排错；onefile 会引入运行前解包，不作默认。
用 `bundle.resources` 保留完整 Python 目录并由 Rust 启动，或者正确布局 externalBin 及依赖，
不能只复制可执行文件；动态 DLL 与 provider 插件通过 hooks 显式收集。[S11][S12]

采用 Windows 当前用户 NSIS 包；WebView2 缺失时在线 bootstrapper，另提供离线安装方案。
应用自身有离线资源不代表云模型能离线对话；网络能力与安装能力分开说明。[S13]

启动传入数据目录、资源目录、端口/令牌配置；路径全部绝对化，不能依赖当前工作目录。
主数据默认 `%LOCALAPPDATA%\Sora\data`，缓存 `%LOCALAPPDATA%\Sora\cache`，
日志 `%LOCALAPPDATA%\Sora\logs`，凭据进系统 keyring。
壳选定数据根并传给 Python；不让两边各猜 `.sora`、`.companion` 或平台默认目录。
支持用户迁移数据目录，但首次版本不做网络盘多机共用数据库。

原生程序由壳隐藏控制台；需要 stdio 握手时不以 `--windowed` 破坏标准流。
托盘退出和更新时等待子进程结束，处理资源占用；崩溃拉起使用有上限的退避，避免无限重启。

Tauri updater 签名和 Windows 程序/安装器签名是两套流程，不互相替代。[S14]
公测前才接发布渠道/签名密钥；证书、托管和模型费用不在本轮自动购买。
升级前做一致性备份，验证 schema 可升级；代码回滚遇到不兼容 schema 时恢复备份并说明时间点，
不能仅回退 EXE 却让它读取无法理解的新数据库。
未来 schema 版本禁止旧核心自动打开写入。

## 10. 伴侣功能对架构的约束

- 记忆不只有检索文本：事实、共同事件、未完成约定和看法变化各自有来源与版本。
- 记忆使用证据层、主观记忆层、巩固知识层和工作记忆层；详细契约不由向量库决定。
- 情绪保存触发原因和衰减规则；PAD/标签服务表达，不由标签反过来编造经历。
- 活动有目标、进度、结果和继续条件；日记引用实际或明确虚拟的活动，不生成用户的伪观察。
- 共同项目保存双方贡献、版本与未决问题；暂停后继续，而不是每轮重新生成一件新事。
- 关系变化优先改变相处方式和约定；称呼/语气是结果，不用轮数直接授权行动。
- 主动候选有原因、相关经历、有效期与打扰判断；发送前重新检查用户是否已进入对话。
- 自主生活采用规则更新 + 有限模型决策，不做全天无限思考循环。
- 背景成长先更新可回退的偏好/策略，不允许角色自行修改安全代码或安装新插件。
- 认知提交的来源校验缓存以**单个写事务**为寿命边界：成员级、失败不缓存、
  事务结束必弃；跨事务的遗忘语义永远由下一事务的重验保证，缓存不得跨事务
  存活（`validation_scope` 契约，2026-10-10）。
- 被打断步骤的痕迹（被拒草稿、超时截断的半截生成）与终态**同事务**写入数据库，
  读面对失效来源 fail-closed：只返回种类、不返回内容；痕迹不是续跑点，
  也不得喂回模型当成功产物（step checkpoint 契约，2026-10-10）。
- 检索粒度错配在**表现层**诚实标注：事实照常返回、限定语进模型上下文，
  资格门不假装精确、也不用拒答藏掉真事实；粒度级别只由封闭声明表识别，
  不做地名志推断（granularity 契约，2026-10-10）。

这些是领域能力，不交给模型框架的默认 memory 或 provider 会话缓存代管。

## 11. 验证、测量与改选条件

### 11.1 本轮已验证

在 Windows 11 x64、Python 3.12.10、SQLite 3.49.1 的独立 uv 环境：

- 核心依赖安装；Pydantic AI TestModel 类型输出和文本流。
- 工具需批准时未执行；序列化消息后在新 Agent 实例恢复并执行一次。
- SQLAlchemy + aiosqlite 的 WAL、FTS5 与查询。
- APScheduler 的 asyncio 配置；FastAPI 进程内 WebSocket 往返。
- sqlite-vec 异步连接加载、cosine KNN、连接池销毁后重新加载、删除后查询。

没有付费模型调用，没有下载语音/embedding 模型。
原始探针和临时依赖锁属于设计阶段过程材料，已从项目目录清理；本节只保留已记录的验证结论。
sqlite-vec 的最小 PyInstaller onedir EXE 也已构建并在本机运行通过；
首次缺少动态驱动的失败与修正见 [验证记录](stack-verification-20260916.md)。
以上不能证明完整 Core、Tauri 安装包或干净机器已验证。

### 11.2 M0 必须补测

真实端口认证/重连/取消、批准进程崩溃恢复、Alembic 升级与备份恢复、
Live2D 真实资源、目标机音频、中文/空格路径、无 Python 干净 Windows、安装与卸载。
Milvus 的真实服务器与契约测试属于 **X1**，不作为 M0 门槛；
未完成 X1 不能把本轮 sqlite-vec 成功当作远端适配已完成。

### 11.3 测量方法

| 维度 | 测什么 | 验收方式 |
|---|---|---|
| 对话 | 首个文本/首音、取消后的残留输出 | 分离网络时间与本地处理；报告 p50/p95，不预报未测性能 |
| 记忆 | 改写召回、时间关系、纠错、删除、未知问题 | 固定中文跨日样本，记录候选与来源，不只测关键词命中 |
| 连续性 | 重启/缺席/分歧后的角色状态 | 事件回放与具体场景，不以长回复判定自然 |
| 常驻资源 | 托盘、单浮窗、双窗口、语音四种状态 | 测所有进程的 CPU/GPU/内存，隐藏窗口应停止无用工作 |
| 恢复 | 断网、终止进程、休眠、重复确认、索引损坏 | 不丢已提交事实；不重复已确认完成的副作用 |
| 分发 | 缺运行时、安装路径、模型缺失、升级中断 | 干净目标机矩阵，不拿开发机启动成功代替 |

AI runtime 的本地阶段通过 `RuntimeStageRegistry` 和可选
`RuntimeTimingSink` 记录：prompt 来源、改写/词法/向量检索、上下文选择、history、
首个模型 delta、流式写盘和 finalization。trace 使用单调时钟相对区间，只用于切分
本地工作与 Provider 等待；它不写 SQLite，不包含 prompt、history、用户消息或模型
输出。新增阶段必须通过静态 registry 接入，不能把动态插件或用户目录带入热路径。

性能预算在 M0 记录目标硬件与基线后确定；不凭空给所有电脑承诺毫秒数或内存上限。

## 12. 一手资料

核查日期：2026-09-16。运行探针优先于复制旧文档示例；源码、包元数据和官网不一致处已标出。

- [S1 Tauri 架构](https://v2.tauri.app/concept/architecture/)、
  [进程模型](https://v2.tauri.app/concept/process-model/)
- [S2 Electron](https://www.electronjs.org/docs/latest/)、
  [Qt WebEngine](https://doc.qt.io/qt-6/qtwebengine-overview.html)
- [S3 Pydantic AI Deferred Tools](https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/)、
  [包元数据](https://pypi.org/pypi/pydantic-ai-slim/2.43.0/json)
- [S4 LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [S5 SQLite FTS5](https://sqlite.org/fts5.html)、
  [WAL](https://sqlite.org/wal.html)、[Backup API](https://sqlite.org/backup.html)
- [S6 sqlite-vec Python](https://alexgarcia.xyz/sqlite-vec/python.html)、
  [KNN](https://alexgarcia.xyz/sqlite-vec/features/knn.html)、
  [0.1.9 元数据](https://pypi.org/pypi/sqlite-vec/0.1.9/json)
- [S7 sqliteai-vector 1.1.2](https://pypi.org/pypi/sqliteai-vector/1.1.2/json)、
  [API](https://github.com/sqliteai/sqlite-vector/blob/1.1.2/API.md)、
  [许可](https://github.com/sqliteai/sqlite-vector/blob/1.1.2/LICENSE.md)
- [S8 Milvus 连接](https://milvus.io/docs/connect-to-milvus-server.md)、
  [Lite 源码](https://github.com/milvus-io/milvus-lite)、
  [PyMilvus 元数据](https://pypi.org/pypi/pymilvus/3.0.1/json)
- [S9 APScheduler 3.x](https://apscheduler.readthedocs.io/en/3.x/userguide.html)
- [S10 Cubism Web Releases](https://github.com/Live2D/CubismWebSamples/releases)、
  [SDK 发布说明](https://www.live2d.com/en/sdk/license/)
- [S11 PyInstaller 打包原理](https://pyinstaller.org/en/stable/operating-mode.html)、
  [hooks](https://pyinstaller.org/en/stable/hooks.html)
- [S12 Tauri Sidecar](https://v2.tauri.app/develop/sidecar/)、
  [Resources](https://v2.tauri.app/develop/resources/)
- [S13 Windows Installer](https://v2.tauri.app/distribute/windows-installer/)、
  [WebView2 分发](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
- [S14 Tauri Updater](https://v2.tauri.app/plugin/updater/)
- [S15 SQLAlchemy async 连接事件](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html#using-awaitable-only-driver-methods-in-connection-pool-and-other-events)
- [S16 faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [S17 sherpa-onnx TTS](https://k2-fsa.github.io/sherpa/onnx/tts/index.html)、
  [Pipecat Pipeline](https://docs.pipecat.ai/pipecat/learn/pipeline)、
  [LiveKit Agents](https://docs.livekit.io/agents/)
- [S18 MiMo-V2.5-TTS 指南](https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/audio/speech-synthesis-v2.5)、
  [MiMo TTS API](https://mimo.mi.com/docs/zh-CN/api/audio/tts)
