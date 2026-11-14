# S-A 设计：步骤 checkpoint——被抢占/超时/拒绝提交的部分结果不再蒸发（2026-10-09）

- 状态：已实现（[S5] 已回填，2026-10-10；commit `93e0f47`）
- 服务目标：B4 收尾——「她有预算自主一步」的中断结果对用户诚实可见、可追溯
- 路线图归属：§11.5 B4 剩余（「被抢占/超时结果无 checkpoint」，2026-10-04 增量原文）
- 前置：迁移 0032–0034（step/attempt/budget 三表、单在途 partial unique index、
  自治账本）；`_announce = publish + observe` 单一终态出口；F-4 步边界校验
  （`_require_live_sources`）；预算 unknown 不退款语义
- 不做：从 checkpoint 自动续跑模型调用；把 checkpoint 升格为 artifact/事实；
  壳 UI 改版（呈现文案属 D2，payload 向后兼容故壳可不动）；真模型预算路径（F1）；
  遗忘时的**物理**擦除（见 [S2] 读面 fail-closed 与 [S4]，物理闭包刻意延后，
  理由：需动 lifecycle.py 遗忘事务，与本波 S-B 的 sources.py 写集相邻，按仓规串行）

## [S1] Problem

一次步骤尝试的草稿在四条路径上被生成过、然后被丢弃，库里不留任何痕迹：

1. **提交被拒（草稿完整存在）**：`_run_attempt` 在无事务段跑完 executor 得到
   `draft`（`activity_execution.py:1152`），进入 `_commit_success` 后任何一个
   再验证失败都会 `_fail_in_conn` 并把草稿整个丢掉——取消先于提交
   （`:1338-1341`）、runtime 实例变更（`:1353-1356`）、同意变更
   （`:1360-1366`）、**前台抢占**（`:1371-1379`，注释明说「工作可能已经付过钱，
   但它不能成为她生活里的事实」）、授权/基线失败（`:1381-1384`）、项目非活跃
   （`:1395-1398`）、来源已被遗忘（`:1405-1408`）。`_fail_in_conn` 的契约就是
   「No artifact, no revision, no experience」（`:1527`），连 prose message 都
   刻意不写入数据库（`:1561`）。
2. **墙钟 deadline（部分输出存在但被丢）**：`ModelStepExecutor.run` 在流式循环里
   累积 `parts`（`activity_model_step.py:124,154-155`），`asyncio.timeout` 触发时
   抛 `ModelProviderError("timeout")` **不带已收到的部分文本**（`:159-165`）；
   步骤侧翻译成 `deadline_exceeded`（`activity_execution.py:1171-1172`）。
   已付费的部分生成物在抛错瞬间蒸发。
3. **抢占于派发前**（`:1118-1127`）：草稿从未存在——**无 checkpoint 是正确行为**，
   不是缺口（负对照固定）。
4. **进程死亡**（`recover_interrupted`，`:1820-1830`）：内存里什么都没有，
   「deliberately does not resume anything」——同样无 checkpoint 可写（负对照）。

后果：用户看到「被打断」却看不到「打断前她已经写出了什么」；retry 是诚实重跑
（`:1694-1695` 输入冻结），但重跑与旧的部分结果之间没有任何可见联系；
一次已计费的生成对用户的可见产出为零。

## [S2] Design

### 语义定位

checkpoint 是**尝试级的派生数据**：记录「这次尝试曾经生成过什么」，
不是 artifact、不是项目版本、不是事实、不产生经历（observe 只对 succeeded，
`step_outcome.py` 契约不变）。它回答的是诚实呈现问题，不是续跑问题。

### 数据模型（迁移 0039，`_ensure_column` 目标表补列先例：0037/0038）

`activity_attempts` 补四列（一个尝试至多一次被拒提交/一次抛错，行级即够，
不建新表）：

