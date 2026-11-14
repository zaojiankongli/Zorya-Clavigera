# 架构演进提案 v2.1：生活轴扩展准备（2026-10-12）

状态：**已采纳并落地（2026-10-12，R1-R5 首批；R1 于同日收尾批全部完成，见 §8；§7.2 开放议题与 R5 更正见 §9）**。用户拍板：五片全
部采纳，R1 渐进迁移（机制 + life/capability 两域先行，其余域随功能片
顺手迁）；下一功能大片选 Needs 信号层。实施记录见 §6。

`companion-architecture-v2.md` 的修订候选：采纳的条目回填 ADR 原文，
不采纳的记录决定与理由。目标读者是「下一批生活切片的作者」——
按这里的缝位与端口扩，不再改中枢。

## 0. 前提：什么是已经好的（不要动）

盘点确认四个注册表已经是真实的扩展点，新能力优先挂它们，不建平行机制：

| 扩展点 | 位置 | 已承载 |
|---|---|---|
| `PromptAssemblyRegistry` | `runtime/prompt.py`（不可变 profile，priority+section 预算竞争） | 12 个 prompt 贡献者，优先级可测 |
| `FaceRegistry` + SLOTS | `capability/faces/`（resolver 单一事实源） | 七个模型面、五槽位 |
| `ToolRegistry` | `capability/tools.py`（可见性+check_fn+能力门） | 工具面 |
| `CapabilityCatalog` | `capability/catalog.py`（DomainRegistry 协议） | 两域挂载 |

以及三条不能破的既有纪律：零 Provider 回落是常态形状；发言权唯一
（模型面切片已闸）；prompt 贡献者低于记忆事实的优先级（11.4 量过）。

## 1. 五条缝（全部实核，按即将顶到的顺序）

### S1 主动性生产者硬编码（M4 剩余工作第一个撞上）

`run_life_producers`（life_loop.py）与心跳里 `run_care_offer_producer`
是手写调用链。M4 剩余工作包——Needs 驱动的目标激活、Agenda 提醒、
仪式候选、Energy 负荷调节——每一个都要再改一次心跳函数和 app.py。
按路线图这至少是 6-8 个新生产者。

**提案 A1：ProducerRegistry。** 生产者也走注册表（与 face/tool 同构）：

```python
@dataclass(frozen=True, slots=True)
class ProducerSpec:
    producer_id: str                    # "care_offer" | "agenda_due" | ...
    handler: Callable[..., Awaitable[ProducerReport]]
    # 声明依赖的 store 句柄名；心跳按此从 ctx 取，装配期校验缺失即拒
    requires: tuple[str, ...] = ()      # ("initiatives", "relationship", ...)
    schedule: str = "tick"              # tick | daily | manual（tick 默认）
    enabled_when: Callable[[], bool] | None = None  # 阶段/配置闸（care 的挚友门）
```

心跳变成「遍历可用生产者 → 汇总 ProducerReport → 统一 surface」。
`enabled_when` 吸收 care_offer 的阶段闸，`requires` 吸收装配散落的
`if relationship is not None`。既有两个生产者迁移为首批注册项——
迁移本身就是对新形状的验收。

### S2 handle_command 2164 行 / 126 分支（每个新能力都加 5-8 个 if）

`ipc/server.py` 的巨型 if 链已到改动成本拐点：生活片加了 6 个分支、
模型面片改了 4 处、每次都在 2000+ 行里定位。ADR §7 说「versioned
commands」但没说形状。

**提案 A2：命令注册表（handler map）。** 每域一个模块，导出
`handlers: dict[CommandType, HandlerFn]`；`handle_command` 收敛为
查表 + 统一错误包装：

```python
# ipc/handlers/life.py
HANDLERS: Handlers = {
    CommandType.LIFE_STATUS: life_status,
    CommandType.LIFE_OVERRIDE_SET: life_override_set,
    ...
}
```

`CoreContext` 保持不动（它是依赖包，不是分发机制）。迁移策略：
**只搬不改**——每域搬到 `ipc/handlers/<域>.py` 原样搬运，一次一个域，
`git diff` 可审；全部搬完后 `handle_command` 剩 ~30 行。协议 schema
（`generate_protocol.py` → TS）不受影响，CommandType 枚举不动。

### S3 壳状态是纯拉取（生活轴要求「她变了壳跟着变」）

现有 `*.updated` 广播只有 9 种、各自手写。生活轴会加：阶段迁移
（朋友→挚友的时刻应该有仪式感）、phase 翻转（她下班了）、兴趣新增长度。
每个都手写 emit 会重演 126 分支的广播版。

