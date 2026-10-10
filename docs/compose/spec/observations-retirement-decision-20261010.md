# E11 决策：observations 表显式退役（2026-10-10）

- 状态：判定已定（退役），工程面收口（波次二；本片由集成负责人自审自执）
- 服务目标：plan-review §2.1 E11「observations 表：无生产读面、无来源
  传播——接读面（先补来源）或显式退役」；entity 切片
  [S4].2 的记账；handoff §6.110 的注册表清零语境
- 决策性质：**产品判定（用户已授权代做，判定理由如实记录于本文）**

## [S1] 事实基线（2026-10-10 逐条核实）

1. **表**：`observations`（observation_id/source_kind/source_ref/
   content/reliability/captured_at/valid_until），迁移 0006 建。
2. **写面**：`Perception.record`（cognition/world.py:179）是唯一写入
   API；生产代码**零调用**（app.py 构造了 `Perception()` 实例并注入
   IPC context，但 `ctx.perception` 无任何 handler 读取；唯一调用在
   `tests/test_entity_attention.py`）。
3. **读面**：全仓无任何 `SELECT ... FROM observations`。
4. **来源纪律**：无 `source_evidence_id` 列、不在 `_KIND_TABLES`
   （entity 切片 [S4].2 明确记账「无账写入」）；遗忘传播不覆盖它。
5. **产品面**：观察流（世界知识感知）在路线图 11.x 无任何立项条目；
   `world.py` 的实际服役面是 WorldClaimStore/WorldInterestStore
   （`world.interest.list` IPC），与 observations 无关。

## [S2] Decision（判定理由）

**退役**：迁移 0040 `DROP TABLE observations`；`Perception` 类删除
（含 `RELIABILITY` 表与其唯一测试）；app.py / IPC context 的
perception 装配移除。理由：

1. **接读面的前提不存在**：读面需要先有产品语义（谁在什么时候观察
   什么、observation 与 reflection/episode 的关系），而这不是工程
   可以代替的产品判定——计划里它从未立项。E7 的教训反过来用：
   「暂无调用方」的悬置要么接线要么降级，表也一样。
2. **无账写入是活的纪律债**：entity 切片把注册表清零时，这张表被
   [S4].2 显式豁免并记账。留着它意味着每个新传播规则都要解释
   「为什么 observations 不用闭包」；删掉是唯一让豁免消失的方式。
3. **零数据损失**：无生产写入 → 表在所有真实库里是空的；DROP 不
   丢任何用户数据。存量测试库与新库同路径。
4. **复活路径明确**：若未来立项观察流，新迁移重建表**必须带来源列**
   （吸取 0006 的教训），并在 `_KIND_TABLES` 注册——本文 [S4].1
   是复活时的前置条件清单。

不做：保留表只删写面（半退役）——空表+无 API 仍要付传播豁免的解释
成本，且「表在但没人写」比「表不在」更容易被误读为数据面。

## [S3] Verification（计划）

- 迁移 0040 落地：`MIGRATION_IDS` 39→40 项（**迁移计数纪律**：
  handoff 的计数 38 是上次增量时的快照，本片把它更新为 40 并在
  handoff 补一行）；`test_migrations` 类测试全绿。
- 定向：`test_entity_attention.py` 的 perception 用例改为「类不存在」
  pin（防止复活时无声回归）；其余用例零改动应全绿。
- `grep observations core/src` 归零（表名只出现在迁移 0040 与其
  测试）；`Perception` 归零。
- 集成：全量 pytest、ruff、doc_claims（引用 `test_entity_attention.py`
  与迁移名的 claim 校验）、eval_all（C0 组件在列）。

## [S4] Limitations / not accepted

1. 复活前置条件（写给未来切片）：新表必须带 `source_evidence_id`、
   进 `_KIND_TABLES`、写面经 CognitiveCommitter 带账、读面先于写面
   定义产品语义。缺一即重演本片的「无账写入」。
2. 本退役不做「导出存量数据」——事实基线 #3 已证明无生产写入，
   空表无数据可导；若某开发库有测试残留，随库丢弃。
3. `world.py` 的其余服役面（claims/interest）不动；本片只退役
   observations 这一张死表与其写入类。

## [S5] Verification（实际执行结果）

- 状态：已执行并收口（2026-10-10）。迁移 0040 落地（`DROP TABLE IF
  EXISTS observations`），`Perception` 类、`RELIABILITY` 表、app.py
  装配与 IPC context 槽全部删除；`grep observations core/src` 仅剩
  迁移 0040 与评测参数名（shared_project_eval 的形参，非表）。
- 迁移冒烟：新库 `apply_migrations` 39 项全应用、0040 在列、
  sqlite_master 中 observations 不存在（实测输出）。
- 测试改 pin：`test_entity_attention.py` 的 perception 用例改为
  「类不存在 + 表不存在」双 pin（防复活无声回归，复活须新切片带
  来源账——[S4].1 前置条件写进断言消息）；同文件其余 3 项零改动绿。
- 迁移计数纪律：handoff 补 §6.111（**38→39**——初稿笔误写成
  39→40，doc_claims 立刻抓出 `plan has 39`，按脚本输出订正；
  该次抓红本身是计数纪律在工作的证据）；当前计数 39 在 §6.111
  声明，历史段落 23/24/25/27/29/38 按 append-only 不回改。
- 门（实际执行）：定向 35 passed（entity_attention + perf_hotpaths
  迁移数对账 + sqlcipher 迁移记录数）；全量 pytest **1853 passed /
  9 skipped / 3 xfailed**（与 E10 后持平——退役删的测试改成了 pin，
  数量不增减）；ruff 全绿；eval_all `EVAL_ALL_OK`（827 cases）。
  过程如实记录：app.py 的批量字符串替换第一次把 import 行弄出尾逗号
  语法错误（3 个收集错误当场暴露、当场修为单行净 diff）；world.py
  删类后两个 import 由 ruff --fix 清掉。
- 复活前置条件（[S4].1）重申：来源列 + _KIND_TABLES 注册 +
  CognitiveCommitter 带账 + 读面产品语义先行。
