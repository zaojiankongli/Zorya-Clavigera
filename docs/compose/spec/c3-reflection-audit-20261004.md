# C3 审计切片：反思的证据从哪来、确认后往哪去（2026-10-04）

- 状态：**审计（不含实现）**——本文只登记「核过的现状」与「动手前必须先修的口子」。
  §4 的实现项一条都没做，§5 的 Verification 表在实现前保持空。
- 服务目标：G3（共同经历会影响以后，但不越界）；执行计划 C3.2/C3.3；验证档 V1/V2。
- 路线图归属：`docs/spec/sora-overall-plan.md` §11.3/§11.9。
- 前置事实：`reflections.provisional` 列与 `list_provisional()`/`promote()` 已在工作树里
  （未提交批次，db.py 迁移注释自称 C3-a），本片不重做存储，只查它通不通。

## [S1] 审计方法

按**出口**逐个查，而不是按模块读：一个能力有 N 个出口，只要有一个出口没装栅栏，
全绿的其他出口就会替它掩盖缺陷（本项目已在「表现层词表落后于存储词表」上踩过一次）。
每条结论给 `file:line`；「0 调用点」这类结论一律来自全仓 grep，且 grep 范围写明
（`core/src`、`tests`、`shell/src`、`shell/e2e`、`packages/protocol`）。
不引用毫秒，不引用旧读数。

## [S2] 现状事实表（全部核过）

### 存储与引用

| 事实 | 证据 |
| --- | --- |
| 反思必须带 evidence refs，空 refs 直接拒绝 | `core/src/sora/cognition/reflection.py:32-33` |
| 写入时对 refs 做**类型化存在 + 墓碑**校验，整批全有或全无 | `reflection.py:42` → `cognition/sources.py:302-342` |
| 可引用的 kind 已含 `project_artifact`（步骤产物可当证据） | `sources.py:31` |
| `provisional` 列存在，默认 0；迁移注释标 C3-a | `core/src/sora/store/db.py:2164-2174` |

### 反思的全部出口（逐口）

| # | 出口 | 位置 | 生产可达 | provisional | invalidated |
| --- | --- | --- | --- | --- | --- |
| O1 | 写·归纳 | `ipc/server.py:1337-1343` `reflection.induct` → `reflection.py:152-200` | 是 | **恒写权威行**（`add_reflection` 未传 provisional，默认 False，`reflection.py:193-198`） | 由 O9 兜 |
| O2 | 写·端口 | `reflection.py:23-68` `add_reflection` | **除 O1 外无生产调用点**（全仓 grep 命中仅 `tests/`） | 有参数、无人用 | 写时校验 |
| O3 | 读·权威 | `reflection.py:70-99` `list_active()` | 是：`ipc/server.py:515`（快照）、`ipc/server.py:1331-1335`（`reflection.list`）、`runtime/runs.py:596-602`（进 prompt） | 默认排除（`reflection.py:77`） | 只取 `status='active'`，天然排除 |
| O4 | 读·候选 | `reflection.py:101-124` `list_provisional()` | **0 调用点** | — | 过滤 active |
| O5 | 变更·确认 | `reflection.py:126-150` `promote()` | **0 调用点** | 唯一入口 | **不复核来源是否仍活着** |
| O6 | 变更·容量归档 | `reflection.py:246-328`（`retention.apply` 走 `ipc/server.py:1345-1348`） | 是 | — | **不区分状态，见 F-3** |
| O7 | 读·归档清单 | `reflection.py:356-371` `archived()` | 0 调用点（仅 `tests/test_rekey_and_restore.py:109`） | — | 只列 archived |
| O8 | 变更·恢复归档 | `reflection.py:330-354` `restore_archived()` | 0 调用点（仅 `test_rekey_and_restore.py:113/124/127`） | — | 要求 archived |
| O9 | 传播·遗忘 | `cognition/lifecycle.py:327-352`：`evidence_json` 引用图**多跳定点**扫描，命中即置 `invalidated` 并打墓碑 | 是（forget 主路径） | — | 这是唯一真正的关闭口 |
| O10 | 声明·注册表 | `sources.py:29`（kind→表）+ `sources.py:172-177`（`source_kind="reflection"` 规则） | 是 | — | 完整性有反证测试 |
| O11 | 评测/性能清单 | `evaluation.py:418-421`（C5 组只列测试文件）、`performance.py:329`（模块名） | 是 | 无判断 | 无判断 |

### 相邻面（同一句话里容易被当成「已具备」的东西）

