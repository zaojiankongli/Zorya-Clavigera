# B5 收尾：主动提议的推送式浮出 + 近况的类别投影（2026-10-05）

- 状态：已实现并验证（[S5] 已回填；本行此前停留在"规格"，与下面的读数不一致）
- 服务目标：G1/G2（她的生活在两窗可见；约定不再只在用户开口时被想起）
- 路线图归属：§11.5/§11.8；执行计划 B5（`2026-09-29-overall-plan-and-slices.md`）
- 前置：B2/B3/B4 已落地（`life_loop.py`、`test_initiative_producers.py`、R1–R12）；
  D2-b 的近况卡与 seq/boot 愈合路径
- 不做：Core 侧代替壳仲裁（闸门调用点保持壳侧，与现面板同一契约）；
  近况的「为什么没在做」（`autonomy.status` 已答，属设置页诊断面）；
  ritual 候选（无来源列，B3 已写明是设计决策不是 TODO）；
  跨窗重复仲裁的去重协议（见 [S4]）

## [S1] Problem

B3 的生产者在心跳里把到期约定与停滞下一步写成了候选，但**没有任何推送**：
`initiative.list/arbitrate/decide` 全是命令应答，壳不主动打开「主动提议」页就
永远不知道她有话要说——B5 验收里的「浮窗气泡承接推送式候选」（现面板只是拉取式）
没做。同时近况卡不区分「她做过的」与「她计划做的」，D2.6 的
「声明 / 已发生 / 假设 / 计划」类别投影缺位，planned 与 done 在同一张卡上没有形状差。

## [S2] Design

### 推送：心跳只报新候选，闸门仍在壳侧

- `run_life_producers` 的 `ProducerReport` 增加 `candidates: tuple[dict, ...]`：
  收集 `propose()` 的返回值（与 `initiative.list` 应答同形）。生产者本身仍是
  纯本地读 + 一次 INSERT，零 Provider。
- `app.py` 的 `_life_tick`：`report.candidates` 非空时经 `ctx.emit`
  广播一条 **`initiative.surface`** 事件（`{"candidates": [...]}`）。`ctx.emit`
  是全部广播的统一漏斗（seq 在此递增、监听器异常被吞），心跳不因此可失败。
- **为什么是新事件类型而不是复用 `initiative.state`**：`initiative.state` 同时是
  三条命令的应答类型，壳的 `apply()` 按类型路由，应答与广播共用一个类型会让
  「面板自己触发的应答」和「心跳推送」在消费侧无法区分。广播专用类型
  （`project.step.state` 先例）让消费方永远不需要看 `reply_to`。
- **闸门调用点不变**：候选到达壳后由壳逐条 `initiative.arbitrate`（Core 判定，
  预算/冷却/安静时段/共处焦点都在 Core），`allowed` 才浮出；被闸门扣住的留在
  `proposed`（defer 不删除，B3 验收原话）。

### 壳：候选状态收进 useCompanion，面板与气泡共享

- `useCompanion` 新增 `initiativeCandidates` / `initiativeVerdicts` /
  `refreshInitiatives()`（list → 逐条 arbitrate，现有面板逻辑原样上移）与
  `decideInitiative(id, accept)`（decide → 本地摘除）。面板改为消费这共享状态
  ——主窗与浮窗读**同一份**，消掉两处解析器。
- `initiative.surface` 广播 → 只对**新到的**候选仲裁并并入（不整表重判：
  已浮出的候选拿不到新判定，重判只会把 cooldown 读成「暂不出现」）。
  重连愈合（boot 变化/缺口/冷启动）走 `refreshInitiatives()`——与近况卡
  同一条「重读权威行」路径，不从广播正文推断状态。
- `allowedInitiatives` computed：verdict 为 allowed 的候选，按 created_at
  降序（`list_proposed` 的既有序）。
- 浮窗气泡（`FloatApp.vue`，`data-testid="initiative-bubble"`）：取最新一条
  allowed 候选显示 kind 标签 + 理由；点击 = `switchTo("main")`（决定仍在主窗
  面板做，气泡不复制决定 UI）；**用户开口时让出**——`expanded || sending ||
  activeRunId` 时不渲染。没有 allowed 候选时整块不存在（安静是正常状态）。

### 近况类别投影：只有已提交的贡献标「已发生」

`RecentActivityCard` 的条目加类别小签：完成步（`phase === "succeeded"`）标
**已发生**——succeeded 由 INV-05 保证产物与修订同事务写入数据库，是这张卡上唯一
配得上「已发生」的东西；下一步标**计划**。失败/取消的尝试不标已发生也不标
计划（它们发生过，但不是"她的事有了进展"）。声明/假设两类在这张卡的数据里
没有对应行，不制造占位——类别词表落在有事实的项上，不为凑齐四类而升格。

