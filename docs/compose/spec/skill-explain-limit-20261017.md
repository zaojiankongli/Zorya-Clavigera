# 她说不出「为什么不会」：`skill.explain`（§12 `explain_skill_limit`）

日期：2026-10-17（本目标第 12 回合）
本片性质：把 §12 里第一个**只读解释** API 做进运行时

## 1. 为什么是这一个

`docs/spec/capability-skill-growth-v1.md` §12 列了 13 个 API，实现里只有 4 个存在：

```text
EXISTS  record_activity_outcome / claim_can_do / revalidate_schema / upsert_skill_capability
MISSING execute_skill / run_skill_trial / create_skill_draft / validate_skill
        expand_execution_plan / explain_skill_limit / verify_skill_outcome
        validate_information_flow / get_competence
```

**9 个不存在**。这个数字我报了 11 个回合却没动手，因为它看起来「很大」。
但 §12 里有一个 API 是**纯读**的：它不新增权限、不执行任何东西、
不碰 §9 的 `execution_plan_hash` 权限模型——`explain_skill_limit`。

而且它正对着 §13 的**第一条**失败模式：

> 模型知道 API 就宣称有能力。

在第 8 回合之前，账本只有 `can_claim: false` 这一个布尔值。
**一个布尔值说不出四件不同的事**：

| 真实情况 | 补救办法 |
|---|---|
| 这个技能没登记过 | 先登记 |
| 登记了但用户没启用 | 请用户启用 |
| 启用了但一次都没试过 | 去练 |
| 试过了，把握太低 | **换个做法**，不是再练 |
| 连续失败被停用 | 请用户重新启用，然后再证明 |

把这四种压成一个 `false`，**诚实的「我学会了步骤，但没有任何东西证明我做得到」
和错误的「我不会做这件事」读起来一模一样**。这正是 §13 想防的东西。

## 2. 做法：不要把判据抄第二遍

`explain_skill_limit` **不重新计算** `can_claim`，而是**问**原来的门：

```python
can_claim = await self.claim_can_do(capability_id)   # 门自己给的答案
```

理由写进 docstring 了：**一个自己算答案的解释，有自由和它解释的那道门不一致**——
那比没有解释更坏。测试 `test_the_explanation_never_contradicts_the_gate_it_explains`
在五种状态上逐步对照这两个值。

第二个设计点是 `measured`：

```python
"measured": confidence is not None,     # 不是 confidence > 0
```

**测出来的 0.05 也是测过的。** 这正是「去练」和「这个做法不行」的分界——
把它写成 `> 0` 就又把两种情况合并了。

## 3. 形状固定，未知不是错误

`{}` 空 payload、`../escape` 这类非法 id 是**输入错误**（`error`）；
而**没登记过的技能是答案，不是错误**：

```python
{"known": False, "reason": "unknown_skill", "can_claim": False, ...}
```

六个分支返回**同一组 10 个 key**，调用方不用按 key 分支。
（测试 `test_an_unknown_skill_is_answered_not_rejected` 用
`set(out) == set(...)` 固定住这一点。）

## 4. 进 IPC

AGENTS.md：**新能力必须进 IPC/运行时，不能只存在于测试。**

- `protocol/messages.py`：`CommandType.SKILL_EXPLAIN = "skill.explain"`、
  `EventType.SKILL_LIMIT = "skill.limit"`；
- `ipc/handlers/inner.py`：`skill_explain`，并在 `HANDLERS` 表里注册
  （不是 `handle_command` 里写 if，`test_ipc_dispatch.py` 会拦）；
- `scripts/generate_protocol.py` 重新生成 `packages/protocol/src/envelope.ts`。

**是门禁先拦住了我**：第一次跑 `test_protocol_surface.py::test_every_emitted_event_is_declared`
直接红：

```text
AssertionError: emitted but undeclared events: ['skill.limit']
```

我发了一个没声明的事件类型。补上 `EventType.SKILL_LIMIT` 并在 handler 里
改用常量（而不是裸字符串）之后转绿。**这条门是对的，它在我交付前抓到了我。**

