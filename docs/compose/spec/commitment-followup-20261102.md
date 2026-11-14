# 约定跟进闭环（followed_up 审计）— 2026-11-02

调研来源：`starlit-survey-20261102.md` §4 第 3 条（shared_agreements 的
pending→confirmed→followed_up 加 due_at，把主动关心变成可核验的约定跟进）。

现状核实：Sora 的承诺已并入 `prospective_intentions`（ADR §5），due_at 提醒
闭环已存在——`due_intentions` → 生活循环 producer 产出 `intention_due` 候选 →
speaker 的 `_commitment_candidate` 在到期后 3 天宽限内问一句 → `expire_overdue`
关闭过期承诺。缺的是「她确实跟进过」的审计标记：承诺被问过之后仍然 open，
producer 与 speaker 靠候选去重和 episode 标记避免重复，但承诺行本身没有
「已跟进」的事实，跨日仍可能再被提醒。

## 范围

- `core/src/sora/store/db.py`：迁移 `0064_intention_followed_up` 给
  `prospective_intentions` 补 `followed_up_at TEXT`（可空）。
- `core/src/sora/cognition/prospective.py`：
  - `mark_followed_up(intention_id)`：仅对 open 且未跟进的行写一次
    `followed_up_at`，幂等。
  - `due_intentions` 增加 `AND followed_up_at IS NULL`：跟进过的约定不再
    产出提醒候选（一次跟进，不唠叨）。
- `core/src/sora/application/initiative_speaker.py`：`intentions` 构造参数；
  承诺候选（`memory.pending_commitment`）真的写出口之后调用
  `mark_followed_up(relates_to)`。
- `core/src/sora/app.py`：把 `intentions` 交给 speaker。
- `tests/test_commitment_followup.py`（新增）：幂等标记、已关闭不标记、
  跟进后跳过提醒、speaker 说出口才标记、装配接线固定。
- 迁移计数三处同步：`test_goal_types.py` 尾部固定、交接文档计数、ADR §5 备注。

## 语义

- followed_up 与 completed 不同：跟进是「她问了一句」，完成是「用户做了」。
  跟进后承诺仍 open（用户还没做），仍在 agenda 计划视图里，只是不再被
  主动提醒；完成或过期由既有路径关闭。
- 标记只在消息真正插入之后发生：`_write` 返回 None（被重复拦截等）不标记。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_commitment_followup.py
  ../tests/test_prospective_intent.py ../tests/test_initiative_candidates.py
  ../tests/test_goal_types.py ../tests/test_adr_tables.py ../tests/test_ddl_single_source.py`
  → 24 passed（幂等标记、已关闭不标记、跟进后跳过提醒、speaker 说出口才
  标记、装配接线固定、迁移尾部的固定、ADR 表组、建表单源）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_speaker.py
  ../tests/test_agreement_ipc.py` → 39 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/doc_claims.py` → DOC_CLAIMS_OK（迁移计数 63）。

## 诚实清单（未做项）

- confirmed（用户显式确认约定仍在）状态未引入；Sora 的承诺由用户陈述直接
  建立（evidence 支撑），没有「待确认」中间态的需求。
- 真模型 e2e 未做；验证在真实 SQLite 与真实 speaker 路径上。