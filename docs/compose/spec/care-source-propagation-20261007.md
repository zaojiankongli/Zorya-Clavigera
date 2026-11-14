# care 来源传播：被遗忘的证据关掉关怀偏好（2026-10-07）

- 状态：已实现（[S5] 已回填，2026-10-09）
- 服务目标：G3/P3（用户要求遗忘的东西不再从任何投影里回来）
- 路线图归属：§11.1 自述遗留的收口；A1 注册表的最后一块拼图之一
- 前置：11.2 认知提交（care 已是 commit owner）、`trace_change_ids` 机制
  （world/culture/inner 同构先例）
- 不做：`entity` 的传播（实体派生有自己的来源形状，另行设计）；
  提交器未接线的回退路径补账（world 回退写法同款，见 [S4]）；
  care_resources 的传播（资源是本机参考数据，不来自对话证据）

## [S1] Problem

「我对 X 比较敏感」会经认知提交写成 `care_preferences` 行，进入模型上下文
（`list_preferences(for_model=True)`）。但该表**没有 status 列**、`source` 列存的是
类别（'user'）而不是证据引用——于是用户遗忘那条来源后，敏感偏好**依然活着**并
继续进 prompt。`KNOWN_UNCOVERED_PROPAGATION` 把 care 登记为「未覆盖、本轮范围外」，
这是注册表上最后一个会**实际影响 prompt** 的未接面（entity 的派生形状另议）。

## [S2] Design

### 走 world/culture/inner 同一条 trace 闭包机制，不发明第二条路

care 的写入已经在认知提交事务里（`apply_care` → `add_preference_on`），其返回值
`{"pref_id": ...}` 与周期证据**已经**落进 `commit_traces`（committer 对每个
OwnerChange 记录 apply 合并结果与 validate 后的证据引用）。缺的只有三件：

1. **迁移 0037**：`_ensure_column(conn, "care_preferences", "status",
   "TEXT NOT NULL DEFAULT 'active'")`——与 0035 给 reflections 补 provisional 同款；
   现存行落默认 `active`，迁移可重放（`CREATE TABLE IF NOT EXISTS` 全量脚本之外的
   列补齐沿用既有 `_ensure_column` 语义）。
2. **规则**（sources.py，镜像 inner 的形状）：
   `owner="care"`, `action="trace_change_ids"`, `target_table="care_preferences"`,
   `change_id_key="pref_id"`, `target_type="care_preference"`,
   `close_sql="UPDATE care_preferences SET status = 'forgotten', preference = '', topic = '' WHERE pref_id IN :ids"`,
   `content_column="preference"`。敏感词与偏好文本一并清空（原始用户回合在
   append-only 台账里仍可管理，但投影不留副本）；遗忘同时写
   `memory_tombstones(target_type='care_preference')`。
3. **读面 fail-closed**：`list_preferences` 加 `AND status = 'active'`——闭掉的行
   不进模型也不进任何列表；`KNOWN_UNCOVERED_PROPAGATION` 摘除 `care` 条目
   （摘除后若规则缺失，lifecycle 的 fail-closed raise 会当场炸出来——
   这就是 test_forget_propagation 反证机制的另一半）。

### 不随本片改的两处，如实记

- **回退路径**（committer 未接线时 runs.py 的 `self._care.add_preference`）与
  **迁移前存量行**：都没有 trace 账可查，遗忘关不掉——与 world/inner 的回退写法
  一致（生产装配永远供给 committer，回退只为测试存在），[S4] 记账。
- `add_preference_on` 本身不改签名：来源引用走 trace，不落行内列
  （行内无来源列正是本机制的前提，world/culture/inner 同）。

## [S3] Verification（计划）

| 检查 | 覆盖 |
| --- | --- |
| `tests/test_care_source_propagation.py`（新增）：认知提交写入敏感偏好 → forget 证据 → 行 status='forgotten' 且文本已清空、不在 list_preferences（两种口径）、tombstone 落账；trace 不存在时（回退写入）偏好照旧存活（负对照，固定边界而非美化） | 行为 |
| `tests/test_forget_propagation.py` 既有的反证/清点用例自动变严（care 从未覆盖清单摘除后，规则必须存在） | 注册表 |
| 迁移：MIGRATION_IDS + `_apply_0037` 登记与顺序 | schema |
| `eval_all.py` / `ruff` / 全量 pytest / `doc_claims.py` | 常规门 |

## [S4] Limitations / not accepted

1. 回退路径与迁移前存量行关不掉（无账可查）。生产装配恒有 committer；
   若日后要求覆盖存量，需要一次按 created_at 的人工审计，不属自动化传播。
2. `entity` 传播仍列 KNOWN_UNCOVERED：实体派生的来源是多对多观察，闭包语义
   需要独立设计（关一行实体可能牵连大量断言），不在本片顺手做。
3. care_preferences 关闭后不复活：偏好没有"重新学习"路径（断言有——新证据可
   重建同谓语事实；偏好是投影，重建走同一句「我对 X 敏感」即可）。

## [S5] Verification（实际执行结果）

2026-10-09 实测（机器：本开发机；数字为当轮命令输出）：

- `test_care_source_propagation.py` 3 条 + `test_forget_propagation.py` 12 条：
  **15 passed**。初跑带一条 PytestWarning（模块级 `pytestmark = asyncio` 套在
  同步注册表测试上）——改为逐测试装饰器（与本仓其他测试文件同款）后消掉，
  单文件复跑 3 passed 无警告。
- 迁移计数固定派生自 `MIGRATION_IDS`：`test_schema_upgrade.py` 的
  `recorded == set(MIGRATION_IDS)` 自动覆盖 0037，无需手改。handoff 的
  迁移计数段初跑 doc_claims 报红（文档仍写 35 个，计划已是 36）——按数字纪律
  （数字取自脚本本轮输出，不取自「旧总数+新增个数」）订正为 36 后 DOC_CLAIMS_OK。
- ruff 全范围（`src ../tests scripts ../scripts`，0.16.8）：All checks passed。
- 全量 pytest：**1767 passed, 9 skipped, 3 xfailed**。
- `eval_all.py`：EVAL_ALL_OK（17 套件 13 过 4 provider-skip；790 cases passed）。
- `doc_claims.py`：DOC_CLAIMS_OK（36 migrations / 32 indexes / 38 scripts / 42 tests）。
- 读面审计（超出原计划的核查）：`core/src` 内 `care_preferences` 的唯一 SELECT 在
  `list_preferences`（已带 `status='active'`），写面只在 `add_preference_on` 与
  规则的 `close_sql`——无绕过 status 过滤的读路径；备份为物理转储，不在投影
  语义内。
