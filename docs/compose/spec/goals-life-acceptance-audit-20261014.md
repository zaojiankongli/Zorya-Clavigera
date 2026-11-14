---
feature: goals-life-acceptance-audit
status: implemented
updated: 2026-10-14
implementation-baseline: 6013bba
implementation-state: implemented-suite-verified
---

# §16/§17 验收审计：十条从「有覆盖」变成可核对的固定

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §16/§17](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§16 首版五条与 §17 验收五条在多个切片的 commit message 与 plan 增量
里被反复声明「全部有实现/全部有覆盖」，但这些声明散落在十几份
文档里，没有任何一处可以被机器核对——下一个人（或下一轮循环）
要把「覆盖」当真，得先重做一遍本片的逐条探察。本片把十条各固定成
一条可执行断言或一条引用固定，并给出诚实缺口清单。

选型时评估过三个更「有产品力」的候选（candidate 生命周期治理、
set_goal_status 操作者身份、§5 arbitration 接入 explain），结论
分别是：过期政策是发明（§4 没写过期）；为尚不存在的生产路径铺路
（她没有任何能完成目标的生产入口，YAGNI）；arbitrate 用的是
initiative_candidates（0029）另一套体系且 reason 已存在。都不是
缺口——本片是当下唯一零发明的收口。

## 2. 契约

- **§16 五条 → 机器可核对半的薄的固定**（每条一个断言，词表/常量
  与规格对照，不重新实现）：
  1. Need 五种 ⊆ NEED_IDS 八信号（§2 扩展后八 ⊇ 五）；
  2. {project, activity} ⊆ GOAL_TYPES（Action = goal_steps 行，
     fresh schema 固定表存在）；
  3. ACTIVITY_MODES == {virtual, cognitive, tool_backed, shared}（等值
     不是子集——规格点名「四种」）；
  4. "project" in GOAL_TYPES + fresh schema 有 shared_projects
     （personal/shared 两种 project 的能力级覆盖，不是特定实例）；
  5. AgendaStore.view 可调用（Agenda 视图本身；「休眠恢复」无可固定
     专词——作息状态机与 life.status 是两个概念，探察曾误记）。
- **§17 五条 → 引用固定**（专用测试文件是承重证据，固定「条款标记
  仍在」防静默删除）：criterion 1→test_reading_progress.py、
  2→test_waiting_vs_stalled.py、3→test_goal_status_terminal_guard
  .py、4→test_needs_signals.py（care_offer × connection——「不责备」
  是结构性的：needs 只产候选不产文本责备，固定的是产生候选的闸）、
  5→test_activity_outcome.py + test_retry_adaptation.py。
- **诚实缺口**（写进模块 docstring，不加固定）：H1 条款需真人实测
  （不是机器可核对项）；F1/F2 是外部条件项；§16-4 是能力级覆盖
  不是「装好就有两个实例」。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 审计测试 | `tests/test_goals_life_v1_audit.py`（10，纯新增） |
| spec | 本文件 |
| plan | §11.5 增量条目 |

无迁移（仍 48）、无协议、无 IPC、不动任何生产源码。

## 4. 不做

- **不给 §17-4 固定「无责备文本」**：断言某词表「不含责备词」是
  弱断言的典范（词表一改就假绿）；「不责备」由结构保证（needs
  产出物只有候选，没有任何文本生成路径），固定产生候选的闸即可。
- **不给「休眠恢复」发明专词**：探察确认 872dbee 作息状态机的术语
  不是 sleep/wake，tests/ 零命中——与其固定错的词，不如诚实记录
  「无专词可固定」。
- **不重复实现承重测试**：§17 各条的既有专文件继续独立演进，
  引用固定只防「文件被删/条款标记被清」。

## 5. 验证计划（预注册）

1. `tests/test_goals_life_v1_audit.py`：§16 五条固定 + §17 五引用固定，
   fresh engine 走 apply_migrations（assert 0049 applied）。
2. 门：新文件子集绿 → ruff 全范围 → 全量 argless pytest（预期
   2389 + 10 = 2399 passed / 10 skipped / 3 xfailed）。

## 6. 实现记录

### 6.1 三处判断

1. **引用固定读源文本而不是 import**：import 专测试文件会把它们的
   fixture 拖进本文件的 collection；读文本断言「§17」「criterion N」
   标记仍在，既防删除又零耦合。
2. **ACTIVITY_MODES 用等值**：§16 写明「四种」，子集断言挡不住
   第五种 mode 悄悄混入。
3. **诚实缺口进 docstring**：H1/F1/F2 三条不加固定——装了就是假的
   机器可核对性。

### 6.2 教训

- `create_engine`/`apply_migrations` 是 async 协程：初版当同步调用
  报 `TypeError: argument of type 'coroutine'`；AsyncEngine 的
  connect 要 `async with` + `await exec_driver_sql`。
- 改函数体为 async 时 def 行要一起改，否则 SyntaxError 在 collection
  阶段炸掉整个文件。
- 探察误记：872dbee 作息状态机的术语不是 sleep/wake（tests/ 零
  命中）——「休眠恢复」没有可固定专词，spec 与 docstring 都如实记。

### 6.3 Verification（定向）

- `tests/test_goals_life_v1_audit.py` **10 passed**；
- ruff 全范围 `All checks passed!`（ruff 0.16.8，与 `uv.lock` 对过）；
- 纯新增文件，不 import 不执行被引用的专测试文件（零回归面）。

### 6.4 末道门抓到的红不是本片的红

末道门（全量 argless pytest）1 红：`test_waiting_vs_stalled.py::test_the_
stall_candidate_carries_the_waiting_party`——§17-2 的承重测试，与本片
十条固定无关，且上一片（6013bba）记录的全量读数是绿的（10:46 提交，12:05
重跑，中间无代码改动）。根因是那条固定把**墙钟写的 `updated_at`** 拿去和
**注入的假 `now`** 比，固定纪元 `START` 因此只有 `idle + 1d` 的引信，
当天 04:04:37Z 越界 4 分钟就翻红。已在本片内就地修掉（回拨到假时钟纪元
+ 一条读回 `updated_at` 的护栏固定），修复细节与同类排查读数见
[fake-clock-wall-clock-epoch-20261014.md](fake-clock-wall-clock-epoch-20261014.md)。

这条红也是本片的一个读数：**引用固定固定「文件还在」不等于固定「文件还
绿」**——§17-2 的引用固定指向的那份文件当时正是一颗定时炸弹，而引用固定本身
照常通过。

### 6.5 末道门

- 全量 argless pytest（core 下 argless）：**2401 passed / 9 skipped /
  3 xfailed**（493.82s，8m13s）。
- 对账：上一片 2389 passed / 10 skipped + 本片 10 处固定 + 历法炸弹护栏 1 处固定
  = 2400；实际 2401 / 9 skipped，差的 1 是上一片记为 skipped 的环境条件
  测试本机已满足而转绿（sqlite-vec / sqlcipher3 / Git Bash 三处条件 skip
  本次全未触发；单跑 `-rs` 复核为 `303 passed, 9 skipped, 3 xfailed`，
  仅 `test_salience_cues.py:462` 的 9 个参数化用例仍 skip）。历史读数不改写。