```sql
checkpoint_kind     TEXT     -- 封闭集合：'rejected_draft' | 'partial_output'；NULL=无
checkpoint_content  TEXT     -- 截断后的文本；NULL=无或被读面遮蔽时仍有值（遮蔽在读面做）
checkpoint_truncated INTEGER NOT NULL DEFAULT 0  -- 1=超过上限被截断
checkpoint_at       TEXT     -- 写入时刻（_now_iso）
```

- 上限常量 `STEP_CHECKPOINT_MAX_CHARS = 8000`（模块级声明；一个 attempt 一行，
  有界；不进 db_growth 热路径——只在失败路径写）。
- `MIGRATION_IDS` 追加 `0039_step_checkpoint`；`_apply_0039` 用 `_ensure_column`，
  可重入；schema 测试经 `recorded == set(MIGRATION_IDS)` 自动覆盖。

### 写入面（唯一入口：终态事务内）

- `_fail_in_conn` 增加可选参 `checkpoint: StepCheckpoint | None = None`
  （frozen dataclass：kind/content/truncated/at），与 `_transition` 在**同一事务**
  落列——终态与 checkpoint 原子出现，不存在「终态了但 checkpoint 迟写入」窗口。
  默认 None：全部既有调用点语义逐字不变（fail-closed：拿不到内容就没有 checkpoint）。
- `_commit_success` 的各拒绝分支传 `rejected_draft`（draft 在作用域内，`:1289-1408`）。
  注意 `:1332` 的 `step vanished` 是 raise 不是 _fail，无事务可挂，维持无 checkpoint。
- `_run_attempt` 的 executor 抛错路径（`:1155-1177`）：读取
  `getattr(exc, "partial_output", None)`——**端口契约**：executor 可以在抛出的
  错误上附 `partial_output: str`；没有就不写（fail-closed）。
  `ModelStepExecutor` 的 TimeoutError 分支改为把 `"".join(parts)` 附在
  `ModelProviderError` 上（`activity_model_step.py:159-165`），
  `deadline_exceeded` 自此有 `partial_output` checkpoint；其他 provider 错误
  （`:116` 的 refusal 抛错）parts 为空，不附。
- 截断在写入前做：`content[:STEP_CHECKPOINT_MAX_CHARS]` + `truncated=1`。

### 读面（fail-closed）

- `StepSnapshot` 增加可选字段 `checkpoint: dict | None`
  （`{"kind","content","truncated","at"}` 或 `{"kind","redacted":"source_invalidated"}`），
  `to_dict` 追加键——**向后兼容**：壳对多余键无感（`useCompanion` 按已知字段消费），
  协议经 `scripts/generate_protocol.py` 重生成，protocol_drift 门过。
- `_get_on`（`:1587-1628`）SELECT 补四列；**遮蔽规则**：该步骤声明的
  `input_refs` 任一已不存活（`_check_refs`/墓碑机制，`:871`）时返回
  `redacted` 形态、不带 content——她可见的输出不能站在用户已删除的来源上
  （F-4 同一原则延伸到读面）。遮蔽判定复用既有校验函数，不新造第二套。
- `get`/`list_recent`/`project.step.state` 广播都经 StepSnapshot，自动携带。
- checkpoint **永不进 prompt**：它不是 ContextItem 来源；`step_outcome` 只对
  succeeded 建候选（已有契约），checkpoint 不触发 observe。结构性保证写进测试
  （T9）。

### 不变量（逐条对齐既有设计）

- INV-05 不动：succeeded 仍必须与真实 artifact 同事务；checkpoint 只挂在
  interrupted/cancelled/failed 终态上。
- 终态集合与 `PHASE_FOR_REASON`（`:98-104`）不动：checkpoint 是附着数据不是状态，
  不引入新 phase（避免「terminal 复活」类 bug 面）。
- 预算不动：unknown 不退款（`:1160-1161,1195-1196`）；checkpoint 写入在终态
  事务内、不加预算操作；retry 新尝试新预留，无双扣路径。
