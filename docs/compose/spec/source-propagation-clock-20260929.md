# 来源传播注册表与可注入时钟（2026-09-29）

对应 Claude 执行排序计划（`docs/plans/2026-09-29-overall-plan-and-slices.md`）的
**A1（SourcePropagationRegistry，缺口 G3）** 与 **B1（Clock 端口，缺口 G1 前置）**。
两者是关键路径 A1→B1→B2→B3→B4 的前两级：自主工作（B2 起）产生的派生对象必须先有
「来源关闭即失效」的必经之路，多日行为必须先有可注入的时间。

## [S1] Problem

- **A1**：forget 一条证据后，四类在同一 commit 里产生的派生行**原样存活**——
  `interests`（世界兴趣）、`culture_items`（共同文化）、`inner_thoughts`（私密思绪）
  没有来源列，行级生命线只存在于 `commit_traces` 的 evidence/change 记录里；
  `care_preferences` 连 status 列都没有。检索/prompt/导出路径因此可能继续引用
  已被遗忘的内容（P3）。且这些关闭路径散落在 lifecycle.py 的手写 SQL 里，
  「每个派生表都被声明过」无从检查。
- **B1**：多日行为（安静时段/预算/过期/错过仪式）全部依赖墙钟，
  测试要么睡觉要么机器相关；后续 B2 生命节拍与 E2 soak 跨日都需要可注入时钟。

## [S2] Design

**A1 — 静态注册表（`cognition/sources.py`）**

- `SourcePropagationRule(source_kind, action, owner, target_table, change_id_key,
  target_type, close_sql, content_column, note)`：每条关闭路径一行声明。
  三种 action：`trace_change_ids`（经 commit_traces 关闭，**本轮新增的真实覆盖**：
  world/interests、culture/culture_items、inner/inner_thoughts）、`source_column`
  与 `reference_scan`/`direct`（既有 lifecycle 关闭路径的声明：shared_projects 族、
  agreements、initiative、prospective、assertion 直闭、episode/reflection 引用扫描、
  项目子表级联）。
- trace 关闭的机制：`json_each(commit_traces.evidence_json)` 反查引用了被遗忘证据的
  变更行，从 `change_json` 取 `change_id_key` 得行 id，执行**规则自带的字面量
  close_sql**（`:ids`/`:ts` 绑定参数；运行期零标识符拼接，hook 可核），置状态、
  清空可读列、打墓碑（`world_interest`/`culture_item`/`inner_thought`）。
- **fail-closed 完备性**：`COMMIT_OWNER_INVENTORY`（9 个 owner，含侦察发现的
  `episode`）⊆ 规则 owner ∪ `STATELESS_PROPAGATION_OWNERS`（memory/emotion/
  relationship/episode，各带关闭路径理由）∪ `KNOWN_UNCOVERED_PROPAGATION`
  （care——需先迁移补列；entity——11.1 自述遗留）。运行期 forget 遇到三处都
  没有的 owner **直接抛错回滚**，绝不静默保留。
- 隐私联动：`inner_thoughts` 关闭置 `status='forgotten'` 并清空 content；
  `list_private` 补 `status='open'` 过滤，`public_export` 拒绝非 open 行——
  来源被遗忘的思绪即使曾共享也不可再导出。inner 表 allowlist 静态扫描把
  `cognition/sources.py` 加进白名单（唯一提及是清空 UPDATE，无读取）。

**B1 — Clock 端口（`ports/clock.py`）**

- `Clock` Protocol（`now() -> datetime`，tz-aware UTC）+ `SystemClock`（唯一允许
  读墙钟的地方）+ `FakeClock`（tz-aware 起点、显式 `advance`、负步长拒绝）。
- 注入点：`InitiativeStore` / `GoalLifeStore` / `ProspectiveStore` /
  `TemporalRitualStore`（含 `reconcile_missed`）与 `RunController` 构造器接受
  `clock=None`；`app.py` 装配一个 `SystemClock()` 贯穿全部 life 路径。
  各 store 的模块级 `_utc_now()` 保留为模块函数兜底（扫描 allowlist 逐条写明理由）。
  `InitiativeArbiter` 本就是纯决策（`now` 显式入参），不变。

## [S3] Scope / Out of Scope