**提案 A3：统一 `life.snapshot_changed` 广播节流泵。** 不做通用事件
总线（过度设计）；只给**生活状态簇**加一个变更检测泵：心跳尾部比对
`{phase, stage, top_interests_digest}` 哈希，变了才 emit 一次
`life.snapshot_changed {snapshot}`。壳的 CompanionLifeCard 收到即刷新，
其余卡片不动。变更检测在 Core（单一事实源侧），壳保持无脑渲染。

### S4 runs.py 2895 行（生活叙述要挂它，先分）

RunController 混着四件事：回合编排、prompt 贡献者方法、认知提交
编排、预算闸。生活片的 prompt 挂钩（`_prompt_self_life` 等私有方法）
已经长在里面；Needs/Energy 的「表达长度调节」还要再进去。

**提案 A4：prompt 贡献者出走到自己的模块。** `_prompt_*` 方法群搬去
`runtime/contributors.py`（纯函数 + 显式依赖参数），RunController 持
handler 映射表（它已有 `_prompt_handlers` 机制，搬完反而更贴既有设
计）。**不动回合编排本身**——那是热点路径，稳定性优先，等有第二个
消费者再谈。

### S5 store 层建表散（迁移 42 个但 ensure_schema 各自为政）

CompanionLifeStore、InitiativeStore 等十几个 store 各自 `CREATE TABLE
IF NOT EXISTS` + 迁移双轨。新表（needs 读数、agenda 条目）每加一个
就多一份双轨模板代码。

**提案 A5（轻）：不建 ORM/Repository 层**（ADR 明言无需每表仓储），
只把「建表 SQL 常量 + ensure + 迁移函数」的重复形状收进
`store/db.py` 一个 `register_tables(id, ddl, migration)` 助手，新表一
处声明双轨自动。存量不回迁（收益不抵 churn）。

## 2. 将来要加的东西落在哪（对照回答「方便扩展」）

| 计划中的能力（来源） | 位置 | 需要的新缝？ |
|---|---|---|
| Needs 八信号（goals-life §2） | 新表 + **ProducerRegistry** 注册 `need_decay` 生产者 + prompt 贡献者（低优先级段） | 否——A1/A4 覆盖 |
| Agenda 提醒（§7） | prospective 模式扩 + `agenda_due` 生产者 + `agreement` 类候选 | 否 |
| Energy 负荷（§8） | 读模型调用/回合统计的 store + `energy` prompt 贡献者（控制表达长度） | 否 |
| 仪式触发（M4 五层时间） | 仪式表加 source 列（设计决定已挂账）→ `ritual_due` 生产者 | 否（列迁移仍需设计） |
| 兴趣自动识别 | 聊天提交钩子上挂兴趣匹配（记忆片负责，不进生活轴） | 独立片 |
| 五层时间/缺席恢复（M4） | temporal 模式扩展，`rejoin` 事件走 S3 的快照泵 | 否 |
| 她主动设覆盖（「我今天想休息」） | care 候选家族 + 同意后写 override——复用 initiative 仲裁 | 否 |
| MCP 工具（X3） | ToolRegistry 既有契约 | 否 |
| 本地推理 worker（X2） | FaceRegistry 新 family + builder | 否 |

结论：**没有需要新建的横切机制**；五条缝修完，M4 剩余工作全部是
「注册表加条目 + 表 + 测试」的局部改动。

## 3. 不做什么（防过度设计）

- **不做通用事件总线/EventStore**：广播面 9 种、快照泵一种，够；
  事件溯源 ADR §4.3 已明确不做。
- **不做插件运行时**：ADR §6.3 明言不扫描用户目录执行 Python；
  生产者/命令注册表都是**编译期**注册，不是运行时插件。
- **不动 RunController 回合编排**、不引入 LangGraph（ADR 已留
  TaskRunner 端口，等真实需要）。
- **不建 Repository/ORM 层**：SQL 手写在仓库里是被认可的风格。
- **不动协议版本**：所有提案向后兼容（命令集只增、事件只增）。

## 4. 分片路线（每片独立可验收，顺序即依赖序）

