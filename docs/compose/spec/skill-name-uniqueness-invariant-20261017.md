---
feature: skill-name-uniqueness-invariant
status: negative result (no live defect); 4 tests added; no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 12% 的注册会撞 tick，但产品路径根本不产生第二行

## 1. 起因：把 round 34 那类"平局键"继续扫完

`inner_life.py:139` 那个真缺陷的**根因是通用的**：**用与时间无关的第二键决定平局，
赢家就是随机的**。第 34 轮扫了全树的 `ORDER BY ... LIMIT 1`，
`cognition/store.py:829` **实测是防御性代码**（写路径 upsert，永远只有一行），
而 `capability/skills.py:302,429` 当时以"在并发写入者地盘"为由**没判定**。

**"没判定"不是结论。** 本轮回去把这两处判掉——`git log` 显示该文件**已提交、非正在编辑**，
读取它并不冲突，之前的推迟是**过度保守**。

两处是**同一种形状**（`:429` 是带 JOIN 的版本）：

```sql
WHERE name = :n ORDER BY created_at, capability_id LIMIT 1
```

`:302` 在 `upsert_skill_capability` 里、`:429` 在 `capability_for_skill` 里。

## 2. 它看起来像活的缺陷

**schema 里 `name TEXT NOT NULL` 没有唯一约束**，主键是 `capability_id`，
所以**同名多行在原理上允许**。而 `capability_id` 是 **uuid**，
`ORDER BY created_at, capability_id` 在 tick 相同时**由随机 uuid 决定**。

实测 `register_capability()`（**plain INSERT**）连调三次 → **3 行同名**，
而且**第 2、3 行的 `created_at` 完全相同**（`...558929`）。

**接着量平局概率**（单次样本不算证据）：

```text
runs                        : 40
runs with a TIED top pair   : 5      <- 12%
of the tied runs, uuid order decided the winner: 5
```

**12% 的注册会产生"前两名撞 tick"**，此时**由 uuid 决定赢家**。

**再量后果**（受控两行实验，把"谁拿小 uuid"当作唯一变量）：

```text
case A  user-is-editing uuid=a (aaa < zzz) -> stripped: user-is-editing
case B  user-is-editing uuid=z (zzz > aaa) -> stripped: other
```

**证据撤回落到了哪一行，跟着随机 uuid 走，而不是跟着用户改的是哪个技能走。**

## 3. 但产品路径不产生第二行——所以是防御性的

关键一步是**问严重性**，而不是停在"12% + 会撤错行"。
`skills.py:270-275` 的文档字符串把不变量写得很清楚：

> Re-writing a skill must not accumulate rows: … the row is keyed by the derived
> name and **re-pointed** instead of re-inserted. Duplicate rows …
> would inflate `list_capabilities` and make a later `set_status_by_name` look
> like it changed several distinct abilities.

**实测生产入口**（`skill_files.py:280` → `upsert_skill_capability`）连存 4 次：

```text
save 0: capability_id=9c4bf67b  created=True  body_changed=False
save 1: capability_id=9c4bf67b  created=False body_changed=True
save 2: capability_id=9c4bf67b  created=False body_changed=True
save 3: capability_id=9c4bf67b  created=False body_changed=True
rows for 'skill:demo' after 4 saves: 1
```

**一行，原地重指。** 所以生产路径**不累积重复行**，find-by-name 查询只有**一个候选**，
平局键**选不出错行**。

而那个能造重复行的 `register_capability()` —— **全树没有任何生产调用者**
（与第 31 轮的 `public_export` 完全同型）。**"存在但未接线的 API"不是活缺陷。**

**结论：DEFENSIVE，非活动缺陷。未改任何产品代码。**

## 4. 4 项测试，第一版两项变异再次幸存——但这次幸存者是两种不同情况

第一版 4 项（含一项**自己重发 SQL 的负对照**），变异验证：

```text
MUT1 re-point lookup 去掉 ORDER BY   : SURVIVED
MUT2 平局键 id ASC -> id DESC        : SURVIVED
```

**又是 round 34 的同型陷阱**（测试重述接线而非检验接线）。但**这次不能直接下结论**，
先问**为什么**——于是把三种 SQL 变体放在两种状态下对撞：

```text
=== state: ONE row ===
  production / MUT1 / MUT2  ->  全部同一条
  distinct answers: 1        => 变异是 NO-OP，不是"零覆盖"

=== state: TWO rows, same tick ===
  production (id ASC)  -> 11111111-a
  MUT1 (no ORDER BY)   -> 11111111-a
  MUT2 (id DESC)       -> 99999999-z
  distinct answers: 2        => ORDER BY 是承重的
```

**两种幸存者含义不同**：**MUT1 是真正的 no-op**（只有一行时任何 ORDER BY 都返回那行），
**MUT2 是没被覆盖**（需要两行才能看出来）。
**这正是 round 30 那条纪律：幸存者可能是"死代码"、"零覆盖"，也可能是"变异本身是 no-op"，
三者应对方式不同。**

于是补一项**驱动真实 `upsert_skill_capability`、且让两行同时存在**的测试。
补上后：

```text
MUT1 ... : killed by ['test_the_repoint_lookup_is_decided_by_the_tiebreak_when_a_tie_exists']
MUT2 ... : killed by ['test_the_repoint_lookup_is_decided_by_the_tiebreak_when_a_tie_exists']
```

**2/2 全杀。** 4 项测试：

1. **重存不累积行**（4 次存 → 1 行、同一 id、`created` 只有第一次为 True）——文档化不变量的正面。
2. **两行同名时查询确实被平局键决定**（生产入口 + 两行）——杀死 MUT1/MUT2 的那项。
3. **同名重复的允许性被记录**（`register_capability` 三次 → 3 行）——把这个"存在但未接线的洞"
   固定住，将来谁接线就得**有意识地**绕过唯一性，而不是顺手漏掉。
4. 我在写第 2 项时**第一版断言写错了**：断言真实行保持 `enabled`，
   实际两行都是 `disabled`——**但原因不同**（真实行是自己 body 变了走撤回规则，
   intruder 才是平局键选的）。改的是**断言与事实一致**，并把原因写进注释，
   而不是把断言删掉让它变绿。

## 5. 未做与边界

- **没有改产品代码**，只加了 4 项测试。
- **没有给 `capabilities.name` 加唯一约束**：那会改变生产写入语义
  （`register_capability` 会开始报错），是**产品决策**，不是安全顺手改。
- **未接线就不算缺陷**：`register_capability` 没有调用者，我只是**记录**它能造重复行，
  没有修它。
- **12% 是这台机器的时钟分辨率下的读数**（Windows tick 约 1ms），换机器会变；
  它证明的是"平局可达"，不是"线上发生率"。
- 前几轮开放项不变：明文库→加密库**转换流程**、`SORA_DB_KEY` 与 vault **优先级**、
  `public_export` 未接线、`keep_days` 未接 IPC、真 QQ 凭据验收未做。