## [S3] Verification（计划）

| 检查 | 覆盖 |
| --- | --- |
| `tests/test_initiative_producers.py` 增补：报告携带候选 dict（与 propose 返回同形、含 source_evidence_id）；零候选时 `candidates == ()` | 生产者收集 |
| `tests/test_life_loop.py`（或同文件新增）：`surface_new_candidates()` 有候选才广播、载荷形状、emit 缺失安全 | 广播函数 |
| 装配形状：`app.py` 心跳接线经 `ctx.emit`（沿 `test_runtime_assembly_attaches_the_observer` 的既有做法） | 运行时接线 |
| `scripts/generate_protocol.py` + `protocol_drift.py` | 双端词表一致 |
| `scripts/shell_build.py`（vue-tsc） | 面板重构与气泡类型 |
| `life-project.e2e.mjs` / `e2e_memory.py` / `appearance.e2e.mjs` | 壳回归（面板重构不破坏既有流） |
| ruff 全范围 / 全量 pytest | 常规门 |

**如实记**：心跳推送无法在浏览器 e2e 里端到端触发——生产者需要到期约定或
停滞 3 天的下一步，且心跳间隔 60s 写死在装配里；本片的推送链路由 Core 层
测试（生产者报告 + 广播函数 + 装配形状）与壳层类型门覆盖，浏览器 e2e 只证
面板重构不回归。气泡的真机行为归 D4 清单。

## [S4] Limitations / not accepted

1. **跨窗重复仲裁**：主窗与浮窗各自 `useCompanion()` 实例都会对同一新候选发
   arbitrate；Core 的冷却让第二窗通常读回 denied（不双浮出），但
   `surface_count` 会多记一次。彻底去重需要「哪个窗口负责浮出」的选举协议，
   本片不做，如实记为已知行为。
2. 气泡一次只显示最新一条 allowed 候选；队列里更早的仍在面板可决策。
3. 类别投影只覆盖近况卡现有的两类行；「声明 / 假设」没有对应数据源，
   不预置占位标签。
4. D4 原生两窗、F1/F2 外部条件照旧开放。

## [S5] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_initiative_producers.py`（+1：报告携带 propose 同形候选、带 source_evidence_id、零候选为空元组） | 8 passed |
| `tests/test_life_loop.py`（+4：装配固定 `surface_new_candidates(ctx.emit, produced)`、广播载荷形状、无候选/无 emit 静默、emit 抛错不失败 tick） | 14 passed |
| `scripts/generate_protocol.py` + `protocol_drift.py` | 生成物一致，`PROTOCOL_DRIFT_OK` |
| `scripts/shell_build.py`（面板重构/气泡/包装 div 后复跑） | `SHELL_BUILD_OK` |
| `shell/e2e/life-project.e2e.mjs` | `LIFE_PROJECT_E2E_OK 9 step(s)` |
| `scripts/e2e_memory.py` | `SHELL_E2E_OK`，11 步 |
| `node e2e/appearance.e2e.mjs` | `APPEARANCE_UI_E2E_OK`，9 项（含被本片修好的 390px 断言，见下） |
| `node e2e/model-failure.e2e.mjs` | `MODEL_FAILURE_UI_E2E_OK` |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q`（core/ 下无参） | **1739 passed, 9 skipped, 3 xfailed**，EXIT=0（较上批 +5） |

### 本片修掉的两处**既有**壳回归（都不是本片改动引起，A/B 对照实证）

1. **390px 首屏开场建议被裁**（appearance e2e 的 mobile 断言红）。A/B：只带 e2e
   数据根修复、源码还原 master 时同一条断言照样红。探针
   `_diag-mobile.mjs` 量出真实盒子：近况卡（D2.2，10-04 加入）只占 38px，
   真正的缺口是 **composer 里的 Enter/Shift 提示行在触屏上占掉 ~26px**，
   聊天日志只剩 91.5px 而空态内容要 160.6px。修法：≤700px 隐藏提示行
   （与 `.compact` 同款）+ 收空态留白；量后复跑绿。
2. **`v-show` 挂在多根组件 SettingsPanel 上**：Vue 运行时警告
   "Runtime directive used on component with non-element root node"，
   且指令实际不生效。修法：包一层 div 承载 `v-show`，警告消失。

### ui.e2e.mjs 的处置决定（如实记，未强修）

该脚本断言的 `早空 Sora` heading 在现行壳里**不存在**（品牌区是 span 不是
heading，早于多次 UI 重构），无论怎么修都到不了后续步骤——它是化石而非
可修的红。本片只把它的数据根行改成与其它 e2e 相同的 Core 自建形状；
「退休还是按现 UI 重写」留给产品/工程单独决定，不在本片顺手做。