| 片 | 内容 | 验收 | 规模预估 |
|---|---|---|---|
| R1 | A2 命令注册表：按域搬 handlers（先搬 life + capability 两个新域验证形状，再批量） | 126 分支 → 查表；全量 pytest 绿；协议 TS 再生成无 diff | 中（纯搬运） |
| R2 | A1 生产者注册表：两个既有生产者迁入 + requires/enabled_when 闸 | 心跳无业务知识；care 阶段闸由 spec 声明；测试等价 | 小 |
| R3 | A3 生活快照泵 + 壳订阅 | 阶段/phase 变更 ≤1 个 tick 内壳刷新；无变更无广播（安静纪律） | 小 |
| R4 | A4 prompt 贡献者模块化 | RunController −400 行；贡献者单测不再构造完整控制器 | 小 |
| R5 | A5 建表助手 | 新表声明一处；0043 起用（首个用户：needs 表） | 小 |

R1 最大且零风险（编译器验证的搬运）；R2-R5 都小。全部完成后
server.py 预计 ~400 行、app.py ~450 行、runs.py ~2400 行，
每个都回到「一屏能读完改动上下文」的规模。

## 5. 与既有权威文档的关系

- 采纳后：ADR §7 补一句「命令处理按域注册表分发」；§4.1 模块布局
  加 `ipc/handlers/`；本提案归档为决策记录。
- goals-life-v1 不变（它定义领域模型，本提案只定承载形状）。
- 路线图 M4 验收口径不变；R1-R5 是其基础设施前置，可在 M4 工作包
  间隙逐片落地，不需要一次性冻结。

## 6. 首批实施记录（2026-10-12）

| 片 | 落地 | 备注 |
|---|---|---|
| R1 | `ipc/handlers/`（`__init__` 定纪律 + life 6 命令 + capability 1 命令）；`handle_command` 头部查表、双域声明冲突即拒 | 渐进策略定案：剩余 ~115 分支**不集中搬迁**，哪个域有功能片改动就顺手迁哪个域（搬运零风险靠编译器+测试验证，但集中搬的审阅成本高于收益） |
| R2 | `application/producers.py`（ProducerRegistry：requires/optional/enabled_when/schedule）；心跳遍历注册表，单生产者异常不断 tick；B3 两生产者迁入为首批 | care 的阶段闸留在 handler 内——enabled_when 是同步闸，relationship 读数是异步的；将来同步闸（env 开关）用 enabled_when |
| R3 | 心跳尾部快照泵：phase/summary/stage/兴趣 digest 变更检测，稳定状态零广播；`life.snapshot_changed` 事件；壳 `lifeSnapshot` ref + 卡片 watch（推送优先、拉取兜底） | |
| R4 | `runtime/contributors.py`（11 个 prompt 贡献者函数，显式 store 参数）；RunController 绑定 map；runs.py 约 −170 行 | `_append_baseline_facts` 留守（回合路径内联，非 handler）；测试从「构造完整控制器」变「直调函数」 |
| R5 | ~~`store/db.py` 增 `register_tables/table_statements`；companion_life 0042 双轨收敛为首个消费者（DDL 一处声明）~~ **更正（§9）：登记表从未被读取，0042 实际是三份 DDL 且已漂移；改为共享 `ensure_*_tables(conn)` 可调用对象，登记表删除** | 存量 store 不回迁（收益不抵 churn）；新表起用 |

偏差与决定：

- R1 原预估「全部搬完后 server.py ~400 行」改为渐进——首批只迁两域，
  server.py 仍 ~2100 行；缝已修（新增能力不再加分支），存量随片消化。
- R2 的 `enabled_when` 异步闸限制记入 docstring，防后来者把 async 塞进
  同步签名（首版实现里写坏过一次，删了）。

## 7. 反思与第二批修正（2026-10-12，同日晚）

首批落地后带着怀疑重读了一遍，四个实锤（全部已修 + 加测试固定）：

| # | 缺陷 | 为什么第一轮没抓住 | 修法 |
|---|---|---|---|
| F1 | **R2 requires 空转**：生产者用闭包注册，声明式依赖机制建成即死代码 | 测试测了 registry 单元行为，没测「真实装配是否用声明式」 | 两生产者改 `requires=("initiatives",...)` 声明式注册；`ctx` 补 `intentions` 属性；源码 pin 测试防回退 |
| F2 | **协议漂移**：`life.snapshot_changed` Core 在发，EventType 枚举没有它 | pytest 只测 Core 侧；协议 TS 只查 CommandType 不查事件面（见 S7） | 枚举补 `LIFE_SNAPSHOT_CHANGED`；测试直接断言枚举可解析该事件 |
| F3 | **快照泵被 autonomy 绑架**：泵住在 `_life_tick` 里，而心跳默认关（`AutonomyPolicy.enabled=False`）——默认安装下生活卡永远收不到推送 | e2e 走拉取路径（挂载时 load），推送路径无测试 | 泵分独立 asyncio 任务（90s，`_pump_forever`），无条件启动、随 finally 取消；源码 pin：tick 体内无 snapshot 字样 + startup 有独立任务 + 心跳仍条件启动 |
| F4 | **handlers 反向 import**：`handlers/life.py` import `server._now_local` 私有函数——表分发引入反向边，特定 import 序下成环 | 纯搬运纪律盯了逻辑没盯依赖方向 | `now_local()` 落 `handlers/__init__`，server 反向委托；测试扫全部 handler 模块断言无 `from sora.ipc.server import` |