## Verification

**单元（`tests/test_skill_explain.py`，5 passed）**：

| 用例 | 固定住什么 |
|---|---|
| `test_an_unknown_skill_is_answered_not_rejected` | 未知是答案；六个分支 key 集合相同 |
| `test_each_blocking_state_reports_itself` | 四种「不能」是**四个**不同 reason；`measured` 非 `>0` |
| `test_the_explanation_never_contradicts_the_gate_it_explains` | 五态下 `can_claim == claim_can_do` |
| `test_body_change_withdrawal_is_explained_as_measured_false` | 步骤变了以后旧分被撤销 → `confidence is None`，不引用旧分 |
| `test_skill_explain_is_reachable_over_the_wire` | 真 WS 一往返：`skill.limit` 事件、非法 id → `error`、空 payload → `error` |

**实跑五态**（第 1 回合的账本桥、第 8 回合的撤销都在同一条路上）：

```text
1. unknown                 reason=unknown_skill            can_claim=False measured=False conf=None
2. learned, not enabled    reason=not_enabled              can_claim=False measured=False conf=None
3. enabled, never tried    reason=never_measured           can_claim=False measured=False conf=None
4. one success (0.65)      reason=ok                       can_claim=True  measured=True  conf=0.65
5. after fail streak       reason=suspended_after_failures can_claim=False measured=True  conf=0.05
```

**可证伪性（负对照，实跑）**：在 `explain_skill_limit` 开头插入一个
「永远返回 can_claim=True / reason=ok」的假答案 →
**5 failed**（全部转红）。还原后 5 passed，
`grep` 确认注入的 return 为 0 处、`record = await self.capability_for_skill`
回到原地。**这条测试不可能靠「永远说不会」蒙过**，因为第 4 态要求它是 `True`。

**门禁**：

- `tests/test_skill_explain.py` 5 passed；
- `-k "protocol or ipc or skill or architecture or adr or ddl or core_context or temp_root"`
  → **281 passed / 0 failed**；
- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`；
- `packages/protocol/src/envelope.ts` diff **恰好 2 行**（`skill.explain`、`skill.limit`），
  fixtures 无改动；
- **全量 `uv run pytest -q` → `2848 passed / 9 skipped / 3 xfailed / 0 failed`，
  exit 0（655.94s）**，`FAILED`/`ERROR` 行为零。第 11 回合是 2843，
  **+5 正好是本片新增的 5 条**（确认它们确实在全量里跑到了）。
  同一棵树第 11 回合第 2 次全量出现过一次与本片无关的偶发红
  （`test_wire_care_backup`），**本回合没有复现**。
- `scripts/doc_claims.py` → `DOC_CLAIMS_OK`。

## 仍然存在的问题（写明）

- §12 的 13 个 API 里**仍有 8 个不存在**：`execute_skill`、`run_skill_trial`、
  `create_skill_draft`、`validate_skill`、`expand_execution_plan`、
  `verify_skill_outcome`、`validate_information_flow`、`get_competence`。
  本片**只做了 `explain_skill_limit` 一个**。
- `get_competence` 与本片最接近（同是只读），但它是**带 environment 参数**的
  跨环境比较，语义还没定，**没有顺手做**。
- **壳还没有消费 `skill.explain`。** 面板只显示「还没试过 / 还在练习」这类标签，
  没有「为什么」。这是下一片的自然入口（`SkillsPanel.vue`）。
- §10 的四个漂移触发点仍未接线（Provider 模型变、文件格式变、权限撤销、
  验证方法失效）。
- `record_activity_outcome` 仍无生产调用者（`activity_kind` 与 `skill_id`
  是正交闭集，映射需要产品决定，本片**没有杜撰**）。
- `perf_all.py` 的 `shell` 门禁本片**没跑**（只改了 core 与 protocol，未改 `shell/`）。
- 选项 B（真实工具）、C（§9 权限模型）仍未开始。
- **全量 pytest 仍没有配超时**（第 11 回合撞到一次真挂起）。
- **仍未提交。**
