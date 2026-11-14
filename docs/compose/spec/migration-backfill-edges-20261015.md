---
feature: migration-backfill-edges
status: implemented
updated: 2026-10-15
implementation-baseline: 0fdbb02
implementation-state: verified
---

# 0020 的数据回填：行为是对的，但没有任何用例在守

归属[路线图 11.10](../../spec/sora-overall-plan.md#1110-发布验收开放最后收口)的
「旧版真实数据经新的 schema 迁移」。接
[schema-generation-guard-20261015.md](schema-generation-guard-20261015.md)
（同一条验收的「拒写」半边，已落）。

## 1. 先核实现状：两条半边一条有固定，一条没有

11.10 这一句含三件事，逐件核：

| 半句 | 现状 |
|---|---|
| 覆盖中断 | 迁移跑在一个事务里，中断即整体回滚 |
| **失败回滚** | **已有厚实的固定**：`test_memory_continuity.py:982` 注入 `CREATE TABLE memory_retrieval_traces` 失败，断言 schema 前后逐字一致、数据不动、迁移 id 未记录 |
| **旧二进制拒写新库** | 上一片已落（`SchemaTooNewError`） |
| **旧版真实数据经新 schema** | **0020 里有数据回填，但边界行为零用例** |

`0020_memory_continuity` 不是纯 DDL——它有一条数据回填：

```sql
INSERT INTO assertion_sources (assertion_id, evidence_id, created_at)
    SELECT a.id, a.source_evidence_id, a.created_at FROM assertions a
    JOIN evidence_events e ON e.id = a.source_evidence_id;
```

## 2. 探针读数：行为全对，但那是「碰巧对」

在**真实的既有行**上跑（先滚回 pre-0020 形状，再灌 5 条断言，再迁移）：

```
seeded 5 assertions (1 ok, 1 missing src, 1 null, 2 citing the same ev)
apply_migrations applied: ['0020_memory_continuity']
backfilled rows: 3
  a-dup1 <- ev-1
  a-dup2 <- ev-1
  a-ok   <- ev-1
  the ok pair backfilled: True
  missing source skipped (no crash): True
  null source skipped: True
  both same-evidence assertions backfilled: True
  no PK violation (rows == distinct pairs): True
  memory_context_state rows: 1
```

五条边界全对。但 `grep assertion_sources tests/test_memory_continuity.py`
的 5 处命中全是**别的话题**（表存在性、forget 传播、失败回滚的「不在」）——
**回填本身的边界一条都没固定**。

这不是「测试覆盖率不足」的形式问题：那条 `JOIN` 的跳过行为是**副作用**
（`JOIN` 天然过滤掉悬空引用与 NULL），不是谁写下来的决定。于是：

- 有人把 `JOIN` 改成 `LEFT JOIN`「让回填更完整」→ 悬空引用被写进
  `assertion_sources`，而它有 `REFERENCES evidence_events(id)`——
  行为从「跳过」变成「撞外键或写脏行」，**没有任何用例会红**；
- 有人给 `assertion_sources` 加 `UNIQUE(assertion_id)`「一个断言只能有
  一个来源」→ 同一 evidence 被多条断言引用的真实数据直接迁移失败；
- 这两处都是**数据迁移**的典型改法，而本仓的迁移是 append-only 的
  （历史迁移不改写），所以它们只可能以「新迁移」的形式出现——
  那就更该有一条固定说明旧行为是什么。

## 3. 契约

把探针读数固定成一组用例（`tests/test_migration_backfill_edges.py`）：

1. **正常引用被回填**：assertion 引用真实 evidence → `assertion_sources`
   出现该行，且 `created_at` 取自**断言自己的** `created_at`（不是迁移
   时刻——回填不是新事实，时间必须继承）。
2. **悬空引用被跳过**（`JOIN` 而非 `LEFT JOIN`）：引用不存在的
   evidence_id 的断言**不产生行**，且迁移**不崩**。
3. **NULL 来源被跳过**：`source_evidence_id IS NULL` 不产生行。
4. **同一 evidence 被多条断言引用 → 全部回填**：`assertion_sources` 的
   主键是 `(assertion_id, evidence_id)`，**不是** `evidence_id`——
   固定这一点，挡住「加 UNIQUE(assertion_id)」这类改动。
5. **`memory_context_state` 恰好一行**（`id=1, revision=0`）：它是单行
   状态表，重复种子会破坏 `CHECK (id = 1)` 的意图。

**全部在「滚回 pre-0020 形状 → 灌真实行 → 迁移 → 读回」的闭环里**，
与探针同一手法；滚回用 `DELETE schema_migrations` + `DROP` 0020 创建的
对象，`START` 纪元不变。

### 3.1 不做

- **不改 0020 本身**：行为已经对了，本片是**补充固定**不是修缺陷。
- **不加新迁移**：迁移计数仍 48。
- **不横扫其他数据回填**：`grep` 过 `store/db.py`，**从既有表搬数据的
  只有 0020 这一处迁移**，但它有**两条**数据路径——除
  `assertion_sources` 回填外，还有 `legacy_deleted`（把迁移前就存在的
  tombstone 传播成 invalidate）。本片固定第一条（有真实边界可言），
  第二条是规则驱动的全集扫描、边界即「迁移前就忘过的也要作废」，
  由 `test_memory_continuity` 的 forget 传播用例覆盖，不重复固定。
  若将来新增数据回填，本文件的方法可照抄。

## 4. 验证计划（预注册数字）

1. `tests/test_migration_backfill_edges.py`：上表 5 条，全部对真库跑。
2. **负对照**：把 `JOIN evidence_events` 改成 `LEFT JOIN` → 第 2 条转红
   （悬空引用开始产行）；给 `assertion_sources` 的种子语句加
   `DISTINCT` 或改主键 → 第 4 条转红。
3. 既有回归：`test_memory_continuity`、`test_schema_generation_guard`、
   `test_migration`、`test_migration_blocking`、`test_adr_tables`、
   `test_ddl_single_source`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 48）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **滚回手法与「失败回滚」测试的注入手法不同**：那测试用
  `event.listen` 注入失败；本片直接 `DELETE schema_migrations` + `DROP`。
  两者目的不同（一个证回滚，一个造旧库），但要在 docstring 里说清，
  免得下一个人以为是重复代码。
- **`_ensure_column` 不可逆**：滚回时 `ALTER TABLE … DROP COLUMN` 在
  本机 SQLite 可用（3.35+），但**别的机器**可能不支持。本片只 DROP
   0020 新建的表与触发器，不碰它加的列——列留着不影响本组断言。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 回滚助手 | `tests/test_migration_backfill_edges.py::_roll_back_to_pre_0020`（删 id + DROP 0020 的四触发器三表） |
| 用例 | 同文件 6 条 |

**不动任何生产源码**——本片是补充固定，0020 的行为已经对了。

### 6.2 两处实现时的判断

1. **回滚手法与「失败回滚」测试刻意不同**。那测试用
   `event.listen` 注入失败、证「失败的迁移不留痕迹」；本片**制造一个
   旧库**（删 id + DROP 对象）好让回填在既有行上被观察。目的不同，
   在 docstring 里写明，免得下一个人以为是重复代码。
2. **只 DROP 0020 新建的表与触发器，不碰它加的列**。
   `_ensure_column` 加的列留着不影响本组断言，而
   `ALTER TABLE … DROP COLUMN` 不是所有 SQLite 版本都支持——
   **能少依赖一个版本特性就少依赖**。

### 6.3 一处比预期更严重的负对照

把 `JOIN` 改成 `LEFT JOIN`（spec 预注册的负对照）后，**2 条转红**，
且失败方式比我预测的更硬：

```
sqlite3.IntegrityError: NOT NULL constraint failed: assertion_sources.evidence_id
```

`LEFT JOIN` 让悬空/NULL 来源也进 SELECT，而
`assertion_sources.evidence_id` 是 `NOT NULL`——于是**迁移直接失败**，
不是「静默写脏行」。spec §2 写的「行为从跳过变成撞外键或写脏行」
说对了方向，实际是**撞 NOT NULL**。修正记录在此。

### 6.4 Verification

- `tests/test_migration_backfill_edges.py` **6 passed**：
  真实引用的 `created_at` **继承断言自己的**（不是迁移时刻——回填不是
  新事实）；悬空引用被跳过（`JOIN` 而非 `LEFT JOIN`，且不崩）；
  NULL 来源被跳过；**同一 evidence 被多条断言引用时全部回填**
  （主键是 `(assertion_id, evidence_id)` 而非 `evidence_id`）；
  `memory_context_state` 恰好一行 `(1, 0)`；**重放迁移不重复产行**。
- 定向 **57 passed**：上表 + `test_memory_continuity`（含既有失败回滚厚实的固定）、
  `test_schema_generation_guard`、`test_migration`、`test_migration_blocking`、
  `test_adr_tables`、`test_ddl_single_source`、`test_backup`。
- **负对照**：`JOIN → LEFT JOIN` → **2 条转红**（NOT NULL 约束失败）。
  恢复后 6 passed、`ruff` 全范围绿。
- 全量 pytest **2415 passed / 9 skipped / 3 xfailed**（380s），零失败。

### 6.5 未做（明确不冒充）

- **不改 0020**：行为已对，本片补充固定不修缺陷。
- **不加迁移**：计数仍 48。
- **0020 的第二条数据路径不固定**：`legacy_deleted`（把迁移前就存在的
  tombstone 传播）是规则驱动的全集扫描，边界即「迁移前就忘过的也要
  作废」，由 `test_memory_continuity` 的 forget 传播覆盖，不重复固定。
- **真实旧安装包的端到端仍未做**（H1）：本片是「同一 schema 内重放
  回填路径」，不是「拿 11.1 时代的冻结包迁到 48 项」——后者需外部
  资产，11.10 原文即要求「非同 schema 回放」。

### 6.6 末道门

- 全量 pytest **2415 passed / 9 skipped / 3 xfailed**（380s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **48**，本片不加迁移）。
- `perf_all.py`（**完整 25 步**）：见提交信息。
- 协议未改动，故无需重生成。