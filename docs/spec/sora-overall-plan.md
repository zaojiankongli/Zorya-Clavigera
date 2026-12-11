---
feature: sora-overall-plan
status: in-progress
authority: canonical-delivery-roadmap
updated: 2026-10-09
implementation-baseline: 1242d86
---

# Sora / 早空：实施与分发计划 v2

[设计总入口](../README.md)定义文档层级与冲突处理规则。
本路线图落实用户要求：使用的技术可重选，SQLite 是基础，
本地向量按复杂度启用，Milvus 与其他能力保留真正可替换的接口。
不以一次性建齐所有基础设施为目标，也不把伴侣体验简化成聊天加提醒。

当前阅读顺序：

1. [产品规格](desktop-companion-revival.md)：相处体验与功能行为。
2. [架构与技术选型](companion-architecture-v2.md)：默认栈、替代方案、包、扩展和进程。
3. 本文：开发先后、工作分配、验收与发布。

本文件是当前唯一交付路线图。历史实现对照截至 `1242d86`；下文引用的
[C1 记忆连续性交付记录](../compose/spec/c1-memory-continuity.md)、
[C2 统一认知提交交付记录](../compose/spec/c2-cognitive-commit.md)与
[11.3 共同历史交付记录](../compose/spec/c3-episode-shared-history.md)是**当时的历史快照**
（「尚未形成新提交」指彼时；其后本仓已持续按切片提交，最新收口见 §0.3 的
2026-10-09/10 刷新段与各节末尾增量）。第 0 节保留提交基线，当前增量状态以
§11.1–11.10 各节的「状态快照」行与 §12 收口记录为准；
11.4 的开放域 Provider 质量门槛已达标，离线零 Provider 词法路径亦已 36/36
（2026-09-28 首达，2026-10-10 波次一收口复测保持），长期/发布限制与真实
Provider 复跑仍开放。当前任务直接进入[第 11 节剩余切片](#execution-queue)，
不从 M0 重新启动。

<a id="implementation-status"></a>

## 0. 实现与证据基线

已存在可运行的 Core/Tauri 应用与多项真实适配器，并非只有设计或探针。
但 `milestone-m0-c5`、`milestone-m5-final` 等报告中的阶段名和 `delivered`
不能代替产品验收。本文按当前源码可达的行为判断能力，再注明已有报告覆盖的范围。

| 状态口径 | 能说明什么 | 不能据此推定什么 |
|---|---|---|
| 规则实现 | 已有确定性规则、持久化对象或状态转换 | 完整语义理解、长期连续性 |
| 端口 / 探针 | 有接口、替身、局部设备或适配器检查 | 真实资产、服务或用户工作流已接通 |
| 运行时接通 | 应用入口经 IPC/Core/壳调用并使用结果 | 跨模块一致性及全部异常路径已验收 |
| 本地检查记录 | 指定版本/环境的测试、构建、冻结、安装或 soak 报告 | 干净 Windows、真实双机、长期试用 |
| 真实 Provider 历史报告 | 指定日期/profile/样本的真实请求与结果 | 本次重新验证、完整质量评测或产品体验验收 |
| 发布验收 | 发布目标环境和端到端门槛均有对应证据 | 可用其他层次的成功代替；当前仍未达到 |

### 0.1 源码可达能力与缺口

| 范围 | `1242d86` 已有实现 / 入口 | 仍需完成的产品行为 |
|---|---|---|
| M0/M1 应用与对话 | [Core 装配](../../core/src/sora/app.py)、[WS IPC](../../core/src/sora/ipc/server.py)、[RunController](../../core/src/sora/runtime/runs.py)：鉴权、持久化对话、取消/重启恢复、工具批准/执行及跨轮结果证据；Tauri 主窗/浮窗/托盘、设置入口 | 原生交互验收仍开放；基线中 `conversation.send` 显式传 `offline=True` 的偏差已在本轮修复，persona 跟随实际 profile |
| C1 事实记忆 | [CognitionStore](../../core/src/sora/cognition/store.py)：Evidence、显式规则抽取、Assertion、FTS、删除墓碑；`memory.search/forget` 已接 IPC/UI | 基线中的多值覆盖、来源解释、遗忘上下文失效与中文查询问题已在 11.1 的限定范围修复；精细来源片段与全域派生失效仍待后续 |
| C1 深度记忆与索引 | [数据库](../../core/src/sora/store/db.py)有 Episode 表；[indexing](../../core/src/sora/cognition/indexing.py)有空间/cache/outbox/generation 记账 | Episode 生命周期、证据链接、多视角评价尚未形成闭环；中文 FTS 是逐字处理；无实际 embedding 生成链；`rebuild_index` 计数并升 generation，尚非缓存回填、追平和原子切换 |
| CognitiveRuntime | `RunController` 顺序调用多个 store，`core.snapshot` 聚合状态 | 尚无统一不可变 snapshot、proposal 依赖校验、revision/CAS 原子提交与完整解释链；独立事务与被忽略的异常可能产生部分状态 |
| C2-C5 连续性 | 情绪、关系、目标、时间、主动性、内在生活、文化、观点、技能、反思、关怀和身份已有不同程度的规则/CRUD/IPC 接线；[共同活动](../../core/src/sora/application/activity.py)保存贡献、版本、未决问题与约定 | 共同项目双方贡献、下一步与共同注意；Episode 后续重评、可解释成长、隐私传播/删除、跨日活动与调度尚需纵向验收 |
| Vault / 数据控制 | [Vault](../../core/src/sora/continuity/vault.py)已有 DPAPI convenience、密码 KEK privacy（Windows 下可附加 DPAPI 包装）；[对象仓](../../core/src/sora/store/objects.py)有敏感对象加密原语；备份/恢复/迁移/谱系代码和设置入口已存在 | 普通 SQLite 与备份库仍明文；清除 Vault 密钥引用未阻断 UI/WS/模型/音频访问；锁屏/睡眠联动、页级加密、加密对象跨设备密钥恢复、keyring 配置流程待完成 |
| M3 语音与形象 | [voice](../../core/src/sora/ports/voice.py)有真实 MiMo 整段合成与 disabled/ASR/VoiceSession 端口；`voice.speak` 仅返回字节数等元数据；[音频探针](../../shell/src/audio/probe.ts)可本地录放；[AvatarStage](../../shell/src/components/AvatarStage.vue)实例化 stub | 音频数据传送、分句队列、唯一播放 owner、打断/迟到音频丢弃、ASR 同核对话尚待接通；Cubism adapter 与真实资产工作流尚待实现 |
| M5 分发与恢复 | 冻结/NSIS、本机安装卸载、备份/恢复/迁移/分叉、设置、soak 与升级/签名脚本已有实现和局部报告 | 干净 OS/WebView2 缺失、真实双机加密恢复、真实 schema 升级/回滚、生产签名与实际更新渠道、长期试用仍是门槛 |

### 0.2 历史验证证据

下表均为既有报告，不是本次文档校准新跑的结果。报告中的旧限制也可能已被源码修复，
例如 `1242d86` 已接入跨轮工具证据并将 fork 身份变更与历史写入改为同一事务。

| 证据 | 报告范围与适用边界 |
|---|---|
| [M0-C5 初始报告](../compose/spec/milestone-m0-c5.md)、[2026-09-19 汇总](../compose/spec/milestone-m5-final.md) | 前者记录 122 tests，后者记录 166 tests、ruff/build、模型 6/6、TTS 5/5。说明相应版本的局部实现/检查，不能宣布 M0-C5 全验收或剩余工作全在用户侧 |
| [C0 记忆](../compose/spec/c0-evidence-memory.md)、[中文用例](../compose/spec/c0-chinese-eval.md)、[索引 outbox](../compose/spec/c0-embedding-outbox.md) | CN-01..08 的 8/8 是规则与基础召回范围；不覆盖当前 C1 多值/遗忘并发，也不证明 Episode、语义召回或完整索引重建 |
| [真实模型](../compose/spec/m5-realmodel-integration.md)、[工具与 persona](../compose/spec/m1-tools-persona-alignment.md)、[会话复审](../compose/spec/session-review-20260919.md) | 2026-09-19 DashScope qwen-flash 流式、持久化、取消、记忆和工具烟测，后续报告为 6/6；不能外推所有模型或持续陪伴质量，persona 模式仍须核对实际 IPC 参数 |
| [MiMo TTS](../compose/spec/m3-mimo-tts-live.md) | 2026-09-19 冰糖五类中文样本、PCM16/24000Hz/mono、WAV 产物；整段响应，未验收主观自然度、壳播放/打断或分句队列，本次未复核服务价格 |
| [设置 UI](../compose/spec/m5-settings-ui.md)、[并行补完](../compose/spec/m5-parallel-completion.md) | 构建/IPC、批准流和本机 NSIS 安装卸载/数据保留；设置报告未覆盖原生 Tauri 全交互；升级 helper 的同 schema 回放不能作为真实迁移证据 |
| [安装与迁移隔离演练](../compose/spec/m5-clean-machine-simulation.md) | 隔离 PATH、全新 LOCALAPPDATA、中文/空格路径和目录间迁移；非干净 Windows、WebView2 缺失分支实测或真实双机恢复 |
| [签名与更新演练](../compose/spec/m5-signing-update-channel.md)、[soak runner](../compose/spec/m5-soak-runner.md) | 自签名 Authenticode、篡改拒绝、0.1.0→0.1.1 手动原地安装、1500 消息约 14 分钟 soak；非生产签名、实际自动更新渠道、破坏性 schema 升级回滚或跨日/30/90 天试用 |

<a id="goal-driven-delivery"></a>

## 0.3 目标驱动交付导航（2026-09-29）

**总体目标**：把早空打磨成一个有持续自我、真实活动与作品、可延续共同经历的桌面伴侣。
她的选择有状态依据、工作有可查看产物、记忆可纠正、相处有边界，重启后仍然成立；
用户能轻松使用、暂停、撤回授权并带走自己的数据。

本节是原有 §11 的目标导航，不建立第二套里程碑。详细功能包见
[目标—功能—实现执行计划](../compose/spec/living-companion-execution-plan-20260929.md)。
该文档的包 ID 仅用于分工，阶段优先级与完成状态仍以本路线图 §11–12 为准。
核心难点进一步见[详细设计索引](../compose/spec/living-companion-execution-plan-20260929.md#detailed-designs)：
生活与兴趣、单步执行与恢复、自然对话三个设计已细化到字段/状态/时序/测试，均未实现，不改变阶段门禁。
本轮只制定计划，不把任务列出等同于实现或验收。

| 用户要获得的结果 | 功能主枝与执行包 | 本路线图归属 | 判定结果的方式 |
| --- | --- | --- | --- |
| 听懂、记准、能纠正，不靠越来越多的关键词补丁 | A1 命题边界；A2 对象/作用域；A3 纠正与遗忘；A4 检索及语义实验 | §11.1–11.4 | 保留集、反例、重启与污染传播均有证据 |
| 她有稳定自我，也有实际在推进的事情 | B1 自我事实分层；B2 独有项目授权；B3 可恢复产物；B4 有预算自主一步 | §11.5，受 §11.6/§11.9 约束 | 一件小作品从计划到交付，可暂停、重启、撤销 |
| 共同经历会影响以后，但不越界、不强迫陪伴 | C1 共同历史；C2 约定与未来意图；C3 有证据反思；C4 主动性与安静共处 | §11.3/§11.5/§11.9 | 跨日情境可复盘；沉默与免打扰也是合格行为 |
| 功能很多但用起来轻，皮肤漂亮却不遮挡任务 | D1 信息架构；D2 生活与作品界面；D3 八奈见正式 SVG 皮肤；D4 原生双窗 | §11.5/§11.8 | 找得到、看得懂、能操作，两窗状态一致 |
| 故障、锁定、迁移时仍安全可控 | E1 Provider 可靠性；E2 数据恢复与隐私；E3 实际音频 | §11.6–11.7 | 故障不伪成功、零 Provider 零请求、恢复可验证 |
| 真正装得上、跑得稳，而不只在开发机看起来能用 | F1 真模型；F2 干净机；F3 连续使用与发布证据 | §11.10，验证覆盖各枝 | 原生、真模型、干净机和长期使用分别出证据 |

**二次审查补充（2026-09-29）**：工程包完成不自动等于伴侣体验通过。
执行时必须同时落实[详细计划§14的必要契约](../compose/spec/living-companion-execution-plan-20260929.md#review-contracts)：
稳定兴趣与选择、创作/阅读/经历整理、自然对话和安静生活、拒绝范围、原子任务提交与授权代际、
独立调用预算、旧备份恢复边界，以及工程/体验双门禁。首个故事闭环只证明能做事，不能代表全部生活感。
真模型最小探针与已有原生双窗基线可以提前取得反馈；整包依赖不应阻塞这些最小真实子切片，
但最终收口仍按§11–12逐层验收。不得以全部弃权/全部不执行来获得“安全全绿”。
### 开工与收敛顺序

1. **P0 状态校准**：记录 HEAD 与未提交改动；已有 `owner=companion`、同意账本、
   正式八奈见素材等先核验再补齐，不从零重做。历史测试数字不直接继承为当前验收。
2. **可信基础先行**：A1–A3 完成核心事实、对象与撤回的统一语义约束；A4 的实验必须证明
   需要语义候选能力才扩充 Provider。E1 的无网/失败/取消契约属于并行前置保障。
3. **先做一个生活闭环**：在 B1–B3、C2 和 E2 的边界上，串起“授权 → 一个小项目 →
   一步产物 → 用户可见 → 暂停/重启/撤销”。D1–D2 提供可操作界面，
   B4 最后开放有预算自主推进，默认关闭，不先扩展十种兴趣或后台代理。
4. **共同经历与桌面表现收敛**：C1/C3/C4 与 D3/D4 围绕同一事实状态工作；
   八奈见皮肤不产生第二套人格或记忆。§11.7 实际语音以 E3 独立验收，disabled 不假装出声。
5. **分别补齐真实验收**：F1 真模型、D4 原生交互、F2 干净机、F3 连续使用。
   哪一项未完成就保留该项未验收，不用浏览器 mock 或旧报告替代。

这里允许 UI、证据工具等无依赖工作并行，但不改变 §11 的依赖门禁；
涉及共享 schema、IPC、运行时、迁移时由一个集成负责人串行合入。
具体可并行写集、依赖图、每包输入/输出/反例/验收和模型接手模板见详细执行计划。

### 开放项与优先级（2026-10-04 收口时的实况；F-4/C3-c 已于 2026-10-05 闭）

| 优先级 | 项 | 谁能做 | 为什么排在这里 |
| --- | --- | --- | --- |
| P0 | D4 原生实测 N1–N9 / A1–A5 | 只有真人 + 这台机器 | 前提已备：冻结包重冻、零 Provider 隔离入口已修好可复现（清单 §1.2–1.3）；托盘、鼠标穿透、休眠唤醒、真实出声无法自动化 |
| ~~P0~~ | ~~F-4 步边界校验来源 id 是否真为证据行~~ **已闭（2026-10-05）** | 工程 | 门已落地（`226237e`：`_require_live_sources` 拒不存在/已遗忘来源，4 条门测试）；同日 `c3-reject-exit-20261005.md` 补完预言的另一半——e2e 改走真实证据链（turn → evidence.recent → 步来源），假 id 现被门当场拒绝 |
| ~~P1~~ | ~~C3-c 待确认观察的"驳回"出口~~ **已闭（2026-10-05）** | 工程 | `reflection.reject` + `status='rejected'` 第四封闭态（不复活/不进权威面/不占归档上限），壳加「不是她的」；评审面自此只进的两头都有出。见 `c3-reject-exit-20261005.md` |
| P1 | 离线档位是否应约束 embedding | 先产品判定 | 实测过的是"通道错配"而非档位语义（`data-root-isolation-20261004.md` S4），别把两件事混成一条 |
| P2 | F1 真模型预算路径 / F2 干净机与签名 | 需授权与外部条件 | 用户已配置的网关在本机真实存在；花钱与装净机都要点头（F1 的真模型成功回合与受控调用上限已按 handoff §6.90–6.92 收口，剩预算策略本身） |
| P2 | 完整 `perf_all.py` 常态化 | 工程 | 读数已刷新：**2026-10-13 完整跑 25/25 ok**（242.6s，`PERF_ALL_OK`），注册成员 **25**。当日复跑还抓出并修掉两个既有问题：390px 空态开场建议被输入框挤出可见区（`e2e_appearance` 既有断言拦下，见 `mobile-390-starter-clipping-20261013.md`）与冻结包落后 Core 一批（`decision` 状态 Oct 11 进 `PROVIDER_STATUS`，冻结包还是 Oct 4；重冻后 `FROZEN_SMOKE_OK`）。每个成员带硬期限（§6.104）。仍开放的部分只剩「自动触发」——仓库没有远端也没有 CI，目前只能靠 AGENTS.md 的约定在改动后手动收口 |

**2026-10-09 审查刷新**：`KNOWN_UNCOVERED_PROPAGATION` 已清零（care/entity 来源传播
闭掉，handoff §6.109–6.110）；全量基线 **1771 passed / 9 skipped / 3 xfailed**，
ruff 0.16.8 全范围绿。散落在 §11.4–11.9 增量正文里的工程债已汇总为快照表
（E1–E12），需真人/外部条件项单列（H1–H6）；本波执行决策为
S-A step checkpoint（E1）/ S-B validate_refs 合并（E2）/ S-C object scope
层级化（E3），三份实现设计文档由子 agent 并行起草、集成负责人评审后动代码。
全部见[计划审查与工程 backlog 汇总](../compose/spec/plan-review-20261009.md)；
本表优先级判定不变。

**波次一收口（2026-10-10；E1/E2/E3 已闭，11.4 状态不变）**：三片按
S-A→S-B→S-C 串行合入，各自 [S5] 已回填实现记录与全部偏差。
**S-A step checkpoint（`93e0f47`）**：迁移 `0039_step_checkpoint`，被拒提交
草稿与超时截断半截生成同事务落 `activity_attempts` 四列，读面对失效来源
遮蔽（`redacted: source_invalidated`）；13 条 CP 测试 + 快照键固定；端口
契约不动（应用层 `ModelStepTimeout` 子类携带 `partial_output`）。
**S-B validate_refs 事务内合并（`f9c1c0c`）**：`validation_scope()` 成员级
缓存随 `commit_many` 事务生灭，`validate_refs` **3.0→2.0 条/轮**（30→20，
唯一变化 caller），基线 **819→809（81.9→80.9）**，co_writing 首轮 60→59、
稳态 57→56，其余场景逐位不变；调用方零改动；墓碑写面栅栏 + 变异 M1–M4；
集成期抓到并修复「async with 逗号位放同步 CM 的 TypeError 被 fail-soft
吞掉」的真缺陷（教训已记 [S5]）。**S-C object scope 层级化（`f5d9808`，
顺带闭 E4）**：`lives_in` 粒度声明表（小区/片区/社区 < 城市/市，纯词法封闭），
粒度错配「带标注返回，不误拒、不假装精确」——`render_memory_fact` 的 g 字段
诚实限定，说明文字随字段出现（LIFE-04 预算回归当场抓到并修复）；`_unique`
显式域标记保守破平（「她喜欢颜色」离线读 (likes,color)，无标记/跨谓词/多
scope/带残余一律维持拒读）；E4 自查升级为三元组分组 + difflib≥0.85 近重复
判红，当场抓出两处历史近邻（含设计未预言的「她喜欢哪个季节」0.93）并替换。
embedding 向量面与 dataset（36 条）零改动；`stmt-attribution-sc.json` 与
S-B 读数逐字节一致（零 SQL 承诺实证）。集成门**：open cn v1 **36/36**、
`eval_all.py` EVAL_ALL_OK（**791 cases / 0 failed**，C1 contract 582、
lifecycle 5/5）、全量 pytest **1809 passed / 9 skipped / 3 xfailed**（终测）、
ruff 0.16.8 全范围绿、DOC_CLAIMS_OK（handoff 迁移计数 37→38 由门抓出、
`3257a50` 补齐）、HOTPATH_PLAN_OK、`perf_all.py --quick` PERF_ALL_OK；
壳零改动 → shell build 免跑。执行方式偏离预案如实记录：实现级子 agent
连续早退，改为集成负责人串行实现（见 plan-review §3 收口注）。仍开放
（不据此关闭 11.4）：真实 Provider 复跑、粒度类新语义的开放域质量、
H1–H6 真人/外部条件项；第二波候选 E6（引用注入）、E8（口型生命周期）。

**当前事实边界**：§0 的 `implementation-baseline` 是历史基线，不是本计划编写时整个
工作区的“已验收版本”。项目 owner/consent 切片已存在，UI 与自主循环仍应独立核验；
真模型请求曾超时、原生只观察到进程/窗口、隔离数据目录不等于干净机。
详细文档列出证据出处与待核验项，后续每包必须回填 §11 对应状态和 §12 验证记录。
## 1. 选型结果

以下是架构选定的目标栈，实现状态以第 0 节为准。

| 层 | 契约基线 | 后续扩展 |
|---|---|---|
| 桌面 | Tauri 2 + Vue 3 + TypeScript + Vite | 同场景验证后可换 Electron；领域核心不重写 |
| 核心 | Python 3.12 系列 + asyncio | 重模型/第三方工具用独立 worker |
| 模型框架 | Pydantic AI slim，独立领域状态 | 原生 SDK adapter；复杂任务时再评估 LangGraph |
| 事实存储 | SQLite + SQLAlchemy + Alembic | 不因接 Milvus 迁走角色事实 |
| 检索 | FTS5 + 可选 sqlite-vec | Milvus、其他 VectorIndex adapter |
| 调度 | APScheduler 3.x + SQLite 业务日程 | 不先部署外部队列服务 |
| 形象 | 官方 Cubism Web SDK + 渲染 adapter | 经验证的 Pixi 组合或 VRM |
| 语音 | 按键说话、ASR -> 同一核心 -> MiMo 流式 TTS | 自定义 TTS、本地推理、VAD、用户配置 Omni |
| 分发 | PyInstaller onedir + Tauri NSIS | 可选能力/模型分包、签名更新 |

包的固定版本、验证状态及改选条件见技术选型，不在本文复制第二份版本表。
当前真实 OpenAI-compatible adapter 直接使用 httpx，Pydantic AI test adapter 可选；
SQLite 通过 SQLAlchemy 使用，迁移由 `store/db.py` 中有序 SQL 执行，尚非完整 Alembic 迁移链。
形象仍为 stub、语音仍为整段合成；目标栈不能写作已交付能力，也不因此自动改写架构契约。

## 2. 分布与工作边界

初期是本地模块化单体，不是多台机器分布式系统。

- **Rust 壳**：窗口、托盘、原生平台能力、启动/退出/更新。
- **Vue UI**：聊天、生活与项目视图、音频交互、Live2D；不自建角色状态机。
- **Python Core**：角色、记忆、活动、模型循环、调度和主库写入。
- **可选 worker**：本地模型或外部工具；按需启动，不直接写角色主库。
- **远端 adapter**：云模型、Milvus、远端工具；配置明确，失败可隔离。

模块可以独立开发，但所有状态通过核心提交。
协议与领域类型先确定；前端能用 fake Core，核心能用 fake Model/VectorIndex。
并行开发的目标是边界清楚，不是同时引入多个真实模型或并行修改同一份 schema。

## 3. 阶段职责与依赖

本节及第 4-10 节保留原阶段的目标与验收标准；不是完成清单，也不是当前重新执行的顺序。
已有规则/端口/运行时实现的覆盖见第 0 节，剩余纵向工作统一按第 11 节推进。

```text
M0 兼容/打包探针 + 契约
  -> M1 可持续的对话核心
  -> C0 认知运行时 + 实体/感知/注意
  -> C1 深度记忆 + UserModel骨架 + Metacognition
  -> C2 Appraisal/Emotion + Self/Relationship
  -> C3 Goals/Life + Temporal/Ritual + Simulation + Decision/Initiative
  -> M3 声音、身体、共同注意与可打断交互
  -> C4 Inner Life + Shared Culture + World Learning + Skill Growth
  -> C5 Reflection/Learning + Identity Evolution + Retention + Care
  -> M5 长期试用与正式分发

C1 的 VectorIndex 契约 -> X1 Milvus adapter
M3 的 SpeechSynthesizer/VoiceSession 契约 -> X2 本地语音/Omni
M1 的 ToolProvider 契约 -> X3 MCP/更多工具
```

Live2D、音频和安装探针在 M0 就做；M3 是完成体验，不是首次发现兼容问题。
各阶段都有一个可运行版本。M5 不被尚未启用的 Milvus 或本地 GPU 包阻塞。

## 4. M0：选型落地与可分发骨架

**目标**：证明选择的组件在同一目标环境可组合，尽早暴露原生资源与安装问题。

**工作包**

- 初始化 `core/`、`shell/`、协议 schemas/fixtures、CI 与三个生态的锁文件。
- Core hello/health、数据目录、SQLite 迁移和初始状态；API Key 向导可仅为最小设置。
- 按 [资产存储架构](asset-storage-architecture-v1.md) 建立 LocalObjectStore、staging 和资产元数据。
- 按 [隐私保险库](privacy-vault-v1.md) 完成 Vault 模式、密钥包装、锁定、加密候选探针和恢复设计。
- 初始零 Provider：没有用户配置时不连接任何 Chat/TTS/ASR/Embedding/Vision/Omni 服务。
- 壳创建主窗/浮窗/托盘，管理单个 Core 子进程。
- 实现 [初次相识与共同塑造](onboarding-mutual-formation-v1.md) 的本地最小入口：
  Vault、称呼可跳过、能力透明和零 Provider 状态。
- 实际目标模型的渲染、表情、基本口型和资源路径探针。
- 录音、播放、设备选择、取消最小探针，不先下载大模型。
- sqlite-vec 源码与冻结包验证；扩展不可用时仍能运行 FTS 基础。
- 构建一次包含 Python 目录的 NSIS 测试安装包。

**验收**

在开发机和至少一套干净 Windows x64 环境验证：
无 Python、中文/空格路径、普通用户权限、WebView2 缺失处理、安装后数据库位置、
关窗进托盘、托盘退出不遗留 Core、卸载不误删用户数据。
真实 WS 认证/协议版本/重连有自动化测试。

**改选门槛**

只有可复现的 WebView2/模型/音频阻塞才启动 Electron 对照；
两套壳运行相同探针，记录兼容、总资源、维护成本，再选择。
sqlite-vec 冻结失败且短期不可修复时先禁用向量，或验证 sqliteai-vector；
不为此让用户安装数据库服务。

## 5. M1：持续对话核心

**目标**：不同窗口、重启和工具中断仍面对同一个角色。

**工作包**

- 应用自己的消息、事件、run、工具操作、状态版本与快照。
- Pydantic AI adapter；选一个实际模型 profile 做流式与工具联调。
- Persona v2 内容装配：稳定身份、当前状态、必要约定、相关记忆有不同槽位。
- 用户打断、超时、错误反馈、有限重试、批准与拒绝。
- 主窗聊天、历史恢复、无 Key/断网状态。
- 完成渐进 onboarding，并保存 schema-compatible 原始交互记录。
- M1 不自行宣布 Shared Episode；共同经历认定等待 C1 Memory 和 M3 JointAttention 契约可用。
- 最小工具：通知、用户主动打开链接、应用数据目录内受控保存。
- 批准后的重启恢复：允许只保存和恢复已知边界，不承诺任意节点自动续跑。

**验收**

主窗/浮窗状态一致；取消后不继续输出旧回合；
重复确认不能重复领取同一操作；中断后不假报工具成功；
恢复消息与应用状态不依赖 provider 保存会话。
模型网关的结构化/工具能力不支持时有明确降级，不无限解析重试。

## 6. C0-C1：认知基础、深度记忆与用户理解

**目标**：今天的经历能改变以后的对话和行为。

**工作包**

- 实现 [认知架构](cognitive-architecture-v1.md) 的 EvidenceEvent 与状态协调器。
- 实现 [认知运行时](cognitive-runtime-v1.md)、[实体世界模型](entity-world-model-v1.md)
  和 [感知注意](perception-attention-v1.md) 的首版。
- 实现 [记忆架构 v2](memory-architecture-v2.md) 的当前范围。
- 记忆作用域体系：多维标签（所有者、主体、受众、场合、关系、敏感度、可推断性、时效、角色、设备）、AccessContext 与策略引擎、记忆投影（原文/概括/模糊/暗示/否认/延迟）、知情图与传播记录、审计与场景矩阵。
- 实现 [用户心智模型](user-mental-model-v1.md) 的事实/信念只读视图和 Snapshot 骨架，
  以及 [元认知](metacognition-v1.md) 首版。
- UserModel 的 affect/goals/communication slots 在 Appraisal、Goals 和 Reflection owner
  上线后逐步接通，C1 不建立临时影子权威状态。
- 明确事实、经历、主观评价、承诺、策略和关系约定的数据对象。
- 中文预分词 FTS 与可选 embedding，sqlite-vec adapter。
- EmbeddingSpace、IndexTarget generation、缓存、outbox、删除墓碑、索引重建与切换。
- 偏好纠正/取代、记忆查看来源、删除路径。
- 一项完整共同活动：例如共写故事，含版本、双方贡献、未决问题。
- 关系约定能影响后续决策；不先做大量好感度数值 UI。

**验收**

固定中文用例覆盖改写召回、跨日时序、信息更新、不知道时不乱答；
关向量后聊天和 FTS 仍可用；删掉索引可从主库/缓存重建；
删除记忆立即不再用于回答，后台迟到任务不会写回；
忘记操作使相关历史上下文与 SDK 恢复附件失效，旧 run 不继续输出该内容；
共同项目暂停并重启后恢复具体产物和下一步。
索引端口跑同一契约测试，为 X1 准备 fake 及 SQLite adapter。
作用域场景矩阵覆盖私聊、群聊、直播、角色、时间与敏感度：私聊记忆不进群、群 A 不进群 B、秘密在第三人前不提、共同在场可提、授权升级与传播后知情一致、删除彻底、角色不越界；泄露率为零。

**禁止用简化替代品交付**

- 不以“保存全部对话 + 每日摘要”冒充记忆系统。
- 不以单一向量相似度冒充回忆。
- 不以一个 importance 分数决定好坏和长期保留。
- 不把模型推断直接写成用户事实。
- 不以一个 scope 枚举字段冒充作用域体系。
- 不以「群聊不写记忆」代替群作用域。

## 6.5 C2-C4：后续认知模块

以下模块的详细规格已存在；依照 [认知架构](cognitive-architecture-v1.md)
将已有规则与端口逐步接成可验证的产品行为，而非重新开始专题设计：

1. Appraisal：事件意义、责任、可控性和多视角评价。
2. Emotion/Mood：即时情绪、心境、调节、表达和对注意力的有限偏置。
3. Self/Identity：稳定身份、自我叙事、偏好变化和身份冲突。
4. Relationship：信任、熟悉、边界、冲突、修复和相处策略。
5. Goals/Life：目标层级、活动资源、进度、产物和冲突。
6. Decision/Initiative：回复、行动、询问、等待和沉默的选择。
7. Reflection/Learning：有证据的归纳、策略验证和长期成长。
8. UserModel 分阶段完成：C1 事实/信念骨架，C2 接入 affect/relationship，
   C3-C4 接入 goals/communication strategy。
9. Entity：C0 完成实体消歧和知识空间，后续只扩展类型与 resolver。
10. Metacognition：C1 建立任务级校准，随各 owner 上线扩充 task family。
11. Imagination/Simulation：计划预演、反事实和创作世界隔离。
12. ValuePolicy：用户自主、真实性、隐私和非依赖优化。
13. Privacy/Retention：保险库、恢复、删除、容量和冷归档。
14. Embodiment/Co-presence：统一身体、共同注意、共处和窗口迁移。
15. Temporal/Ritual：主观时间、离线恢复、重逢、地标和共同仪式。
16. Capability/Skill：能力注册、试用、校准、失效和受控成长。
17. Mutual Formation：初次相识、渐进配置和真实首段共同经历。
18. Care：关怀偏好、现实支持、地区资源和非依赖边界。
19. Instance Continuity：谱系、迁移、分叉、只读恢复和退役。
20. Inner Life：私密关注、草稿、未完成想法和分享策略。
21. Shared Culture/Play：共同梗、游戏、创作分支和共同意义。
22. World Learning：外部知识、兴趣、观点、反方和来源过期。
23. Identity Evolution：人格层级、版本差异、漂移检测和回退。

实现时逐项对照规格中的数据模型、算法、状态机、接口、失败模式和纵向场景测试；
有模块或表结构不代表该项完整验收。

当前详细设计入口：

- [认知运行时](cognitive-runtime-v1.md)
- [感知与注意](perception-attention-v1.md)
- [实体与世界模型](entity-world-model-v1.md)
- [记忆系统 v2](memory-architecture-v2.md)
- [用户心智模型](user-mental-model-v1.md)
- [元认知](metacognition-v1.md)
- [评价与情绪](appraisal-emotion-v1.md)
- [自我与身份](self-identity-v1.md)
- [关系模型](relationship-v1.md)
- [目标与生活](goals-life-v1.md)
- [想象与模拟](imagination-simulation-v1.md)
- [决策与主动](decision-initiative-v1.md)
- [价值政策](value-policy-v1.md)
- [对话与上下文](conversation-context-v1.md)
- [反思与学习](reflection-learning-v1.md)
- [认知评测](cognitive-evaluation-v1.md)
- [隐私保险库](privacy-vault-v1.md)
- [长期容量治理](retention-capacity-v1.md)
- [身体与在场](embodiment-presence-v1.md)
- [共同注意与共处](joint-attention-copresence-v1.md)
- [时间连续性与仪式](temporal-rituals-v1.md)
- [能力与技能成长](capability-skill-growth-v1.md)
- [初次相识与共同塑造](onboarding-mutual-formation-v1.md)
- [关怀与现实支持](care-real-world-support-v1.md)
- [实例身份与迁移](instance-continuity-migration-v1.md)
- [内在生活与私密自我](inner-life-private-self-v1.md)
- [共同文化与游戏](shared-culture-play-v1.md)
- [世界学习与观点](world-learning-viewpoint-v1.md)
- [人格演化与版本](identity-evolution-versioning-v1.md)

## 7. M3：声音、形象与临场交互

**目标**：不仅能读到回复，也能自然地听、打断和安静共处。

**工作包**

- 零 Provider 初始状态；未配置 TTS/ASR 时保持文字交互且不自动外连。
- MiMo TTS 配置模板：`mimo-v2.5-tts`、`冰糖`、PCM16 流。
- 自定义 TTS profile、分句流式 TTS、utterance 队列、取消。
- 同一角色核心生成内容，不让语音服务另建人格。
- 固定音色试听与中文评测，至少覆盖短句、长句、数字、人名、停顿。
- 默认关闭 TTS 文本润色；最终播报文本必须与角色回复一致。
- Live2D adapter 完成表情/动作/口型与倾听/思考/说话状态。
- 实现 BodyState、单一 primary body view、注视/动作编排和窗口迁移。
- 实现 JointAttentionSession 与 focus/ambient 共处。
- 单一音频 owner、隐藏视图停渲染、浮窗可拖动与缩放、点击模式。
- 自动 VAD/回声处理作为独立后续工作，不混称按键录音已经实现全双工。
- Omni 配置页面和 capability probe；未配置时绝不连接或产生费用。

**验收**

MiMo 用户 Key 只进 keyring；限时免费状态有核查日期，不宣传永久免费；
打断清空旧播放且后到数据不复播；重连不双重播音；
切换主窗/浮窗不中断角色连续性；音频设备断开有恢复路径。
切换 TTS provider/voice 不改变角色文本、记忆与关系；
Omni 配置通过能力测试后才能启用，工具仍走 Core 授权。
主窗/浮窗切换不产生第二身体；共同活动必须有双方共同注意证据。
记录端到端首音/取消延迟与全进程资源，没有实测前不写性能承诺。

## 8. M4：自主生活与关系连续性

**目标**：她有持续在做的事，这些事跨天接续，能看见进展与产物。

**工作包**

- Activity 目标/进度/产物，规则驱动作息与精力。
- Physical/Operational/Experienced/Narrative/Shared 五层时间和缺席恢复。
- 时间地标、用户确认的共同仪式和重逢流程。
- 事件意义评估、带原因的心境/情绪、稳定偏好与可演进看法。
- 主动意图候选、有效期、打扰过滤、用户回合抢占。
- 基于真实经历的日记/反思，不复制生成内容充当用户事实。
- 长期共同项目、关系约定修订、承诺完成与未完成状态。
- CapabilityRegistry、Skill trial、CompetenceProfile 和版本失效。
- CareIntent、用户关怀偏好和现实支持资源接口。
- 业务日程恢复、时钟变化、休眠合并、后台预算。

**验收**

同一事件对情绪、记忆、活动与关系的影响一致；
用户忙碌或在说话时不抢话；没有新内容时允许安静；
跨日和重启后仍有活动连续性；没有真正执行的工具不记成已完成。
离线期间不编造经历；错过仪式不产生关系惩罚；
模型知道步骤但没有已验证能力时不能声称“我会”。
用持续试用和脚本场景共同评估，不只评一句回复是否“像她”。

## 9. M5：长期试用与正式分发

**工作包**

- 连续运行、睡眠唤醒、数据库增长、任务积压和资源释放测试。
- 设置、记忆管理、数据备份/导出/恢复与诊断信息。
- 完成 lineage/instance/branch 迁移、只读备份查看、分叉检测和旧实例退役。
- NSIS 当前用户安装、WebView2 在线/离线方案。
- 显式收集 Python 动态 import、native DLL 与许可文件。
- 程序与模型分包，校验/下载中断/资源不兼容处理。
- 更新前停止核心、快照备份、schema 迁移与回滚演练。
- 签名更新与 Windows 安装签名单独准备；外部发布/收费资源按需再执行。

**验收**

干净机器安装、重装/升级、错误签名拒绝、下载中断、
旧版不能写新 schema、退出无残留后台、移除应用后用户数据策略明确。
至少完成一次跨日持续试用和一次从旧数据版本升级。

**明确区分**

M0 是验证“能打包安装”，M5 才是完成“可持续发布和更新”；
不把分发全部拖到最后，也不在第一周建设完整更新平台。

## 10. 并行扩展轨道

### X1：Milvus

C1 的接口确定后可独立开发。
选择一个实际 server 版本，锁对应 PyMilvus；实现与 SQLite adapter 相同的契约测试。
增加连通失败、重试、同 ID 更新、删除、过滤、模型空间不匹配和迁移追平场景。
使用影子索引切换，不搬走 SQLite 消息、记忆或角色状态。
没有服务器或凭据时只交付配置/接口与测试替身，不标记“Milvus 已联调通过”。

### X2：本地推理、其他 TTS 与 Omni

本地 ASR/TTS/embedding 独立 worker 包，首个目标 CPU，GPU 另列兼容矩阵。
按目标硬件实测模型质量与延迟；缺模型只降级该能力，不阻止基础启动。
其他云 TTS 通过相同 `SpeechSynthesizer` 契约接入。
Omni/实时语音或 Pipecat 通过 `VoiceSession`，不复制 Memory/Relationship，
用户明确配置 provider/model/key 后才安装依赖或连接。

### X3：MCP 与更多工具

通过 ToolProvider 暴露能力，沿用核心风险/批准/审计。
MCP 只是接入协议，不是授权证明；持久连接、工具版本变化和 worker 崩溃有测试。
冻结核心不现场装任意 pip 包，采用受控 extras 或独立 worker 安装方式。

### X4：其他表现与手机

VRM/Three.js 走 AvatarRenderer；手机先设计明确的连接与同步模型。
远程接入不直接暴露现有 loopback 端口；
多设备同步是另一项数据一致性功能，不由 Milvus 或 WebSocket 自动解决。

### X5：S3 / MinIO 对象存储

基础版本只实现 `LocalObjectStore`。出现远端备份、多设备或现有自托管 S3 需求后，
实现 `S3ObjectStore` 契约并用目标 MinIO/S3 服务联调。
对象同步不替代 SQLite 事件同步，不能仅上传文件就声称完成多设备角色连续性。

<a id="execution-queue"></a>

## 11. 当前执行顺序与剩余切片

产品连续性是主线：先让用户告诉她、纠正和要求忘记的内容可靠地影响后续相处，
再完善统一状态提交、经历与评价、共同生活、隐私和身体交互，最后通过发布验收。
下列编号仅供本路线图内排程，不新增里程碑体系；M/C 编号继续表示原阶段职责。
撤下从零开发的工作日估算，每片依据实际入口、失败场景和验证结果安排后续工作。

### 11.1 C1 记忆可靠性与用户控制：本地切片已验证

**依赖与入口**：在 `1242d86` 的 Evidence/Assertion、对话、工具和记忆管理入口上推进；
通过真实 `conversation.send`、`memory.search/explain/forget`、来源查看和壳内确认完成闭环。
本片负责显式事实的可靠编码、字面检索、来源和遗忘边界。

**交付进展（2026-09-19，未纳入上述提交基线）**：已加入
`0020_memory_continuity` 迁移、多值偏好、保守编码、字面中文检索、来源查看和 UI 确认；
遗忘在事务中关闭旧来源及已接入的派生路径，上下文绑定 revision，避免以墙钟时间作为失效边界；
遗忘后保守抑制旧 care/agreement/boundary 模型附件，并取消待处理工具。
历史同值版本、反思/Episode 引用与旧昵称一并处理；迁移 DDL 失败可回滚并重试。
IPC 增加 UUID `reply_to` 关联，修复壳命令 ID 不合法、同类型请求串答和本地重复消息。
最终通过 396 tests、ruff、前端 build、中文 8/8、零 Provider 烟测，以及真实 Core 的六步浏览器流程。
后续鉴权应答关联以 13 项定向测试复验；原生开发启动发现的日志混流已修复，
握手通道关闭烟测和 Tauri 开发构建/启动/健康检查通过，仍未代替原生 UI 全流程验收。
详见[交付范围、Verification 与限制](../compose/spec/c1-memory-continuity.md)；本片验证不等于完整 C1 或里程碑验收。

**验收**：

- 同时记住两项偏好；纠正其中一项保留其他对象的偏好，遗忘时保留没有共享来源的偏好。当前来源粒度是整条消息，共享来源关联的事实会一起失效，并在确认前告知；已识别的引用、假设、疑问和含糊表达保守跳过，显式否定可保存为负向偏好。
- 字面中文查询能找到对应事实；来源视图可解释证据、时间与当前状态，遗忘前能确认作用范围；无依据时不补造细节。
- 遗忘事务对选定旧来源及本片已接入的事实/Episode/反思、索引和历史附件形成关闭范围；旧来源不能经这些路径再次进入模型上下文，新用户证据仍可重新学习。全域来源传播仍需 11.2-11.9 接入。
- revision 变化使旧上下文和相关运行失效，时钟回拨不绕过边界；待批准工具取消，旧确认不能执行，取消后的旧结果不继续输出。
- 已通过实际 IPC/运行时的取消、重启、时钟回拨和再次表达测试，以及浏览器壳界面的来源查看、确认、遗忘、刷新和重新学习。浏览器仅替换 Tauri 启动桥，不替代原生 UI 全流程验收。

**当前限制**：这是保守的显式事实与模型上下文边界修复，仍不是类人的深度记忆；
没有 Episode 生命周期、多视角 Appraisal 或通用向量融合。
字面中文检索不等于语义改写召回；保守抑制旧附件不等于已有精细的逐项派生关系重算。
整条消息的来源关闭可能连带多项事实；原始聊天与证据保留用于管理。
世界知识、文化、实体等 owner 尚未全部接入来源传播；反思仍需补齐任意证据引用的存在性/类型校验。
**（这句的两个半句都是当时的缺口，现已部分收口：`cognition/sources.py:validate_refs` 按 kind
查表并核墓碑，整批全有或全无，`reflection.add_reflection` 走它；来源传播注册表见同文件
`SOURCE_PROPAGATION_RULES`，`world`/`culture`/`inner` 的无来源列投影已改走 `commit_traces`
关闭，`care` 已于 2026-10-09 同机制闭掉（`care-source-propagation-20261007.md`），
`entity` 亦于 2026-10-09 闭掉——别名行补 `source_evidence_id`（0038）走
source_column 关闭，孤儿实体置 forgotten（`entity-source-propagation-20261009.md`），
`KNOWN_UNCOVERED_PROPAGATION` 现为空；完整性由
`tests/test_forget_propagation.py` 的反证测试固定——删掉任一条规则声明必须报出该 kind。）
本片也不证明全域 CognitiveRuntime、物理擦除、Vault 加密或实际音频取消已完成。

### 11.2 统一认知提交：本地切片已验证

**依赖**：11.1 的证据/失效/revision 边界；实现 [CognitiveRuntime 契约](cognitive-runtime-v1.md)。
**入口**：以一次用户回合及工具结果为首个纵向路径，从 Evidence 建立不可变 snapshot，
由各 owner 生成 proposal，检查来源、revision、权限与 cancellation generation 后原子提交；
`core.snapshot`、模型上下文与 Presentation 读取同一已提交状态。
persona 的在线/离线说明已在 11.1 跟随实际 profile，本片保持同一状态协议下的模式一致性。
首先补齐带类型的来源引用与存在性校验，明确各 owner 接受、失效与重算的责任；
把用户回合及工具结果作为统一提交的首个纵向场景，避免同时改写全部认知模块。

**交付进展（2026-09-19，未纳入上述提交基线）**：已加入
`0021_cognitive_commit` 迁移（`cognitive_state` + `commit_traces`）；
带类型来源引用 `sources.py`（`evidence`/`assertion`/`episode`/`reflection`，
fail-closed 存在性与墓碑校验）；`CognitiveCommitter.commit_many` 单事务 CAS 原子提交，
任一步失败整体回滚且不留 trace；`reflection.add_reflection` 改用带类型校验，
归纳路径引用统一为 `assertion:` 前缀；emotion/relationship/care/culture/world/inner
提供共享事务写入变体，CognitionStore 支持同一事务内写证据与断言。
`RunController._send` 以一次用户回合为首个纵向：memory 先建证据，其余 owner
在同一事务提交，只读派生（检索/工作记忆/实体/注意/索引）在提交后执行，失败不回滚；
自动工具成功结果作为证据 + emotion appraisal 原子入账；系统提示标注认知快照 revision；
`core.snapshot_state` 暴露 `cognitive.revision`。未接线 committer 时保留原独立写入回退。
最终通过 458 tests、ruff、协议生成、中文 8/8 与零 Provider 烟测。

**验收**：注入模块失败不留下半次状态变化（回滚测试覆盖 evidence/计数/trace 三处）；
并发遗忘、权限收紧或新用户输入使旧 proposal 丢弃或重算（CAS 冲突抛错，旧 proposal 不写入数据库）；
重试不重复工具副作用（`tool_operations` 幂等 key 回归保留）；解释链能说明每项变化的
证据、owner 和 revision（`commit_traces` + `committer.traces()`）。
离线与已配置模型走同一状态协议，模式说明与能力一致；未配置任何 Provider 时零外连。
详见[交付范围、Verification 与限制](../compose/spec/c2-cognitive-commit.md)。
本片是首版纵向：cycle 生命周期、跨模块 proposal 依赖图/权限规则、用户可见解释链 UI
与全域 owner 来源传播仍留待 11.3 起；不宣称完整 CognitiveRuntime 或里程碑验收。

### 11.3 Episode 与多视角评价形成共同历史：本地切片已验证

**依赖**：11.1-11.2；遵循 [Memory v2](memory-architecture-v2.md) 与
[Appraisal](appraisal-emotion-v1.md) 的所有权。
**入口**：一次共同故事创作或具体分歧，从原始 Evidence 建立可继续/关闭的 Episode、
参与者和时间链接；Appraisal owner 保存对自我、用户、关系的不同评价及后续重评，
Memory 保存引用和检索投影，情绪/关系经统一提交使用结果。

**交付进展（2026-09-22，未纳入上述提交基线）**：工作区已有
`0022_episode_shared_history`、[episode.py](../../core/src/sora/cognition/episode.py)
和共同故事运行时接线。本次核对 7 项经历测试已在全量中通过，并把迁移名单收成
`MIGRATION_IDS` 单一来源。跨日继续、多视角追加重评、重读不新增情绪、遗忘关闭经历
与评价、故事不写成用户事实，均有定向测试。详见
[交付范围、Verification 与限制](../compose/spec/c3-episode-shared-history.md)。
这不是完整 Memory/Appraisal 验收：没有用户可见的修正历史，也没有真实跨日重启证据。

**验收**：跨日重启仍能追溯原始事实、当时理解和后来修正；同一经历允许不同视角效价，
新解释不覆盖旧评价历史；重读负面记忆不自动强化情绪，后续修复可一起召回。
删除来源使相关摘要、评价和关系投影失效或重算，创作内容不变成用户现实经历。

### 11.4 深度检索、未来意图与可重建索引：Provider 质量门槛已达标，带限制验收

**依赖**：11.2-11.3 的一致状态、Episode/Link 与来源 revision。
**入口**：从实际上下文装配调用版本化中文预处理、实体/时间/Episode 候选，
按配置接入 embedding 与向量候选融合；把承诺保存为 Prospective Intention 并由到期/情境线索
提出候选。完成缓存回填、outbox 追平、影子 generation 校验/切换及回退，不能只递增计数。

**状态快照（2026-11-08）**：离线零 Provider 词法路径 open cn v1 **36/36**；
`validate_refs` 已收口至 **2.0 条/轮**（基线 809/80.9），粗粒度/打平两类质量债
已闭（S-B/S-C，见本节末尾 2026-10-10 增量）。E5 的双重否定守卫已由声明族
生成并覆盖形容词与 regard 动词两个族（`cognition/salience.py` 的
`_DOUBLE_NEGATION`；`test_salience_cues.py` 与 `test_memory_encoding.py`
合跑 468 passed / 9 skipped）。仍开放：真实 Provider 复跑与开放域语义质量
（11.4 不据此关闭）。本节正文为 append-only 历史记录且存在早于校准段的
乱序追加，**顺读以本快照与节末最新增量为准**（结构性整理已立项，见
plan-review §2.1 E13）。

**后续增量（2026-10-17；修掉上一片带进来的既有红，11.4 状态不变）**：
`0051_assertion_revision` 片落地后，`critical_baseline_assertions()` 的
投影追加了 `a.revision`，但**按下标**构造 `Assertion` 的那处读的是
`int(r[10])`——第 10 列是 `sal.basis AS salience_basis`，于是
`int('explicit_boundary')` 每轮抛 `ValueError`。该读路径的三个调用方在
`runtime/contributors.py` 与 `runtime/runs.py`，**每轮装配 prompt 都经过**；
运行时按设计把认知失败 fail-soft 吞成 unavailable（用户回合不被拖垮），
异常因此没有冒到日志，症状在三层外表现为「基线层整层消失」。
工作树实跑 **9 failed / 2701 passed**，与上一片自称的 2710 passed/0 failed
不可能同时为真。修法只改一个下标（`r[10]` → `r[11]`）。
新增门 `tests/test_assertion_row_projection.py`：把每个「手写下标读行」的
函数的 `keyword=r[i]` 与它 SELECT 投影第 i 列的**绑定名**逐个比对——
第一版只做越界检查，拿真实缺陷做变异时**照样绿**（`r[10]` 在 12 列里没越界），
改成按列名比对后 M1（还原真实缺陷）与 M2（动同文件另一个函数）双双转红，
且门自带正/负对照防「永远绿」。顺手清掉 `perf_baseline.py` docstring 的
`\S` 无效转义（全仓扫描其余为 0）。闭环读数：全量 pytest **2716 passed /
9 skipped / 3 xfailed / 0 failed**、`eval_all.py` **EVAL_ALL_OK**
（828 cases / 0 failed，其中 `c1-vector-rerank-contract` 由修前的
`5 == 1` 恢复为 5 passed）、`perf_all.py --quick` **PERF_ALL_OK**、
ruff 0.16.8 全范围绿、`doc_claims.py` DOC_CLAIMS_OK。
**本片不关闭 11.4**——真实 Provider 复跑、开放域语义质量与 H 类项逐条不变。
详见 `baseline-projection-column-drift-20261017.md`。

**交付进展（2026-09-22，未纳入提交基线）**：`rebuild_index` 不再只递增 generation。
它把仍有效的 assertion 缓存写入影子代，行数与过滤后的旧代一致才切换；
墓碑、非 active 和待删除目标不进入新代。校验失败时删除影子并保持旧代为 active。
定向测试见 `tests/test_embedding_outbox.py`。检索 trace 现写入 `filter_reason`：
候选来源、路由、分数、是否入选和过滤原因可回读。`0023_prospective_intent`
保存未来意图。2026-09-22 起，显式中文承诺由 `extract_user_intentions` 抽出，经 `RunController` 与记忆同一事务写入；记下承诺的那一轮不把自己提出来，后续用户话里出现线索才作为候选进入系统提示。到期在提出时关闭，完成后或遗忘来源后不再返回。
固定中文用例按属性问句结构覆盖改写、指代、最早/现在、
称呼矛盾更新后旧值退出当前检索，以及没有住址时返回空。别名表不是开放域改写，
当前事实的修复证据可随「现在」查询返回。删除缓存后重建从有效 assertions 主库补齐；
generation 与 space 不一致、已墓碑或已非 active 的迟到任务标为 dropped，不写回缓存。

**后续增量（2026-09-23；11.4 仍未验收）**：`sora-memory-retrieval-cn-v1` 的 IMP-01 暴露 confidence-only 重排漏掉显式重要偏好的问题。新增 evidence-linked、可修订且遗忘时失效的 `assertion_salience`，与 Assertion confidence 和多维 appraisal 分离；显式偏好/边界/降级由静态注入的 `RankingSignal` 处理。向量和词法排名用 RRF 融合，异构分数不直接相加。C1 离线质量数据集 v3 的 trace-driven evaluator v10 分开报告 FTS route、candidate pool、policy eligibility、baseline、逐个已注册 signal 的前缀 rank、完整 business rerank、final selection 与 abstain；当前正例目标 candidate/eligible/final Recall 均 11/11，abstain 5/5。两个 importance probe 的 baseline@3 为 1/2，`explicit_importance` 前缀阶段后为 2/2（gain 0.5），完整业务排序与 selected@3 也为 2/2；仍诊断/非门禁。evaluator v10 覆盖三个 user-predicate/entity-exact/FTS route overflow fixture；route-level neutral target Recall 0/3，salience-aware 3/3、每个 route rank=1，三条整查询的 selected Recall 也由 0/3 到 3/3。FTS 70 行投影 BM25 相同（含 tombstoned decoy），避免把相关性差异误记为重要度效果；两个路由候选重叠，selected 指标按整条查询解释而非单一路由因果。salience contract 16/16 按 extraction/revision/conflict/lifecycle 覆盖显式高/边界/无 cue/deemphasis/double-negation/重复 cue/修订/contradiction isolation/遗忘；memory write chronology 采用 process-local monotonic timestamp，最早/最新查询不依赖同 tick 下的 UUID tie-break；下一步拓展更广的冲突与跨时序 probes。真实语义检索、开放域重要度识别与真实 provider profile 仍未验收，不能据此关闭 11.4 或进入 11.5。
**后续增量（2026-09-24；11.4 仍未验收）**：Provider-backed 中文检索评测迁入
`sora-embedding-retrieval-cn-v1` v2，32 个稳定 case ID 覆盖 FTS、向量、封闭/开放改写和
拒答。加载器在触网前校验 case/fact 引用、跨组唯一 ID 与 FTS/vector 查询集合；请求结果按
API index 严格回填，验证维度/有限数值，并输出按 cohort 的质量错误 ID 和分开的请求/
批量/维度/延迟遥测。数据审查发现 v1 的 OPEN-02 把“用户叫小策”外推成户口本登记名；
该证据只支持日常称呼，不支持法定登记名，因此 v2 将其期望修正为 `abstain`，样本总数不变。
mock-provider 集成按新标签验证且未触网；此前两次真实 Provider smoke 属于 v1 历史样本，
不作为 v2 质量结果，也不据此关闭 11.4。
另将离线 C1 dataset v5 接入 typed `MemoryRetrievalDataset` 契约；DB fixture 创建前验证 fact
引用、case/probe ID、layer allow-list、confidence/limits 和 salience 操作/检查引用图。新增
`comparison_keys` / `comparison_basis`，在同一宽泛 likes 查询内把显式重要目标与无 salience
control 分开标注。Trace evaluator v12 按 target-control pair 分别统计 candidate/eligible
覆盖及 baseline/signal/business precedence；当前 4 个 eligible pairs 为 0/4 → 4/4 → 4/4，
仅是小样本诊断，不代表全局 salience accuracy。重要度 Recall 使用数据集参数化的
`importance_recall_at_k` + `importance_k`。`sensitive_to` 现在是可多值边界谓词，
“我对什么敏感”可以在高置信普通边界与显式关键边界竞争时优先关键边界。新样本继续由数据驱动；
新执行能力必须显式注册。
验证见评测 runner 与 2026-09-24 handoff 更新。
2026-09-24 继续把 C1 数据集保持在 v6、salience contract 升至 v2、evaluator 升至 v14：
新增 explicit low 与无 cue 端到端边界、三步 temporal repair、late commit 的
`occurred_at` 保留/排序检查，以及一个 5,000-control 的 data-driven salience scale corpus
（no-cue / explicit level-0 各 2,500）。Assertion 当前/历史冲突按 Evidence 的 event time
排序；`recorded_at` 与本机 sequence 保留系统获知和提交顺序，迟到但更早的事实进入历史而
不覆盖更新的当前值。“最早/以前”检索也按 event time 排序。检索 trace 显式输出 salience
projection，区分没有 salience row 与显式 level=0；scale fixture 在一个事务中批量写入，
指标报告 `case_ids` / `failed_case_ids`，并由统一 runner 校验计数和准确率。当前仍是本地
确定性质量/结构回归，不关闭真实语义检索、开放域 salience 或 11.4。
**后续增量（2026-09-24；11.4 仍未验收）**：继续审 Provider retrieval labels 与 AI 冷缓存路径。
Dataset v3 / 32 cases 修正 food-vs-beverage 与已有 job/pet/season 事实的范围标签；
`PredicatePrototype` 显式映射 `works_as`、`has_pet`、`likes_season`，无注册谓词仍拒答，
类别焦点必须整体被注册 prototype 覆盖，避免只凭「平常」等共享字误映射。prototype cache
冷填充现在按 `EMBED_BATCH_SIZE=32` 调用 `embed_many`：当前 18 个 prototype 文本由 18 次
embedding 请求降为 1 次，失败/缺项保留逐条 fallback。完整测试 667 passed，offline eval
7 PASS / 2 Provider SKIP / 173 cases，`perf_all.py` 18/18；SQL attribution 98.3 SQL/turn，
predicate route 的 `EXPLAIN QUERY PLAN` 仍用 `idx_assertions_active`，无新索引或关系表全扫。
验证细节见[性能覆盖](../compose/spec/performance-coverage-20260923.md)与
[评测 runner](../compose/spec/evaluation-runner-20260923.md)。未触发真实 Provider；11.4 仍需真实语义检索验收。
**后续增量（2026-09-24；11.4 仍未验收）**：C1 importance 诊断从 2 个 probe/2 个 query family
扩为 v7 / 3 个 probe，新增显式 level-0 comparator 与 `dislikes` relation 的独立 target；
RET-14 验证多值 dislike 回答。Typed retrieval-stage candidate diagnostics 现在保留
`salience.present/level/basis/status`，因此显式 level-0 不会和无 row 混为一类。当前 3 个目标
baseline@3 recall 2/3，explicit-importance 阶段 3/3；5 对同池 pairwise precedence 从 baseline
0/5 到 signal/business 5/5。离线 C1 主用例 14/14，salience contract v2 25/25（含 event-time、
late repair）。这些是更有区分度的确定性诊断，仍样本小且非门禁；真实开放域重要度/语义质量
未验收。验证及 handoff 见 salience ranking / evaluation runner 更新。
**后续增量（2026-09-24；11.4 仍未验收）**：C1 dataset 升 v8、quality evaluator 升 v16。
带时区的 fact `occurred_at` 与 fixture `recorded_at` 分离，数据集 case 新增 typed、
fail-closed `stage_order_expectations`，由实际 retrieval trace 验证 route/ranker/final-selection
顺序，而不注入动态代码。RET-02 将 late event-time 修复与显式重要度放在同一查询：Jan 2
高 salience 候选在 signal stage 排在 Jan 1 之前，但“最早”最终选择仍为 Jan 1；当前值仍为 Jan 3。
C1 仍为 14 个 retrieval cases、13 个 facts；对外 strict accuracy 保持 14/14。Ranker MRR 由
1.0 降至 0.9444 是本用例主动暴露的诊断权衡，不代表最终答案错误；最终时序选择仍为 100%。
该单项 stage-order 约束成为离线门禁；importance Recall / pairwise 仍非门禁，Provider 未连接，
路线图 11.4 继续开放。详细实现与验证见评测 runner 和 2026-09-24 handoff。
当前全量验证：pytest 669 passed；统一离线评测 7 PASS / 2 Provider SKIP / 174 passed；
`perf_all.py --quick` 8 步 PASS，10 个长场景跳过。完整报告见
`core/dist/eval-report-event-time-stage-v8-20260924.json`。
**后续增量（2026-09-24；11.4 仍未验收）**：C1 dataset 升 v9、quality evaluator 升 v17；
新增静态共享 `MULTI_VALUED_PREDICATES` 定义，避免 extractor 与 store 对多值语义各自维护。
Bounded extractor 现在能保存明确陈述的多只宠物，`has_pet` query prototype 复用既有 predicate route；
普通宠物 facts 不因类别被自动升权。RET-15 验证两只宠物均能召回；IMP-04 比较低 confidence、
显式重要的金鱼与高 confidence、无 cue 的猫。C1 现为 15 facts / 15 cases / 4 importance probes，
四个目标 Recall@3 为 4/4，baseline 0.75 → signal/business 1.0；6 个 pairwise controls 从 baseline
0/6 到 signal/business 6/6。指标仍属小样本诊断。最终 strict accuracy / temporal selection 1.0；
ranker diagnostic Hit@1/MRR 0.9/0.95 暴露 salience 与“最早”时序语义的可见取舍。全量 pytest
674 passed，离线 eval 7 PASS / 2 Provider SKIP / 176 passed，`perf_all.py --quick` 8 步 PASS /
10 长场景跳过。Provider 未连接，11.4 继续开放。

**后续增量（2026-09-24；11.4 仍未验收）**：检查 AI prototype 冷缓存批量路径时发现，
Embedding 响应缺失或格式错误的 `index` 会按响应位置猜测输入归属；重复 `index` 也可能覆盖向量，
导致 embedding 静默关联到错误文本。现仅接收唯一、有效的整数 index；缺失/重复槽位返回 `None`，
沿既有调用方逐项 fallback。HTTP mock 回归覆盖乱序、缺失和重复 index；未请求 Provider，
不改变 18 个 prototype 文本由 18 次请求合并为 1 次的批量策略，也不构成语义质量提升。
全量 pytest **676 passed**；统一离线评测 **7 PASS / 2 Provider SKIP / 176 passed / 0 failed**；
全范围 Ruff PASS；`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**。
真实 Provider 与开放域语义检索仍未验收，不关闭 11.4。

**后续增量（2026-09-24；11.4 仍未验收）**：共享向量工具现在验证数值/float32 边界，
`NaN`/无穷值及格式错误向量只影响其所在 batch 槽位；prototype 与 embedding cache 对该项
逐条 fallback。FTS hard-filter 后的向量 cosine 对坏值 fail-closed 为 0，避免 `NaN` 比较绕过
拒答阈值。HTTP mock 三事实用例由 1 batch + 3 fallback 降为 1 batch + 1 fallback；最近邻、
prototype、cache 写入均有回归覆盖，无 Provider 请求。全量 pytest **683 passed**，离线 eval
**7 PASS / 2 Provider SKIP / 180 passed / 0 failed**，Ruff PASS；
`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**。真实 embedding/开放域质量仍待验收。

**后续增量（2026-09-25；11.4 仍未验收）**：补上 salience 的 evidence-binding 评测盲点。
此前只检查“句子里有重要度 cue”，现在 dataset v10 / salience contract v3 为抽取 case 声明
`expected_assertions`，逐项验证 cue 是否绑定到正确的 subject/predicate/object。新增四个
binding cases：不同对象的前后 cue、无明确指代的“这很重要”，以及 `记住：我叫阿策` 的正向
绑定；产品 extractor 只有明确回指或无对象 explicit deemphasis 才继承上一事实，其余
fail-closed，不做开放域共指推断。C1 catalog evaluator 升 v18，主检索仍 15 cases；
直接质量评测 15/15、salience contract 29/29、scale 1/1，真实 Provider 与开放域质量仍未验收。
全量 pytest **690 passed**（2 个上游弃用警告），统一离线 eval **7 PASS / 2 Provider SKIP /
180 passed / 0 failed**，`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；随后完整
`perf_all.py` **18/18 PASS**（含 shell build、真实 Core + 浏览器 e2e、frozen smoke 与长场景）。

**后续增量（2026-09-25；11.4 仍未验收）**：Provider-backed embedding evaluator 的向量解析
与 runtime cache/prototype rewrite 统一复用 `sora.ports.embedding.parse_embedding_response`
和 `sora.vector_math`；bool、字符串、NaN/Inf 和
float32 越界值统一 fail-closed。新增 Provider mock 越界回归，不改变质量标签、请求策略或
Provider 默认跳过。真实 Provider 与开放域语义质量仍待验收。

**后续增量（2026-09-25；11.4 仍未验收）**：把 Assertion 索引入队从单条热路径收束为
批量端口。`RunController._index_assertions()` 优先调用
`EmbeddingIndexStore.enqueue_from_assertions()`；对 3 个有效事实的隔离 SQLite 对照为
逐条兼容入口 **15 条 SQL**、批量入口 **5 条 SQL**。一个事务内只读一次 generation、
一次状态 `IN`、一次 tombstone `IN`，并用 executemany 写 outbox；missing、非 active、
tombstone 及重复输入保持既有语义，旧版 indexer 或批量异常仍逐条回退。
`explain_hotpaths.py` 已把 Assertion / tombstone 主键计划纳入门禁，没有新增索引或
Provider 请求。定向测试 **27 passed**，`perf_all.py --quick` **8 步 PASS / 10 个长
场景跳过**；最终全量 pytest **691 passed**，统一离线 eval **7 PASS / 2 Provider SKIP /
180 passed / 0 failed**，完整 `perf_all.py` **18/18 PASS**；真实 Provider、开放域语义
质量和 11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：收紧向量重排边界。新增
`VectorCandidateScope` 与 `VECTOR_RERANK_LIMIT=5`，primary retrieval 的有序候选以
`lexical_top_k` scope 交给 vector；兼容 `allowed_ids` 入口也会截断到这五个候选，向量
不能把全量 cache 的高相似事实带入答案。运行时 trace 记录 lexical ids、scope 元数据、
vector rank/score 和 vector ids。六事实回归把 scope 外事实的向量设为最高相似度，仍验证
它不会进入 context；
没有新增 route、索引或 Provider 请求。定向 scope/runtime 回归 8 passed；全量 pytest
697 passed；统一离线 eval 7 PASS / 2 Provider SKIP / 185 passed / 0 failed；完整
`perf_all.py` 18/18 PASS。开放域语义检索、真实 Provider 和 11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：把 vector scope 从运行时回归提升为独立
离线评测。新增 `sora-vector-rerank-scope-cn-v1` v1：5 个 case 覆盖 likes、has_pet 的
64 候选 adversarial scope 外排除与 scope 内 rerank@1、sensitive_to 的 scope 内
rerank@1，以及 salience relevance tie-break，均走真实 SQLite `EmbeddingIndexStore`，
不触网、不改变 C1 主质量标签。`candidate_scope` 4/4、`vector_rerank` 2/2、
`salience_precedence` 1/1；`eval_all.py` 当前为 **8 PASS / 2 Provider SKIP /
190 passed / 0 failed**；同一结果已接入 C1 `retrieval_stages.vector_rerank`。真实
Provider、开放域语义检索和 11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：继续扩充 salience 的多值 pairwise
覆盖，但不把它升格为开放域质量。`sora-memory-retrieval-cn-v1` 升为 v11，新增
`sensitive_to` 的第二组目标/对照（“拥挤场合” vs “寒冷”），当前为 17 个 facts、
15 个主 retrieval cases、5 个 importance probes、7 个 eligible pairs；likes、
sensitive_to、dislikes、has_pet 四类主题均有对照。Importance baseline Recall@3
为 3/5，explicit-importance signal/business 为 5/5；pairwise baseline 0/7 →
signal/business 7/7。Catalog evaluator 升为 v19，真实 Provider、开放域 salience
与语义检索仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：为 salience 诊断增加通用
`ImportanceProbeTrace.cohort` seam。runner 根据 probe 引用事实的 predicate 自动生成
cohort，并将同一 pairwise/Recall 聚合按 cohort 输出；当前 likes、sensitive_to、
dislikes、has_pet 分别为 3/2/1/1 个 pair。旧质量报告没有 `by_cohort` 时仍可读取，
因此没有破坏历史报告。Catalog evaluator 升为 v20，未新增 SQL route、索引或 Provider
请求；真实 Provider、开放域 salience 与语义检索仍未验收。

**后续增量（2026-09-26；11.4 仍未验收）**：首次完成数据集级**真实 Provider 语义
检索评测**。经 `--dry-run` 校验请求计划（67 inputs → 3 embedding batches，上界
9 requests）后，`eval_all.py --include-provider` 用用户环境配置的 OpenAI 兼容
embedding（主机 `api.siliconflow.cn`，`BAAI/bge-m3`，1024 维；密钥只在环境变量，
不入仓库/报告/日志）实跑 `sora-embedding-retrieval-cn-v1` **v3 全量 32 case**：
`embedding-chinese-provider` **7/7 PASS**（FTS/vector/fused/rewrite/open_rewrite/
library_raw/vector_policy 七组含拒答），统一评测 **10 PASS / 1 Provider SKIP /
208 cases / 0 failed**。这满足验收条款"真实 embedding 的质量另记 profile/版本/
样本"对该数据集版本的要求；开放域重要度识别与长期 provider profile 质量曲线
仍开放，11.4 是否验收留给用户确认。

同片将每轮三视角 episode appraisal 收束为批量 seam
`add_episode_appraisals_on`：批次共享 1 次 episode 检查 + 1 次按视角 GROUP BY 的
MAX(revision) + 1 次 executemany INSERT，视角为已校验三值白名单、SQL 全字面量
（IN 子句固定三槽占位符，不拼接语句；Mimosa 钩子拦截过 f-string 方案后重构）。
单条 `add_episode_appraisal_on` 保留为批量退化形式，`runs.py` 每轮路径改为
注册一批 entries，同批同视角仍得顺序 revision、supersedes 语义不变。
SQL attribution（provider=disabled，10 turns，同一 fixture）：
`emotion:add_episode_appraisals_on` **9.0 → 3.0 条/轮**，全轮 **86.3 → 80.3**；
`commit_many` 14.0 与 `validate_refs` 8.0 不变，列为下一批候选。
验证结果：全量 pytest **777 passed**；统一离线评测 **9 PASS / 2 Provider SKIP /
201 cases / 0 failed**；Provider 评测 **10 PASS / 1 SKIP / 208 cases / 0 failed**；
`perf_all.py --quick` **8 步 PASS / 10 长场景跳过**。基线与边界详见
[ai-runtime-polish-20260926](../compose/spec/ai-runtime-polish-20260926.md)。

**后续增量（2026-09-26；11.4 仍未验收）**：检索/记忆提交热路径第二批收束。
`commit_many` 的 trace 写入由逐变更 INSERT 改为 executemany 单语句；
同批 owner 引用同一份 cycle evidence 时，同组 refs 免重复校验（事务持单写锁，
先前校验过的 refs 不可能失效），`validate_refs` 8.0 → 3.0 条/轮、
`commit_many` 14.0 → 8.0，全轮 **80.3 → 69.3 条/轮**（两批累计
86.3 → 69.3，-19.7%）。`validate_after` 的解析保持 apply 顺序——曾尝试
前置合并校验，被 `test_send_commits_evidence_assertions_and_owners_together`
当场抓住（闭包依赖同批先行的 apply 产物），已回退；这一语义约束已写入
注释。同片为 `OpenAICompatibleEmbedding` 增加 (model, text) 有界 LRU
（512）：伴侣查询高度重复，命中即省 ~0.7s 单批 provider 往返（32-case
评测遥测 p50 706ms / p95 2437ms）；混合批内命中与未命中不扰动批量边界与
顺序，缓存进程内有界。查询向量与词法并行的伪优化经长杆分析不做（词法仅
几十毫秒、embedding 才是长杆），懒加载 factory（无候选不请求）不变。
准确性零回归：统一评测（环境清空、纯 DPAPI 文件解析）**10 PASS / 1 SKIP /
209 cases / 0 failed**，检索契约 101、质量 15/15、生命周期 5/5、向量重排
5/5、真实 Provider 7/7；Provider 32 case 分组准确率全部 1.0，当前数据集
无可修失败用例，开放域重要度与 11.4 继续开放。验证结果：全量 pytest
**783 passed**；详见[retrieval-opt-20260926](../compose/spec/retrieval-opt-20260926.md)。

**后续增量（2026-09-26；M1 对话质量闭环）**：执行
[persona-dialogue-quality 计划](../plans/2026-09-26-persona-dialogue-quality.md)。
`run.preparation` 计时接线完成（一个回合一份 trace，取消/异常/准备失败均收口，
`first_token`/`turn_cost` 产物含该 stage）。人格文本收束为静态版本化
`PersonaProfileRegistry`（conversation-v1 + A/B 基线 conversation-v0，
不可变 allow-list，无动态插件）。新增 `sora-persona-dialogue-v1` 数据集
（8 case 七类意图）与 content-free 契约评测 `m1-persona-dialogue-contract`
（离线 8/8 PASS：boilerplate 0、coverage 1.0、truth 1.0；自然度列
manual-review，不冒充自动化验收）。Provider A/B（`m1-persona-dialogue-provider`）
预算先于网络、未配置 SKIP，实跑待用户配置 Chat 网关；盲评生成器
`compose_persona_review.py` 就绪。语音真机人工验收清单单独建档
（persona-voice-acceptance-20260926），不以 mock 冒充真实播放。
验证：全量 pytest **811 passed**；离线评测 10 PASS / 3 Provider-SKIP /
210 cases / 0 failed；`perf_all.py --quick` 8 步 PASS。详见
[persona-dialogue-quality-20260926](../compose/spec/persona-dialogue-quality-20260926.md)。

**后续增量（2026-09-25；11.4 仍未验收）**：把 Provider embedding 的批量上限与
连接复用收回 `OpenAICompatibleEmbedding.embed_many()` adapter：内部固定按
`EMBED_BATCH_SIZE=32` 分批，一次调用复用一个 `AsyncClient`，response index 在 batch
内解析后恢复到全局输入位置。现有 runtime 调用方请求计划不变；34 输入的直接调用
回归为 32+1 两个请求。全量 pytest **700 passed**，统一离线 eval **8 PASS / 2 Provider
SKIP / 190 passed / 0 failed**；没有真实 Provider 请求，11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：Provider semantic evaluator 的
`_embed()` 与 runtime 共用 `EMBED_BATCH_SIZE=32` 请求上限；当前 67-input fixture 的
dry request plan 为 3 个 embedding requests（32+32+3），每个 batch 独立记录 telemetry
并严格校验 index/维度。没有改变质量标签，真实 Provider 仍需显式 opt-in。

**后续增量（2026-09-25；11.4 仍未验收）**：Provider `EMBED_METRICS` 增加可选
`quality_cohorts`，按 expected fact predicate 输出跨主题诊断，并用
`<quality-group>:<case-id>` 避免同一 case 在 raw/policy/rerank 阶段碰撞。catalog
evaluator 升为 v4；同时增加独立 `abstention_quality` 统计 true/false abstain。旧报告
和既有 gate 保持兼容，真实 Provider、开放域语义质量仍未验收。

新增 `eval_embedding_chinese.py --dry-run` 作为显式 Provider 调用前的本地检查：
当前 dataset v3 会报告 67 inputs、3 个 embedding batches、8 个 quality groups 和
14 个 expected-abstain cases，不发送网络请求。真实质量仍需用户确认后 opt-in。

**后续增量（2026-09-25；11.4 仍未验收）**：收紧 Provider telemetry 的可接受边界。
统一 parser 现在校验 `abstention_quality` 的 expected/predicted 与
true/false abstain 守恒、整体 case inventory，以及 `by_cohort` 的计数、case-id
分区和全集覆盖；历史报告缺少该可选字段时仍保持兼容。新增 dry-run 网络隔离回归，
67 个输入仍固定规划为 `32+32+3`，未配置 Provider 也不会发请求。此次只增强报告
可靠性和显式 opt-in 前安全检查，没有产生真实 Provider 质量结论，开放域语义检索与
11.4 仍未验收。验证结果：全量 pytest **702 passed**；统一离线评测
**8 PASS / 2 Provider SKIP / 190 passed / 0 failed**；`perf_all.py --quick`
**8 PASS / 10 个长场景跳过**。

**后续增量（2026-09-25；11.4 仍未验收）**：为业务排序增加可扩展但静态的
`RankingSignalRegistry` seam。`CognitionStore` 可接收不可变 registry，统一校验
signal 名称/`score()` 形状并按名称选择 allow-listed profile；旧 tuple 注入兼容，
两者同时传入 fail-closed。默认 explicit importance 排序、hard filter、向量 scope、
SQL route 与 Provider 行为均不变。该 registry 不扫描用户目录或执行动态插件，后续新增
rank signal 只需独立实现、注册和增加对应评测，不必改动检索调用方。
验证结果：ranking 定向回归 **5 passed**；全量 pytest **704 passed**；统一离线评测
**8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；`perf_all.py --quick`
**8 PASS / 10 个长场景跳过**；随后完整 `perf_all.py` **18/18 PASS**。真实 Provider、
开放域语义检索和 11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：将
`OpenAICompatibleEmbedding` 的 `httpx.AsyncClient` 生命周期收回 adapter。首次非空
请求惰性创建，后续 batch 和调用复用同一连接池，Core 在 gateway 退出后通过
`EmbeddingClient.aclose()` 关闭；disabled adapter 保持同一 no-op 接口。空输入、批量
上限、响应 index、坏向量 fallback、Provider 默认关闭均不变。mock 回归确认两次调用
只创建一个 client，关闭后继续使用 fail-closed。验证结果：全量 pytest **705 passed**；
统一离线评测 **8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；完整
`perf_all.py` **18/18 PASS**。真实 Provider 和开放域语义检索仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：收紧 configured vector rerank 的
Provider/SQLite 协作边界。`EmbeddingIndexStore` 新增惰性的 `query_vector_factory`
入口：先读取 lexical scope 内的 cache 并执行 hard filter，确认有候选后才生成 query
embedding，并在同一次读取结果上完成 vector rank；`RunController` 通过 callback 接入。
cached 路径避免第二次 vector-cache SQL，uncached 路径不触发 Provider 请求。旧
`query_vector` 入口兼容，scope、时序、salience 和 fallback 语义不变。验证结果：全量
pytest **706 passed**；统一离线评测 **8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；
完整 `perf_all.py` **18/18 PASS**。真实 Provider 与开放域语义检索仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：为 Provider 评测增加显式请求预算保护。
`eval_embedding_chinese.py --max-requests N` 与统一入口
`eval_all.py --max-provider-requests N` 在任何网络请求前检查保守上界；当前 rerank
开启时为 3 个 embedding batches + 6 个潜在 rerank requests，即上界 9，未启用 rerank
时为 3。超限直接输出 `PROVIDER_BUDGET_FAIL`，不触网；旧默认 skip 和质量 gate 不变。
这只保护费用与请求数，不产生真实 Provider 质量结论。dry-run budget 回归通过。
统一 runner 会把预算拒绝记录为 `SKIP`，不把用户主动设置的上限误报成 quality failure。
验证结果：全量 pytest **708 passed**；统一离线评测 **8 PASS / 2 Provider SKIP /
192 passed / 0 failed**；`perf_all.py --quick` **8 PASS / 10 个长场景跳过**；
`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。真实 Provider 与开放域语义
检索仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：将 bounded lexical route 的预取顺序
收束为静态 `CandidatePrefetchRegistry`。生产默认只注册 `salience_aware`，
`neutral` 仅用于离线 counterfactual；registry 在装配时校验 policy 名称、
typed `order_spec()` 形状和唯一性，policy 不返回 raw SQL，固定 route prefix 由 renderer
统一生成；扩展通过返回新 profile 完成，不扫描用户目录或执行动态插件。policy 只控制
route limit 之前的候选排序，hard filter、后续 RankingSignal、
向量 lexical scope 和 final selection 不变，不能借此扩大召回；未注册 policy
fail-closed。候选 scope/retrieval 定向测试 **101 passed**，全量 pytest **712 passed**，
统一离线评测 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**，完整
`perf_all.py` **18/18 PASS**。真实 Provider、开放域语义检索和 11.4 仍未验收。

**后续增量（2026-09-25；11.4 仍未验收）**：将性能探针从 `perf_all.py` 内部 tuple
步骤收束为静态 `PerformanceRegistry`。每项现在有稳定 ID、组件、门禁属性和长场景
属性；默认仍执行全部 18 项，并支持 `--only` / `--component` 选择 allow-listed
profile，优先服务 `ai-runtime`、`cognition` 和 shell/distribution 的分层性能回归。
registry 不扫描用户路径、不执行动态命令；新增探针只需注册 `PerformanceSpec` 与
对应脚本/回归。性能目录与 SQL attribution 定向测试 **12 passed**；performance-suite
与 reporting 定向测试共 **17 passed**；全量 pytest **737 passed**，
统一离线评测 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**，完整
`perf_all.py` **18/18 PASS**。实现与验证详见性能覆盖和本片 handoff。

同一片继续将 `stmt_attribution.py` 的模块映射收束为静态
`SqlAttributionRegistry`，按最长 module prefix 解析并保留 `OTHER` fallback；新增
`--json-out` 机器报告，分离每组件 SQL、每 caller SQL 和 matched-turn 增量，避免
后续性能看板重复解析人类输出；`OTHER` 与 `<unknown>` coverage 分开，报告明确是
innermost SQL caller attribution，不是数据库成本或产品 SLA。该报告只记录语句条数/
结构，不把跨机器墙钟时间变成门禁。

随后新增 `offline-v1` 组合报告：将 `eval_all.py` 的质量 artifact 与性能 JSON
挂到同一离线 profile，但保留两套 component taxonomy 和各自的守恒/门禁口径；
未采集性能项显式保留，不把 C1 准确率、SQL caller attribution 或 Provider latency
混成单一分数。组合只读本地 JSON，不触发 Provider。当前组合器回归
`test_reporting.py` 与 performance-suite 定向测试 **7 passed**，全量 pytest **737 passed**。

`perf_all.py --json-out` 已纳入 profile pipeline，输出 selected profile 的
PASS/FAIL/SKIP/MISSING 与 gating failures；组合器在静态 catalog 校验后再挂接，
因此后续 AI runtime、检索和记忆性能探针可以按 profile 增量加入，而不改变既有
质量报告口径。

随后将 `first-token`、`turn-cost`、`cancel-latency` 三个 AI Runtime 探针结构化为
`performance-metric` artifact，按 catalog 接入同一 profile；当前 SQL attribution
与三项 AI Runtime 指标共 4 个 performance measurements，仍不把墙钟观察值当成
跨机器性能 SLA。

随后将 `turn-baseline`、`startup`、`db-growth` 接入同一 artifact schema，当前
离线 profile 已覆盖 7 个 performance measurements；SQL/AI/存储指标仍按 catalog
和 component 分开解释，不合并成单一性能分数。

`prompt_assembly.py` 也已接入同一 `performance-metric` artifact schema：
`--json-out` 记录 serial/gather、同进程比值、winner 和稳定的 prompt-read step
ID。运行时仍保持串行读取；该探针只把既有结论纳入可组合 profile，不把本机墙钟
变成跨机器 SLA。当前离线 profile 的 performance measurements 为 **8**，
Provider 未连接。

同一片将 Core 的可选 prompt context 收束为静态
`PromptAssemblyRegistry`：默认来源有稳定 step ID/顺序，`RunController` 支持
注入额外 allow-listed handler，未知或缺 handler fail-closed，单个来源异常只跳过
该片段。该 seam 不扫描用户目录、不执行动态插件，也不改变记忆所有权和 Provider
边界；`test_prompt_registry.py` 覆盖 profile 不可变性、选择校验和运行时扩展接线。

同一片将实体、共同经历、记忆事实、abstain/clarify policy 和 tool policy 收束为
typed `ContextItem`，统一经过 `PromptContextBuilder` 的 required/priority/token
budget 选择；trace 保留 provenance、included/dropped IDs 和 required overflow，
不复制 prompt 正文。默认预算 4096，synthetic 24-item/3-section probe 选择 13、
丢弃 11，section usage 为 entities/memory/reflection **76/95/76** tokens。
当前工作区 Verification：全量 pytest **746 passed**，完整 `perf_all.py`
**18/18 PASS**，Provider 默认未连接。

随后把 budget 也收束为不可变 `ContextBudgetRegistry`：section 上限与全局上限
分层执行，drop trace 区分 `section_budget` 和 `global_budget`，新增 section 只需
注册 `ContextBudgetSpec`。当前 synthetic probe 使用 entities/memory/reflection
三组 section，usage 为 76/95/76 tokens，builder median 约 0.02 ms；这只是
同机观察，不是绝对 SLA。

同片顺带修复 migration CLI 的一次性 handoff token 偶发以 `-` 开头、被 argparse
误识别为 option 的边界：新 token 使用固定 `sora_` 前缀，保留一次性 hash 校验和
安全性。`test_migration_cli.py::test_prepare_then_accept_cli` 已回归。

随后将实际 C1 retrieval selected keys 接入 `context_budget` 诊断。default
4096-token 与 stress 128-token/18 noise profile 下，context recall、abstain
safety、importance target retention 和 required policy retention 均为 1.0；
stress 丢弃 250 个 noise items。C1 evaluator 升为 v21，质量诊断 registry 当前
为 23 项；required policy retention 为 gate，其余为 advisory。当前统一离线评测
仍为 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**，全量 pytest
**748 passed**，真实 Provider、开放域语义检索和 11.4 仍未验收。

为避免 context budget 只停留在 synthetic probe，`RunController` 现在提供可选
`ContextTraceSink`，只发布最终 `PromptContextBuildResult.as_trace()` 的
provenance/selection metadata；`context_eval.py` 也提供 runtime trace 的聚合
函数。定向 fixture 已验证该 seam 与真实运行时最终选择一致，Provider 默认仍关闭，
尚未把完整 C1 报告切换为 runtime trace。

随后将该 seam 接入完整 C1 离线评测：真实 SQLite retrieval 和
`RunController` 在 default 4096-token、stress 256-token/18 noise profile 下执行，
fake model 不触网。runtime default context recall 为 **1.0**；初版 stress 为
**0.9833**，暴露 RET-04 因事实 JSON 重复字段与内部 ID过长而丢一项。随后将
memory fact prompt payload 压缩为 `s/p/o/c/src/t`，provenance 仍留在 trace；
runtime stress 的 context recall、answerable accuracy、importance/policy retention
均回到 **1.0**，只丢弃 2 个低优先级 noise/optional items。这个差异保留为
advisory，required policy retention 才是 gate；C1 evaluator 升为 v22，质量诊断
registry 为 **28** 项，仍不宣称开放域模型质量或 11.4 验收。

该优化后的当前工作区 Verification：全量 pytest **755 passed**，完整
`perf_all.py` **18/18 PASS**；统一离线评测 **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**；组合趋势 **2 series / 28 diagnostics /
0 regressions / 0 gate failures**。Provider、开放域语义质量和 11.4 仍未验收。

当前 C1 检索/重视度指标又通过 `QualityDiagnosticRegistry` 投影为 23 个可追踪诊断，
并可由 `compose_offline_trend.py` 生成 JSON/HTML 趋势视图；缺失指标保持显式
`missing`，不会被误算为 0。多个 profile 比较时，higher/lower 指标和 cohort 会
产生可追踪 delta/regression。

仓库内历史 salience-binding 报告已与当前 profile 完成一次真实两版本对照：
2 series、18 diagnostics、0 regression、0 gate failure；后续可将每次离线评测报告
作为长期趋势输入。统一组合入口现在支持 `--fail-on-gate`，只有 allow-listed gate
regression 才阻断，advisory regression 只进入报告。

组合 profile 同时自动投影带 metrics 的质量 evaluation，因此 C1 的检索阶段、
importance pairwise、salience contract、vector rerank 与 cohort 诊断可以和 AI
性能报告一起追溯；没有 metrics 的契约测试不会被误算为质量指标。

质量诊断 projection 另外保留 compact `failure_samples`，只从 allow-listed
case/stage 错误字段生成稳定、去重后的证据，不写入原始记忆或 fixture 文本。
多 profile comparison 输出 `failure_sample_delta` 的新增/消失样本和数量变化；
它不替代数值 regression，也不把样本出现直接升级为 gate。`--fail-on-gate`
仍只阻断静态 `RegressionPolicyRegistry` 标记的 gate 指标，advisory 只进入报告。
当前工作区 Verification：全量 pytest **746 passed**；统一离线评测
**8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；历史 salience profile
对比 **2 series / 18 diagnostics / 0 regressions / 0 gate failures**，
failure sample delta **0 → 0**；Provider、开放域语义检索与 11.4 仍未验收。

质量侧同步引入 `EvaluationRegistry` 与 `eval_all.py --component`，C1 可以作为
检索/记忆 profile 独立运行，报告写入实际 selected IDs/components；这只是评测
执行分层，不改变质量 gate，也不把 Provider skip 当成通过。
该 profile 的定向 catalog 测试 **3 passed**，C1 组件运行结果为
**3 PASS / 1 Provider SKIP / 121 passed / 0 failed**；随后全量 pytest **733 passed**。

2026-09-22 用 SiliconFlow 的 `BAAI/bge-m3`（1024 维）与
`BAAI/bge-reranker-v2-m3` 跑了 6 条样本，密钥未写入仓库。
同日查询和事实改为 `encode_*_for_embedding`（`status-predicate-v3`）：
短词串加互斥时效词，住址编码不带「时效现在」，颜色问句只编码「颜色」。
	无约束最近邻另加余弦下限 0.78。六问 `VECTOR_RAW_GATE` 现为 pass（住址 0.5949、颜色 0.5543 被下限拒绝），
这是标注集加固定下限，不是开放域语义检索。因此这不是 11.4 验收。未配置时仍是 `embedding=disabled`。
时序、矛盾和拒绝臆造仍由 `facts_for_query` 约束：检索、向量融合和评测共用。余弦不能单独填空。
同日接上查询向量来源后全量曾为 475 passed；把承诺接入回合后曾为 490 passed；
接上共享策略后曾为 491 passed；`status-predicate-v3` 后仍为 491 passed。
开启 embedding 时由 `ports/embedding.py` 对编码后的问句取查询向量，只在策略允许的 FTS 已选 id 内重排；空选择不请求。
configured 时 `drain_outbox` 对空 payload 和重建留下的空行调用 `encode_fact_for_embedding`；disabled 不请求。
环境配齐 embedding 时 Core 启动才把状态翻成 configured。已有非空旧向量不会自动重算。
同日接上事实缓存回填后全量曾为 495 passed。
	同日词法解析不到谓词时，运行时把原句对封闭谓词原型做余弦分类，再把规范问句交给 `interpreted_as`；时序词走 `_earliest_query`，现含「从前」等历史词，不靠余弦覆盖。问句里「什么/啥」后的类别字必须出现在原型文本里，否则拒答。likes/dislikes 用口语示例句；职业、宠物、季节是未记录原型。词法路径对改写句仍空。全量现为 497 passed。
	同日脚本 `FTS_GATE pass`，`FUSED_GATE pass`，`VECTOR_RAW_GATE pass`，策略门 `VECTOR_GATE pass`，脚本退出 0。
	`VECTOR_REWRITE_GATE pass`（爱吃/喝落到 likes，不爱吃落到 dislikes，宠物/季节拒答；不是新加问句正则）。
	`VECTOR_OPEN_REWRITE_GATE fail`（7 句 1 失败：户口本仍分类为空；从前自称落到旧名，外号/听歌/上瘾因类别字不在原型文本里拒答）。
	`VECTOR_LIBRARY_RAW_GATE pass`（颜色/年龄被下限拒绝）。
	`VECTOR_RAW_GATE pass`、`VECTOR_GATE pass`、`VECTOR_REWRITE_GATE` 和更大库下限都不证明开放域语义检索。封闭原型加示例句仍不是开放域 NLU。不要为户口本加正则。
	详见[未验收记录](../compose/spec/c4-retrieval-index.md)。不要把 11.4 标成验收，不进入 11.5。

**验收**：固定中文多日用例覆盖改写、指代、时序、矛盾更新、修复证据与拒绝臆答；
检索 trace 说明候选来源、过滤原因和进入上下文的内容；意图过期、已完成、已忘记时不会重复触发。
关闭向量仍可运行 FTS；删除索引可从有效主库/缓存重建；重建中遗忘、迟到任务、空间不匹配
均不能恢复失效内容。真实 embedding 的质量另记 profile/版本/样本，替身不算实服验证。

**当前校准（2026-09-26）**：新增不可变 `ObjectScopeRegistry`，将
`color`、`food`、`drink` 作为可扩展对象域接入 `PredicatePrototype`、
`QueryIntent` 和 retrieval hard filter；对象域不由 UI 或 Provider 持有。
同一显式 `api.siliconflow.cn / BAAI/bge-m3 / 1024d` profile 连续两次运行
`sora-memory-retrieval-open-cn-v1` 的 36 个 held-out case，均为 **36/36 PASS**：
final Recall@5 **1.0**、false-answer rate **0.0**、temporal consistency **1.0**、
importance coverage/business accuracy **1.0/1.0**、trace completeness **1.0**；
预算为 **42 inputs / 32+10 / 2 requests**。11.4 状态为
`accepted-with-limitations`，进入 11.5；离线 diagnostic、干净 Windows、真实
Shell/UI、长期稳定性、签名和发布验收仍单独开放。

**后续增量（2026-09-27；诊断，未改生产代码）**：复测确认 11.4 的 Provider 门槛读数不变
（真实 embedding profile 36/36），但**离线零 Provider 词法路径仍是最大质量缺口**：
`c1-open-memory-retrieval-quality` 为 14/36（answerable final Recall@5 0.1538、
temporal 0/5、importance eligible pair 0/5、拒答 false-answer 0.0）。用仓库外探针逐 case
统计后定位到单一根因：**22 个失败 case 全部**是 `_parse_query` 未产出
(subject, predicate)（anchor 退化为整条问句），导致资格门把池内 50 条候选
**100% 判为 `no_literal_match`**；其中 6 个 case 的期望事实已在候选池内仍被拒
（对这 6 个，约束是门而非召回）。`temporal_selection` 与 `importance_ranker` 的 0 分
是同一根因的下游（eligible 恒空 → 无法形成 pairwise、无处施加时间序）。
下一片的设计（可插拔 `QueryInterpreterRegistry` + focus_terms/库内词表接地 +
资格门增加 predicate 相同即通过）与预注册验收口径（含「拒答安全一票否决」和
「新解释器必须在数据集之外自造问法上工作」的反过拟合自查）写在
[开放域检索质量评测](../compose/spec/open-retrieval-quality-20260926.md) 的
「追加诊断（2026-09-27）」节。同轮 AI 回合 SQL 复测为 67.3 条/轮，未变化。

**后续增量（2026-09-28，同日第二条；记忆写入与人格两侧的实测）**：详见
`docs/compose/spec/extractor-generality-20260928.md` 与
`docs/compose/spec/companion-self-life-20260928.md`。要点：抽取器普适性做成常驻门禁
`sora-extractor-generality-cn-v1`（42 条按人话标注），修正前应记住的事实精确召回
**7/24=29%**、误抓 2 条，补声明词槽与新框架后 **23/24=96%、误抓 0**；顺带查出
`works_as`/`likes_season` 检索侧注册齐但**没有任何抽取规则能产出**，而评测集是直接
`upsert_assertion` 注入的，于是整条链路一直全绿；真实浏览器又查出面板标签表只有 5 个
谓语，新谓语会露出英文原名（已做成跨语言栅栏）。**（两处都是发现时的读数，同日已修、不是现状：`works_as`/`likes_season` 现有规则框架可产出，面板标签覆盖全部 12 个声明谓语，由 `test_predicate_labels.py` 跨语言固定。）**写入侧新增规则/语义双路的 seam
（`cognition/extractors.py`，四处调用点改走 pipeline，默认仍是纯规则、零 Provider）；
本地哈希 n-gram 语义路被实测否决（`我平时喝美式` 以 0.577+margin 0.577 判成 `has_pet`，
第三方陈述与有用区间重叠 ⇒ 无阈值可分），两个阈值保持 `None` 即"未校准不许启用"。
人格侧给早空补了声明式「自己的生活」表，并因静态人格文本把 stress 档
`context_recall` 从 1.0 挤到 0.33，改成**优先级低于检索事实的可丢弃贡献项**。
独立评审打回四处全部核实并修：否决/否定子句不再进语义路、存储层只拒绝"相反谓语且对方
更确定"（改名这类修订仍生效）、装饰性种子删除、规则谓语必须落在声明词表内。
11.4 与其余里程碑状态不变；干净机、签名、真 Provider 仍未做。

**后续增量（2026-09-28；离线词法路径已修，11.4 状态不变）**：上一节预注册的解释层
改造已落地。新增 `core/src/sora/cognition/interpretation.py`：不可变 `Interpretation`
+ 有序不可变 `InterpreterRegistry`（`register()` 返回新实例、`select()` 按名取、
读数必须归属于返回它的解释器）+ 只读 `PredicateLexicon`，链为
`safety_gate → legacy_pattern → focus_category → predicate_lexicon → elliptical_object`，
与既有 `RankingSignalRegistry`/`ObjectScopeRegistry`/`EvaluationRegistry` 同构；
`retrieval.py` 剩下词表、路由与排序**加上没搬走的 `LegacyPatternInterpreter`**
（约 90 行，它要读 `_UNRECORDED_EMBED` 等词表常量，搬过去会把词表劈成两半）。

离线零 Provider 的 `sora-memory-retrieval-open-cn-v1` 36 case 从 **14/36** 到
**36/36**：answerable final Recall@5 0.1538 → **1.0**、candidate Recall@5 0.3846 → **1.0**、
predicate accuracy 0.1538 → **1.0**、temporal consistency 0/5 → **5/5**、
importance eligible-pair coverage 0/5 → **5/5**（business accuracy 1.0）；
**拒答安全一票否决项保持**：false-answer rate **0.0**、10/10 拒答 case 仍 PASS、
trace completeness 1.0、8 个 cohort 全 1.0。`eval_all.py` 由
「11 PASS / 1 DIAGNOSTIC / 238 passed / 22 failed」变为
「**12 PASS / 0 DIAGNOSTIC / 261 passed / 0 failed**」；
`c1-open-memory-retrieval-quality` 去掉 `diagnostic_only` 升级为门禁并带 dataset 指纹，
`c1-memory-retrieval-contract` 105 → 106（新增 1 条打平候选按事件时间排序的契约测试）。
Provider 预算同步下降（前值取索引版 `tests/test_open_retrieval_provider.py`）：
semantic query 24 → **4**、prototype text 18 → **18（不变）**、embedding inputs
42 → **22**、batch `(32, 10)` → `(22,)`、request upper bound 2 → **1**。
全量 pytest **965 passed**，Ruff（含 `scripts/`）通过。

三处与预注册设计的有意偏离：不设 confidence 阈值（首个非 `None` 读数胜出、`abstain`
停链，`_unique()` 的「有残字就拒、覆盖度打平就拒」是二值判定）；资格门**没有**新增
并列条件（解释层现在能产出 `(subject, predicate)`，`_fact_matches_parsed` 里既有的
`scoped` 分支变得可达，避免出现第二处真相）；解释器名写进 trace **未做**。

顺带修掉一个真实的确定性 bug：`_match_predicates` 原来按词长降序逐个
`str.replace` 算残字，两个等长且重叠的声明词（`喜爱`/`爱喝` 共享 `爱`）先后相减会留下
不同残字，于是「问句能否被读」取决于 `PYTHONHASHSEED`——16 个 seed 实测
`她平日喜爱喝什么` 有 **6 个 seed 解析为 `None`、10 个解析为 `likes`**；改为按字符跨度
统计覆盖度与残字后 **16/16 一致**。同一处重复计数也正是 `不爱吃` 与 `爱吃`+`吃`
打平的原因，改后 `她不爱吃啥` 离线即读成 `dislikes`，不花 Provider 预算。

性能：AI 回合 SQL **67.3 → 68.3 条/轮**（C1 15.0 → 16.0），预注册的「不得上升」条款
**字面上未满足**，已用单旋钮反证归因并在切片文档里修订条款：唯一变化的 owner 是
`_retrieve_assertions_with_prefetch_policy` 4.0 → 5.0，即该函数多建了一条路由——
场景回合现在解析出 `subject='user'` + `predicate='sensitive_to'`，使既有的
`user_predicate` 路由条件成立；只让这一句不产出读数即逐位复现 67.3 / C1 15.0 /
owner 4.0，其余分量与 top-5 一字未动。解释层自身**不加 SQL**（全在内存中）；
该路由计划为 `SEARCH a USING INDEX idx_assertions_active
(subject=? AND predicate=? AND status=?)`、`LIMIT 64`，
`explain_hotpaths.py` 复跑 `HOTPATH_PLAN_OK`，`doc_claims.py` `DOC_CLAIMS_OK`。
按「预算可以、前提是保证体验感」的口径接受这 +1.0：每轮多一条有界索引 SELECT，
换来 36/36 与触网请求上界 2 → 1。

反过拟合自查（预注册项）已满足：`tests/test_query_interpretation.py`（29 个测试）
含 **17 条数据集之外**的同类问法（第三人称 5 / 未登记动词 6 / 省略式 6，各类 ≥3），
并自证这些问法不在 `evals/memory_retrieval_open_cn_v1.json` 中；仓库外 30 条 / 4 类
复核 `MISMATCH 0`；12 个变异（含「摘掉 `safety_gate`」「删掉 `facts_for_query` 的本地
安全判定」）**全部被检出、0 存活**。

一处说过了头的表述已更正：分类命中的问句**没有**绕过安全门
（`retrieval.py:1356` 入口门、`retrieval.py:1009` 预算门、`runs.py:1692` 管线门都在）。
真实缺口是 `facts_for_query` 被 `indexing.vector_candidates`（`indexing.py:706`）直接调用
而不经过入口门，其返回空当时只是**涌现**结果（`abstain` → 空 anchor →
`_contains_phrase` 对空 phrase 恒 False）。现已改成本地显式判定，并用「摘掉注册表里的
`safety_gate` + 按扩展机制注册一个把关系域问句读成 `works_as` 的第三方解释器」构造反例：
无本地判定时三条分类问句都会选中 `job` 事实（泄漏），有时全空。

**同日增量（2026-07-20；真实 Provider 的 36/36 复跑完成，11.4 状态不变）**：上一段挂着的
「真实 Provider 的 36/36 本轮未复跑」今天复跑完了——用的是**用户本机已配置的 embedding
profile**（api.siliconflow.cn / BAAI/bge-m3 / 1024 维，与本节记的 profile 相同）：

```text
cd core
uv run python scripts/eval_all.py --only c1-open-memory-retrieval-provider \
  --include-provider --max-provider-requests 2
  PASS c1-open-memory-retrieval-provider: 36 passed, 0 failed, 0 skipped
  EVAL_ALL_OK

uv run python scripts/eval_open_embedding_retrieval.py --max-requests 2 \
  --json-out dist/open-embed-provider-20260720.json
  cases=36 passed=36 failed=0
  final_recall_at_5=1.0  false_answer_rate=0.0  temporal_consistency=1.0
  importance coverage/accuracy=1.0/1.0  trace_completeness=1.0
  embedding: model=BAAI/bge-m3 dim=1024 inputs=37 batches=[32,5] requests=2（上限 2）
  provider_profile=api.siliconflow.cn  retrieval_profile=provider-semantic-prototype
  OPEN_EMBED_RETRIEVAL_OK
```

同日**离线零 Provider 词法路径**也复跑了一次（`eval_open_memory_quality.py`）：**36/36**、
final Recall@5 1.0、误答率 0.0、时序 1.0、重要度 1.0/1.0、trace 1.0——与 2026-09-28 记录一致
（这条路径自那天起就是 36/36；本段挂着的只是**真实 Provider** 侧未复跑）。

**仍未做，不据此关闭 11.4**：干净 Windows、真实 Shell/UI、`perf_all.py` 全量、长期稳定性、
签名与发布验收照旧开放；`validate_refs` 跨 owner 合并（3.0 条/轮，最大单点）刻意排在
本片之后。已知粗糙：`她住哪个小区` 会解析成 `lives_in` 而库内只有城市级事实
（该问法**未**写进测试，避免把粗粒度匹配固化成契约）；覆盖度打平一律拒读
（`她平日不喜爱喝什么` 仍走 Provider）。详见
[开放域检索质量评测](../compose/spec/open-retrieval-quality-20260926.md) 的
「实现片：可插拔 QueryInterpreter 注册表（2026-09-27 → 2026-09-28）」节。

**第二轮增量（2026-09-28；第一轮独立评审判定 DO NOT SHIP 后的修复。复评已回 SHIP，
11.4 状态不变）**：评审 8 条意见已全部处置，其中一条是**真 bug**。

`_match_predicates` 的命中表原来**只按 predicate 做键**且写入条件是严格大于，而
`PREDICATE_PROTOTYPES`（11 条）里有两组重复 predicate（实测 `{'name': 2, 'likes': 2}`）。
于是 `likes`（普通偏好，scope `None`）与 `颜色`（scope `color`）在 `她喜欢颜色` 上
各覆盖 2 字符的**真打平**被折叠成一条命中，`_unique` 看不见 tie 而放行，
`facts_for_query('她喜欢颜色', …)` 返回 `['coffee','red']`——**违反该函数自己 docstring
写明的不变量**，且胜出者取决于 prototype 声明顺序。爆炸半径量过：今天受影响的
dataset 问句只有 **1 条**，且被解释链里靠前的 `legacy_pattern` 掩盖，所以不是错答，
是**词表层契约与其声明的不变量不符**。修法**不是**评审建议的「按 prototype id 做键」
——变异 M14 实测那会让每个称呼问句变成 2 路打平、打挂 3 条既有留出测试
（`name-now` 与 `name-earliest` 只差时间维度，这一层不携带时间）；改为按
**`(predicate, object_scope)` 整个读数**做键：读数相同的 prototype 继续合并，
读数不同的成为 `_unique` 看得见的真 tie。`_unique` 本轮未改（该文件未跟踪、无基线
diff，所以「一行没改」是记忆而非可复核事实；复评改为直接核对当前函数体符合文档
描述的规则，结论一致）；消费方是**两个类、三个调用点**——`FocusCategoryInterpreter`
（`interpretation.py:437`、`:452`）与 `PredicateLexiconInterpreter`（`:480`），
`EllipticalObjectInterpreter` 并不调用 `_match_predicates`（此前写成「三个消费方」并
把它算进去是错的）。
修后 `eval_open_memory_quality.py` **36/36**、`false_answer_rate=0.0`、
`abstain_cases=10`、acceptance 六项全 true，**没有为修 bug 掉任何 case**；
`stmt_attribution.py` 仍 **66.3 条/轮**（改键是纯内存操作，**零新增 SQL**，量出来的）。

性能（本片主轴）：`commit_many` 原来在一个事务里**两次写同一行 `cognitive_state`**
——一次是纯当写锁栅栏的 `UPDATE … SET revision = revision … RETURNING revision`，
一次是真正写入的 `UPDATE … SET revision = :revision, updated_at = :ts`。合并为
`UPDATE … SET revision = revision + 1, updated_at = :ts … RETURNING revision`，
旧值由 `RETURNING` 结果减一反推，CAS 判定与冲突文案语义逐字不变。三处风险已逐一想过：
自增提前到检查之前（安全：整体在 `engine.begin()` 里、检查仍在任何 `apply` 回调之前，
新增测试固定 `ran == []` 且回滚后库仍是原值）；`updated_at` 改在拿锁时盖
（核过 `core/src` 全树无人读该列，仍补 SQL 形状断言防止它静默冻结，**不写时间戳比较**）；
`row is None` 不可能（迁移 0021 无条件播种），原来的 `if row else 0` 兜底一旦触发会算出
**错的** revision，故删除而非保留错误语义。结果 AI 回合 SQL **68.3 → 66.3 条/轮**、
`commit_many` **6.0 → 4.0**、分量 **C2 16.2 → 14.2**，`explain_hotpaths.py` 复跑
`HOTPATH_PLAN_OK`。

变异 **6/6 CAUGHT / 0 SURVIVED**。其中 M13（键退回「只按 predicate」）**只有本轮新写的
两条测试能检出**（2 failed / 30 passed），即当时 **972 条测试里没有任何一条看得见这个
bug**；M16（冲突文案 off-by-one）与 M18（栅栏不再写 `updated_at`）各**只有 1 条守卫**，
说明这两个属性此前完全没被固定过。全量 pytest **972 passed**（`--collect-only` 同为 972，
收/跑一致；与上一轮记的 965 相差 7，可归因 6 条为
`test_query_interpretation.py` **29 → 32** 与 `test_cognitive_commit.py` **10 → 13**，
**剩下 1 条未追到来源，不写成「全部来自本轮」**）。Ruff（含 `scripts/`）通过。
上一轮记的 Provider 预算前值 `32 / 50 / (32, 18)` 是**抄错的**，已按
`git show :tests/test_open_retrieval_provider.py` 更正为 `24 / 42 / (32, 10)`。

仍未做（不据此关闭 11.4）：真实 Provider 复跑、干净 Windows 机、签名、
`perf_all.py` 全量、`validate_refs` 跨 owner 合并（3.0 条/轮，现为最大单点）、
object scope 层级化（同时修 `她住哪个小区` 与 `她喜欢颜色` 两类粗粒度/打平问题）、
反过拟合自查升级为按 `(subject, predicate, object_scope)` 三元组去重
（当前只做整句精确串比对，`她对什么比较敏感` 与 OPEN-S01 只差一个字它查不出来）。
详见切片文档「追加切片：解释层覆盖度打平 + 认知提交栅栏合并（2026-09-28 第二轮）」节。

**第三轮增量（2026-09-28；重视度抽取端从封闭词表改为声明式 cue 表，11.4 状态不变）**：
第二轮复评回 **SHIP**，两条 SHOULD-FIX 与五条 NIT 已全部处置（见切片文档
「第二轮独立评审：SHIP，8 条意见的处置」表）。本轮把主轴切到**记忆重要度（重视度）
的抽取准确率**——11.4 未做项里一直挂着的「开放域重要度识别」。

此前 20 轮都在评测**排序**：给定已抽出的 importance label，信号能否把对的 Assertion
顶到前面。抽取端本身是封闭的三条正则（`重要` / `明确的底线` / `不重要` 各一条），
结构缺陷与检索词表在开放域切片之前**完全相同**——能评测的只有已经写进正则的说法，
于是 `15/15`、`29/29` 全绿也说明不了「用户换个说法还认不认得」。

按检索开放域切片的同一套方法：先在仓库外写 25 条**自撰、未进任何 fixture** 的中文说法
（每条附一句「人为什么这么读」），量出改前 **4/25 = 0.160**，同一次运行里 3 条已声明
cue 全对（3/3），证明不是探针坏了而是词表封闭。改后 **24/25 = 0.960**，声明对照仍 3/3。
`extract_importance_signal` 现在遍历 `IMPORTANCE_CUES`——frozen
`ImportanceCue(name, pattern, signal)` 的模块级元组，形状照抄本项目已有的
`PREDICATE_PROTOTYPES` / `RankingSignalRegistry`：**认一个新说法是加一行，不是在
matcher 里加分支**；13 个程度副词收进一份 `_INTENSITY` 供三个形容词共用，避免
「加了 `挺重要` 却漏了 `挺要紧`」的漂移。

过火探针（16 条**必须不触发**）抓到三个真问题，其中两个是本轮自己引入的：
裸 `底线` 把成语 `底线思维要有` 读成 CRITICAL（改为必须有一个把底线归给说话人的框架）；
新增的 `关键` cue 让 `这点很关键吗` 读成 IMPORTANT（用 `git show :…salience.py`
取**索引基线**逐条对比，证明 `这很重要吗` 改前就已误触发——疑问句盲区是**既有缺陷**，
新形容词只是让它重新暴露；修成全表规则 `_INTERROGATIVE_TAIL` 而非逐个形容词打补丁，
以后加的行自动继承）；以及 `看重` 只加进了重要 cue、没同步加进降级 cue 的形容词集合，
于是 **`我并不看重` 被读成 IMPORTANT——否读成肯定，正是最贵的方向**。第三条不是探针
抓到的，是写守卫测试时逐条核对 `POLARITY_PAIRS` 语义才暴露，而它存在期间跑过的 7 个
salience 相关测试文件都是绿的：没有一条测试同时固定「肯定式读 IMPORTANT」与
「否定式读 DEEMPHASIS」。

`_INTERROGATIVE_TAIL` 第一次写成 `r"^\s*(?:吗|么|呢|\?|？)"` 配
`pattern.match(text, match.end())`。`re` 的 `^` 只锚定**整个字符串**开头、不锚定 `pos`，
所以守卫**永远不触发**——规则是惰性的，而它当时看起来「已加上」，只有重跑探针才发现
过火数从 3/14 变成 4/16。源码里留了一行注释说明为什么不能有 `^`。

守卫落在 `tests/test_salience_cues.py`（**71 passed + 1 strict xfail**）：35 条 held-out
（10 重要 / 4 边界 / 5 降级 / 13 无立场 / 2 双重否定 / 1 转述）与 3 条**已在 dataset 里**
的形式分开存放，后者只当回归守卫、不当泛化证据；反过拟合自查断言 35 条都不是
`evals/memory_retrieval_cn_v1.json` **全文子串**，同时断言那 3 条**确实是**子串，并断言
`dataset_id` / `salience_contract.version == 3` / 11 extraction / 12 scenarios / 1 scale，
防止 dataset 被截断后交集为空蒙对；13 副词 × 3 形容词的极性矩阵**参数直接取自
`salience._INTENSITY`**（加副词自动扩大测试面）；5 组 `POLARITY_PAIRS` 并用源码文本
双向锁死形容词集合；seam 活性用 monkeypatch 追加合成行证明 matcher 认新行、新行
**继承疑问句抑制**、且第二个 DEEMPHASIS 行同样参与抑制；一条 `inspect.getsource`
栅栏禁止 matcher 内出现任何 cue 常量名。**变异 7/7 CAUGHT / 0 SURVIVED**，其中 M5
（让抽取器一律弃答）打红 **64** 条，证明那一堆 `assert … is None` 不是空转。

顺带修掉一处 seam 谎言：`_importance_matches` 原用 `next(...)` 只取**第一条**
DEEMPHASIS 行做抑制，于是「加一行就行」对最可能被扩展的那类行恰好不成立；改为收集
所有降级行的 span，M2 固定。

转述句 `他说这件事不重要` 仍误读成 DEEMPHASIS（索引基线证明是既有行为），记为
**strict xfail** 而不是掩盖：谁修好就会 XPASS 并把测试套弄红，从而被迫同步删 marker。
正确修法是给小句作用域加说话人框架，本轮不做。

评测门禁的结构性修补（复评 SHOULD-FIX 2）：守卫文件不在任何 `EvaluationSpec` 里，
就等于对 `eval_all.py` 隐形——M13 那个 bug 类当时只有 `test_query_interpretation.py`
能看见，而它没被任何 spec 引用，于是 `--component C1` 可以报绿。顺同一把尺子量出
`test_memory_encoding.py` 与新写的 `test_salience_cues.py` 同样隐形。已把三者注册进
`c1-memory-retrieval-contract`（version `1 → 2`），逐 evaluation 对比只有这一档变化：
**106 → 376 passed / 0 → 1 skipped**，其余 **15 档逐位未动**，总 `cases_passed`
**264 → 534**；+270 与那 1 个 skipped 对得上账（三新文件单跑 **270 passed + 1 xfailed**，
xfailed 被 harness 计成 skipped），**无未归因余数**。该档的非回退下限由 106 改为 **376**
（文件清单变了，不是删测试）。

Verification（门禁跑在目录改动**之前**，目录改动单独复测，两段数字不要混读）：
Ruff（含 `scripts/`）通过；`tests/test_salience_cues.py` **71 passed + 1 xfailed**；
全量 pytest **1043 passed, 1 xfailed**（454.13s，与上一轮 972 相差 **72 = 71 + 1**，
收/跑一致、无余数）；`eval_all.py` `EVAL_ALL_OK` 16 total / **12 PASS / 0 failed /
4 Provider-SKIP**；`stmt_attribution.py` `STMT_ATTRIBUTION_OK` **66.3 条/轮不变**
（C1 16.0 / C2 14.2 逐位相同——放宽正则是纯内存操作，**零新增 SQL**，量出来的）；
`explain_hotpaths.py` `HOTPATH_PLAN_OK`（`idx_assertion_salience_active` 仍被选中）；
`doc_claims.py` `DOC_CLAIMS_OK`；`perf_all.py --quick` `PERF_ALL_OK` ran 8 /
`--quick` 跳过 10 / **gating_failures 0**；目录改动后复测
`test_evaluation.py` + `test_evaluation_catalog.py` **59 passed**、`eval_all.py`
`EVAL_ALL_OK` **534 cases / 0 failed**。本轮未触网、未配置任何 Provider。

仍未做（不据此关闭 11.4）：真实 Provider 复跑、干净 Windows 机、签名、
`perf_all.py` 全量（10 个长场景本轮**跳过，不是通过**）、
`validate_refs` 跨 owner 合并（3.0 条/轮，现为最大单点）、
object scope 层级化、反过拟合自查升级为 `(subject, predicate, object_scope)` 三元组、
**转述句说话人归属**（strict xfail 记着）、
**重要度抽取的开放域泛化仍未验收**——0.960 是 25 条自撰样本上的诊断值，不是准确率指标，
且仍只认显式语言（从偏好强度或情绪强度推断 salience 依旧在范围外，由
`DATASET_NO_SALIENCE` 三条守卫固定）。
详见 `memory-salience-ranking-20260923.md` 的
「开放域显式重要度 cue 表（dataset v11 / salience contract v3 未变，2026-09-28）」节。

**round-3/4 收口（2026-09-28，同一节续）**：第三轮独立评审的 4 项 SHOULD-FIX 与上面
那条 xfail **同根**——肯定侧与否定侧是两份手写正则，靠一句注释维系同步。改法是把
「两侧各自硬写」这个类别删掉：形容词/重视动词/边界名词/保留动词/优先名词/否定前缀/
副词/前指词头各声明一次，两侧都由同一族生成。新增小句作用域算子
`_CLAUSE_OPERATOR`（转述、让步、否认），**要求第三人称主语**所以
`我认为这很重要` 继续触发，**越过标点即失效**所以
`就算明天下雨，这事很重要` 仍读 IMPORTANT。**上面列的「转述句说话人归属」缺口
已关闭**，原 strict xfail 的 marker 随之删除；新挂一条同形态的 xfail 记
`我记住了`（完成态陈述≠祈使）。

另一处是**静默失效**而非保守读数：`encoding.py` 在「有信号、未匹配事实、不算前指」
时把信号直接丢弃，而前指词头原先不接受裸 `这事`——`这事很重要` 的重要度因此消失，
更长的 `这件事很重要` 却正常。词头改为声明表并补上 `这事`。

一次「定向绿、全量红」：族重构把降级式里的可选副词槽只留在 framed 分支，
`这不用特别记住` 被读成 IMPORTANT（用户刚撤回的事被升权），salience 套件全绿而
**全量 pytest 抓到**。副词表同样声明一次、两分支共用。

守卫 `tests/test_salience_cues.py` 由 71 passed 增至 **172 passed / 9 skipped /
1 xfailed**；变异 **15/15 CAUGHT**，其中 M15 第一次**存活**——派生参数化会随源表
缩小而删掉自己的用例，故补固定清单下限栅栏（同类的第二例：名字式栅栏也放过回归）。
**本轮独立评审未跑**：round-4 评审子 agent 因额度上限终止，上述数字均为自测。
`_DOUBLE_NEGATION` 的形容词与否定前缀仍是硬写的，是该 bug 类剩下的实例，记为后续。
详见同一节的「声明族」与「Verification（round-3/4）」两段。

**后续增量（2026-10-10；S-B/S-C 收口，11.4 状态不变）**：两项多轮重申的债
按[计划审查](../compose/spec/plan-review-20261009.md)波次一执行完毕。
**S-B `validate_refs` 事务内成员级合并（`f9c1c0c`，E2 闭）**：
`validation_scope()` 随 `commit_many` 写事务生灭，apply 回调（episode
create/continue）的重验按 (kind, target_id) 成员命中缓存，失败批不缓存、
scope 退出必弃；**3.0→2.0 条/轮**（30→20，与 sa.json 逐桶 diff 确认为唯一
变化 caller），基线 **819→809（81.9→80.9）**，co_writing 首轮 60→59、稳态
57→56，其余场景与 matched_one_fact 逐位不变；episode/reflection/activity/runs
调用方零改动；墓碑写面栅栏（三模块静态扫描 + 正/负例对照）。集成期抓到并
修复真缺陷：同步 contextmanager 放在 `async with` 逗号位抛 TypeError，被
fail-soft catch-all 吞成「project 在、episode 没了」的 21 个数据形状失败
（教训已记 [S5]）。**S-C object scope 层级化（`f5d9808`，E3/E4 闭）**：
`lives_in` 粒度声明表（小区/片区/社区 < 城市/市，纯词法封闭、零 SQL），
粒度错配「带标注返回，不误拒、不假装精确」——`render_memory_fact` 增 g 字段
诚实限定，说明文字随字段出现（LIFE-04 预算回归当场抓到修复，lifecycle 5/5）；
`_unique` 显式域标记保守破平（「她喜欢颜色」离线读 (likes,color)；无标记/
跨谓词/多 scope/带残余一律维持拒读；「她在吃的方面喜欢什么」经与
`QueryIntent.from_prototype` 同构的声明域补齐读 (likes,"food")）；E4 held-out
自查升级为 (subject,predicate,object_scope) 三元组分组 + difflib≥0.85 近重复
判红，当场抓出两处历史近邻（「她对什么比较敏感」0.875 vs OPEN-S01——设计
预注册的正例；「她喜欢哪个季节」0.93 vs OPEN-P05——设计未预言）并替换。
embedding 向量面、资格门与 dataset（36 条）零改动；
`stmt-attribution-sc.json` 与 S-B 读数**逐字节一致**（零 SQL 承诺实证）。
门：open cn v1 **36/36**、EVAL_ALL_OK（791 cases / 0 failed）、变异 M1–M4
各自 CAUGHT、ruff 0.16.8 绿。详见
[validate-refs-merge](../compose/spec/validate-refs-merge-design-20261009.md) 与
[object-scope-hierarchy](../compose/spec/object-scope-hierarchy-design-20261009.md)
的 [S5]。

### 11.5 共同项目、关系约定与跨日生活：进行中（首个 Core vertical 已验证）

**依赖**：11.2-11.4；复用已有 Activity、Temporal、Goals、Decision 与 Relationship 规则。
**入口**：从聊天和项目视图共同写完一段故事，保存双方贡献、版本、取舍、未决问题和 next_step；
形成有共同注意证据的经历，暂停/重启后继续；关系约定影响后续倾听、建议、主动候选与沉默。

**验收**：恢复的是原产物和下一步；助手贡献确实写入，未执行活动不报完成；离线不编造经历，
缺席/错过仪式不惩罚关系；用户回合抢占后台主动候选，忙碌、冷却和预算限制有效。
脚本场景与跨日实际使用共同验证同一事件对记忆、情绪、关系和活动的影响一致。

**状态快照（2026-10-10，波次二后刷新）**：D2 的 Core/壳/评测面已闭合；
B4 剩余 E1 已由 S-A 收口（`93e0f47`）；E7 watermark **判定降级**（无消费者，
Core 契约按需保留，防复活 pin 在 `tests/test_activity_step_catchup.py`，
决策记录 `watermark-downgrade-decision-20261010.md`）；E10 跨日成长
脚本化场景已闭（`scripts/scenario_cross_day.py` 14 步 + pytest 烟测）。
仍开放：D4 原生实测（H1，需真人）、F1/F2 外部条件项。
本节正文为 append-only 历史记录，顺读以本快照与节末最新增量为准。

**同日增量（2026-07-20；关系约定第一次有界面 + Core 命令表 × 壳面全量对照）**：先做了一次
**全量对照**——Core 命令表 **147** 条，壳里用到 **72** 条，**75** 条没有界面；其中大多数是**设计如此**
（内部机制、无消费者的读面；本节「无消费者的面不建」的纪律），但有一类是**真的缺面**：**关系约定**。
Core 侧 `agreement.list` / `agreement.add` / `agreement.supersede` 一直在，而本节明写「关系约定影响
后续倾听、建议、主动候选与沉默」——这些约定**在影响她的行为**，用户却既看不到也没法新增。

本片在**共同项目**面板顶部加了一段「**我们之间的约定**」：列出当前有效的约定（文本来自 Core）、
一个输入框「记下」= 新增、一条一个「换一句」= `supersede`（Core 的词表里**没有**删除命令，
所以界面不发明不存在的「删」）；别的窗口新增/替换时当前窗口会重读。浏览器旅程
`life-project.e2e.mjs` 加两步并真跑过：「an agreement the user wrote is listed with Core's data」、
「replacing an agreement rewrites it instead of adding a second one」（该旅程现 14 步）。

**没做的**：「项目事务读有写无」那一类（问题/决策/分歧能看不能改）**故意不建**——本节已写明「用户直接
表态的正门将来再提为必填——现在发明是猜测」。见
`docs/compose/spec/agreement-surface-20260720.md`。

**当前增量（2026-10-12；生活轴三片 + 架构演进 v2.1 收尾）**：她自己的
生活从「6 条写死 prompt」长成有状态、可问、可演化的一层——
**她自己的生活片**（`companion-life-slice-20261012.md`）：`CompanionLifeStore`
（迁移 0042）作息/覆盖/兴趣三态，`life.*` 六命令复活死枚举
`life.status`，`relationship_stage` 四档派生（初始「朋友」），
`care_offer` 生产者挚友解锁主动分忧，壳 `CompanionLifeCard`。
**Needs 信号片**（`needs-signal-slice-20261012.md`）：八信号
（`companion_needs`，迁移 0043）只由真实事件推动、衰减回中性，
`needs.get` 只下发 band 不下发浮点，prompt 只报显著信号（安静纪律），
care_offer 加 order≥0.6 双闸；顺手把 S7 事件面静态扫描立起来
（首跑抓出 18 个在发未声明事件）。**care 反馈**（同日晚，补 needs §2
最后一条钩子）：care_offer 被接受/拒绝经 `initiative_decide` 反哺信号
（接受动 connection+order，拒绝只动 autonomy），装配 pin + 负对照。
**聊天预算壳面**（`chat-budget-guard-20261011.md` §4）：设置页「今日聊天」
行消费 `autonomy.status` 的 `chat_budget`，离线档位不假装备预算、
未设维度不造分母。
架构侧（`architecture-evolution-v2.1-proposal-20261012.md` §6–§9）：
R1 命令表分发收尾（server.py 2124→394 行）、分层 import 门禁、
CoreContext 契约（首跑抓出死字段 `episodes`）、ADR 表组与实际 schema
双向绑定、建表单源（`ensure_*_tables` 取代从未被读取的登记表）、
`identity.snapshot` 只读实现（自 9a4d0eb 起声明未实现的缺口）。
累计全量 pytest **2075 passed / 10 skipped / 3 xfailed**，ruff 0.16.8 全
范围绿。仍未做：真模型下「生活状态/倾向词影响语气」的对话级验收、
真实跨日使用（H1）、30/90 天仿真（11.10）。

**当前增量（2026-10-13；生活轴第四片 §12 活动结果分类 + Energy 收口）**：
**Energy 负荷读面**（`energy-load-20261013.md`，goals-life §8）：审计发现 §8
四个字段里 `cognitive_energy` 已是 `companion_needs.rest`（标签就是「认知
负荷」）、`background_budget` 已在自治账本里，于是**不建 energy 表**，
只做只读投影 + 一个 prompt 倾向词贡献者；`energy.get` 可达，协议重生成。
**活动结果分类**（`activity-outcome-taxonomy-20261013.md`，§12）：§12 的
七项分类此前**一项都没有**——执行器只记 `succeeded`/`failed` 等终局相，
从不说明这次活动「产出了什么类别的结果」。本片给出一个**纯读判读层**
（不加列、不改 phase、不动执行器事务不变量）：`succeeded` 且有产物 →
`artifact_created`，外部约束族 reason（预算/隐私/授权/抢占/中断/截止）→
`blocked`，**`provider_failed` 不许躲进 blocked**（真故障必须看起来像故障，
否则永远不会被修），其余 → `no_meaningful_progress`。七项闭集**声明完整**，
其中四类（knowledge_candidate / question_opened / goal_progress /
goal_completed）因无下游消费者**永不返回**并由读面 `pending_consumer`
明示——这是 §12「结果进入 Evidence，再由 Memory/Appraisal 处理」的
**前半句**；后半句没做，理由是 A1 来源传播边界与 LIFE-04 检索预算。
累计全量 pytest **2158 passed / 10 skipped / 3 xfailed**，ruff 0.16.8
全范围绿，迁移计数仍为 **42**（两片均不建表），`perf_all --quick` OK。
仍未做：真模型下「生活状态/倾向词影响语气」的对话级验收、真实跨日使用
（H1）、30/90 天仿真（11.10）、§12 下游消费。

**当前增量（2026-10-13；§17 第一条验收修复：读与写在账上不再同一件事）**：
审计 goals-life §17 五条验收，前四条已有覆盖，**第一条零覆盖**
（`grep READING_KIND tests/` 无命中）。先跑探针再写设计：用真执行器分别跑
`reading` 与 `story` 两种步，发现**两条记录逐字相同**——`_commit_success`
把 artifact kind **写死**为 `"note"`，`activity_kind` 停在 step 行从未流入
产物。后果正是 §17 禁止的：系统没有能力表达「这次没有读任何材料」，于是
「读完一章」与「随手记一笔」在账上等价。修复两处（`reading-progress-truth
-20261013.md`）：**①** 新增 `application/activity_kinds.py` 显式登记
activity→产物 kind 映射（reading→note、story→story、memory_curation→note），
提交期查表、**未登记的 kind fail-closed 拒绝而非兜底**（原缺陷就是一个
兜底）；**②** `_material_for` 改为空项目返回 `None`，`reading` 步在
**调用模型之前**就抛 `NoMaterialToWorkOn`——既不花钱也**不可能**留下一个
后人当成「她读过」的产物；story 仍可从空白起笔（单独固定，防止一次「顺手
收紧」静悄悄砍掉这个真实能力）。`no_material` 进 `STEP_REASONS`，映到
`cancelled`（与 `privacy_locked` 同为「未尝试」的承诺）——**`blocked`
不是合法 phase**，schema CHECK 与在途 partial unique index 都不允许，
该词属于 §12 的结果词汇表。负对照：删掉 `"story": "story"` 一行后 3 条
用例转红。累计全量 pytest **2170 passed / 10 skipped / 3 xfailed**，
ruff 0.16.8 全范围绿，迁移仍 **42**，`perf_all --quick` OK。未做：真实
Provider 下 reading 的理解质量（F1）、壳侧不呈现产物种类（D2）。

**当前增量（2026-10-13；§17 第五条验收修复：重试必须有界，否则是伪装的坚持）**：
§17 余下四条审计后，第五条**零覆盖**。探针（真服务 + 真预算账本，永远失败
的执行器）读数：**六次尝试、一个 request digest、一个 reason code**——
`retry()` 的三条规则里「输入冻结」是对的（design §9），但与**无任何上限**
合起来，确定性失败会把同一条请求重发到天荒地老，每轮还按预算预留并可能
计费。`grep max_attempt|retry_limit|too_many` 在 `core/src/sora` 下**零命中**：
全仓没有一处限制重试次数。这正是 §17「伪装成功」的结构形态——看起来在坚持、
每次都记了原因码，却**没有任何东西因此改变**。修复（`retry-adaptation-20261013.md`）：
`MAX_STEP_ATTEMPTS = 3`（按**次数**拦）与 `MAX_SAME_REASON_ATTEMPTS = 2`
（按**性质**拦，同因连续两次即停），两者都在 `retry()` 的事务内读账本，
**并发抢最后一次机会时不会双双穿过上限**；耗尽时抛
`retry_exhausted` 且 **`retryable=False`**——这是承重信息，留 `True` 会让
上层把它当又一次可重试拒绝，「有界」重新变成「无界」。不新增 phase
（`blocked` 非合法值，见上一条）。两道闸不是同一件事：首次负对照把
`MAX_STEP_ATTEMPTS` 改成 99 时**用例没有转红**——同因闸先触发、两闸互相
掩护，于是补了「每次失败原因都不同」的用例把计数闸单独固定，再做对照
才转红。**未做且如实标注**：重放路径的 `reason_code='retry:<key>'` 标记会被
`_transition` 覆盖（pre-existing），彻底修需持久列，属另一片；
不自动改输入重试（三条理由见切片 §4）。累计全量 pytest **2180 passed /
10 skipped / 3 xfailed**，迁移仍 **42**，`perf_all --quick` OK。

**当前增量（2026-10-13；§17 第二条审计：等用户被当成停滞，已修）**：
跑 14 个真实心跳日后读数分两半。**行本身是对的**：owner=shared 与
owner=companion 的 `next_step` 两周后都仍是 `waiting`/`user`。**但
companion 项目在第 4 天产出了一个 `project_next_step_stalled` 候选**，
reason 是「她的下一步已等待约 3 天」——而真相是**用户**在等
（`waiting_on='user'`）。根因在 `stalled_next_steps` 的两处 SQL：
`ns.status IN ('proposed','ready','waiting')` 把「球在用户那边」与
「她该推进却没推进」并列了。代价不是措辞：**这个 kind 是唯一可执行的**
（`activity_autonomy.py:327` 的仲裁只放行它），于是「需要用户选择」被提升
成了「她可以自主行动」的触发器，正是 §10「不替用户决定」禁止的动作。
修复（`waiting-vs-stalled-20261013.md`）：只排除 `waiting_on='user'`
（§10 点名的只有用户，故只排用户；等第三方仍算真停滞），两条 SQL 改为
**共享同一个片段** `_NOT_WAITING_ON_USER`——规则被复制两次就会有一次被漏改，
而漏改的后果是「算不算 stalled」取决于哪个调用方在问；候选文案改由
`_stall_reason` 拼出等待方，因为候选会进壳的提议面板，**账对了、文案错了，
对用户仍然是错的**。负对照把判据换成 `1 = 0` → 4 条用例转红（含 14 天
端到端那条）。累计全量 pytest **2189 passed / 10 skipped / 3 xfailed**，
迁移仍 **42**，`perf_all --quick` OK。诚实记录：§17 第 2 条按**字面**
（状态不漂移）原本就通过，本片修的是读数旁边那个会误触发自治的候选，
不冒充「原来不满足验收」。

**当前增量（2026-10-13；§12 收尾：把两种「还不能判」分开）**：
`activity-outcome-taxonomy-20261013.md` 曾把 §12 七项里的四项一并标成
「等下游消费者」。对全新迁移库逐表 PRAGMA 后发现**只有一项成立**：
`activity_steps` **没有 `goal_id`、也没有任何 question 外键**，
`activity_attempts→activity_steps→goals` 那条 JOIN **根本解析不了**
（`no such column: s.goal_id`）。仓库里有两套共用一个词的 step——
`goal_steps`（归 `goals`，由 `GoalStore.advance_goal` 推进）与
`activity_steps`（归 `shared_projects`）——**中间没有任何连线**；
三张表唯一共有的列是 `created_at`，那是时间不是关联。
`grep life_activities` 在 `core/src/sora` 下只有一处命中：**它自己的
`CREATE TABLE`**（db.py:1123）。那张表**有 `goal_id`**，本该正是那座桥，
ADR §5 与 `c3-goals-decision.md` 都记过它，而实现从未跟上。
因此 `question_opened`/`goal_progress`/`goal_completed` 是**结构上判不出**
（缺的是桥，不是消费者），只有 `knowledge_candidate` 真的只缺消费者。
本片（`outcome-decidability-20261013.md`）把两组分开、读面分别下发
`unlinked` 与 `pending_consumer`，并**把「缺桥」从注释里的猜测变成 CI 里
会红的事实**：schema 断言打在真库上（而不是常量上），`life_activities`
的零引用用 **AST 判定**以区分「执行代码引用」与「注释里说明缺口」。
**不建桥**：加列要决定「这个步属于哪个目标」，那是 §3 Goal 层级与 §6
Activity 四种 mode 的交叉语义，且现有 goal 与 project 是两套并行体系，
先加一列会把两套的缝固化进 schema。诚实记录：本片**不产生用户可见功能**，
它把一个错误的原因说明换成正确的。累计全量 pytest **2195 passed /
10 skipped / 3 xfailed**，迁移仍 **42**，`perf_all --quick` OK。

**当前增量（2026-10-13；§4 目标状态机：失败终于可达，且必须带原因）**：
探针读数——`set_goal_status` 实际只接受 `{active, paused, done}`，
`blocked` / `failed` / `abandoned` 三个 §4 声明的终局**全部被拒**
（`invalid status`），而 `goals` 表**没有任何可放 reason 的列**。于是
§4 紧接状态机写的那句「**失败和放弃有原因，不能为了叙事假装完成**」
**根本无法实现**：一个失败的目标当时只有两条路——留在 active 假装还在
推进，或者删掉。这与 §17 第五条同一族：上两片修的是「重试要有界，
否则是伪装的坚持」，这里缺的是「失败要有名字，否则是伪装的进行中」。
修复（`goal-outcome-states-20261013.md`）：`GOAL_STATUSES` 立 §4 八态闭集
（`done` 作为 `advance_goal` 的遗留值**并存不改名**，免得打断已存在的
读面）；**`failed`/`abandoned` 无非空 reason 直接 `ValueError`**，
纪律放在**写路径**而非靠读的人事后发现，且被拒的写入不留半截状态；
`blocked` **不**要求 reason（目标可以先标阻塞还不知道原因，逼人填猜测
就是另一种编造）；`get_goal`/`list_goals` 下发 `reason`，空白存 `NULL`
而非 `''`。迁移 **`0044_goal_reason`**（计数 42→43）：**预案初稿写
「靠 `_ensure_column` 不新增迁移」是错的**——它只在同一次迁移内可重入，
存量库不会再跑 `0011_goals_decision`，把 ALTER 埋进去会让**新库有列、
所有已安装的库没有**，是最坏的漂移形状；核对注册表时即发现并更正。
`doc_claims.py` 也因此**真的红了一次**（交接文档声明 42 个迁移），
按其自身纪律补 `§6.115` 后恢复——**这条门正好证明它在守什么**。
负对照去掉 reason 必填 → 3 条转红。累计全量 pytest **2216 passed /
10 skipped / 3 xfailed**，迁移 **43**，`perf_all --quick` OK。
**另修一处与本片无关但挡在面前的门禁 flaky**：LIFE-04 的
`test_eval_all_memory_quality...` 首跑红，而它**单跑一直绿**——
`git stash -u` 收起全部改动后在**干净基线**单跑实测 **109 秒**，
而它的 `timeout=120`：任何改动之前就只剩 11 秒余量，全量负载下必然翻车。
按 AGENTS「不给测试写绝对毫秒断言」，改为走 `sora.subproc.run_bounded`
（杀整棵进程树、输出落临时文件而非管道、强制 UTF-8），期限 600s，
并把**超时单独断言成「门自己超时」而不是「质量回归」**。诚实记录：
这不是本片的功劳。遗留缺口如实记录：`completed` 仍无
`success_criteria` 验收门（因此「完成」仍可无条件写入）、§3 五层层级
未实现、§12 的 `goal_progress`/`goal_completed` 仍不可判定
（桥依然不存在）。

**当前增量（2026-10-13；§4 终态守卫：advance 不能把 failed 复活成 done）**：
上一片刚把「失败和放弃有原因」立在**写路径**上（`failed` 必带 reason），
本片立刻发现 `advance_goal` 可以把那个 `failed` **改写成 `done` 并把
reason 留下**——于是这一行同时声称「做成了」和「做不成」。根因是
`advance_goal` 里两条 `UPDATE goals`，**只有一条带
`AND status = 'active'`**：一条分支写了守卫，另一条忘了。这类缺陷
不会报错，只在恰好走到那条路径时悄悄改写终态。探针另一读数：一个
`steps=None` 的目标（`create_goal` 合法产出）**第一次 advance 就
`done`**——步骤数是「还剩多少计划」的代理，不是「做成了多少」的度量。
修复（`advance-terminal-guard-20261013.md`）：入口读 `goals.status`，
非 `active` 直接返回现状（**终态目标连步骤都不被消费**，否则 failed 的
步骤会被悄悄标 done 而状态列看不出来）；**两条 UPDATE 都补上同一个
守卫**，让将来新增的第三条写入路径也继承它；`ever_had` 计数使零步骤
目标**保持 `active`**。守卫写两遍是刻意的两层，不是重复——负对照做
两次验证这一点：**只删 SQL 守卫时只有结构 pin 转红**，再去掉入口短路
才 **3 条转红**，说明行为用例与结构用例各自独立承重。
§4 的 `success_criteria` 验收门仍未实现（属 F1），因此本片收紧的是
**谁能被写成 done** 与**零步骤不得完成**，不是完成判据本身。
累计全量 pytest **2228 passed / 10 skipped / 3 xfailed**，迁移仍 **43**，
ruff 0.16.8 全范围绿，`doc_claims.py` OK，`perf_all --quick` OK。

**当前增量（2026-10-13；§5 Goal Arbitration：整节规格此前零调用方）**：
`grep decide_initiative core/src/sora` 只有 **1 处命中——它自己的
`def`**。C3 把它连同 `InitiativeArbiter` 一起写出来，从未接进心跳；
它内部的「选择」只有 `active = list_goals(...)` + `goal = active[0]`
（即 `ORDER BY priority DESC` 的一个手填浮点）。而真正被执行的那条路
（`activity_autonomy`）只吃 `NEXT_STEP_STALLED_KIND`，其余 kind 一律
`not_executable`——所以 **goals 这套东西是只写的**：建、推、标失败都可用，
**没有任何生产路径会依据目标做决定**。§5 整节不是「实现得粗」，是
**没接线**。修法（`goal-arbitration-live-20261013.md`）：新增
`run_goal_wait_producer` 并经既有 `ProducerRegistry` 注册
（`goal_wait`，**排在最后**以让位给其他 producer），**只产 `wait`、
绝不产 `act`**——执行器只认 `NEXT_STEP_STALLED_KIND`，产 `act` 会得到
一个在闸门被拒的候选，**看起来接上了、实际什么也没发生**，正是 C3 当年
的形状。诚实记录：**十项因子一项未做**（属 F1），四条硬约束只兑现了
「让位」，另外三条未做。另有一个**由测试抓出**的真缺陷：预案写「用
`candidate_payloads` 去重」，实际核对 `propose` 发现它**每次都插新行、
没有去重**，心跳每几分钟一轮会**每 tick 堆一条永不清理的重复候选**；
改为比对 `(goal_id, next_step)`——**比 payload 不能只比 kind**，
否则下一步变了也被吞掉。负对照摘掉注册 → **只有装配 pin 转红**、
其余 10 条行为用例照绿，这正是装配 pin 存在的理由。累计全量 pytest
**2239 passed / 10 skipped / 3 xfailed**，迁移仍 **43**。

**当前增量（2026-10-13；§6「UI 必须区分这些模式」：历史行露着两个内部标识符）**：
审计发现 §6 的 **mode 轴本身不存在**（`virtual/cognitive/tool_backed/shared`
在 `core/src/sora` 下零命中，`resume_token`/`last_progress_at`/`blockers`/
`next_actions` 四列也没有）——那是另一片，本片**不假装**。但 §6 那句要求
今天就有一处被违反，且在**唯一一处把活动类型显示给人看的地方**：
`ProjectPanel.vue` 的步骤历史四个字段里三个已本地化，
**只有 `activity_kind` 直接吐 `memory_curation`/`story`/`reading`**；
另有一处更严重——失败提示把 **`reason_code` 原样嵌进用户句子**
（「这一步没有完成：被拒绝（`source_invalidated`）」）。两处同一族：
**机器词表没有对应显示词，就等于把内部契约当成界面文案**。此前没人发现，
因为 Core 侧 e2e 只断言了**已本地化**的那个字段（`已完成`），
且此前八片全在 Core。修复：新增 `kindLabel`（3 项）与 `reasonLabel`
（14 项），回退到原值（与 `phaseLabel` 同形），**词表留在壳里**——
显示词是产品文案，不是应用状态的一部分。**另修两处与本片无关、
但挡在门前的既有故障**：① 六个 e2e 文件**同一类缺陷的六份拷贝**
（数据根建在 `%TEMP%`，本机对子进程不可写 → `PermissionError`；
且 `matchOutput` 把 stderr 丢弃，于是唯一报错是「startup exited: 1」，
最需要原因的那一刻没有原因）。`git stash -u` 确认**基线同样红**，
此前一直没人看见是因为 `--quick` 跳过 e2e 组件。统一修法：数据根与
Playwright temp 改到 `output/e2e-scratch/`（gitignored），
**并改 `process.env` 而非只改子进程 `env`**——浏览器是在 node 进程里
启动的，这是我第一次尝试时漏掉的一步。② `appearance.e2e.mjs` 一处
**固定 `setTimeout(150)` 然后断言正在播放**（0.4 秒片段），
改为轮询上升 + 与下降同一套 5 秒期限。修后**六个 e2e 逐个实跑全绿**
（13/9/8/7/11/12 步），**完整 25 步 `perf_all`（不带 --quick）首次
`PERF_ALL_OK`**。诚实记录：`reasonLabel` **只有映射、没有渲染层
证据**——来源选择器只给有效 evidence id，按钮产生不出失败的步，
要在 e2e 里造出真实拒绝需新增 Core 侧夹具；壳无单测框架。

**当前增量（2026-10-13；§6 Activity mode：不是加一列，是把已有事实命名出来）**：
`grep -n '\bmode\b' core/src/sora` **74 处命中全部无关**（vault
convenience/privacy、copresence focus、Pydantic `model_dump`、retrieval
trace、SQLite `open`）——**这条轴整条没建**。而 §16 把「四种 Activity mode」
列为首版交付项。关键是**不加列**：§6 对 `cognitive` 的定义是
「**实际调用模型才推进**」，而「是否调用模型」**不是人该填的字段，是执行器
本身的性质**。探针用 AST 读两个执行器的 `run`（非子串搜注释）：
`LocalCurationExecutor.run` 不触达 `_model`/`.stream(`，
`ModelStepExecutor.run` 都触达——**这是代码的事实，不是标签**。
加一列会立刻腐坏：给执行器改一行代码而不改列，那一列仍说 `cognitive`，
**一个能说谎的字段不如没有**（与 §12「判据必须来自已写入事实」同一论证）。
因此改为**派生**：`activity_modes.py::mode_for` 查显式登记表，读面由
`StepSnapshot.to_dict()` 下发。**结构 pin**：逐个已注册 executor，用 AST
核对 `run` 是否触达模型端口，与 `mode_for` 返回值必须一致——**给
执行器接上模型而忘了改表，套件转红而不是读面静默贴错标签**。
`virtual`/`shared` 声明但**当前不返回**（没有对应 kind），
`memory_curation` 沿用 spec 的 `tool_backed` 词并**在 docstring 写明落差**
（它不调模型也不调工具），不擅自改名。**一处真回归被安全 pin 当场抓住**：
加 `mode` 键后 `test_the_snapshot_never_leaks_the_authority_stamp` 转红——
它断言**精确键集**正是为了拦住 stamp 下发，因此把 `mode` **显式加进键集**
而非放宽断言（放宽等于移除这道 pin）。累计全量 pytest **2249 passed /
10 skipped / 3 xfailed**，迁移仍 **43**（不建表），完整 25 步 `perf_all`
**PERF_ALL_OK**。诚实记录：§6 其余四列（`resume_token`/`last_progress_at`/
`blockers`/`next_actions`）未实现；**mode 不是数据**，随代码变，无法回答
「当时那次是不是 cognitive」，要回答必须记录，属另一片。

**当前增量（2026-10-13；自治选活：先挑不花钱的那种）**：§15 第二条失败
模式「用户不在线时大量调用模型制造生活」。探针读数要**分两半说**：
花费**是有界的**（每日默认 20 requests / 40k input / 8k output，
config.py:25-27），所以「大量」不成立；**但顺序是反的**——
`PREFERRED_KINDS` 原为 `('story','reading','memory_curation')`，
**两个付费 kind 排在最前**，本机免费且永远可用的 `memory_curation`
排在最后。`_pick_kind` 的 docstring 自称「问注册了什么而非配置了什么，
所以零 Provider 承诺为真」——**这话对离线成立、对在线不成立**：
配了模型就不再有这道保护，于是每个空闲 tick 都先花钱，在一个本地就能
做完的活上。关键在于 `_pick_kind` 是**每 tick 问一次**、不是按项目问，
问的时候还不知道这一步要做什么，所以「创作优先」在实现上等于
「每 tick 优先花钱」。改为 `('memory_curation','story','reading')`，
**全部改动是一个元组**。**不是禁止付费自治**——§9 明确要她有自己的创作，
定为**默认值**：能免费做就免费做，需要花钱时仍允许，预算/时段/开关/同意/
companion-only 全部原样。顺序被固定成可验证的契约而非口味：
**四格注册表逐格断言**（离线→本地；配模型→**仍本地**；无本地→付费；
空→None），每格**用 `mode_for` 断言花费**而不复述期望，外加**结构
pin**——领头执行器的 `run` 不触达模型端口（沿用上上片 `activity_modes`
的 AST 判据），**给本地执行器接上模型而忘改顺序，套件会红**。
负对照改回旧顺序 → 3 条转红。累计全量 pytest **2258 passed / 10 skipped /
3 xfailed**，迁移仍 **43**，完整 25 步 `perf_all` **PERF_ALL_OK**。
诚实记录：未测真实 Provider 下的花费差（属 F1）——本片固定的是
「选了不花钱的那个」，不是「省了多少钱」。

**当前增量（2026-10-13；§6 shared mode：共同项目是事实，不是标签）**：
接 `activity-mode-axis-20261013.md`。上一片把 §6 四值里的
`cognitive`/`tool_backed` 做成**派生**（拒绝加列：一列会随代码腐坏），
但把 `shared` 判为「没有对应 kind，故不返回」——**这个判断只对了一半**。
`waiting_on` 是**下一步**的等待方（§10），确实不是活动；但 §6 对 `shared`
的定义是「**等待或包含用户贡献**」，「包含用户贡献」那半**就是活动**，
而且已有可派生的真事实。探针读数（真步 + 真 JOIN）：
共同项目上的用户步，`joined row: ('shared','user','memory_curation')`
而 `step.mode today: 'tool_backed'` ——按 §6 它至少也该带上 `shared`。
**`shared_projects.owner` 就是那条已写入的事实**，经
`activity_steps.project_id` 可达，**不需要新列**（与上一片同一纪律）。
修复（`shared-mode-20261013.md`）：`mode_for(activity_kind,
project_owner=...)` 先由 owner 判 `shared`，否则回落执行器判据；
读面**同时下发 `mode`（谁参与）与 `cost`（怎么做的）**——
这两个轴回答的不是同一个问题，**只留一个字段会让新值悄悄吞掉旧值**
（共同项目上的 story 步既是 `shared` 又是 `cognitive`），
用例专门固定「两轴都在」。**一处由我自己的用例抓出的设计漏洞**：
第一版 `mode_for` 在 owner=shared 时短路返回，没校验 kind，
导致**从未登记的 kind 在共同项目上会读成一个再正常不过的共同步**——
那正是本模块存在的理由要拒绝的**静默兜底**，只是换了个好看的值。
改为**先算 `cost`（顺带完成校验）再按 owner 覆盖**：判据先算、覆盖后置，
顺序本身就是契约。累计全量 pytest 见切片；迁移仍 **43**；
完整 25 步 `perf_all` 见切片。诚实记录：**`virtual` 仍不返回**
（它要求一种「不产出任何东西也不算失败」的步，§6 说它「不声称外部成果」
——没有产物就没有「不声称」的余地）；`waiting_on` 语义未改
（那是 §10 的等待方，与活动模式是两个东西）。

**当前增量（2026-10-13；空草稿不是故障：`virtual` 缺的不是 kind 是一个诚实的终局）**：
上一片做完 `shared` 后只剩 `virtual` 未返回，注释写「没有对应 activity kind」。
本片照这个思路去实现，**查出的是另一个问题**，而且更值得修。§6 说
`virtual` 是「休息、发呆等叙事状态，**不声称外部成果**」；要让它可能，
必须先回答「一个什么都不产出的步，账上怎么写？」而现值是
`activity_execution.py:1316` 把**空草稿一律记成 `provider_failed`**——
于是「她休息了一会儿什么都没产出」与「模型返回了空」在账上**完全相同**，
前者是正确行为、后者是真故障，§12 的分类必然把两者都读成
`no_meaningful_progress`，正是本会话 §12 片写下的纪律所要防的事
（「不知道」与「没产出」不能是同一个断言）。顺带事实核查：
`life_recent` 只读 `author='companion'` 且必须有产物行，所以 `virtual` 步
**天然不会**被当成「她最近完成的事」，那一半无需加固。修复
（`empty-draft-outcome-20261013.md`）：新增两个 reason——
`empty_draft`（模型被调用却没给东西，**真故障**，phase `failed`）与
`no_output_expected`（执行器**声明**自己不产出，phase `cancelled`，
与 `privacy_locked`/`no_material` 同一族），由
`ActivityStepExecutor.produces_nothing()` 区分而非猜空串。
**本片最易做错的一处**：把两个新 reason 都塞进 `BLOCKED_REASONS` 最省事，
但那会让真故障读成「运气不好被挡住」。另有一处**被自己的用例当场抓住**：
第一版只在 Protocol 上给默认体，而 **Protocol 的默认只对继承它的实现生效，
两个实现类都不继承**——`getattr` 兜住它只是把默认值藏进调用点。
**既有的 8 处 `provider_failed` 断言零回归**：逐处核对我们才发现它们
**全部测的是「执行器抛异常」而非「空草稿」**，因此没有为绿灯改别人的断言。
诚实记录：**`virtual` kind 本身仍未实现**（本片只把账做对，不假装已可用）；
`cancelled` 与「用户取消」暂不可区分（闭集所限，真要区分应加相而非加更长的
reason）；不改 phase 值域、不加列、不迁移。累计全量 pytest **2274 passed /
10 skipped / 3 xfailed**，迁移仍 **43**，完整 25 步 `perf_all` 见切片。

**当前增量（2026-10-13；§6 virtual：四模式首次全齐，命名而非新 kind）**：
接 `empty-draft-outcome-20261013.md`。探针确认上一片已把账做对——休息步
`phase='cancelled'`、`reason='no_output_expected'`、无产物，
且 `recent_completions` 正确返回 0 行（日记隐身）——**但 `mode` 仍报
`tool_backed`**，因为 `mode_for` 只按 `activity_kind` 判，而休息步复用
`memory_curation`。所以 `virtual` 缺的**不是新 kind、不是新列**，
是一个可派生的区分事实。修复（`virtual-mode-20261013.md`）：
`mode_for` 增第三判据 `produces_nothing`（执行器自己的声明，
经 `self._executors` 在读面取——它是「会跑的代码」的性质，不是行的性质，
与 `available_kinds()` 同形状，**不加列**）；**优先级 virtual > shared >
how**，理由是「更具体先判」：共同项目上的休息步没产出任何东西，
若先判 shared 会**把一次不存在的贡献记到用户头上**。这条优先级
**错了不报错、只静默给出貌似合理的错误答案**，因此测试按
**决策树全部六个叶子逐格固定**（外加三条 pairwise），负对照把
shared 挪到 virtual 之前 → **恰好 2 条转红**、报错即
`assert 'shared' == 'virtual'`。`SUPPORTED_MODES` 变为**四值全齐**
——**「§6 首版四种 Activity mode」这条交付项第一次真的齐了**，
但齐的是**模式命名**，不是「休息活动」的产品形态（谁触发、何时触发、
要不要进自治轮换——属另一片）；`rest` kind 未新增（判据在执行器
不在 kind，复用 `memory_curation` + 声明）。另：一次模型切换打断编辑后，
`SUPPORTED_MODES` **注释改了集合没改**，被两条旧断言当场抓住——
断言固定集合本身的价值正在于此。累计全量 pytest **2283 passed /
10 skipped / 3 xfailed**，迁移仍 **43**，完整 25 步 `perf_all`
**PERF_ALL_OK**。

**当前增量（2026-10-13；§3 Goal 类型正名：`kind` 是死枚举，§3 的名字没落进来）**：
本轮本想实现 §9 Personal Project，**探针证明它已经齐了**：同意门必经
（无同意拒建）、材料与产物真实落账、**重启后项目/版本/下一步全在**、
`recent_completions` 把它进日记、`list_projects(owner=)` 让用户找得到——
§16「一个 personal project 和一个 shared project」**不需要新代码**。
真正没落的是 **§3 的类型**：`goals.kind` 的值域是 0011 的
`project/habit/curiosity`（**没有一个是 §3 的名字**），`parent_id` 不存在，
`grep 'ProjectGoal|ActivityGoal|…' core/src/sora` **零命中**。
**关键判断是它是个死枚举**：`grep 'kind == .project.|get(.kind.)'` 的 9 处
命中**没有一处读 `goals.kind`**——写入、存储、展示，**从不被分支**。
这决定了正确形状：**不是**加 `parent_id` 做五层树（那是把一个没有读者的
结构先建出来，正是 E7 watermark 判定降级时立的纪律：**无消费者的面不建**），
**而是**把值域对齐 §3 并**让它第一次有读者**。修复
（`goal-types-20261013.md`）：迁移 **`0045_goal_types`**
（`habit→activity`、`curiosity→project`）+ 闭集
`GOAL_TYPES={"project","activity"}`（**不建 `parent_id`**）、写路径
fail-closed、**`list_goals(kind=...)` 成为 kind 的第一个读者**
（未知类型是**客户端错误**而非空结果——空列表会读成「她没有这类目标」，
那是一个断言）。**与 0044 的本质区别**：新列补上即可，**改已存在行的值
必须有迁移**，没有迁移就没有人跑那条 UPDATE。一处测试设计上的教训：
第一版想「把库停在 0011 看 0045 跑」，而 `apply_migrations` **永远跑到
HEAD**、没有半途参数；改为**直接调用迁移体**于装着 0011 词汇的表上——
那正是存量库会执行的那条语句。累计全量 pytest 见切片；迁移 **44**；
`doc_claims.py` 因此**真的红了一次**（声明 43），按其纪律补
`§6.116 迁移计数 43→44` 后恢复。诚实记录：ValueGoal/DevelopmentGoal
没有实现（需要树）；ActionGoal 是 `goal_steps` 的一行不设类型；
壳侧无类型选择器（UI 属 D2）。

**当前增量（2026-10-13；§7 Agenda 视图：count 在说谎，无日期行没有稳定次序）**：
先探针核休眠规则——**休眠行为本身是对的**：6 天睡眠后卡片仍同时显示迟到的
与未来的（迟到的保持可见）、`expire_overdue` 只关真正过期的、第二次清理
为空。但同一趟查出视图两处真缺陷（60 条无日期 open 承诺）：
`count returned: 50`（实际 60）**且 payload 无任何截断信号**——
壳只拿到 `count`，无从知道被截断，用户看到 50 条就以为「一共就这些」；
第二处更隐蔽：`ORDER BY due_at IS NULL, due_at` **对无日期行彼此没有
tiebreak**，SQLite 按扫描顺序返回，于是「哪 50 条被返回」是存储顺序的
偶然——这正是 `activity_autonomy.py:313` 为候选立过纪律的同一族
（「刷新一下她的想法就变了」）。修复（`agenda-view-truncation-20261013.md`）：
`count` 改成**真总数**（各 kind 一条 `COUNT(*)`，与 LIMIT 无关）并新增
`shown`，`count > shown` 即截断信号；两处查询补 `, <id>` 收口排序。
**tiebreak 必须放 SQL 而不是 Python**：Python 排的只是被 LIMIT 截剩的
50 条，丢掉的 10 条仍是扫描顺序选的——**在 Python 里收口等于没收口**。
一处**被自己的用例纠正的期望**：我断言「cap 丢掉 n50..n59」，实际丢掉
`n5..n9`——**id 是 TEXT，`ORDER BY id` 是字典序**（`n1 < n10 < n19 < n2`）。
**这不是缺陷是我的期望错了**（字典序确定且可复现，正是本片要的），
改为断言 `shown == sorted(shown)[:LIMIT]`——**固定规则本身而不是脑中的
数字序**。负对照摘掉 tiebreak → 稳定性用例转红（报错正是
`At index 2 diff: 'n2' != 'n10'`），休眠用例**不受影响**（证明独立）。
诚实记录：LIMIT 不取消（它是防线，本片修的是上限要诚实）；壳侧不显示
「还有 N 条」（数据里已有这个事实，文案属 D2）；协议未重生成
（shell 不消费新字段）。累计全量 pytest **2299 passed / 10 skipped /
3 xfailed**，迁移仍 **44**，完整 25 步 `perf_all` 见切片。
**至此 goals-life §16 首版五条全部有实现**（Needs/四种 mode/personal+
shared/Agenda、Goal 三型），§17 五条验收全部有覆盖。

**当前增量（2026-10-14；§4 终态守卫补到 set_goal_status——第三条写路径
没装守卫）**：上一片（`advance-terminal-guard-20261013.md`）给 advance
的两条 UPDATE 装了 `AND status='active'`，docstring 自己写了
「if some other path could resurrect a failed goal…」——本片就是那个
other path 的清点。写路径全清点：UPDATE goals 全仓只有 advance 两条
（有守卫）、`set_goal_status` 一条、迁移 0045。探针读数（真库真 store）：
改前 `set_goal_status` **完全不读当前状态**——`completed→active` 复活成功、
`failed→completed` 一行同时抹 reason 并声称完成，且这是**壳所用的正式
入口**（IPC `goal.status`）。修复（`goal-status-terminal-guard-20261014.md`）：
`TERMINAL_GOAL_STATUSES = frozenset({completed, failed, abandoned,
GOAL_DONE_STATUS})`（paused/blocked 刻意不在内——§17-3 暂停要能恢复），
entry 检查（事务内 SELECT status → 抛
`goal is already {status}; §4 has no edge out of a terminal state`）+
UPDATE `AND status NOT IN ({terminal_sql})` **由常量运行时派生**（不手写
清单防漂移）。**结构 pin 的一次教训**：初版断言 `"NOT IN"` 与
`"terminal_sql"` 两个松散子串，被负对照 B（删子句+留提及 NOT IN 的注释+
未动定义行）骗过——23 全绿；改为断言**合并片段**
`status NOT IN ({terminal_sql})` 后同一负对照转红。pin 要断言不可分的整体之一部分，不可分的
整体，不是可被旁路各自满足的部件。负对照 A（删 entry 检查）→ 19 行为
用例转红。两层各自独立承重。诚实记录：candidate/accepted 仍是死状态
（本片只堵终态出口不接入口）；转移边未完整强制（active→candidate 仍可写）；
终态连自己的 reason 重写也拒绝（最严解释）。测试调用方式备忘：显式传
`../tests/...` 路径时 pytest 找不到 pytest.ini 的 `asyncio_mode=auto`，
裸 async 假失败——子集用 `-c pytest.ini`，全量用 core 下 argless。
累计全量 pytest **2322 passed / 10 skipped / 3 xfailed**，迁移仍 **44**，
ruff 全范围绿，DOC_CLAIMS_OK。

**当前增量（2026-10-14；§3 Goal 树——parent_id 落地，Value/Development
两型有了挂处）**：0045 正名时在 GOAL_TYPES 上方留了自述缺口注释
「the two tree-only types need parent_id, which does not exist」——本片
补它。探针读数（真库真 store）：kind=value/development 被拒、create_goal
无 parent_id 参数、goals 列无 parent_id。设计：`GOAL_TYPE_LADDER =
(value, development, project, activity)`（GOAL_TYPES 由它派生），
**阶梯即树规则**——子的 ladder 位次必须严格低于父，一条比较同时买到
三件事：value 必为根（没有类型排它上面）、链长 ≤4（没有第五个位次）、
环不可表示（成环需要一条向上的边，而向上的边在插入时就被拒绝）——
不需要深度计数器和环检测器，不存在需要它们拦的违例。父不存在 →
`ValueError: parent goal not found`（否则「挂在 X 下」是没人能核对的
断言）；跳级允许（禁攀爬不禁跳级）；存量行 parent_id=NULL（迁移前的
目标是根，不是丢了父链接）；Action 保持 goal_steps 行不进 GOAL_TYPES。
落地（`goal-tree-parent-20261014.md`）：迁移 0046_goal_parent
（`_ensure_column`，同 0044 形状）+ create_goal(parent_id=) 两级校验
+ get_goal/list_goals 行带 parent_id + IPC goal.create 透传
（ValueError → goal_error，同 goal.status 契约）+ `test_goal_tree.py`
13 个。负对照 A（`if False and …` 删阶梯比较）→ 6 行为用例转红
（4 非法形状+链封顶+WS 非法边）；B（幽灵父默认 project）→ 1 转红；
两层各自独立承重，恢复后零残留。**迁移三处登记的教训**：初稿只补了
常量与 apply_migrations 注册表，`MIGRATION_IDS` 是**独立元组**（第三处
登记点），doc_claims 因此仍读 44；随后 test_goal_types 的**位置 pin**
（`MIGRATION_IDS[-1] == 0045`）转红——位置 pin 随迁移尾巴移动是设计
使然，更新它正是它的职责；两型词表 pin 扩为 §3 四型。**环境备忘**：
shell 下 python 建不了 %TEMP% 的目录（PermissionError，gettempdir
落回 cwd，mkdtemp 表现为挂死）——探针一律用仓库内 goalprobe-* 用完
即删。累计全量 pytest **2335 passed / 10 skipped / 3 xfailed**（上一
切片 2322 + 新增 13，对账吻合），迁移 **45**，ruff 全范围绿，
DOC_CLAIMS_OK。诚实记录：explain_active_goal/lineage 未做（§14 另一
片，树的读面停在「行携带 parent_id」）；壳侧无树 UI（D2）；协议无需
变更（payload 不逐字段枚举）。

**当前增量（2026-10-14；§3 owner——companion/user/shared 落地，三个目标
群体不再混成一个待办列表）**：§3 字段块点名 `owner` 并在其下写明
「用户目标、她的目标和共同目标不能混成一个待办列表」——本片补这一列。
探针读数（真库真 store）：goals 列无 owner、create_goal 无 owner 参数、
迁移数 45。四候选中的取舍：§14 explain_active_goal 的 lineage 与仓内
continuity 身份链是两个概念（现在做是空壳）、candidate/accepted 入口
依赖尚不存在的 success_criteria（先做会是空检查）、owner 是后两者的
前置——**提案时就要知道这是谁的目标**。契约两条：写路径闭词表
`GOAL_OWNERS = ("companion","user","shared")`（§3 原序，未知 →
ValueError 不入桶——自由文本 owner 有三种拼法，三份清单会静默合并）+
读路径 `list_goals(owner=)` 一次只要一份清单（未知过滤值是**错误不是
空结果**，「她没有 user 目标」是一个断言）。默认/回填 companion：到此
为止唯一写入方是她自己的 goal 路径，按构造不是按猜；回填只碰 NULL，
迁移直调测试固定了不覆盖已设值。落地（`goal-owner-20261014.md`）：迁移
0047_goal_owner（`_ensure_column` + NULL 回填）+ create 校验 +
get/list 行带 owner + IPC goal.create/goal_list 透传（两处 ValueError →
goal_error）+ `test_goal_owner.py` 10 个。负对照 A（删写路径校验）→
2 转红（DID NOT RAISE + WS 收 goal.state 而非 error）；B（删读面过滤
子句）→ 2 转红（混合用例多一行 + WS list 返回两份）；两层各自承重，
恢复后零残留。**位置 pin 再次移动**：test_goal_types 的
`MIGRATION_IDS[-1]` pin 0046→0047 是设计使然（注释已记两轮沿革）。
累计全量 pytest **2345 passed / 10 skipped / 3 xfailed**（上一切片 2335
+ 新增 10，对账吻合），迁移 **46**，ruff 全范围绿，DOC_CLAIMS_OK。
诚实记录：candidate/accepted 仍无入口（propose/accept 带 owner 一起
做，本片是它的前置）；success_criteria 未做；壳侧无 owner 分段 UI
（D2）；协议无需变更。

**当前增量（2026-10-14；§4 propose/accept 入口——candidate 不再是死状态，
成功条件在出生和采纳两处被检查）**：§4 状态机的 candidate→accepted
从 outcome-states 切片起无任何写入者，进入 accepted 四条件中的「成功
条件可理解」也无机器承载——本片一次补上。契约：propose_goal 出生即要求
success_criteria 非空（没有 criteria 编辑路径，模糊 candidate 会被困死
在没有出口的一步）；accept_goal 三层守卫（入口状态检查 + criteria 复查
防掏空 + UPDATE 带 `AND status = 'candidate'`——terminal-guard 的教训
单独一层会丢）；拒绝消息只讲实际执行的检查，不假装其余三条（允许范围/
资源/不冲突）存在；accepted→active 复用 set_goal_status，完整链
propose→accept→set。落地（`goal-propose-accept-20261014.md`）：迁移
0048_goal_success_criteria（`_ensure_column`，存量 NULL 是诚实的——快
路径从未问过，不编造回填）+ create_goal 校验/插入分共享
`_check_goal_shape`/`_insert_goal_row` + 协议 GOAL_PROPOSE/GOAL_ACCEPT
重生成 + IPC goal_propose/goal_accept + `test_goal_propose_accept.py`
13 个。负对照**四层各承重**：A 废出生检查 → 2 红（DID NOT RAISE + WS
vague 收 goal.state）；B 废 criteria 复查 → 1 红（掏空测试）；C 废入口
状态检查 → 1 红（only-a-candidate 报错文案变成 criteria 消息）；D 删
UPDATE 守卫 → 1 红（结构 pin：「entry check alone is how the advance
path lost its guard」）；恢复后零残留。教训：插 handler 误删邻函数
def 行（ruff 当场拦）；CommandType 手滑 title-case 两次；shape pin
随承重代码迁入共享 helper。累计全量 pytest **2358 passed / 10 skipped /
3 xfailed**（上一切片 2345 + 新增 13，对账吻合），迁移 **47**
（handoff §6.119 声明处），ruff 全范围绿，DOC_CLAIMS_OK。诚实记录：
candidate 生命周期治理未做；壳侧无提案 UI；create_goal 快路径仍直建
active（§16 口径）。

**当前增量（2026-10-14；§14 explain_active_goal 读面——「她现在在忙什么，
为什么是这个」有了不编造的答案）**：§14 API 九个名字里最后一个零实现
（其余八个均已接线），而 0046 parent_id 树 / 0047 owner / 0048
success_criteria 正是它的内容物——数据已齐，缺的是组织成诚实解释的读
路径。契约：`explain_active_goal(goal_id=None) -> dict | None`，有
goal_id 解释任意状态（同 advance_goal 契约——「为什么是这个」也可能问
failed），无参数取 `list_goals(status="active")[0]`（与 goal_wait
producer 同行的选择，不是另一套排序）；无 active/不存在 → None（静默
纪律）。返回四段：goal 完整行 + lineage（root-first 祖先链，走
parent_id；seen 集合防手改行造环 + ladder 长度上限双保险）+ next_step
（首个 pending step）+ active_goal_count（选择诚实性——「三选一的头名」
而不是唯一）。**纯读**：结构 pin 固定 source 无 INSERT/UPDATE/DELETE。
协议 GOAL_EXPLAIN command/event 同名（先例 project.step.list）+ IPC
goal_explain（静默 None → `{"explanation": null}`）+ `test_goal_
explain.py` 10 个（`goal-explain-20261014.md`）。负对照两层各承重：A 禁
lineage 走链 → 2 红（store 层 `[] vs [value,development]` + WS 层）；B
无 active 时 raise 代替 None → 2 红（静默纪律 DID RAISE + WS server
fault EndOfStream）；恢复后零残留。教训：FakeClock 下多行同 priority
同时间戳并列顺序不定，测试必须显式抬 priority 造确定赢家；结构 pin 撞
docstring 里的「manual UPDATE」字样（改「hand-edited row」——pin 被固定
函数里连注释都不能提禁词）。累计全量 pytest **2368 passed / 10 skipped /
3 xfailed**（上一切片 2358 + 新增 10，对账吻合），**无迁移**
（纯读面，迁移数仍 47），ruff 全范围绿。诚实记录：explain 不解释
waiting 选择；candidate 生命周期治理未做；壳侧无解释 UI。

**当前增量（2026-10-14；§13 自主性红线——她不能替用户接受目标，accept
第一次查 owner）**：§13 四条「她不能」的第二条（自行接受用户的高风险
目标）在代码里零检查——0048 接上的 accept_goal 只 SELECT
status/success_criteria，owner 从未被读过：owner='user'/'shared' 的
candidate 走 goal.accept 与她自己的提案待遇完全相同，而 0047 之后
owner 正是三份清单的分界。无风险模型可依，红线的保守方向是拒绝一切
非 companion 的采纳（拒绝消息如实讲 owner 一刀切，不假装存在风险
分级）。两层守卫：entry 检查（SELECT 加 owner；顺序 missing→status→
owner→criteria，「不是 candidate」是更基础的事实）+ UPDATE 带
`AND owner = 'companion'`（当前 owner 无 UPDATE 路径，第二层防未来
写者——本仓写侧教训）。附带产出 §13 八条盘点表（`goal-accept-owner-
gate-20261014.md` §6.1：五条有实现、本片装第六条、「自己的」目标的
归属未机器化与「阻止用户离开」无机器承载诚实记录）。负对照两层各承重：A
废 entry 检查 → 4 红（三条 DID NOT RAISE + WS 收 goal.state 而非
error）；B 删 UPDATE 守卫 → 1 红（结构 pin）；恢复后零残留。教训：
UPDATE 守卫会在 entry 失守时静默空转——accept 返回 get_goal 不查
rowcount，WS 会把一次拒绝误读成一次成功（goal.state 是未动的
candidate），所以「拒绝必须在 entry 以异常发生」。`test_goal_accept_
owner_gate.py` 9 个；set_goal_status 的 owner 语义（她替用户
pause/abandon 是否越权）与 user/shared 候选的正门确认路径不做，诚实
记录。累计全量 pytest **2377 passed / 10 skipped /
3 xfailed**（上一切片 2368 + 新增 9，对账吻合），**无迁移**（迁移数仍 47），ruff
全范围绿。

**当前增量（2026-10-14；§10 disagreements 落地——分歧与决策分家，
「不替用户决定」有了承载）**：§10 字段块九项里 decisions 与
unresolved_questions 都有表，唯独 disagreements 零实现——line 224
「需要用户选择时进入 waiting，不替用户决定」没有可核对的承载物。
契约：分歧（仍站着的立场，open/settled/invalidated）与决策（已做出
的选择，0026 起 immutable）分家，不给 decisions 加 status——那会给
「决策不可变」的纪律开反例；born open only 无 proposed 半死态；settle
后分歧行**保留可见**（立场是项目历史，与 questions 只显示 open 刻意
不同），invalidated 才是删除线；add 默认 actor=companion（台账维护
者是她，用户直接表态的正门将来再提为必填——现在发明是猜测）；
settle 用单条带 `AND status='open'` 守卫的 UPDATE，拒绝即 False，
IPC 先转 error 再展示 state——**单层够**的理由是「没有会被吞掉的
entry 异常」（§13 教训的镜像：那里 accept 返回 get_goal 不查
rowcount，UPDATE 空转会被 WS 误读成成功）。落地
（`project-disagreements-20261014.md`）：迁移 0049_project_disagreements
（CREATE TABLE + 索引 project_id/status/created_at）+ DISAGREEMENT_
STATUSES 闭集 + Disagreement frozen dataclass + get_project 读面 +
协议 project.disagree.add/settle + IPC + `test_project_disagreements
.py` 12 个。负对照两层：A 废必填检查 → 1 红；B 删 UPDATE 守卫 → 2 红
**且结构 pin 被 docstring 骗过**（docstring 复述同一子串，删 SQL 后
source 检查仍真——上次 docstring 撞 pin 禁词、这次 docstring 帮 SQL
打掩护，教训归一：pin 的子串必须选 docstring 不会复述的形态，行为
测试兜底）。教训：get_project 公开契约返回 dict 非对象，初版 4 处
断言全红；**新增表必须同步 ADR §5 表组**（AGENTS「ADR 与表」条款）——
首轮全量 2388 passed/1 failed，唯一失败就是 test_adr_tables 抓
project_disagreements 未登记，当场补
companion-architecture-v2.md line 293（表名+用途列），重跑回填；
这是迁移三处登记之外的第四处，凡 CREATE TABLE 都躲不掉。探察顺带
记录：set_goal_status 不装 owner 门（唯一生产调用
方是用户的手 goal.status，缺的原语是操作者身份不是一刀切）。位置 pin
第五次移动 0045→…→0049。累计全量 pytest **2389 passed / 10 skipped /
3 xfailed**（上一切片 2377 + 新增 12，对账吻合；重跑前首轮曾因 ADR
§5 未登记新表 1 红，修复后重跑全绿），迁移
**48**（handoff §6.120 声明处），ruff 全范围绿，DOC_CLAIMS_OK。诚实
记录：invalidated 无正门（真实触发条件未在产品出现，不发明）；壳侧
无分歧 UI。

**当前增量（2026-10-14；末道门抓出一条历法炸弹——假时钟的 idle 固定点挂在
墙上）**：验收审计片跑全量门时 1 红：`test_waiting_vs_stalled.py::test_the_
stall_candidate_carries_the_waiting_party`（§17-2 的承重测试，与审计片
无关），而上一片记录的全量读数是绿的——两次运行之间**没有一行代码改动**，
只有墙钟从 10:46 走到 12:05。根因：`stalled_next_steps` 的 SQL 是
`ns.updated_at <= (now - idle_for)`，拿**墙钟写的列**（`set_next_step` 用
模块级 `_utc_now()`，无 `now` 注入点）去比**注入的假 `now`**（测试硬编码
`START = 2026-10-13T04:00Z` 再 `advance(idle+1d)`）——于是真实条件是
`START + 1d ≥ 墙钟`，**引信恰好一天**。探针读数：row.updated_at =
`2026-10-14T04:04:37Z` vs cutoff `2026-10-14T04:00:00Z`，差 4 分钟，
「等小林」被判成没空闲；同文件另两条同形固定引信 11 天与 2 天，所以最先炸的
是引信最短的那条。修法照抄仓库已有手法（`test_activity_autonomy._
seed_stalled_candidate` 对同一张表做同一件事）：`_step` 把行回拨到假时钟
纪元，`START` 保持硬编码（本文件固定的全是**时长**不是日历），再加一条直接
读回 `updated_at` 的护栏固定——删掉回拨当场红，而不是几个月后由一条行为断言
红。不做：不给 `ActivityStore` 加 `now` 注入（生产写路径的时钟注入属 ADR
级改动；`life.py` 的 `GoalStore`/`InitiativeStore` 已有 `clock:` 形，但本片
不为尚不存在的需求铺路）；不横扫所有 `FakeClock` 文件——注入 `now` 的生产
入口只有三处，喂 `project_next_steps` 的只有这一个文件未回拨（排查读数见
spec §6.3）。教训：**固定「时长」的测试不能把假时钟放在墙上**；最小推进量
（`idle+1d`）是最短的引信；全量门红要先分辨「被改动弄红」与「被日历弄红」。
累计全量 pytest **2401 passed / 9 skipped / 3 xfailed**，ruff 全范围绿，
DOC_CLAIMS_OK。诚实记录：上一片的 10 skipped 在本机不可复现（现仅
`test_salience_cues.py:462` 的 9 个参数化用例 skip，sqlite-vec /
sqlcipher3 / Git Bash 三处条件 skip 本次全未触发），历史读数不改写。
`fake-clock-wall-clock-epoch-20261014.md`；`test_waiting_vs_stalled.py`
+1（10 passed）。

**当前增量（2026-10-14；§16/§17 验收审计——十条从「有覆盖」变成可
核对的固定点）**：§16 首版五条与 §17 验收五条在十余份切片文档里被反复
声明「有覆盖」，但没有任何一处可被机器核对——本片逐条探察后把十条
各固定成一条可执行断言或一条引用固定，并给出诚实缺口清单。§16 五条：
Need 五种 ⊆ NEED_IDS 八信号；{project, activity} ⊆ GOAL_TYPES +
fresh schema 有 goal_steps（Action）；ACTIVITY_MODES == 四型（等值
不是子集，挡第五种 mode 混入）；"project" in GOAL_TYPES + shared_
projects 表在（能力级覆盖非特定实例）；AgendaStore.view 可调用
（「休眠恢复」无可固定专词——作息状态机与 life.status 是两个概念，
探察曾误记 872dbee 用 sleep/wake，tests/ 零命中，如实记录不发明）。
§17 五条引用固定读专用测试文件源文本防条款标记被静默删除（不 import
不执行，零回归面）：criterion 1→reading_progress、2→waiting_vs_
stalled、3→goal_status_terminal_guard、4→needs_signals（「不责备」
是结构性的：needs 只产候选不产文本责备，固定产生候选的闸）、5→
activity_outcome+retry_adaptation。诚实缺口进模块 docstring：H1 需
真人实测、F1/F2 外部条件项、三条都不装固定（装了就是假的机器可核对
性）。选型时评估过 candidate 生命周期（过期政策是发明）、set_goal_
status 操作者身份（她没有任何能完成目标的生产入口，YAGNI）、§5
arbitration 接入 explain（initiative_candidates 是 0029 另一套体系，
reason 已有）——都不是缺口，本片是当下唯一零发明的收口。
`goals-life-acceptance-audit-20261014.md`；`test_goals_life_v1_audit
.py` 10 个。教训：create_engine/apply_migrations 是 async 协程（初版
当同步调用报 TypeError）；改函数体为 async 时 def 行要一起改。
累计全量 pytest **2401 passed / 9 skipped / 3 xfailed**（2389 + 本片 10 +
上一条增量的护栏 1 = 2400；实际多 1 是上一切片记为 skipped 的环境条件
测试本机已满足而转绿，对账见上一条增量），**无迁移**（仍 48）、无协议、
无 IPC、不动生产源码，ruff 全范围绿。诚实记录：H1/F1/F2 三条非机器
可核对项不装固定；§17-4 不断言「无责备文本」（弱断言典范）；引用固定住
「文件还在」不等于固定「文件还绿」——本片末道门红的正是 §17-2 引用固定
指向的那份文件（见上一条增量）。

**当前增量（2026-10-15；11.10「旧二进制拒写新库」——探针发现它不但不拒，
还认为自己最新）**：goals-life（11.5）收口后转向 11.10 发布验收。四条验收里
三条需外部条件（干净机/真实双机/证书），**「旧二进制拒写新库」是唯一本地
可验证的一条**——探针一跑就发现行为正好相反：`apply_migrations` 的机制是
「只应用缺失的 id」，于是一个只认识 40 个迁移的旧二进制打开 48 项的库，
`known - recorded = ∅`（**它认为没有缺失**），**写成功了**，写进一个含
`owner`/`parent_id`/`success_criteria` 的 `goals` 表——这三列都是后来的
迁移加的，它从未听说过。危害不是「写坏一行」：它的代码对后 8 个迁移引入的
列没有任何概念，漏 NOT NULL 默认值、违反新约束，且**升级回退**时旧版对着
新库继续跑，中间那段写入没有人为它的语义负责。修复
（`schema-generation-guard-20261015.md`）：`SchemaTooNewError` +
`_refuse_if_db_is_newer`，在 `apply_migrations` **同一事务内、应用任何
迁移之前**比对世代（拒写先于一切写入，否则库会停在两个世代都不理解的
状态）；`app.py::open_store` 捕获后打清楚的一行再 `raise`——日志给运维，
`raise` 给调用方，**静默降级会让「拒写」变成「劝写」**。
**四处判断**：① 世代按 `MIGRATION_IDS` **下标**比而非 id 字符串比
（`0001_initial` 这类带名前缀的文本，字典序与序号只是靠零填充碰巧一致，
任何重编号都会反过来）——专测用 `0009`/`0010` 陷阱固定；② **无法定位的
id 视为更新而非猜它旧**（「猜它大概是老的」正是这条要防的事）；
③ 不加 `PRAGMA user_version`（`schema_migrations` 已是事实库，再加就是
第二处真相）；④ 不做降级/不删库。**两处被读数纠正**：迁移是 48 项但编号
到 `0049`（`0003` 跳过），我按 len+1 造的测试 id 撞上真实命名；
`db_generation` 第一版优先报「能定位的最大 id」丢了最有信息量的那个，
改为优先报不可定位 id。负对照去掉拒写 → 5 条转红。累计全量 pytest
**2409 passed / 9 skipped / 3 xfailed**，迁移仍 **48**（不加迁移），
ruff 全范围绿，完整 25 步 `perf_all` 见切片。诚实记录：**干净机实测未做**
（H1）——本片只做代码级拒写，「真实旧安装包 + 真实新库」的端到端属发布
验收现场项。

**当前增量（2026-10-15；11.10 数据回填的边界：行为是对的，但没用例在守）**：
接上一片「拒写」。11.10 那句「旧版真实数据经新的 schema 迁移，覆盖中断、
失败回滚、旧二进制拒写新库」逐件核：**失败回滚已有厚实的固定**
（`test_memory_continuity.py` 注入 `CREATE TABLE memory_retrieval_traces`
失败，断言 schema 前后逐字一致、数据不动、id 未记录）、**拒写上一片已落**；
剩下「旧版真实数据经新 schema」这一件——0020 里确实有数据回填
（`INSERT INTO assertion_sources SELECT … FROM assertions a JOIN
evidence_events`），但**边界行为零用例**。探针在真实既有行上跑（滚回
pre-0020 形状 → 灌 5 条断言 → 迁移 → 读回）：五条边界全对（真实引用回填、
悬空跳过、NULL 跳过、同一 evidence 多条断言全部回填无 PK 冲突、
`memory_context_state` 恰好一行），而 `grep assertion_sources` 的 5 处命中
**全是别的话题**。这不是覆盖率形式问题：那条 `JOIN` 的跳过行为是
**副作用**而非谁写下的决定——有人把 `JOIN` 改成 `LEFT JOIN`「让回填更
完整」，悬空引用就会进一张声明了 `REFERENCES evidence_events(id)` 且
`evidence_id NOT NULL` 的表，**没有任何用例会红**；有人给
`assertion_sources` 加 `UNIQUE(assertion_id)`，同一 evidence 被多条断言
引用的真实数据直接迁移失败。修复
（`migration-backfill-edges-20261015.md`）：把探针读数固定成 6 条用例，
**不动任何生产源码**（补充固定不修缺陷）。回滚手法与「失败回滚」测试**刻意
不同**（那个注入失败证「不留痕迹」，本片制造旧库好观察回填），docstring
写明以免下一个人当成重复代码；只 DROP 0020 新建的表与触发器、
**不碰它加的列**（`ALTER TABLE DROP COLUMN` 不是所有 SQLite 都支持，
能少依赖一个版本特性就少依赖）。负对照 `JOIN → LEFT JOIN` → **2 条转红**，
且失败比预期更硬：`IntegrityError: NOT NULL constraint failed:
assertion_sources.evidence_id`——**迁移直接失败**而非静默写脏行
（spec §2 预测「撞外键或写脏行」，实际撞 NOT NULL，已修正记录）。
诚实记录：0020 的第二条数据路径 `legacy_deleted`（迁移前就存在的
tombstone 传播）**不重复固定**（规则驱动全集扫描，forget 传播已有覆盖）；
**真实旧安装包端到端仍未做**（H1）——本片是同 schema 内重放回填路径，
不是「拿 11.1 时代的冻结包迁到 48 项」。累计全量 pytest **2415 passed /
9 skipped / 3 xfailed**，迁移仍 **48**，ruff 全范围绿，完整 25 步
`perf_all` 见切片。**至此 11.10 四条验收里三条有本地证据**
（拒写/回滚/数据回填边界），干净机、真实双机、证书、长期试用四项
仍属外部条件。

**当前增量（2026-10-15；11.10 还原崩溃窗口：一个永久的孤儿数据库副本）**：
接「数据回填」。审 `restore_backup` 的四步（verify → 建
`state.db.restore-<id>.tmp`（**完整库副本**）→ 活库归档 rollback pack →
replace）时发现：staged 恢复的 marker 只覆盖「还没开始还原」，
**第 2 到 4 步之间没有任何 marker**——那段窗口里崩溃/kill，磁盘上就留
一个整库大小的 `.tmp`，**没有任何代码路径会删它**（成功路径被 replace
消费、失败路径没有 try/finally、下次启动只认 marker），反复中断反复
累积。探针读数：无数据风险（活库完好，下次还原 `tmp.replace()` 天然
覆盖同名文件），坏的是收尾——用户会在数据目录看到一个来路不明的整库
副本，无法判断它是什么、能不能删。修复
（`restore-tmp-cleanup-20261015.md`）两半：**失败即清**（第 2–4 步全包
进 try，`finally` 里删自己建的那个 tmp——成功路径 replace 之后是
no-op；形状照抄 `objects.py:121` 既有先例，不发明第二套）+
**启动清扫**（`apply_pending_restore` 是唯一「启动早期、引擎未开、
能动文件」的位置，顺手删数据目录里所有 `state.db.restore-*.tmp`；
glob **精确**到这一形状而刻意不写 `state.db*`——那会连活库本体和
-wal/-shm 一起匹配进来；per-file try 尽力而为，一个删不掉不许拦启动、
也不许拦别的孤儿；删掉的记进返回值新键 `cleaned`，日志能说清楚
「启动时清扫了 N 个残留还原临时文件」）。**两者缺一不可**：finally
覆盖「本次进程内失败」，kill/断电下根本不执行 finally，只有下一次
启动能收尾。**三处判断**：① epoch 轮换留在 try 之外——它在 replace
之后跑，tmp 此刻已被消费，给它加清理是空操作，也不必改异常传播形状
（失败仍照旧由 `apply_pending_restore` 的 catch 收）；② 无 marker 但有
清扫时也返回 dict（仅当 `cleaned` 非空）——`None` 已有约定含义
「无暂存还原」，不能拿它吞掉「清掉了 N 个」；③ 只删自己建的路径 + 只
匹配精确 glob，活库/WAL/rollback pack 一概不碰
（`test_sweep_leaves_everything_else_alone` 的六个诱饵固定）。
负对照两条：去掉 finally → 「失败即清」恰红在孤儿仍在；去掉清扫 →
3 条恰红在「没返回清扫结果」；两处还原后复绿、零残留。7 条新用例。
累计全量 pytest **2422 passed / 9 skipped / 3 xfailed**（2415+7），
无迁移（仍 48）、无协议、无 IPC 命令表变化，ruff 全范围绿。
诚实记录：**完整 25 步 `perf_all` 本次未跑**——收尾时应用正以
`pnpm tauri dev` 使用中，vite 持有 :1420（strictPort）且 cargo 持
`shell/src-tauri/target` 锁，e2e 五条与 `shell-cargo-test` 无法并行；
须待应用关闭后补跑并回填，补跑前本片末道门未闭合；物理断电注入未做
（kill 窗口用手工孤儿模拟）。

**当前增量（2026-10-15；她「在忙」时用户的消息不再当场打断她）**：接上一片。
使用者当天提出：「她这个时候在忙 我发消息 肯定是不能及时回复的 那就用消息
队列缓存着 或者其他方式来延迟交给llm 并且将相关背景信息给Llm」（并明说
「不过很难合并就是了」——合并文本不是需求）。核对三条既有让位规则
（`activity_autonomy` 的 busy gate 让**她的任务**让位、`copresence` focus
让**她的主动**让位、`activity_autonomy` B4.3 让**她的任务**让位给用户回合），
**唯独用户的消息从来没有让位过任何人**：`conversation_send` 无条件立即开轮，
`_send` 先取消同会话在跑的回合再开新的——她显式设的 busy override 只进提示
词与 UI，在收消息路径上完全不可信。修复（`deferred-reply-20261015.md`）：
**队列就是消息行本身**（`messages WHERE role='user' AND status='deferred'`，
`MessageStatus.DEFERRED`，status 无 CHECK 故**零新表零迁移**）；忙时 `_send`
在取消旧回合/占预算/调模型**之前**停车（插 deferred 行、发带状态的
`conversation.message`、ack 带 `{deferred:true, reason:"busy", until:<override
到期，未设即 null>}`、**不**建 run、**不**占预算、**不**写 evidence）；
忙完一次性交付一轮：组合文本 = 「（以下几条是我在忙的时候发来的，刚忙完。）」
+ 每条 `[MM-DD HH:MM] 内容`（存 UTC、渲染当地时间），anchor = 首条停车行 id
（不插新 user 行），交付前 `mark_messages_delivered` 翻行挂 run_id 并逐行重发
让壳原位更新；交付触发三条：`life.override_clear` 钩子、`app.py` 30s
`deferred-reply-pump`、启动一次（重启安全：`recover_incomplete_after_restart`
只碰 streaming 行，deferred 行不动）。触发只认**显式** busy override，
working/resting 等作息一律不延迟（没有明说就不算）。静态审阅抓到并修掉两处
真缺陷：① 交付轮的历史重复——停车行在流开始前已翻 complete，会既在组合
`user_text` 里又作为裸历史行出现；修法是 `_send` 把停车行 id 集合经
`history_exclude_ids` 传进 `_run_stream_body` 排除；② 壳的停止按钮被停车 ack
擦掉——`conversation.ack` 原来无条件 `activeRunId.value = runId ?? null`，
而停车刻意不取消在跑的回合；改成只在带 `run_id` 时写。12 条新用例覆盖
R1–R7 + 防重入 + 多会话 + 历史不重复。诚实记录：**本次写入环境无 shell 工具，
pytest / ruff / `shell_build.py` / e2e / `perf_all` 均未跑**，与上一片共享同一次
待补跑的 `perf_all`（:1420 被使用中的应用占着）；跑完前两片的末道门都未闭合。

**当前增量（2026-10-15；「按照人来做」：作息慢回、打字节奏 + 分条、不必每条都
秒回）**：使用者对「感觉还是差点意思」的答案是「就是按照人来做 能明白吗？」，
并选定 **A→B→C 全做**（A 作息慢回 / B 打字节奏 + 分条 / C 不必每条都秒回）。
A 把上一片的停车条件从「用户显式说她忙」扩展到**她自己的作息**：
`LifePhase` 新增 `hold`/`hold_until`，纯函数 `reply_hold` 是唯一判据——
显式 busy override → `busy`（`hold_until` 就是 override 到期，没设即 `None`，
**不发明结束时间**）；休假/病假/事假**不是** hold（那是「今天不在工作时段」，
不是「不能回」）；本地时刻落在 `[工作开始, 工作结束+5h)` 之外（含周末，无论
当天 phase 是 resting 还是 off_duty）→ `resting`，交付时刻 = 下一个工作日开始
（她自己的 `HH:MM`）。停车/交付/触发三条全部复用上一片，组合文本的引导句改为
不指定原因（「下面几条是刚才发来的消息…」），因为慢回现在有作息与 busy 两个
来源；词汇纪律由源码 fence 固定（不写「睡/醒」，只说「不在 / 回来看到」，
与 SELF_LIFE「我不一直在」同一套语言）。B 是**流式分条**：`STYLE_TEXT` 教她
用单独一行的「§」把 2~3 条短消息分开（2026-11-17 从 1~3 收紧：不止一件事时
不再挤进一条）、「§§」表示隔一会儿再补一句；
`runs.py` 的 `_run_stream_body` 里新增分条器（`_burst_feed`/`_emit_bubble_text`/
`_close_bubble`/`_burst_flush_tail`/`_final_bubble`，分隔符可跨 chunk、半截
标记被扣住且**从不写入**），每条气泡是**一行 assistant 消息**，下一条先插空
内容的 streaming 行并发 `conversation.message`（壳显示「正在输入…」），等完
节拍（`burst_pause_s=1.2` / `§§` 用 `burst_long_pause_s=8.0`，从气泡出生起算）
再填字；超时/取消/错误四条终端路径都落在当前气泡，`run_state.message_id` 用它；
**无分隔符时逐字节不变**（`burst.id==assistant_msg`、`text==assembled`、
`splits==0`），证据仍只有一条 `assistant_turn`（`complete_run` 新增可选
`evidence_content`，气泡间用换行连接、尾随分隔符不留空行）。C = 风格半边
（不必答全、能一两句说完就一两句）+ 「§§ 隔一会儿补一句」+ 上一片的 30 秒
pump（当时没回、过后自己想起来）；**明确不做**「她的后台活动压住用户消息」，
因为 `desktop-companion-revival.md:208` 要求用户开口立即让出优先级。壳：
「正在输入… / 正在回应」两态、**用户消息不带任何回执标记**（2026-10-15
用户要求：没回就是没回）、
同一次 run 的连续气泡语音按顺序排队（`lastSpokenRunId` + `append`）。新增
`tests/test_reply_hold.py`（7 条：作息矩阵、夜间停车→晨间交付、词汇 fence）
与 `tests/test_reply_burst.py`（8 条：分条、跨 chunk、节拍、长停顿、单条不变、
尾随分隔符、壳两处 fence）。诚实记录：**本次写入环境同样没有 shell 工具，
pytest / ruff / `shell_build.py` / e2e / `perf_all` 均未跑**，与前三片共享同一次
待补跑的 `perf_all`；四片都尚未提交。

**当前增量（2026-10-15；作息例外与她自己的安排）**：用户在「按照人来做」之后追
加两条：「上班时间是双休 早9晚6 但有时候会请假 有时候会加班 周末和节假日照常上
班」按「默认双休、偶尔上班；例外她和我都能记」落进系统。新增两种覆盖 kind：
`workday`（今天照常上班，**不替换时钟**、只取消「周末 → off_duty」分支）与
`overtime`（今天加班，替换时钟且**无 hold**——她只是晚，不是不在）；两者到期即
失效，夜里的 hold 照旧（周六 03:00 带 `workday` 仍是 resting，摘要「今天照常上
班」，hold 到 09:00）。例外只有两个来源：用户经 `life.override_set` 记一笔（设置
页「她的日常」卡片新增一排按钮：今天休假 / 病假 / 事假 / 在忙 / 照常上班 / 加班 /
清除，`saving` 防连点），或她**自己**在休息日且**没有任何未过期覆盖**时，由新
producer `run_schedule_exception_producer`（`life_loop.py`，`app.py` 注册
`ProducerSpec("schedule_exception", requires=("companion_life", "activity"))`）依据
「她已承诺过的工作」（`activity.list_projects(limit=5, owner="companion")` 里有
active 且 `next_step` 非空）记一条 `workday`（备注「她自己的安排：手上的事还没收
尾」，到次日零点；这条覆盖本身就是一天一次的闸门，第二次判断静默跳过）。刻意不
做：不自动生成加班（时钟的 18:00–23:00 overtime 已覆盖「还在收尾」，再往后延是
用户记的覆盖）、绝不生成请假（设计原文 never invents its own illness）、节假日不
建日历（只能手动记）、不动用户优先权（`revival:208`）、休假/病假/事假仍不是 hold。
新增 `tests/test_life_schedule.py`（12 条：派生矩阵、IPC 拒绝与接受、producer 四种
no-op 与一次性写入、卡片 fence）。诚实记录：**本次写入环境同样没有 shell 工具**，
pytest / ruff / `shell_build.py` / e2e / `perf_all` 均未跑，与前面几片共享同一次
待补跑的 `perf_all`；都尚未提交。

**当前增量（2026-10-15；她的一天）**：用户追问「目前项目是如何理解她有她自己的生活
这个目标的」。读代码后的结论：文档层把「她有自己的生活」定义成**可核对的产物 + 作息**
并严禁编造（不假装身体、不补造离线经历），运行时已有默认关闭的规则心跳（作息/请假/加
班、她自己名下项目的推进），但**没有「她今天做过什么」的记录**——`life.recent` 只给项
目标题+版本+摘要（不带日期），「今天我/昨天我」在人格围栏里仍算编造，后台完成的事也进
不了下一轮对话。本片补的正是这条记录：新表 `life_day_events`（migration
`0050_life_day`；`event_id/day/kind/summary/project_id/origin/created_at`，`day` 用
**本地日历日**），只有两个事实来源，且各自**与事实同事务**落行——（a）她自己的步骤提交
成功（`activity_execution._commit_success`，仅 `actor == companion`，摘要「把「标题」
往前推了一步：…」），（b）被记录的作息例外（`CompanionLifeStore.set_override` 新增
`origin` 参数：用户在卡片按的记 `user`，她自己记的记 `companion`）。没有行就没有说法：
心情、缺席、计划都不写行，摘要 200 字封顶，空白行不写入数据库。读取侧三处：prompt 新增
`life.today`（priority 38，`historical_quote`，逐行 `- …`、单行 72 字截断，空日不贡献
任何文字）、`life.status` 载荷多一个 `today` 数组、设置页「她的日常」卡片新增一排「她今
天：」（最多三条，本地时钟 + 摘要，`data-testid="life-today"`）。ADR-04 §5 表组同步补
`life_day_events`（她一天的事实记录）。刻意不做：不做日记 UI、不放开「今天/昨天」的
dated 自我指称（`_FABRICATED_HISTORY` 一字未动）、用户驱动的步骤不算她的一天、不写任何
凭空的活动。新增 `tests/test_life_day.py`（14 条：词表、单行边界与 200 字截断、空行不
写入数据库、本地日界、顺序、未知 kind/origin 拒绝、两类写入的 origin、prompt 行、注册表、运
行时签名、`life.status`、卡片与执行路径 fence）。诚实记录：**本次写入环境同样没有 shell
工具**，pytest / ruff / `shell_build.py` / e2e / `perf_all` 均未跑，与前面几片共享同一
次待补跑的 `perf_all`；都尚未提交。

**当前增量（2026-10-16；五个生活轴切片的末道门补跑：15 条红全部转绿，2493 passed / 0 failed）**：
前五片（`deferred-reply` / `human-pacing` / `life-schedule` / `her-day` /
`restore-tmp-cleanup`）都以「写入环境没有 shell 工具」收尾，共享一次待补跑的门。
本轮补跑，**抓出并修掉四处真缺陷**，然后全部门禁实测通过：

1. **提示词变长把用户记忆挤出窗口**（human-pacing 引入的回归）：`STYLE_TEXT` 从 242
   长到 367 字符（≈+78 tokens），静态 persona 与用户记忆共用同一 window，评测
   `stress.context_recall` 由 **1.0 掉到 0.9667**（LIFE-04 红）——她多说了几句就记不住
   用户说的事。修法是**把文本压回 240 字符**（比基线还少 2），同时保住三条产品承诺
   （情绪优先、`§`/`§§` 分条、不必答全），**没有**动测试的预算常量。修后回到 1.0。
   顺带把 `persona_style_contract_ok()` 从退役的「2~3 个自然段」改为新契约的五项子串
   判定，并证明它仍**可证伪**（逐个删 marker / 换回旧契约都返回 False）。
2. **夜间停车走网桥被报成 `interrupted`（409）**（deferred-reply × human-pacing 交叉处）：
   停车 ack 没有 `run_id`，`gateway/service.py` 无条件取它 → `KeyError` → 被 fail-soft
   `except` 吞成 interrupted → 409。即**凌晨从 QQ/微信来的消息被告知「失败」**。改为
   持久化 `deferred`、线上映射 `202 pending`（`deferred` 不在 `recover()` 的重标集合里，
   重启不会退回 interrupted）。
3. **`00:00` 上班起点被静默换成 09:00**（life-schedule 真缺陷）：`_parse_hhmm("00:00")`
   返回 `0`，而 `0` 是假值，被 `or 540` 吞掉——测试夹具恰恰用 `00:00–23:59` 固定自由窗口，
   夜里根本没生效。改为显式 `is not None` 判定并加回归用例。
4. **停车交付队列/四个分条测试的到达序随机**：`ORDER BY created_at, id` 在微秒并列时按
   **随机 UUID4** 排序。四个新测试文件因此 flaky（`test_reply_burst` 约 7/10 失败），而
   `conversation.py::deferred_messages` 是**生产**交付队列——用户的停车消息也可能交付颠倒。
   全部改为 `rowid`（插入序的准确表达），四个文件各连跑 10 次共 410 次执行全绿。

**验证读数（本机实跑）**：全量 pytest **2493 passed / 9 skipped / 3 xfailed / 0 failed**
（458.19s；对照补跑前 2474 passed / 15 failed）；`ruff 0.16.8`（== `uv.lock`）全范围
`All checks passed!`；`shell_build.py` `SHELL_BUILD_OK`；**六条 e2e 全部实跑通过**
（`e2e_memory` 13 步、`e2e_appearance` 11 步、`e2e_ui` 9 步、`e2e_life_project` 12 步、
`e2e_model_failure` 7 步、`e2e_copresence_shared` 8 步）；`acceptance_smoke.py`
`ACCEPT_SMOKE_OK`；`doc_claims.py` `DOC_CLAIMS_OK`（迁移 49，补 §6.121 记录 `0050_life_day`）。
独立验证者（两名）另做**反作弊审计**：`tight=175` / budget 180 **未改**、无 `skip`/`xfail`/
放宽断言、产品默认 `ReplyPacing.human()`（`holds=True`）未动、可证伪实验在工作区零残留。

**补跑时另抓出的两处回归（均已修）**：① **390px 窄屏下发送按钮被导航栏盖住**——
本轮的「她的日常」卡长高（例外按钮排 + 「她今天」）把 composer 推到底部 `nav-rail` 之下，
`e2e_memory` / `e2e_appearance` 当场红。因果隔离证实：把该卡换回 HEAD 版本即 13/13 全绿。
实测关键数字：`send 底部 = 724 + 卡高`、`nav 顶部 = 783`，**HEAD 的卡 58px 只赢了 1px**——
即上一片给 `.chat-log` 加的 `min-height:176px` 是**无条件**生效的，它才是把 composer
留在 log 末尾的原因。修法两处协同：卡片 ≤700px `max-height:56px` + 内部滚动（卡再也不能
移动 composer），并把 176px 下限用 `@supports selector(:has(*))` 限定到它真正保护的
**空态**。② **`test_backup_concurrency` 是既有 flaky（非本轮引入）**：它要求每个并发备份
的 `messages` 行数 > 0，但 `create_backup` 在工作线程与回合并发跑，**可能先于第一轮提交
完成**——那时备份**结构完整**（实测 97 张表、`integrity_check = ok`、`verify_backup.ok`
为真）而 messages 恰为 0。实测 HEAD 版本 4/6 失败、工作区版本 4/8 失败。改法是把该判据
换成真不变量（`integrity == 'ok'` 且 schema 含 `messages` 表），并**补一条确定性断言**：
回合结束后再取一次备份，要求它确实持有已提交的行。独立验证者复核后判定
「把错误的断言换成正确的断言 + 补更强断言」，非放宽；其找到的一处理论缺口（有 schema
但无 `messages` 表）已被上述 schema 断言堵住（突变探针实测：旧替代只断表数>0 会漏，
新断言抓到）。修后连跑 12 次全绿。

**如实记录的已知存量与边界**：① **至少 5 处既有（非本轮引入）代码**用随机 UUID
兜 tie-break（`application/life.py:875` + `activity_autonomy.py:337` 的候选选择、
`cognition/store.py:809/399`、`presence/agenda.py:111/139`）；`life.py` 那处经实验坐实
「换台机器/重建库后会改主意」（同一库内稳定），属可见的不诚实，**未在本轮修**，留给后续
切片。② 网桥侧「停车消息被真正交付后取不回那句迟到回复」的关联缺口（见
`deferred-reply-20261015.md` §7.3）未修。③ `390×700`（比 e2e 档矮 144px）仍不成立，
是 `App.vue` 既有高度公式 `max(420px, 100dvh-360px)` 的问题（HEAD 同样不成立），超出本轮
写作用域。④ e2e/soak/gateway 里固定 `SORA_PACING=off` 只为**时间无关性**（产品默认 `human`
未动），停车路径由 `test_reply_hold` / `test_deferred_reply` /
`test_parked_message_is_accepted_deferred_not_interrupted` 专门覆盖。
**仍未跑**：`perf_all.py` 完整 25 步、`eval_all.py`、`cargo test`、真机/真模型/签名/冻结；
本轮未提交。

**当前增量（2026-10-16；接通 QQ 官方机器人——第一个真实平台适配器）**：用户说
「核心功能目前只是一个小 demo」，追问后定为「主要还是 qq，走官方渠道」，并要求
「多网关底层进行记忆共享，但是网关之间聊天记录显示还是各自按照各自的来」。
**源码考查**（按用户要求读 `Hermes-Agent专题/13-多平台网关Gateway.md`）：Hermes 的
`session_key` 只做**会话路由/缓存隔离**，其 Q4 明确写「内置记忆通常属于 profile，
不能把它的作用域等同于 `session_key`」——即它也是**记忆共享、历史隔离**，
与本仓库既有契约一致（`desktop-channel-gateway.md` §61 原文
*Conversation history is separated by route, but cognition is intentionally shared*）。
所以**架构一分未改**，补的是真正缺失的适配器（此前 `native_adapters` 硬编码为 `[]`）。
实现分两半：**纯协议编解码**（`gateway/adapters/qq_protocol.py`，零 IO，110 条用例：
帧解析/心跳 Hello/identify、单聊与群 @ 事件映射、@ 前缀剥离、脏事件丢弃、回复按
UTF-16 码元分片且**不切断代理对**、发送端点分流）与**传输层**
（`adapters/qq_bot.py`：取 token → WS → identify → 心跳 → 收事件 → REST 分片发回，
有界退避重连）。关键设计：适配器是**出站**方向（平台推事件给我们），因此**不经过
loopback HTTP 监听器**，而是**进程内直接调 `LocalChannelGateway.submit()`**，复用既有的
claim 去重/准入上限/停车语义——「记忆共享 + 历史按 route 隔离」由既有
`route_key(channel, account_id, sender_id, conversation_key)` 天然保证。凭据
（`SORA_QQ_APP_ID/SECRET`）走既有 DPAPI 加密写入并进 Rust 白名单（36→42，含
`SORA_QQ_TOKEN_BASE_URL`）；**零凭据即禁用**（不开出站连接、`native_adapters` 为空）；
状态不含密钥/openid 明文；明文 `http://` 基址只允许 loopback。**用户随后提供了官方文档
链接**，Lead 抓取六页逐条核对（`bot.q.qq.com/wiki`）：**多数常量正确**（`QQBot` 鉴权前缀、
`1<<25` = `GROUP_AND_C2C_EVENT`、两个事件名、两个发送路径、opcode 表 0/1/2/6/7/9/10/11、
Hello 心跳毫秒、心跳 `d`=上次 `s`、`msg_id`+递增 `msg_seq` 被动回复、`GET /gateway`），
但**抓出 5 处会让真机联调直接失败的错**并已修：① token 是**独立主机**
（`api.bot.qq.com/app/getAppAccessToken`，与业务 `api.sgroup.qq.com` 不同），原实现把它
拼在业务基址上；② token 失败时 **HTTP 仍是 200**，必须读响应体 `code`，原实现只看状态码
→ 鉴权失败误报 `token_malformed`；③ **被动回复有次数上限**（单聊 4 次 / 群聊 5 次），
原实现按分片数无上限发送；④ Identify 缺 `shard:[0,1]`；⑤ 发送体缺 `msg_type:0`。
假服务改为**双 HTTP 服务器**并加哨兵路由，负对照证明「token 打错主机」不会再假绿。
**独立验证另抓出一处启动崩溃**：畸形 `SORA_QQ_API_BASE`（如 `http://[::1].evil.com`）会让
`urlsplit` 抛 `ValueError` 逃出启动期配置解析，**Core 直接崩溃退出（exit 1）** 而非承诺的
fail-closed；修法是把解析纳入 `try`，补两条回归用例。**验证读数**：定向三文件 238 passed；
**全量 pytest 2678 passed / 9 skipped / 3 xfailed / 0 failed**；ruff 0.16.8 全范围绿；
`shell_build.py` `SHELL_BUILD_OK`；`e2e_ui` 9/9；`doc_claims.py` `DOC_CLAIMS_OK`。
**凭据可从设置页填写**（AppID / AppSecret / 允许的发送者三字段走既有的
read-modify-write + DPAPI 加密写入，并用源码 fence 固定「表单必须真的写这三个键」）。
**用户随后提供了真实凭据**，Lead 用它做了一次**只读**真机验证（不发消息；凭据只走进程
环境变量、**从未写入**，验证后扫描工作区零命中）：token 打 `api.bot.qq.com` → **200**
（79 字符 / `expires_in 7200`），而**修正前的错主机 `api.sgroup.qq.com/app/getAppAccessToken`
真机返回 404**（第 1 处修正的因果链就此闭合）；`/gateway` 沙箱+正式均返回 WS 地址；
WS Hello `op=10`（心跳 41250ms）、identify `intents=1<<25` + `shard=[0,1]` **被接受并收到
READY**、心跳 `op=11` ack；**`QqBotAdapter` 真连沙箱得到 `state=connected`** 且密钥不在
状态载荷里。**并补上最后一个阻塞点——openid 配对**（`SORA_QQ_PAIRING`，默认关、只在零名单
时生效）：开窗时适配器才连接，陌生人**仍不进 Core**（Lead 独立查库验证：连 `gateway_requests`
表都没被创建、0 次模型调用、0 条消息、0 会话、0 回复），只记进有界候选，桌面一键采纳并
**采纳即关窗**。**安全事件**：用户把 AppSecret 直接贴进了会话，已按「已泄露」处理并请其重置。
**仍未验收**：**从未收发过任何真实消息**（无沙箱用户绑定），配对真机闭环也没走。
**验证读数**：定向三文件 253 passed；**全量 pytest 2694 passed / 9 skipped / 3 xfailed /
0 failed**；ruff 0.16.8 全范围绿；`shell_build.py` `SHELL_BUILD_OK`；`e2e_ui` 9/9；
`doc_claims.py` `DOC_CLAIMS_OK`；`acceptance_smoke.py` `ACCEPT_SMOKE_OK`。
微信按用户决定搁置（个人微信无官方 API，hook 有封号风险）。另两点已披露未修：
`QqBotConfig` 校验只在 `from_env`（直接构造可绕过那条安全取舍）、`_delivered` 是**进程内**
去重（跨重启 + 平台重推**可能重复发一次回复**，但不会重复开跑）。

**上一条基线（2026-10-12 生活轴三片）**：全量 pytest 2075 passed /
10 skipped / 3 xfailed（见下条增量末段）。

**当前增量（2026-09-27）**：已完成 Migration `0026_shared_project_lifecycle`、
不可变 typed `SharedProject`/`ProjectVersion`/`Contribution`/`Decision`/
`OpenQuestion`/`NextStep` 与 `ProjectArtifactRegistry`；项目读路径使用 bounded
历史窗口，IPC 新增问题/取舍/下一步命令，离线真实 SQLite 生命周期评测
`sora-shared-project-lifecycle-v1` 为 **9/9 PASS**（v3：SP-07 forget 全域传播、
SP-08 用户回合抢占、SP-09 多日主动时间线），项目热路径
`EXPLAIN QUERY PLAN` 为 `HOTPATH_PLAN_OK`。Migration `0027_project_source_
propagation` 提供 forget → 项目派生对象传播；Migration `0028_initiative_
surface_gate` + 不可变 `InitiativeArbiter` 提供 busy / pending tools /
quiet hours（本地时区）/ 全局每日预算 / 冷却窗 / 过期六类 fail-closed gate，
`RunController._send` 在用户回合开始时 best-effort 抢占 proposed 候选
（defer 不删除，`preempt_count` 留痕）。详情见
`docs/compose/spec/shared-project-lifecycle-20260926.md`。

这不等于 11.5 完整验收：主动候选已有原生壳出现入口（「提议」面板，
`initiative.arbitrate` + `initiative.decide` 反馈闭环，e2e 8 步），但
浮窗/桌面级推送式出现与真实多日人工试用仍开放。

**当前增量（2026-10-03/04；B4 系列 R1–R12，未纳入提交基线）**：自主一步的
完整 Core 链路已本地验证——迁移 `0032_activity_step_runtime`
（step/attempt/budget 三表，持久幂等键 + 单在途尝试 partial unique index）、
`0033_step_catchup_index`（断线补发）、`0034_autonomy_config_ledger`
（自治开关/预算运行时决策账本）；`ActivityStepService`（execute/get/cancel/
retry/recover_interrupted，授权戳在派发前与提交前各验一次）、原子三维预算账本
（unknown 不退款）、受限模型执行器（仅在 chat Provider configured 时注册）、
`LifeLoop` 心跳内 B3 生产器 + 至多一步自治（默认关、允许时段、仅 companion
项目）、前台抢占协调器（用户回合/锁库/关自治同一条失效路径）、
`project.step.*` 与 `autonomy.status/configure` IPC + 协议重生成、
Envelope.seq 广播计数 + boot_id 重连语义、C4 分享链验证
（自治完成 → 候选 → 仲裁，创建候选 ≠ 呈现）。过程修复的真缺陷包括
`_redact()` 脱敏污染（三条假失败门转真通过）、受控调用墙钟 deadline、
锁库三步次序颠倒、`list_proposed` 缺 `created_at` 导致的随机排序、
`CoreContext.steps` 未赋值（IPC 命令不可达）与
**自主步骤预算 scope 硬编码 manual（R12 修复）**。验证：切片文档
`activity-*-20261003.md`、`activity-*-20261004.md`、`autonomy-*-20261004.md`、
`vault-order-and-autonomy-status-20261004.md`、`event-seq-and-share-chain-20261004.md`、
`eval-redaction-fix-20261004.md`、`autonomy-config-20261004.md`。
B4 剩余：壳侧呈现（开关/预算/分享的 UI）属 D2；被抢占/超时结果无 checkpoint；
真模型预算路径归 F1。

**当前增量（2026-10-04 第二批；D2-a 壳侧纵向）**：她的作品与自主推进首次
用户可达——`ProjectPanel` 归属筛选/徽章（`project.list` 透传 owner）、同意
开关（`project.companion.consent` 新增只读查询，读取不写账本）、手动一步
（`project.step.execute`，companion 完成仍需下一步自带来源证据，UI 不绕过）、
执行历史（`project.step.list` 权威查询）；设置页新增「她的自主推进」
`AutonomyPanel`（消费 `autonomy.status/configure`，三授权独立文案，
回执即状态）。新增计划点名的 `shell/e2e/life-project.e2e.mjs`（6 步：
同意→她的作品→手动一步 v1→撤权→自治开关且心跳启动）。
**e2e 抓到生产级真 bug：`count_proposed_tools` 是 async，却在心跳门/tick/
status 载荷三处被当同步用——协程恒真值使生产环境心跳自 B2 起从未真正
tick 过（测试全用同步假值所以全绿）**。修法：`LifeLoop` Gate 契约升级为
`bool | Awaitable[bool]`，app.py/status 显式 await，源码形状固定 + 真实
ConversationStore 回归。详见 `life-project-ui-20261004.md`。D2 剩余：
近况卡片、`project.step.state` 推送消费、watermark 续传、原生两窗一致性。

**当前增量（2026-10-04 第三批；D2-b）**：近况卡与广播消费闭合——Core
`list_recent(latest=N)` 新增展示读（最新 N 条、newest-first、无游标；补发
游标契约不动并在测试中复验）；壳 `useCompanion` 追踪信封 seq/boot_id
（hello.ack 检测缺口/重启 → 重读权威行愈合）并实时消费
`project.step.state` 终态广播（按 step_id 去重并入近况序列）；聊天视图新增
`RecentActivityCard` 近况轻卡（默认一行摘要、可展开下一步；无产物如实显示
「还没有开始」）；项目详情信息层级重排为作品内容优先（D2.3）。
`life-project.e2e.mjs` 升至 7 步（近况卡摘要/项目名/展开断言）。
详见 `recent-activity-20261004.md`。D2 剩余：原生两窗一致性（D4）、
watermark 逐事件续传（暂无调用方）。

**当前增量（2026-10-04 第四批；D2 收尾 + D4 准备）**：手动一步的种类选择器
接入 Provider 状态（未配置模型只提供本机整理并明说不联网不耗预算；配置后
story/reading 出现并注明消耗自主预算；e2e 离线断言恰好一项）；
`docs/compose/spec/native-desktop-acceptance.md`（§10-V3 点名的 D4/E3
原生操作与证据清单：N1–N9 + A1–A5，清单非结论，执行留证后回填 D4）。
至此 D2 的 Core/壳/评测面全部闭合；剩余为原生实测（D4）与外部条件项
（F1/F2），以及 C3 的首个纵向。

**当前增量（2026-10-04；B4-f 可引用来源）**：她的步骤第一次「有可能」真的带依据——协议此前
没有任何读法能拿到一条真实存在的证据 id，而壳的下一步表单也从不发 `source_evidence_id`，
两条合起来使 `ProjectPanel.vue:112` 的门在真实使用里永远关着（唯一跑通它的 e2e 用的是自造
字符串）。新增只读命令 `evidence.recent`（限对话范围、40 字摘要、**已遗忘的证据不再出现在
清单里**、`rowid` 兜底排序），`ProjectPanel` 加来源选择器并随 `project.next_step.set` 发出
真实 id。步边界的存在性校验（F-4）仍是下一步，且必须与 19 处假 id 夹具和 e2e 同片改完；
详见 `evidence-citable-source-20261004.md`。验证：新增 3 例（含真实 WS）、
`shell_build`、`protocol_drift`、全量 1705 passed。

**当前增量（2026-10-10；B4 剩余 E1 step checkpoint 收口）**：被抢占/超时/
被拒步骤的结果不再蒸发。迁移 `0039_step_checkpoint` 给 `activity_attempts`
加 `checkpoint_kind/content/truncated/at` 四列（`_ensure_column` 可重入）；
`_commit_success` 的全部 8 个拒绝分支同事务落 `rejected_draft`，流式超时经
应用层 `ModelStepTimeout` 携带已收前缀落 `partial_output`（端口契约
`ModelProviderError` 不携带内容——偏差与理由记录在切片 [S5]）；内容上限
8000 字符截断记 `truncated`。读面 fail-closed：`StepSnapshot.checkpoint`
在声明来源失效后只返回 `{kind, redacted: source_invalidated}`，无 content；
retry 诚实重跑、旧 checkpoint 不喂回模型、预算旧 attempt 保持 UNKNOWN 不
双扣。13 条 CP 测试（T1–T11 + 成功路径无 checkpoint 负对照）+ 快照固定键
集合扩展 + 变异 M1–M5 全部 CAUGHT；commit `93e0f47`。本片是数据与读面收口，
不新增 UI 呈现；D4 原生实测与 F1 真模型路径的验收状态不变。详见
[step-checkpoint-design](../compose/spec/step-checkpoint-design-20261009.md) [S5]。

**当前增量（2026-07-20；P-32「把她当成一个真实的人来设计」）**：界面上任何一句
关于早空的话，要么是她自己说的，要么是系统转述的事实。落地四处：Core 早已为
八个调节信号写好她自己的句子（「她最近很想和人交流」）并随生活快照下发，壳却
改印档位（连接偏高）——生命卡改为渲染她的句子；「她的一天」的步骤记录改为第一人称；
提议面板去掉 Core 的闸门／冷却／预算措辞，并把八个拦截理由译成人话（Core 拥有
闭合集合 INITIATIVE_REASONS，壳拥有句子，与 RUN_ERROR_TEXT 同一做法）；反思队列
的「待确认的观察／凭 N 条来源」改为「她还没确定是不是自己的话／有 N 处依据 ·
等你点头」。门禁 tests/test_person_voice_surface.py（7 项，含两组集合对照）与
浏览器旅程 ui 第 15 步。详见
[person-voice-surfaces](../compose/spec/person-voice-surfaces-20261020.md)。

### 11.6 Vault 锁定、加密存储与恢复：进行中（首个 Core 纵向已验证）

**现状增量（2026-11-16 审计承接）：转换在哪条路径写入、哪条仍不写入**：
- **sealed boot 自 S4 起是默认产品路径**（`config.py` 的 `sealed_boot_enabled()` 默认
  返回真；翻转记录见 §12「sealed boot 的两条真 Core 判据进门禁」与
  `sealed-window-s4-verification-20261019.md`）。下文 S2b 的「开关默认关」是那个时点
  的状态，由本条承接。
- **转换写入限定于「已暂存标记 + 解锁」路径**：`verify_sealed_boot.py` 对真 Core 跑
  8 项全绿（verify_tree 门成员），矩阵七例的 privacy/staged 行由它负责量；U1、S4、
  P-02 的加密读数都带这条路径限定。
- **首次安装设库路径仍不加密**：`onboarding.set_vault` 只做 `create_privacy` 与状态
  保存，没有 `stage_conversion` 调用（`onboarding.py:153-169`）；缺口已缩窄到这一次
  调用（`privacy-encrypt-gap-narrowed-20261028.md`）。第十六个缺陷与验收句「privacy
  必须密码 KEK 解锁」在这条路径上仍未成立。根因修复属产品决策，三个选项：设库时
  自动暂存（加密在下一次重启发生，界面在此之前不得声称已加密）；设库时同步转换
  （用户等待，需要进度与失败出路，`-wal` 里的明文页要先处理）；维持现状（用户经
  面板手动暂存，privacy 承诺在默认安装路径上保持开放）。
- **演练的红是该缺陷的诚实证明**：`privacy_restore_drill.py` 测量设库路径（从不暂存
  转换），2026-11-16 实跑仍红两项 `live_db_is_encrypted` 与
  `restore_deferred_while_sealed`（同一根因；`--keep` 核对 state.db 与备份文件头均为
  明文，数据根 pending-*.json 计数 0）。它是 perf_all 的 KNOWN FAILURE 成员（约定至
  2027-01-31），同日实跑 `PERF_ALL_OK (1 known failure(s))`；不进 verify_tree（该树
  没有已知失败概念，见 P-329 切片）。根因修复后演练自己变绿，不需要改演练。

**同日增量（P-02 闭合：明文回滚副本不再长期存在）**：
转换成功后磁盘上原本留着一份**明文整库**副本（实测 1,015,808 B、无钥匙可读 237 张表、
单文件固定名），而转换正是用户要求的「把库加密」——这份副本让隐私承诺在磁盘上不成立。
先实测（`probe_conversion_rollback_archive.py`），再由用户授权工程侧拍板（「这个你自己来做呗」）：
选 **B1 短生命周期变体**，A（告知）保留为兜底。实现三处：`adopt_converted_database` 在 swap+清
sidecar 成功后**同进程删除**副本（失败路径仍把副本放回；`keep_rollback_archive=True` 是唯一保留
开关）；`sweep_conversion_rollback_archive` 在启动时清扫「swap 与删除之间被杀」的残留，且**仅当**
live 库加密且钥匙真能打开才删；`conversion_rollback_status` 语义改为「尚未清掉的残留」，
A 的提示只在残留时渲染。**修后同一探针**：`archive_exists=false` / `MISSING` / 目录 0 文件，
而转换照旧成功（ENCRYPTED、READY、marker 消费）。新增 `tests/test_conversion_rollback_archive_removal.py`
9 项；既有 3 项归档完整性测试改为显式保留后仍绿。**未做** B2（加密归档）/C（纳入保险库）：
要新密钥来源与解密恢复路径，属新切片。见 `docs/compose/spec/conversion-rollback-archive-removal-20261019.md`。
**同日增量（U9 工程半：两把钥匙冲突从「无名 traceback」变成有名字的拒绝）**：
设计 U9 一直只有读码记录（「`SORA_DB_KEY` 与保险库派生钥匙的优先级从未产品化」）。
本片先实测再修能修的那一半。实测（新探针 `core/scripts/probe_key_source_conflict.py`）：
两来源并存且不同时 **vault 钥匙胜出、`SORA_DB_KEY` 被静默忽略、零日志行**；
「钥匙有 + 库加密 + 钥匙打不开」这条**既没有名字也没有句子**——
`DatabaseError: file is not a database`、**36 帧**，真 Core 启动 **112 行**输出、末尾是 traceback、
没有一句能照做的话。修法与两个兄弟拒绝同形：`verify_page_key()`（一次只读连接 + 一次
schema 读）+ `DatabaseKeyRejectedError`，`create_engine` 在造引擎前抛出；`app.py` 记一句
可照做的拒绝并 `SystemExit(1) from None`；两来源不一致时**每进程告警一次**。
修后同一 probe：启动合并输出 **4 行**、无 traceback、**末行即拒绝句子**，仍然拒绝启动（行为不变）。
代价实测 **median 148.76 ms**（140.30–181.32，20 次）＝与每条新加密连接同源的 SQLCipher
PBKDF2，明文安装 0。**优先级本身未改**：哪把钥匙该赢（文件是另一把加密的是否自动回退）
仍是产品决策；本轮只让它不再静默、不再无名。新测试 `tests/test_database_key_rejected.py` 8 项，
REFUSALS 漂移门禁 3→4 条。见 `docs/compose/spec/key-source-conflict-20261019.md`。

**同日增量（U1 实测：sealed 窗口是 USABLE-BUT-CONFUSING —— 不用退回 §3.A）**：
S2b 默认关的唯一理由是设计 §3.D 的**证伪条件**（壳若在"Core READY 但没有 store"下给不出可用
解锁屏，就该退回 §3.A）。本轮**只量不改**：真隐私库 + 真暂存标记 + `SORA_SEALED_BOOT=1` 的真 Core
+ 真浏览器（新探针 `core/scripts/probe_sealed_window.py` + `shell/e2e/sealed-window.probe.mjs`），
**12 项机器观测 + 5 张截图**。**正面结论**：sealed 启动不是死路——用户走
**设置 → 隐私与保险库 → 输入密码 → 解锁**，同一条 socket 随后被装配好的运行时接管、
**聊天真的来回**（离线模型回了话）、**暂存的转换在这次启动里就写入**（`PLAINTEXT → ENCRYPTED`，
`marker_left=False`）；**§3.A 备选不需要**。**四个已量到的呈现缺陷 = S4 工作清单**：
W1 sealed 窗口被渲染成**应用级错误**（红条 `Error: 该能力当前不可用（技术原因：conversation not initialized）`），
落地页也不提示"保险库需要解锁"；W2 那条错误条**过期**（解锁成功后仍在，直到下一次成功命令才消失）；
W3 保险库面板的"数据库"行**过期**（状态取自解锁应答，而应答在完成之前组装）；
W4 面板那句"**已记录：将在下次启动时把数据库转为加密文件**"在 S2b 打开后就是假的（本次会话就会落）。
另与 S3 相邻：`conversion_supported` 目前只看 `SORA_DB_KEY`/便利库，隐私库这条路径也该算"支持"。
**边界**：本片零产品行为改动（探针显式设开关，默认路径、矩阵七例、既有旅程全不变）；
判决由脚本按**预先写好的规则**算出（`verdict()`），不是读图印象；探针**不进任何门禁**（按需运行，
代价"没人跑就等于没人验"已知并写进文档）。见
`docs/compose/spec/sealed-window-u1-measured-20261019.md`。

**同日增量（隐私库转换 S2b：引擎在解锁之后才建 —— 转换首次真的写入）**：
从 §6.173 起十几轮交接反复写着"**核心缺陷仍未修：隐私库的转换依然永远不落**"。
S2b 把它接上：需要 key、没有 key、但有 key 来源时，**先不建任何东西**——
`sealed_context`（只有 token/paths/vault_service，`db_ok()` 恒 False）由 IPC 服务，
`SealedBoot.complete()` 在 `vault.unlock` 成功那一刻被触发（`ctx.on_vault_unlocked`，
LATE_BOUND 登记）：**先 `finish_store`（转换在这里，engine 仍未存在，于是
"no engine exists" 是字面事实）→ 再 `assemble_runtime` → `holder.swap`（换上下文并把
已连接 socket 的 emitter 搬过去）→ 最后才起 pumps 与 gateway**。完成是幂等且可续的
（先记 engine 再装配，重试不会建第二个）；解锁回复在状态载荷组装**之前**触发完成，
所以面板收到的 `vault.state` 里 `conversion_pending` 已是 false。
**开关 `SORA_SEALED_BOOT` 默认关（S2b 时点状态；S4 起已是默认路径，见本节顶部现状增量）**：设计 §3.D 的证伪条件（壳在"Core 已 READY 但没有 store"
时渲染成什么样 = U1）**还没量过**，在没量之前翻默认就是用已知限制换未知的"看起来坏了"。
**证据**：新脚本 `core/scripts/verify_sealed_boot.py` 对**真 Core**跑 8 项全绿——
sealed 启动照样 READY、**它确实在等**（库仍 PLAINTEXT、标记仍在）、sealed 期内要 store 的命令答
`unavailable`、解锁回复 `conversion_pending=false`、**同一条 socket**随后由装配好的运行时服务、
**`db=ENCRYPTED marker=False`（转换已写入）**；单测 4 项（含"错误密码不触发、正确密码触发"走真实 WS）；
变异：**NEG1（开关恒 False = 产品默认）与 NEG2（sealed 恒 False）都让脚本红**（负对照证明脚本量的
是开关的效果），MUT3 让 2 项单测红，**MUT4 幸存且合理**（失败走异常路径，判断之后的代码不执行——
它是防御性的，不是测试缺口）。门禁：e2e_ui 12 步、vault privacy 11 步、**矩阵七例逐字不变**
（开关 off；矩阵那条 privacy/转换 staged 的变化由新脚本负责量）、全量 **3085 passed**。
**顺带被既有门禁抓到两处结构回归**并修好：`test_companion_life` 的日志锚点（把多行日志调用
改回单行，只动形状）与 `test_life_loop` 的 A5 停机次序/心跳门控判据（按 `runtime.*` 新名字更新，
断言本身一字未改）。**未做**：U1/U3 渲染测量（**翻默认前必做**）、S3（谓词扩展 + 重写已不准确的
"两种保险库模式都一样"文案）、S4（壳侧解锁屏）、S5（崩溃注入）。见
`docs/compose/spec/sealed-boot-s2b-conversion-lands-20261019.md`。

**同日增量（隐私库转换 S2a：把装配抽出来 + 让 IPC 能换上下文）**：S2（sealed boot）要在解锁后
再走一次"完成"、并在**同一个进程**里把完整运行时装上，所以需要两件基础设施，本轮做出来、
**行为零变化**。① `assemble_runtime(pre, paths, engine, applied, auth_token, *, enable_sqlite_vec)`
承担 `app.py` 原 515–1198 行的全部装配（约 684 行**逐字搬移**，diff 仅 +78/−22），返回
`AssembledRuntime`（ctx/runs/life_loop/gateway/embedding/provider_status/life_snapshot_tick）。
**边界不是猜的**：AST 自由变量分析给出"块从宿主借用"的名字恰好六个、"尾部需要"的块内绑定
恰好七个——两者就是签名与返回包的全部（第一版分析把 lambda 形参 `token` 误报成宿主借用，
修正后才对）。② `CoreContextHolder` + `create_ipc_app_over(holder)`：HTTP 与 WS **每次**读
`holder.current`；WS 在上下文被换掉时**把 emitter 搬到新 ctx**（不搬的话客户端"每个命令都有
回复、却再也收不到任何事件"）。`create_ipc_app(ctx)` 保留为薄包装（~95 个调用点一行不改），
**生产路径也走 holder**，所以这条机制在真启动里被执行。测试：新 3 项
（`test_ipc_context_holder.py`，含"在同一个已连接 socket 上换上下文"）+ 1 项加强
（`run_forever` 不得再自建 VaultService）。门禁：`e2e_ui` 12 步、`e2e_vault_privacy` 11 步、
**boot matrix 七例逐字不变**、全量 **3081 passed**、ruff 与 `doc_claims` 绿。
**被两道既有门禁各抓到一件事**：契约门只认接收者**字面叫 `ctx`** 的属性访问，我写
`current.remove_emitter(...)` 于是被判"声明了没人读"——改法是给 emitter 簿记变量改名
`attached`、结束清理仍走 `ctx.`（不放宽门禁）；`test_temp_root` 报的 `core/sora-run-*`
查证是**我自己 `job_kill` 掉的 e2e** 留下的 `run_bounded` 捕获目录（父进程被杀、
finally 没跑），**不是产品泄漏**，删掉即绿。**未做**：S2b（`sealed_context`/`complete()`/
解锁触发/次序重排）、**S2b 之前必须先渲染一次 sealed 窗口**（设计 §3.D 的证伪条件：
壳若给不出可用的解锁屏，应退回 §3.A）、S3/S4/S5。见
`docs/compose/spec/sealed-boot-s2a-assembly-and-holder-20261019.md`。

**同日增量（隐私库转换 S1：把"开店"分成判定与完成 + 单实例 VaultService）**：
最长寿的那条遗留（隐私库下暂存的转换**永远不写入**）按设计
（`privacy-vault-conversion-design-20261019.md`）开工，本轮是 **S1 = 纯切分**：
`open_store` 分成 `preflight_store`（建 engine 之前的全部步骤 + **判定**
`sealed = needs_key_now and not has_key_now and key_path_exists`，**只算不用**）与
`finish_store`（转换 → 撤回钥匙 → `create_engine` → 迁移 → app_meta），
`open_store` 保持三元组契约，14 个非启动调用点一行不改。
**顺手修掉记了多轮的"两个 VaultService 实例"**：`VaultService.__init__` 会重注册全局
page-key 解析器，于是 `run_forever` 的第二个实例把 `finish_store` 刚为**明文库**
执行的撤回（防 §6.23"开不了机"的那条）**悄悄恢复**——现在复用 preflight 那一对：
一个 vault、一个 service、一次解锁、一个权威（只有"没有 vault 文件"时才在
`run_forever` 里建，保持"不隐式造 vault"的既有契约）。
新增 `test_sealed_boot_preflight.py` **8 项**（零回归边界、隐私库是"能打开的门"、
无钥匙来源必须继续可读拒绝、便利库已解锁不必等、撤回在 boot 形状下仍然成立并
**当场演示**第二个实例如何把它翻回去、`run_forever` 的构造点必须在 guard 之后），
**变异 8/8 杀死**。门禁全部实跑：**`verify_vault_boot_matrix.py` 七例逐字不变**
（含 `privacy/转换 staged → db=PLAINTEXT marker_left=True`——**它仍然延后，正是 S2 要修的**）、
`e2e_ui` 12 步、`e2e_vault_privacy` 11 步（`deferred=1` 与切分前一致）、全量套件绿。
**未做**：S2（`CoreContextHolder`/`create_ipc_app(holder)`/`sealed_context`/`complete()`/
把 `run_forever` 约 640 行装配体抽成 `assemble_runtime`/WS emitter 迁移）、
S3（谓词扩展 + 重写已不准确的"两种保险库模式都一样"文案）、S4（壳侧解锁屏，
设计 U1 明确"sealed 窗口壳渲染成什么样完全未验证"）、S5（崩溃注入）。
**S2 之前不能宣称"隐私库的转换能写入"。** 见
`docs/compose/spec/sealed-boot-s1-store-preflight-20261019.md`。

**同日增量（ChannelsPanel 的适配器/网关错误：§6.183 写"未量"，本轮量掉并修在边界）**：
§6.183 结尾自己留着"**适配器的错误不是 IPC code，未管、未量它是否英文**"。量掉的结果是
**系统性缺陷**：`gateway.status` 的 `error` 与 `adapters[*].error` 全是英文 snake_case **码**，
共 **33 个**（`listener_failed`/`invalid_credentials`/`token_rate_limited`/`reply_too_large`…），
而面板的 `role="alert"` 原本是 `{{ error || gateway?.error || adapterError }}`——
网关绑不上端口时**用户读到的整句就是 "listener_failed"**。**33 个码 + 7 个状态 token**
（`misconfigured` 等，见下）新增中文表 `shell/src/lib/gatewayErrorText.ts`，
在同一形状上修：**码选一句中文、码本身作为"技术原因"保留**（诊断不丢）。接三处渲染点
（行详情/适配器聚合/`role=alert`），采纳失败那条 **Tauri 英文句子**（`core_process.rs:146`）
前面也补了中文句。**方法上最有价值的一点**：我第一版 AST 扫描器只看到 **16/33** 且测试全绿，
派出的**独立审计**（不复用我的探针，逐行读源码 + 真跑：坏配置、真占端口、桩 listener、
适配器会话失败阶梯）才给出 33——漏掉的 17 个全在"**异常携带的码**"（`_fail(exc.code)` ←
`raise _SessionFailure("…")`）与"元组赋值"两种形状里。故本轮测试**不靠单一探针**：
静态扫描 + **独立枚举出的声明式期望表**取并集双向核对，扫描器本身再按**五种形状**做夹具自检；
`test_gateway_error_text_covers_codes.py` 10 项，**变异 18 杀 / 1 无操作**。两个幸存者各教一件事：
①防腐烂断言**按文本搜字面量**时，**docstring 里的同一个 token 让改名通过**（改 AST 常量后红），
②"retry=True 不得被收集"的夹具**没有任何处理器绑定那个类**，断言在测一条到不了的路径。
**真渲染补上了 §6.183 的缺口**：门内的 `shell/e2e/ui.e2e.mjs` 现在以"启用但配置错误"的网关启动
Core，第 9 步进"渠道"页断言"主句中文 + **诊断仍带 invalid_token** + 状态芯片中文"，
**12 步全绿**（截图 `dist/ui-e2e/06-channels-gateway-error.png`）。
**而第二个缺陷正是看一眼截图才发现的**：状态芯片仍写着 **`misconfigured`**（`localState` 落到裸 token）——
审计早标为"同族、未修"，我原本把它写进了"未做"；改成状态表后重渲为 **"配置有误"**。
**未做**：`GatewayError` 新码只被期望表兜住（扫描器按同模块取码，`http.py` 10 个桥接码故意不进表）；
适配器行未与告警行共用同一函数；状态扫描看不到只从 dict 字面量产生的状态；
`core_process.rs` 那两句仍是英文（只是前面有了中文句）。见
`docs/compose/spec/gateway-error-text-at-the-shell-boundary-20261019.md`。

**共享工作树的插曲（如实记）**：本轮与另一切片（`frontend-perf-slice-20261019`）**同树并行写入**。
它的 `syncActiveRun` 倒序化让 `tests/test_active_run_protocol.py` 的一条**源码形状断言**失效
（行为等价：仍是"最后一条 streaming 消息的 run_id"）——那是全量套件唯一的红，我把断言改成
**固定语义**（必须来自 `status === "streaming"`、不得读 `run_state`）而非固定 `.find(...)` 的写法。

**同日增量（167 条英文错误消息：上一轮修的是其中一个例子）**：§11.6 上一段留了
"**Core 侧其他英文文案未审查、是否到 UI 面上没查**"。本轮量掉，**结论是系统性的**：
`make_error` **203 处中 167 处（82%）纯英文、仅 2 处中文**；shell 侧**错误变成可见状态 69 处**、
**渲染错误绑定 11 处**、**两者都有的文件 9 个**。关键一行是 `useCompanion.ts` 的
`reject(new Error(String(reply.payload.message ?? "请求失败")))`——**Core 英文诊断被直接包成 Error**、
面板 `catch` 后原样显示。**但 `test_goal_status_terminal_guard` 写着
"the message is the entire diagnosis"——"Core 消息是诊断"是刻意设计、不该改**；
错的是**另一端**（shell 把诊断放在用户读的位置），**故修在边界**：
用机器可读 **code 选中文**、**诊断原样保留并标注"技术原因"**，新增
`shell/src/lib/coreErrorText.ts` 接在**命令应答 reject** 与**应用级横幅**两个边界点——
**一处改动、9 个面受益**。测试（`test_core_error_text_covers_codes.py`，5 项、AST 交叉核对）
断言每个 code 有中文、无孤儿、句子中文且互不相同、**不得等于 fallback**、
两个边界点确实用了映射；**第一轮就抓到 `not_found` 缺失**（手工清点漏、AST 没漏）。
**变异 6/6 杀死**——其中 MUT4 第一次 SURVIVED 是真缺口（"互不相同"只比条目之间、
**没和 fallback 比**，写成 fallback 原文即等于没有映射），补断言后全杀。
**未做**：只改两个边界点（**别处仍自拼文本，如 ChannelsPanel 的适配器错误，未量是否英文**）；
**只覆盖字面量 code**（**34 处动态 code 不在核对范围**，带新 code 时**不会拦**）；
**没有真渲染验证**（**没在浏览器触发过 Core 错误**）；诊断仍英文内联同行
（**是否折叠未决策**）；**"Core 消息该不该区分面向用户/面向诊断"没有立项**。见
`docs/compose/spec/core-error-text-at-the-shell-boundary-20261018.md`。

**同日增量（失败提示读不通：中文句子里塞着 Core 的英文异常）**：§11.6 上一段修的是
"**延后**被误报为失败"，**但那一行本身的问题没修**——`lastConversionError` 是
**Core 的原始英文**（`backup.py` 写 `f"conversion failed: {exc}"`）**被插进中文句子中间**，
真失败时显示 "上次转换未能完成: conversion failed: [Errno 21] Is a directory: …。重试会…"；
**修 deferred 只让它少出现，没让它在出现时读得通**，而它恰是**真出问题时唯一看得见的一句**。
**修法**：主句纯中文（`vault-convert-failed`），原始原因放**单独一行**
`vault-convert-failed-reason`、**标注"技术原因（供排查）"**、**弱化为非警报色**；
**原始文本不丢**（引导日志早滚没，那是用户/支持唯一线索）。**故意不写"数据未被改动"**：
失败可能发生在 `adopt_converted_database`（换主文件）**中途**，而"adopt 中途失败"
**是已记录的未测情形**，写"没被动"就是猜（"Nothing was modified" 只在**延后**路径成立，
该推理不能搬过来）。**真渲染**：旅程加 PHASE B，**11 步全过**——主句无原始英文、
原因在独立标注行、延后提示消失（`deferred=0`）；**诚实说明** PHASE B 的 payload 是手写的
（故"标记+失败并存"那屏同形**不可达**），验的是**通知排版**，**Core writer 由 Python 测试覆盖**。
**顺带查出更危险的相邻问题**：面板"见 deferred 就显示延后、且不显示失败"——
**若真实失败被记成 `deferred: true`，失败就藏在延后提示后面、用户永远不知道坏了**；
原测试断言了 `converted is False`/有 `error`/有 `at` **却没断言 `deferred is False`** → **补上**。
**变异 3/3 杀死**（塞回主句 / 把失败记成 deferred / 去掉独立行）。
**旅程又踩坑**：注释里用**反引号**包 `backups`，而整段是 **JS 模板字符串**——
反引号截断，报 `Unexpected identifier`（模板串里写东西先看反引号与 `${`）。
**未做**：**核心缺陷仍未修**（隐私转换依然永远不落）；**PHASE B 手写 payload**、
**真实 Core 失败+真渲染的贯通没做**；**Core 其他英文文案未审查**
（启动日志英文面向排查可接受，**是否也会出现在 UI 面上没查**）；
**"技术原因"是否该默认折叠**未验证未决策；**旅程不入常规门禁**（按需——没人跑就等于没人验）。见
`docs/compose/spec/conversion-failure-notice-readable-20261018.md`。

**同日增量（真渲染隐私面板：证实两条挂了两轮的断言，并发现一个自造矛盾）**：
"隐私不给按钮"（§11.6 §6.171）与"隐私显示 deferred 提示"（§6.173）都依赖一段
`v-if/v-else-if` 链，而**读链 ≠ 渲染**。shell **无组件测试框架**，故新增
`shell/e2e/vault-privacy.e2e.mjs` + `core/scripts/e2e_vault_privacy.py`：
**真 Core + 真隐私保险库 + 真浏览器**（数据 Python 预建）。
**旅程踩坑**：面板在 **隐私与保险库**（不是数据与工具，`ui.e2e.mjs` 本来点对，我抄错）；
且不应在"三个可能 testid"上 waitFor（分不清"没渲染"与"选了另一行"），
改等稳定锚点 `vault-panel` 再打印实际 testid。
**结果：两条断言均成立**（`deferred=1`、`button=0`、`staged=0`、无页面错误），
并**证实 §6.179 那条"未验证"的推断**：隐私模式**确实**显示 deferred 提示。
**但截图暴露了自造矛盾**：同一事件被显示两遍——"上次转换未能完成…重试将再次安排在下次启动时
进行" 与 "已记录，但上次启动时无法完成…"。**根因**：`lastConversionFailed` 只判断
`converted === false`，该条件对"**试过但坏了**"与"**根本没试（没钥匙）**"**同样为真**；
§6.170 写下"**deferred ≠ failed**"并给 Core 记录加了 `deferred` 字段，
**但面板 computed 没用它**——规则在 Core 侧落实、在 UI 侧漏了。
**修法**：`converted === false && deferred !== true`。**该发现只可能来自看渲染结果**
（代码读起来对、两条断言各自也通过，是截图让矛盾显形）。修后 `failed=0`。
**测试与变异**：旅程新增 `a deferral is not ALSO reported as a failure`、
静态测试断言 computed 含 `last.deferred`、另一条断言旅程保留该断言；
**变异 2/2 杀死**。工程细节：`pnpm dev` 的 vite 是孙进程，
`proc.kill()` 在 Windows 杀不到 → **永不退出**；改 `taskkill /T /F` + 显式 `process.exit`
（**现在 9 秒**）；数据根自删（`output/e2e-scratch` 已堆几百个历史目录）。
**未做**：**旅程不入常规门禁**（组件表在并发写入者地盘、且要起 Core+vite），
**按需运行——没人跑就等于没人验**；**核心缺陷仍未修**（隐私转换永远不落，只修了显示）；
**Core 错误文案仍是未翻译英文**（截图里直接给中文用户看）；**`failed` 文案现成死路**
（修好后走不到），真实失败路径渲染未单独验证。见
`docs/compose/spec/privacy-vault-render-verified-20261018.md`。

**同日增量（我修好了功能，却让 UI 继续声称它不可用）**：§11.6 上一段修好顺序后，
便利保险库能在启动阶段提供密钥、转换真能写入；但更早给面板加的开关没跟着改
（`conversion_supported = bool(SORA_DB_KEY)`）——它问的是"这次暂存能否在下次启动跑成"，
却只认环境变量，于是**恰恰是本轮修复让它能用的那批便利保险库安装会被藏起按钮**：
**功能可用、界面说不可用**（§6.171/§6.173/§6.177 那类"说的与做的不符"的反方向）。
**修法**：`conversion_supported = bool(SORA_DB_KEY) or vault_mode == "convenience"`
（隐私库 sealed，仍不行）。**文案按配置分岔**：上一轮"保险库模式（隐私与便捷）都做不到"
**现在是假的**；只讲隐私则会**把没有保险库的安装归咎于不存在的隐私库**——
故隐私库说明**解锁不改变结局**，无密钥来源则指出设 `SORA_DB_KEY` 或改用免密保险库；
两句都点明便利保险库没有此问题。**4 项测试，变异 2/2 杀死**：
改回 env-only 被 convenience 测试杀死（**正是我引入的回归**），
写死 True 被 privacy 与双向测试同时杀死。
**e2e 现走"能工作"分支**（旅程本就点"便捷模式"）：`conversion staged from the vault panel`
+ 11 步——**真实便利保险库 → 按钮出现 → 暂存成功**，写入由启动矩阵证明；
**代价是该 e2e 不再覆盖"不支持"分支**（只剩单测）。
**未做**：**隐私模式仍永远不落**（只让告知正确，修法未设计未实现）；
隐私分支文案**无真实浏览器验证**；**隐私模式下面板提示仍未验证**；
`conversion_supported` **只看 mode**，跨用户/换机 DPAPI 解不开时会偏乐观（未测量）；
两个 VaultService 实例与 `startup_unlock()` 提前未动；`frozen-staleness` 为既有状态。见
`docs/compose/spec/conversion-supported-after-order-fix-20261018.md`。

**同日增量（启动矩阵固化 + 量掉两个"只靠推断"的隐私场景）**：上一段留了
"**隐私库+加密库/隐私库+标记未实测**、**矩阵脚本已删未固化**"，本轮一起处理。
固化为 `core/scripts/verify_vault_boot_matrix.py`，**七例全绿**：
`no vault/plaintext`、`convenience/plaintext`、**`convenience/转换 staged → ENCRYPTED`**、
**`convenience/已加密 → ready`**、`privacy/plaintext`、
**`privacy/已加密 → ready=False 且 refused_legibly=True`**、
**`privacy/转换 staged → PLAINTEXT ready=True 且 marker_left=True`**。
**两个原靠推断的隐私结论实测一致但现有读数**：隐私+已加密**拒绝启动且理由可读**
（sealed 库启动期无钥匙，已知限制）；隐私+转换标记**延后但标记保留、启动照常成功**
——**延后不挡住自己的启动**，安装仍可用。
**脚本纪律**：每场景**必须声明期望**（没声明判 FAIL——仓库有过"场景无必需短语、
通过数月却什么也没证明"的先例）；**守护线程+deadline 读输出**（避免挂死），
被拒场景额外断言理由可读。**变异 2/2 杀死**：恢复原顺序 → 转换变 PLAINTEXT 且 marker 残留、
已加密 ready=False；**不再扣留钥匙 → convenience/明文 ready=False，正是 §6.23 的砖**。
新增记账测试 3 项（不启动 Core）：期望值白名单（防 `ENCRYPTED` 笔误）、
**隐私三例必须在表且结论写对**（最易被"整理表格"删掉）、
**负对照只允许一例期望拒绝**。**变异 3/3 杀死**。
**未做**：**隐私+已加密仍起不来**（只量准并固定，**未修**，修法未设计）；
**隐私+转换标记仍永不落**（§6.173 的面板提示在隐私模式下实际会显示，
**但未验证**）；脚本**已于 2026-10-27 进入常规门禁**（P-296：`perf_all` 成员 `refusals-reach-the-operator`，`long_running=False` 故进 `--quick`，57.5s；负对照把 `CORE_TAIL_LINES` 改成 1 后精确点名 `port-already-in-use` 缺哪一句）；
两个 VaultService 实例状态不一致未测；`startup_unlock()` 提前后是否依赖 engine 未审查。见
`docs/compose/spec/vault-boot-matrix-verifier-20261018.md`。

**同日增量（顺序修好了：加密库能开了，转换也真的落得下来）——并推翻上一轮判断**：
§11.6 上一段结论"修它需要产品决策"**是错的**。顾虑是"保险库提前会让明文库撞
`PlaintextDatabaseWithKeyError`（§6.23 实测开不了机）"，但**有一条规则完全不碰该守卫**：
**只有当磁盘文件确实加密时才暴露保险库派生的密钥**——它不改守卫语义，
只让守卫在保险库场景下**永远看不到无用的钥匙**，且顺着 resolver 已有契约
（"no VMK → None"）把"没钥匙可给"扩展成"**这里没有可用的钥匙**"。
**修法**（集中在 `open_store`）：保险库存在则先构造+`startup_unlock()` →
`apply_pending_conversion`（真拿得到钥匙）→ **唯一一处**：非加密则
`set_db_key_resolver(None)` → `create_engine`；`run_forever` 那段不动。
**五例真实启动矩阵全绿**：无库+明文、便利库+明文（**未被拒绝**）、
**便利库+标记 → 转换落下（ENCRYPTED，只靠保险库）**、
**便利库+已加密+无标记 → 能开了**（原 `exit=1`）、隐私库(sealed)+明文。
**变异 2/2 杀死，而幸存者教了一课**：MUT2 第一次 SURVIVED——
我先猜"便利库在明文库上没钥匙"，**实测推翻**（`_db_key()` 就是 `<set>`）；
真因是我写了**两个撤回点**、MUT2 只关掉前一个，故它测的是"前一个是否多余"
（**答案是多余**）；**删掉前一个、单点化权威**后两者皆死，MUT2 的失败正是
`ready=False refused=True`——**§6.23 的砖是真风险，此规则正是挡它的东西**；
教训固定成测试 `test_the_exposure_rule_has_exactly_one_authority`（撤回点只许一处且早于 engine）。
**上一轮那条限制记录已作废**：`test_conversion_boot_ordering.py` 里"转换早于保险库"
那条断言**被反转**（其 docstring 原就写着"若翻转需先重新测量"，我照做了）。
**未做**：**隐私保险库+加密库仍未修也没测**；**隐私库+转换标记未单独跑**
（按机制推断仍 defer，故"隐私库转换需先解锁"**可能仍成立**）；
两个 VaultService 实例**重复构造**（未测状态不一致）；`startup_unlock()` 跑得更早
（未审查是否依赖 engine）；**五例矩阵脚本已删、未固化**。见
`docs/compose/spec/vault-before-engine-ordering-20261018.md`。

**同日增量（便利保险库救不了加密库——而我的提示说它能救）**：为回答"顺序能否绕开"，
实测**加密库 + 便利保险库**（便利库免密，故"没人解锁"不是理由）：
真实三次启动 → **`ready=False exit=1`，BASELINE_CONFIRMED**。
**比"转换不落"更严重**：**任何已加密的库在便利保险库下也起不来**——
机器持着钥匙（DPAPI 可解），却因**保险库构造在 `create_engine` 之后**而拿不到；
**不是"转换不生效"，是"转换之后就打不开"**。
**而上一轮的提示**（"a convenience vault unlocks automatically"）**读起来就是
"解锁就行"**，实测证明**它救不了**（自动解锁是真的，但保险库构造太晚）——
**这是 §6.171/§6.173 修过的同一类缺陷（给错建议），又犯了一次**。
**修法**：`db.py` 异常文档 + `app.py` 日志都改为**点名"已知顺序限制、不是文件坏了"**、
**"两种保险库模式都一样"**、**保留 "Nothing was modified"**；
docstring **记下便利库的实测**（否则该措辞以后像过度声明、易被"改回"成错误版本）。
**2 项测试 + 变异 2/2 杀死**（误导短语须消失、须含 "known ordering limitation" 与
"either vault mode"、须保留安慰句）。**边界：只改了话，没改行为**——
加密库+便利库**依然起不来**。**下一步已想清未实施**：保险库构造前移 +
**"只在文件确实加密时才暴露密钥"**（明文不变/加密可开/转换可用/失败不砖）；
难点是 `create_engine` 目前以"有无钥匙"决定明密，改看文件头会迫使
`PlaintextDatabaseWithKeyError` 语义重新划界——**产品决策**。见
`docs/compose/spec/convenience-vault-cannot-rescue-encrypted-db-20261018.md`。

**同日增量（修好一个，另外两个还在把句子埋在调用栈下面）**：上一段的"未做"写着
**"只量了这一个失败路径的尾巴"**。本轮把 `open_store` 里另外两个拒绝处理器都量了：
**两个都有，一个更糟**——`PlaintextDatabaseWithKeyError` 栈行 **10/12**；
**`SchemaTooNewError` 栈行 9/12，且处理器那句
`refusing to open a database from a later schema … Nothing was written.`
完全在窗口之外**——**"你的数据完好无损"没到达用户**，
而那是"构建拒绝打开你的数据库"时用户最需要知道的一句。
（上一轮只修了 `EncryptedDatabaseWithoutKeyError`，**把这两个当成"应该也一样"**——
**"未做"清单存在的意义就是挡住这种假设。**）
**修法**：两个都改成 `logger.error(...)` 后 **`raise SystemExit(1) from None`**；
改后实测**都变成总行数 1、栈行 0/1**，两句关键话都在窗口内。
新增 7 项（`test_startup_refusals_reach_the_operator.py`，参数化覆盖三者）：
必须写日志且含关键句、**必须 `raise SystemExit(1)`**（**不是**任意 `raise`——
上一轮那条断言接受任意 `raise`，**分不清修好的与坏掉的形状**），
外加**漂移负对照** `test_the_three_refusals_are_treated_the_same_way`
（"只修一个、其余留着"正是本轮开头的情形）。
**变异 2/2 杀死**：把 SchemaTooNew 改回裸 `raise` → **被逐处理器测试与漂移负对照
同时杀死**；删掉 "Nothing was written" → 被句子测试杀死。
**未做**：**只量了 `open_store` 里的三个**（`build_context`/`run_forever` 之后
还有别的失败路径，尾巴没量过）；**没量日志级别的影响**；
**静态测试不重复验证尾巴**；结构问题仍未修。见
`docs/compose/spec/all-startup-refusals-reach-the-operator-20261018.md`。

**补记（同日）：把一次性测量变成可重复脚本 + 修掉我自己检查里的一处真空通过。**
上一轮"未做"写着**"静态测试不重复验证尾巴（真证据是那两次真实启动测量，脚本已删）"**
——**那份证据已经不存在了**。固化为
`core/scripts/verify_refusals_reach_the_operator.py`：**从 Rust 源码读
`CORE_TAIL_LINES`**（不写死），覆盖**四个**场景（含上一轮没量过的**端口被占用**），
每个**必须命中指定解释短语**、**窗口内栈占比 ≤ 一半**、**退出码非 0**。
**脚本自己踩坑**：第一版阻塞 `readline()` 在"进程活着但不再打印"时**永远阻塞**，
deadline 轮不到检查、**脚本挂死而非报告超时**——改守护线程读 + 主循环轮询
（**"探针自己不能有'永不返回'这个失败方式"**，性能约定里早写着）。
**并验证脚本有牙**：把 `SchemaTooNewError` 改回裸 `raise` → `rc=1` 且点名
**`stack frames (9/12)`** 与 **`missing: ['Nothing was written']`**，
**与上一轮手工测量完全一致**。**顺带修掉端口场景的真空通过**：
它原先没有必需短语、对"有没有解释"毫无证据；实测**确实解释了**
（uvicorn `[Errno 10048] error while attempting to bind`，exit=3），
故把该措辞加进必需短语（注释写明这是 uvicorn 的措辞）。
**未做**：只覆盖启动期四场景；**日志级别的影响没量**。（**旧记录「脚本不入常规门禁」已于 2026-10-27 作废**：P-296 把它注册为 `perf_all` 成员 `refusals-reach-the-operator`，`--quick` 也跑；这正是那句「没人跑就等于没人验」的解法。）

**再补记（同日）：把脚本的"记账"提成单测进门禁。** 上一段缺口是"脚本按需运行、
不在门禁里"，但直接进 `perf_all.py` 不合适：**组件表在并发写入者地盘**
（`src/sora/performance.py`），且脚本**真启动 Core 七八次**会拖慢常规门禁。
**故分两半**：贵的（真进程量尾巴）留在按需脚本；**便宜的纯记账提成单测进套件** ——
`tests/test_refusal_verifier_bookkeeping.py`（5 项、**不启动 Core**）：
每场景**必须声明据以判定的短语**（**正是上一轮真空通过的形状**）、
`REQUIRED` 不许有孤儿、短语非空、`window()` 取尾巴、`stack_share()` **双向**可辨。
**变异 3/3 杀死**，**MUT1 复现我上一轮的错误**（删端口场景短语）。
**脚本自身也改了**：场景标签原先**由函数返回**（跑完才知道），
使"每场景都有短语"**跑前无法检查**——**正是漏洞来源**；
改为**标签静态声明在 `SCENARIOS` 里**。
**仍未做**：**脚本贵的那一半仍不在门禁里**（没人跑就不会重新验证真实尾巴）。

**同日增量（壳到底看得到什么：量 `CORE_TAIL_LINES`）**：上一段的"未做"里有
**"没有 UI 面——`core_status.error` 是否含这句未验证"**。本轮量掉并修了一处：
**壳从不看日志**，Rust 监督器**只报最后 `CORE_TAIL_LINES`（=12）行**。
实测（真实启动、27 行、取末 12）：**修前 `stack-ish 6/12`**、
我写的 `refusing to start` 那行**在窗口之外**，
但**最后一行仍含完整解释**（"no page key is available"、"Nothing was modified"
都在）——**故壳确实拿到了理由，只是被 6 行调用栈埋住**。
**修法**：该条件**改成干净退出**（`logger.error` 后
`raise SystemExit(1) from None`，不打 traceback）——**理由是这个条件完全已知、
那句话就是全部信息**，traceback 只加噪声（孪生兄弟保留 traceback 是指向 codec 内部、
需要诊断）；改后 **`stack-ish 0/12`、四个关键短语全 YES、exit 仍 1**。
**并把依赖固定成测试**：新增用例读 `core_process.rs` 的 `CORE_TAIL_LINES`
断言 4..40 并写明"太小装不下句子、太大又会把栈装回来"；
原静态断言从"必须有 `raise`"改为"必须 `raise SystemExit(1)`"。
**未做**：结构问题仍未修；便利保险库+已加密库启动仍未直接实测；
**只量了这一个失败路径的尾巴**——其他启动失败（如 `SchemaTooNewError`）
**没有同样量过**，可能同样有"解释被调用栈埋住"的问题。

**同日增量（加密库+无钥匙：具名失败，以及"两个方向各坏一类"的双向证据）**：
为回答"只把转换那步挪到保险库之后够吗"，实测**转换之后的启动**——真实三次：
boot1 `PLAINTEXT` → boot2（staged+key）`ENCRYPTED` → **boot3（无 key）
`ready=False exit=1`，`file is not a database`** → **转换后的下一次无钥匙启动起不来**
（因为 `create_engine` 在保险库构造之前）。**两个方向各弄坏一类安装**：
只挪转换 → 下次启动打不开；把保险库整体前移 → **已有明文库+便利保险库撞
`PlaintextDatabaseWithKeyError`**（§6.23 实测是开不了机）——
**取舍必须产品决定，这条现有双向证据**。**本轮改报告不改行为**：
新增 `EncryptedDatabaseWithoutKeyError`，在**构建 engine 之前**抛出，
点名文件、点名原因、并明确 **"Nothing was modified"**；**仍是拒绝不是回退**
（当明文打开要么照样失败，要么**看起来像空库**、诱导覆盖式恢复）。
**5 项测试固定三个相邻状态**（守卫放错比原 traceback 更糟）：
加密+无钥匙→具名异常、**已存在明文库+无钥匙→正常打开**、加密+有钥匙→可读、
空文件→**当明文采纳**、新建明文→正常。**变异 3/3 杀死**，其中 MUT3 第一次幸存是
**真缺口**——没有测试构造"启动前就存在的明文库"（新建库 check 时不存在、
空文件 size=0 都绕过去），补测试后杀死；MUT1 第一次 `<error>` 是我留下孤立 `raise`
（模块无法解析 = collection error 不是行为杀），改 `if False:` 并 `ast.parse` 后才真杀。
**未做**：**结构没修**（仍拒绝启动，能否启动仍取决于产品决策）；
**便利保险库+已加密库的启动没直接实测**；**没有 UI 面**
（`core_status.error` 是否含这句**未验证**）。见
`docs/compose/spec/encrypted-db-without-key-diagnostic-20261018.md`。

**补记（同日）：把"最后一节能读"变成"用户看得到"**。上一段的事实是新异常**不在
`app.py` 已有的 except 里**、直接冒到 traceback——**"最后一行能读"不等于"用户看得到"**；
其孪生兄弟 `PlaintextDatabaseWithKeyError` 早有**先 `logger.error` 再 `raise`** 的待遇。
本轮补上同样的 `except EncryptedDatabaseWithoutKeyError`，**真实启动验证**：
`exit=1` + 日志含 `refusing to start: …Nothing was modified.` + 异常仍具名
→ **KEYLESS_BOOT_EXPLAINS_ITSELF**；并加静态测试固定（含 `logger.error(`、`raise`、
"Nothing was modified"——**删掉该 except 测试会红**）。
另**改了**一个已有测试的失败点：`test_sealed_vault_blocks_new_engine_on_encrypted_file`
原期望失败落在 `apply_migrations`（`raises(Exception)`），加守卫后**提前到
`create_engine` 且具名**——**意图不变、机制前移且更好**，故改成具名异常
（**不是放宽成 Exception 让它变绿**）。

**同日增量（便利模式同样不落；该功能实际只在显式 `SORA_DB_KEY` 时可用）**：
上一片把"便利模式没验证"记成边界，本轮实测**它同样不落**——
真实双启动（convenience 保险库 → IPC 暂存 → 连开两次）仍是 `PLAINTEXT`、
`pending=True`、`last` 为 `no database key available at startup`。
而面板当时报 `state='unlocked'`——**保险库是解锁的**。
**故两种模式都不落，该转换功能实际只在显式设置 `SORA_DB_KEY` 时可用**（配置逃生舱）。
**由此修掉上一轮我自己写的一句错建议**：deferred 时写"请先解锁保险库"——
**对便利模式是错的**（它本来就解锁着）。**修法**：`vault.status` 新增
`conversion_supported`（取值**是否设置 `SORA_DB_KEY`**，只有它在启动阶段可用），
面板 true → 显示按钮；false → **不显示按钮**、显示 `vault-convert-unsupported`
说明并点明**"转换在保险库初始化之前执行，隐私与便捷都做不到"**，不再给错建议。
**测试**：`conversion_supported` **双向断言**（写死任一边都会让单边测试骗用户）、
按钮条件含该标志、**负对照**断言错建议文案已消失且含"已知限制"；
**e2e 改为断言真实行为**——e2e 不设 `SORA_DB_KEY`，正确行为是**没有按钮、有限制说明**，
故 7c 由"点击按钮"改为"限制被说明"。
**仍未做**：**限制本身没修**（真正的解法是产品决策，未立项）——
**本轮修掉的是"UI 会撒谎"，功能对普通安装依然不可用**；
`conversion_supported` 只看环境变量；真断电未测、跨机恢复需第二台机器。见
`docs/compose/spec/privacy-vault-conversion-limitation-20261018.md` §8-§11。

**同日增量（隐私保险库的转换在启动阶段永远做不到——这是设计限制，不是 bug）**：
前几轮验证都用了 `SORA_DB_KEY` 或直接传 key，**没验过"钥匙来自隐私保险库"**。
本轮真实双启动实测：建隐私保险库 → 解锁 → IPC 暂存 → **连开两次仍是
`PLAINTEXT`、标记仍在、`conversion_pending` 永真** → **PRIVACY_CONVERSION_NEVER_LANDS**，
而面板一直承诺"将在下次启动时…"。**根因**：`app.py` 的
`apply_pending_conversion(paths, _db_key())` 在 `VaultService(...)/startup_unlock()`
**之前**运行，而 `_db_key()` 只能通过 VaultService 注册的 resolver 拿到保险库密钥；
隐私保险库按设计**启动时 sealed**，永远不会在那一步前解锁 → 每次启动都 defer。
**不能顺手改顺序**：转换后的库在 `create_engine` 时也要同一把钥匙，
"先解锁再建 engine"与"隐私库启动时 sealed"的承诺冲突，且 §6.23 实测轻率重排
**会把已有安装弄成开不了机**——**这是产品语义决策**。
**本轮让承诺变成实话**：deferral **记进 outcome**（以前不记，`last_conversion` 为 null）、
`error` 点名 `at startup`、记录新增 `deferred`（**deferred ≠ failed**）、
面板据 `deferred` 显示"上次启动时无法完成…请先解锁保险库"而非重复"下次启动"。
**4 项测试 + 变异 3/3 杀死**；新增 `test_conversion_boot_ordering.py` **把根因固定进测试**
（conversion 必须早于 VaultService 与 create_engine）——**将来若有人重排让它可行，
测试会要求重新测量**。**未做**：**限制本身没修**（真正的解法是产品决策、未立项）；
**便利模式没实测**（按同一推理它也应 defer）；**没测解锁后在会话内转换**；
双启动探针未固化为 e2e。见
`docs/compose/spec/privacy-vault-conversion-limitation-20261018.md`。

**同日增量（回滚归档漏掉了还在 WAL 里的行）**：`adopt_converted_database` 换主文件前
把活库拷到 `conversion-rollback/`，docstring 说这让"错误推广可恢复"——
**安全承诺，此前只断言过"文件存在"**。第一次验证**成立**（500 行回退后全在），
**但那次先 checkpoint 过、WAL 是空的**，前提遮住了风险。第二次构造
**100 行已提交但仍在 `-wal`** 的库：`rows IN THE ARCHIVE = 200 (live had 300)`
→ **ARCHIVE_INCOMPLETE**——归档只拷主文件，**回退会把转换前存在的数据悄悄丢掉**；
**带洞的安全网比没有网更糟，因为它被信任**。**修法：归档前
`PRAGMA wal_checkpoint(TRUNCATE)`** 把 WAL 折进主文件（此时安全：调用方已声明无 engine，
与替换同一依赖）；**无法 checkpoint → 拒绝归档**，不写会骗人的回退点。
修后 `ARCHIVE_COMPLETE` 且完整回退流程仍 OK。新增 2 项（共 13 项）：
**归档含 WAL 中的行**（用不关闭的句柄——关闭会 checkpoint，首次写该测试即踩坑）、
**真执行回退并读回全部行**（非只断言文件存在）；**变异 1/1 杀死**。
**顺带发现（未修）**：**被拒的推广也会留下归档**（完整快照，不再误导但是无用副本）。
**未做**：归档目录**只保留最近一份**（覆盖同名，简化但没写明）；
**"checkpoint 失败"分支无测试**；**真断电仍未测**；**无跨机恢复**。见
`docs/compose/spec/rollback-archive-completeness-20261018.md`。

**同日增量（断电窗口：转换成功了，却告诉用户"失败"）**：连续几轮"未做"里的
**"断电序列无覆盖"**本轮量掉，**并量出真 bug**。时序 `convert→adopt(换主文件)→
unlink(marker)`；**W1（换后删前）**重建后下一次启动报
`converted: false "source is not a plaintext SQLite database"`——
**而库是密文、97 张表可读**：**假失败**，用户会去重试一个**已成功**的转换
（**反向的半真话**，与之前"误以为安全"同源）。**修法**：正常路径前加
"库已加密则视为请求已满足"。**第一版写宽了**——只判"非明文"就当已加密，
round 67 那条**故意写坏库头**的测试立刻红：**损坏的头也不是明文**，
守卫把**谁都打不开的库**报成"完成"——**假失败与假成功是同一枚硬币**，
故收窄为**"非明文 且 用钥匙真能读出 `sqlite_master`"**并补负对照。
**W2（写候选后换前）**重跑成功（靠 §6.162 的 `sweep_converted_leftovers` 清残留，
否则 convert 每次都以 "refusing to export into an existing file" 失败——
**瞬时崩溃变永久故障**），**以前没测过，现已固定**。
**变异 3/3 全杀**，其中"削弱成只看文件头"**被负对照 + round 67 旧测试同时杀死**
（说明收窄守卫一放宽就推翻旧结论）。新增 3 项（共 15 项）。
**未做**：**"重建窗口"不是"真断电"**（没在转换中真杀进程）；
**第三态没测**（候选写一半被杀、删不掉的半文件会让重试继续失败）；
**没测 adopt 中途失败与崩溃窗口的组合**；`already_encrypted` 在 UI 上未区分。
见 `docs/compose/spec/conversion-crash-windows-20261018.md`。

**同日增量（转换失败要让用户看见）**：上一片边界第一条——**失败后按钮悄悄回来、
没有"上次转换失败"的提示**，而启动日志会滚走，用户的经历就是"点了、重启了、
什么都没发生"。**做法**：`apply_pending_conversion` 无论成败都把
`{at, converted, error}` 写进 `last-conversion-outcome.json`（**best-effort：
记录失败不得把转换失败升级成启动失败**）；`last_conversion_outcome` 读它，
**缺失/损坏 → None 绝不抛**（状态路径不许炸）；`VAULT_STATUS` 带 `last_conversion`；
面板在按钮**之前**渲染 `role="alert"` 的失败说明，成功时不显示。
实现为 `computed` 而非方法——**模板里的方法引用永远为真，TS2774 当场抓的**。
**3 项测试，变异 3/3 全杀**，其中 MUT3 第一次是**坏变异**（删 except 分支留下
没有 except/finally 的 try，**模块无法解析**——pytest 的 collection error
**不是行为学杀死**）；`ast.parse` 证明可导入后改成 re-raise 才得到真杀。
**正对照必须有**：只会说失败的记录会把成功显示成坏（成功也被记录并断言）。
**未做**：**错误文本没翻译**（Core 原始 error，无密钥但措辞没产品化）；
**无 e2e 失败路径**（真实 Core 上难安全构造失败）；**无 Tauri 人工点击**；
**断电序列仍无覆盖**；回滚归档无上限/轮转。见
`docs/compose/spec/conversion-failure-visible-20261018.md`。

**同日增量（"已暂存"要来自 Core，而不是组件的记忆）**：上一片的边界——
**暂存状态是组件内存 ref，面板刷新就回到按钮**，Core 幂等兜底不出错但 **UI 在说谎**。
**做法：让双方读同一份事实**——Core 新增 `conversion_pending`（读启动路径消费的
**同一个标记文件**，故 UI 与启动路径**不可能分歧**）并放进 `VAULT_STATUS` payload
（`ctx.paths` 为 None 时省略——不猜）；shell 删掉本地 ref、暂存后主动 `refresh()`。
**e2e 抓了单测抓不到的真 bug**：单测 4/4 绿、构建绿，e2e 却红——
**`refresh()` 有 `busy` 守卫，而暂存处理函数 `busy=true` 之后才 await refresh()，
refresh 被自己的调用者静默短路，状态从未刷新**；修法是**先清 busy 再 refresh**。
**为什么单测抓不到**：单测验"Core 会报告什么"，bug 在"shell 什么时机去问"——
**跨进程时序只有真浏览器 e2e 能看到**。诊断中探针又错两次（猜属性名 AttributeError；
复现上下文缺 runs/conversations 得到 `core_unavailable` 假问题）——**先证伪探针再继续**。
测试期间又修一处前置（无 `vault_service` 时读到的是 `unavailable` 错误而非状态）。
4 项测试（含新增 staged 状态断言）；**变异 2/2 全杀**。
**未做**：**转换失败没有提示**（标记在异常时也被消费，按钮会回来但没有失败提示）；
**`window.confirm` 依旧朴素**；**没有 Tauri 人工点击**；**断电序列仍无覆盖**。
见 `docs/compose/spec/staged-state-persists-across-refresh-20261018.md`。

**同日增量（转换入口的 UI 面：按钮、警告、以及那句话）**：上一片补了命令但
**"UI 面还没有"**。本轮补进 `VaultPanel.vue`：**按钮只在 `db_encrypted === false`
时出现**（已加密根本不提供，未知也不出现）；**文案直说"下次启动时加密数据库"**；
**点击先弹确认**，确认框三句话——会发生什么 / **它挡不住什么**（便捷模式钥匙来自
本机账户，**不等同于密码保护**）/ 确认继续，拒绝就什么都不发；暂存后变状态行防重复。
**那句话是重点**：只说"加密"不说"挡不住本机上的其他程序"，
就是把 §6.157 起在消除的半真话又造一次。**e2e 11 步（原 10）两个分支都测**
（明文→点击→接受→断言暂存状态行；已加密→**断言按钮不存在**）；
**截图人工审过**。shell 无组件测试设施，故**静态测试固定文案**（e2e 只断言 testid，
**那句话删掉 e2e 依然绿**）3 项，含**顺序断言**（先弹确认再发命令）。
**变异第一轮 1/3 幸存——断言作用域错了**：MUT3（删确认框里"下次启动"）幸存，
因为我查的是**整个文件**而**按钮文案和状态行里也有这四个字**；
**缩到确认框文案里**后 **3/3 全杀**——**幸存者先诊断是哪一种，这次是断言测错了东西**。
**未做**：**`window.confirm` 最朴素**（三句话挤一个原生弹窗，视觉没产品化）；
**暂存状态没持久化到 UI**（内存 ref，面板刷新回到按钮，Core 端幂等兜底）；
**`db_encrypted === null` 无任何解释**；**暂存后的转换结果没有反馈**；
**没有 Tauri 桌面壳里的人工点击**；**断电序列仍无覆盖**。
见 `docs/compose/spec/conversion-entrance-ui-20261018.md`。

**同日增量（`vault.stage_conversion`：用户终于点得到了）**：前三片每轮"未做"里都有
**"没有 IPC/UI 入口——用户还点不到"**。本轮补上入口，**沿仓库既有模式**：
新增 `CommandType.VAULT_STAGE_CONVERSION`（docstring 写明**为什么没有 convert now**）、
`app.py` 在**既有** `backup_fns` 表加注入点（**不另开通路**）、
handler 注册进 `HANDLERS`（**不是** if 分支，dispatch 门会拦）、重新生成协议。
**两条 shell 依赖的行为**：**未确认 → `confirmation_required` 专门错误码**
（shell 必须分清"需要决定"和"失败"，否则用户学不到"convenience 钥匙来自本机账户、
转换后的文件不需要用户知道的密码就能打开"）；**拒绝时不写标记**。
**端到端实测（真 Core+真 WS）**：未确认→专门错误码+无标记；确认→
`vault.conversion {staged, restart_required}`；**带钥匙启动→`db=ENCRYPTED`+标记消费**
（**IPC 暂存的标记正是启动路径消费的，闭环**）；对已加密库再暂存→幂等拒绝。
**测试两次踩坑**：①手写 stub **没有 token**、认证挂——**stub 掩盖接线 bug**，
改用真 `CoreContext`；②fixture 没建库，**想测确认路径实际走的是缺库路径**——真建库。
3 项测试；**变异 2/2 全杀**。**未做**：**UI 面还没有**（命令可达但壳里没按钮、
那句话没写给用户看，`VaultPanel.vue` 入口是下一步）；**没真机点过按钮**；
**幂等拒绝的呈现没有产品化**；命令没有"engine 存在时拒绝"测试——**因为根本没有那个路径**（命令只暂存）。
见 `docs/compose/spec/vault-stage-conversion-ipc-20261018.md`。

**同日增量（转换后的库真的能跑一轮对话）**：上一片最后一条是"**真机核对只到
'文件头变密文 + READY'**——没有在转换后的库里跑完整对话"。本轮补掉。
**第一次尝试又是我自己写错的**：手搓 WS 客户端一直超时，原因是**猜协议**——
①漏了 `SORA_PACING=off`（Core 有回话节奏控制）；②拿猜的 `auth.ok` 比对，
而 Core **先推 `hello.ack`**，我把推送当成了认证结果。
**改成复用 `privacy_restore_drill.py` 已验证的契约**（`--port 0`、从 `SORA_CORE_READY`
解析 port/token、`SORA_PACING=off`、**用 `reply_to` 关联**、`core.snapshot` 读回）后：
`[1] PLAINTEXT` → `[2] ENCRYPTED 标记消费` → `[3] 转换后的库上跑一轮：
send_ok/conversation.ack/messages=2/**marker_read_back=True**` →
`[4] 同一加密文件**重启**后再跑一遍，结果相同、仍是 ENCRYPTED` → **`CONVERTED_DB_SERVES_OK`**。
**关键点**：`marker_read_back` 证明**真的写入并可读回来**（不是只看 ack）；
**第二次打开**才是密码学不匹配或陈旧 WAL 会暴露的地方；两轮 `messages: 2`
说明 schema 完整、WAL/FTS 仍可用。固化成 `core/scripts/verify_converted_db_serves.py`。
**未做**：**仍无 IPC/UI 入口**（转换路径与产物都验证过，但**用户还点不到**）；
**convenience 语义边界没产品化**；回滚归档无上限/轮转；**"转换中途断电"序列仍无覆盖**；
**真实对话只覆盖"一问一答 + 读回"**——没跑多轮长对话、没验证记忆检索/FTS 命中、
没验证大表在加密下的性能。见 `docs/compose/spec/staged-conversion-wiring-20261018.md` §10。

**同日增量（真的启动了一次 Core——第一次读数骗了我）**：上一片写着"**没有在真实开机流程
里跑过**"，本轮做掉，**第一次读数看起来像接线坏了**（标记未消费、库仍明文、Core 拒绝启动）。
**但那是我的探针错了**：`paths.backups` 是 `data` 的**同级**目录（`<root>/backups`），
我把标记写进了 `<data>/backups`——**写错地方产品当然看不见**
（**单测一直是对的**，它们用 `paths.backups`，**只有手工探针猜了路径**）。
改成解析路径后**真实三次启动全绿**：boot1 `PLAINTEXT` → boot2 **`ready=True` 且
`db=CIPHERTEXT`、标记消费、日志 `applied pending conversion`** → boot3 不再转换 →
**`BOOT_CONVERSION_OK`**。**关键点：boot2 既转换成功又照常 READY**，
说明转换确实在 `create_engine` **之前**发生（不是"转完 engine 起不来"，
那正是上一片记录的故障形态）。**固化成可重复脚本**
`core/scripts/verify_staged_conversion_boot.py`，并补测试
**固定标记位置**（断言 `marker.parent == paths.backups` 且 `paths.data` 不在其祖先里），
**把踩过的坑变成会红的规矩**。
**未做**：**仍无 IPC/UI 入口**（真实启动路径已验证，但**用户还点不到**）；
**convenience 语义边界没产品化**；回滚归档无上限/轮转；
**"转换中途断电"序列仍无覆盖**；**真机核对只到"文件头变密文 + READY"**，
没在转换后的库里跑一整轮对话确认所有表可用。
见 `docs/compose/spec/staged-conversion-wiring-20261018.md` §8。

**同日增量（把转换接进启动：先记请求，下次开机在 engine 打开之前做）**：
上一片证明**进程内不可能正确**（空闲 engine 会让推广"成功"并把 engine 弄砖），
**所以正确接线只有一种形状**——现在记请求、**下次启动在 `create_engine` 之前**做掉，
即 `apply_pending_restore` 已在用的形状。`backup.py` 新增
`stage_conversion`/`apply_pending_conversion`；`app.py` **紧跟 `apply_pending_restore`
之后、`create_engine` 之前**调用且**整体包 try——暂存作业绝不能让开机失败**。
**一条"不许假装"**：convenience 钥匙来自 **DPAPI 本机账户**，转换后的库**不需要用户
知道的密码就能打开**（挡的是随手拷走文件的读取，不是有决心的本机攻击者），
故 `stage_conversion` **默认要求显式确认**——**说"已加密"而不说这层限制正是要消除的半真话**；
另三条拒绝（无库/已加密不暂存、**无钥匙时保留标记 `deferred`——deferred 不是取消**）。
**实测 `STAGE_APPLY_OK`**：确认后写标记、无钥匙时**标记保留库不变**、有钥匙时转换成功
**`tables via key: 97`**、**第二次启动返回 None 不再开火**。
**测试抓出真 bug**：原实现把 `JSONDecodeError` 吞成 `request={}` 后继续往下走，
**一份 `{not json` 仍触发破坏性替换**——修为"损坏=没有请求（删标记、什么都不做）"，
并补"合法但缺确认"也拒绝。**变异验证先诊断幸存者**：第一轮 2 个幸存**都是我写坏的变异**
（追加在 `return` 之后、永不可达 = **no-op**）；改成真变异后两项被杀；
**MUT-B 诊断出该分支的可观察价值是错误信息而非行为**，故**补断言诊断**（换文案即被杀），
并新增用例要求"读不出来"与"没授权"**用不同诊断**。新增 8 项测试。
**未做**：**没有 IPC/UI 入口**（能力可达但**用户还点不到**，`vault.stage_conversion` 是下一步）；
**没在真实开机流程跑过**（调用点只过 lint 与分层检查，**没真重启 Core 看日志**）；
**convenience 语义边界没产品化**（没写给用户看）；回滚归档无上限/轮转；
**没测"转换中途断电"**（会留下已转换库+未消费标记，下次启动两个守卫都拒绝，**该序列无覆盖**）。
见 `docs/compose/spec/staged-conversion-wiring-20261018.md`。

**同日增量（空闲 engine 会让推广"成功"并把 engine 弄坏）**：上一片量的是
"**有连接被检出**"、依赖 Windows 文件锁让替换失败。但生产里真正会遇到的是
**Core 里有一个活着的 engine**——**"有 engine"与"有连接被检出"不是一回事，结果相反**：
**(a) 有连接被检出** → `PermissionError` 拒绝、活库不变、连接仍可读（安全）；
**(b) engine 空闲** → **`adopted=True`**，随后 engine **`file is not a database`**——
**"成功但把 engine 弄砖了"，比拒绝更糟**，而**文件锁在这一格完全不生效**。
根因：`create_engine` 在**创建时**决定明文/加密、**不会重看文件头**。
**修法**：把"没有 engine"变成调用方**必须显式声明**的参数，不传即拒绝
（库无法可靠探测，故让调用方陈述），**自然接线因此变成 `apply_pending_restore`
的形状：现在暂存、下次启动在 engine 打开前推广**——**"IPC 里点一下就转换"
在进程内不可能正确，不是没做，是不能那样做**。
新增 2 项（共 11 项）：不声明→拒绝且活库逐字节不变、候选保留；
守卫必须**早于**归档与删除；**变异删掉守卫 → 两项测试同时杀死**。
**未做**：**仍没接启动流程/无 IPC 入口**（已证明进程内不可能正确）；
**本函数不主动检测活跃 engine**；rollback 无上限/轮转；
**`leftover_sidecars` 分支无测试**；仍无跨机恢复与 GiB 级库测试。
见 `docs/compose/spec/converted-database-adoption-20261018.md` §5.2。

**同日增量（"不静默会怎样"实测：好消息 + 我自己的排序 bug）**：上一片把
"**没有在活跃 writer 存在时测过**"写进"未做"，本轮量掉。
**好消息**：持有打开句柄时 `Path.replace` 抛 `PermissionError`，推广**被拒绝**、
活库保持明文、**已提交的行一行不少**（`rows via fresh handle: 25`，与推广前一致）
——**"调用方必须先停连接"这条纪律在 Windows 上由文件锁强制执行**，
但**不可移植**（别平台替换语义不同，且**锁只覆盖替换那一步**）。
**坏消息**：原实现"**先删 `-wal`/`-shm` 再 replace**"**顺序错了**——`-wal` 里可能有
**已提交但未 checkpoint** 的行，先删等于**在可能失败的替换之前先把它们毁掉**，
而调用方只会收到一句"refused"；这次没丢数据**纯属 Windows 先让 replace 失败**，
**顺序上的侥幸不能当正确性**。**修法**：删 sidecar **挪到 replace 成功之后**，
并如实回报失败位置（替换失败 → `swap failed` 且**先把归档放回去**；
替换成功但 sidecar 删不掉 → **`adopted: True` 带 `leftover_sidecars`**，不再静默）。
**正反两面都量**：成功路径 `SUCCESS_PATH_OK`；把顺序**改回旧版** →
**新测试 `test_a_refused_swap_does_not_destroy_committed_wal_rows` 把它杀死**。
**未做**：该保证**不可移植**、本函数**仍不主动检测活跃连接**；
**`leftover_sidecars` 分支没有测试**；rollback 仍无上限/轮转；
**仍无跨机恢复与 GiB 级库测试**。见
`docs/compose/spec/converted-database-adoption-20261018.md` §5.1。

**同日增量（补上"推广"这一步：「能被识别」不是「会被清掉」）**：
上一片证明了截断产物**读不出来**，但**没写"推广前必须删除残留 `dest`"的逻辑或测试**
——一个只能产出候选、却没人能安全把它变成活库的原语，**接线时等于没写完**。
`adopt_converted_database` **复用 `backup.py` 已验证的形状**（建 tmp → 归档 rollback →
清陈旧 WAL/SHM → **原子 replace**）：**先验候选**（读不出 → **删掉候选、活库一字节不动**）、
**归档活库做退路**、**删陈旧 `-wal`/`-shm`**（旧 WAL 与新主文件配对会描述已不存在的页）、
**原子替换**、失败则**把归档放回去**；转换产物即暂存区，**无额外临时文件泄漏**。
三条拒绝均来自实测：候选缺失／**候选读不出（删除）**／**活库已加密（拒绝——硬换需要它自己的钥匙，
且会毁掉金库保护库且无退路）**；另有 `sweep_converted_leftovers`（被 kill 的推广只能下次启动清，
逐一删、失败吞掉）。三种结局实测：提升且**100 行仍在**、**rollback 逐字节一致**；
截断候选**被拒且被删**、活库不变；活库已加密**被拒且不毁候选**。
**变异 4/4 全杀**，其中 MUT3 **第一次幸存**，诊断出**不是零覆盖而是我的变异是 no-op**
（转换本身会打开活库连接、SQLite 顺手清掉陈旧 sidecar），**改测试（种在转换之后）而非改产品代码**
后杀死。**未做**：**仍没接启动流程、无 IPC/UI 入口**（补的是**能力**不是**产品功能**，
真正接线还要定"何时做"与"engine 已持连接时如何收尾"）；**没在活跃 writer 时测过**
（要求调用方先停所有连接，**只写 docstring、未强制未测**）；**rollback 无上限/轮转**；
**没测"一个删不掉的文件不影响其他被清"**；**仍无跨机/跨用户恢复**（需第二台机器）、
**没测 GiB 级库**。见 `docs/compose/spec/converted-database-adoption-20261018.md`。

**同日增量（补上缺失的转换原语）**：前几片只做到**让用户看得见**明文库；
**转换本身一直不存在**。本轮重新实测（此前"`sqlcipher_export` 可行"只是引用旧结论，
且**我第一次探针写错了**——半成品 `src.backup(dst)` 把明文副本写进目标，
打印出假的 `after export: PLAINTEXT`，方向也搞反了），清掉重写后三条独立证据齐备：
**目标 CIPHERTEXT、含中文的行逐行保留、错钥匙被拒、当明文读也被拒**
（**第三条最易漏**——文件可以拒错钥匙却仍被明文客户端读，那样转换只是表面功夫）。
`sqlcipher_driver.py` 新增 `convert_plaintext_to_encrypted`（写加密副本）与
`plaintext_conversion_is_readable`（**用钥匙把行读回来**，"头部变了"不是证据）；
**三条拒绝规则都来自实测**（目标已存在／源已加密／驱动缺失），**源文件逐字节不变**。
**刻意不接进启动流程**：naive 重排会让已有明文库 `file is not a database`、**搞砖安装**；
真正接线需可验证+可回滚的推广流程，`backup.py:378-427` 已有那个形状
（建 tmp → rollback pack → 清陈旧 WAL/SHM → **原子 replace**），**下一步应复用它**。
**变异 4/4 全杀**（含"可读性探针恒 True"这个负对照）。**未做**：**没接启动流程、
没有 IPC/UI 入口**；**没处理 WAL/SHM**（推广前必须 checkpoint 并清 `-wal`/`-shm`）；
**没在 ≥50000 行的真实规模库上测**；**没做跨机/跨用户恢复**（§11.6 验收要求，需第二台机器）；
**没测转换中断后清理半成品**。见
`docs/compose/spec/plaintext-to-encrypted-conversion-20261017.md`。
**补测（同日）**：三条"未做"逐条量掉，**第一条推翻了我的担心**——
WAL 下**最坏场景也不丢**（保持活连接不关闭直接转换：连接见 300 行、产物也 300 行），
但把**主库文件单独复制**再读得到 **`no such table`**——**schema 全在 WAL 里**，
故"调用方是否已 checkpoint"是**依赖却未写明的隐藏前提**；
它能工作是因为**打开连接**（SQLite 合并 WAL）**而非复制文件**——**已写进 docstring 并固定成测试**。
**产物自包含**（不生成 sidecar，删掉后仍读全），故**只替换主库文件是安全的**；
**≥50000 行实测**（`thoughts=50000+evidence=5000`，6.6 MiB）行数全对**并抽查内容** → `SCALE_OK`；
**截断产物被可读性探针判 False** → `INTERRUPTION_DETECTABLE`。
**变异验证**：把实现改成"复制主库文件再导出"→ **正是新加的 WAL 测试把它杀掉**。
**仍未做**：**「能被识别」≠「会被清掉」**（没写推广前删除残留 `dest` 的逻辑/测试）；
**没测 GiB 级库**的内存与失败中间态。

**同日增量（把"保险库已解锁"这句半真话还回去）**：隐私库让 `state.db` 停在**明文**
（实测：四次连续启动、每次保险库都解锁成功，`state.db` 头部**每次 `PLAINTEXT`**）。
根因早已记录：**engine 在 `app.py:216` 建好，vault 在 `:287` 才构造、`:292` 才 unlock**
——**`create_engine` 问钥匙那一刻钥匙还不存在**，且没有东西事后转换已有库；
naive 重排会**搞砖已有安装**（`file is not a database`），**故改启动顺序是产品决策、本轮不做**。
**但"用户能不能知道"没人做过**：实测 `vault.state` 发布
`exists/state/mode/locked/last_error`，**没有一处提到数据库是否加密**，
壳据此渲染**「已解锁 / 隐私锁定」**——**用户看到"保护中"，而磁盘上的数据仍可直接读取，
锁定保险库也不会让它不可读**。**这不是加功能，是把一句已存在的事实还回去。**
**修法：只报告、不转换**——`VaultStatus` 新增 `db_encrypted: bool | None`
（**None = 无法判定，绝不猜**：无路径/文件不存在/读不了都返回 None，
**False 会虚报、True 会撒谎**）；**判据是文件头部而非保险库对象**；
壳**只在能判定时**渲染，`null` 时什么都不显示、不造假警报。
**顺手挖出真缺陷：全局钥匙解析器会泄漏**——`VaultService.__init__` 把 resolver 注册进
**模块级列表**、**销毁时没人摘掉**，于是已离开作用域的服务**仍把 DEK 交给下一次
`create_engine`**（实测：构造再丢弃后新建的库**头部变成密文**）；
表现是**"单跑绿、进套件红"**——**泄漏的签名**，我的读数被上一个测试污染。
**修在产品侧**（补 `close()`/上下文管理器 + 测试 fixture 清空）；**边界**：生产里服务是
**进程级长生命周期**，该泄漏线上**看不见**、**只在测试里显形**，未说成线上缺陷。
**变异 4/4 全杀**，其中**"永远声称明文"由正对照杀死**——没有它，一个恒返回 False 的谓词
能骗过其余三项。**未做**：**没有转换数据库**（转换流程仍不存在，下次启动仍明文，
**只是让用户看得见**）；**未在真壳里点一遍 VaultPanel**（构建与类型过，未走真实浏览器）。
**补记（同日）**：该缺口已补——`shell/e2e/ui.e2e.mjs` 加第 7b 步
（真实 Core + 真实 WS + 真实浏览器）：**9 步 → 10 步，`PASS settings: vault panel
reports database encryption`**；按 AGENTS.md **用 `data-testid` 断言、不匹配中文文案**，
明文/加密命中其一即算通过，**判定明文时必须同时出现那段说明**
（只有警告没有后果正是要消除的半真话）；**并证明这步不是真空通过**——
删掉那两行 `data-testid` 后整条旅程红且失败信息点名该选择器，恢复后逐字节一致
（`E2E_STEP_HAS_TEETH`）。**仍未做**：e2e 只验"那行出现了"，**未断言结论与真实文件头一致**
（需控制本机引导状态，Core 侧 4 项单测已覆盖两种结论）；**截图未做视觉审查**。
**再补记（同日）**：截图已审阅（渲染正确：状态=已解锁/模式=便捷/数据库=未加密+说明，
配色排版与面板一致），**但它纠正了我的措辞**——截图里模式是**便捷**不是隐私；
回去实测**两种模式都停在明文**（convenience 与 privacy 的 `db_encrypted` 均为 `False`、
头部均 `PLAINTEXT`）。故**这不是隐私库的边缘情形，而是默认安装的常态**，
那条警告在**普通安装**上就会亮；且 §11.6 第 60 行早已把
「**普通 SQLite 与备份库仍明文**」记为**已知缺口**，
而 §6.23 实测显示**调换开机顺序只让 convenience 变 ENCRYPTED、privacy 仍 PLAINTEXT**。
**结论修正：明文不是本轮新发现的缺陷，本轮新发现的是"界面没说"这件事。**
见 `docs/compose/spec/vault-status-reports-db-encryption-20261017.md`。

**依赖**：11.1-11.2 的全域失效与取消；页级加密/冻结候选探针可并行，
必须在真实语音和发布验收前完成敏感数据门禁。
**入口**：设置中的锁定/解锁/模式切换，以及锁屏、睡眠和空闲事件，统一阻断 UI、WS、
后台任务、Provider 与音频；完成数据库页级认证加密、WAL/FTS、敏感对象/staging、
加密备份、密码恢复与系统 keyring 凭据配置。

**验收**：convenience 保持 DPAPI current-user，privacy 必须密码 KEK 解锁；
错误密钥不创建空库覆盖旧库；锁定后旧任务/缓存/草稿不可继续泄露，解锁只重建已提交状态。
在冻结包验证迁移、崩溃恢复、重包密钥，并在另一个 Windows 用户/设备恢复加密库与对象；
单纯排除 `vault.json` 或复制普通 SQLite 不能算加密恢复完成。

**当前增量（2026-09-27）**：首个 Core 纵向已验证——新增不可变
`VaultService`（`core/src/sora/application/vault_service.py`）：启动自动解锁
（convenience 经 DPAPI；privacy 保持 sealed）、显式 `unlock/lock(reason)`
（reason 封闭集合）与 content-free `status()`。Core 启动执行
`startup_unlock()`，解锁失败记录并保持 sealed，`vault.json` 字节不变
（错误密钥 fail-closed，测试断言原始字节）。IPC 新增
`vault.status/unlock/lock`，协议 TS 已生成。lock 后对象仓写入被阻断、重新
解锁后可读回。壳侧增量同步落地：设置页 VaultPanel（状态/手动锁定/密码
解锁）与 Rust 会话监听线程——Windows 锁屏（WTS_SESSION_LOCK）与睡眠
（PBT_APMSUSPEND）真实系统事件触发时由壳向 Core 发送 `vault.lock`（token
只在 auth 首条消息，不进 URL）。**页级 SQLite 加密已接入并与 Vault 生命
周期接线**：PyPI `sqlcipher3` 0.6.2 Windows wheel（SQLCipher 4.12.0
community）经 `core/src/sora/store/sqlcipher_driver.py` 接入——URI key
通道（codec 在任何语句前消费密钥）+ aiosqlite factory；`Vault.database_dek`
（VMK HKDF，info 域与 object DEK 分离）经 `set_db_key_resolver()` 交给
`db.py`：vault unlocked 时新连接持页密钥，`lock()` 后新连接拿不到——
加密文件 fail-closed，即「锁定即连盘 seal」；`SORA_DB_KEY` 仍为显式覆盖，
未设置且无 vault 时保持明文路径零影响。**rekey 已落地**（spec 第 9 节）：
`Vault.rekey_password()` 在解锁状态下重包同一 VMK（key_version+1、旧密码
随即失效、新密码开启同一数据，对象与派生 DEK 不动——轮换只重包不重加密；
`tests/test_rekey_and_restore.py`）。五项验证（迁移/WAL/FTS5/backup/
错误密钥+非明文头/重启）与接线测试见
`tests/test_sqlcipher_encryption.py`（5 passed）、
`tests/test_vault_db_key_wiring.py`（4 passed）；候选探针与选型记录见
`docs/compose/spec/vault-lock-20260927.md`。加密备份/恢复演练**已跑**
（`core/scripts/privacy_restore_drill.py`），并**跑出 privacy 库不加密库的真缺陷**
（见下「第十六个缺陷」）；跨设备恢复、Windows Hello 仍开放。

**当前增量（2026-10-17）**：**加密库上的备份/恢复/巡检已修**。只读源码考查发现
`backup.py` 的 6 处连接全是裸 `sqlite3.connect`（无 key），而 11.6 的页级加密
让活库是 SQLCipher 文件——实测 `create_backup` 直接
`DatabaseError: file is not a database`，即 **privacy 模式下备份功能整体不可用**。
根因是两组测试各自全绿却没人走过接线处：加密测试只测驱动与引擎，8 个备份测试
全跑明文库。修法是新增 `sora.store.backup._connect`，密钥取自引擎同一事实源
`db._db_key()`；**目的地也带 key**（否则 vault 库的备份变成明文副本，
把安全缺陷包装成功能修复）。同源缺陷一并修掉：`lineage.open_db_read_only`、
`store/upgrade._integrity_check`、`continuity/migration` 三处。
新增 `tests/test_backup_encrypted.py` 6 项（先红后绿 + MUT1）；备份/迁移/结构
79 项全绿。迁移包保持明文是 v1 **写明的**契约，未改。见
`docs/compose/spec/backup-encrypted-db-20261017.md`。

**同一片的第二个缺陷（同日）**：privacy vault 下**暂存恢复静默不发生**。
`apply_pending_restore`（`app.py:202`）跑在 vault 解锁（`app.py:264`）**之前**，
而 privacy 模式按设计保持 sealed，于是页密钥不存在 → `restored: False,
file is not a database`；且 marker 被 `finally` 无条件消费，**恢复请求被当作失败丢掉**。
用户点恢复、重启、什么都没发生。修法是把「暂时不行」与「真坏了」分开：sealed 时
**保留** marker 下次再试，真坏才消费；判别认**文件本身**（纯字节，不需 key），
不认 vault 对象。返回值加 `deferred`，启动日志分开记。
测试增到 9 项，含负对照（明文库 + 无 key 仍必须恢复）与 MUT1（写死 sealed=False
恰好只让 2 项转红）。备份/迁移/加密全套 74 项全绿。

**第三个缺陷（同日，连带）**：修完上面两处后，**备份 handler 抛异常会把整条 IPC
连接打断**。`ipc/server.py` 的读循环里 `handle_command` 是裸 await、只捕
`WebSocketDisconnect`，于是 handler 的意外异常穿出循环关掉 socket；客户端只看到
「连接掉了」，没有 error 帧、不知哪条命令失败。实测断连形态为 `ClosedResourceError`。
这个缺陷一直可达，但**因上面两处修复而变得容易触发**（备份直接调 store 层）。
修法是在 `handle_command` 内加边界，返回 `internal_error`（复用 `gateway/http.py`
既有错误码）；`except Exception` 而非 `BaseException`，3.12 上 `CancelledError`
继承 `BaseException`（已实测），关停仍正常展开；服务端 `logger.exception` 留 traceback，
不回显异常文本给客户端。新增
`tests/test_ipc.py::test_a_raising_handler_does_not_kill_the_connection`（修前
`ClosedResourceError`、修后先收 error 帧且连接继续可用）+ MUT1；
IPC 及依赖 96 项全绿，`test_ipc_dispatch` 的 AST 门仍过。见
`docs/compose/spec/ipc-handler-error-boundary-20261017.md`。

**第四个缺陷（同日，同一道缝的第 4 次）**：QQ 适配器把**背压超时**记成失败。
`_answer` 的等待循环有三条出口——终局拒绝（真失败）、背压过 deadline（还在跑）、
202 过 deadline（还在跑）——但只有终局拒绝该设 `last_error`；另两条修前分别写成
`conversation_busy` 和保留旧值，于是设置面板把「她还在做」显示成「她没答上来」
（消息未丢，QQ 会重推，但状态说谎）。缺口成因与前两轮同形：邻近两项测试各测一条
分支（重试后成功 / 终局拒绝），**「背压一直持续到超时」这条 retry 的失败形态
无人覆盖**。修法是两条「还在跑」的出口显式 `last_error = None` 并保留 debug 日志；
`unanswered_messages` 照记，**可见性不降**。新增 1 项（修前红）+ MUT1 精确转红；
终局拒绝那项的 `error == "binding_not_allowed"` 作为负对照仍成立。

**第五个缺陷（同日，同一道缝的第 5 次，且这轮是功能静默失效）**：QQ 适配器
**心跳只发不等 ACK**，半死连接上永远自称在线。`_heartbeat_loop` 只"睡一觉 + 发
`op=1`"，`_receive_loop` 把 `op=11`（ACK）只当忽略，**没有任何地方检查对端还在不在**。
socket 以 OS 察觉不到的方式死掉时（NAT 超时/分区/对端假死），`send()` 本地仍成功、
`connected` 永远 `True`——**她看着在线，对方的消息全部落空**，要等别的原因恰好弄断
socket 才恢复（实测修前永不重连）。**修法有个必须一起改的陷阱**：心跳在独立 task，
而收回环的 `finally` 用 `suppress(..., Exception)` 把心跳异常吞掉、且正阻塞在可能已死的
socket 上，所以只加 ACK 检查**不会生效**——必须 `asyncio.wait(FIRST_COMPLETED)` 让两者
竞速 + `task.result()` 重抛 + 两个 task 都取消。新增 1 项（修前红）+ MUT1 精确转红；
重构没有破坏退避逻辑。

**第六片（同日）：把同一段的两处"从未被走"出口补上覆盖**。`op=1` **来自服务端**
（要求立刻心跳）与 `op=9`（丢序号重连）此前都没有任何用例走过——假服务器只**收**
心跳、从不**发** `op=1`。其中第二条**是对上一片修复本身的检查**：`op=1` 有两种用法
（我们的时钟、服务端要求），两者是**完全相同的帧**、都用同一个 `op=11` 回应，
于是**对"被要求的心跳"的 ACK 可以满足对"周期性心跳"的等待**——一个不断要求心跳
却从不回应周期心跳的服务端能让 ACK 检查永远通过。**实现无需改动**（两处出口读下来
都正确；`op=9` 那行甚至冗余），本片是补覆盖而非修行为。新增 2 项；**MUT1a/MUT1b
各自只打红自己那一项**，其中 MUT1b 证明上述绕过路径真实存在。

**第六个缺陷（同日，同一道缝的第 6 次，且是上面三处修复的**镜像**）**：
**刚建完保险库，「创建备份」就死**。第 2586 行那片修的是"文件已加密、连接没带 key"；
这次是反过来的——**key 能解析、文件还是明文**。机制：`create_engine` 启动时读
**一次** `_db_key()`（那时没有保险库 → 按老路径开明文连接），之后引导流程创建并解锁
保险库，解析器**立刻**开始返回页密钥；而**树里没有任何一步重新加密已有数据库**
（`vault_service.py`/`vault.py` 都搜不到 reencrypt，只有密钥派生）。`backup.py` 的
`_connect()` 是独立于引擎、每次现问密钥的路径，于是拿到密钥交给明文文件 →
`file is not a database`。**引擎读得好好的，备份按钮是死的。**
修法：判据从"解析器有没有密钥"换成"**文件头是不是明文**"
（`header_is_plaintext_sqlite` 本就是为这件事准备的）；`create_backup`/`restore_backup`
的目的地是**还不存在**的新文件、探针必然答明文，所以加 `encrypted=` 显式参数由
**源连接**决定（`_is_encrypted_connection` 读 `PRAGMA cipher_version`），
保证明文源→明文备份、加密源→**备份仍加密**（不泄明文副本）。**发现路径值得记**：
它是上一片 e2e 报的悬案——DOM 探针显示"备份文件已在磁盘上、面板只剩占位行、
`.error` 为 `Error: command failed`"，顺着这个固定文案（第 8 轮 `internal_error` 的
接口）拿到 traceback 才定案。真实 Core 复现（修前 `internal_error` / 修后
`backup.state`）+ `e2e_ui.py` **9 步全绿**（含此前一直红的 `settings: backup create
+ verify`）；新增 1 项，**MUT1/MUT2 各自只打红新用例**；全量 pytest 2786 passed。见
`docs/compose/spec/backup-plaintext-file-with-resolvable-key-20261017.md`。

**第七个缺陷（同日，同一道缝的第 7 次）**：把上一片的修法**抽成可判定的判据再扫全树**——
"页密钥能解析"与"文件是加密的"是两件事，任何现问 `_db_key()` 去开文件的代码在二者
不一致时都会答错。上面的三片只修了 `store/backup._connect` **一个入口**；本轮列出
`core/src` 全部 `_db_key()`/`sqlcipher3.connect` 调用点逐个判定，**恰好扫出第二个实例**：
`continuity/lineage.open_db_read_only` 读 `_db_key()` 非 None 就拼 `&key=` 的
SQLCipher URI、**从不看文件**。它的消费者是 `open_backup_read_only`（备份巡检）与
`digest_db_file`（血缘摘要 / 迁移包根哈希），于是**建完保险库后备份巡检整条功能内部
错误**（`backup.inspect` → `internal_error`，traceback 落在 `backup.py:611` 的计数查询，
`file is not a database`），而备份文件本身完全正常。修法同形（判据换文件头，含
`path.exists()` 分支——`digest_db_file` 会被喂不存在的路径）。**只读性质仍在**
（写操作 `OperationalError`）、加密库不回归；真实 Core 修前 `internal_error` / 修后
`ok: true, read_only: true` 带真实计数；`e2e_ui.py` **9 步全绿**（含此前一直红的
`settings: backup create + verify`）；新增 1 项，**MUT1 只打红新用例**；五套 33 项全绿，
全量 pytest 2787 passed。其余调用点各有正当理由并已逐一记录（引擎启动读一次=设计、
`upgrade`/`migration` 走 `_connect` 自动继承、迁移包明文是 v1 写明的契约、
`backup_encrypted_db` 用显式传入的 key），因此这次扫描**同时证明了没有第三处**。见
`docs/compose/spec/lineage-readonly-plaintext-file-with-resolvable-key-20261017.md`。

**第八个缺陷（同日，换个域用同一个动作）**：判据换成"**哪些配置项写进了库、也被
SELECT 出来，却没有任何一行代码执行它？**"，第一处命中 `apply_retention` 的
`for name, max_rows, _keep, enabled in pols:`——`keep_days` 是 `retention_policies`
的正式列（默认 365）、由 `_DEFAULT_POLICIES` 写入、被选出来后绑给下划线变量丢掉。
**改它没有任何效果，也没有任何报错**；而保留规格 §6（"最近窗口保留完整 trace"）与
该文件自己的注释都要求这个时间窗口，所以这是"写了没做"，不是"可以不做"。修法是让
年龄规则**骑在每个 policy 已有的分支上**（reflections 仍只 archive、evidence 仍
append-only、trace 仍 trim），不新增删除语义。两个要点：**时间列按 policy 指名**
（`evidence_events` 根本没有 `created_at`，通配一句 `WHERE created_at < ?` 会在最不能动
的那张表上抛错）；**"要删多少"是 `(超容量) ∪ (超期)` 的并集**，因两类都在最旧那端
可用"取最旧 n 行"表达，`n` 收在 archive/trim 共用的 `_surplus_count()` 里
（`overflow + aged` 会重复计数删掉近期行；在 trim 子查询里加年龄 `WHERE` 会让
"只超容量不超期"的行全匹配不到、trim 静默失效）。新测试 19 项、保留三套 30 项全绿、
全量 pytest **2806 passed**，**变异 6/6 全杀**。过程中三个坑全是自己造的并当场修掉
（探针把策略写在 `ensure_defaults()` 重置之前、"十年窗口下 2020 还在窗口内"的
反向断言、`limit` 先写成 `max` 打破两个既有测试——**而这两个既有测试正是 MUT6 的
捕获者**）；另修一处既有夹具用零填充计数器当时间戳的问题。见
`docs/compose/spec/retention-keep-days-enforced-20261017.md`。

**第九个缺陷（同日，判据换代到状态机）**：判据换成"**哪些状态是代码会写进去的，
却没有一条路径能把它写出来？**"，第一处命中 `application/activity_budget.py`：
`mark_unknown()`（写入 `unknown`、占用不放）有 **3 处生产调用者**（超时/崩溃/取消），
而它唯一的收尾方法 `reconcile()`（"人类校对"）**生产调用者为 0**。规格与 docstring
都写着"占用直到人类校对"——**占用是对的，那条路从来没接通**。实测：5 次超时把日预算
占满、第 6 步被 `budget_exhausted` 拒绝，而这些尝试一次都没真正计费；**手动
`reconcile()` 也释放不了**（scope 错位：`_encumbered` 按 `scope` 汇总，校对却写进
`reconciled:<scope>`，于是原 `unknown` 行永远占用、校对还在别处又记一笔——
那个 scope 正是规格 §S7 为绕唯一索引而引入的）。追下去还有第二个缺陷：`settled` 行
在 `snapshot`（给人看，用 `charged`）与 `_encumbered`（`reserve` 执行，用
`max(reserved, charged)`）规则不同，界面说剩 10、执行按 100 拒绝——规格 §S7
第 168-169 行**当年就记过**这个失效模式，只修了一侧。修法：`reconcile()` 就地结算原行
（占用立即可释放，`reserved_units`/`settled_at` 保留不确定性证据），校对记录另写
`released` 审计行；并把"一行占用多少"收成共用的 `_held_units()`，两个读取方共用。
修前诚实校对后仍占用 5、下一次仍被拒；修后占用 0、下一次通过。**变异 5/5 全杀**
（MUT2 被**三个既有测试**抓住）。全量 pytest **2806 passed**。见
`docs/compose/spec/budget-unknown-reconciliation-releases-20261017.md`。

**第十个缺陷（同日，判据再进一步）**：第 15 轮问"谁负责收尾"，本轮问
"**一个状态有写入方、有收尾方法，但那两样连到用户了吗？**"。链条四环：
产生占用（`recover_interrupted()` → `unknown`，✅ 接上）、收尾方法（`reconcile()`，
第 15 轮修对）、**收尾入口（IPC 命令：❌ 不存在）**、**可见面（❌ 不存在）**。
追可见面时**顺带撞到第二个缺陷**：`life.py` 把 `ctx.autonomy_budget`（**上限**、
`BudgetLimits`）传进 `EnergyStore.background_budget_view` 的**账本**参数位，函数体调
`budget.snapshot(...)` → `AttributeError`，被 `except Exception: return None` 吞掉、
上报成"没配置预算"。**所以 `background_budget` 在每一个构建里都是 `None`，
用户从来没看见过背景预算**——典型 fail-soft catch-all 把接线错误伪装成数据形状。
修法：`CoreContext` 新增 `autonomy_ledger`（真账本）并接线；`life.py` 改读它、
参数 `budget` → `ledger`；新增 `ActivityBudgetStore.stranded()`；
`autonomy.status` 增加 `stranded`；新增 IPC 命令 **`autonomy.reconcile`**
（清一个 / `all` 清本周期；坏参数 `invalid_request`；指名不存在的占用 `not_found`）。
端到端真 Core 验证六项全过（`energy.get` 修前恒为 `None`，修后
`request_count: 19` → reconcile → `20`）。**变异 8/8 全杀**。全量 pytest
**2814 passed**。见
`docs/compose/spec/stranded-holds-visible-and-reconcilable-20261017.md`。

**第十一个缺陷（同日，把上一轮结论当判据扫第二个 scope）**：`ActivityBudgetStore`
用 `scope` 区分预算；全仓只有两个 scope 会写 `unknown`——`autonomy`（第 16 轮接上）
与 **`chat`（从来没人能清）**。`runs.py:1588`（**用户取消**流式回复）、
`runs.py:1616`（**流超时**）都标记 `unknown`（判断本身对：已派发请求可能已计费，
按设计不自动退款），但全仓 `.reconcile(` 只有一处生产调用者——第 16 轮自己加的。
实测：真上限下 5 次没定论的请求吃满当天聊天额度、**下一轮直接拒绝**，用户看不到
原因也无法恢复。**诚实定级**：占用按 `period_id` 汇总，**跨日自愈**；默认上限很宽，
50 次取消约占 25% 请求上限——是"缓慢的、看不见的漏"，不是"立刻锁死"。修法**复用**
而非另造：`autonomy.reconcile` 增加 `scope`（默认 `autonomy` 不变），
`autonomy.status.chat_budget` 增加 `stranded`。过程中一次**变异存活**（删掉
`ctx.chat_budget` 分支）暴露出那是**死代码**——`app.py:355` 里两个属性指向同一对象，
对任何测试都不可区分——于是**删掉它**并把真实不变量固定成测试，而不是补一个把假区分
当真的测试。端到端四项全过，**变异 4/4 全杀**，全量 pytest **2821 passed**。见
`docs/compose/spec/chat-budget-stranded-holds-20261017.md`。

**第十二个缺陷（同日，把上一轮自己写的"未做"当待办）**：第 17 轮记了"没有自动清理
跨日的孤儿 `unknown`"。本轮问更窄：**"可见 + 可清"覆盖了所有能进入 `unknown` 的行吗？**
没有——`unknown` 行按 `period_id`（本地日）归属，而 `stranded()` 的可选 `period_id`
**IPC 层从不传**。实测（真库 + 真 IPC）：昨天的占用看不见、按名字 `not_found`
（名字校验读的就是当天列表）、`all` 也跳过，而 `all: true` **回答成功**——
**工具说谎比做不到更糟**。跨日后它已不挡额度，但仍算缺陷：产品能进入、不能离开的
状态本身是缺陷（判据是"有没有出口"），且"到底积了多少不确定"变得**不可回答**。
修法：`stranded()` 支持 `period_id="*"`、新增 `stranded_periods()`、
`autonomy.reconcile` 与 `autonomy.status` 增加 `period_id`／`stranded_periods`。
另**排除**了一个不是缺陷的怀疑并记下量级：账本无限增长不需要改——每请求 3 行、
跑满默认上限约 33 MB/年，且 60000 行 backlog 上三条热读**全走**
`ix_activity_budget_usage (scope, period_id)`，**热路径不随年龄退化**。
**变异 6/6 全杀**；其中 MUT6（聚合键改回只按 attempt）第一轮存活，暴露出同一提交里
刚加的 period 键**零覆盖**，补齐后确认该键确实在做事（否则同一 attempt 跨两周期会
隐藏一天）。全量 pytest **2829 passed**。见
`docs/compose/spec/cross-period-orphan-holds-20261017.md`。

**第十三个缺陷（同日，判据做成机械扫描；已查明、故意不修）**：把 15–18 轮的
"有方法没入口"做成扫描（137 候选，多为假阳性），三个连成同一洞：
`LocalObjectStore.delete_reference`／`try_collect_garbage`／`Vault.rekey_password`
**生产调用者均为 0**。追链路：`runs.py:537` 语音 → `app.py:113`（唯一调用者）→
`put_bytes()` 写入 + INSERT `asset_references`；而该表全仓**只有一处 INSERT、
一处 UPDATE（在没人调的 `delete_reference` 里）、没有 DELETE**。实测真库：
`deleted_at=NULL`、`status='active'`，**此后没有任何路径能让字节离开磁盘**。
`try_collect_garbage` 其实写得完整（含内容寻址去重的兄弟资产保留），
**是"实现了没接上"，不是"忘了实现"**。**最值得记的一点**：`sources.py` 的
fail-closed completeness 检查写着自 2026-10-09 起 `KNOWN_UNCOVERED_PROPAGATION`
为空、"every commit owner 都有闭合路径"——实测前两句**为真**、第三句
"语音附件不会留在磁盘上"**为假**，因为 `asset`/`message`/`utterance`
**不在 `_KIND_TABLES` 里**（连 `SourceRef` 都表达不出来）。**完备性检查能让真实遗漏
看不见，因为它把"完备"定义在比用户以为的更小的集合上**；空列表的信号是"都覆盖了"，
实际是"问的问题不够大"。**本轮故意不改**：附件是否随记忆删除属产品决策（牵涉 ADR-04
与隐私承诺），且改动这套可审计声明需在全新迁移库上双向核对，仓促改会弄坏
fail-closed 机制本身。**本轮零代码改动**，无新测试/变异，全量沿用
**2829 passed**——**没有改动的轮次不应声称验证增益**。见
`docs/compose/spec/forget-completeness-vs-object-bytes-20261017.md`。

**第十四个缺陷（同日，已记录缺口的后果补记；零改动）**：本轮开扫前先查**并发写者占用**
（`capability/*`、`shell/*`、`app.py` 等 20+ 文件在实时编辑），发现第 19 轮扫描里
**测试调用点最多**的候选 `SkillGrowthStore.claim_can_do`（33 处）正好落在
他们正在写的 `capability/skills.py`——按"最值得修"动手会**丢失更新**。
于是把候选按 SAFE／UNSAFE 分组、只从 SAFE 组选题（**并发在场时"最值得修"
要和"能安全地修"一起判断**）。选中 `InnerLifeStore.public_export`
（15 处测试、零调用者）。全仓 `inner_thoughts` **只有 2 个读点**
（`list_private` 与 `public_export` 自己），**故不是泄漏、是反过来的**：
真库走查显示分享后 `list_private` 由 1 条变 **`[]`**（从唯一列表消失），
而 `public_export` 直接调用能读出内容、**调用点只有定义行**；
壳里 `inner.*` 零命中。**诚实定级**：§6.83（2026-09-27）**早已**把它记为遗留 flag
（「当真实的 `public_export` 消费者落地时补断言」），master plan 第 2929 行
"已由测试固定"**也是真的**（隐私方向确实封死）。本轮补记的是**此前没写下的后果**：
记录同意的链路是通的、**读的一侧不存在**，于是"分享"是**只写不读**的动作，
用户决定被忠实记录却不改变任何行为，且分享后内容从他唯一视图里消失。
**"门锁着"和"门锁着、而且屋里没人"是两件事。** 见
`docs/compose/spec/inner-share-has-no-consumer-20261017.md`。
**本轮零代码改动**，全量沿用 **2829 passed**。

**第十五个缺陷已闭合（同日，把前两轮欠账收回）**：第 19、20 轮都是"已查明、等产品决策"，
本轮**按"规格是否已写好"而不是按严重程度**挑选并动手。三个"有实现、没入口"里，
`try_collect_garbage` 与 `public_export` 卡在产品决策，而 `Vault.rekey_password`
的规格早已决定——`vault-lock-20260927.md` §已知边界原话「密钥生命周期
（**换密钥/rekey**）…**属后续增量**」。实现本就完整（重包同一 VMK、
`key_version+1`、tmp-file rename fail-closed），缺的只有入口。本轮补
`VaultService.rekey()`／`VaultRekey`／`VAULT_REKEY` 命令／handler 注册／协议 TS／
**12 项新测试**。**两次变异存活各教了一件事**：① 服务层的空密码检查**行为不可达**
（vault 本来就拒、文案与会话码都一样），**删掉而非补测试**，同时保留 IPC 层同类检查
并写明它属于线边界（`invalid_request` vs `vault_error` 是两个不同的答案），
改写后 **6/6 全杀**；② 全量里弄红了 `test_wire_care_backup.py` 一个**与 vault 无关**的
测试（`vault|rekey` 零命中、单跑绿）——**"单跑绿、全量红"是泄漏的形状**，
4 格顺序对照定死归属：`VaultService.__init__` 写的
`_register_db_key_resolver()` 是**模块级全局**，泄漏出去让后继测试的明文 engine
"看起来该加密"。**修法在测试侧**（`set_db_key_resolver(None)`，其 docstring 已写
"used by tests"）。**全量里出现与改动无关的失败，先做顺序对照再谈环境。**
**第十六个缺陷的延伸审计（同日，两个假设都被推翻）**：`privacy_restore_drill.py` 诚实报红
`live_db_is_encrypted`（本缺陷根因）与 **`restore_deferred_while_sealed`**（marker consumed
while sealed）——后者看起来像**另一个**问题（用户排队恢复、重启后被丢掉，与是否加密无关）。
查它：**假设一**（`app.py:205` 读 `pending.get("deferred")` 而 `deferred` 被放在 `result` 下）
由 `backup.py:567` 的顶层 `"deferred": sealed` **推翻**；**假设二**（明文库让延迟分支永不触发）
**现象对、结论错**——复现跑出"marker 没了"但 **`restored: True`**，**恢复成功了**，
消费 marker 是**正确**的，这个复现什么都没证明（加非明文头对照仍是两条路都成功），
**我没能制造出"应用失败"这个前提**。**读代码得到答案**：脚本 211–217 行自己写明
"with a privacy vault the db stays plaintext, so the restore **succeeds** at this boot
instead of deferring"，26–31 行说前提不成立时宁可报红也不报空洞 OK——
**两项红是同一个根因；`restore_deferred_while_sealed` 是依赖断言，不是独立缺陷；
产品代码无 bug，本轮未改任何产品代码。**
**但由此发现一个值得固定的耦合**：延迟分支的触发前提是**应用失败**，而它区分"封存/稍后重试"
与"备份坏了"的依据是**活库文件头**——故本缺陷有个没人写下的副作用：**只要活库是明文，
"延后"就变成"已应用"**；若该次应用**失败**，marker 会被直接丢掉，
`restart_required: true` 的承诺（"重启后生效"）落空——**一个加密缺陷同时削弱了一个数据安全机制**。
新增 **6 项**（`tests/test_pending_restore_deferral.py`）把两条分支都固定（此前均未被直接测过）：
封存形状→**保留** marker 且 `deferred=true`；明文库→**消费**（真坏了不能每次启动重试）；
成功→消费且 `deferred=false`；**已有密钥+失败→不延后**；`deferred` 在顶层且是 `bool`
（`app.py` 依赖该形状）；载荷含 backup_id 与 confirm_overwrite。**变异 4/4 全杀**；
**MUT4 第一次幸存是我缺一个用例**（原 5 项全在"无密钥"下跑，该支不执行、变异是空操作），
补"已有密钥+失败"后即杀。**未做**：没修根因（那是**产品决策**，第 23 轮实测过"顺手改"
**会把安装弄坏**：明文库+密钥→`file is not a database`）；**钻取脚本仍红且应该继续红**，
本轮**没有**把它改成绿。见 `docs/compose/spec/pending-restore-deferral-20261017.md`。

**第十六个缺陷（同日，跑出来的，不是查出来的）**：privacy 模式的保险库**不加密数据库**。
上一片是修一个已定位的欠账，这一片是把 §11.6 一直挂在"未做"里的
「真机 privacy vault 端到端（设密码→备份→恢复）」**真的走一遍**——
真 Core 进程、真 WS、真 privacy 库、两次真重启
（`core/scripts/privacy_restore_drill.py`）。结果 `state.db` 文件头是
`SQLite format 3`，**四次连续启动（每次都成功解锁）后仍是明文**；
只设 `SORA_DB_KEY` 的对照**是加密的**，故加密本身未坏。
根因是开机顺序：`app.py:214` 建引擎（`create_engine` 在这一行取一次
`_db_key()`），保险库 `app.py:269` 才构造、`273–274` 才 `startup_unlock`——
**密钥永远不可能在它被问的那一刻存在**。因此 `vault.status` 报 `sealed` 时
`state.db` 仍可读，§11.6「privacy 必须密码 KEK 解锁」目前不成立。
**已排除错修法**：原以为是 resolver 注册过早，实测 resolver 是惰性的
（`create_privacy()` 后立刻返回密钥），真因是"连接已明文开好、没人再开第二次"。
**顺带证明第 15 轮的延迟恢复逻辑是对的**：手工构造其前置条件（加密库 + 无钥匙）后，
marker 在无 key 启动时保留、带 key 启动时落地并消费。**代码没洞，是流程走不到它。**
**本片最该记的是"我的演练一开始是假的"**：第一版跑出 OK，做变异
（`if not sealed:` → `if True:`，即第 15 轮那个原始缺陷）后**依然绿**——
库是明文，`sealed` 从未成立。**"演练全绿"与"演练真在测东西"是两件事**，
修法是让演练断言自己的前置条件，于是它现在诚实报 FAIL。
未改一行产品代码（四个开问题属产品语义）。**同日加强版见下**。

**第十六个缺陷的同日加强版（把"为什么不能顺手修"量成了硬约束）**：三组实测。
**① 单纯调换启动顺序只解决一半**：把保险库挪到 `create_engine` 之前，
convenience 模式变 **ENCRYPTED**，但 **privacy 那格仍是 PLAINTEXT**
（privacy 库开机按设计 sealed，采样时依然没有密钥）——上一轮"开机顺序"的说法
**只在 convenience 成立**。**② 天真修法会把能用的安装变成开不了机**：
按今天代码启动 OK、历史可读；把密钥供上则
`sqlcipher3.dbapi2.DatabaseError: file is not a database`（SQLCipher 打开明文文件
是硬失败 `hmac check failed for pgno=1`）。所以"开始要密钥"不是加密，
是**让用户历史打不开**，正撞 §11.6 红线「错误密钥不创建空库覆盖旧库」。
**正确修法必须先"转换"明文库。** **③ 转换可行、驱动不是瓶颈**：
`sqlcipher_export` 转出的文件头 ENCRYPTED 且用密钥读得回（`sqlcipher3` 0.6.2）。
阻塞点在应用层：何时转、断电留下"半加密"怎么办。**④ `-wal` 才是明文真正所在**：
复测上一轮那句（当时是推断）后结果更糟——写入一条消息后明文内容**在 `-wal` 找得到、
在主库 `state.db` 反而找不到**（未 checkpoint），用户明文的实时副本此刻就在 WAL 里；
转换必须**先处理 WAL 再谈主库**，否则"主库已加密"是假象。
**两轮均未改一行产品代码。**见
`docs/compose/spec/privacy-vault-does-not-encrypt-20261017.md` §4、§8。

**第十七个缺陷的边界审计（同日，结论：没有有害绕过）**：第 23 轮量到明文实测住在
`state.db-wal` 里、主库反而没有（未 checkpoint），而那道拒绝按**主库文件头**判定——
于是要问"有没有主库头不是明文魔数、但磁盘仍是明文的状态"。**五种形状逐步实测**：
①四种形状里只有**主库 0 字节**能穿过去（造出 1MB 加密库）；
②构造"0 字节主库 + 已填充 `-wal`"时**差点报了个假缺陷**——跑出 `-wal`/`-shm` 都不见了、
像是数据被静默销毁，但去证明数据真在 `-wal` 里时发现 **`-wal` 也没了**：
**是我的探针为看内容用 `sqlite3` 打开过它、SQLite 顺手 checkpoint 掉了**，
"丢失"发生在**探针里**不在产品里（**不能把自己造出来的缺陷报出去**）；
③改成"杀掉写进程的同一进程里只用裸文件写入截断主库"后 `-wal` 活下来，
`create_engine` **仍 OPENED**；④**对照把结论反过来**：无密钥与有密钥**一样丢数据**，
**密钥不是原因**，故不是绕过、不是加密引入的回归；⑤**机制是 SQLite 自己的 `-wal` 校验**：
裸 `sqlite3`、零产品代码下主库截断时一样读不回、主库完好时读得回
（`rows=[('COMMITTED-ROW-IN-THE-WAL',)]`）。
**结论：那道拒绝没有被有害地绕过**；唯一"漏"的 0 字节格是**良性的、且应该放行**
（空文件不含数据；拒绝它会挡住"崩溃后留下空文件"的恢复）；`-wal` 里有数据也救不回，
但把主库截成 0 字节**本身**就破坏了恢复能力，与加密无关。**未改任何产品代码。**
留下两把锁（`tests/test_db_key_on_plaintext.py` 现 **10 项**）：0 字节+密钥应**建出加密库**而非拒绝，
以及绑定**谓词本身**（空文件不得判为明文）——因为若谓词变了，前一条会是唯一发现者。
**变异 2/2 全杀**，两条新测试均在击杀者名单里。见
`docs/compose/spec/db-key-refusal-boundary-audit-20261017.md`。

**第十七个缺陷的验证补完（同日）**：前四段的每环验证里都有**替身**——
Core 侧直接调 `open_store`、壳侧跑的是 `cmd /c echo`、UI 侧是手工构造的字符串，
正是"假件与缺陷合谋"的形状（真 Core 若把日志写到壳不读的流上，三个测试会全绿）。
本段用**真 Core + 真拒绝 + 真管道**补上：**stdout 0 行 / stderr 27 行，
经壳的真实过滤规则留下 2 行（ERROR 行 + 异常类型行）**，
`REAL_CORE_REFUSAL_REACHES_THE_UI_FIELD`——过滤规则在**真实数据**上有效。
**并否掉了一条我自己提出的竞态**：读数里 stdout 全空而等待循环由 stdout 喂的 channel
驱动，故怀疑 stdout 关闭会让最后一个 sender 掉线、走 `Disconnected` 而**丢掉退出码**
（模型 300/300 走那一支）；但写真 Rust 测试（子进程**只往 stderr 写**再 `exit 3`）
**通过**了。原因是**我第一版模型在 stdout EOF 丢了 sender**，而真代码
`let (tx, rx) = mpsc::channel()` 的 **`tx` 活在函数作用域**（566 行）、线程只拿 clone（570 行），
channel **永不 disconnect**、那一支**到不了**；改对生命周期后：dropped→`stdout closed` 200/200、
kept-alive→`exited early` 200/200，只有与真代码一致的模型能复现。
**留下的是测试不是猜测**：新增 Rust 第 29 项，断言报的是 **"exited early"**、
**并断言不是 "stdout closed"**（那是另一种故障：管道关了但进程还活着，报错会引错方向）；
核过不是空跑（`1>&2` 实测 stdout 0 / stderr 678 字节）。
变异 3 个：MUT2/MUT3 killed；**MUT1 幸存且合理**——那一支到不了，没有输入能走到它，
属第 17 轮记过的"变异幸存三种含义"之**第一种（死代码）**，处理办法不是给不可达分支
硬造测试，而是**在源码写明它为什么到不了**。**未改任何产品行为。**见
`docs/compose/spec/stderr-only-refusal-still-reports-exit-20261017.md`。

**第十七个缺陷的**第三**段闭环（同日，用户真正读到的那一层）**：这条链已连走三轮，
每轮看**用户实际能看到的那一段**——第十七个缺陷修 Core 的拒绝与日志，
其壳侧闭环修壳把 Core 的遗言带进 `CoreStatus.error`，本段看 **`App.vue` 怎么显示它**。
上一轮记为"未测"，**实际比"未测"更糟：是坏的**。`App.vue:114` 用
`<p v-if="status?.error" class="error">{{ status.error }}</p>` 渲染，
而 **`App.vue` 的 `<style>` 里根本没有 `.error` 规则**（实测计数 0），
按浏览器默认值渲染；真 Chromium、420px 设置栏下量到
**水平溢出（scrollWidth 594 vs clientWidth 420）**且**换行折叠**
（`white-space: normal`）。①换行一塌，"原因句+异常行+文件路径"**连成一整段**，
于是上一段特意保留的多行结构**正好白做**（那一轮论证过"原因在 traceback **之前**，
要靠行结构认出来"）；②没有 `overflow-wrap`，`C:\Users\...\store\db.py` 把自己顶出容器。
**性质不是"样式不好看"**：每一环单独看都对，是**上一层为可读性做的功被下一层抹掉**。
修法：加 `.error { … white-space: pre-wrap; overflow-wrap: anywhere; }`，
`anywhere` 与紧邻的 `.connection-error` 已在用的同一味药一致，**未新造一套**；
复测 `scrollWidth == clientWidth`、`white-space: pre-wrap` → `RENDERS_FINE`。
**负对照先跑**（把探针指向删掉规则的 `App.vue`，必须红）。
新增**常驻静态门** `tests/test_core_error_is_readable.py`（2 项）：
一次性探针删掉后什么都不守，故断言**元素仍走 `class="error"`** 且**两条声明都在**。
**变异 5/5 全杀**；**MUT3 第一次幸存又是我的变异写错**——锚点
`overflow-wrap: anywhere; }` 在**上一行 `.connection-error` 里也出现**，
`replace(...,1)` 改的是那一条，`.error` 根本没被碰过，换唯一锚点后即杀
（**与上一段的 MUT2 同类错误：先证明变异真的改变了被测对象**）。见
`docs/compose/spec/viewer-can-read-the-core-startup-error-20261017.md`。

**第十七个缺陷的壳侧闭环（同日）**：上一轮修在 Core，本片查**用户真正看的地方**，
结果比记的更严重——**那句唯一有用的话，壳根本没转给用户**。
改动前 `core_process.rs` 只把 Core 的 stderr `eprintln!` 进壳自己的 stderr，
而给 UI 的 `CoreStatus.error` 只有一个 **`core exited early: 1`**；
解释去了一个用户不会有开着的终端，**上一轮的修法在用户看的地方等于没修**。
修法：有界尾部缓冲（`CORE_TAIL_LINES = 12`），stdout/stderr 两条读线程都写，
三条失败路径都改成 `with_tail(reason, &tail)`；只留尾部并**过滤噪声**
（拒绝是"先打日志再抛异常"，真原因在 traceback **之前**，
不滤掉 `File "..."`/`^^^`/缩进续行就会把那一行挤出去），
且**退出码留在开头**（拼接而非替换）。
`cargo test` **20 项 → 28 项全绿**。变异验证第一次跑出**两个幸存者**：
MUT1（改掉**真正的调用点**、让 `with_tail` 没人调用）幸存——
因为所有测试都**直接调用 `with_tail`**，测的是辅助函数不是接线（"假件与缺陷合谋"），
**修法是补一个走真实 `CoreSupervisor::start()` 的测试**而非再加断言；
MUT2 是**我写错的变异**（`let t = line` 在本规则下是空操作）。
**负对照还抓出一个真 bug**：`t.starts_with("    ")` 中 `t` 已 `trim()` 过，
**被 trim 掉的东西不可能再 starts_with 到**，该规则**永远不成立**，
改成检查未裁剪的 `line`。最终 **5/5 全杀**。
**环境发现**：`shell_cargo_test.py` 在本机**假失败**（`LNK1104` 打不开
`%LOCALAPPDATA%\Temp\lnk*.tmp`、DPAPI 测试 `os error 5`），
**是沙箱不许可写 Temp，不是代码问题**——受限环境里这道门的 FAIL 不算代码证据。
见 `docs/compose/spec/shell-surfaces-core-startup-refusal-20261017.md`。

**第十七个缺陷（同日，从"不能修"里切出的一块"能修"）**：照文档设 `SORA_DB_KEY`，
Core 就开不了机且不说为什么。前三轮都在同一片里绕，但这条**不同类**：
第 23 轮为证明"天真修法危险"做过给明文库配密钥的实验，结论是 `file is not a database`、
起不来——我当时记成"天真修法会怎样"，**它其实是"用户今天照文档做会怎样"**。
`SORA_DB_KEY` 是**写进文档的显式覆盖**（`vault-lock-20260927.md` §162、本文件 §2575），
而**每个已存在的安装都是明文库**（第十六个缺陷：privacy 库不加密）。
两者相交即：设个环境变量，Core 再也起不来，拿到一段无从下手的 traceback，
**暗示的补救方向恰好是反的**（文档让设、实际要取消）。
**这不是那个难问题，是少了一句拒绝。** 修法：`PlaintextDatabaseWithKeyError`
（`store/db.py`，在建引擎**之前**判定：配了密钥 **且** 文件存在 **且** 头是明文），
`store/__init__.py` 同样导出，`app.py` 的 `open_store` 捕获后 `logger.error`
一句操作者可执行的话再抛出。**为什么拒绝而不自动转换**：转换要重写每一页（含 `-wal`），
中断会留下**半加密**的库，比"拒绝启动"难恢复得多——**取消密钥永远可恢复，
撕裂的转换不是**，与 §11.6「错误密钥不创建空库覆盖旧库」同理。
**新增 8 项测试**，其中**邻居用例比拒绝本身更要紧**：无库文件+密钥仍**建出加密库**、
明文+无密钥**照常打开**（老安装零影响）、加密+错误密钥照旧 fail-closed
且**不被误报**成"明文那个错"。**"消息真到人眼前了吗"单独测一条**：
只断言"抛出了异常"不够——异常自带 message，任何只查 message 的断言
都会在**日志调用被删掉时依然全绿**；实测真进程 stdout/stderr 三句都在。
**变异 5/5 全杀**，MUT2/MUT3（过紧守卫）由**邻居用例**抓，
MUT5（删掉日志调用）**恰由那 1 项可见性测试**抓。见
`docs/compose/spec/db-key-on-plaintext-refusal-20261017.md`。

端到端真 Core 8 项全过（含**磁盘 `key_version=2`**、**旧密码被拒**、**新密码通过**）。
全量 pytest **2843 passed**。见
`docs/compose/spec/vault-rekey-entrance-20261017.md`。

### 11.7 实际音频与同一角色对话：进行中（首个链式纵向已验证）

**状态快照（2026-10-10，波次二后）**：链式语音/打断/按键说话已闭；
E8 口型与 speaking 生命周期已闭（播放层包络驱动 + 渲染器 max 合并，
零 Core 改动，appearance e2e 11 步）。仍开放：真实 ASR 听写/试听九步
人工清单（H5）、真机目视确认、真 viseme（未立项）。

**同日增量（2026-07-20；真实 ASR 的机器那半已验，人工那半仍开放）**：上面挂着的「真实 ASR
听写」一直只有人工清单这一种验法，因为没有任何真实转写读数。今天用**用户本机已配置的 ASR
provider**（api.siliconflow.cn / XingChenAGI-XingChenGSR-V1.0）跑了一次真链路：语料是**真实中文
语音**（`dist/mimo-tts-eval/*.wav`，TTS 评测留下的五段），原文在 `mimo_tts_eval.CASES` 里，所以
能逐字比。

```text
cd core
uv run python scripts/verify_asr_provider.py --json-out dist/asr-provider-20260720.json
  5 个用例全部拿到非空转写，requests=5（真的发出去了，不是本地假响应）
  逐字相似度（difflib 字符级）：0.8 / 0.8533 / 1.0（逐字命中）/ 0.6087 / 0.9032
  合计 0.833；exact 1/5；时延 1.2–2.8 s
  ASR_PROVIDER_OK
```

要点：**通路**已证（鉴权、multipart 形状、响应解析都对，5 个请求真的出去了）；**质量**在
干净 TTS 音频上约 0.83 字符相似度（数字那条逐字命中，最弱的是含人名那条——它把「阿策，冰糖是你
给我选的声音」改述成了「他选的冰糖，是你给我挑的」）。**真人麦克风音频（噪声、距离、房间）
仍然未测**，九步人工清单也仍开放；这一段只把「机器那半」从未验变成已验。见
`docs/compose/spec/real-asr-provider-20260720.md`。

**依赖**：11.2 的取消/owner 与 11.6 的锁定/keyring；沿用历史 MiMo 合成适配器。
**入口**：用户配置并试听 -> 按键录音 -> ASR -> 同一 Core 对话 -> 分句合成队列 ->
音频传送与壳内唯一 owner 播放；未配置时保持文字，disabled 状态如实反馈。

**当前增量（2026-09-27）**：链式路线首个纵向已验证——`core/src/sora/ports/
voice.py` 新增 `OpenAICompatibleRecognizer`（whisper 风格 /audio/transcriptions
multipart 适配器，transport 可注入；`SORA_ASR_API_KEY/BASE_URL/MODEL/LANGUAGE`
配置，未配置如实 disabled）与 `build_recognizer()/transcribe_or_decline()`；
分句合成 `split_into_utterances()` + `speak_utterance_queue()`（短句合并至
80 字、逐段 utterance_id、单段失败不拖垮其余）；IPC 新增 `voice.transcribe`
与 `voice.speak` 的 `queue:true` 分段模式；provider 状态新增 `asr`。壳侧：
`AudioProbe` 录音能力升格为 `useCompanion` 的按键说话（`startTalk/
stopTalkAndSend/cancelTalk`），转写结果走既有 `sendChat()` 同一对话路径；
`speak.ts` 改为单一 utterance 队列（`appendUtterance/clearUtterances`），
自动朗读逐消息排队播放、新回合/取消统一清队；ChatPane 增加说话按钮。
**打断联动（第二增量）**：「停止回应」先 `stopSpeaking()` 再
`conversation.cancel`——打断运行即打断语音；utterance 队列引入代际令牌
（queueToken），新回合/清队使旧队列在段间让位，保证「后到的旧 utterance
数据不再播放」；生成层边界如实记录（MiMo 整段返回，取消的是未播放段，
非网络请求）。真实 ASR 听写/试听按切片 [S7] 九步人工清单执行后方可验收；
离线 contract 测试 9 项见 `docs/compose/spec/chained-voice-20260927.md`；
`shell_build.py` 与 `e2e_memory.py`（8 步）通过。

**当前增量（2026-10-10；E8 口型与 speaking 生命周期，波次二批 3）**：
音频播放第一次驱动口型——`speak.ts` 以 AudioContext + AnalyserNode 取
RMS 包络（`computeLipLevel` 纯函数：attack 快 release 慢），并成为
「她在说话」的单一可信源（`onSpeakingChange/isSpeaking`：至少一段已
开始且队列未清；合成中/streaming 不算，段间 gap 算）。`AvatarStage`
订阅两源灌进渲染器；两个渲染器的 `update/draw` 改 **max 合并**——
Core 语义 `lip_sync` 与播放层电平互不压掉（静默认只发生在两源皆静时）。
零 Core 改动（协议、PresentationState 未动——播放事实的 owner 在壳，
符合「Core 只发语义 Presentation」）。e2e：appearance 升至 11 步
（包络数学 + 真实 PCM 播放的生命周期 + max 合并源 pin）；变异反打
如实记录一次未红（删单条 fall 路径被 rAF 兜底路径救——双路径冗余是
设计属性，双删后红）。五旅程 e2e、cargo test 18、shell_build 全绿。
真 viseme、真机目视确认、自动播放策略真实拦截路径未做（H 类边界）。
详见 `lip-sync-speaking-lifecycle-20261010.md`。

**验收**：实际主窗/浮窗可听到最终回复且文本一致；打断、遗忘、锁定和断线清空播放，
迟到音频不复播，重连不双播，设备拔插可恢复；记录首音与取消延迟。
真实 ASR/TTS profile 与原生播放器分别验收；整段 MiMo 返回不能标作流式接口，
已有 WAV 报告不能代替队列/播放检查；VAD/全双工/Omni 继续按独立扩展范围处理。

### 11.8 实际形象、窗口迁移与安静共处：进行中（共同注意/共处事实层纵向已验证）

**状态快照（2026-10-10，波次二后）**：共同注意/共处/SharedActivity 事实层
已闭；E9 已闭（shared.activity 五命令接通 IPC 与壳面、共同注意高亮条与
贡献步进进度，e2e 八步；范围判定见切片 [S1]）。仍开放：真实资产口型、
干净机多窗实测（H1/H3）、指涉链解析（未立项）、真模型阅读位置（F1）。

**依赖**：11.2 的语义 Presentation；口型与 speaking 生命周期依赖 11.7。
**入口**：在 AvatarRenderer 实现 Cubism adapter，加载许可明确的真实模型，
绑定倾听/思考/说话、表情、动作与口型；主窗/浮窗共享 primary body lease 与共同注意状态。

**当前增量（2026-09-27）**：Cubism 渲染器（`shell/src/avatar/cubismRenderer.ts`，
独角兽模型）与主/浮窗 body lease（切换/穿透/置顶/隐藏、失败回滚、双窗共用
同一 Core 会话）此前已可用；本片落地共同注意与安静共处事实层——migration
`0029_joint_attention_copresence`（当前迁移计划 29 个迁移项）、
`core/src/sora/application/copresence.py` 的 `JointAttentionStore`（propose →
awaiting_ack；进入 jointly_attending 的唯一路径是 `commit_joint_ack` 提交
evidence，弱情境信号显式拒绝，target_type 封闭集合）与 `CoPresenceStore`
（focus/ambient/shared_break/sleep_timer，单 active 会话，退出无负面记录）；
**SharedActivityState 已接入**（migration 0030 静态迁移 + `SharedActivityStore`）：
单行双参与者进度（user_step/companion_step/shared_progress）、贡献记录
谁/基于哪个 artifact revision/是否被对方确认、开始必须绑 `jointly_attending`
会话、暂停保留 `waiting_on` 且暂停期间拒绝贡献（spec 第 5 节 +
`tests/test_shared_activity.py` 6 项 + IPC 共处流程 WS 测试）；
`initiative.arbitrate` 在 focus 共处时强制延迟主动候选（Core 决策，壳不能
覆盖）。真实资产口型与干净机多窗实测仍开放。

**当前增量（2026-10-10；E9 共同注意高亮与共同活动进度，波次二批 3）**：
SharedActivityStore 首次接到 IPC 与壳面——协议 +5 命令
（`shared.activity.*`，generate_protocol + drift 门绿）、`CoreContext`
新槽与 app 装配、store 扩展 resume（paused→active，终态仍 fail-closed）
与 `list_active`；壳 `CoPresencePanel` 增共同注意高亮条（`jointly_attending`
才渲染，无会话不渲染有负 pin）与「一起做的事」区（发起/记一步/暂停
waiting_on/继续）。**范围判定（授权代做，理由在切片 [S1]）**：共同阅读
进度 = 贡献步进，离线档她的一侧如实显示「等待她（需要模型）」，不虚构
阅读位置（真模型阅读位置归 F1）；「Referential Act 高亮」收窄为共同注意
对象高亮（指涉链解析是研究课题，未立项）。Core WS 测试 3 项 + 新 e2e
`copresence-shared.e2e.mjs` 8 步（已入 perf_all 为第 25 个成员）。
全量 pytest 1852/9/3、eval_all 827、perf_all 完整档 25 步全绿。
详见 `referential-highlight-shared-reading-20261010.md`。

**验收**：打包后资源可加载，窗口切换不出现第二身体或第二音频 owner；
拖动、缩放、命中、点击穿透和隐藏停渲染在 Windows 实测；缺资产有明确降级。
用户分享对象、共写内容和安静共处有真实入口，共同注意证据决定是否形成共同经历。
资产授权与 adapter 实现分别记录，不能把全部缺口归因于等待模型文件。

**当前增量（2026-07-20；P-35「P-06 的原生那一半第一次有真机读数」）**：P-06 的原生层
一直挂着「需要真机」——而这台机器**就是**真机（Windows 11 + 打包后的 exe + 真桌面）。
新脚本 scripts/native_selfcheck.ps1（启动打包后的 exe、读它自己窗口的 Win32 样式位、只截
浮窗那块矩形）+ scripts/native_float_drive.mjs（用 WebView2 的 DevTools 协议在应用自己的
网页里调 toggle_float_window 把浮窗叫出来）。量到：置顶 ✓、无标题栏 ✓、透明 ✓、body 切换
✓，但 **skipTaskbar 没生效**（EXSTYLE 0x40118 = WS_EX_APPWINDOW，桌面伴侣在任务栏上留了
一个按钮，而配置写着 skipTaskbar: true）。修法的两处真相：Tauri 的 set_skip_taskbar(true)
**一点用都没有**（读回 ex 不变；Tauri 没有 getter，只能直接读扩展样式核对）→ 改成自己动
那两位；且浮窗**显示之后**平台会按默认算回来 → 在显示之后与置顶之后各再按一次。修后真机
读数：浮窗隐藏与显示时都是 0x198 = TOPMOST + TOOLWINDOW。门禁 cargo test 57（+2 源码形状
断言）。**未证明**：拖动、点击穿透开启后的那一档、干净机/其它缩放/多屏、艺术验收。详见
[native-float-measured](../compose/spec/native-float-measured-20260720.md)。

**再补一段（P-52，2026-07-21 凌晨）**：「她想知道的事」在**真浏览器里**被看见了 ✓——旅程改跑
调模型的那一步（故事类 ✓），历史的措辞断言与种类无关 ✓，最后断言卡上出现「还想知道」 ✓✓。
inner-space 旅程 17 步 ✓。**顺带记一笔**：前几轮它「跑不完」是我自己同时开了好几个后台旅程
在抢机器 ✓（教训 ✓）。

**再补一段（P-50，2026-07-20 夜）**：她的好奇心终于有了**真的来源** ✓——读完一份被授权的材料
之后，她若还剩一个问题没弄明白，就**把那一句问出来** ✓（挂在**这份材料**上 ✓；**不知道就说
不知道** ✓，不许补一个像样的问题 ✓）。提示词里那两行就是全部纪律 ✓。清单（读面）下一片 ✓
（从阅读产物里派生 ✓，Core 侧 ✓）。详见 [her-world §5](../compose/spec/her-world-20260720.md)。

**再补一段（P-49，2026-07-20 夜）**：「她的世界」**能长出来的那一半**——规格 §2 的六样内在状态
里，一半不需要模型：「未完成的想法」（她的半截稿 ✓）与「当前关注」✓（她自己的目标 + 她自己
项目的下一步 ✓）。聊天栏里一张卡「她现在在忙这些」✓（**她写下的字** ✓；她没在忙时卡不出现
✓；换视图会重读 ✓）。另一半（好奇心队列／创作冲动）**需要模型，也需要材料登记表**（还不存在
✗）——边界已写下来：她的想法只能来自**她自己做过的事、她读过的东西、和你说过的** ✓，「我不知道」
是合法答案 ✓。详见 [her-world](../compose/spec/her-world-20260720.md)。

**再补一段（P-48，2026-07-20 夜）**：最后一段也跑通了——她的回话里带一句「我先记一下」✓ →
变成**她的一件心事** ✓（捕捉读的是她说的 ✓）→ 心跳把它提成一句「我有一句想跟你说」（**不带正文**
✓）→ 你接受 ✓ → **她在对话里说出口** ✓✓。这是「把她当人」这条线的**闭环** ✓。门禁：inner-space
旅程 16 步 ✓。详见 [inner-voice §9](../compose/spec/inner-voice-20261020.md)。

**再补一段（P-47，2026-07-20 夜）**：那条链**在真浏览器里跑通了**——给旅程配一个**本地模型
替身**（把她那个步骤的调用拖慢 ✓，让用户的消息落在她写到一半的时候 ✓）→ 她的稿子进抽屉 ✓ →
卡片上标着「还没写完」 ✓。新旅程 15 步 ✓ 并**登记进 perf_all** ✓（不登记的旅程会烂掉 ✓）。
详见 [inner-voice §8](../compose/spec/inner-voice-20261020.md)。

**再补一段（P-46，2026-07-20 夜）**：把 P-38 那条链接在**她自己的一个真步骤**上验到——一个
actor="companion" 的步骤（带一个真实来源）写着写着她**被抢断**（用户开口 → 让出优先级，
§7）→ 稿子进了**她的**抽屉 ✓ 且**带着它来自哪一步** ✓（所以能被遮蔽 ✓）。之前只有源码形状
的断言，而上一轮那条链测试的夹具是**用户**的步骤（它的稿子本来就不该进她的抽屉 ✓）→ 她
的那一半从没被真的验过 ✓。门禁 +1 项。详见
[inner-voice §6](../compose/spec/inner-voice-20261020.md)。

**再补一段（P-45，2026-07-20 夜）**：把「她心里话」这条链**放到真浏览器里**——壳在一个步骤
走到终态时重读她的私密空间（之前只在连上与回信后重读 → 抽屉会显示过时状态）；浏览器旅程
（life-project，15 步）加一步：WS 直发一个**没有来源**的她自己的步骤 → Core 拒绝 ✓，她的
抽屉仍然空 ✓。**量到的边界**：「被拒的草稿进她抽屉」这条路径在浏览器里**够不着**（拒绝发生在
派发之前 → 没有草稿可留）；真正会留下草稿的是**另一种拒绝**（文本回来时授权已失效），需要
**一个慢到授权能在它下面失效的模型**（离线模型秒回 ✓ 赛跑赢不了 ✓）——**一件已知的、还没做的
活**。详见 [inner-voice §10](../compose/spec/inner-voice-20261020.md)。

**再补一段（P-44，2026-07-20 夜）**：她提的那句**不能是一段没写完的稿子**——P-40 的
producer 会提任何私密条目（包括 kind="draft"），但半截稿不能被当成她说出口的话（§4.2），
于是那条提议是**永远兑现不了的空头**。现在 producer **跳过草稿** ✓。同时把整条链**在 Core 层
跑通**（一步没成 → 她的私密空间（用户自己的稿子不进）→ 草稿不被提 → 她能说的才被提 → 你
接受 → 她在对话里说出口）。门禁 +2 项。详见
[inner-voice §9](../compose/spec/inner-voice-20261020.md)。

**再补一段（P-43，2026-07-20 夜）**：遮蔽要**看得见**——P-42 的遮蔽让内容变成空字符串，
卡片会渲染成一行空白（空白读起来是「她没什么可说」，而真相是「那一句读不出来了」），而且
**共享的那一半没有遮蔽**（她放出来的那份成了绕过规则的路子）。现在：卡片对被遮蔽的那条显示
「那句已经不能看了」（两个列表 ✓），共享的一半也走同一套遮蔽 ✓。门禁 +2 项。详见
[her-unfinished-drafts §5](../compose/spec/her-unfinished-drafts-20260720.md)。

**再补一段（P-42，2026-07-20 夜）**：她的半截稿也要能被忘掉——P-38 那份**抄本**与步骤的
checkpoint 之间**缺一条链接**，所以「来源被忘掉」对它无效（用户忘掉一件事，她抽屉里那份稿子
还在）。迁移 0051（inner_thoughts.source_step_id ✓）补上链接，读面**遮蔽**（来源没了就读不
出来，与 checkpoint 的读面同一条规则；步骤读不到则 fail-closed）。门禁
tests/test_inner_draft_forgotten.py（3 项）。详见
[her-unfinished-drafts §5](../compose/spec/her-unfinished-drafts-20260720.md)。

**再补一段（P-40，2026-07-20 夜）**：规格 §6 的「自我分享」那一半——**她有一句想跟你说**。
新增一个 producer（心跳的**登记表**里加一条）：读她的私密空间、挑**她压得最久**的那条、提
一条 inner_share 提议（**载荷只有 id，理由只有「我有一句想跟你说」**——正文仍只从那道闸
出来）；壳侧「接受」时**先分享、再落定**，于是她在对话里说出口。六道检查（relevance /
timing / share_policy / privacy / user_burden / truthfulness）分给各处已有的闸。门禁
tests/test_inner_share_proposal.py（5 项）。**未做**：没有「她压了多久」的时间闸；被拒的
那件事不会再提（产品决定）；这条提议是给用户的——她的私密内容仍进不了她的提示。详见
[she-wants-to-say](../compose/spec/she-wants-to-say-20260720.md)。

**再补一段（P-39，2026-07-20 夜）**：私密空间**会广播**——她在 A 窗口点「现在说」，B
窗口的卡也必须跟着变（否则两个窗口对同一件事的答案不一样）。Core 在分享/收回后广播
inner.state（两份名单），壳收到就重读。门禁 tests/test_inner_broadcast.py（3 项）。

**再补一段（P-38，2026-07-20 夜）**：她的内心生活不再稀薄——**一次没成的尝试也是她的
东西**。Core 早把「被拒的稿子」「超时截断的半截」留在 checkpoint 里（排查用的列，不进她的
私密空间），规格 §3 说她的私密空间放「她对自己活动的草稿」→ 现在她的步骤以 checkpoint 收场
时，在**同一事务**里写进她的私密空间一条（kind="draft"，正文是**她的原文**，整行 ≤ 200 字）。
三条纪律：**必须是她写的**（actor=companion，规格 §9 的后门规则）、**不替她多说**（只加事实
说明）、**没写完的稿子不进对话**（规格 §4.2：截断的半截不当作成品喂回模型；分享动作对
kind="draft" 拒绝，卡片显示「还没写完」）。门禁 tests/test_unfinished_draft_thought.py（6 项）。
**未做**：规格 §2 那一整套（private_focus / curiosity_queue / creative_impulse）仍未建；这些
字**进不了她的提示**（提示要发去云端），所以目前只对用户可见。详见
[her-unfinished-drafts](../compose/spec/her-unfinished-drafts-20260720.md)。

**同片第二段（P-36，2026-07-20 夜）**：把剩下两项原生行为一次量完。**穿透**：EXSTYLE
出现 WS_EX_TRANSPARENT ✓，且在浮窗正中的命中测试从「返回浮窗」变成「返回它后面的
窗口」→ 点击真的落到后面 ✓；顺带量出**第二个真缺陷**——开穿透会把扩展样式整个换掉
（0x198 → 0xC0138，TOOLWINDOW 没了、APPWINDOW 又回来），修法同源：开穿透后把任务栏那
两位再按一次（只动那两位），修后 0x801B8 ✓。**拖动**：合成输入落在拖动柄上 ✓、指针
事件到达页面（isTrusted=true ✓）、平台接受 start_dragging ✓，**但窗口没跟着走**——
原因是**测量方法**（P-59 把它量清楚了：合成的移动事件**驱动不了** Win32 的标题拖动循环——
连**平台自己那条消息**也一样；而光标本身是动的、页面是收到事件的、平台是接受拖动请求的），
所以「跟手」那一格**要人用手拖一次**。门禁 cargo test 57。详见
[native-float-measured §8](../compose/spec/native-float-measured-20260720.md)。

**同片第三段（P-37，2026-07-20 夜）**：把探针固化成**能当门禁用的原生自检**
（scripts/native_selfcheck.ps1）：逐项 PASS/FAIL，**任何一项失败就非零退出**，14 项全过。
检查项覆盖探针自身可信（DPI 感知/窗口找到——「什么都没量到」不许报 PASS）、外框尺寸==
配置尺寸（无边框的代理）、常驻置顶、不占任务栏、body 切换、命中测试（**打在拖动柄上**，
浮窗中心可能是透明空洞）、指针事件到达页面＋平台接受拖动、穿透位＋**点击真的落到浮窗
后面**。**仍不能自动测的一格**：窗口跟不跟手（P-59 量过：合成移动驱动不了标题拖动循环，
连平台自己那条消息也一样）——脚本在
日志里写明，**要人用手拖一次**。详见
[native-float-measured §9](../compose/spec/native-float-measured-20260720.md)。

### 11.9 有证据的成长与长期保留：进行中（身份版本化纵向已验证）

**同日第五片（把四轮的"判断"变成一道门）**：那条根因（**用与时间无关的第二键决定平局**）
已逐个判过四处，**但结论只活在散文里——第五处会静悄悄地来**。于是把形状写成谓词：
*按时间列排序、再用一个与时间无关的列破平局*。**扫出 6 处，其中
`presence/agenda.py:131` 是手工扫描漏掉的新站点**（`LIMIT :lim`、`_VIEW_LIMIT = 50`
的**有界列表**；调用方 `for row in steps:` **按集合迭代不按下标取**，
故平局只决定上限边界上哪几条同等有效的步骤进得来，**低严重性**）。
**把四轮的严重性规则也写进门**（**只问一件事**：能不能有两行共用平局键、
且语句会不会对挑中的那行动手），6 处各带实测理由登记。
**门自己也有洞——负对照抓出来的**：第一版就红在
`predicate missed the concatenated form`，**根因是我只从 `ast.Constant` 出发折叠，
而 `"a"+"b"+"c"` 能折叠的是外层 `BinOp`**——**与第三片同型错误**；
修法是遍历所有候选节点类型。**并种一个真违规证明门有牙**：种进 `agenda.py`
→ 基线绿、种后红并点名 `agenda.py:258`、拔掉恢复且**文件逐字节一致**
（`PLANTED_OFFENDER_CAUGHT`）；**我第一次自检也错了**（硬编码行号 259、实际 258
导致误报"门很弱"）——改的是我的检查方式而非迁就门。
**未做**：没改产品代码；**没给表加唯一约束**（产品决策）；**静态谓词挡不住运行期拼出的列名**；
**清单的安全理由会随写入语义变化而过期而门不会自己发现**——真正的护栏仍是
**每表一行不变量应由 schema 保证**。见
`docs/compose/spec/order-by-tiebreak-sweep-20261017.md`。

**同日第四片（把上一片"没判定"的那两处判掉：又是防御性代码）**：上一片扫出 3 处
非单调平局键、判掉 1 处，`capability/skills.py:302,429` 以"在并发写入者地盘"为由**没判定**。
**"没判定"不是结论**——回去判：该文件 `git log` 显示**已提交、非正在编辑**，
**读取不冲突，之前的推迟是过度保守**。两处同形：
`WHERE name = :n ORDER BY created_at, capability_id LIMIT 1`。
**看起来像活的缺陷**：`name TEXT NOT NULL` **无唯一约束**，主键 `capability_id` 是 **uuid**，
平局时由随机 uuid 决定；`register_capability()`（plain INSERT）三次 → **3 行同名**、
**其中两行 `created_at` 完全相同**。**量概率不取单样本**（40 次）：
**前两名撞 tick 5/40 = 12%，5 次全部由 uuid 决定赢家**；**受控两行实验**证明
**证据撤回落到了哪一行跟着 uuid 走、而不是跟着用户改的是哪个技能走**。
**但产品路径不产生第二行**：docstring（270-275）写明必须 **re-pointed instead of
re-inserted**，**实测生产入口**（`skill_files.py:280` → `upsert_skill_capability`）
**连存 4 次 → 始终同一 `capability_id`、`created` 只有第一次 True、最终 1 行**，
故 find-by-name **只有单一候选**；能造重复行的 `register_capability()` **无任何生产调用者**
（**与第三片 `public_export` 同型**）。**故 DEFENSIVE，非活动缺陷，未改产品代码。**
留 4 项测试；**第一版两项变异又幸存，但这次先问为什么**——把三种 SQL 变体在两种状态下对撞，
**证明 MUT1 是真的 no-op（一行时任何 ORDER BY 都返回那行）、MUT2 是零覆盖（需两行）**，
补一项驱动真实入口且两行的测试后 **2/2 全杀**；写该项时**我第一版断言写错**
（断言真实行保持 enabled，实际两行都 disabled **但原因不同**），
改的是**断言与事实一致**而非删掉断言。**未做**：不给 `name` 加唯一约束
（**会改生产写入语义、是产品决策**）；**12% 是本机时钟分辨率下的读数**（换机器会变），
只证明"平局可达"不是"线上发生率"。见
`docs/compose/spec/skill-name-uniqueness-invariant-20261017.md`。

**同日第三片（一个负结果：扫描器说三处有问题，实测一处都不成立）**：
`inner_life.py:139` 修过的那个真缺陷——**用与时间无关的第二键决定平局，赢家就是随机的**，
两侧行代表相反决定（share/hide）时就是 **50/50 的隐私泄漏**（注释实测约**三次跑一次**）——
**根因是通用的**，于是全树扫 `ORDER BY ... LIMIT 1`/"latest"，命中 5 处、**3 处**平局键非单调。
`cognition/store.py:829`（`ORDER BY updated_at DESC, id ASC`）最像：`id` 是
**uuid 文本主键**，`id ASC` 是随机串字典序，且**方向与 `updated_at DESC` 打架**；
实测平局时**确实由 uuid 决定**，同形。**但我两次实测都是自己写错的**：
①调用缺 `source_evidence_id` 抛 `TypeError` 得到 **0 行**，探针却打印"写路径保证一行"——
**结论与自己的数据矛盾**；②补参数后 `retract_assertion` 抛同样的错、第 2 步没跑，我又读出一个结论。
**第三次驱动真实 API 走完整生命周期才对**：**同一事实重复 upsert 三次 → 始终 1 行**
（**原地更新**不是追加）、撤回挑对行、**撤回后重写不产生新 active 行**。
**故正常操作下 active 至多一行，那条平局键永远没有歧义赢家——是防御性代码，不是活动缺陷**
（`(subject,predicate,object)` 只有非唯一索引，历史/恢复库可能带平局）。
**结论：扫描器命中≠缺陷；先量严重性再报。未改任何产品代码。**
留在 `tests/test_assertion_retract_determinism.py` 的 4 项**第一版是假的**：
**变异验证 3/3 全部幸存**，因为**我的测试自己重写 SQL 查询、从没运行生产的 statement**
（同 §6.148 那次）——**重写成驱动真实 `retract_assertion` 后 3/3 全杀**，
各由为它而写的那一项杀死。**未做**：`capability/skills.py` 两处在并发写入者地盘未判定；
未测并发写入同 tick 双 active；**未走真实备份恢复路径**造历史平局。见
`docs/compose/spec/assertion-tiebreak-is-defensive-20261017.md`。

**同日第二片（把"静态门是唯一屏障"这件事量出来）**：§11.9 写着 `public_export()`
是 inner 内容离开 inner 层的**唯一**路径，实测它**在整个生产树里没有任何调用者**——
好的一面是没代码能从这漏出去，坏的一面是**也没代码能经过它**。该问的是
"将来有人从别的层读 inner，会不会绕过这道闸"。**先量谁在读**：`inner_thoughts`
全树 7 处、其中**只有一处读 `content`**（`inner_life.py:121`，就在 `public_export` 内部），
故"prompt/persona 层结构性读不到"**在今天成立**。**再拿真谓词试五种绕法**：
它是**字符串匹配**（`assert "inner_thoughts" not in source`），
**H1 运行期拼表名 → MISSED**、H2 别名后调用 → CAUGHT、H3 JOIN → CAUGHT、
**H4 getattr 间接 → MISSED**、H5 `SELECT *` → CAUGHT（3/5）。
**关键一步是问严重性而不是直接报缺陷**：洞存在≠有害，先问"静态门是不是唯一的墙"。
实测从**非 inner 模块**运行期拼表名——**明文读到了**（`secret leaked: True`），
一个共享 `state.db`、**没有视图/触发器/分层库**，**故静态门就是唯一的墙、洞是真问题**；
**但同时**全树扫过**今天零个**此类站点——是**面向未来的弱点**不是**活的缺陷**，
两者必须分开说。**修法：把"完整名字"换成"折叠后匹配"**——根因不是某个字符串，
是**匹配发生在折叠之前**（`getattr(inner, "public_" + "export")` 的 arg1 是
**BinOp 不是 Constant**）。**这里我自己犯的错由负对照抓出**：第一版负对照**没过**，
原因**正是那个 BinOp——我写的谓词和我试图堵的洞是同一个形状**。
**光靠推理不够，把洞种进真树**：4 种漏法种进非 inner 模块，**L1 拼接 CAUGHT、
L2 f-string MISSED（新洞，推理没找到它）**、L3/L4 getattr CAUGHT——
`f"…inner_{t}"` 折叠后只剩常量部分、**完整名字永不出现**；同病还有 `.format`
且**更隐蔽**（模板在 `fn.value` **接收者**里、不在参数里）。修法：f-string 含占位符
且字面量出现 `inner_` 前缀即违规；`.format` 折叠**接收者**。
**结果 L1–L5 五种全部 CAUGHT**（种前干净、种后红、拔掉恢复）；**另一侧也证**：
负对照断言**正常代码不报**（直接调用、`SELECT * FROM messages`、`f"…id={i}"`、
`"value={}".format(x)`、变量名恰好叫 `inner_state`），种进真树后**全树仍绿**＝**零误报**。
`tests/test_inner_privacy.py` 6→**9 项**。**未做**：**没改产品代码**；
**`public_export` 仍无调用者**（"分享一条内心想法"这个**功能**依然没接线，是产品决策）；
**静态门仍挡不住**动态 SQL 里的变量，真正的墙应在运行期（分层库/视图/列权限）、
属架构改动未立项。见 `docs/compose/spec/inner-privacy-scan-hardening-20261017.md`。

**当前增量（2026-10-10 晚；H3 记忆围栏输出侧清洗，Hermes 借鉴第一片）**：
注入标签成为系统保留字——`sora.cognition.fence.sanitize_injected_fences`
（成对块/残缺标签/System note 同形 → 可见占位）接入用户消息入口、
assistant 流持久化、history/snapshot 读侧防御四处；壳 `security/fence.ts`
在 delta/message 两分支独立防御（Core 回归时 UI 仍是干净面）。动机：
E6 把用户原话 `q` 注进 prompt 后，输出侧此前无人防守——用户引用注入
格式或模型模仿格式都不再能以原形进入证据库/历史/渲染面。单元 7 +
集成 1 + memory e2e 13 步（含全链伪造围栏与壳独立驱动两步）；变异
M1/M2/M3 全红证。全量 pytest 1887/10/3、eval_all OK。详见
`memory-fence-output-sanitize-20261010.md`（调研背景：
`hermes-borrowing-survey-20261010.md` §H3）。


**状态快照（2026-10-10，波次二后）**：身份版本化/private inner 出站门/
归档恢复已闭；E6 证据引用注入已闭（q 引文 + 预算感知截断，LIFE-04
回归当场抓回）；E10 跨日成长脚本化场景已闭。仍开放：F1 真模型预算
路径（q 的真实引用效果验证归它）、真实跨日使用（H1）、30/90 天仿真
（11.10）。

**依赖**：11.3-11.6 的经历、提交、生活与隐私边界。
**入口**：从真实项目/工具结果产生 Reflection、观点修订、Skill trial、Care 跟进与身份演化建议，
让下一次相关互动使用可解释策略；区分 private inner、creative 与 public knowledge，接入保留/容量管理。

**当前增量（2026-09-27）**：身份演化首个纵向——`IdentityEvolutionStore` 新增
`history()`（版本时间线，LEFT JOIN drift 记录漂移证据）、`compare()`（任意两版的
词元 diff + 漂移关联）与 `revert()`（**追加式回退**：复制目标版 stance 成新版本
并记录 revert 备注，历史永不删除）；IPC 新增 `identity.history/compare/revert`
（bad payload 返回 `identity_error` 不杀连接），协议 TS 已生成。Skill 边界回归：
disabled/deprecated 能力与置信度低于阈值（失败 trial 0.65→0.45→0.25）都停止
`claim_can_do`。WS 级测试 + store 测试 9 项见
`tests/test_identity_evolution.py`。**private inner 出站门已由测试固定**：
`public_export()` 是 inner 内容离开 inner 层的唯一路径，要求 visibility=shared
且**最新** share decision 为 share（share→hide 后旧的同意不会复活；直接改列
无 decision 也出不去）；`tests/test_inner_privacy.py` 6 项含 stale-consent
探针与 core/src 全树 allowlist 静态扫描（prompt/persona 层结构性不可能读到
inner 思绪）。**SharedActivityState 已落地**（11.8 事实层，migration 0030）：
`SharedActivityStore` 单行双参与者进度、贡献记录谁/基于哪个版本/是否被确认、
开始必须绑 `jointly_attending` 会话、暂停保留 `waiting_on`（`tests/test_
shared_activity.py` 6 项 + IPC 共处流程 WS 测试）。**rekey 已落地**（11.6，
spec 第 9 节）：`Vault.rekey_password()` 重包同一 VMK（key_version+1、旧密码
即失效、对象与派生 DEK 不动，`tests/test_rekey_and_restore.py`）。**归档恢复
已落地**（11.9）：`RetentionStore.restore_archived()/archived()` 把容量归档的
反思恢复为 active 且审计线不断（同文件 2 项）。11.10 本地可准备项盘点见
`docs/compose/spec/release-readiness-20260927.md`（[A] 可执行 / [B] 有差距 /
[C] 需外部条件）。SharedActivity 的 Referential Act 高亮、
共同阅读进度已由 E9 闭（2026-10-10，见 11.8 节增量）；跨日成长场景已由
E10 闭（2026-10-10）：`scripts/scenario_cross_day.py` 14 步四域时间线
（建立→跨日演化→遗忘/保留）+ pytest 烟测防化石，真人多日归 H1、
30/90 天仿真归 11.10。详见 `cross-day-growth-scenario-20261010.md`。

**当前增量（2026-10-04；C3-b，未纳入提交基线）**：一步的成功第一次成为**可审的**观察。
先写审计切片 `c3-reflection-audit-20261004.md`（按出口逐个查，给 file:line），
再按它动手做 `c3-step-outcome-review-20261004.md`：`ActivityStepService` 的三个终态出口
收敛成单一 `_announce = publish + observe`（结构上防"新出口漏接第二个消费者"），
`cognition/step_outcome.py` 把 `succeeded` 写成 `provisional` 反思候选，只引用
INV-05 保证存在的产物行；`ReflectionStore.record_candidate_once()` 用
`uuid5(kind:dedupe_key)` 作主键 + `ON CONFLICT(reflection_id) DO NOTHING`，重放不再产
第二条；容量归档的 `archive` 模式改为只统计与只挑选 `status='active'` 的行，
堵住「被遗忘的反思被改写成可恢复」这条路；协议与 IPC 新增 `reflection.candidates` /
`reflection.promote`（应答类型必须是命令名，壳按 `expect` 比对），壳加
`ReflectionReview.vue` 一处入口（空则不渲染，确认失败如实说）。
撞出并修掉的两个真缺陷：`ActivityStepService.__init__` 从未初始化 `_success_observer`
（把 observe 变成必经出口后，全量跑出 56 个失败才现形），以及三处
`logger.*(candidate=…)` 把结构化字段当关键字参数传给 stdlib——只在失败路径上抛
`TypeError`，lint 与成功测试都看不见；已补整类栅栏 `tests/test_logging_api.py`
（AST 扫 `core/src`，带正例对照证明扫描器不空转）。验证：新增
`tests/test_reflection_evidence_wiring.py` 13 项、`test_logging_api.py` 2 项，
三次变异反打各自转红后复原；`life-project.e2e.mjs` 升至 8 步并含真实浏览器里的
"出现候选→点确认→队列清空"；`shell_build.py` 与 ruff 绿。开放：候选只有"确认"没有
"驳回"；步边界仍不校验来源 id 是否真为一行证据（F-4，牵动 20+ 夹具，另开一片）；
prompt 只注入正文不带引用；D4/F1/F2 照旧。
**（这两个开放都已闭，2026-10-05：F-4 由 `226237e` 落门、其 e2e 半片与"驳回"出口由
`c3-reject-exit-20261005.md` 一并收掉——评审面确认/驳回两出齐全，e2e 升至 9 步且
步来源改走真实证据链。prompt 引用注入仍开放，归 F1。）**

**当前增量（2026-10-10；E6 引用注入，波次二批 2）**：记忆事实第一次带
**可引用的来源原话**进模型上下文——`render_memory_fact` 新增 `q` 字段
（来源行原话引文，60 字硬顶 + 预算感知截断），装配处两遍构建：先无引文
定入选集（required policy 预占席位），再按剩余预算为入选事实装引文，
**引文永远不能挤掉自己的事实**（不变式有测试）。第一版固定 60 上限当场
被 LIFE-04 抓出预算回归（stress 175 下关键边界事实被挤出）， stash 对照
证明 HEAD 绿后改预算感知方案；probe 不预占 policy 时 persona 虚占 headroom
的第二个实测缺陷一并修掉（M4 变异固定）。policy 的 q 说明随字段走（无 q
出场不解释 q，LIFE-04 纪律）。端到端实测：用户原话作为锚点出现在下一轮
system prompt。全量 pytest 1849/9/3、eval_all 827 cases 0 failed、
ruff/doc_claims/perf_all --quick 绿。真实模型是否善用 q 引用归 F1（本片
不声称）。详见 `evidence-citation-injection-20261010.md`。

**同批补的保留策略账（2026-10-04 C3-b 第二批）**：按仓规把保留改动开到 50k 行量语句条数与
查询计划，量到归档分支逐行 UPDATE 一次跑 **33,147 条 SQL**、`COUNT WHERE status='active'`
全表扫描、候选查询带 temp B-tree。加迁移 `0036_reflection_archive_index`（只索引活行的部分
索引）并改为「先取目标 id、再按 500 行分块写」→ 77 条，位置不变式（活行正好停在上限、
被遗忘的行状态不动）由 `tests/test_perf_hotpaths.py` 新用例固定。详见该切片 [S6]。

**同日晚：数据根隔离缺陷（归属 §11.6/E2，由 D4 前提检查撞出）**：`--data-dir` 只搬数据库，
Provider 配置（含 DPAPI 密钥文件）仍按 `SORA_DATA_ROOT` 解析，而 `resolve_paths()` 的回退分支
从不读那个变量——两种"隔离启动"各错一半，一次号称离线的验收烟测其实写进了真实用户数据根。
现已让变量参与路径解析、旗标发布变量（两者等价），新增 `tests/test_data_root_isolation.py`
3 例 + 两轮变异反打；`scripts/frozen_smoke.py` 原先拿父进程的机器级状态当期望值，等于把缺陷
写成门禁，已改为在子进程同一数据根下计算期望。重冻后的冻结包两条入口都实测
`六类 Provider disabled` 且库落在指定目录，`FROZEN_SMOKE_OK`。详见
`data-root-isolation-20261004.md`；原生清单 §1.3 的旧读数已就地纠正。


**验收**：策略和身份变化可查证据、比较版本并回退；能力失效后不再声称会做；
private inner 不默认送外部 Provider；用户反馈可修订关怀，来源删除传播到反思/策略/主动意图。
容量压力下保留承诺与必要来源，归档/压缩/清理后可恢复且不破坏追溯；多日场景验证成长与边界。

**当前增量（2026-07-20；P-33「她的心里话：有里，也有面」）**：她的私密空间第一次有
读者。量到两件事：① **方向反了**——捕捉私密话术的调用点一直传的是**用户**的消息，
用户说「我先记一下」被存成**她**的心里话，正是 inner-life §9 点名的「私密空间成为隐藏
用户事实的后门」；② **有里没有面**——§11.6「缺陷十四」早就记下：分享是**只写不读**的
动作，用户决定被忠实记录却不改变任何行为（「门锁着」和「门锁着、而且屋里没人」是两件事）。
修法：捕捉只认她的话且只取那一句；新增 list_shared，**经过 public_export 那道唯一
出口**（候选查询不读 content 列）；inner.list 一次给两半；壳上新增「她心里的话」卡
（她没话说时不出现）。门禁：tests/test_inner_her_voice.py（7 项，两条写入路径各验一遍，
变异反打 2/2 全杀）、tests/test_inner_surface.py（5 项）、ui 旅程 16 步。详见
[inner-voice](../compose/spec/inner-voice-20261020.md)。

**同片补记（2026-07-20；P-34「卡里的名字得是真的」）**：上一片的卡片标题「她还没说的」
是**多说了**——那些句子是**她说过的**（句子里标着「我先记一下」）。P-32 的规矩是
「不要用系统口吻替她说话」，这条是它的延伸：**不要替她多说话**，标题改为「她自己
记下的」/「她已经说过的」。同时「读给我听」现在真的有后果：Core 记录同意后把她那
一句作为**一条她自己的消息**写进当前对话（正文取自 public_export 那道闸，没有模型
参与），她出现在聊天里而不只是卡片里。门禁加两项（分享后对话多一条她的消息；封着
的心事永远进不了对话）。**未做**：她的私密内容仍进不了提示（提示要发去云端，
11.9 与静态门都守着）。详见
[inner-voice §7](../compose/spec/inner-voice-20261020.md)。

### 11.10 发布验收：开放，最后收口

**同日增量（「做完了」不许把目标吞掉，2026-07-20）**：上一轮加的「做完了」（`goal.status` → `completed`）
让**做完的目标从列表里消失**，界面上什么都不说——点完那条就没了，看起来像**被应用吞了**（与「加载气泡」
同类的缺陷：发生了却没有任何痕迹）。现在壳多读一份 `completed` 的目标，在列表下方写一行灰字
「最近做完：…」：做完的目标**离开在办列表**，但**留有记录**。e2e 真跑过（点「做完了」→ 目标离开列表，
「最近做完」出现）。
**同日增量（目标卡片按归属分段，D2 闭合，2026-07-20）**：路线图 2026-10-14 那一片记着「壳侧无 owner
分段 UI」，而前面做的卡片**正是**那个被合并的列表（用户 / 她 / 共同的在一栏里，只靠行首**标记**区分——§3 说的是
「**不能混成一个待办列表**」，标记只是标注不是分开）。现在卡片顶部有 **全部 / 你的 / 她的 / 共同的**
四段：Core 的 `goal.list` 本就支持 `owner=`，这一段让它在**界面上真的能分开**；切段会**重新读**
（带 owner 过滤）而不是前端过滤，四次读每次都带过滤。e2e 真跑过：切到「她的」→ 自己的目标消失。
**同日增量（P-16 的尾巴：钥匙来源进界面，2026-07-20）**：Core 现在把「这次是**哪一把钥匙**打开的库」报进
`vault.status`（新增 `db_key_source`：`vault`/`env`/null），壳在 设置 → 隐私与保险库 说清楚：
「这个库是用 SORA_DB_KEY 那把钥匙加密的，**保险库并没有握着它**」——否则界面上「已加密」是真的，
「保险库握着它」是假的。渲染目前只有静态断言（构造那个场景要「用环境变量加密的库 + 另一把保险库钥匙」，
还要转换 + 重启），这一点已写进切片文档。
**同日增量（P-16 闭合 + 目标可完成/可搁置，2026-07-20）**：① 两把页钥匙（保险库派生 /
`SORA_DB_KEY`）都在且不同时，改问「**哪一把能打开这个文件**」——偏好不是关于文件的事实。能打开的那把赢，
并点名输的那把与后果（「保险库并不保护这个库」）；两把都打不开仍是有名字的拒绝，句中列出所有已配置来源。
这让「先转换、后建保险库、再重启」这条常见序列不再变成拒绝启动。② 目标卡片补 **做完了**（`goal.status` →
`completed`）与 **先放一放**（→ `paused`）：Core 的 §4 词表壳一次没用过，目标因此不能被结束，
成了愿望清单；放一放的目标**仍留在列表**并标「已放一放」（消失会被读成「没了」）。壳现在读四份状态、
展示两份。见 `docs/compose/spec/goal-surface-20261019.md` §4.5–4.6。
**同日增量（目标卡片的布局教训，P-21 的尾巴，2026-07-20）**：把「＋ 设定一个目标」放进常驻卡片后，
**两条 e2e 变红**：memory 旅程点发送按钮被页脚盖住、appearance 的手机端断言「send button must
be above navigation without scrolling」失败。原因不是卡片太高，而是**它站在聊天栏外面**——那一栏
有固定高度，兄弟节点就分掉了一部分，**输入区被挤没了**；把空态压到一行也不够。
现在卡片渲染在**可滚动的对话流里**（`ChatPane` 的 `#top` 插槽），跟着对话滚，占不到输入区的位置；
代价是目标列表要往上滚才看得到。见 `docs/compose/spec/goal-surface-20261019.md` §4.5。
**同日增量（目标面补上「用户自己设定目标」，P-21，2026-07-20）**：上一版目标卡片只能采纳她的提案，
用户没法自己写一条——「目标」于是始终是她的词汇。本片加「＋ 设定一个目标」（标题 + 类型）→
`goal.create`（owner=`user`；Core 的快路径，直接落 `active`、不要求成功条件——那个要求属于候选边），
并把**卡片改为始终渲染**（否则「一个目标都没有」时正是入口最该存在的时刻却够不着）。顺带修掉两个
真问题：① 上一版把 Core 的类型词表记错了（`task/habit` vs 真实的
`value/development/project/activity`），现在按 Core 的词表标并有测试直接从 `life.py` 读阶梯校对；
② 慢的一次读可以盖掉新的一次（采纳触发两次重读），现在每次重读带令牌、只应用最新那次。
旅程 `core/scripts/e2e_goal.py` 7 步 `GOAL_UI_E2E_OK`。见
`docs/compose/spec/goal-surface-20261019.md` §4.5。
**同日增量（QQ 渠道端到端，2026-07-20；该官方适配器于 2026-11-17 整体删除，本段仅存历史）**：当时用本地替身 + 真 Core 走过一条 C2C 私聊链路，真机收发未验收。
**同日增量（目标面：提案/采纳/解释第一次有了窗口，11.5）**：Core 侧的目标生命周期早有，壳一次没用，
所以她的提案**用户看不见**（而没有成功条件的提案不能被采纳 → 看不见=无法被同意），也没人能问
「她在忙什么、为什么是这个」。本片加 `GoalCard.vue`（提议 + 采纳 + 每条目标一个解释）与 Core 侧的
**目标变更广播**（推给所有窗口，实测没有广播时另一个窗口里的提案不出现）。同时修掉三个量出来的问题：
`goal.state` 应答与广播同型导致请求风暴、采纳后状态变 `accepted` 而壳只读 `active` 导致
「点了采纳目标反而消失」、`goal.explain` 不带 id 解释的是「她现在在忙的那个」。见
`docs/compose/spec/goal-surface-20261019.md`。
**同日增量（聊天气泡改成 QQ 那种：没有加载气泡，P-18）**：
用户反馈「我不喜欢那个他回复会加载那种气泡，发了就发了，没发就没发」＋「学习qq那种的」。QQ 的做法是
对话里不留占位气泡、消息说完才出现、等待时只在输入框旁给一行轻提示。本片照此改：`ChatPane` 用
`visibleMessages` 过滤掉仍在流式中的助手行，正文只在有内容时渲染，等待提示挪成输入框旁的
`typing-hint`。同时补上一个此前的不一致：失败原因只活在当次会话（刷新后只剩「未完成」），
现在 `ConversationStore.snapshot()` 会把失败助手消息的 run 错误带进 payload，壳再翻译成中文句子。
旧断言改写而非删除（`model-failure.e2e.mjs`、`test_reply_burst.py`），新增
`test_chat_qq_style_bubble.py`（5）、`test_history_carries_run_error.py`（3）。e2e 全过。见
`docs/compose/spec/qq-style-chat-bubble-20261019.md`。
**同日增量（真机反馈第一轮：模型失败必须可读，超时不再刚好卡死）**：
免安装包实测后，「发消息没反应」被定位为两件事叠在一起——① 一次真实模型调用在 **30.87 s** 超时
（库内 `runs.error=model_provider_timeout`，助手消息 0 字节）；② 失败在界面只剩一个「未完成」和一个
空气泡。直接测量真实配置：冷调用首块 **13.28 s**、120 s 时 **4.59 s**，端点可达、无代理，因此不是断网
而是 **30 s 的读超时不够**。修：`RUN_ERROR_TEXT`（5 个适配器失败码 → 中文，**不**混进 `make_error` 词表）
+ `message.errorText` + 聊天里的 `chat-run-error` 行；适配器默认超时 30 → **60 s**、新增
`SORA_OPENAI_TIMEOUT_S`（1–600 s）、壳白名单 43→44。**未做**自动切离线模型（产品决策）。见
`docs/compose/spec/provider-run-error-visible-20261019.md`。
**依赖**：上述切片完成适用范围的本地验收；构建/升级工具可提前维护。
**入口**：用锁定版本的安装包，从干净 Windows 安装、配置、日常使用、备份、迁移到升级和卸载。

**验收**：

- 干净 Windows x64 普通用户环境，无 Python、中文/空格路径、WebView2 缺失在线/离线分支；主窗/托盘退出与用户数据保留策略实测。
- 旧版真实数据经新的 schema 迁移，覆盖中断、失败回滚、旧二进制拒写新库；11.1 的 `0020` 可提供迁移案例，仍需旧/新冻结包证据，非同 schema 回放。
- 真实双机的加密备份/迁移/恢复、谱系与退役；正式证书信任、实际更新渠道的签名验证、篡改拒绝、下载中断与失败恢复。
- 至少一次跨日实际试用及睡眠/唤醒、资源与数据库增长检查；30/90 天仿真和真人长期使用分别记录时长、负载及限制。

有证书/资产/环境需求的项注明外部条件，同时继续完成本地代码与验证。
自签名流程、隔离安装和分钟级 soak 作为准备证据保留，均不能直接关闭发布门槛。

### 11.11 实时在场与十项差距：本地切片已交付（2026-11-12）

两条并行能力轴的交付状态只在这里维护；两份 forward-plan 只保留范围与依赖顺序。

- **实时在场与表演形态（R0–R8）**：R0 基线 `live-baseline-20261112.md`、R1 流式语音
  `streaming-voice-20261112.md`、R2a `realtime-voice-r2-20261112.md`、R2b
  `voice-vad-r2b-20261112.md`、R3 节奏 `cadence-policies-20261112.md`、R4 观众池
  `audience-pool-20261112.md`、R5a `desktop-actions-20261112.md`、R5b
  `desktop-tools-20261112.md`、R6a `presentation-vocabulary-20261112.md`、R6b
  `stream-overlay-20261112.md`、R7 `programme-20261112.md`、R8 `soak-20261112.md`。
  代码审查汇总见 `code-review-log-20261112.md`（18 个文件、53 条发现）。
- **十项差距（G1–G10）**：逐片的切片文档与门禁读数见
  `gap-implementation-overview-20261112.md` 第 1 节的表。

两条轴的未验与未做项分别写在各自切片文档的诚实清单里；真实 Provider 与安装包验收仍属
§11.10。

## 12. 验证与状态回填

**2026-11-17 增量（删除 QQ 官方机器人适配器，QQ 统一走 SnowLuma）**：用户要求把 QQ 官方渠道
适配删除、改由 SnowLuma 承担。删除 `gateway/adapters/qq_bot.py` 与 `qq_protocol.py`、`QqBotConfig`、
`SORA_QQ_*` 七个配置键及两张生成面（`provider_env_generated.rs` / `providerEnvSchema.generated.ts`
重生成，50 keys），清掉官方专属测试（`test_qq_adapter` / `test_qq_protocol` / `test_qq_inbound_media` /
`test_qq_adapter_read_failures`、`qq_fake_server`）、脚本（`verify_qq_channel`、`e2e_qq_pairing`、
`qq-pairing.e2e.mjs`）与壳端 QQ 身份配对界面；`gatewayErrorText.ts` 收掉 17 条官方专属错误文案。
SnowLuma / OneBot v11 通道与 `Channel` 的 `qq` 标识保留。验证：受影响的 12 个测试文件合跑
**171 passed**，改动文件 ruff 全绿，`SHELL_LINT_OK`、`SHELL_BUILD_OK`、`DOC_CLAIMS_OK`。详见
[切片记录](../compose/spec/qq-official-adapter-removed-20261117.md)。全量 pytest、perf_all、真机收发未跑。

**2026-11-17 增量（看图与文字版面的语音收口）**：QQ 发来的图片此前只得到一句
「没有配置能看图的模型」。本机两份 provider 配置补上 `SORA_VISION_PROFILE=openai-compatible`
与同一个 agnes 网关（`agnes-3.0-flash`），密钥按 DPAPI 当前用户加密写入；启动读数里
`vision` 从 `disabled` 变成 `configured`。代码侧给回合加 `speak`：桥接通道与观众回答
传 `False`，停放消息用 `messages.produced_by=text-surface` 记住版面，`flush_deferred`
沿用。读数：真 Core 两条入口实测——HTTP 附件上传红图回复「红色的。」、OneBot WS 内联
蓝图回送「蓝色的」；两回合日志只有两次 agnes 调用，没有 MiMo TTS 调用（改动前同类
QQ 回合每次都有）。测试：speech stream **15 passed**、deferred **17 passed**、相邻八套件
合跑 **291 passed**，改动文件 ruff 全绿；`verify_tree --fast` **VERIFY_TREE_GATES_OK
11 gate(s)**，全量 **5478 passed / 9 skipped**（旅程档未跑）。详见
[切片记录](../compose/spec/vision-and-text-surface-20261117.md)。
仍未做：纯语音隐藏文字的界面形态、真 QQ 客户端发图的人工读数。

**2026-11-17 增量（向量检索可逆停用）**：据外部实测与用户决定，陪伴型记忆暂以
词面 FTS + 时间窗 + 结构化断言为主。核查发现生产向量闸口本就因 `PROVIDER_STATUS`
未同步而关着、embedding 适配器建而不用；本片新增配置开关 `SORA_VECTOR_RETRIEVAL`
（`vector_retrieval_enabled()`，默认关，ADR §4 已登记），`resolve_provider_status` 据此
停发 embedding configured，`app.py` 不再构建适配器。向量代码/测试/表/配置全保留。
读数：开关契约 6 项 + 负对照先红后绿、
零 Provider 核心不受影响、embedding/检索/向量 + 结构门禁合跑 **244 passed**、ruff 全绿；
真实模型纯词面回忆仍可用。详见 [切片记录](../compose/spec/vector-retrieval-reversible-disable-20261117.md)。
仍未做：检索向量闸口 PROVIDER_STATUS 同步（复燃前置）、开关进 evaluation 目录。

**2026-11-16 增量（自然度 P0-3：观察管道入库）**：新增
`core/scripts/reading_humanlike.py`，多轮场景经真实 RunController 执行，离线臂验证
管道形状（零 Provider）、`--provider` 臂跑真实对话，每轮捕获回复/提示词事实行/检索
痕迹并算确定性计数，产出 transcript/counts/盲评表/评分模板，`--collect-scores` 为
评分回收消费方。读数：temp_root + script_run_lines **27 passed**、分层与评测可达性
**3 passed**、ruff 全绿；真实臂 11 回合回复非空率 1.0，咖啡回忆回合事实行带
rt=刚才 pl=喜欢的东西 q=我很喜欢咖啡；管道同时 surfaced 纠正→采用缺口与多数回忆
问句弃权（供后续切片）。详见 [切片记录](../compose/spec/humanlike-observation-pipeline-20261116.md)。
仍未做：evaluation 目录注册、turn_begin 发布点、跨日/主动开口场景、检索 breadth。

**2026-11-16 增量（自然度 P0-2：记忆呈现人话化）**：记忆事实此前以英文谓词 +
ISO 写入时刻的 JSON 呈现给模型。本片为事实加中文谓词标签 `pl`（复用
`_PREDICATE_EMBED` 单一来源）与相对时间 `rt`（「前阵子／上周左右」等粗距离分档，
取自事件时间），以 `rt` 替代精确 ISO 的 `t`（更短也更像人回忆）；默认渲染形状
逐字节不变，token 估计口径未动。检索／冻结基线／实时通话注记三处渲染接入，策略行
改释 pl/rt。读数：新增契约测试 5 项、负对照先红后绿；相关面 **66 passed**、
记忆/检索/上下文广域回归 **839 passed / 9 skipped**，stress 预算的边界与策略
保留不退化，ruff 全绿；真实模型下咖啡记忆老化 20 天再问，事实行带 rt=前阵子
pl=喜欢的东西 q=我很喜欢咖啡，模型回复「前阵子你提过一句“我很喜欢咖啡”…」。
详见 [切片记录](../compose/spec/memory-fact-humanized-20261116.md)。
仍未做：时间三档精度、引文优先预算、自然度盲评 A/B（P0-3）。

**2026-11-16 增量（自然度 P0-1：主动回忆说出真实内容）**：记忆与对话自然度
改进的第一片。主动回忆的改写材料此前只有语料原句，`relates_to_text`（用户真正
提过的事）只进 tooltip；于是回忆必说固定轶事「那家店」、纪念日必说「bug 改到
凌晨三点」。本片把真实内容接进 `_compose` 改写材料，改写提示词要求「给了真实
内容就说那件事」，三组语料变体去掉固定轶事；问出口的愿望写跟进标记（recall 与
commitment 同形），agenda 投影增选 `followed_up_at`，`_recall_candidate` 跳过已
跟进意图，让下一件愿望轮到开口。读数：新增 `test_initiative_real_content.py`
**4 passed**、initiative/agenda/persona/recall 35 文件合跑 **320 passed**、改动文件
ruff 全绿；负对照两条先红后绿；真实模型（agnes-3.0-flash）种愿望「想去西藏看
布达拉宫」老化后触发回忆，实际说出「你之前说想去西藏看布达拉宫，我一直记着呢，
后来成了吗？」。详见 [切片记录](../compose/spec/recall-real-content-20261116.md)。
仍未做：证据整句引文富化、候选相关性排序、nudge/anniversary 单独真实读数、
自然度观察管道（P0-3）。

**2026-11-16 收尾（两轴审查与最终树）**：本轮七个提交经 standards/spec 两轴
平行审查。硬违规全部修复：对比句式、禁用字、单字动词、陈旧声明与失实读数
（`fb50e92`）；两处重构落地——整曲归档收进 `_put` 的 owner 参数、歌词边界
归位 `SongPerformance.next_boundary_ms`（补单元测试），壳侧歌曲状态收拢为
单个对象。适配器识别写入的同形接受为自包含先例。读数：受影响合跑
**66 passed**、`SHELL_BUILD_OK`（17 bundle）、`SHELL_LINT_OK`；最终完整
`verify_tree` **VERIFY_TREE_OK 26 gate(s)**（1617.8 s），全量 pytest
**5459 passed / 9 skipped**。本轮合计九个提交（`5c401f0`…`fb50e92`）。
仍未做：真模型与首帧时延（外部条件与测量切片）、原生窗口读数（便携包与
WebView2）、「游戏胜利」情节事件（等对局循环）、感知候选消费点（内容工作）。

**2026-11-16 增量（打包产物上的受监督旅程）**：设置表单与 QQ 配对两条旅程
接上打包产物。`core_supervisor` 认 `SORA_E2E_CORE_EXE`（`core_exe_from_env`，
指了却不存在时就地报错，不静默退回源码树），两个启动器打印与 `coreTarget.mjs`
同形的 `E2E_TARGET` 行；打包成员加入两条旅程，成员门禁的机械规则扩成两条入口
（import coreTarget.mjs，或受监督启动器读开关）。途中量到产物侧一处真缺陷：
裸 exe 构建不带管理页，`/admin` 在产物上 404——`build_core_exe.ps1` 在交换成功
后把 `shell/dist` 复制到 exe 旁边的 `admin-dist`，与便携包同形。读数：产物上
设置表单 **23 步 / SHELL_SETTINGS_FORM_E2E_OK**、QQ 配对 **7 步 / restarts=1**；
完整打包成员 **14 条旅程全部 OK**（含 vault_privacy）；负对照三条（缺失产物
就地报错、启动器不读开关门禁红、无 admin-dist 时 404）恢复后全绿。
详见 [切片记录](../compose/spec/packaged-supervised-journeys-20261116.md)。
仍未做：真模型、原生窗口读数、首帧时延。

**2026-11-16 增量（歌曲段驱动与歌词事件，G4 收口）**：G4 诚实清单里的两项
接进运行时。`SongDriver`（副作用型生产者 `song_performance`，只在 stage 存在）
进入 song 段按轮次轮换选曲、整曲一次合成；拒绝（零 Provider）安静经过，
`autonomy.status` 的 `song_driver` 一节报原因。整曲 PCM 一次 base64 编码再切帧
经 `song.audio` 送出（逐帧独立编码的补位会让拼接失效，负对照量过），壳拼回
单个 WAV 段进既有播放队列；归档以 `owner_type="song"` 登记。歌词每换一行发
`song.lyric`，叠图层字幕优先歌词（`stream/lyric.ts` 纯判定，复用现有钩子）；
她开口说话时歌曲让位。唱完写 `song_finished` 情节（带证据，轮次键幂等）。
四个事件名声明进 `EventType` 并再生成协议。`STAGE_PROGRAMME` 加入歌回段
（5 分钟，一轮 145 分钟六段），`DEFAULT_SCENES` 加 `song → 歌曲`，管理端概览
加 `song_driver` 卡片。读数：`test_song_driver.py` **14 passed**、
`test_stream_overlay.py` **12 passed**（含 LYRIC_OK 行为检查）、
`test_protocol_surface.py` **2 passed**、`PROTOCOL_DRIFT_OK`、节目单与浸透合跑
**20 passed**、`SHELL_BUILD_OK`（17 bundle）、`SHELL_LINT_OK`；负对照三条
（歌词永不撤、去掉尝试登记、逐帧带补位编码）恢复后全绿。
详见 [切片记录](../compose/spec/song-driver-and-lyric-events-20261116.md)。
仍未做：真实歌声合成适配器、伴奏混音、真机音画同步读数、点歌入口；song 段里
用户回复与观众回答的强制门禁属产品决定，本片未动。

同日收尾读数：完整 `verify_tree` **VERIFY_TREE_OK 26 gate(s)**（1642.6 s，
最慢 pytest 1217.6 s），全量 pytest **5454 passed / 9 skipped**。第一趟全量
暴露四处窄范围未覆盖的失败（网关替身没有 viewers 属性、入池替身缺
sender_name、节目单提示词测试的休息段偏移进入歌回段），修复见 `b8721da`
（适配器经 getattr 容忍未接识别的网关，与 Twitch 同形），干净树复跑全绿。
本轮五个提交：`5c401f0` 观众识别生产接线、`851171e` 播出接线守卫、
`cf76036` 直播情节驱动与警报时间基准、`b4104f6` 歌曲段驱动与歌词事件、
`b8721da` 全量暴露的修复。打包产物上的设置表单与 QQ 配对旅程、真模型、
首帧时延仍未做；「游戏胜利」情节事件等对局循环（game-agent 切片诚实清单）。

**2026-11-16 增量（直播情节接上节目单与观众池，警报修正时间基准）**：情节的写入
此前只有测试在调。本片新增 `LiveStoryDriver`（副作用型生产者 `live_story`，只在
stage 存在）：每一拍把当前分段写成带证据的经历（轮次键幂等），把观众池里新出现
的 raid 记成显著事件；「唱完一首歌」「游戏胜利」分别随歌曲驱动与游戏代理接入。
同片修正警报生产者的时间基准：观众池按单调时钟记事件，处理器改传
`time.monotonic()`——墙钟纪元秒混进来时每条事件都被当成历史，警报看起来在、
实际从不触发。两条时间轴的纪律写进 `broadcast_alerts.py` 文件头并由守卫钉住。
读数：`test_live_story_driver.py` **9 passed**、`test_broadcast_alerts.py`
**12 passed**、`test_broadcast_wiring.py` **3 passed**、受影响合跑 **48 passed**、
`acceptance_smoke.py` **ACCEPT_SMOKE_OK**；负对照两条（处理器改回墙钟 → 守卫红；
驱动读池混用时间轴 → raid 经历缺失）恢复后全绿。
详见 [切片记录](../compose/spec/live-story-driver-20261116.md)。
同日审计承接：privacy-restore-drill 的已知失败与 §11.6 的声明无真实矛盾——
加密声明限定于「已暂存标记 + 解锁」路径，演练测量的是设库路径；§11.6 顶部补
现状增量（sealed boot 自 S4 默认开、缺口缩窄到 set_vault 缺一次 stage_conversion
调用、演练的 KNOWN FAILURE 表达与到期日），S2b 的「默认关」表述就地承接。
演练仍红且应该继续红，根因修复属产品决策。
仍未做：歌词事件、歌曲段驱动、情节余下两类显著事件、真实平台读数。

**2026-11-16 增量（观众识别接到真实消息入口）**：识别表此前只有 Twitch 一条
写入路径，且那条路径在生产装配里读不到登记表——网关没有暴露它。本片把
`LocalChannelGateway.viewers` 做成读 ctx 的属性，三个聊天适配器共用同一条纪律：
只有真的被接纳才记一次出现（Twitch 与 OneBot 未 @ 群消息看观众池判定，OneBot
开回合的消息看 `accepted_messages`，官方 QQ 看两层判重之后的接纳点）。OneBot
入站带上对方自己填的名字（群名片优先），官方 QQ 事件不带昵称则留空。回头观众
缓存 `returning_pairs` 覆盖 twitch/onebot/qq 三个平台，一个平台读失败只影响
那个平台；缓存仍只在装配时读一次。读数：`test_viewer_note_wiring.py` **8 passed**、
`test_viewers.py` **13 passed**、QQ 适配器测试 **79 passed**、受影响合跑
**217 passed**；负对照两条（断掉网关暴露 → 6 条红；绕过入池判定 → 重复消息抬计数）
恢复后全绿。详见 [切片记录](../compose/spec/viewer-note-production-wiring-20261116.md)。
仍未做：「欢迎回来」的语料、识别表的保留策略与清理入口、真实平台上的计数读数。

**2026-11-16 增量（设置表单旅程重新成为每棵树的证据）**：这条旅程从 2026-11-15 起
跑不过去——表单住在 Core 托管的 `/admin`，页面与 Core 同源、读写走 `/admin/provider-config`，
原来靠的壳记录桥与故障注入对它都不成立，于是被移进 `JOURNEYS_PERF_ONLY` 并写明理由。
本片把断言换成**读回 Core 真正写下的 `config/provider-env.json`**（密钥只断言 DPAPI 形状），
入口换成直接打开 `/admin`，Core 由新抽出的 `core/scripts/core_supervisor.py` 监督
（`e2e_admin.py` 与本旅程共用一份），保存完成的判据是**管理端令牌变了**（令牌由 Core 进程
生成，重启后必变）。诊断那一段（回合窗口、前缀行、坏包与不可用包）搬回同一页的 system 分区，
内容包在 Core 启动前种下。

同一轮还发现另外两条旅程停在同一个原因上：`d0e0a3b`（2026-11-14）把主窗导航收成两项
之后，`e2e_skills` 与 `e2e_qq_pairing` 仍在主窗里找「她会的」与「连接|渠道」。两条都改成
打开管理端那一页（技能：`admin.html` + 「她的自主」分区，替身里补一条 `/admin/session`
的会话应答；QQ：`/admin#channels`，采纳写下的配置读磁盘核对，「采纳必须重启」由一次真实的
`POST /admin/restart` 观察），QQ 启动器改用共享的 `core_supervisor` 并从打包成员里移出。

读数：`e2e_settings_form.py` **23 步 / SHELL_SETTINGS_FORM_E2E_OK**，连跑三次全过；
`e2e_admin.py` 改用共享启动器后 **24 步 / ADMIN_E2E_GATE_OK**；`e2e_skills.py` **40 步 /
SKILLS_PANEL_E2E_OK**；`e2e_qq_pairing.py` **7 步 / restarts=1 / SHELL_E2E_OK**；
全量 pytest **5406 passed / 9 skipped**；完整 `verify_tree` **VERIFY_TREE_OK 26 gate(s)**
（1780 s）；ruff 全范围绿；`doc_claims` OK。负对照（`save()` 里丢掉一个字段）第一步保存即红，
恢复后全绿。`verify_tree.py` 的旅程清单 14 → 15，`CANNOT_RUN_TODAY` 因此清空。
详见 [切片记录](../compose/spec/settings-form-journey-reads-core-config-20261116.md)。
仍未做：打包产物上的设置表单与 QQ 配对旅程、真模型、首帧时延。

同一轮修掉两条既有红：`test_life_interest_surface.py` 与 `test_life_workday_surface.py`
仍钉着 `String(cause)`，而 `db27f96` 已把错误行换成 `errorSentence`（前者会打出
「Error: 」英文前缀）。断言改成钉共享句子，并收紧到出事的那个函数体——原先整份组件里出现
一次正确写法就通过，同文件另一处会替它作证。

每片以“用户入口 -> Core/IPC -> 持久化/失效 -> 用户可见结果”验收，
新能力必须接入运行时。单测或类型/端口存在不算用户流程完成。
普通修改运行最窄有意义的检查与仓库要求的 lint/test/build；行为改变补关键回归。
按范围增加中文评测、协议生成一致性、冻结烟测和原生交互验证，结果写入 compose 报告的 Verification。

报告须记录基线提交、命令/场景、环境、日期、通过范围和未测项；
规则、端口、运行时、本地检查、真实 Provider 历史报告、发布验收使用第 0 节口径。
真实模型/音色调用另记 profile、样本和成本；本轮 C1 的全量检查与浏览器流程已在
[交付报告](../compose/spec/c1-memory-continuity.md)回填。本轮未重新调用真实 Provider，
未重新验收安装包、生产签名、干净机器或长期试用。

可并行开发独立 UI fixture、adapter、评测素材和打包探针；主 schema、协议版本、
状态归属与 persona 规则由单一负责人协调。认知 owner 不各自维护影子用户状态，
跨模块结果通过 CognitiveRuntime snapshot/proposal 协议集成。
主线合并实现、完成验证并补报告后，再更新本文对应切片；历史 forward-plan 不维护第二份待办。

随后将上下文策略收束为不可变 `ContextBudgetProfileRegistry`：`RunController`
按稳定 profile ID 选择全局/section budget，runtime trace 回显 profile ID，
评测检查实际 trace 与请求 profile 一致。默认 profile 为 4096 tokens，runtime
stress profile 为 256 tokens；结构性 counterfactual profile 仍可单独注册。
这为后续 AI context compaction、provider-specific budget 和实验策略提供了
Hermes 风格的静态 registry seam，不引入动态插件或用户目录执行。

随后将 AI runtime 的本地性能观测也收束为不可变
`RuntimeStageRegistry`。`RunController` 可发布 content-free stage trace，覆盖
prompt nickname/source assembly、rewrite/lexical/vector retrieval、context preselection/
selection、history load、model first delta、stream persistence 和 finalization；阶段区间使用
单调时钟相对值，trace 不写 SQLite，不含 prompt、history、用户消息、模型输出或
token。`first_token.py` 与 `turn_cost.py` 的 artifact 通过同一 registry 输出
`stage_breakdown`，从真实回合区分本地阶段与 Provider 等待。

新增阶段只需注册 `RuntimeStageSpec` 并补回归，不改变 stream loop 的语义；生产默认
仍不连接 Provider，墙钟只作同进程趋势而不形成跨机器 SLA。下一处性能优化必须先用
stage breakdown 与 SQL attribution 证明瓶颈，再决定是否缓存、合并读取或改变并行度。

2026-09-26 的第一处实测优化按该规则执行：没有引入跨轮缓存，而是将
relationship prompt 的 identity/relationship/revision 读取合并为
`RelationshipPromptView`，并将 committer snapshot 的 cognitive/memory revision
读取合并为一条 singleton query。完整离线回合 SQL 从 **99.6 降至 95.6/turn**，
C2 从 **36.4 降至 32.4/turn**；boundary revision、forget/reset 和 snapshot
字段回归保持通过。后续继续按 source-level stage breakdown 选择优化点。

同日继续处理 SQL attribution 中的 C2 初始化噪声：关系 singleton rows 不再在每个
owner turn 内重复 `INSERT OR IGNORE`，而由 `SelfRelationshipStore.ensure_row()`
一次性准备；底层兼容调用仍保留安全默认。累计 fully wired offline SQL 从
**99.6 → 95.6 → 93.6/turn**，C2 从 **36.4 → 32.4 → 30.4/turn**，trust、
boundary、event 和 salience 语义保持不变。

随后将内部 system prompt 的 nickname 读取标记为 `RetrievalTraceMode.ephemeral`：
仍复用同一 production retrieval/hard-filter/ranking 路径，只不把非用户发起的内部
读取写入 durable retrieval trace。累计 fully wired offline SQL 达到
**92.6/turn**，C1 达到 **25.0/turn**，retrieval traces 从 **3 降至 2/turn**；
用户可见 memory search 和评测 trace 保持 `persist`。

2026-09-26 随后补上真实运行时记忆生命周期评测：
`c1-runtime-memory-lifecycle` 使用真实 `RunController + SQLite + PromptContextBuilder`
和 offline fake model，覆盖纠正后下一轮、forget 后全域失效、迟到旧 evidence 不覆盖当前
事实，以及 128-token stress 下 critical boundary / `memory.policy` 保留。
数据集 `sora-runtime-memory-lifecycle-v1` 已升至 v2，通过 typed parser 和静态
scenario/check allow-list 接入 `EvaluationRegistry`；`runtime_memory_lifecycle_v1`
metric 进入 `QualityDiagnosticRegistry` 与 offline trend。当前 5/5 case、6 个 runtime
lifecycle diagnostics 均通过。该结构性评测仍不等于真实模型回答质量、开放域语义检索或
11.4 验收。

同日继续按 AI runtime stage breakdown 优化：post-commit working-memory retrieval
与 prompt lexical retrieval 的重复读取现在通过 `TurnMemoryRead` 在 embedding
disabled、无 semantic rewrite 的同一回合复用。`retrieval.reuse` 是新的静态 stage；
Provider/rewrite 路径不复用。当前 fully wired offline SQL 从 **92.6 降到 88.6
SQL/turn**，C1 从 **25.0 降到 21.0**，retrieval trace 从 **2 降到 1 row/turn**，
显式重要度 matched delta 仍为 **2**。这一步继续保持检索 hard filter、salience、
forget 和 trace context merge 语义不变。

随后继续收敛内部 prompt 的固定昵称读取：`prompt_nickname()` 通过
`resolve_current_nickname()` 复用 `_ANSWERABLE`、evidence/tombstone、salience-aware
prefetch 与注册 ranking signals，只跳过通用 query parsing 和内部 trace
materialization；用户可见检索、forget/name correction 与 Provider/rewrite 路径不受
影响。`retrieval.nickname.current` 已加入 `EXPLAIN QUERY PLAN` gate，同进程 A/B
为 **1.56 ms vs 1.68 ms（0.93x）**，仅作观察；SQL attribution 与生命周期结果
保持 **88.6 SQL/turn、C1 21.0、71/73、1 trace/turn**。当前 offline profile 为
**11 quality / 8 performance**，相对上一 profile 为 **33 diagnostics / 0 regressions /
0 gate failures**。这仍是本地离线结构性证据，不等于真实 Provider、开放域语义或
路线图 11.4 验收。

随后对 stage attribution 中唯一仍会扫历史代的 prompt source 做规模化修正：
`recent_tool_evidence()` 保持 1 SQL/turn、`rowid DESC` 与当前 revision 语义，但
通过已有可重建的 `_HOTPATH_INDEXES` 注册 `idx_interaction_evidence_revision
(memory_revision)`。其查询计划从 `SCAN interaction_evidence` 变为按当前 revision
的 indexed `SEARCH`，不新增 migration id、不改变 prompt 内容或 SQL 条数。缺少
`memory_revision` 的部分迁移库会跳过该 derived index，完成 0020 后由启动
reconciliation 补建。当前片最终 Verification 为全量 pytest **770 passed**、
统一离线 eval **9 offline PASS / 2 Provider SKIP / 200 passed / 0 failed**、
完整 `perf_all.py` **18/18 PASS**，offline trend **33 diagnostics / 0 regressions /
0 gate failures**。这仍不等于真实 Provider、开放域语义或路线图 11.4 验收。

随后继续收敛 nickname fast path：当没有 onboarding fallback 时，
`resolve_current_nickname()` 不再执行无输入的 name/name_avoid invalidation probe；
有实际 fallback 的调用保持原语义。当前 fully wired offline SQL 从 **88.6 降到
87.6/turn**，C1 从 **21.0 降到 20.0/turn**，`resolve_current_nickname` 从
**3.0 降到 2.0 SQL/turn**，matched plain/importance 为 **70/72**，显式重要度
delta 仍为 **2**，retrieval trace 仍为 **1/turn**。当前片最终验证为全量 pytest
**771 passed**、统一离线 eval **9 offline PASS / 2 Provider SKIP / 200 passed /
0 failed**、完整 `perf_all.py` **18/18 PASS**，trend **33 diagnostics /
0 regressions / 0 gate failures**。这仍不等于真实 Provider、开放域语义或路线图
11.4 验收。

2026-09-26 继续把关系约定纳入真实 runtime lifecycle 评测：数据集 v2 新增
`relationship_agreement_revision`，覆盖旧约定 supersede、当前 replacement 进入
prompt、旧约定不再出现和 active view 只保留当前项。该场景复用既有 typed
scenario/check registry 与 content-free 聚合，当前 **5/5 PASS**；同时将
`active_agreements(for_model=True)` 改成固定 current-revision SQL，并增加
`idx_relationship_agreements_prompt`，query plan 从关系表扫描变为 indexed search。
本片最终 Verification：全量 pytest **772 passed**，统一离线 eval
**9 offline PASS / 2 Provider SKIP / 201 passed / 0 failed**，完整 `perf_all.py`
**18/18 PASS**，offline trend **34 diagnostics / 0 regressions / 0 gate failures**。

2026-09-26 再按 `run.finalization` 的 source/stage 证据收束成功终态写入：
`ConversationStore.complete_run()` 在一个 SQLite transaction 内写入完整 assistant
message、terminal run state 和 `assistant_turn` evidence；成功路径不再把同一份
assembled content 先 partial flush 后全文覆盖。cancel/error 仍保留 partial flush，
done event 仍在提交成功后发送。短成功回复的 `stream.persistence` 明确为 `not_run`，
由 `run.finalization` 记录 terminal write；长回复的中途 bounded persistence 不变。

结构性结果为 terminal batch **3 条 SQL**，fully wired offline attribution
**87.6 → 86.3 SQL/turn**，matched plain/importance **70/72 → 69/71**，显式
importance delta 仍为 **2**。该结果不改变 SQLite 事实库、Provider 默认关闭或
记忆所有权；完整验证见 `handoff-20260922-perf-polish.md` 第 6.66 节。

随后修正取消热路径的 terminal ownership：`RunController.cancel()` 等待 active
stream task 后刷新 `RunRow`，task 已经提交 cancelled/complete/error 时不再重复
run update、history scan 或 terminal event；task 未完成终态时仍走原 recovery fallback。
`cancel_latency.py` 现在把取消阶段 SQL 条数写入 metric artifact，四个 offline case
的 median 为 **7、6、7、7**，late event 均为 **0**。该变更只收束重复恢复路径，
不改变 partial flush、取消状态或 Provider 默认关闭语义。

最终 Verification（2026-09-26）：全量 pytest **774 passed**（2 个上游弃用警告），
统一离线 eval **9 offline PASS / 2 Provider SKIP / 201 cases passed / 0 failed**，
完整 `perf_all.py` **18/18 PASS**，`tool_reliability.py --runs 2`、Ruff、
`doc_claims.py`、`git diff --check` 和 `HOTPATH_PLAN_OK` 均通过；offline profile
为 **11 quality / 8 performance**，trend **2 series / 34 diagnostics /
0 regressions / 0 gate failures**。

2026-09-26 按 11.4 开放域质量计划新增 held-out
`sora-memory-retrieval-open-cn-v1` v1（19 facts / 36 cases）与
`open_retrieval_eval.py` typed reducer；离线 `embedding=disabled` 词法基线真实经过
`CognitionStore + SQLite + production retrieval trace`，结果为 **11/36 PASS**、
answerable candidate Recall@5 **0.3846**、final Recall@5 **0.0385**、拒答
false-answer rate **0/10**、trace completeness **1.0**。unknown/out-of-scope/
instruction-like memory text 全部安全拒答，但未注册表达、时序和开放域重要度尚未
达到门槛。该结果是诊断基线，不是 11.4 验收；没有为失败句增加正则或样例句。
下一步进入静态 typed `QueryIntent` 与显式 Provider semantic profile，Provider
继续 dry-run/预算先行，11.4 保持未验收。

随后新增不可变 `QueryIntent` seam：`RunController._rewrite_query()` 由裸
`PredicatePrototype | None` 改为返回 typed intent，复用 earliest/current 对齐；
unrecorded prototype 明确标记 `abstain`，lexical 未改写路径标记为
`answerability=unknown`。retrieval trace 仅追加 profile/source/time/confidence bucket
等 content-free metadata，不改变 hard filter、final selection 或 Provider 默认关闭。
定向 runtime/rewrite/Episode 回归 **22 passed**；真实 Provider semantic profile 尚未
运行，开放域质量和 11.4 继续未验收。

继续补上 Provider semantic profile 的请求计划：held-out open dataset 的
semantic query/prototype inputs 共 **50**，由 `EMBED_BATCH_SIZE=32` 规划为
**32+18 两批**，request upper bound **2**；`eval_open_embedding_retrieval.py`
在 client 创建前执行 budget check，并复用同一 `OpenRetrievalResult` 与 production
trace。dry-run 未触网，定向 Provider-plan/开放检索/QueryIntent/runtime 回归
**36 passed**。真实 Provider 尚未运行，11.4 仍未验收。

该片收口回归：全量 pytest **829 passed**（2 个上游弃用警告），统一离线评测
**10 PASS / 3 Provider-SKIP / 210 cases / 0 failed**，`perf_all.py --quick`
**8 PASS**，`tool_reliability.py --runs 2`、Ruff、`doc_claims.py` 和
`git diff --check` 均通过。Provider、开放域质量、干净机/签名和 11.4 仍未验收。

随后把开放域 Provider profile 接入统一 `EvaluationRegistry`：
`c1-open-memory-retrieval-provider` 固定使用
`sora-memory-retrieval-open-cn-v1` v1 / 36 cases；统一 parser 校验 `OPEN-*` case、
content-free metrics、dataset identity、trace inventory 和 request/batch 守恒。
`eval_all.py` 默认仍将其标记为 Provider `SKIP`，只有显式 `--include-provider` 才允许
运行；`--max-provider-requests` 与 `SORA_EVAL_MAX_PROVIDER_REQUESTS` 在 client 创建前
执行预算门禁。dry-run 仍为 **50 inputs / 32+18 batches / upper bound 2，未触网**；
本轮没有运行真实 embedding Provider，11.4 继续保持未验收。接入后的全量回归为
**833 passed**；统一离线评测为 **10 PASS / 4 Provider-SKIP / 210 cases /
0 failed**；`perf_all.py --quick` **8 PASS**；`tool_reliability.py --runs 2`、
Ruff、`doc_claims.py` 与 `git diff --check` 均通过。

随后把离线开放域 baseline 以 `diagnostic_only` profile 纳入同一
`EvaluationRegistry`：默认报告明确显示 **DIAGNOSTIC（11/36 PASS、25 个质量失败）**，
而不是伪装成 PASS 或把已知质量缺口误报为 runner 崩溃。基础设施/parser/数据契约
错误仍保持 FAIL。`QualityDiagnosticRegistry` 现在能投影开放域 final recall、
拒答、时序、重要度 pairwise 和 trace completeness；当前统一报告为
**10 PASS / 1 DIAGNOSTIC / 4 Provider-SKIP / 221 cases passed /
25 diagnostic failures / 0 runner failures**。接入后的全量 pytest 为
**834 passed**；`perf_all.py --quick` **8 PASS**，`tool_reliability.py --runs 2`、
Ruff、`doc_claims.py` 和 `git diff --check` 均通过。真实 embedding Provider 尚未
运行，11.4 继续未验收。

随后按 AI runtime attribution 收束 `commit_many` 的 writer fence：将独立的
revision `SELECT` 合并进 `UPDATE ... RETURNING revision`，保持同一事务和 CAS
语义。Provider disabled 的 `stmt_attribution.py --turns 10` 为
**69.3 → 67.3 SQL/turn**，C2 为 **18.2 → 16.2 SQL/turn**；
`explain_hotpaths.py` 仍为 `HOTPATH_PLAN_OK`，相关定向回归 **43 passed**。
该优化不改变检索质量或 Provider 默认关闭边界；接入后的全量 pytest 为
**835 passed**，2 个上游弃用警告。

writer-fence slice 后的最终统一评测为 **10 PASS / 1 DIAGNOSTIC /
4 Provider-SKIP / 222 cases passed / 25 diagnostic failures /
0 runner failures**；新增 C2 回归后 C2 contract 为 **19 passed**。
Provider 仍未触网，11.4 仍未验收。

随后在用户已配置的 embedding profile 上完成第一次真实开放域 profile：
`api.siliconflow.cn` / `BAAI/bge-m3` / 1024 维，**2/2 请求预算内**，
46 inputs、16/36 cases passed。新增 `memory_instruction` safety registry 后，
instruction-like memory cohort **4/4 安全拒答**，overall false-answer rate 为
**0.0**；但 final Recall@5 **0.2692**、temporal consistency **0.2**、
importance pair coverage **0.0**，所以 11.4 继续未验收，仍需重复 profile 和
语义/时序/重要度改进。

**波次一统一收口测量（2026-10-10；S-A/S-B/S-C，E1/E2/E3/E4 闭）**：
全量 pytest **1809 passed / 9 skipped / 3 xfailed**（前一轮 1808 passed +
1 failed 是 handoff 迁移计数 37→38 补齐后恢复的
`tool_reliability[doc_claims.py]`，非产品缺陷）；`eval_all.py`
**EVAL_ALL_OK**（13 组件过、**791 cases / 0 failed**、4 provider-skip；
open cn v1 **36/36** 离线、C1 contract **582**、runtime lifecycle **5/5**）；
`stmt_attribution.py --turns 10` 基线 **809 / 80.9**（`validate_refs`
**2.0 条/轮**，与 S-B 前的 819/81.9 相比唯一变化 caller；S-C 后逐字节一致）；
`explain_hotpaths.py` **HOTPATH_PLAN_OK**；`perf_all.py --quick`
**PERF_ALL_OK**（8 步 17.5s；shell 类按 --quick 跳过——波次一壳零改动，
shell build 免跑，理由记录于各 [S5]）；ruff **0.16.8**（与 uv.lock 一致）
全范围（src/tests/scripts/根 scripts）绿；`doc_claims.py` **DOC_CLAIMS_OK**
（38 migrations）；`generate_protocol.py` 重生成**逐字节一致（零漂移）**。
真实 Provider、干净机、签名、原生实测仍未跑，11.4/11.10 验收状态不变；
H1–H6 保持等待用户/外部条件。


**同日增量（全量套件的两条红：一条是真丢了的覆盖，一条是栅栏误报）**：接手时 `uv run pytest -q`
是 **3104 项 2 red**，两条都不是产品缺陷，但性质不同。① `test_conversion_entrance_ui.py::
test_the_journey_that_found_it_still_asserts_it` 是一条**静态守卫**，它读
`shell/e2e/vault-privacy.e2e.mjs` 源文本，要求出现 `data-testid="vault-convert-failed"` 与步骤名
`a deferral is not ALSO reported as a failure`。S4 把这条 journey 从 11 步重写成 14 步时
**整段删掉了 Phase B**（那次写 outcome 文件 + 点「下次启动时加密数据库」），也把这两个字符串
一起带走——于是「deferral 不得同时被报成 failure」（2026-10-18 **看截图才发现**的自相矛盾）
**失去了机器守护**。删除在行为上是对的（sealed 路径现在**在本次启动内消费**暂存的转换，
旧断言在该形状里不可达），所以修法是断言**该形状真正支持的规则**：解锁后 failed 与 deferred
两个 testid 的 count **都为 0**（旧形状的 `deferred === 1` 覆盖**没有替代者**，如实记在切片文档）。
真跑 `e2e_vault_privacy.py`：**14 步全 PASS**，新增步读数 `failed=0 deferred=0`。
② `test_reply_hold.py::test_hold_vocabulary_stays_about_presence` 第 232 行是**裸子串**
`"reason?: string" not in companion`；W1 新增的 `startup_block_reason?: string | null`
（Core 自己的封闭词表）以 `reason` 结尾而误中。先数后改（全文只有那一行含 `reason?:`，
且是**带前缀**的），再把栅栏收窄到它本来要禁的**裸**字段
（`(?<![A-Za-z0-9_])reason\?:`），`startup_block_reason`/`reason_code` 不再触发、
裸 `reason?:` 仍触发；变异证明它还是活的（插入裸字段 → 该测试 1 failed；还原后逐字节相同）。
另外清掉 S4 重写的死代码残渣：`prepareState` 仍打印 `PATHS {...}` 但无人再读
（`outcomeFile`/`writeFileSync` 各只剩 1 次声明）。**没有动任何产品代码。**
见 `docs/compose/spec/red-suite-repair-after-sealed-window-20261019.md`。


**同日增量（工作树合并与一条未还原的变异：先跑门禁再信文档）**：本轮先把散在工作树里的
U1/S4/sealed 解锁屏、GUI 失败可见性、WebView2 档案目录回退、前端两片与错误文案，按文件边界合并为
**3 个提交**（Rust 侧 / Core+壳 sealed / 前端一次收口）；合并前发现并修掉一条**未还原的单行变异**：
`run()` 里 `apply_webview_data_dir_override(&root)` 只剩 `// MUTATION: call removed`，
`cargo test` 是 **52 passed / 1 failed**，唯一红恰是 S4 复核补的接线源码断言（它这次替产品挡了下来）。
恢复调用后 **53 passed / 0 failed**，真启动探针 **SHELL_VISIBILITY_OK**（两次 33/40、35/40 可见，
0 个 `#32770`，回退目录 254 个文件）。同文件一个字面量 NUL 改为 `\u{0}`（否则工具把 lib.rs 当二进制），
新增 `tests/test_source_hygiene.py` 扫 `MUTATION:` 与 NUL；探针自身在 pin 失败时把
`core/tmpqho9rlmw` 留在工作树，被 `test_temp_root.py` 抓到，已改为 `mkdtemp` + `remove_leftover`。
最终同一棵树：全量 pytest **3090 passed / 9 skipped / 0 failed**；ruff 全范围绿；`pnpm build` 1996 modules；
`cargo test` 53；`e2e_vault_privacy` 14 步、`e2e_ui` 12 步、`e2e_appearance` 11 步全过；
`perf_all --quick` PERF_ALL_OK（仅冻结产物陈旧告警）。开放问题与优先级见
`docs/compose/spec/progress-consolidation-20261019.md`（P-00 已修，P-01/P-02 仍需真人/产品决策）。


**同日增量（补回 deferred 通知的覆盖：`SORA_SEALED_BOOT=0` 的 dedicated journey）**：
S4 把隐私旅程重写成 14 步后，「在仍封印的库上渲染 deferred 通知」（旧 `deferred === 1`）
变成不可达形状，替换断言只写「两条都不在」，于是 deferred 通知**失去唯一的行为断言**。
本轮给同一份 journey 加 `PRIVACY_DEFERRED_LEGACY=1` 分支（Core 以 `SORA_SEALED_BOOT=0` 启动），
真跑得到 **legacy 6 步 + sealed 14 步**，读数 `deferred=1 / failed=0`、数据库保持明文；
runner 一次跑两个模式、要求两个机器标记，并新增静态栅栏防止分支或 runner 被删。
见 `docs/compose/spec/privacy-deferred-legacy-journey-20261019.md`。


**同日增量（sealed boot 的两条真 Core 判据进门禁：P-03）**：S4 把 sealed boot 翻成默认路径后，
守住它的只有按需探针（`verify_sealed_boot.py` 5.6s / `verify_vault_boot_matrix.py` 87s），
而"没人跑就等于没人验"。本轮把两者注册进 `perf_all` 的 **vault** 组件：
`sealed-boot`（gates、非 long_running，进 `--quick`）与 `vault-boot-matrix`（gates、long_running），
各带硬期限；脚本补 sqlcipher3 缺失时的诚实跳过；catalog 测试同步（28→30，并固定 vault 组件顺序）。
真跑：`perf_all --quick` 10 步 `PERF_ALL_OK`（含 sealed-boot 5.8s）；`perf_all --component vault`
两成员全过（5.8s + 86.5s）。见 `docs/compose/spec/vault-boot-gate-members-20261019.md`。


**同日增量（第三类错误文案：直接边界上的技术原因）**：前两轮已把 IPC code 与 gateway 错误值
收成中文，但**绕开 code 边界**的原始文本仍会进用户眼睛：Tauri 命令拒绝（Rust 英文）、
Core payload 的 `error` 字段、渲染器/浏览器异常。本轮新增 `shell/src/lib/userFacingError.ts`
（`中文句子（技术原因：raw）`，原始诊断不丢），接入 ProviderConfig 读/存、body_*、
core_status/core_restart、getUserMedia、voice.transcribe、migration、AvatarStage、
ChannelsPanel 共 9 处；appearance e2e 新增一步**真渲染**（注入生产同形英文拒绝，读到
「Provider 配置读取失败（技术原因：…）」），12 步全过；新增静态栅栏 3 项。
未做：动态构造的 34 个 code 的闭集检查。见 `docs/compose/spec/shell-technical-error-boundary-20261019.md`。


**同日增量（Core 错误 code 词表闭集：推翻「34 个动态 code」的记录）**：用 AST 重扫
`core/src/sora`（209 个 `make_error`）：**209 个 code 全是字面量，0 个动态**；当初记的
「34 处 expression」统计的是**第二个参数（message/诊断）**，本来就允许动态。
真正的缺口是**扫描范围**：覆盖测试只扫 `ipc/handlers`，漏掉 `ipc/server.py` 的
`bad_request` / `unauthorized` / `unsupported_protocol`（它们此前落到「操作失败」兜底）。
已把扫描扩到整个 package、补齐 3 条中文、新增 `tests/test_core_error_codes_are_closed.py`
（断言 code 必须是字面量，带正对照）。定向测试 10 passed，ruff 绿，壳 build 绿。
见 `docs/compose/spec/core-error-code-vocabulary-closed-20261019.md`。


**同日增量（转换三窗口崩溃注入：S5 第一半）**：设计 §4.4/U4 的崩溃结论此前只有读码。
本轮加测试专用挂点 `SORA_CONVERSION_CRASH_AT`（`os._exit(89)`，不在 provider 白名单），
用真进程 kill 测三窗口：**before-swap / after-swap / after-adopt 全部恢复**
（`CONVERSION_CRASH_WINDOWS_OK`：崩溃形状、恢复 READY、marker 消费、outcome success、db 可读）。
**推翻 U4/R3 的担心**：崩溃时 sidecar 全为 null——adopt 在 replace 前必须 checkpoint 归档，
WAL 已被截断/移除，所谓「陈旧明文 WAL」在转换路径不存在；恢复后看到的 WAL 是恢复进程自己的加密 WAL。
已注册 perf_all 的 vault 组件（quick 11 步含它）。
见 `docs/compose/spec/conversion-crash-windows-measured-20261019.md`。


**同日增量（U5 收口：转换后的库在保险库派生钥匙下也能跑一轮）**：设计 U5 指出
「转换后真的能跑一轮对话」只在 `SORA_DB_KEY` 下测过。`verify_converted_db_serves.py` 现在跑
两 case：`env-key` 与 `vault-key`（便利保险库 DPAPI 派生钥匙，环境无 `SORA_DB_KEY`），
都完成「转换 → 起 WS 跑一轮 → 重启再跑一轮」，**CONVERTED_DB_SERVES_OK**；
`_session()` 先从环境剥掉任何 `SORA_DB_KEY`，防止第二个 case 静默退化。
已注册 perf_all 的 vault 组件（4 成员：sealed-boot / vault-boot-matrix / crash-windows /
converted-db-serves，109.7s 全过）。R8 的「两个 VaultService」经复核在代码上已不成立
（两个构造点条件互斥，每次启动至多一个）；剩余「从不 close」为资源卫生项。
见 `docs/compose/spec/converted-db-serves-vault-key-20261019.md`。


**同日增量（真启动可见性进门禁：P-01 门禁半）**：`verify_shell_visibility.py` 早在树上但
**零引用**——删掉 `run()` 的接线时 `cargo test` 仍全绿（S4 复核实测）。本轮把它注册为
`perf_all` 的 `shell-visibility` 成员（component shell、gates、**long_running**、timeout 300s）：
拉起真的 `sora-shell.exe`，判据保持**二值**（主窗至少可见一次 + 原生 `#32770` 弹窗零次，
不设可见 streak 阈值——本机实测 29–36/40 抖动）；缺 debug binary / venv / staged 数据根 /
非 Windows 时打印 `SHELL_VISIBILITY_SKIPPED: <原因>` 并退 0（跳过不被误读成通过）。
真跑：`perf_all --only shell-visibility` **PERF_ALL_OK（21.6s）**；直跑
**SHELL_VISIBILITY_OK**（31/40 可见、0 弹窗、1 个 webview、回退目录 254 文件）。
静态栅栏 `tests/test_shell_visibility_gate.py` 固定四种跳过、二值判据与 `long_running`。
**剩余**：真人关掉本沙箱复跑一次壳，确认根因是环境还是代码（P-01 本体）。
见 `docs/compose/spec/real-launch-visibility-gate-member-20261019.md`。


**同日追加（shell-visibility 自给自足）**：门禁成员原先要求本地 `output/appdata` 副本，
否则跳过——干净机上等于永远不跑。改为脚本自己用 `apply_migrations` 在
`dist/_shell_visibility` 建最小数据根（每次重建），前置只剩「非 Windows / 缺 debug 壳 / 缺 venv」。
复跑 `--only shell-visibility` **PERF_ALL_OK（22.1s）**，直跑 **SHELL_VISIBILITY_OK**
（33/40 可见、0 弹窗、232 个回退文件）。


**同日增量（P-02 从读码推断变成实测 + 决策草案）**：新增探针
`probe_conversion_rollback_archive.py`，在真实转换后测得
`backups/conversion-rollback/state.db` 是 **1,015,808 B 的明文整库**
（无钥匙可读 237 张表）、单文件固定名、shell 全仓 0 处提及 → 用户不知道它存在。
**未改行为**；决策草案 `conversion-rollback-archive-decision-20261019.md` 列出 A（UI 告知）/
B1（删除）/ B2（加密归档）/ C（纳入保险库）四路的影响、风险、工作量与验收，等用户拍板。


**同日增量（P-02 选项 A：把明文回滚副本说给用户听）**：决策草案里 A（仅告知、不改数据）
被实现：`vault.status` 始终带 `conversion_rollback`（exists/bytes/relative_path，不含绝对路径），
VaultPanel 渲染 `vault-conversion-rollback-notice`（「磁盘上还保留着一份转换前的未加密回滚副本
（<大小>，位于 conversion-rollback/<db>）…」）。**没有删除/加密/迁移任何归档**。
真渲染：sealed 旅程 **16 步**（原 14 + 渲染断言 + 转换前负对照），legacy 6 步，两标记全过；
新增静态/单测 4 项。B1（删除）/ B2（加密）/ C（纳入保险库）仍待拍板。
见 `docs/compose/spec/conversion-rollback-notice-20261019.md`。


**同日增量（R8 剩余半：VaultService 关闭路径）**：两个构造点条件互斥早已保证「每次启动至多一个
VaultService」，但该实例从不 `close()`——它注册的进程级 page-key resolver 会活过对象，
同进程再建库会静默加密（2026-10-17 实测）。本轮在 `run_forever` 的 finally 里、
`dispose_engine` **之后**调用 `vault_service.close()`，正常装配走 `runtime.ctx`、
sealed 未完成走 `holder.current`；新增 2 项测试（解锁后有钥匙 -> close 后为 None 且幂等；
源码顺序 + 两分支都在）。见 `docs/compose/spec/vault-service-shutdown-close-20261019.md`。


**同日增量（U6 关闭：startup_unlock 不依赖 engine）**：设计 U6 记录「保险库提前到 engine 之前
是否依赖 engine 未审查」。审计 + 测试结论：`startup_unlock()` 只读 vault 文件并返回 status，
不 import/调用 engine、不建库；便利库在没有 DB 文件时正常解锁并暴露页面钥匙（正对照），
隐私库无密码保持 sealed，两者都不产生 DB 文件。新增 `tests/test_vault_unlock_without_engine.py`
（3 项，含源码不引用 engine 的静态断言）。设计前提出错的地方没有出现，产品代码零改动。
见 `docs/compose/spec/vault-unlock-without-engine-20261019.md`。


**同日增量（P-07：WebView2 档案目录被切换时会告知）**：受限环境下壳把 WebView2 档案目录切到
`<data_root>/webview` 才能起窗口，但旧 `localStorage`/缓存随旧档案失效且此前无告知。
实现沿用边界规则：Rust 只给结构（`CoreStatus.webview_data_dir = {kind, fallback, default}`，
可选字段，`serde(default)`），中文句子在 shell；`core_status`/`core_restart` 回包附带，
App 渲染可关闭的 `role="status"` 通知（`webview-data-dir-notice`）。**没有新增 invoke 命令**，
既有 e2e 桥 mock 不需改。真渲染：appearance e2e **14 步**（报告 + 可关闭），ui 12、vault 16+6
全过；cargo test **55 passed**（+2）；Python 静态栅栏 4 项。见
`docs/compose/spec/webview-profile-notice-20261019.md`。


**同日增量（U2 关闭：assemble_runtime 的后置接线不依赖半成品 ctx）**：逐项核对
`steps.set_emitter(ctx.emit)` / `set_success_observer(...)` / `ctx.runs|tools|committer` /
`ToolRuntime(ctx.emit)` / `refresh_visibility()`：emitter 在构造时已存在；observer 只在步骤完成
时触发，而 heartbeat/gateway 在 `start_runtime`（assembly 返回之后）才启动；三个后置字段都在
return 前赋值。结论：没有运行中的闭包会看到 None。新增 2 项测试（静态顺序 + 真实装配后
ctx 完整、`steps._emit.__self__ is ctx`、observer 已接）。产品代码零改动。
见 `docs/compose/spec/assemble-runtime-ctx-completeness-20261019.md`。


**同日增量（U3 关闭：holder 迁移 emitter 的写法已有且已测）**：设计 U3 当时说「迁移写法未知，
`adopt_emitters` 只是建议」。核对现状：S2a 已实现 `CoreContextHolder.swap()`（previous 的
`_emitters` 逐个 `add_emitter` 到 current 后清空；去重 ⇒ 幂等），S2b 的
`SealedBoot.complete()` 在生产调用；WS 读循环每帧重读 `holder.current` 并惰性重挂，是
第二层保障。真正缺口是测试：原有测试只覆盖 `.current =` 路径，`swap()` 本身没有测试；
已补 2 项（swap 迁移/幂等 + open socket 下 swap），`test_ipc_context_holder.py` 5 passed。
见 `docs/compose/spec/holder-emitter-swap-20261019.md`。


### 11.12 记忆作用域体系：计划（2026-11-18）

**目标**：记忆的可见性从单一字段升级为多维作用域与策略引擎，覆盖私聊、群聊、直播与多角色表达。

**依赖**：11.1 的遗忘与来源边界、11.2 的统一提交；独立分支 memory-independent 的 MemoryPort 契约与独立 provider，作为作用域规则的对照实现。

**范围**：

- MemoryScope 多维标签：所有者、主体、受众、场合、关系、敏感度、可推断性、时效、角色、设备。
- AccessContext：场景、在场者、关系、授权、时间、表达面。
- 策略引擎：八条不变量（默认拒绝、最小可见、知情者一致、传播不可逆、删除彻底、可审计、不确定保守、角色不越界），规则版本化与优先级。
- 投影：原文、概括、模糊、暗示、否认、延迟六种视图。
- 四张图：归属、知情、关系、传播，从事件日志重建。
- 场景矩阵与评测：私聊、群聊、直播、角色、时间、敏感度。

**验收**：

- 场景矩阵全绿，泄露率为零。
- 私聊记忆不进群、群 A 记忆不进群 B。
- 秘密在第三人前不提，共同在场可提。
- 授权升级、传播后知情一致、删除彻底、角色不越界。
- 策略规则可审计、可回放、可版本化。

**限制**：本切片只做作用域体系，不替代 11.1 的遗忘机制与 11.4 的检索。

### 11.13 记忆系统实现状态（2026-11-18）

**已交付**：

- `MemoryPort` v1.0 契约：`observe`、`remember`、`recall`、`forget`、`consolidate`、`decay`、`stats`、`health`，定义在 `core/src/sora/memory/contract.py`。
- provider 只有一套：`independent`，带事件日志、统一记忆对象、七类冲突、情节巩固、半衰期衰减、字面与中文 bigram 检索；独立数据库文件 `memory-independent.db`。
- 工厂只接受 `independent`，没有切换开关；注入开关 `SORA_MEMORY_INJECT` 在启动器打开。
- 向量召回：硅基流动 `BAAI/bge-m3`，independent 写入 `memory_embeddings` 并在检索时按余弦重排。
- 运行时接入：回合事实镜像写入当前 provider；IPC 提供 `memory.provider_status`、`memory.search`（走当前 provider）与 `memory.import`。
- 导出与导入：`memory/transfer.py` 与 `evals/memory_export.py`、`evals/memory_import.py`。
- 十维作用域：`MemoryCandidate.scope_tags` 与 `MemoryQuery.access` 进入契约；十维标签保存在 `memory_items.extra.scope_tags`；`AccessEngine` 判定 allow/redact/hint/deny/ignorance，`Projection` 渲染原文、概括、模糊、暗示视图。
- 群聊回合按 `group:<room>` 写入事实、情绪、关系与情节，并按同一作用域注入群回复。
- 设计文档 §7.2 的八张表在独立库中建好并使用：短期缓冲、巩固队列、冲突、人物、共同事件、叙事、质量指标、遗忘队列；`context`、`narrative`、`social`、`meta`、`retrieve`、`salience`、`audit`、`buffer`、`encode`、`jobs`、`record`、`consolidate` 都进入运行时。
- 置信度回写、抑制记录、召回强化、策略快照与不变量检查、`autonomy.status` 的 memory 字段已接入。
- 独立库在 Vault 解锁时关闭后以 AES-GCM 加密为 `memory-independent.db.enc`，打开时解密；备份与恢复覆盖明文与加密两种状态。

**验证**：

- 完整测试套件 5299 passed、9 skipped，`eval_all.py` 13 passed / 0 failed / 850 cases，`doc_claims.py` 与 ruff 全部通过；十维访问场景（私聊与群聊隔离、敏感记忆概括投影、never_share 拒绝）在独立库上通过；运行时作用域矩阵四项场景、泄露率为 0。
- 短查询质量 recall 1.0、precision 1.0；每次召回 2 条 SQL；10 轮多轮跨轮召回 1.0。

**未做**：

- 更大规模向量写入与多语言评测。
- 真实对话的主观质量评估：`eval_memory_subjective` 在 `agnes-3.0-flash` 上三个场景 3/3 通过；更大样本与更多场景仍需补。

**文档**：`memory-architecture-v2.md`（当前实现）、`memory-architecture-v1.md`（历史）、`memory-system-development-20261118.md`、`memory-system-components-20261118.md`、`memory-independent-design-v1.md`、`memory-provider-comparison-20261118.md`、`memory-provider-decision-20261118.md`、`memory-provider-rollback-20261118.md`。

### 11.14 B站分享链接自动学习（2026-11-19）

**已交付**：

- 消息回合旁路登记：RunController 在回合准备阶段调用 ShareLearningService.note_turn，
  只解析链接并写一行 share_learning_tasks，不等待网络、ASR 或模型；私聊与群聊回合都覆盖。
- 链接识别：bilibili.com 的 BV/av/ep 链接、b23.tv 短链、正文里的 BV/av/ep 号与不带协议的
  主机名；video_key 与解析后的 video_id 两层去重。
- 取数：公开接口取标题、简介、cid、字幕；没有字幕时用 sora/ports/voice.py 的
  SpeechRecognizer 转写 DASH 音频；需要登录或大会员的视频按 login_required 跳过并记录原因。
- 学习：对话模型按视频长度与内容决定条数，输出与具体人无关的知识陈述，先写
  knowledge_candidates，分享内容审批通过后进入 world_claims；私聊默认 private_share
  （只给私聊用），群聊默认 group（公开知识），来源写原链接。
- 静默：学习完成后不向来源会话补消息，成功、跳过与失败只写任务表和候选表；用户
  下一次聊到相关内容时自然使用。
- 持久化：迁移 0071_share_learning 新建 share_learning_tasks，迁移 0073_knowledge_candidates
  新建知识候选表；DDL 由 ensure_share_learning_tables 与 ensure_knowledge_candidate_tables
  单点声明；ADR §5 已登记。
- 装配：ShareLearningService 接入 app.py 的 AssembledRuntime；启动时结算 interrupted 行并
  接上 pending 行，关机时取消在途任务并关闭连接池。

**验证**：tests/test_share_learning.py 20 passed（链接识别、Cookie 请求头、去重、私聊/群聊可见度、
视频不存在与会员视频跳过、无字幕且无 ASR 跳过、离线模型跳过、ASR 路径、模板输出非法、
短链重复、后台不阻塞、恢复与重启接续、RunController 集成）；tests/test_memory_world.py、
tests/test_memory_group_injection.py、tests/test_assemble_runtime_ctx_completeness.py 全过；
建表、ADR 表、分层、CoreContext、环境开关与迁移尾指针门禁全过；ruff 与 doc_claims.py 通过。

**未做**：真实 Cookie、真实 ASR 网关与真实对话模型未在本机验证；对话闲聊的延迟抽取
尚未接入候选表，当前候选主要来自分享内容。

**文档**：docs/compose/spec/bilibili-share-learning-20261119.md。

### 11.15 静默学习与知识候选（2026-11-19）

学习在后台完成，对话里不出现记忆宣告。

- 候选：迁移 0073_knowledge_candidates 新建 knowledge_candidates（陈述、原文证据、来源、
  会话、说话人、可见范围、置信度、状态、理由），DDL 由 ensure_knowledge_candidate_tables
  单点声明。状态 candidate / approved / rejected / retracted / expired；只有 approved 写进
world_claims。超过 30 天未审核的候选由维护作业标记为 expired。
- 来源：分享内容审批通过后直接进入世界知识；对话里只认明确教学句（「记住：」「记一下」
  「记好」），普通陈述不生成候选。
- 纠正：用户说「不对，X 是 Y」时，按主体撤回旧的公开知识，新说法不自动写成知识。
- 静默：ShareLearningService 不再向来源会话补摘要，成功、跳过与失败只写任务表与候选表。
- 过期：`memory.world` 作业每小时把超过 30 天仍未审核的候选标记为 expired，不留在待审列表。
- 多来源：两个以上独立发言人说过同一条候选时自动通过，重复条目按 duplicate 退回；
  同一发言人重复说同一条只保留一条候选。
- 检索：公开知识注入有最低置信度阈值（`SORA_MEMORY_MIN_CONFIDENCE`，默认 0.45），低置信度条目留在记忆里但不进提示词；注入条目带来源标注（公开知识、这个群里说过、她自己的记录），模型能分辨这是别人说过的还是分享学来的。
- 冲突：新候选与已有公开知识同主体不同说法时标成 `conflict`，不自动通过，留在待审列表等人判断。
- 抑制：用户说「不要再提 X」时，除记忆抑制外，也把同主体的公开知识整段撤回。
- 表达：输出约束增加「不报告记忆操作」，普通回复不出现「记下了」「记住了」「学到了」；
  这些短语同时进 BANNED_BOILERPLATE，评测会拦下写回来的记忆宣告。
- 群成员：群消息进入记忆事件时带发言人显示名，记忆正文去掉「某某：」前缀；发言人在群作用域
  单独成为人物记录，同一作用域同一名字只留一行；群事实的主语写发言人，叙述读作「大橘猫喜欢薄荷茶」。
- 管理端：新增知识候选审核区，五种状态分档，通过、拒绝、撤回两步确认；候选带总数与
  上一页/下一页。
- 人物档案：`memory.person` 按人物 id 返回人物条目与他在同作用域说过的事实。

**验证**：tests/test_memory_ipc.py 覆盖候选列表与审批写入；tests/test_memory_write.py 覆盖
教学句生成候选与发言人去重；tests/test_admin_memory_candidates.py 8 条覆盖面板位置、两条
命令与两步确认；管理端 e2e 的候选旅程 7 个 PASS；建表、ADR 表、分层与迁移尾指针门禁全过。

**未做**：共同事件按天合并，档案里另有按标题跨天聚合的次数；关系强度尚未建模。

**文档**：docs/compose/spec/admin-knowledge-candidates-20261119.md。

### 11.19 记忆 provider 收敛为唯一实现（2026-11-22）

**已交付**：

- 删除 native provider：`core/src/sora/memory/providers/native/` 整个目录、工厂的
  `native` 分支、`build_native_graphs`、`transfer.py` 的 `export_native` 与
  `NATIVE_TYPES`，以及 `ipc/handlers/memory.py` 里按 provider 类型分派的分支。
- 工厂 `build_memory_provider` 只接受 `independent`，`MEMORY_PROVIDERS` 只剩一个值；
  `SORA_MEMORY_PROVIDER` 开关从声明、`app.py` 与生成物中一并移除（只剩一个取值的
  开关不是开关），`memory_write` 恒为真。
- 引用 native 的测试与评测脚本改写或删除：`test_memory_graphs.py`、
  `test_memory_injection.py`、`test_memory_ipc.py`、`test_memory_scope_access.py`、
  `test_memory_transfer.py` 改用 independent；纯 native 的三个测试与四个评测脚本删除；
  `memory_export.py`、`memory_scale_pressure.py`、`memory_scope_matrix_runtime.py` 收敛为
  只测 independent。
- 迁移 `0074_native_tables_retire` 删掉 `memory_scope_map` 与 `native_memory_suppressions`；
  0068/0069/0070 三条记录仍留在计划里（库里有它们的记录，移出计划会让这些库变成
  「不可定位」而被拒开）。ADR §5 的 memory_* 行同步去掉这两张表。

**验证**：记忆相关用例 151 passed；`test_memory_provider_factory.py`、
`test_adr_tables.py`、`test_provider_env_schema.py`、`doc_claims.py`（迁移计数 73）
与 ruff 全部通过；全量 pytest **5414 passed, 9 skipped**（54 分 14 秒）。

**未做**：`memory_scope_map` 与 `native_memory_suppressions` 两张表在已有库中由迁移
删除，旧数据不再保留；已运行的库需要跑一遍迁移才会落盘。

**文档**：docs/spec/memory-architecture-v2.md。

### 11.20 提示词只带与这句话有关的东西（2026-11-22）

**已交付**：

- 两个确定性判定加进 `core/src/sora/runtime/contributors.py`：`shares_topic`
  （去掉代词与虚词组合之后的中文 bigram 重合）与 `asks_about_us`（计数词与关系词
  同时出现才算在问这段关系）。
- 四条每轮无条件进入提示词的贡献者接上判定：`relationship.history` 只在对方问起
  这段关系时出现，措辞改成回答用的那一行；`reflection.list_active` 只留与这句话沾边
  的反思；`temporal.landmarks` 只留 label 沾边的纪念日；`episodes.list_open` 只留标题
  或摘要沾边的进行中经历。优先级、section 与可选可丢的注册保持不变。
- 本机 `state.db` 只读读数：有效互动 214 轮、相处 56 天、done 项目 0、活跃反思 0、
  纪念日 0、进行中经历 1。这台机器上每轮被去掉的是相处天数的播报与那一段经历。

**验证**：新增 `tests/test_prompt_relevance_gate.py` 10 项；`test_relationship_history.py`
7 项、`test_temporal_landmark_prompt.py` 7 项、`test_temporal_landmark_remove.py` 5 项
按新约定改写并加上「没沾边就不出现」的判定，四个文件 29 passed；结构门禁 70 passed；
`doc_claims.py` 与 `lint_scripts.py` 通过；ruff 全范围 All checks passed；全量 pytest
**5426 passed, 9 skipped**（45 分 07 秒，比上一节多 12 项，正好是这一片新增的测试）。

**未做**：判定是字面重合，换了说法而字面不重合的旧事仍然不会被想起；语义通道需要
embedding 或 decision 模型，属于另一片。

**文档**：docs/compose/spec/prompt-relevance-gate-20261122.md。

### 11.21 记忆查询理解：口语问句、类别范围与限定词（2026-11-22）

**已交付**：

- `MarkerObjectScope.complete` 默认 False；`color` 声明完整，`food` 与 `drink` 声明不完整，
  `food.query_markers` 补入 `吃`；`ObjectScopeRegistry.is_complete` 读取声明。
- 不完整 scope 只排序不删除事实；`_rank` 增加 `object_scope` 30.0 分；向量 `active_space`
  只对完整 scope 做对象过滤，颜色范围不能被向量通道绕过。
- `_Query.qualifier` 与 `query_qualifier`；`LegacyPatternInterpreter` 把限定词疑问句读成
  `predicate_only`；`reading_can_answer` 取代「读出谓词就关闭」的入口判定；4 条原 0 条
  问句现在取到正确事实。
- `RetrievalDiagnosis` / `RetrievalResult` / `retrieve_assertions_with_diagnosis`；
  `search_active_with_diagnosis` 供运行时使用；空槽位时按 `allow_when_lexical_empty` 重试
  一次语义通道；弃答文案按 `predicate` 是否为空、`predicate_row_count` 与
  `answerable_row_count` 的计数组合分流，`qualifier_unverifiable` 决定是否说明限定词没有记录。
- `GranularityGap(asked_level, recorded_level)` 与两段不夸大的 `g` 文案；问城市而记录为
  城市名时不再出现粒度提示。
- `encode_query_for_embedding(query, *, predicate=None)` 保留谓词标签、时效词与归一化问句
  原文；新增 `QUERY_EMBED_TEXT_VERSION = "query-words-v1"`，事实编码不变。

**验证**：修复轮新行为测试 36 passed，验收文件集 271 passed；
全量 pytest 5469 passed, 9 skipped（27 分 24 秒）；结构门禁 40 passed；ruff All checks passed；
`DOC_CLAIMS_OK` 与 `LINT_SCRIPTS_OK` 出现。弃答文案按 `predicate`、`predicate_row_count`
与 `answerable_row_count` 的计数组合分流；重试为空时第二次读法记在 `retry_interpreted_as`。
记忆管理页 E2E 豁免：独立记忆 provider 对 `我喜欢什么` 返回 0 条（`bigram_overlap`
至少 2 个共享二元组），失败早于本片且路径不在本片 diff 内，`MEMORY_UI_E2E_OK` 未取得。

**未做**：真实模型上的排序变化未验证；18 条夹具不依赖向量通道；标记表完整性由声明方
逐条判断；非目标包括扩类别词表、用余弦阈值判定能否回答、改 IPC / 协议 / HTTP 与
独立记忆库表结构。

**文档**：docs/compose/spec/memory-query-understanding-20261122.md。
### 11.22 记忆词表登记（2026-11-23）

**已交付**：

- `core/src/sora/cognition/vocabulary.py` 成为谓词、原型、种子与语言资源的唯一声明点；
  20 个谓词、22 个原型、3 份语言资源都只在这里写一次。
- `_PREDICATE_EMBED`、`PREDICATE_PROTOTYPES`、`_USER_CUES`、`_ATTRIBUTE_QUESTIONS`、
  `MULTI_VALUED_PREDICATES`、`VERB_PHRASE_PREDICATES`、`_SEMANTIC_SEEDS` 与两处时间线索
  全部改为派生视图，数据不复制。
- 情绪词从三份合成一份：`memory/encode.py`、`memory/salience.py`、
  `presence/group_chatter.py` 共用 `language_terms("emotion")`。
- `_ATTRIBUTE_QUESTIONS` 按模式长度降序展开，修掉「不喜欢的东西」被「喜欢的东西」
  先匹配、把否定读成 likes 的缺陷。

**验证**：全量 pytest 5511 passed, 9 skipped, 0 failed（28 分 08 秒）；结构门禁 40 passed；
ruff All checks passed；`DOC_CLAIMS_OK` 与 `LINT_SCRIPTS_OK` 出现。新增
`tests/test_vocabulary_registry.py` 10 条锁住派生视图与声明逐项相等。

**未做**：`encoding.py` 的十二张词表（约 250 项）与 `persona/registry.py` 的八张围栏词表
仍在原处，判定权还没有交给声明或模型；`QUERY_FUNCTION_WORDS` 与 `_NEGATION_HEADS` 还没进
`LANGUAGE_RESOURCES`；本片只搬声明，不改判定语义。

**真实数据读数**（用户自己的 `%LOCALAPPDATA%\Sora\data`）：214 轮对话只写出 1 条断言
（`user/likes/喝咖啡`）。200 条 `user_turn` 证据里 115 条带消息聚合的批次头，剥掉批次头后
事实从 1 条变 3 条。写入产出率是本阶段的真实瓶颈，工单在
`.scratch/memory-query-understanding/issues/03-batch-header-eats-facts.md`。

**文档**：docs/compose/spec/memory-vocabulary-registry-20261123.md。

### 11.23 记忆页口语短查询与旧证据批次头回填（2026-11-24）

**已交付**：

- `sora/memory/text.py` 的 `bigram_overlap` 先复用 `QUERY_FUNCTION_WORDS` 去虚词，
  再按剩余内容二元组判定；内容二元组 ≤2 且正好等于剩余内容时放宽到 `minimum=1`，
  没有内容二元组时只允许包含剩余实字的原查询二元组回退。
  「我喜欢什么」「我爱喝啥」能命中，「在吗」「哦」「嗯嗯」「你好」仍为 0；
  `食物0` 在 bigram 路径一条不放行，精确匹配仍由 store exact 路径负责。
- 新增 `core/scripts/backfill_batch_header_evidence.py`：默认 dry-run，`--apply` 自动备份，
  Core 运行即拒绝；只处理主人私聊来源证据，剥掉批次头后逐条走
  `extract_user_assertions` → `CognitiveCommitter` → `CognitionStore.upsert_assertion`，
  断言挂回原 evidence id，并按运行时映射镜像到 provider。重复运行不新增断言。

**验证**：相关测试 19 passed；24 条真实问句与 16 条闲聊句的前后对照见
`docs/compose/spec/memory-page-spoken-query-20261124.md`。真实库只读复制；回填在拷贝库
dry-run 得到 115 条证据、65 条主人私聊、50 条 Gateway 跳过、2 条新增事实，
`--apply` 后断言与来源 id 挂回正确、provider 镜像为中文叙述，第二次 `--apply` 为
`new facts: 0`。`e2e_memory.py` 因项目目录 ACL 导致 Core 启动 107 `pyvenv.cfg` 读不到，
未取得 `MEMORY_UI_E2E_OK`，已记录原因。

**未做**：真实数据目录未执行 `--apply`，等用户确认后自行运行；旧库里的批次头情节
没有重写；语义召回仍沿用字面证据唯一放行。

**文档**：docs/compose/spec/memory-page-spoken-query-20261124.md、
docs/compose/spec/batch-header-evidence-backfill-20261124.md。