In: 注册表 + 四 owner 的 trace 关闭 + inner reader 收紧 + 完备性测试组；
Clock 端口 + 五处注入 + FakeClock 行为验收 + 裸墙钟扫描栅栏。
Out: care_preferences 关闭（需 0032 迁移补列）、entity/observations 传播、
B2 生命节拍（scheduler）、soak `--days`（等 B1 已就位，属 E2）、
reflection 任意引用校验（`add_reflection` 已在用 `validate_refs`，核实无缺口）。

## [S4] Files

- `core/src/sora/cognition/sources.py`：注册表与完备性纯函数；
- `core/src/sora/cognition/lifecycle.py`：`_invalidate_trace_derived_rows` 接入
  `forget_assertion`（同一 revision 边界、同一事务）；
- `core/src/sora/inner/inner_life.py`：两处 reader 收紧；
- `core/src/sora/ports/clock.py`（新）：端口与两个实现；
- `core/src/sora/application/life.py`、`cognition/prospective.py`、
  `presence/temporal.py`、`runtime/runs.py`、`app.py`：注入；
- `tests/test_forget_propagation.py`（新，12 条）、`tests/test_clock_injection.py`（新，5 条）。

## [S5] Evaluation dataset and gates

无新数据集。既有门禁语义不变：`c3-shared-project-lifecycle`（SP-07 forget 传播
12/12 PASS，项目族关闭不受影响）、`eval_runtime_memory_lifecycle`、C1 组件档
（`--component C1`）全绿。SP-09 多日时间线本就以显式 `now` 驱动（等效 FakeClock），
不改写。

## [S6] Performance evidence

- trace 关闭查询：`commit_traces × json_each` 一次扫描 + 每规则一条参数化 UPDATE；
  forget 是低频用户动作，非热路径；未新增索引（commit_traces 无 owner 索引，
  扫描量随回合数线性——如需规模优化属 retention 范畴，记入 A2 的量程）。
- `explain_hotpaths.py` → `HOTPATH_PLAN_OK`，检索热路径计划不变、零新增全表扫描。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_forget_propagation.py` | **12 passed**（counter-probe：删任一注册行必报其 kind；未知 owner 必报；真实 SQLite 上 forget 后三 owner 行关闭+清空+墓碑+导出封死+可重学；无规则 owner 令 forget 抛错回滚） |
| `uv run pytest -c pytest.ini ../tests/test_clock_injection.py` | **5 passed**（扫描栅栏按文件计数对账、FakeClock 负步长拒绝、8 小时跳变驱动候选时间戳、quiet hours 读注入时刻） |
| 定向回归 `test_inner_privacy / test_memory_retraction / test_memory_runtime / test_cognition / test_memory_encoding / test_episode_shared_history / test_shared_project_lifecycle` | **272 passed**（fail-closed 钩子曾当场抓出 inventory 漏了 `episode`——补声明后转绿，即验收①的实证） |
| `eval_all.py --only c3-shared-project-lifecycle` / `--component C1` | `EVAL_ALL_OK`（12/12；C1 档全绿） |
| `ruff check src ../tests scripts ../scripts` | All checks passed |
| `explain_hotpaths.py` | `HOTPATH_PLAN_OK` |
| A1 后全量 `uv run pytest -q` | **1492 passed / 9 skipped / 3 xfailed / 0 failed** |
| B1 后全量 `uv run pytest -q` | **1497 passed / 9 skipped / 3 xfailed / 0 failed**（+5 条 Clock 验收） |

变异/反证记录：`test_deleting_any_registry_row_surfaces_its_kind` 首版逻辑写反
（continue 条件颠倒）当场红；`test_every_commit_owner_is_accounted_for` 与
lifecycle 的 fail-closed 在真实回合轨迹上抓到 `episode` owner——这正是
「未知 owner 不得静默保留」按设计工作的证据，补声明后转绿。

## [S8] Limitations / not accepted

- care/entity 两 owner 在 `KNOWN_UNCOVERED_PROPAGATION` 显式挂账：**不声称全域
  删除完成**（路线图 11.1 原话）。
- trace 关闭只覆盖「行 id 在 change_json 里」的形态；若未来 owner 的 change
  不返回行 id，需扩展规则形态再接入。
- Clock 注入未覆盖 `GoalLifeStore` 之外的 goal 步骤模块函数（仍走显式 `now`
  参数惯例）；B2 生命节拍落地时按需扩。
- 本片不关闭 11.1/11.4/11.9 的任何验收，也不声称 B2 可开工之外的自主能力。
