# 附件缺席的重推按重复处理，不再 409 — 2026-11-07

P-388 延后清单 #1 收口（`ocr-review-triage-20261107b.md` 留档：
「`gateway/service.py` 摘要含按投递时刻的网络结果构造的附件引用——首次投递
成功下载、重推时下载失败（`dropped_attachments`），message 退化成纯文本，
摘要与 claim 行里记的（带附件）不同 → 命中 `idempotency_conflict` 409。
适配器把 409 当终局，于是『首次回复没发出去、靠重推补发』这条被代码里
反复强调要保住的路径会被切断，用户再也收不到回复」）。

## 缺陷形状

`IncomingMessage.attachments` 由 `_collect_attachments` 在投递时刻构造：
每张图各自下载、各自写对象仓，失败只计数不中断。同一 `message_id` 重推时：

- 全部下载成功：`object_key` 内容寻址不变，完整摘要相同 → 第一层命中重复；
- **任何一张下载失败**：附件列表缩短，`modality`（attachments 的派生量）
  从 `image` 退成 `text`，完整摘要变化 → `request_hash` 不匹配 →
  **409 终局**，适配器不再重试，用户永远收不到那条回复。

## 改动

- `gateway/service.py` 增 `text_digest()`：**只摘 text** 的退让层摘要。
  不摘 modality——它是 attachments 的派生量，同一次缺席会同时改掉两者，
  把它摘进去会让退让层对纯图片重推失效；「同一 identity 下两条不同的
  纯图片消息」由主键 `(route_key, message_id)` 区分，摘要只在同一
  identity 的重推上比较，text 相同就是同一条用户消息。text-only 消息的
  `text_digest` 与 legacy 公式同值：两个退让层对纯文本重推命中同一个数。
- `gateway/store.py`：`gateway_requests` 按 `reply_sent_at`/`user_message_id`
  的既有先例（PRAGMA 补列，网关自有表不进 ADR-04 迁移链）加
  `text_hash` 列；`claim()` 同时持久化完整摘要与文本摘要。
- `submit()` 的幂等判定成三级：完整摘要 → legacy 公式（历史行）→
  **text_hash**（附件缺席退让，计 `duplicate_submissions`）；三级都不中
  才 409。旧行 `text_hash` 为 NULL 时保持原 409 语义。
- `tests/test_gateway.py` 行为回归：带图首次投递 → 重推不带附件
  （模拟下载全失败）→ **duplicate 而非 409**；text 变了的重推仍 409
  （负对照）。`blocked_claim` 桩改 `**kwargs` 转发（claim 新增关键字参数
  后旧桩丢参导致 shutdown 测试假超时）。

## Verification（真实跑过的命令与读数）

- 新增回归
  `test_a_repush_with_dropped_attachments_is_a_duplicate_not_a_conflict`
  → passed。
- `test_gateway.py` → 100 passed（含关闭等待、parked claim、幂等既有固定）。
- QQ 家族合跑：test_gateway / test_qq_protocol / test_qq_adapter /
  test_qq_inbound_media / test_inbound_message_chain / test_asset_get
  → **323 passed**。
- ruff 全范围 → All checks passed。

## 诚实清单（未做项）

- 退让层的判重按 `duplicate` 处理后走既有重复路径（返回已存回复）：
  若首次投递的回复从未生成（run 失败且无重推价值），重复路径的行为
  由 `_was_sent` 与既有语义决定，本片未改。
- `duplicate_submissions` 目前只在 `gateway` 对象上计数，未接入任何
  stats 读数面（适配器侧 `duplicate_messages` 是另一个层）——等诊断面
  需要这一层读数时再接线。
- 真实 QQ 重推场景（真凭据重推、平台侧 429 后补发）仍未验收，需要
  真凭据与真网络。
