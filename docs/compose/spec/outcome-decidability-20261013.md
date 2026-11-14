---
feature: outcome-decidability
status: implemented
updated: 2026-10-13
implementation-baseline: bb19262
implementation-state: verified-full-suite
---

# §12 的四类 pending：一类是「没消费者」，三类是「结构上判不出来」

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §12](../../spec/goals-life-v1.md) 收尾，接
`activity-outcome-taxonomy-20261013.md`。

## 1. 上一片留了一个含糊的说法

`activity_outcome.py` 把 §12 的七项里四项放进
`PENDING_CONSUMER_KINDS`，注释写的是「需要下游消费者才能判定」：

> a knowledge candidate requires memory extraction, an opened question
> requires the project's open-question ledger, goal progress/completion
> requires the goal state machine.

**这句话把两件不同的事混成了一件**：「有了下游就能判定」和
「现在就能判定，只是没人读」。本片先把它们分开——因为只有分清了，
才知道下一步该做什么。

## 2. 审计读数：两个 step 概念共用一个词，中间没有桥

探针读了全新迁移出来的库（PRAGMA 逐表取列）：

```
activity_steps    : activity_kind, actor, cancelled_at, completed_artifact_id,
                    created_at, expected_project_revision, idempotency_key,
                    input_refs_json, owner, project_id, proposal_id,
                    request_digest, step_id, trigger
goals             : created_at, goal_id, kind, priority, status, title, updated_at
goal_steps        : created_at, goal_id, status, step_id, text
project_questions : actor, created_at, id, project_id, question, resolved_at,
                    source_evidence_id, state_revision, status
```

**`activity_steps` 没有 `goal_id`，也没有任何指向 question 的列。**
它在 `activity_steps` / `goal_steps` / `project_questions` 三者之间
**唯一共有的列是 `created_at`**——那是时间，不是关联。

仓库里有两套 step：

| | 归属 | 谁推进 |
|---|---|---|
| `goal_steps` | `goals` | `GoalStore.advance_goal` |
| `activity_steps` | `shared_projects` | `ActivityStepService` |

它们共用一个词，**但没有任何东西把它们连起来**。

### 逐类结论

| §12 类别 | 判定 | 理由 |
|---|---|---|
| `knowledge_candidate` | **现在就能判** | 抽取需要模型，但产物落 `evidence_events`；表在，只是抽取器未接线 |
| `question_opened` | **结构上判不出** | 没有任何列把 question 行连到 attempt |
| `goal_progress` | **结构上判不出** | attempt 到不了 `goals` 行 |
| `goal_completed` | **结构上判不出** | 同上 |

`grep life_activities` 在 `core/src/sora` 下只有一处命中——它自己的
`CREATE TABLE`（db.py:1123）。这张表**有 `goal_id`**，本来正是那座桥，
但从建表至今**没有任何代码读写它**；ADR §5 把它列进表组、
`c3-goals-decision.md` 记过它，而实现从未跟上。

**所以上一片那句注释是错的**：三项不是因为「等消费者」，而是
**账上根本没有那条连线**。把它们和 `knowledge_candidate` 放在同一个
frozenset 里，等于告诉下一个开发者「接个消费者就行」，而实际上
**先要有一座桥**。

## 3. 契约

### 3.1 把两种「还不能判」分开

`activity_outcome.py` 把 `PENDING_CONSUMER_KINDS` 分成两组：

- `UNLINKED_KINDS = {question_opened, goal_progress, goal_completed}`
  —— **结构上判不出**：账上没有连线，要先有桥；
- `PENDING_CONSUMER_KINDS = {knowledge_candidate}`
  —— **有连线、缺消费者**：抽取器接线即可。

读面继续下发两者，但**分别标注**，让「还差消费者」和「还差桥」不再
混为一谈。这一步**不改任何判定逻辑**——两类当前都仍然不返回。

### 3.2 建桥

**本片不建。** 理由是建桥不是一行字段的事：

- `activity_steps` 加 `goal_id` 是**加列**，且每个步都要决定「这个步
  属于哪个目标」——那是产品语义（§3 的 Goal 层级与 §6 的 Activity 四种
  mode 的交叉），不是实现细节；
- 现有 goal 与 project 是**两套并行体系**，路线图未写它们如何合并；
  先加一列会把两套体系的缝固化进 schema。

因此本片**只把事实固定出来**：一组用例读真 schema，断言
`activity_steps` **没有** goal/question 连线，且 `life_activities` 无人
读写。**把「缺桥」从注释里的一句猜测变成 CI 里会红的事实**，让下一片
（或下一次讨论）拿到的是证据而不是需要重跑的探针。

### 3.3 不做

- 不加列、不加迁移、不建桥。
- 不接线 `knowledge_candidate` 抽取（那是另一片，且要真 Provider 读数）。
- 不改 §12 的七项闭集，不改任何现有判定。

## 4. 验证计划（预注册数字）

1. `tests/test_outcome_decidability.py`（对**真迁移库**跑）：
   - `activity_steps` 无 `goal_id`、无 question 外键列；
   - `goals.status` 存在但**从 attempt 不可达**（用真实 JOIN 证明，
     而不是断言字符串常量里没有某个词）；
   - **`life_activities` 零读写**：断言源码中除建表外无引用
     （防止下一片悄悄把它接上而没人发现这条记录过期——或在接上时
     主动把本用例改成正向断言）；
   - 切分后的两组**并集仍等于** `PENDING_CONSUMER_KINDS`，
     **交集为空**（切分不能悄悄改变覆盖范围）。
