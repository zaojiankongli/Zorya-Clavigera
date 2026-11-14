---
feature: schema-generation-guard
status: implemented
updated: 2026-10-15
implementation-baseline: 69fb678
implementation-state: verified
---

# 旧二进制拒写新库：现在它不但不拒，还认为自己是最新的

归属[路线图 11.10 发布验收](../../spec/sora-overall-plan.md#1110-发布验收开放最后收口)
的「**旧二进制拒写新库**」——四条验收里唯一一条**本地可验证**的。

## 1. 探针读数：没有任何保护

`apply_migrations` 的机制是「**只应用缺失的 id**」。一个知道 48 个迁移的
旧二进制打开一个已到 HEAD（48 个）的库：

```
=== this build knows 48 migrations ===
=== simulating a binary that knows 40 ids ===
=== what an old binary would see on open ===
  migrations it thinks are missing: 0 -> []
=== can the old binary write? ===
  created project: fe2beaee…
  row present in a schema it does not fully know: True
=== columns a later build would expect on goals ===
  ['created_at', 'goal_id', 'kind', 'owner', 'parent_id', 'priority',
   'reason', 'status', 'success_criteria', 'title', 'updated_at']
```

三件事同时成立：

1. 它认为**没有缺失的迁移**（`known - recorded = ∅`）——因为「缺失」的
   定义是「我认识的而库没有」，**反方向（库有我却不认识的）没人查**；
2. 它**写成功了**，写进一个含 `owner`/`parent_id`/`success_criteria` 的
   `goals` 表——这三列都是后来的迁移加的，它从未听说过；
3. `schema_migrations` 表**本来就在**，只是没人拿它做版本比对。

11.10 写的是「**旧二进制拒写新库**」。当前行为正好相反：
**旧二进制静默写新库**，而且自以为状态最新。

## 2. 危害不是「写坏一行」

一个只认识 40 个迁移的二进制，其代码对后 8 个迁移引入的列**没有任何
概念**。它写的每一行：

- 可能漏掉**新加的 NOT NULL 列**（默认值兜住，语义却缺了）；
- 可能违反**新加的约束**（CHECK/触发器）；
- 更根本的：**升级回退**（用户装回旧版）时，旧版对着新库继续跑，
  下一次升级再跑新迁移——迁移的幂等性各自成立，但**中间那段旧版写入的
  数据**没有人为它的语义负责。

11.10 把这条与「中断、失败回滚」并列，是因为它是**同一类风险**：
数据在写入方不理解的状态下被改。

## 3. 契约

### 3.1 打开时比对「库的世代」与「本二进制的世代」

`schema_migrations` 已经记录每个 id，取**本计划认识的最后一个 id**
作为本二进制的世代；库里出现的**最大 id**（按 `MIGRATION_IDS` 顺序下标）
作为库的世代。

```
库世代 > 二进制世代  ->  拒写（本片）
库世代 < 二进制世代  ->  正常迁移（已有行为，不动）
```

**为什么用「id 在 MIGRATION_IDS 中的下标」而不是 id 字符串比大小**：
迁移 id 是 `0001_initial` 这种**带名前缀的字符串**，字典序与序号**不
一致**（`0009` > `0010` 字典序为真，但 `0042` vs `0043` 没问题；
一旦出现非零前缀或名字变化就会错）。下标是顺序的唯一真相。

### 3.2 拒写是 fail-closed 且带可执行信息

抛出 `SchemaTooNewError`，消息含：

- 库的世代（最大已知 id）与二进制的世代；
- **库有哪些本二进制不认识的 id**（前若干个），让用户/日志知道
  「新在哪里」。

`app.py::open_store` 捕获它并转成启动失败（日志 + 非零退出），
**不尝试自动降级、不删库、不静默继续**。

### 3.3 同名兼容：未知 id 不在计划里怎么办

库里出现**完全不在 `MIGRATION_IDS` 中**的 id（例如未来版本用了我们
不知道的命名）：同样按「库世代 > 二进制世代」处理——**无法定位下标
即视为更新**，fail-closed。猜「它大概是老的」正是这条要防的事。

### 3.4 不做

- **不做双向迁移/降级**：那是产品决策，且 11.10 没要求。
- **不删库、不自动重建**：数据丢失风险高于收益。
- **不改迁移执行本身**：`库世代 < 二进制世代` 的路径完全不动。
- **不加 `PRAGMA user_version`**：`schema_migrations` 已是事实库，
  再加一列版本号就是第二处真相（本项目反复避免的形状）。

## 4. 验证计划（预注册数字）

1. `tests/test_schema_generation_guard.py`：
   - **核心回归**：造一个「库比二进制新」的状态（手工往
     `schema_migrations` 插一个本计划没有的 id）→ `apply_migrations`
     **抛 `SchemaTooNewError`**，且消息含该 id；
   - **拒写先于任何写入**：抛错时库里**没有**新增行（用一张表的行数
     前后比对证明）；
   - **未知命名同样拒写**（插一个 `9999_future_thing`）；
   - **正常路径不回归**：库落后于二进制 → 正常迁移到 HEAD；
   - **世代顺序用下标不是字符串**：构造一对「字典序与序号相反」的 id
     证明比对正确（如 `0042_x` vs `0043_y` 之外，专门用一个反直觉的）；
   - 错误类型可从 `sora.store` 导入（壳/运维能捕获）。
2. **负对照**：把拒写判断删掉 → 核心回归转红（不再抛错）。
3. 既有回归：`test_migration_blocking`、`test_backup`、`test_adr_tables`、
   `test_ddl_single_source`、`test_store_migrations` 相关、`test_soak`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 48）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **`app.py::open_store` 的启动路径变了**：拒写要从「启动失败」变成
  「**清楚的启动失败**」（日志说明新旧世代）。这是本片的目的，
  但要确认没有测试断言「open_store 永不因迁移失败」。
- **备份恢复路径**：restore 一个**旧**备份到新库上——那是
  `库世代 < 二进制世代`，走正常迁移，不受影响；但要确认
  `test_backup` 里没有「恢复后直接打开」的顺序会撞上新拒绝。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 错误类型 | `store/db.py::SchemaTooNewError`（`db_generation` / `binary_generation` / `unknown` 三个机器可读字段） |
| 拒写判定 | `store/db.py::_refuse_if_db_is_newer`，在 `apply_migrations` 的**同一事务内、应用任何迁移之前** |
| 导出 | `sora.store.__init__`（壳/运维可捕获） |
| 启动日志 | `app.py::open_store` 捕获后打清楚的一行再 `raise` |
| 测试 | `tests/test_schema_generation_guard.py`（8） |

### 6.2 四处实现时的判断

1. **世代按 `MIGRATION_IDS` 下标比，不按 id 字符串比**。id 是
   `0001_initial` 这种带名前缀的文本，字典序与序号只是**碰巧**一致
   （靠零填充）；任何重编号或非零前缀都会让文本比较彻底反过来。
   spec §3.1 写明了这条，并有一条专测用 `0009` vs `0010` 这对
   「文本更小但序号更小」的陷阱固定住。
2. **拒写必须在事务内、应用任何迁移之前**。若放在循环里，一个「库更新」
   的状态可能先跑掉几条本二进制认识的迁移再被拒——数据库会停在一个
   **两个世代都不完全理解**的状态。用例 `test_the_refusal_writes_nothing_
   at_all` 用前后 id 集合逐字比对固定住。
3. **无法定位的 id 视为更新，而不是猜它旧**。库里出现不在计划里的 id
   （未来版本的命名）时，「猜它大概是老的」正是这条要防的事。
4. **拒写后仍 `raise`，不只是记日志**。日志是给运维的，`raise` 是给
   调用方的：静默降级会让「拒写」变成「劝写」。

### 6.3 两处被读数纠正的地方

1. **迁移计数不是 48 条连续编号**：计划有 48 项，但最后一项是
   `0049_project_disagreements`（`0003` 跳过）。我最初按「len+1」造
   测试用的未来 id，结果撞上真实命名。改为 `len + 500` 并注释说明
   「beyond the plan's last POSITION, not merely its last number」。
2. **`db_generation` 该报哪个**：第一版优先报「能定位的最大 id」，
   于是只有不可定位 id 时报的是计划最后一项——**丢掉了最有信息量的
   那个**。改为优先报不可定位 id（它点名了真正不认识的东西），
   计划最后一项仍在 `binary_generation` 里，完整列表在 `unknown`，
   两边都不丢。

### 6.4 Verification

- `tests/test_schema_generation_guard.py` **8 passed**：
  **核心回归**——库比二进制新 → 抛 `SchemaTooNewError` 且消息点名
  那个新 id；**不可定位的 id 视为更新而非猜旧**；**拒写不落任何迁移**
  （前后 id 集合逐字比对）；**库落后仍正常迁移**（删一条 id + 删一列，
  重跑后迁移与列都回来）；**已最新则什么都不做且不报错**；
  **世代按下标不比字符串**（`0009`/`0010` 陷阱 + 专测超尾 id）；
  **错误带机器可读字段**（`db_generation` / `binary_generation` /
  `unknown`）。
- 定向 **33 passed**：上表 + `test_migration`、`test_migration_blocking`、
  `test_backup`、`test_soak`、`test_architecture_layers`——**既有迁移与
  备份路径零回归**。
- **负对照**：把拒写判断换成 `if False:` → **5 条转红**。恢复后
  8 passed、`grep 'NEGATIVE CONTROL|if False'` 零残留。
- 全量 pytest **2409 passed / 9 skipped / 3 xfailed**（412s），零失败。

### 6.5 未做（明确不冒充）

- **不做降级/双向迁移**：产品决策，11.10 未要求。
- **不删库、不自动重建**：数据丢失风险高于收益。
- **`PRAGMA user_version` 不加**：`schema_migrations` 已是事实库，
  再加一列版本号就是第二处真相。
- **干净机实测未做**（H1 外部条件）：本片只做代码级拒写，
  「真实旧安装包 + 真实新库」的端到端属发布验收现场项。

### 6.6 末道门

- 全量 pytest **2409 passed / 9 skipped / 3 xfailed**（412s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 48 项，本片不加迁移）。
- `perf_all.py`（**完整 25 步**）：见提交信息。
- 协议未改动，故无需重生成。