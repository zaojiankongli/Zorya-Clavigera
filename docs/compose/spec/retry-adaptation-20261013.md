---
feature: retry-adaptation
status: implemented
updated: 2026-10-13
implementation-baseline: 3dd41a6
implementation-state: verified-full-suite
---

# §17 第五条：重试必须换策略，不能把同一个请求再发一遍

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life-v1 §17](../../spec/goals-life-v1.md) 第 5 条验收。

## 1. 先跑探针：§17 其余四条的覆盖情况

| §17 条目 | 覆盖 |
|---|---|
| 1 没有执行工具不能增加阅读进度 | **上一片已修**（`reading-progress-truth-20261013.md`） |
| 2 用户离开两周后仍在正确 waiting | 有 `waiting`/`waiting_on` 与重启用例，但**无跨日**用例 |
| 3 暂停自己的项目再恢复原步骤 | `test_shared_project_lifecycle.py` |
| 4 低 connection 只增候选不责备 | `test_needs_signals.py`（双闸 + 拒绝不扣 connection） |
| 5 **失败后记录原因并调整策略** | **零覆盖** |

第五条的现有证据止于「记录原因」：`STEP_REASONS` 是闭集，
失败 attempt 带 `reason_code`，这部分做得好。缺的是**后半句**。

## 2. 探针读数：retry 把同一个请求重发

用**永远失败**的执行器跑一次 + 连重试 5 次（真服务、真预算账本）：

```
no=1 failed provider_failed digest=a41434fb
no=2 failed provider_failed digest=a41434fb
no=3 failed provider_failed digest=a41434fb
no=4 failed provider_failed digest=a41434fb
no=5 failed provider_failed digest=a41434fb
no=6 failed provider_failed digest=a41434fb
distinct request digests: 1
distinct reasons: 1
```

**六次尝试，一次请求指纹，一个原因。** 这不是「调整策略」，这是把同一条
请求再发六遍。

`retry()` 的三条规则（activity_execution.py:1890）解释了为什么：

- 只允许失败/中断的步重试 ✅
- **输入冻结**：「改变输入是新的步和新的成本，不是重试」✅（设计正确）
- 必须指名自己看见的那个 attempt ✅

第三条规则是对的，但**冻结输入 + 无重试上限**合起来，等于：
确定性失败 → 无限次同请求重发。`grep max_attempt|retry_limit|too_many`
在 `core/src/sora` 下**零命中**——**全仓没有任何地方限制重试次数**。

后果正是 §17 第五条禁止的「伪装成功」的结构形态：它看起来在坚持，
每次都记了原因码，但**没有任何东西因此改变**。每轮都按预算预留并可能计费
（`reserve` 在 :1157），所以这是「无新信息的重复花费」。

## 3. 契约

### 3.1 重试上限（硬边界）

`MAX_STEP_ATTEMPTS = 3`（含首次执行，即最多 2 次重试）。

超过上限时 `retry()` 抛 `StepError("retry_exhausted", ..., retryable=False)`
——**明确不可重试**，让调用方（壳、自治调度）去调整策略，而不是继续按。
`retry_exhausted` 进 `STEP_REASONS`。

为什么是 3：本地执行器 R1 的 `LocalCurationExecutor` 是纯本地的，
第 2 次同样的调用若还失败，第 3 次不会有新信息；而 3 次给真实的
瞬时故障（网络抖动、进程重启）留了余量。**上限是代码里的常量**，
不是由调用方每次现填的参数——参数化的上限等于没有上限。

### 3.2 同因重复失败即停止

在上限之前再加一道更早的闸：**同一 reason_code 连续失败 2 次**就停。

理由：确定性失败（材料不对、权限没了、适配器不兼容）不会因为重试变好，
而它正是最容易被无限重试的那一类。上限按次数拦，**同因闸按性质拦**，
两道拦的是不同的东西。

- 闸只数**连续**的同因失败：中间成功过（不可能，未成功不会继续）或
  换了原因码就重新计数。
- 触发时同样抛 `retry_exhausted`，**不静默停**——静默停下会让调用方以为
  还在进行中。

### 3.3 「调整策略」由谁来做

本片**只负责停下来并说清楚**，不替调用方发明新策略：
输入冻结是既有设计（design §9），改输入确实是新的一步与新的成本，
由调用方以**新步 + 新 idempotency_key** 发起即可。

