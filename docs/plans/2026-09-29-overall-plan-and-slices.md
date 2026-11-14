# Sora / 早空：总体计划与功能细分（2026-09-29）

> 定位：**执行排序文档**，不是新的路线图。产品行为以
> [产品规格](../spec/desktop-companion-revival.md) 为准，技术契约以架构 ADR 为准，
> 切片编号沿用 [路线图 §11](../spec/sora-overall-plan.md#execution-queue) 的 11.1–11.10，
> 不新增里程碑体系；与更早的 [11 系列实施计划](2026-09-26-roadmap-11-series.md)
> 互补：那份按切片列任务，这份回答「下一步先做什么、每一项服务于哪条总目标」。
> 冲突时按 `docs/README.md` 的层级处理，本文件排在最后。
>
> 撤下工作日估算（与路线图一致）。排序依据依赖与失败场景；唯一带日期的约束是 C4。

## 0. 怎么读

```text
总目标（§1，一句话 + 五条支柱 P1–P5）
  └─ 阶段（§3，A–E，每个阶段声明服务哪几条支柱）
       └─ 功能项（§4，A1…E6，每项写清：服务于 / 缺口证据 / 范围 / 验收 / 验证 / 不宣称 / 依赖）
追溯矩阵（§5）：支柱 → 阶段 → 功能项，反向也必须查得到；查不到的功能项不该做。
```

证据状态沿用仓库词汇，**不混用**：规则/设计 → 端口 → 运行时已接线 → 本地检查 →
真 Provider 历史报告 → 发布验收。本计划里「已核实」指我在 HEAD `cdd1189` 读代码/grep
得到的事实；「未核实」会明说。

## 1. 总目标与成功判据

**目标：** 一个住在桌面上、**连续生活、说话诚实、由用户掌控、可以交付给别人装**的伴侣。
不优化使用时长与消息数（[价值政策](../spec/value-policy-v1.md)）。

| 支柱 | 含义 | 可观察的判据（不是形容词） |
|---|---|---|
| **P1 连续** | 说过的事、纠正、约定跨重启跨日成立 | 换说法能找回；纠正后旧事实失效；共同项目停两周重启后恢复原产物与 next_step |
| **P2 有生活** | 她有自己的事在做，可中断可恢复 | 有真实产物与版本；用户开口即让出；关机/睡眠/锁定期间不补造经历；「近况」只显示 Core 已提交的事 |
| **P3 可信可控** | 不编造、可遗忘、可锁、不自动花钱 | forget 后所有派生路径不再引用；未配置 Provider 零外连；自主步骤需显式开关+预算；回复不编亲历 |
| **P4 有身体有声音** | 主窗/浮窗一个身体，一个音频 owner，能听能说 | 双窗无第二身体/第二播放 owner；打断即停；桌面用户能配置 ASR/TTS |
| **P5 可交付** | 别人的干净 Windows 上能装、升、备份、恢复 | 干净机安装、旧版迁移、双机恢复、签名链、跨日试用各有独立证据 |

## 2. 现状盘点（已核实）

**已经是真的（运行时已接线 + 本地检查）：**
单一 `CognitiveCommitter`（CAS+revision）；typed 来源引用与墓碑；抽取管线（规则优先、
语义预留，阈值仍为 `None`）与撤回通道；`InitiativeArbiter` 六道 fail-closed 门 + 用户回合抢占；
共同项目/贡献/取舍/next_step；Vault（DPAPI/密码 KEK）+ SQLCipher 页加密 + rekey；
Cubism 渲染 + 主/浮窗 body lease；分段 TTS 队列 + ASR 适配器（契约测试）；
身份版本化/回退；`persona.self_life` 声明 + 诚实栅栏；`ModelProviderError` 失败恢复。
上一轮记录：pytest 1393 passed / 9 skipped / 3 xfailed，81 份 compose 报告。

**核实出的缺口（本计划要补的）：**

| # | 缺口 | 证据 | 影响 |
|---|---|---|---|
| G1 | **没有自主运行时**：无调度/后台循环/可注入时钟 | `core/pyproject.toml` 无调度依赖；`app.py run_forever` 无后台任务；`life.py` 的 `decide_initiative` 只有测试调用；`InitiativeStore.propose` 无生产调用方 | P2 的核心（「有自己的生活」）目前只在文档里 |
| G2 | 约定只在用户回合里被想起 | `ProspectiveStore.propose` 唯一调用点 `runs.py:605`（`_prompt_intentions`） | 「表达出来的承诺必须能由调度实际兑现」（规格 §4.3）不成立 |
| G3 | **`SourcePropagationRegistry` 未建** | 全库无此符号；`sources.py` 只有 `_KIND_TABLES` 类型表；11.1 自述「世界知识/文化/实体 owner 尚未全接入」 | 新增自主产物若不先入表，forget 就会漏（P3） |
| G4 | 50,000+ 行 retention 夹具未建 | 现有 retention 测试是小行数 | 长期使用的保留/清理无规模证据 |
| G5 | 桌面用户没有 ASR 配置入口，且手工配置会被设置页保存抹掉 | 已核实：Core 的 `asr_settings()` 读进程环境与 `provider-env.json`（`config.py:116` 接受任意 `SORA_*` 键），所以**手工配置能生效**；但 `PROVIDER_ENV_ALLOWLIST`（13 项）无 `SORA_ASR_*`，`write_provider_env` 对非 allowlist 键「silently dropped」，`read_provider_env` 也过滤；`shell/src` 里只有 `useCompanion.ts` 出现 ASR，`ProviderConfig.vue` 没有 | 普通用户无法配置按键说话；手工写进文件的 ASR 项在下一次设置页保存时丢失（P4） |
| G6 | persona 栅栏残留（评审遗留） | `companion-self-life-20260928.md` 末节：stress 档丢弃不可观测、`_BODILY_CLAIM` 手写长正则、「不进静态 prompt」按 block id 判 | 诚实栅栏（P3）可被绕过或失效而不自知 |
| G7 | 理解质量的未做部分 | 同义宾语召回、语义阈值仍 `None`、possession/team 槽位缺、跨回合重要度未定 | P1 的「换个说法能找到」 |
| G8 | 制品早于最终代码 | 原生 no-bundle 与隔离冻结产物均早于最终 Provider/UI 修复 | 现有「冻结/原生」证据不覆盖当前代码 |
| G9 | 真模型质量未通过 | 远端 4 次合成请求均 ReadTimeout；`manual_review_required 2` 未消化 | 人格/流式/取消/长对话无真 Provider 证据 |
| G10 | 关停路径遗留 | 「SQLAlchemy shutdown CancelledError 输出未解决」 | 加调度任务后更容易放大 |

## 3. 总体计划：五个阶段

```text
A 地基与可信收口 ──┐            （P1 P3）
                   ├─▶ B 生活运行时 ──▶ B7 跨日验收 ─┐    （P2 P3）
C 理解质量（离线部分可并行）        （P1）              ├─▶ E 发布收口 （P5）
D 身体与声音（D1 可并行）           （P4）              ┘
```

| 阶段 | 服务支柱 | 为什么在这个位置 | 进入条件 | 完成条件 |
|---|---|---|---|---|
| **A 地基** | P1 P3 | 自主工作会产出新的派生对象（候选/产物/贡献）；**守卫必须先在唯一必经之路上**，否则先做 B 再补传播就是本仓第 16 次同类回归 | 无 | A1 完成；A2–A5 各自有本地证据 |
| **B 生活运行时** | P2 P3 | 最大缺口 G1/G2，也是「有自己的生活」这条产品目标的实体 | A1 完成（A2–A5 可并行） | B1–B6 纵向闭环通过；B7 的本地部分通过 |
| **C 理解质量** | P1 | 独立于 B，可并行；离线数据集不需要任何 key | 无（C2/C4 需用户提供条件） | C1 数据集+评分器就绪；C2 只在数据支持时才开 |
| **D 身体与声音** | P4 | D1 是小而卡脖子的接线；其余依赖用户的设备/授权 | 无（D2–D4 需外部条件） | D1 完成；D2–D4 按外部条件到位情况关闭 |
| **E 发布** | P5 | 最后收口；E0/E2 是本地可做的准备，不关闭发布门槛 | B、D 的适用范围本地验收 | 对应 11.10 四条验收各有独立证据 |

**关键路径：** A1 → B1 → B2 → B3 → B4 → B5/B6 → B7。其余项目不在关键路径上，可穿插。

## 4. 功能细分

每项格式：**服务于**（追溯到 §1 的支柱与 §3 的阶段）· **缺口** · **范围** · **验收** · **验证** · **不宣称** · **依赖/外部条件**。
「验证」里的命令均在 `core/` 下运行；通用门见 §6。验收用结构性断言（SQL 条数、EXPLAIN 计划、
行为/状态），不用毫秒。

### 阶段 A：地基与可信收口

#### A1 `SourcePropagationRegistry`（对应路线图 11.1 剩余、11.9 验收）
- **服务于：** P3、P1；阶段 A；**B3/B4 的前置**。
- **缺口：** G3。
- **范围：** 新建静态、不可变、allow-listed 的注册表，每种来源类型一行：可影响的 owner、派生表、
  上下文 source、索引 outbox、失效动作。`forget` 在同一 revision 边界内关闭来源与已注册派生对象；
  **未知 owner 不得静默保留**（fail-closed）。先补：initiative 候选、shared_project_*、世界兴趣、
  culture、inner；顺带把 reflection 的任意证据引用补上存在性/类型校验（11.1 自述遗留）。
- **文件：** `core/src/sora/cognition/sources.py`（`_KIND_TABLES` 旁）、`cognition/lifecycle.py`、
  `cognition/indexing.py`；`tests/test_forget_propagation.py`（新建）。
- **验收：** ① `_KIND_TABLES` 的每个 kind 在 registry 里都有行——**删一行测试必须变红**
  （counter-probe，不是名字式栅栏）；② forget 一条来源后，检索/prompt/working memory/Episode/反思/
  项目派生对象/主动候选都不再返回旧值；③ 新证据可重新学习；④ 并发 forget、取消、重启、时钟回拨
  不绕过 revision。
- **验证：** `uv run pytest -q tests/test_forget_propagation.py`；`eval_runtime_memory_lifecycle.py` 与
  `eval_shared_project_lifecycle.py`（经 `eval_all.py`）；`explain_hotpaths.py` 确认无新增全表扫描。
- **不宣称：** 不写「全域删除完成」，除非 registry 覆盖表里没有「未接入」项；物理擦除/远端索引另论。
- **依赖：** 无。

#### A2 50,000+ 行 retention/cleanup 夹具（11.1 剩余）
- **服务于：** P3、P1（长期使用）；阶段 A。 **缺口：** G4。
- **范围：** 生成 ≥50,000 行的合成库（evidence/assertion/episode/reflection 按真实比例），
  跑 `apply_retention` 与批量删除；验证索引、WAL checkpoint、中途失败重试可重入。
- **文件：** `core/scripts/db_growth.py`（扩展）、`core/scripts/explain_hotpaths.py`、
  `core/src/sora/cognition/reflection.py`（`RetentionStore.apply_retention`）；测试放 `tests/`。
- **验收：** 清理无失败；SQL 条数与 `EXPLAIN QUERY PLAN` 命中既有索引或**明确记录允许的扫描**；
  失败注入后重跑得到同一终态。
- **验证：** `uv run python scripts/db_growth.py`；`scripts/explain_hotpaths.py`；
  `scripts/stmt_attribution.py --turns 10`；`scripts/perf_all.py --json-out dist/perf-suite-full.json`。
  性能结论写 SQL 条数与计划，不写毫秒。
- **不宣称：** 合成夹具不是真实用户库；不外推到 100 万行。
- **依赖：** 无（可与 A1 并行）。

#### A3 persona 诚实栅栏收尾（评审遗留 G6）
- **服务于：** P3；阶段 A。
- **范围（按代价排序）：** ① 给 section `persona` 配 `ContextBudgetSpec`，并把「装配前被预选淘汰」
  透出到 trace（stress 档 `included=[]` 且 `dropped=[]` 的不可观测问题）；② `_BODILY_CLAIM`
  改写为声明元组 + `predicates.alternation()`（仓库惯例），词表**对着负例长**；
  ③ 「不进静态 prompt」契约不再按 block id 判；④ 陈旧数字（`memoryLabel()` 写 5 个谓语，现为 12）；
  ⑤ priority 65/95/100、salience `*10` 命名常量。
- **文件：** `core/src/sora/persona/registry.py`、`persona/dialogue_eval.py`、`runtime/runs.py`
  （`persona.self_life` 贡献）、`tests/test_persona_self_life.py`。
- **验收：** stress 档丢弃在 trace 可见（`context_drop_count` 不再恒 0）；改 block id 后契约测试
  仍红（counter-probe）；`own_life_accuracy`/`truth_boundary_accuracy` 保持 1.0，10 例词表回归全绿。
- **验证：** `uv run pytest -q tests/test_persona_self_life.py tests/test_memory_encoding.py
  tests/test_predicate_labels.py`；`scripts/eval_persona_dialogue.py`。
- **不宣称：** 元组化不等于「不会漏词」；`manual_review_required 2` 由 G9 处理，不在这里消化。
- **依赖：** 无。

#### A4 加密备份/恢复演练与跨设备密钥流程（11.6 开放、E4 前置）
- **服务于：** P3、P5；阶段 A。
- **缺口：** 路线图 11.6「加密备份/恢复演练、跨设备恢复」；`release-readiness` [B] 第二项：
  convenience 模式密钥随 DPAPI current-user 绑定本机，跨设备需要导出/rekey 流程。
- **范围：** 本机先做：privacy 模式在**另一个 data root** 用密码恢复加密库与对象；
  convenience 模式设计并实现「导出恢复密钥/换设备 rekey」的最小流程；错误密钥不创建空库覆盖旧库。
- **文件（入口，细节实现前先读）：** `core/src/sora/application/vault_service.py`、
  `core/src/sora/store/sqlcipher_driver.py`、`tests/test_rekey_and_restore.py`、`backup.*` IPC。
- **验收：** 恢复后数据库页头非明文、FTS/迁移可用；错误密码 fail-closed 且字节不变；
  锁定后恢复出的库同样受锁。
- **验证：** `uv run pytest -q tests/test_rekey_and_restore.py tests/test_sqlcipher_encryption.py
  tests/test_vault_db_key_wiring.py`；`scripts/upgrade_drill.py`。
- **不宣称：** 同机不同目录不是「另一台设备/另一个 Windows 用户」；真正的双机恢复归 E4。
- **依赖：** 无。

#### A5 关停路径卫生（G10，B2 前置）
- **服务于：** P3、P5；阶段 A。
- **范围：** 复现并消除 serve 关停时 SQLAlchemy `CancelledError` 输出；为后续后台任务定关停顺序：
  先停调度 → 取消进行中的自主步 → 再关引擎。
- **文件：** `core/src/sora/app.py`（`run_forever`）、`ipc/server.py`。
- **验收：** Ctrl+C / 壳退出无未处理异常输出；退出码 0；在飞的写事务要么完整要么回滚。
- **验证：** `scripts/watchdog_check.py`、`scripts/soak_run.py --restart-after N` 观察重启恢复。
- **不宣称：** 干净退出不等于崩溃恢复（崩溃另有 `recover_incomplete_after_restart`）。
- **依赖：** 无；建议先于 B2。

### 阶段 B：生活运行时（最大缺口，P2 的实体）

约束（来自设计复核，全部是硬边界）：**不假装出门上班**；离线显示「暂停/还没开始」，
不用随机日记填时间线；自主工作**默认关闭**、显式开关+预算，默认不产生计费请求；
用户说话优先；SQLite + 现有提交器仍是唯一事实源，不另起第二套事实库或多智能体。

#### B1 可注入时钟（G1 的前置）
- **服务于：** P2、P3；阶段 B；**也是 E2 与所有多日测试的前置**。
- **范围：** 新增 `Clock` 端口（默认系统时钟，含本地时区——`quiet hours` 用本地时区），
  让 `InitiativeArbiter`、`InitiativeStore`（`expires_in`）、`ProspectiveStore`、
  `TemporalRitualStore.reconcile_missed`、`runs.py` 的裸 `datetime.now(UTC)`
  都从注入的 clock 取时间。测试用 `FakeClock`。
- **文件：** `core/src/sora/application/life.py`、`cognition/prospective.py`、`runtime/runs.py`、
  `runtime/timing.py`、`app.py`（装配）。
- **验收：** 上述路径静态扫描无裸 `datetime.now`（allowlist 扫描测试，放行项逐条写理由）；
  FakeClock 跳过 23:00→07:00 时 quiet hours 行为可复现；行为与旧默认一致（不改现有用例语义）。
- **验证：** `uv run pytest -q`；`scripts/eval_all.py`（`eval_shared_project_lifecycle.py` 的 SP-09
  多日时间线改由 FakeClock 驱动，结果不变）。
- **不宣称：** 时钟可注入 ≠ 已有调度；不改变 revision 的「不依赖墙钟」原则（11.1）。
- **依赖：** 无。

#### B2 生命节拍（scheduler / tick）
- **服务于：** P2、P3；阶段 B。 **缺口：** G1。
- **范围：** Core 内**单个** asyncio 任务，在 `run_forever` 装配、随 ctx 关停；**不引入
  APScheduler 等新依赖**（单进程 asyncio 足够，`pyproject.toml` 现无调度依赖）。
  总开关 `autonomy.enabled` 默认 **false**；关闭时不启动任务。每个 tick 有硬上界（最多产生 N 个候选、
  最多执行 1 个自主步）。睡眠/唤醒：唤醒后只做**一次**合并 reconcile，不逐个补发。
  Vault sealed、用户回合进行中（busy）、pending tools 时不执行。
- **文件：** `core/src/sora/app.py`、新建 `core/src/sora/application/life_loop.py`、
  `application/life.py`。
- **验收（FakeClock）：** 时钟一次跳 8 小时 → 至多 1 次合并，而不是 8 次补偿；用户回合期间零执行；
  vault sealed 期间零执行；关闭开关期间零执行；关停时任务先于引擎取消（A5）。
- **验证：** 新建 `tests/test_life_loop.py`；`uv run pytest -q`；`scripts/soak_run.py --restart-after N`。
- **不宣称：** 「后台在跑」不代表她在做事——B2 只提供节拍，做什么由 B3/B4 决定。
- **依赖：** B1、A5。

#### B3 主动候选生产者（无 Provider，纯本地）
- **服务于：** P2、P3；阶段 B。 **缺口：** G1、G2。
- **范围：** 三类**有真实来源**的候选，走 `InitiativeStore.propose(kind, reason, payload,
  source_evidence_id, now, expires_in)`，再经既有六门 `arbitrate`：
  ① 到期的用户约定（`ProspectiveStore`，解决 G2：约定不再只在用户开口时被想起）；
  ② 共同项目 next_step 停滞超过阈值；③ 用户认可的 ritual（`TemporalRitualStore`，
  缺席不解释为冷落）。**必须带 `source_evidence_id`**，从而被 A1 的传播覆盖。
- **文件：** `core/src/sora/application/life_loop.py`、`cognition/prospective.py`、
  `application/activity.py`（读 next_step）、`presence/temporal.py`（`TemporalRitualStore`）。
- **验收：** 每个候选有原因/相关事件/有效期/期望结果；同一来源不重复提；forget 来源后候选被撤；
  未到期不产；预算耗尽/冷却/quiet hours 时候选留在 proposed（defer 不删除）；
  **零 Provider 调用**（测试里 Provider 端口注入「被调用即失败」）。
- **验证：** 新建 `tests/test_initiative_producers.py`；`eval_shared_project_lifecycle.py` 增补场景。
- **不宣称：** 「有候选」不等于「已发出」；发出与否仍由用户可见的仲裁+反馈闭环决定。
- **依赖：** A1、B1、B2。

#### B4 自主一步：第一个「数字手作项目」（起名 / 短故事）
- **服务于：** P2、P3；阶段 B。 **缺口：** G1（她目前没有任何真实在做的事）。
- **范围：** 用户显式开启后，在预算内每次做**有限的一步**：复用 `ActivityStore.create_story /
  append_contribution(author=companion) / set_next_step`，产物有版本、有她的取舍说明。
  **预算与 initiative 的 `daily_budget=3` 分开**：后者限制的是「提议条数」，这里要有独立的
  「每日模型调用」预算，且启用前先做 **dry-run 预估**（仓库的 Provider opt-in 约定）。
  首个纵向仍用**共同**项目（「她先起草一版，你同意后继续」）；她独有项目需先设计 owner/参与者与同意语义，
  不冒充 SharedProject 已具备。
- **文件：** `core/src/sora/application/life_loop.py`、`application/activity.py`、
  `ports/model.py`（`ModelProviderError` 路径）、`runtime/runs.py`（抢占）、`ipc/server.py`。
- **验收：** 无 Provider/未开启/预算耗尽 → 不执行也不写任何贡献；`ModelProviderError`（超时/429/半流）
  → **不写贡献**、状态可解释、下轮可恢复；用户回合到来 → 在飞的步被取消，产物仍是上一版本；
  重启后读项目得到原产物与同一 next_step；forget 项目来源后产物/贡献不再进上下文（A1）。
- **验证：** 新建 `tests/test_autonomous_step.py`（Provider 为本地可控 HTTP 假服务，沿用
  `model-failure.e2e.mjs` 的做法）；`eval_shared_project_lifecycle.py` v4；不带真 Provider。
- **不宣称：** 假 Provider 下的通过不是「她会写故事」；真模型质量归 G9/D 之外的外部条件 X1。
- **依赖：** A1、B2、B3；真实运行需外部条件 X1（可用的 chat Provider）。

#### B5 「近况」Core → IPC → UI 纵向
- **服务于：** P2、P3；阶段 B。 **缺口：** 11.5 验收「主动候选浮窗/桌面级推送式出现」仍开放。
- **范围：** Core 暴露当前活动 / 最近产物 / 下一步 / **为什么没在做**（已关闭、预算、安静时间、
  Provider 未配置、Vault 锁定）；UI 三个日常入口「聊一会 · 一起做点事 · 看看近况」，记忆/权限/
  Provider/诊断留二级页；浮窗气泡承接**推送式**候选（现在 `InitiativesPanel` 只是拉取式）。
  近况里每一项标注类别：**声明 / 已发生 / 假设 / 计划**——只有已提交的贡献才能标「已发生」，
  planned 不当 done（设计复核的最小升级 #1，作为投影实现，不新增第二套事实表）。
- **文件：** `core/src/sora/ipc/server.py`（`initiative.*` 旁，约 756–794 行）、协议
  （`scripts/generate_protocol.py`、`scripts/protocol_drift.py`）、`shell/src/components/InitiativesPanel.vue`、
  `ProjectPanel.vue`、`shell/src/FloatApp.vue`、`shell/src/composables/useCompanion.ts`。
- **验收：** 未执行显示「未执行 + 原因」，不显示占位活动；主窗/浮窗读同一状态；用户开口时气泡让出；
  刷新/重启后一致。
- **验证：** `scripts/shell_build.py`；`scripts/e2e_memory.py`（扩展，覆盖：目标+产物 → 下一步 →
  中断 → 重启恢复 → 来源失效）；`node e2e/appearance.e2e.mjs`；`protocol_drift.py` 无漂移。
- **不宣称：** 浏览器 e2e 只替换了 Tauri 桥，**不是**原生验收（D4 才是）；静态图/主题不拥有状态。
- **依赖：** B3、B4。

#### B6 她谈自己的事：只取自真实产物
- **服务于：** P2、P3；阶段 B。
- **范围：** 新增一条 allow-listed 的 Prompt contribution（如 `life.recent`），内容来自 B4/B5 的
  「已发生」条目；无产物时为空。优先级低于记忆事实 70（`persona.self_life` 为 40，此条同级或更低，
  不得挤掉用户事实）。回复仍过 `_BODILY_CLAIM` 与 `reply_claims_lived_experience()`。
- **文件：** `core/src/sora/runtime/runs.py`、`persona/registry.py`、`persona/dialogue_eval.py`。
- **验收：** 无产物 → 该 contribution 为空，`own_life_accuracy` 仍 1.0；有产物 → 回复可引用产物版本，
  可追溯；stress 档被挤掉时 trace 可见（依赖 A3①）。
- **验证：** `scripts/eval_persona_dialogue.py`（增补「有产物/无产物」对照用例）。
- **不宣称：** 不声称她有身体/通勤/吃饭；不把声明偏好包装成「学来的经历」。
- **依赖：** A3、B4。

#### B7 跨日生活验收
- **服务于：** P2、P1；阶段 B → E。
- **范围：** 本地：FakeClock 多日场景（睡一夜、错过仪式、项目停两周、用户回合抢占）并入
  `eval_shared_project_lifecycle.py` v4；`soak_run.py` 增加 `--days` 心跳（依赖 B1，同时是 E2）。
  真人：至少一次跨日实际使用（外部条件 X5）。
- **验收：** 唤醒后不连发补偿消息、不谎称离线完成了工具任务；缺席/错过仪式不惩罚关系；
  同一事件对记忆/情绪/关系/活动的影响一致。
- **验证：** `scripts/eval_all.py`；`scripts/soak_run.py --days …`；人工试用记录另附。
- **不宣称：** 仿真日 ≠ 真实跨日；本地通过不关闭 11.5。
- **依赖：** B1–B5。

### 阶段 C：理解质量（P1）

#### C1 同义对象召回：留出集 + 评分器（离线，无 key）
- **服务于：** P1；阶段 C。 **缺口：** G7（「我喜欢拍照吗？」找不到「喜欢摄影」）。
- **范围：** 按设计复核建 **12 例留出集**（4 类 × 3 个语义等价变体：肯定+同义查询、局部不确定性、
  否定/纠正、提问/转述/假设），**校准集与留出集分开**；评分维度：改写一致性、错误写入、
  纠正后旧事实失效、来源可追溯、合理弃答。先用现有词法路径出基线。
- **文件：** `core/scripts/eval_open_embedding_retrieval.py`（评分逻辑可复用）、
  `core/scripts/eval_extractor_generality.py`、`core/src/sora/cognition/retrieval.py`、`indexing.py`。
  数据集须按「fixture-realism」写：不把测试答案抄进种子。
- **验收：** 数据集与评分器就绪；基线数字入报告（含 **gap 单独计分**，不混进 capture）；
  「召回瓶颈」还是「判定瓶颈」有数据可判，才决定是否引入额外模型。
- **验证：** `uv run pytest -q`；`scripts/eval_all.py`（评测只经 `eval_all.py`，不放进 `perf_all.py`）。
- **不宣称：** 12 例是设计不是已通过结果；词法基线好看不代表语义能力。
- **依赖：** 无。

#### C2 语义策略校准与影子模式
- **服务于：** P1、P3；阶段 C。 **缺口：** G7（两个语义阈值仍为 `None`）。
- **范围：** 在 C1 数据上校准阈值；**影子模式**（记录不写、默认关），失败/超时/低置信一律回到规则路
  并记为弃权。配置 embedding ≠ 允许语义写入。
- **文件：** `core/src/sora/cognition/extractors.py`（`ClauseStrategy` 缝）、`cognition/encoding.py`。
- **验收：** 留出集**错误写入 = 0**、`abstain_clean` 不降、纠正后旧事实失效；不满足则阈值保持 `None`。
- **验证：** `scripts/eval_open_embedding_retrieval.py`、`scripts/eval_extractor_generality.py`；
  先跑请求数 dry-run 预算再放真实请求。
- **不宣称：** 不写「语义已开启」；只写「影子数据支持/不支持开启」。
- **依赖：** C1；外部条件 X2（用户的 embedding 配置，**不碰 key**）。

#### C3 补 possession / team 槽位
- **服务于：** P1；阶段 C。
- **范围：** 用声明元组 + `predicates.alternation()` 扩谓语槽位，不写手写正则；面板标签走既有跨语言栅栏。
- **验收：** `slot_coverage` 由 0.9375 上升且 `over_capture` 保持 0、`abstain_clean` 保持 10/10。
- **验证：** `scripts/eval_extractor_generality.py`；`tests/test_memory_encoding.py`、
  `tests/test_predicate_labels.py`。
- **不宣称：** 覆盖率提升不等于自然语言泛化。
- **依赖：** 无。

#### C4 决策模型（`/v1/systemone`）影子评测——**可选，有日期**
- **服务于：** P1；阶段 C。
- **范围：** 仅做影子评测，形状是「相似度找候选、判定核主体/极性」；默认关，失败回规则路。
- **约束：** 接口是 Alpha，限免只到 **2026-10-08**，不是免费或然 oracle（同题不同模型可差 0.5 分）。
- **验收/验证：** 同 C2 的留出集口径；先 dry-run 预算。
- **决定规则：** 2026-10-08 前没有用户提供的 key（X3）就**直接放弃**，不影响任何主线。
- **依赖：** C1；外部条件 X3。

#### C5 跨回合重要度——**待用户产品决策，默认不做**
- **服务于：** P1；阶段 C。 一条旧事实该不该被本轮一句「这事很重要」抬起来，是产品选择而非纯工程
  （task #19 剩下的一半）。在用户给出决定前不实现，也不把它记为「遗漏」。

### 阶段 D：身体与声音（P4）

#### D1 桌面端 ASR 配置入口
- **服务于：** P4；阶段 D。 **缺口：** G5。
- **范围：** 把 `SORA_ASR_API_KEY / BASE_URL / MODEL / LANGUAGE` 加入 `PROVIDER_ENV_ALLOWLIST`
  （`is_provider_secret_name` 按名字里是否含 KEY/TOKEN/SECRET/PASSWORD 判定，`SORA_ASR_API_KEY`
  自动走 DPAPI 加密分支，无需另改），
  `ProviderConfig.vue` / `AudioSettings.vue` 增加 ASR 字段，不进日志与 URL；provider 状态里
  `asr` 如实显示 configured/disabled。Core 侧 `asr_settings()` 已支持，不需要改。
- **文件：** `shell/src-tauri/src/core_process.rs`（含其 Rust 测试）、
  `shell/src/components/ProviderConfig.vue`、`AudioSettings.vue`、`core/src/sora/ports/voice.py`。
- **验收：** 配置→保存→重启 Core 后 `provider status.asr == configured`；**保存其他 Provider 字段
  不会抹掉 ASR 项**（回归 G5 的丢失路径）；未配置保持 disabled 且零外连；allowlist 之外的变量仍被丢弃。
- **验证：** `cargo test`（`shell/src-tauri`）；`scripts/shell_build.py`；`scripts/e2e_memory.py`。
- **不宣称：** 「能配置」≠「真实听写通过」（D2）。
- **依赖：** 无。

#### D2 真实 ASR/TTS 九步人工清单（S7）
- **范围：** 按 `docs/compose/spec/chained-voice-20260927.md` 的清单执行并记录；打断、遗忘、锁定、
  断线清空播放，迟到音频不复播。 **验收：** 主窗/浮窗可听到最终回复且文本一致。
- **不宣称：** 整段 MiMo 返回不是流式；WAV 历史报告不代替队列/播放检查。
- **依赖：** D1；外部条件 X1（ASR/TTS profile）、X4（麦克风/扬声器）。 **服务于：** P4；阶段 D。

#### D3 口型与 speaking 生命周期（依赖 11.8 真实音频）
- **范围：** Core 驱动口型绑定真实播放的振幅/时间线；speaking 状态与队列生命周期一致。
- **验收：** 打断即停口型；无播放时不动嘴。 **依赖：** D2。 **服务于：** P4；阶段 D。

#### D4 原生 Tauri 双窗验收
- **缺口：** 现有「原生」证据只有 no-bundle 构建 + Win32 窗口存在，交互与双窗 storage 同步**未验收**。
- **范围：** 拖动/缩放/命中/点击穿透/置顶/隐藏停渲染；无第二身体、无第二音频 owner；缺资产有明确降级。
- **验证：** 原生 UI 自动化或人工清单，**均需用户授权**（上一轮未获授权）。
- **依赖：** 外部条件 X6（授权）；建议在 E0 之后做，以覆盖最终代码。 **服务于：** P4；阶段 D。

> **暂缓（不排期）：** Referential Act 高亮、共同阅读进度、VAD/全双工/Omni——路线图明确按独立扩展范围处理。

### 阶段 E：发布收口（P5）

#### E0 在最终代码上重建并复验制品
- **缺口：** G8。 **范围：** `build_core_exe.ps1` → `frozen_smoke.py`；`shell_build.py`；`pnpm tauri build`。
- **验证：** `scripts/frozen_smoke.py`（已并入 `perf_all.py` 门禁）。
- **不宣称：** 本机隔离 ≠ 干净 Windows。 **依赖：** A–B 的代码稳定。 **服务于：** P5；阶段 E。

#### E1 可重复的干净机流程（VM 快照）
- 建立「干净 Windows x64、无 Python、中文/空格路径、WebView2 缺失分支」的快照与回放步骤。
- **依赖：** 外部条件 X7（虚拟机环境）。 **服务于：** P5；阶段 E。

#### E2 soak 跨日推进
- `soak_run.py --days` 用 B1 的 FakeClock 推进；只能作本地近似，**不替代**真人跨日（E6）。
- **依赖：** B1。 **服务于：** P5、P2；阶段 E。

#### E3 旧版真实数据迁移证据
- 旧/新冻结包各一份，覆盖中断、失败回滚、旧二进制拒写新库；沿用 `scripts/upgrade_drill.py`，
  以 11.1 的 `0020` 作案例；当前迁移计划到 `0030`。
- **不宣称：** 同 schema 回放不是旧→新冻结包证据。 **依赖：** E0。 **服务于：** P5；阶段 E。

#### E4 真实双机加密备份/迁移/恢复
- 承接 A4；在第二台物理设备恢复加密库与对象。 **依赖：** A4、外部条件 X8。 **服务于：** P5；阶段 E。

#### E5 正式证书与更新渠道
- 同一条 `installer/sign_probe.ps1` 命令换真 CA 证书；更新渠道的签名验证、篡改拒绝、下载中断恢复。
  自签名演练只是准备证据。 **依赖：** 外部条件 X9。 **服务于：** P5；阶段 E。

#### E6 跨日真人试用（最后收口）
- 睡眠/唤醒、资源与数据库增长记录（`db_growth.py`）；30/90 天仿真与真人使用**分别**记录。
  **依赖：** B7、E0–E5；外部条件 X5。 **服务于：** P5；阶段 E。

## 5. 追溯矩阵

| 支柱 | 阶段 | 功能项 |
|---|---|---|
| **P1 连续** | A、C、B7、E6 | A1 A2 · C1 C2 C3 C4 C5 · B7 · E6 |
| **P2 有生活** | B | B1 B2 B3 B4 B5 B6 B7 · E2 E6 |
| **P3 可信可控** | A、B | A1 A2 A3 A4 A5 · B1 B2 B3 B4 B5 B6 · C2 |
| **P4 有身体有声音** | D | D1 D2 D3 D4 |
| **P5 可交付** | A、E | A4 A5 · E0 E1 E2 E3 E4 E5 E6 |

路线图切片对应：11.1→A1 A2；11.5→B1–B7；11.6→A4；11.7→D1 D2 D3；11.8→D4；11.9→A1（传播）· B4；
11.10→E0–E6。C 阶段属于路线图 11.4 之后的「理解质量」延续，不新增切片编号。

## 6. 执行规则

**每项完工的统一验证门**（沿用 11 系列计划 §0.4，命令在 `core/` 下）：

```powershell
uv run ruff check src ../tests scripts ../scripts
uv run pytest -q
uv run python scripts/eval_all.py --json-out dist/eval-report.json
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite.json
uv run python scripts/doc_claims.py
git diff --check
```

改动 `shell/` 或协议追加 `scripts/shell_build.py`、`scripts/e2e_memory.py`；改动热路径、索引、
保留策略追加完整 `perf_all.py`、`explain_hotpaths.py`、`stmt_attribution.py --turns 10`、
`tool_reliability.py --runs 2`。评测门只经 `eval_all.py`。

**仓库惯例（不是建议）：**
- 守卫必须装在**唯一必经之路**上；每道栅栏配 counter-probe（改坏它，测试必须红）。
- 不做逐句正则补丁；用声明元组 + `predicates.alternation()`；词表对着负例长。
- 夹具不抄测试答案；数据集不改标签来「变绿」；失败用例保留。
- 性能报告写 SQL 条数与 EXPLAIN 计划，不写跨机毫秒。
- Provider 一律 opt-in，先 dry-run 预算；报告不含内容；key 只从环境/DPAPI 读，不写磁盘、不进日志。
- 每项交付都在对应 `docs/compose/spec/*.md` 写 Verification，并用同一套证据词汇，
  写明「未验收」清单；设计/端口/本地检查不写成「已验收」。

## 7. 外部条件（需要用户提供，缺失则对应项标为受阻，其余继续）

| 编号 | 条件 | 受阻项 |
|---|---|---|
| X1 | 一个**可用**的 chat Provider（上次远端 4 次 ReadTimeout）以及 ASR/TTS profile | B4 真实运行、G9 真模型评审、D2 |
| X2 | 用户自己的 embedding 配置（我不接触 key） | C2 |
| X3 | `systemone` 的 key，且在 **2026-10-08** 前 | C4（否则放弃） |
| X4 | 麦克风 / 扬声器的真人操作 | D2 |
| X5 | 至少一次跨日真人试用 | B7 真人部分、E6 |
| X6 | 原生 UI 自动化或人工验收的授权 | D4 |
| X7 | 虚拟机环境（Hyper-V/VMware 等） | E1 |
| X8 | 第二台物理 Windows 设备 | E4 |
| X9 | 正式 CA 证书与真实分发渠道 | E5 |

## 8. 本计划做的假设与不做的事

**假设（可被用户推翻）：**
1. 自主能力**默认关闭**、需显式开关与独立预算（与设计复核一致）。
2. B2 用单个 asyncio 任务，不引新依赖。
3. C5 不做，等产品决定；C4 到 10-08 无 key 即放弃。
4. 首个手作项目复用**共同**项目，她独有项目的 owner/同意语义另议。

**不做：** 多用户/账号、手机客户端、插件市场、自动改写自身代码、无人批准的系统操作；
不假装她通勤/吃饭/离线劳动；不用随机日记填时间线；不默认开启语义写入；不以使用时长为目标；
不把浏览器 e2e、本机隔离、自签名、分钟级 soak、假 Provider 通过写成对应的原生/干净机/正式签名/
真模型/跨日验收。

## 9. 建议的起手顺序

1. **A1**（关键路径起点）与 **B1**（时钟）——无相互依赖，可并行；同时开 **A5**、**D1**、**C1** 这类不在关键路径上的小项。
2. 然后 **B2 → B3 → B4**，B4 之前确认 X1。
3. **B5/B6** 收纵向，**B7** 本地部分；此时进入 **E0** 重建制品，再谈 **D4/E1–E6**。