### 7.1 反思的方法论沉淀

四条里三条的共同根因：**只测了单元没测装配**。registry 单测绿 ≠ 装配真
用它；Core 发事件 ≠ 协议声明它；泵代码存在 ≠ 默认路径会跑到它。新增的
四条 pin 测试全是「读 app.py/枚举源码断言接线形态」——这类测试廉价且
防回退，今后每个架构片标配：**机制测试 + 装配 pin 各至少一条**。

### 7.2 研究记录：仍开放的结构性议题（不急，记录在案；2026-10-12 已逐条处理，见 §9）

- **S6 CoreContext 膨胀**：ctx 已 40+ 属性，每片都在加（本批又加了
  intentions/companion_life/selected_faces）。它现在是「依赖包 + 半事件
  总线」双角色。方向的选项：a) 接受（显式优于魔法，成本是构造签名长）；
  b) 按域分组（ctx.life / ctx.voice...）。倾向 a + R1 渐进迁移自然收缩
  server.py 后再评估——现在分是审美驱动，不是痛驱动。
- **S7 事件面无清单**：F2 的根因之一。CommandType 有枚举+TS 生成，
  **emit 的事件没有等价门**。轻修：generate_protocol.py 的 TS 生成已含
  EventType（F2 修后 TS 会更新）；再进一步可在 protocol 包加「Core 实际
  emit 集合 ⊆ EventType 枚举」的静态扫描。留给下一片（Needs）顺手做。
- **ADR 表组漂移**：ADR §5 建议表组（`needs`/`body_state`/`schedule_
  definitions` 等）与实际迁移 41 项的差异没人核对。方向：R5 的
  register_tables 有了单一 DDL 登记处，可以派生「实际表清单 vs ADR 表组」
  对照报告，ADR 修订时用。不阻塞任何片。

## 8. 收尾批（2026-10-12，同日晚二）

外部架构审查后的收尾，四项全部落地：

| 项 | 落地 | 证据 |
|---|---|---|
| R1 剩余迁移 | §6 的"渐进迁移"改为一次性完成：剩余 101 个分支搬入 13 个域模块（`ipc/handlers/{system,presentation,conversation,memory,project,self_model,autonomy,continuity,copresence,inner,voice,care,onboarding}.py`）；`server.py` 2124 → 394 行，`handle_command` 只剩版本检查 + 查表 | 每个搬出的函数体与原分支 AST 逐一比对相同；唯一丢弃的是不可达的重复 `identity.get` 分支（第二个永远不会执行）。`tests/test_ipc_dispatch.py`：每个 `CommandType` 必须有处理器、`handle_command` 不得再出现按类型分支。`identity.snapshot` 在协议里声明但从来没有处理器，列为已知缺口 |
| 分层门禁 | `tests/test_architecture_layers.py`：L0 基础 → L6 组合根七层，只许向下 import（含函数内延迟 import）；三条现存上行例外写明理由（config→application 类型、config→vault DPAPI、store.db→cognition.lifecycle 历史迁移） | 三个负对照：在 runtime/__init__ 重导出 eval、在 cognition 加延迟 import runtime、在 handler 里 `from sora import evaluation`，三者都被拦下 |
| 评测代码隔离 | `runtime/__init__` 删除对 `lifecycle_eval` 的重导出（无人使用），这是评测代码进入生产 import 路径的唯一入口；同一测试要求所有评测/测量模块从 `sora.__main__` 不可达 | 没有挪动文件：PyInstaller 只收集可达模块，所以"不可达"才是真正要守的性质，移目录只是形式 |
| 回合编排分段 | `_run_stream_body` 913 → 514 行：检索/元认知/记忆事实段落抽成 `_build_memory_context`，工具定义抽成 `_tool_context`，检索 trace 回写抽成 `_record_context_trace`；流式循环未动（闭包共享可变状态，动它等于重新设计） | 三段 AST 与原文相同（含 SQL 字面量字节）。fail-soft 的 `try/except` 随段落一起进入方法内，保证部分构建失败时已赋值的 trace_id 仍会回写，与原语义一致。`test_lock_reentrancy` 的 `_memory_lock` 结构检查扩到这三个新方法（原检查实际只覆盖 `_run_stream`） |

