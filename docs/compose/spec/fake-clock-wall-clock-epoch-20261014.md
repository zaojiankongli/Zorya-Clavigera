---
feature: fake-clock-wall-clock-epoch
status: implemented
updated: 2026-10-14
implementation-baseline: 6013bba
implementation-state: implemented-suite-verified
---

# 假时钟挂在墙上：§17-2 的 idle 固定是一颗定时炸弹

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §17](../../spec/goals-life-v1.md)。本片是
[验收审计片](goals-life-acceptance-audit-20261014.md)的最后一道门抓出来的
——门自己抓到的，不是顺手修的旧账。

## 1. 现象：同一个提交，绿→红，中间隔了 80 分钟

审计片的末道门（全量 argless pytest）1 红：
`test_waiting_vs_stalled.py::test_the_stall_candidate_carries_the_waiting_party`
——「等第三方的那一步**应该**仍然浮出停滞候选」，实测 `[]`。
上一片（6013bba）记录的全量读数是 2389 passed / 10 skipped / 3 xfailed，
提交时间 10:46；重跑时刻 12:05，两者之间**没有一行代码改动**。

## 2. 根因：一次查询的两个时间来自两个钟

`stalled_next_steps(now=..., idle_for=...)`（`activity.py:482`）的 SQL 是
`ns.updated_at <= (now - idle_for)`，一个**注入的**假时钟去比一个**真实
墙钟**写下的列：

- 写入侧 `ActivityStore.set_next_step` 用模块级 `_utc_now()`（`activity.py:951`），
  没有 `now` 注入点；
- 测试侧 `START = datetime(2026, 10, 13, 4, 0, tzinfo=UTC)` 是硬编码历法，
  然后 `clock.advance(days=idle.days + 1)`。

于是 end-to-end 那条固定的真实条件不是「空闲超过阈值」，而是
`START + 4d − 3d ≥ 墙钟`，即 **START 之后恰好 1 天的引信**。探针读数
（同一台机，2026-10-14T04:04:37Z）：

```
real utc now : 2026-10-14T04:04:36Z
fake now     : 2026-10-17T04:00:00Z      (START + idle + 1d)
cutoff       : 2026-10-14T04:00:00Z
row.updated_at: 2026-10-14T04:04:37Z     (墙钟，比 cutoff 晚 4 分钟)
stalled rows : 0
```

差 4 分钟，所以「等小林」被当成没空闲。同文件另外两条同形固定的引信更长
（`test_a_fresh_step_is_not_a_stall` 2 天后翻红，另两条 11 天后），最先炸的
是引信最短的那条——这正是「绿灯不可复现」的典型：门不是被改动弄红的，是被
日历弄红的。

## 3. 契约

1. **`_step` 把行回拨到假时钟纪元**（`tests/test_waiting_vs_stalled.py`）：
   `set_next_step` 之后 `UPDATE project_next_steps SET updated_at = :at`，
   `START` 不动。这是仓库里已有的手法（`test_activity_autonomy._seed_
   stalled_candidate` 对同一张表做同一件事），不是本片新发明——所以这
   里也照抄，不引入第二套写法。
2. **加一条护栏固定** `test_the_seeded_row_carries_the_fake_epoch_not_the_
   wall_clock`：直接读回 `updated_at` 并断言它就是 `START`。删掉回拨时
   当场红，而不是等几个月后由一条行为断言红。
3. `START` 保持硬编码：这一文件固定的全是**时长**（「十四天」「空闲超过阈值」），
   不是日历日期；把纪元换成 `datetime.now()` 只会让「两周」变成相对量，
   掩盖「墙上时钟参与计算」这件事本身。

## 4. 不做（诚实记录）

- **不给 `set_next_step` / `ActivityStore` 加 `now` 注入**：那是生产写路径的
  时钟注入（`life.py` 的 `GoalStore`/`InitiativeStore` 已有 `clock:` 形），
  属 ADR 级设计改动、命中多条热写路径；测试侧回拨已经让本片全绿，不为
  尚不存在的生产需求铺路。