| 事实 | 证据 |
| --- | --- |
| 进 prompt 的只有正文，**证据引用不注入**，模型看不到「这条反思凭哪条证据」 | `runtime/runs.py:602`（`"；".join(r["text"] ...)`） |
| 壳侧没有任何反思入口：`shell/src`、`shell/e2e` 全仓 grep `reflection` **0 命中** | grep 范围见 S1 |
| 协议只有 `reflection.list` / `reflection.induct` / `retention.apply` / `reflection.state`，**没有候选与确认命令** | `core/src/sora/protocol/messages.py:98-100,158` |
| 「用户明确反馈」目前是另一条链：`initiative.decide` 只写候选状态，不产反思 | `ipc/server.py:1161` |
| 世界观点 `viewpoints` 表**既无来源列也无确认标记**，且不在可引用 kind 里 | `store/db.py:1185-1191`、`sources.py:25-37` 无 `viewpoint` |
| 权威成长的写入 `snapshot_identity()` 无生产调用点（有 IPC 读面 `identity.state`，写面闲置） | `cognition/care_identity.py:118-139`、调用点 grep 仅 `app.py:247` 构造 |

## [S3] 发现（按「动手前必须先处理」排序）

### F-1 反思的证据链在两个端口上都没接线（C3.2）

`activity_execution.py:617-629` 定义了成功后观察者（`set_success_observer`）与调用点
`_observe_success`，注释已经写明它是「她完成了真实工作 → 反思**候选**」的位置，
并写明失败/取消/中断一律不产观察。**但两端都是空的**：

- `set_success_observer` 在 `core/src`、`tests`、`shell` 里 0 调用点；
- `_observe_success` 只有定义（`activity_execution.py:631`），全文没有任何 `await`；
- 三个终态出口各自 `await self.publish(snapshot)`（`activity_execution.py:917`、`1600`、`1740`），
  没有一处配对调用观察者。

结论：C3.2「step 成功作为反思候选证据」**目前不存在**，不是「接了一半」。
唯一在写的生产路径 O1 是从断言频次归纳，与她的真实工作无关。

顺带：`_observe_success` 的兜底 `except` 里用了**未导入的 `logging`**（原
`activity_execution.py:634`，ruff F821 抓到）——「坏观察者不能拖垮已成事实」这道守卫
自己会抛 `NameError`。今天因 F-1（没有观察者）不可达；F-1 一修就可达。
**已在本批次修掉**（补 `import logging` + 模块级 `logger`，与
`activity_autonomy.py:40-49`、`life_loop.py:32` 同风格）。

### F-2 标记面只到存储层，导致「待确认」是一个空集合（C3.3）

`provisional` 的值域、读取默认排除、候选清单与 promote 都在 store 里做对了，
但没有任何生产出口能往这个集合里放东西（F-1）、也没有任何出口能读它或确认它
（O4/O5 均 0 调用点，协议无命令，壳无 UI）。于是：

- 现状下 `provisional=1` 的行数恒为 0，「待确认观点 vs 权威成长」这个区分**不可被观察**；
- 唯一写反思的 O1 直接写权威行，进 prompt（O3）。也就是说，**能进模型的那条路恰好是绕过标记的那条**。

这不是「缺一个 UI」那么轻：`reflection.py:73-76` 的注释本身就写着——把「她完成了某步」
不加标记地喂给模型，正是「事实变成没人说过的性格论断」的方式。当前实现里唯一的写入者
没有遵守这条自己的判断。

### F-3 遗忘传播：主链闭合，但容量归档能把 `invalidated` 改写成「可恢复」（逐口审计的结果）

先说成立的部分（用户提的「A1 注册表已含 reflection，需核实」→ **核实为真**）：
`sources.py:29` 有 kind 映射、`sources.py:172-177` 有传播规则声明、
`lifecycle.py:327-352` 实现了多跳定点关闭并打墓碑，且完整性有反证测试钉住
（`tests/test_forget_propagation.py:55` 全量核、`:73` 删一条规则必须报出该 kind）。

不成立的部分在 O6：容量归档的候选查询是

```sql
SELECT reflection_id FROM reflections ORDER BY created_at ASC LIMIT :n
```

（`reflection.py:270-277`，`archive` 分支），**没有 status 过滤**；且 overflow 用
`SELECT COUNT(*) FROM reflections` 全行计数（`reflection.py:264`）。于是一条已被
`invalidated` 并打了墓碑的反思，只要排在最老的 N 条里，就会被 `UPDATE ... SET
status='archived'`（`reflection.py:279-284`）**改写状态**。而 O8 `restore_archived()`
只要求当前状态是 `archived`（`reflection.py:345`），不复核来源、不复核墓碑。

后果分两级，如实写：

1. **今天可达**：被遗忘的反思状态被篡改为「archived」，`archived()` 会把「被遗忘的东西」
   和「容量归档、可以恢复的东西」混在同一张清单里（O7 的语义被污染）。
2. **接通即可达**：O7/O8 目前没有生产调用点。C3.3 一旦把候选/恢复的评审面接进 IPC 与壳
   （正是本片要做的事），第 1 级就立刻变成「被遗忘的反思重新进 prompt」。