**这就是「调整策略」在本架构里的形状**：不是框架替她想出新做法，
而是框架不再让「原样再来一次」冒充坚持。理由写在 §4。

## 4. 为什么不做「自动改输入重试」

直觉上「自动换个输入再试」更像调整策略。本片**不做**，三个理由：

1. **谁有权改输入没有答案**：输入是调用方冻结的基线（digest 进
   `idempotency_key` 语义）。框架替调用方换输入，等于用别人的预算
   做自己的决定。
2. **换了输入就不是同一个目标了**：读第三章失败后改成读第一章，
   产物是另一个东西。§17 要的是「记录原因并调整策略」，而**目标本身
   不该由重试机制悄悄改掉**。
3. **无法度量**：自动改输入的「成功率」依赖模型判断，没有稳定断言可写
   （AGENTS：不给性能/质量测试写无法固定的断言）。

因此本片的可验收命题很小但很硬：**同一个请求不得被无上限重发**。

## 5. 验证计划（预注册数字）

1. `tests/test_retry_adaptation.py`：
   - 确定性失败连重试到**上限**后，第 N+1 次 `retry()` 抛
     `retry_exhausted` 且 `retryable=False`；
   - 尝试总数恰好等于 `MAX_STEP_ATTEMPTS`（不多不少）；
   - **同因闸早于上限触发**：同因失败 2 次即停（attempt 数 < 上限）；
   - 换原因的失败**重新计数**（不因同因闸误停）；
   - 重试**不产生新产物**、失败态不被改写成成功（伪装成功防线）；
   - `retry_exhausted` 在 `STEP_REASONS` 内（UI 能不解析散文就映射）。
2. **负对照**：把 `MAX_STEP_ATTEMPTS` 改成 99 → 上限用例转红。
3. 既有回归：`test_activity_step_lifecycle`、`test_activity_step_runtime`、
   `test_activity_step_ipc`、`test_reading_progress`、`test_activity_outcome`、
   `test_activity_autonomy`、`test_activity_budget`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 42）→ `perf_all.py --quick`。

## 6. 风险

- **上限可能挡住真实的长尾重试**：3 次对瞬时故障够用，但若将来有
  「排队后重试」类场景需要更多次，那是**另一类重试**（等外部条件），
  应走 `waiting_on` 而不是加大这个常量。写进 docstring。
- **同因闸误伤**：两个不同的失败恰好共用一个 reason_code 时会早停。
  这是可接受的：保守地少试一次，好过无上限地重复计费；且 reason_code
  是闭集，粒度可控。
- **既有测试可能依赖「一直能重试」**：若真有用例连重试超过 3 次，
  它锁住的其实是缺陷而不是契约；届时按本片结论改写，不放宽上限。

## 7. 实现记录

### 7.1 落地清单

| 件 | 位置 |
|---|---|
| 两个常量 | `activity_execution.py`：`MAX_STEP_ATTEMPTS=3`、`MAX_SAME_REASON_ATTEMPTS=2` |
| 新 reason | `STEP_REASONS` 加 `retry_exhausted`（`retryable=False`） |
| 两道闸 | `ActivityStepService.retry()` 事务内，读账本 |
| 测试 | `tests/test_retry_adaptation.py`（10） |

### 7.2 三处实现时的判断

1. **闸必须放在事务内、对着账本数**：并发两个 retry 抢最后一次机会时，
   只有在同一事务里数 `attempt_no` 才不会双双穿过上限。
2. **`retryable=False` 是承重信息**：调用方（壳、自治调度）据此停止
   重试循环。若留 `True`，上层很容易把 `retry_exhausted` 当成又一次
   可重试的拒绝，从而把「有界」重新变成「无界」。
3. **不新增 `phase`**：沿用上一片的结论——`phase` 是闭集且被在途 partial
   unique index 依赖，`blocked` 不是合法值。

### 7.3 一次必须记下的自查失败：探针的 SQL 骗了我

第一次探针跑完，打印「strategy adjusted? **yes**」。**这是错的。**

原因：我为了取 step 的 request_digest 写了一个内层 SELECT 却忘了它的
FROM，SQLite 退化成了笛卡尔积，`digest` 集合被污染成两个，于是
`len(digests) > 1` 成立。若我当时只看这行结论就会得出「已有调整」的反向
结论，从而**放弃修复一个真缺陷**。

