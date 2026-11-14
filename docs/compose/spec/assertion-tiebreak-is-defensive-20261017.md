---
feature: assertion-tiebreak-is-defensive-not-live
status: negative result; 4 tests added; no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 扫描器报了三个，实测全都不成立——而我的测试第一次也是假的

## 1. 起因：把第 22 轮那个修好的 bug 抽象成一个谓词

`inner_life.py:139` 修过一个真缺陷，注释写得很清楚：

```sql
ORDER BY created_at DESC, rowid DESC   -- 原先是 ..., decision_id DESC
```

> On a Windows clock two decisions can share a created_at tick, and ordering a
> tie by the random decision_id **picked which one read as "latest" by chance**
> — a hide losing to the earlier share, which exported private content roughly
> **one run in three**.

**根因是通用的，不是局部的**：用一个**与时间无关的**第二键去决定平局，
赢家就是随机的。而当两侧行代表**相反的决定**（share vs hide），
结果就是 50/50 的隐私泄漏。

于是全树扫了一遍所有 `ORDER BY ... LIMIT 1` / "latest" 站点，看它们各自拿什么当平局键。
扫出 **5 处**，其中 **3 处**的平局键不是单调列：

```text
core/src/sora/capability/skills.py:302   ORDER BY created_at, capability_id LIMIT 1
core/src/sora/capability/skills.py:429   ORDER BY c.created_at, c.capability_id LIMIT 1
core/src/sora/cognition/store.py:829     ORDER BY updated_at DESC, id ASC
```

（前两处**在并发写入者的地盘里**，本轮不碰。）

## 2. `cognition/store.py:829` 看起来最像

`id` 是 `TEXT PRIMARY KEY`（uuid），所以 `id ASC` 是**随机字符串的字典序**，
与时间无关。而且**方向还打架**：`updated_at DESC` 想要"最新的"，
`id ASC` 在平局时按 uuid 升序——**两者取向不同**。

实测构造两行同 tick 的 active 记录，uuid 顺序与插入顺序相反：

```text
query picks: 'aaa-newer-but-earlier-uuid'
```

**平局时确实由 uuid 决定**，与第 22 轮那个 bug 同形。

## 3. 但我先做了两次错误的实测——而两次都是我自己写错的

**第一次**：我调用 `upsert_assertion()` 三次想造出重复行，结果 **0 行**，
然后我的探针打印出：

> "The write path enforces one active row per fact"

**这句话与它自己的数据矛盾**：0 行是因为调用抛了 `TypeError`
（缺 `source_evidence_id`），**根本没写进去**。
**结论不能建立在"什么都没发生"上。**

**第二次**：补上参数后跑通，`retract_assertion` 又抛 `TypeError`（同样缺参数），
于是第 2 步没执行，我却又读出一个结论。

**第三次才对**：驱动真实 API 走完整生命周期：

```text
step 1: write the fact        -> 1 active row
step 2: retract it            -> 正确那行被 superseded
step 3: re-write the same fact -> total 1, active 0（撤回后不许重新学习）
```

**同一事实重复 upsert 三次 → 始终 1 行**（它是**原地更新**，不是追加）。
**正常操作下 active 行至多一行，所以那条平局键永远没有歧义赢家。**

## 4. 结论：这是**防御性**代码，不是活动缺陷

- 那一处 `ORDER BY` **不是 bug**：`(subject, predicate, object)` 上只有
  **非唯一**索引，所以历史/恢复的库**可能**带平局，平局键的存在是**为了那种数据**。
- 第 22–23 轮"先量严重性再报缺陷"的纪律在这里的价值是：
  **扫描器的命中不等于缺陷**。我的启发式太粗——`id ASC` 看着非单调，
  但 WHERE 子句在实践中只容一行。
- **本轮没有改任何产品代码。**

## 5. 留下 4 项测试，而且**第一版是假的**

我要把"平局时行为确定"固定。**第一版写了 4 项，然后变异验证 3/3 全部幸存**：

```text
MUT1 tiebreak 改 id ASC -> id DESC   : SURVIVED
MUT2 平局键整条删掉                  : SURVIVED
MUT3 去掉 status='active' 过滤       : SURVIVED
```

**原因和第 25 轮那次一模一样**：我的测试**自己重写了一遍 SQL** 去查询，
**从没运行生产的 statement**——所以改生产代码对它毫无影响。
**"测试重述了接线，而不是检验接线。"**

**重写成驱动真实 `retract_assertion`** 之后，再跑：

```text
MUT1 killed by ['test_retract_picks_the_same_row_when_legacy_data_ties']
MUT2 killed by ['test_retract_picks_the_same_row_when_legacy_data_ties']
MUT3 killed by ['test_retract_ignores_a_non_active_row_that_shares_the_fact']
```

**3/3 全杀，且各由为它而写的那一项杀死。**

新增 4 项（`tests/test_assertion_retract_determinism.py`）：
同事实重复写仍只一行 active；撤回正确行且**撤回后不许重新学习**；
**legacy 平局时 `id ASC` 稳定选中字典序小的那行**（驱动真 API）；
**`status='active'` 过滤是承重的**——造一行更新的 superseded 历史，
证明撤回挑的是 active 行而不是"时间戳更新的历史行"。

## 6. 未做与边界

- **没有改产品代码**，只加了 4 项测试。
- **那两处 `capability/skills.py` 的站点没有判定**：它们**在并发写入者的地盘**，
  且 `capability_id` 是否单调要看该表的定义，不在本轮范围。
- **没有测并发写入**在同一 tick 产生两行 active 的形状（SQLite 串行化，
  本轮是单连接顺序调用）。
- **没有测恢复/迁移来的历史库**——平局键正是为那种数据存在的，
  但我只手工构造了一种平局形状，没有走真实备份恢复路径造数据。
- 前几轮的开放项不变：明文库→加密库**转换流程**、`SORA_DB_KEY` 与 vault
  **优先级**、`public_export` 未接线、`keep_days` 未接 IPC。