- **不横扫所有 `FakeClock` 测试文件**：本片只修门抓到的那一处。同类风险
  的排查读数见 §5.2——只有这一处把「墙钟写的行」喂给「注入的 now」。
- **不改另外两条同形固定的断言语义**（等第三方/ready 仍是停滞）：回拨只改
  时间基准，不改任何被固定的行为。

## 5. 验证计划（预注册）

1. 定向：`uv run pytest -q ../tests/test_waiting_vs_stalled.py` → 10 passed。
2. 负对照：护栏固定的断言读的是 `updated_at` 实列，探针里同一列在无回拨时
   为 `2026-10-14T04:04:37Z ≠ START`（§2 读数即负对照），所以删回拨 ⇒
   护栏红。
3. 全量 argless pytest（core 下）+ ruff 全范围。

## 6. 实现记录

### 6.1 判断

1. **先探针后改码**：症状是「等第三方不浮出」，直觉会怀疑是 §17-2 的
   `NOT (status='waiting' AND waiting_on='user')` 片段写宽了（刚落地一片
   的规则）。探针把 cutoff 与行值都打出来才看清是 4 分钟之差——直接改
   规则只会把一条时间炸弹换成一条语义错。
2. **回拨而不是换纪元**：仓库里已有同表同手法（activity autonomy 切片），
   照抄比新发明便宜；负对照也只需证明回拨这一行。

### 6.2 教训

- **固定「时长」的测试不能把假时钟放在墙上**：`updated_at` 由墙钟写、比较
  用注入的 `now` 时，固定纪元 = 定日爆炸。绿色读数有时是「今天绿」。
- **`START + idle + 1d` 这种最小推进量是最短的引信**；想清楚引信长度再
  相信一条绿灯。
- 全量门红先分辨「被改动弄红」与「被环境/日历弄红」：前者查 diff，后者
  查这条断言的每一端时间从哪来（这里：两次重跑之间没有代码改动，只有
  日志时间戳从 10:46 走到 12:05）。

### 6.3 同类排查读数（§4「不横扫」的依据）

- 注入 `now` 的生产入口只有三处：`stalled_next_steps(now=)`、
  `run_life_producers(now=)`→`propose(now=)`、`arbitrate(now=)`。
- 候选与约定两行的写入侧本来就带注入时间（`propose(now=)`、测试显式
  `due_at=`），两侧同一时钟，不存在混算。
- 读 `project_next_steps` 的只有 `stalled_next_steps`，喂它的测试只有
  `test_waiting_vs_stalled.py`（本片，已修）、
  `test_activity_autonomy.py`（已回拨）、`test_share_decision_chain.py`
  与 `test_companion_life.py`/`test_needs_signals.py`（后者用 stub activity，
  无真行）。故本类风险收敛在本文件。

### 6.4 Verification（定向）

- `uv run pytest -q ../tests/test_waiting_vs_stalled.py` → **10 passed**
  （修复前 8 passed / 1 failed）；
- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`
  （ruff 0.16.8，与 `uv.lock` 对过）；
- 改动只在该测试文件：不动生产源码、无迁移、无协议、无 IPC。

### 6.5 末道门

- 全量 argless pytest（core 下，与验收审计片同一次运行）：**2401 passed /
  9 skipped / 3 xfailed**（493.82s）。
- 对账：上一片 2389 passed / 10 skipped，本片 +1 处护栏固定、审计片 +10 处固定，
  即 2400；实际 2401 / 9 skipped——差的 1 是**上一切片记为 skipped 的环境
  条件测试本机已满足而转绿**。定向复核读数：本机唯一还 skip 的是
  `test_salience_cues.py:462` 的 9 个参数化用例，而 sqlite-vec /
  sqlcipher3 / Git Bash 三处条件 skip 本次**全部未触发**（单跑
  `-rs` 复核：`303 passed, 9 skipped, 3 xfailed`）。上一片的 10 skipped 在
  当前环境无法复现，如实记录，不改写历史读数。