修正后同一次运行打出 `distinct request digests: 1` /
「strategy adjusted? NO」。**教训**：探针的结论和探针本身都要可疑；
「不一致时先怀疑读数」在 AGENTS 里写成纪律，这里是它第一次真正拦住我。

### 7.4 负对照，以及它暴露的第二层问题

把 `MAX_STEP_ATTEMPTS` 改成 99 后，**用例没有转红**。原因不是对照没生效，
而是 `MAX_SAME_REASON_ATTEMPTS`（2）先触发、把循环停了——**两道闸互相
掩护**，volume 闸即使被删掉，用例也照样绿。

于是补了 `test_the_volume_bound_holds_even_when_the_reason_changes`：用
`_CodedFailure` 让**每次失败的原因都不同**（`exc.code` 会被服务原样采纳，
activity_execution.py:1221），同因闸因此无法触发，只有计数闸能停。
补完后再做对照：改大 `MAX_STEP_ATTEMPTS` → **红**（且错误码从
`retry_exhausted` 变成 `stale_attempt`，因为它一路重试到了并发窗口）。
恢复后 10 passed。

**两道闸不是同一件事，测试必须能分开它们**——否则其中一道可以悄悄消失
而门仍然绿。

### 7.5 一个我一度想错的地方：重放路径

新闸加完后我写了「重放同一 retry_key」的用例，它红了。追下去发现
**pre-existing** 弱点：重放的判定标记是 `reason_code = 'retry:<key>'`，
而 `_transition` 在 attempt 一跑起来就把它覆盖成真实结果。于是该标记
只在 attempt 还是 `queued` 时存活——恰好不覆盖「重试已执行且失败、
调用方丢了响应」这个最需要它的窗口。

修一个需要加列（`retry_key` 持久列），而那与本片「不建表」的前提冲突，
且属另一片的范围。本片**不假装修好了它**，改为：保留原语义、把次序固定
（重放查询必须在两道闸**之前**，否则一次幂等重放会被报成「你已用尽次数」），
并把这条限制如实写进代码注释与本节。`test_staleness_is_checked_before_the_replay_marker`
与 `test_the_replay_marker_is_consulted_before_the_bounds` 固定的就是这个次序。

（另记：我第一版为测「在途重放」写的用例把 retry 挂起再轮询，而 retry
持有 SQLite 写锁，轮询连接直接死锁——用例挂了十分钟。改成只固定次序。）

### 7.6 Verification

- `tests/test_retry_adaptation.py` **10 passed**：
  两个上限是代码常量而非调用方参数；`retry_exhausted` 在 `STEP_REASONS` 内；
  **同因连续 2 次即停**（早于计数闸，且断言 `2 < MAX_STEP_ATTEMPTS` 证明
  两闸可分）；**计数闸在原因每次不同的场景下独立生效**（并断言原因确实
  不同）；瞬时失败（失败 1 次后成功）仍能重试成功；
  **耗尽重试不伪装成功**（终局 failed、无 `completed_artifact_id`、
  artifact 表计数为 0）；每次换新 key 也不突破上限；
  次序：staleness → replay → 计数闸 → 同因闸。
- 定向 **117 passed**：上表 + `test_activity_step_lifecycle`、
  `test_activity_step_runtime`、`test_activity_step_ipc`、
  `test_reading_progress`、`test_activity_outcome`、
  `test_activity_autonomy`、`test_activity_budget`、
  `test_architecture_layers`、`test_ipc_dispatch`。
- 全量 pytest **2180 passed / 10 skipped / 3 xfailed**（512s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**，迁移计数仍 **42**（不建表）。

### 7.7 未做（明确不冒充）

- **不自动改输入重试**：§4 给了三条理由。框架不替她发明新做法。
- **持久 `retry_key` 列未加**：§7.5 的 pre-existing 限制，已如实标注。
- **`waiting_on` 类外部条件等待未走这条闸**：需要更多次重试的场景
  属另一类（等待外部条件），不在本片范围；不通过调大常量解决。
- 真实 Provider 下的重试行为未测（F1）。

### 7.8 末道门

- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 42）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 21.3s）。
- 协议未改动，故无需重生成。