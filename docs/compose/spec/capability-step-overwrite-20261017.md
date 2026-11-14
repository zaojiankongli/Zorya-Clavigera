# §10「不能静默用新步骤覆盖旧能力」：重学同一个技能不再继承旧战绩

日期：2026-10-17（本目标第 8 回合）
本片承接：`capability-failure-streak-20261017.md`

## 1. 这一片修的是什么

§10 最后一句：

> 技能版本和历史 outcome 保留，**不能静默用新步骤覆盖旧能力**。

实测（学会 → 用户启用 → 练 3 次成功 → 用**完全不同的步骤**重存同一个 id）：

```text
1. learned+practised  enabled=True conf=0.95 claim=True
3. re-save DIFF steps version=1 (没变)  conf=0.95 (没变)  claim=True (没变)
   steps on disk: '步骤A' -> '步骤B 完全不同'   （旧的没了）
```

**她可以拿着 0.95 的把握去声称一套全新的步骤**，而那个 0.95 是**旧步骤**挣来的。
这正是 §10 禁止的。

成因是三件事叠在一起：

1. `SkillFileStore.write` **原地替换** `SKILL.md`，不保留旧版本；
2. `upsert_skill_capability` 的**重存路径刻意不动** `status` 与 competence
   —— 这本身是为了「重存不能静默修复/撤销别的决定」，是对的；
3. 但**没有任何一列记录「这份战绩是对哪套步骤挣的」**。

`0052` 让**工具契约**可检测（对的是 `parameters_fingerprint`），
可**她自己的步骤**从没被记录过。所以 `capability_drift` 能发现工具变了，
发现不了「她换了一套做法」。

## 2. 设计

### 2.1 新增一列，而不是复用 `parameters_fingerprint`

`0053_skill_body_fingerprint` 给 `capabilities` 加 `body_fingerprint TEXT`。

**不复用**是因为两者检测的是**不同事件**：
一个是「工具在她脚下变了」，一个是「她自己改写了做法」。
共用一列会让一次工具升级与一次重学在漂移读数里**无法区分**。

### 2.2 `NULL` = 「没记录过」，不是「变了」

与 `0051` 的 `DEFAULT 0`、`0052` 的 `NULL` 同一个论证：
**未知不等于漂移**。迁移前所有行都是 NULL，若读成「变了」就会在第一次写入时
撤销每一个既有能力——一次伪装成安全检查的大规模撤销。

调用方**不传** `body_fingerprint` 同样按「无法比较」处理，
于是所有早于本列的调用点都保持原行为。`body_changed` 要求**两边都非 NULL**。

### 2.3 变化时撤销的是**证据**，不是技能

- 行保留、`SKILL.md` 保留（技能还在、还读得到）；
- 只清 `skill_trials` + `competence_profiles`，并把 `status` 置回 `disabled`。

即回到「她有这个流程，但**对这套新步骤**还没有任何证据」。
`confidence` 回到 `None` 而不是 `0.0` 也是刻意的：
**「没测过」与「测了不行」是两件事**，只有前者才允许她从 0.5 先验重新挣。

### 2.4 这是唯一允许重存改动 `status` 的地方，且只会收紧

原本的注释写着「status/version 一律不动，以免重存静默修复或撤销别人做的判定」。
本片在这条规则上开**一个**口子，方向只有一个：**只可能变 disabled，永不自动变 enabled**。

### 2.5 撤销要报到工具返回值上

`_skill_write_tool` 的结果带 `evidence_withdrawn: true`，
`capability` 里也带 `body_changed` / `evidence_withdrawn`。
**调用方看不见的撤销，就是技能无声失去能力的原因。**

## 3. 我在这一片里自己写出的 bug（探针抓到的）

第一版把查询写成：

```sql
SELECT capability_id, parameters_fingerprint FROM capabilities ...
```

然后读 `existing[1]` 当作 **body** 指纹 —— **读错了列**。

后果比原 bug 更糟：任何**逐字节相同**的重存都被判成「变了」，
于是**每一次写入都清空战绩**。而她如果在每轮都重存同一个技能，
战绩就每轮归零。

探针打出来的是：

```text
2. re-save SAME steps  body_changed=True withdrawn=True   <<< 错
   conf=None  claim=False
```

改成 `SELECT capability_id, body_fingerprint` 之后：

```text
2. re-save SAME steps  body_changed=False withdrawn=False
   conf=0.95 claim=True                                    <<< 对
3. re-save DIFF steps  body_changed=True  evidence_withdrawn=True
   conf=None claim=False  capability_enabled=False
   file still readable: True   row still exists: True
```

**同一个探针先证明了 bug 存在，又在修完后证明它消失**——这是这次没有把
「一次假撤销」当成「修复成功」的原因。

## 4. 改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/store/db.py` | 新增迁移 `0053_skill_body_fingerprint`，**同时**进 `MIGRATION_IDS` 与 `apply_migrations` |
| `core/src/sora/capability/skills.py` | 新增 `fingerprint_skill_body()`；`upsert_skill_capability` 增 `body_fingerprint` 参数 + 撤销逻辑 |
| `core/src/sora/capability/skill_files.py` | `_skill_write_tool` 传步骤指纹并上报 `evidence_withdrawn` |
| `tests/test_skill_files.py` | +3 条用例（41 → 44） |
| `tests/test_goal_types.py` | 位置固定 `0052` → `0053`（该测试自己的约定） |
| `tests/test_assertion_revision.py` | 把「尾部窗口」改成只断言顺序（见下） |

