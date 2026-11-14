# E7 决策：watermark 逐事件续传——显式降级为「按需保留的已验证契约」（2026-10-10）

- 状态：决策已定（降级），工程面已收口（本片由集成负责人自审自执，波次二批 1）
- 服务目标：11.5 / D2-b 增量遗留项 E7「watermark 逐事件续传暂无调用方——
  接线或明确降级」；plan-review §2.1 E7 行
- 决策性质：**产品判定（用户已授权代做，判定理由如实记录于本文）**

## [S1] Problem

「接线或降级」二选一悬置。事实基线（2026-10-10 逐条核实）：

1. **Core 侧契约完整在位且有测试固定**：`list_recent` 的补发模式
   （oldest-first + `(ended_at, rowid)` 双半水位 + `has_more` 显式截断 +
   空页回显游标 + 无广播窗口可查 + 项目域过滤 + failed/preempted 可补）
   由 `tests/test_activity_step_catchup.py` 8 条测试固定；IPC 透传
   （`project.step.list` + watermark 对，`server.py:741-762`）有
   「命令经真实 WS 可达」测试（:293-335）与 `tests/test_autonomy_config.py`
   的 latest/catch-up 契约复验。
2. **壳侧唯一需要的恢复语义已用更简单的机制闭合**：`useCompanion`
   在 `hello.ack` 上检测 boot_id 变化 / 同 boot seq 缺口
   （`reconcileSteps`），愈合方式是重读权威行（`latest:8` 展示读），
   不是游标续传。这正是 D2-b 切片（recent-activity-20261004.md）的
   设计决策：**「她最近做了什么」是展示读，用游标从头翻页是拿展示需求
   绑架重连协议**。
3. **无任何消费者需要逐事件连续性**：全仓核实——壳对
   `project.step.list` 只有两个调用方（近况卡 `latest:8`、
   ProjectPanel 项目域全量 `limit:10`），都不携带 since/watermark；
   e2e、协议 TS 类型、fixtures 均无游标用例。逐事件续传的假想消费者
   （事件回放 UI、审计流）在产品规格（desktop-companion-revival）中
   不存在。

## [S2] Decision（判定理由）

**降级**：watermark 游标保留为「已验证、按需可用的 Core 契约」，
不为它接线任何壳侧消费者。理由：

1. **接线无受益者**：唯一真实的恢复需求（断线窗口的近况愈合）已由
   `latest` 重读闭合且更诚实——重读权威行不可能与库分歧（SQLite 是
   事实库，AGENTS.md 硬约束），而游标续传只是把「重读」优化成
   「增量读」。优化一个 8 行展示读的增量路径，收益是零。
2. **接线的成本不是零**：壳要维护跨重连的游标状态（boot_id 无效时
   游标作废的规则）、`has_more` 翻页循环、与 `latest` 模式的互斥纪律
   （latest 读出的 watermark 无意义）——为一个没有 UI 出口的功能
   付这些复杂度，违反「新能力必须进 IPC/运行时，不能只存在于测试」
   的完成定义反例：接线后它只存在于 UI 死代码里。
3. **删 Core 契约是错方向**：契约有完整测试、有真实 SQL 索引支撑
   （0033 partial index，有「索引匹配查询形状」的断言测试），删除是
   纯回退；保留的成本是 8 条测试的维护，且它记录了设计 §9 的
   重连语义研究结论。

降级落地（防复活栅栏，非纯文档）：

- **Pin 测试**：新增一条测试固定「壳侧恢复路径 = latest 重读」的
  边界——断言 `useCompanion` 的 `refreshRecentSteps` 只发
  `{latest: N}` 不带 since/watermark（形态 pin，防止未来有人
  「顺手接线」时无声改变恢复语义）。落地形式：在
  `tests/test_activity_step_catchup.py` 的文档串里追加降级决策指针
  + Python 侧 pin（若壳源可静态解析）；实际采用 Python 侧断言——
  壳源文件文本级断言（grep 式 pin，见 [S3]），因为壳的 TS 侧
  无单测框架（仓库现状：shell 测试 = vue-tsc + e2e，无 vitest）。
- **路线图勾销**：§11.5 快照行去掉「E7 watermark 接线（暂无调用方）」
  悬置表述，改为指向本文的已判定状态。

## [S3] Verification（计划）

- 定向：新增 pin 测试通过；`test_activity_step_catchup.py` 全文件
  8+1 条不变红（降级不动 Core 契约，任何既有测试变红即误删）。
- 壳源 pin 的红法（变异反打预注册）：把 pin 里断言的关键字改一个字
  （模拟壳接线游标）→ 测试红。复原后绿。
- 集成：全量 pytest、ruff、doc_claims（本文引用的测试文件名/脚本名
  必须存在）。
- 不跑：perf_all（零热路径改动——文档 + 一条纯文本 pin 测试）、
  eval_all（零认知面改动）。此豁免如 [S5] 记录实际执行时若 py 侧
  有任何非测试改动即撤销。

## [S4] Limitations / not accepted

1. 降级不等于删除：Core 契约与 8 条测试原样保留；若未来出现真实
   逐事件消费者（如审计流 UI），接线时须按 recent-activity-20261004
   §[S4].1 的互斥纪律走，且推翻本文判定需新切片文档。
2. 壳源文本 pin 是弱栅栏（改壳文件名/重构字符串会碎），碎时测试
   信息里写明处置路径；它防的是「无声接线」，不是「有意的接线」。
3. D4 原生两窗一致性（H1）仍开放，与本文无关——那是真人实测项，
   本降级不缩减 D4 的验收面（D4 清单若实测发现窗口间不一致，
   修复路径优先仍是 latest 重读，游标是次选）。

## [S5] Verification（实际执行结果）

- Pin 测试落地于 `tests/test_activity_step_catchup.py`
  （`test_the_shell_has_no_cursor_recovery_wired_e7_downgrade`）：
  ① 扫 `shell/src/**/*.{ts,vue}` 全域无 `watermark` 字样；②
  `useCompanion.ts` 的 `refreshRecentSteps` 函数体只发
  `{ latest: 8 }` 且不含 since/watermark。
- 变异反打（1 个，按 [S3] 预注册）：E7-M1 往壳调用注入
  `{ latest: 8, watermark: null }` → pin 红（watermark 字样 +
  recovery 区块断言双抓）；复原后 `git diff --stat -- shell/` 零行、
  11 passed（8 既有 + pin + 既有参数化展开）。
- 门（实际执行）：`test_activity_step_catchup.py` 11 passed
  （Core 契约零改动，既有测试无一变红）；全量 pytest、ruff、
  doc_claims（读数见本片提交时的集成轮——本片与 E5 同批合入后统一跑，
  E5 侧已记录 1840/9/3 基线；[S3] 豁免的 perf_all/eval_all 维持豁免，
  本片 py 侧改动仅测试文件、文档与壳零 diff 复原）。
- 路线图 §11.5 快照行已改为「判定降级」并指向本文；plan-review
  §2.1 E5/E7 两行已勾销。

