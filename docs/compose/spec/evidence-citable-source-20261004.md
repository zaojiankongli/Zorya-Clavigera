# B4-f：可引用的来源第一次可达（`evidence.recent`）（2026-10-04）

- 状态：本地验证（V1 + V2 编译门）；服务 §11.5 B4 的来源链，是 F-4（步边界存在性校验）的前提片
- 相关：`c3-reflection-audit-20261004.md`（发现 F-4）、`activity-step-runtime-20261003.md`

## [S1] Problem

`project.step.execute` 要求 companion 的一步自带来源证据，但**协议里没有任何地方能拿到一条
真实存在的证据 id**：

- 写下一步的唯一生产入口是 `project.next_step.set`（`ipc/server.py:869`），
  而壳的表单从不发 `source_evidence_id`（`ProjectPanel.saveNextStep` 的旧 payload 里没有这个键）；
- 壳的「让她做一步」按钮门在 `!!next_step.source_evidence_id`（`ProjectPanel.vue:112`）。

两条合起来：**真实使用里她的一步不可达**。今天唯一跑通它的 `life-project.e2e.mjs` 靠的是
自造字符串 `"evidence:e2e-opening-request"`，不是 `evidence_events` 的行——所以那条 e2e
证明的是"来源字段能填任意值"，不是"她能凭依据做事"。

## [S2] Design

新增**只读**命令 `evidence.recent`，返回当前对话里仍可被引用的来源：

- **被遗忘的证据不再出现在清单里**。查询用 `NOT EXISTS(memory_tombstones...)`；
  原始台账保留行是为了管理，不是为了当新工作的地基——否则用户删掉一条来源，
  下一步还能继续引用同一个 id，遗忘就被撤销了。
- **必须带 `conversation_id`**。不带范围的"最近证据"是对整张台账排序；
  对话内既是选择器真实的语境，也是 `idx_evidence_conversation(conversation_id, recorded_at)`
  能命中的形状。缺参数返回 `invalid_request`，不做"悄悄全表"。
- 正文只给 40 字摘要（`substr`）：够区分两条来源，不把它做成翻聊天记录的后门。
- 排序带 `rowid` 兜底：`recorded_at` 在同一微秒插入的两行会并列，
  只按时间排的读面在 Windows 时钟粒度下会给出不稳定顺序（本仓已在归档查询上踩过同类）。

壳侧：`ProjectPanel` 的下一步表单加一个来源选择器（`data-testid="next-step-source"`），
选中即随 `project.next_step.set` 发出 `source_evidence_id`；没有可引用来源时明说
「没有来源她就只能空着手」，而不是让按钮静默禁用。App.vue 传入 `conversationId`。

应答类型沿用命令名（`evidence.recent`），与 `project.step.list` 一致——壳的 `send()` 拿
`expect` 比应答 type，回事件名会被判类型不匹配。

## [S3] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_evidence_citable.py`（新增 3 例：只列该对话且新在前 / 遗忘后不再可引用且未涉及的不被牵连 / 命令经真实 WS 可达 + 缺范围与缺 store 都报错） | **3 passed** |
| `scripts/shell_build.py`（vue-tsc + vite） | `SHELL_BUILD_OK` |
| `scripts/generate_protocol.py` → 双端一致（`protocol_drift.py` 是 perf_all 的一步） | 已重生成，TS 与枚举一致 |
| ruff 0.16.8 全范围 | All checks passed |

## [S4] Limitations / not accepted

1. **步边界仍未校验存在性**（F-4 本体）：`normalize()` 只看 `source_id` 非空。
   本片只把"拿到真 id"的路修通；收紧门必须与 19 处夹具和 e2e 一起改，否则一片红。
   现在 e2e 仍用假 id 通过——这是**已知**的，不是被掩盖的：它将在 F-4 落地时被迫改走真实链。
2. 选择器只在壳里可读，未做原生两窗验证（D4）。
3. 若一次对话从未产生 `user_turn` 证据（C0 的事实提交路径才会写），选择器就是空的——
   这是诚实的空态，但"什么回合会留下证据"的产品语义还没有文档，属 F-4 一起判定。