- cancel 不复活（`:1736-1737`）：cancelled 步骤的 checkpoint 照记照读
  （用户叫停≠删除已生成物的记录；与「cancel 不是 deletion」`:1633-1636` 同理）。
- retry 不自动消费 checkpoint：输入冻结（`:1694-1695`），重跑就是重跑；
  旧 checkpoint 留在旧 attempt 行上（`get` 只显示最新尝试——历史尝试的
  checkpoint 无读面，如实记入 [S4]）。
- 锁库/关自治：写入走同一 DB，vault sealed 时连接拿不到密钥自然 fail-closed
  （`db.py` key resolver 契约），无需新逻辑。

### 明确不做

自动续跑（把 checkpoint 喂回 executor 会破坏「输入冻结」与授权代际语义）；
artifact 化；历史尝试 checkpoint 列表 IPC（无调用方，不造）；
遗忘的物理擦除（读面遮蔽已断唯一读路；物理闭包留待独立片，届时评估是否
挂进 forget 事务的 source_column 家族）。

## [S3] Verification（计划）

新增 `tests/test_activity_step_checkpoint.py`（真实 SQLite，模式对齐
`tests/test_activity_step*.py` 既有夹具）：

| # | 用例 | 固定什么 |
|---|---|---|
| T1 | 提交时抢占（stamp 世代推进）且 draft 完整 → 终态 interrupted + reason foreground_preempted + checkpoint(kind=rejected_draft, content==draft) | 主路径 |
| T2 | 同意变更拒绝 → checkpoint 存在，reason consent_required | 拒绝族覆盖 |
| T3 | 运行中遗忘 input_refs 证据 → checkpoint 写入数据库但 `get` 返回 redacted（无 content） | 读面 fail-closed |
| T4 | 派发前抢占 → 无 checkpoint | 负对照（缺口≠处处有） |
| T5 | executor 抛错：无 partial_output 属性 → 无 checkpoint；带属性（假 executor）→ kind=partial_output | 端口契约 fail-closed |
| T6 | ModelStepExecutor 流式中途 timeout（假 model 慢流）→ 抛错带 partial_output，内容为已收到前缀 | 真 executor 接线 |
| T7 | 抢占后 retry → 新 attempt 诚实重跑（executor 再次被调、输入相同）、旧 checkpoint 不喂入、预算旧 unknown 新 reserved 不双扣 | 预算/冻结语义 |
| T8 | 超长 draft → content 截到上限 + truncated=1 | 有界性 |
| T9 | 带 checkpoint 的失败不产生 reflection 候选、不进任何 ContextItem | observe 边界 |
| T10 | cancel 先于 executor 返回 → attempt cancelled；提交时取消（draft 在手）→ checkpoint 照记 | cancel 语义 |
| T11 | 迁移可重入 + `MIGRATION_IDS` 含 0039 | schema |

变异反打（实现时逐个红→复原）：M1 摘掉读面遮蔽 → T3 红；M2 retry 自动把
checkpoint 当成功提交 → T7 红；M3 摘掉截断 → T8 红；M4 给派发前失败也写
checkpoint → T4 红；M5 timeout 分支不附 partial → T6 红。

门：新增测试 + `tests/test_activity_step*.py` 全家 + `test_schema_upgrade`；
`scripts/generate_protocol.py` + protocol_drift；ruff 全范围；全量 pytest；
`eval_all.py`（预期零影响，跑以证）；`stmt_attribution.py` 一次读数证明
成功回合 SQL 不变（checkpoint 只在失败路径写）；`doc_claims.py`；
壳零改动 → shell build 免跑（理由记录），`perf_all.py --quick` 合入波次统一跑。
50k 规模：不适用（非保留/清理路径；checkpoint 每 attempt 至多一行且有界，论证记录）。

## [S4] Limitations / not accepted

1. 存量终态 attempt（0039 前）无 checkpoint，不回填。
2. `get` 只投影最新尝试：retry 之后旧 checkpoint 无 IPC 读面（数据在库里，
   呈现历史属产品决定，未做）。
