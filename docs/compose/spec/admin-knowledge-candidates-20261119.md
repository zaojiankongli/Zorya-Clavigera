# 管理端知识候选审核（2026-11-19）

## 1. 目标

知识候选在静默学习时写进 `knowledge_candidates`，等人决定要不要写进世界知识。
在此之前管理端「数据与记忆」分区看不到候选，也点不到审核。这一片补上候选审核区：
按状态读候选、逐条看陈述与原文证据、通过 / 拒绝 / 撤回三种动作各要两次点击。

## 2. 读与写

| 命令 | 方向 | 说明 |
|---|---|---|
| `memory.candidates` | 读 | payload `status`（默认 `candidate`，可选 approved / rejected / retracted），应答 `{status, candidates, shown}` |
| `memory.review_candidate` | 写 | payload `candidate_id`、`status`（approved / rejected / retracted）、可选 `reason` |

候选字段：`candidate_id`、`claim`、`evidence`、`source_kind`、`source_ref`、
`conversation_id`、`speaker_id`、`speaker_name`、`visibility`、`confidence`、
`status`、`reason`、`created_at`、`reviewed_at`。

通过会让 Core 把陈述写进 `world_claims`；拒绝与撤回只改候选状态。三种动作都会写
`reviewed_at`，因此都走两步确认。审核动作先问 Core、再重读当前这一档，页面不抢在
Core 的答案前面自己改行。

## 3. 界面

- 新增 `shell/src/admin/AdminMemoryCandidates.vue`，挂在「数据与记忆」分区的记忆面板里，
  位置在记忆洞见之后、抑制列表之前。
- 顶部是状态选择器（待审核 / 已通过 / 已拒绝 / 已撤回 / 已过期）与「刷新候选」；换状态就是一次
  新的读取，不需要再点刷新。
- 每行显示陈述、原文证据、来源类型与链接、可见范围、说话人、会话、置信度、状态、
  记录时间、审核时间与理由。缺字段如实写「未记录」，不补值。
- 空状态按档位说清楚：「这一档还没有知识候选。她在私聊或群里学到新东西、或你分享视频
  之后，候选会出现在这里。」
- 读取失败留一行错误，不显示成空列表；审核失败单独一行显示 Core 的拒绝原因（例如
  `审核失败：请求失败（not_found）：candidate not found`），这一档的行留在原地，重读
  成功时清掉。
- `memory.candidates` 返回 `total`、`offset`、`limit` 与 `more`；面板显示「显示 N 条，
  这一档共 M 条」，旧 Core 没有 `total` 时退回「这一档最多 50 条」。

## 4. 数据层

`shell/src/admin/memoryData.ts` 增加 `MemoryCandidate`、`MemoryCandidatesResult`、
`MemoryCandidateAction` 类型与 `normalizeCandidates` 读法（缺 `candidate_id` 的条目丢掉，
字段缺失保持缺失），以及状态、来源、可见范围与理由的中文文案和
`MEMORY_CANDIDATE_ACTIONS`（通过 / 拒绝 / 撤回三条动作及其说明）。

`shell/src/admin/useAdminMemorySystem.ts` 增加候选状态、行、加载中、读取错误、审核错误、
已读过标记与正在审核的候选 id；`refreshCandidates` 只让最新一次读取写回，
`reviewCandidate` 先发 `memory.review_candidate` 再重读，`refreshAll` 与进入分区时
一并重读。

## 5. Verification

- `uv run --project core --directory core python scripts/shell_lint.py` → SHELL_LINT_OK。
- `uv run --project core --directory core python scripts/shell_build.py` → SHELL_BUILD_OK
  （17 个 js bundle）。
- `cd shell && node e2e/adminMemoryData.test.mjs` → ADMIN_MEMORY_DATA_OK（新增候选读法、
  缺 candidate_id 丢弃、缺 shown 用条数、四种状态与来源文案、三种审核动作的断言）。
- `uv run --project core --directory core python scripts/e2e_admin.py` → ADMIN_E2E_GATE_OK。
  新增步骤全部 PASS：候选区位置在洞见之后与抑制列表之前、候选行逐项显示、状态筛选与真实
  空状态、两步确认的取消不改动 Core、审核失败显示 Core 的 not_found 并可在重读后恢复、
  通过之后 `world.claim.list` 里出现该陈述、拒绝与撤回各自出现在对应档位。
  `SEEDED_CANDIDATES {"shown":4,...}` 是这条旅程写进真实 `state.db` 的四条候选。
- `uv run --project core --directory core python -m pytest ../tests/test_admin_memory_candidates.py`
  → 8 passed（node 行为检查 + 面板位置、两条命令、两步确认、失败与空状态、上限披露、
  旅程接线）。
- `uv run --project core --directory core python -m pytest ../tests/test_limited_reads_inventory.py
  ../tests/test_command_surface_inventory.py ../tests/test_admin_error_ordering.py
  ../tests/test_shell_command_names.py ../tests/test_e2e_list_position.py
  ../tests/test_e2e_row_scoped_clicks.py ../tests/test_e2e_predicate_reads.py
  ../tests/test_e2e_core_target.py ../tests/test_packaged_journey_member.py -q` → 全过。
- `uv run --project core --directory core python scripts/doc_claims.py` → DOC_CLAIMS_OK。

## 6. 截图

`output/playwright/admin/`：`memory-candidates.png`（四条待审核候选）、
`memory-candidates-confirm.png`（两步确认的确认态与警告）、
`memory-candidates-empty.png`（已通过档为空）、
`memory-candidates-error.png`（审核失败的错误行）、
`memory-candidates-reviewed.png`（已撤回档的一行）。

## 7. 未完成与限制

- 候选由静默学习在后台写入，管理端没有「新建候选」入口；这条旅程直接往 Core 的
  `state.db` 写候选行，再用同一条管理端 WS 读回做对照。
- `memory.candidates` 有 `total` 与 `offset`，面板接上一页/下一页；一次最多读 200 条。
- 审核理由可以在确认态填写（最多 120 字），随 `memory.review_candidate` 一起写回。
- 没有在打包产物上跑这条旅程：`admin.e2e.mjs` 由受监督的启动器起源码树 Core。