ADR 同步修订为 v2.2（`companion-architecture-v2.md` §0）：把 Alembic / APScheduler /
keyring / pydantic-settings / jieba / Pinia / Naive UI / Vitest 等从"采用"改为如实记录，
§4.1 换成真实包结构与分层，§4.2 写明没有进程内写队列。
`tests/test_adr_packages.py` 把 §3.1 表与 `pyproject.toml` 绑定，防止再次漂移。

## 9. 收尾批二：§7.2 开放议题逐条处理（2026-10-12，同日晚三）

| 项 | 结论与落地 | 证据 |
|---|---|---|
| `identity.snapshot` 缺口 | 自 9a4d0eb 引入起就没有处理器（接线文档写着已交付）。实现为**只读**：返回当前身份版本。写入身份版本只走 `identity.drift`——`detect_drift` 在写入版本的同时记录漂移，若 snapshot 也能写，客户端就能绕过漂移审计改立场 | `test_wire_care_backup::test_identity_snapshot_is_read_only_ws`（先读空、drift 写入、连读两次版本不变）；`test_ipc_dispatch` 的 `KNOWN_UNHANDLED` 清空；负对照：去掉注册两条测试都失败 |
| S7 事件面无清单 | 已在此前由 `tests/test_protocol_surface.py` 落地（emit 字面量 ⊆ EventType + TS 生成一致），§7.2 的"留给下一片"是过期描述 | — |
| S6 CoreContext 膨胀 | 量化后**不按域分组**：61 个属性里 41 个只有一个域在用，分组是机械搬运，不解决真正的风险。真正的风险是：无类型检查器 + 处理器签名 `ctx: Any`，`ctx.relatonship` 这种拼写只在运行到那一行时才炸；以及构造后随手往 ctx 上挂状态，使它变成共享状态总线。新增 `tests/test_core_context_contract.py`：所有 `ctx.X` / `self.ctx.X` / `getattr(ctx, "X")` / `requires=(...)` 访问都必须是声明过的属性；构造后写入只许 `LATE_BOUND`（6 个，因循环装配）与 `SESSION_STATE`（6 个，处理器拥有的会话状态），各带理由；声明了无人读的属性算死字段 | 首跑即找出死字段 `episodes`（传入从未读取），已删；负对照：注入 `ctx.relatonship` 读取与 `ctx.scratch_flag` 写入，两条断言都拦下 |
| R5 建表单源（更正） | 复查发现 R5 与 F1 同病：`register_tables` 登记表**从未被读取**，0042 的 DDL 实际有三份（登记一份、`ensure_schema` 内联一份、迁移内联一份），种子行时间戳已经漂移（迁移用 SQLite UTC 秒、进程内用本地 isoformat）。0043 的 `ensure_needs_tables(conn)` 才是可行的模式。0042 改为同一模式（`store/db.py::ensure_companion_life_tables`，种子统一为本地 isoformat，与该模块其余写入一致）；登记表删除 | `tests/test_ddl_single_source.py`：全源码每张表只能有一条 `CREATE TABLE`（`schema_migrations` 自举例外）。全库扫描时唯一的重复正是 R5 声称收敛的那两张表。负对照：补一条重复 DDL 即失败 |
| ADR 表组漂移 | 实测：ADR §5 建议的 40 余张表里 18 张不存在，95 张实际表里 70 张不在任何表组。§5 的删除墓碑承诺核实成立（`memory_tombstones`，索引入队/重建 5 处检查），只是名字不同。表组表加"实际"列，逐行映射；调度表、谱系表标"未建"并写去向 | `tests/test_adr_tables.py`：全新迁移出的库与"实际"列双向核对 + "未建"行的原表名不得出现。三个负对照（删一张表的映射、列一张不存在的表、把已建行标未建）全部拦下 |

### 9.1 本批的方法论补充

R5 和 F1 是同一类缺陷：**机制建好了，但没有任何东西依赖它**。登记表、注册表这类"声明式基础设施"，
只有在某个东西读取它、并且读取结果能让测试失败时才真正存在。今后新增此类机制，验收里必须有一条
"去掉它会失败"的负对照，不能只看机制自身的单元测试。