2. 既有回归：`test_activity_outcome`、`test_reading_progress`、
   `test_retry_adaptation`、`test_shared_project_lifecycle`、
   `test_architecture_layers`。
3. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   → `perf_all.py --quick`。

## 5. 风险

- **`life_activities` 的零引用断言会在有人正确接上它时转红**：这是
  刻意的——它要求那一刻有人更新本片的记录，而不是让一条过期断言
  长期绿着。注释里写明「接上时请把本用例改成正向断言」。
- **本片不产生用户可见功能**：它把一个**错误的原因说明**换成正确的。
  诚实记录在 §6。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 切分两组 | `activity_outcome.py`：`UNLINKED_KINDS` / `PENDING_CONSUMER_KINDS` |
| 读面分别下发 | `classify_attempt` 返回 `unlinked`（原来只有 `pending_consumer`） |
| schema 事实入 CI | `tests/test_outcome_decidability.py`（6） |
| 上一片用例跟进 | `test_activity_outcome.py` 断言三组并集/互斥 |

### 6.2 三处实现时的判断

1. **切分不能改变覆盖范围**：新增一条断言——三组
   （`UNLINKED_KINDS` / `PENDING_CONSUMER_KINDS` / `UNCLASSIFIED_SUPPORTED`）
   的并集仍等于 `OUTCOME_KINDS`，两两不交。否则「重新分类」很容易悄悄
   变成「少覆盖几项还看不出来」。
2. **断言打在 schema 上，不打在常量上**：本片的命题是**关于数据库的**，
   不是关于 Python 模块的。所以 `test_a_goal_is_unreachable_from_an_attempt_by_joining`
   直接跑那条 JOIN——它**根本解析不了**（`no such column: s.goal_id`）。
   一条「常量里没有 'goal_id' 字符串」的断言，会在一次让整个理由失效的
   schema 变更后依然绿着。**所以我把 SQLite 的拒绝当成证据断言下来**，
   而不是让它以意外错误的形式冒出来。
3. **`life_activities` 的零引用要用 AST 判，不能用子串搜**：我第一版用
   `rglob('*.py')` + 字符串包含，**当场被自己的注释打红**——我在
   `activity_outcome.py` 的 docstring 里提到了这张表（那正是告诉下一个
   读者「桥该建在哪」的说明）。改为 AST：排除 docstring 与注释，
   只认可执行代码里的字符串字面量。

### 6.3 负对照

在 `life.py` 里塞进一处真实的 `life_activities` 代码引用后，
`test_life_activities_has_a_goal_id_and_is_never_read_or_written` **转红**，
并把命中的文件名列了出来：
`life_activities is now referenced by ['application/life.py', 'store/db.py']`。
移除后 6 passed。

同一次对照也证明了这个用例不是摆设：**我在 docstring 里提这张表不会
转红，在代码里引用就会**。它守的正是「有没有消费者」这件事。

### 6.4 一条会故意变红的用例

`test_life_activities_has_a_goal_id_and_is_never_read_or_written` 断言
「除建表外无人读写」。**当有人正确地把桥接上时，它会转红**——
这是刻意的：那一刻必须有人更新本片记录，而不是让一条过期的
「还缺桥」断言长期绿着。断言消息与注释都写明了「接上时请把本用例改成
正向断言」。

### 6.5 Verification

- `tests/test_outcome_decidability.py` **6 passed**：
  两组互斥且并集仍等于七项闭集；
  **`activity_steps` 无 `goal_id`、无 question 外键**（对真 schema，
  并顺带断言 `project_id` 存在，以免「读错了表」让前两条变成空断言）；
  **attempt→goal 的 JOIN 被数据库拒绝**（证明即证据）；
  step/goal/question 三表**唯一共有列是 `created_at`**；
  `life_activities` 有 `goal_id` 但**可执行代码零引用**；
  读面分别下发 `pending_consumer` 与 `unlinked`，且本次 outcome 两边都不在。
- 定向 **59 passed**：上表 + `test_activity_outcome`、
  `test_reading_progress`、`test_retry_adaptation`、
  `test_shared_project_lifecycle`、`test_architecture_layers`、
  `test_ipc_dispatch`。
- 全量 pytest **2195 passed / 10 skipped / 3 xfailed**（1016s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`
  （首轮真的红过一次：我把 `UNLINKED_KINDS` 排在
  `UNCLASSIFIED_SUPPORTED` 之后，I001；改序后绿）。
- `doc_claims.py` **DOC_CLAIMS_OK**，迁移计数仍 **42**（不建表）。

### 6.6 本片没有产生用户可见功能

它把一个**错误的原因说明**换成了正确的：上一片告诉下一个开发者
「四项都在等消费者」，本片说清「三项缺的是桥」。**范围没有变，
方向变准了**。如实记录在此，不写成「新增能力」。

### 6.7 末道门

- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 42）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 47.6s）。
- 协议未改动，故无需重生成。