### 迁移的两处登记（第一回合踩过的坑）

`0053` **同时**加进 `MIGRATION_IDS` 与 `apply_migrations` 的元组。
第一回合我只加了后者，全量立刻 **32 failed**，报
`SchemaTooNewError: db is at 0053..., this build knows up to 0052`，
级联到每个开库的测试。这次一次到位：`MIGRATION_IDS` 长度 52、尾部 `0053`。

### 为什么放宽了 `test_assertion_revision` 的固定

那条测试断言的是「0051 被追加并记录了列默认值 0」，原实现却固定成
`MIGRATION_IDS.index(0051) >= len - 2`。上一片我把它从 `[-1]` 放宽到「尾部 2 个」，
**这一片它照样红了**——因为窗口大小本身就是错的抽象：任何窗口都会在下几片失效。

改成只断言**顺序性质**：0051 存在、只出现一次、位于列表后半（它是被追加的）。
这样它守的是自己真正的主张，而不再是一个会随片数漂移的魔法数字。

**顺带暴露了我自己一条错误的断言**：我原以为「一次成功不足以达到 0.6」，
实际从 0.5 先验加一次成功 = **0.65 > 0.6**，一次就够。
我把测试改成断言真实算术（`> 0.5` 且可 claim），而不是把错的心算留在里面。

## 5. 不做

- **不保留旧版本文件**（不做 `SKILL.md.v1`）。§10 要的是「不能**静默**覆盖」，
  撤销证据 + 上报已经满足「不静默」；做多版本存档会引入「哪个版本生效」
  这个当前不存在的问题。
- **不自动恢复。** 撤销后要用户重新启用 + 新证据，与上一片的规则一致。
- **不动 `version` 列。** 它恒为 `'1'`，本片没有让它变成真版本号；
  那需要一张版本历史表，是另一个切片。

## Verification

**新增用例（3 条，`tests/test_skill_files.py` 41 → 44）**：

- `test_resaving_identical_steps_keeps_the_earned_evidence`
  —— 相同步骤不动战绩，且**首尾空白规范化后也不算变化**。
  这条正是用来固定我上面那个「读错列」的 bug。
- `test_resaving_different_steps_withdraws_the_old_evidence`
  —— 变化时 `evidence_withdrawn`、`status` 关闭、`confidence is None`
  （不是 `0.0`）、trials 清空；**行与正文都还在**（撤销 ≠ 删除）；
  且能重新挣回。
- `test_a_caller_that_cannot_report_the_body_does_not_trigger_withdrawal`
  —— 不传指纹 = 「无法比较」≠「变了」；首次给出指纹也不撤销。

**可证伪性（负对照，实跑，两次独立）**：

| 负对照 | 结果 |
|---|---|
| 把查询改回读错的列（`parameters_fingerprint`） | **2 failed**：`test_resaving_identical_steps_...`、`test_a_caller_that_cannot_report_...` |
| 把 `body_changed` 写死 `False`（从不撤销） | **1 failed**：`test_resaving_different_steps_withdraws_the_old_evidence` |

第一个负对照**精确复现了我差点发出去的那个 bug**——它证明这条用例真的在守
「相同的重存不得清空战绩」。还原后 44 passed，三处锚点核回，无 `.bak` 残留。

**端到端（实跑，真库 + 真迁移 + 真工具）**：

```text
1. learned+practised  enabled=True conf=0.95 claim=True
2. re-save SAME steps  body_changed=False withdrawn=False
   conf=0.95 claim=True                      <<< 必须存活
3. re-save DIFF steps  body_changed=True evidence_withdrawn=True
   conf=None claim=False  capability_enabled=False   <<< 必须撤销
   file still readable: True   row still exists: True
```

**迁移**：

- `MIGRATION_IDS` 长度 52、尾部 `('0052_...', '0053_skill_body_fingerprint')`；
- `SELECT ... FROM capabilities` 确认 `body_fingerprint` 列存在且有值。

**门**：

- `ruff check src ../tests scripts ../scripts` → `All checks passed!`（0.16.8 == `uv.lock`）
- `pytest ../tests/test_skill_files.py` → **44 passed**
- `test_skill_files` + `test_goal_types` + `test_assertion_revision` → **65 passed**
- 迁移相关（`-k migration or goal_types or assertion_revision or adr_tables or ddl_single`）
  → 修完两个位置固定后全绿
- **全量 `uv run pytest -q` → 2777 passed / 9 skipped / 3 xfailed / 0 failed**，
  退出码 0（537.66s）。上一回合为 2774，本片 +3 用例，恰好对上。

## 仍然存在的问题（写明）

- `version` 恒为 `'1'`：真正保留「技能版本」需要版本历史表，本片没做。
- 旧步骤文本**不保留**：本片只保证「不静默」（撤销证据 + 上报），
  没有把旧 `SKILL.md` 存档。若产品要「回滚到上一版步骤」，需要另开一片。
- 壳侧 UI 仍然一个消费者都没有（`skill.*` 四条命令 + 本片的
  `evidence_withdrawn` 都只在 Core 内可达）。