3. 遗忘只遮蔽读面，字节仍在磁盘——与「原始聊天与证据保留用于管理」
   （§11.1 当前限制）同口径；物理闭包是后续独立片。
4. `partial_output` 是可选端口属性：第三方 executor 不实现就没有 deadline
   checkpoint（fail-closed，不假装）。
5. checkpoint 不是续跑点：不承诺「从断点继续」，只承诺「断点前的东西看得见」。
6. 本片不验收 D4 原生呈现与 F1 真模型路径；e2e（life-project）不改步骤语义，
   预期零改动，若广播 payload 断言受影响则同片修。

## [S5] Verification（实际执行结果）

2026-10-10 实测（机器：本开发机；数字为当轮命令输出）。实现 commit `93e0f47`。

- **迁移**：`0039_step_checkpoint` 经 `_ensure_column` 给 `activity_attempts` 加
  `checkpoint_kind/checkpoint_content/checkpoint_truncated/checkpoint_at` 四列；
  `MIGRATION_IDS` 现含 38 项（handoff 迁移计数段 37→38 在 S-A 落地时**漏改**，
  集成轮被 `doc_claims.py` 抓到——「document quotes 37 but the plan has 38」——
  已按该文档的数字纪律补上，commit `3257a50`。这正是 doc_claims 门要抓的漂移）。
- **契约偏差（记录）**：设计原想让 timeout 异常直接携带 `partial_output`；
  `ports/model.py:98` 的 `ModelProviderError` 契约禁止端口异常携带内容，
  改用应用层子类 `ModelStepTimeout(ModelProviderError)`（`activity_model_step.py`，
  `__init__(*, partial_output: str = "")`，`super().__init__("timeout")`）。
  `_run_attempt` 用 `getattr(exc, "partial_output", None)` 通用读取：任何异常
  类型都可以携带半截输出，端口面零改动（T5 的假 executor 就是按这个语义固定的）。
- **测试**：`tests/test_activity_step_checkpoint.py` 13 条全绿，覆盖 T1–T11 与
  「成功路径无 checkpoint」负对照；`test_activity_step_runtime.py` 的快照固定
  键集合加入 `"checkpoint"`。读面遮蔽按 T3 固定：声明来源失效后 `get` 返回
  `{"kind", "redacted": "source_invalidated"}`，无 content。
- **集成期修正**：预算 entries 是 per-attempt 三条（request_count/input/output
  各一行，`accounting_state=UNKNOWN`），T7 初稿断言「一条 UNKNOWN」失败——
  改为按 `attempt_id` 查询断言旧 attempt 全部 entries 为 `{UNKNOWN}`、
  新 attempt 不双扣。断言形状错误，产品语义无缺陷。
- **变异反打**：M1–M5 逐个红→复原，全部 CAUGHT；`git grep MUTATION` 无残留。
- **e2e**：[S4].6 的预期成立——广播 payload 断言零改动。
- **门（集成轮复测）**：全量 pytest **1809 passed / 9 skipped / 3 xfailed**
  （终测；前一轮 1808+1 failed 是 handoff 迁移计数修复后恢复的
  tool_reliability[doc_claims]，非产品缺陷）；
  `eval_all.py` EVAL_ALL_OK（13 组件 791 cases 0 failed，4 provider-skip）；
  ruff 0.16.8 全范围绿；`doc_claims.py` DOC_CLAIMS_OK；`explain_hotpaths.py`
  HOTPATH_PLAN_OK；`perf_all.py --quick` PERF_ALL_OK（8 步，shell 类按 --quick
  跳过；本片壳零改动 → shell build 免跑，理由如 [S3]）。
- **SQL 读数**：checkpoint 只写失败路径，成功回合语句数不变；S-A 后实测基线
  **819 total / 81.9 per-turn**（`dist/stmt-attribution-sa.json`），成为 S-B
  重锚定的「以实测为准」基线（见 validate-refs-merge [S5]）。
