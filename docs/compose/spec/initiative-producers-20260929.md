# 主动候选生产者：到期约定与停滞下一步（2026-09-29）

对应 Claude 执行排序计划的 **B3**（缺口 G1/G2）。跑在 B2 心跳的 tick 上，
产出交给既有 `InitiativeArbiter` 六门仲裁；依赖 A1（来源传播）与 B1（Clock）。

## [S1] Problem

G2：表达出来的约定只在用户再次开口（cue 匹配）时才被想起——
「表达出来的承诺必须能由调度实际兑现」不成立。项目下一步停滞同样无人提醒。
「她有自己的事在做」（P2）缺的就是这些有真实来源的候选。

## [S2] Design

`application/life_loop.py` 新增 `run_life_producers(now, initiatives, intentions,
activity, due_grace, next_step_idle)`，由 `app.py` 的心跳回调调用（仅
`autonomy_enabled()` 时存在）。两类生产者，全部纯本地读 + `InitiativeStore.propose`，
**签名里没有模型端口**——零 Provider 是结构性质而非约定：

1. **到期约定**（`intention_due`）：`ProspectiveStore.due_intentions(now, grace)`
   选 `status='open' AND due_at <= now AND due_at >= now-grace` 的约定。
   不走 cue 路径的 `propose()`——那条路会把过期约定置 expired（用户迟到提起时
   「错过就是错过」是诚实语义）；生产者的职责恰恰是**在到期时开口**。
   宽限窗（默认 1 天）防止周旧约定骚扰，出窗即该被 cue 路径判 expired。
   `source_evidence_id` 取约定自身的来源列；无来源列的约定
   `skipped_no_source`（没有 lineage 就不进自主路径，用户自己管）。
2. **停滞下一步**（`project_next_step_stalled`）：`ActivityStore.stalled_next_steps`
   选 active 项目里 `updated_at` 早于闲置阈值（默认 3 天）的
   proposed/ready/waiting 下一步，且**必须有自身 source_evidence_id**。
   候选携带 project_id/next_step_id/text。

**去重面**：`InitiativeStore.candidate_payloads(kind)` 返回该 kind 所有非
cancelled 候选的 payload——proposed/surfaced/accepted/rejected 都算「提过了」，
同一来源不会每个 tick 骚扰一次；只有 A1 遗忘传播产生的 cancelled 例外
（来源已消失，重新提议才是对的）。

**遗忘联动**：候选带来源 → forget 证据时 A1 取消候选（`state='cancelled'`）且
`forget_assertion` 的既有路径把约定置 `forgotten`——生产者从此看不见它。
SP-13 把这条链固定进统一评测。

**ritual 生产者（设计评审 ③）有意缺席**：`rituals`/`ritual_occurrences` 没有
来源列，无 lineage 的候选落在 A1 边界之外。两条出路（迁移补列，或声明 ritual
为 stateless 并允许无来源候选）都是设计决策，不藏在代码里。

## [S3] Scope / Out of Scope

In: 两类生产者、去重面、app 心跳接线、eval v5（SP-13）、单元验收。
Out: ritual 候选（上述设计决策）、B4 自主一步、候选「发出后」的反馈闭环扩展
（11.5 已有 initiative.decide）、桌面推送（B5）。

## [S4] Files

- `core/src/sora/application/life_loop.py`：`run_life_producers` + 两个 kind 常量
  + `ProducerReport`（content-free 计数）；
- `core/src/sora/cognition/prospective.py`：`due_intentions(now, grace)`；
- `core/src/sora/application/activity.py`：`stalled_next_steps(now, idle_for)`；
- `core/src/sora/application/life.py`：`InitiativeStore.candidate_payloads(kind)`；
- `core/src/sora/app.py`：心跳回调接生产者；
- `evals/shared_project_lifecycle_v1.json` v4→v5（SP-13）、
  `shared_project_eval.py`、eval 脚本、`evaluation.py` 注册表同步；
- `tests/test_initiative_producers.py`（新，7 条）。

## [S5] Evaluation dataset and gates

`sora-shared-project-lifecycle-v1` v5 新增 **SP-13 due_intention_producer**：
带来源入候选 → 重跑去重 → forget 来源后候选 cancelled 且约定 forgotten。
注册表 `expected_cases=13`、`dataset_version=5` 同步；其余 12 场景语义不变。

## [S6] Performance evidence

生产者每 tick 两次去重读（kind 过滤的小结果集）+ 两次有界来源查询
（stalled 查询 LIMIT 50）；候选产生走既有 `propose`（0013/0028 语义未动）。
无热路径改动；心跳仅在 autonomy 显式开启时运行。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_initiative_producers.py` | **7 passed**：到期约定→带来源候选；未到期/超宽限/无期限全部安静；重跑去重（skipped_existing）；无来源约定 skipped_no_source；停滞下一步→带来源候选；新鲜/无来源下一步安静；forget 后候选撤销 + 约定 forgotten |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **13/13 PASS**（SP-13 首跑即绿——A1 联动无需调试即成立） |
| `eval_all.py --only c3-shared-project-lifecycle` | `EVAL_ALL_OK`（13/13） |
| `ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q` | **1513 passed / 9 skipped / 3 xfailed / 0 failed**（首跑 1 failed 为版本固定未跟上 v5，按 v5/13 更新后全绿） |

测试数据教训（记入自评）：首版把 `due_at=NOW+30min` 当「已到期」跑——生产者
不产是对的（到期时刻未到），错的是测试；四条用例的 due_at 改为过去 30 分钟
（仍在宽限窗内）后转绿。

## [S8] Limitations / not accepted

- **不宣称「候选会自动发出」**：发出与否仍由六门仲裁与用户可见的
  initiative.decide 反馈闭环决定；本片只是让「有东西可发」第一次为真。
- ritual 候选缺席是**设计决策记录**，不是遗漏（见 [S2]）。
- 宽限窗/闲置阈值（1 天 / 3 天）为初始默认，未做产品级校准；改动是常量，不是结构。
- 心跳本身仅在 `SORA_AUTONOMY_ENABLED` 显式开启时运行；未开启时生产者代码路径
  完全不存在于进程（无 tick 即无查询）。
- 真模型/干净机/签名等外部验收照旧未做。