所以修复必须**先于**接通评审面，而不是之后补。同理 O5 `promote()` 也不复核证据是否仍活着：
今天靠 O9 把行置成 `invalidated`（promote 只接受 active）侥幸安全，
但这份安全依赖另一个模块的写序，没有被钉住——接通评审面时应与 O8 一样改成 fail-closed 重校验。

### F-4 步边界只检查「来源 id 非空」，不检查它是不是一条真实证据

实现时才发现，写在这里以免被当成既有事实：`normalize()` 只要求 `input_refs[].source_id`
非空（`application/activity_execution.py:723-725`），`_commit_success` 把它原样写进
`project_artifacts.source_evidence_id`（同文件 `:1260` 附近）。于是"companion 完成必须自带
来源证据"这道门，对一个任意字符串也放行——`shell/e2e/life-project.e2e.mjs:164` 正是用
`"evidence:e2e-opening-request"` 这个不存在的 id 跑通了一步。

后果对本片的意义：反思写入要求引用**存在且未遗忘**的行（`sources.py:302-342`），所以
观察者若采信那列，遇到假 id 就整条拒绝，评审面静默为空——这正是 e2e 抓到的现象。
本片的做法是观察者只引用必定存在的产物行（INV-05 保证与修订同事务写入），把这道门的
存在性校验留作 B4 授权链的独立修复：它一改就会牵动 20+ 个用假来源跑步骤的既有测试与
两处 e2e，不该塞进 C3 顺手做。

## [S4] 本切片要做的最小纵向（审计之后才允许动手的部分）

依赖顺序，一条也不能跳：

1. **先关 O6/O8/O5 的复活口**（F-3）：归档候选查询只取 `status='active'`；
   `restore_archived()` 与 `promote()` 在写入前重跑 `validate_refs(evidence_json)`，
   任一来源被遗忘就拒绝。反证：删掉任一处 `validate_refs` 必须让测试变红。
2. **再接 F-1 的线**：把三个终态出口的 `publish(snapshot)` 收敛成一个 announce 点
   （publish + observe），使「新加一个终态出口却忘了观察者」这类漂移在结构上不可发生；
   观察者在 `app.py` 注册（不依赖 Provider，离线也能产候选），内容为
   `kind="step_outcome"`、refs = `project_artifact:<completed_artifact_id>` + 该步来源 evidence，
   `provisional=True`；**重放不得二次产生**（同一 step 只允许一条来源反思，用幂等键或
   refs 去重，并写明选了哪条路径与为什么）。反证：喂一个 `failed` 快照必须 0 条产出。
3. **再开 F-2 的标记面**：协议新增 `reflection.provisional.list` 与 `reflection.promote`，
   IPC handler + 协议重生成 + `hello.ack`/事件面按需扩展；壳给一个最小入口（候选可见、
   可确认，权威面不含未确认项）。判定标准不是「有按钮」，而是同一条候选在
   `list_active()`（默认）里不出现、在候选清单里出现、promote 之后才进 prompt。
4. **O1 的自我一致**：归纳路径产出的是「非新事实」的观察，按 `reflection.py:73-76` 的
   判断它同样应记为候选。这条要显式决定并写在这里，不留给实现时顺手。

**本片明确不做**（避免范围漂移，逐条给理由）：

- `viewpoints` 补来源列与确认标记：需要迁移，且属于 A 系列（作用域/来源）而不是 C3，单开一片。
- `snapshot_identity()` 的写点（权威成长真正发生）：与 C3 的标记面相关但不是这条纵向必需的，
  先留「写面闲置」的事实记录（§2 相邻面最后一行）。
- prompt 注入证据引用：改了模型可见面的形状，需要真模型反馈才能判好坏，归 F1。
- D4 原生实测、F1/F2 外部条件项：不在本切片。

## [S5] Verification（本文保持「不含实现」）

→ §4 已由 **`c3-step-outcome-review-20261004.md`** 执行并回填结果。那片另外撞出一处
本审计漏掉的授权缺口（该片的发现 F-4：步边界不校验来源 id 是否真的是一行证据——
`life-project.e2e.mjs` 用 `"evidence:e2e-opening-request"` 这种假 id 跑通了一步），
并补了一条整类栅栏 `tests/test_logging_api.py`（三处 `logger.*(candidate=…)` 会把
TypeError 留在失败路径上）。命令名最终定为 `reflection.candidates` / `reflection.promote`。

| 检查 | 结果 |
| --- | --- |
| O6/O8/O5 复活口的反证测试 | 见实现切片 [S3] |
| 观察者 announce 点 + 重放幂等 + failed 零产出 | 见实现切片 [S3] |
| `reflection.candidates` / `reflection.promote` IPC 用例 | 见实现切片 [S3] |
| `shell_build.py`、`life-project.e2e.mjs`、`e2e_memory.py` | 见实现切片 [S3] |
| ruff / `doc_claims.py` / 全量 pytest | 见实现切片 [S3] |
