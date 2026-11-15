---
feature: deferred-reply
status: implemented
updated: 2026-10-15
implementation-baseline: 7d22e07
implementation-state: verified-full-suite
---

# 她在忙时的留言：不立即打断，但也不沉默

本片来自使用者在 2026-10-15 的直接要求：她「在忙」时收到的消息不应当场
打断她，也不应当被丢掉——先收下、放着，等她忙完再把留言连同「这是什么时候
发来的、当时我在忙」的背景一起交给模型，让它自然地补上回复。

现有三条「谁让位给谁」的规则都朝反方向走（她的任务让位给她自己、她的主动
让位给专注模式、她的任务让位给用户），唯独**用户的消息**从来没有让位过
任何人——`conversation_send` 无条件立即开一轮。本片补的就是这一个缺口。

相关约定：`companion-life-slice` 的 `busy` override（她是「在忙」，由用户
显式设置，Core 不发明）；`joint-attention-copresence-v1` 的 focus 模式
（减少主动打扰）；`activity_autonomy` B4.3「the user's turn outranks her
task」——本片是它的镜像规则：**她的显式「在忙」可以短暂压住用户消息的
抵达，但必须可见、有边界、可预期**。`desktop-companion-revival.md:133`
「未回应时可降低打扰；表达出来的承诺必须能由调度/任务实际兑现」。

## 1. 需求与现状

使用者的原话：

> 关于延迟回消息这件事情的处理 我觉得可以用消息队列来呀 不过很难合并就是
> 了 例如 她这个时候在忙 我发消息 肯定是不能及时回复的 那就用消息队列缓存
> 着 或者其他方式来延迟交给llm 并且将相关背景信息给Llm 对吧

现状里共有三个「忙」的概念，**没有一个**会延迟用户消息：

- `activity_autonomy` 的 busy gate：用户回合进行中时，**她的任务**不跑
  （`app.py:826` 把 `runs.has_active_run` 接进生命循环）。方向：她的任务让位。
- `copresence` 的 focus 模式：**她自己的主动候选**被延迟
  （`application/copresence.py:7`）。方向：她的主动让位。
- `companion_life` 的 `busy` override：只影响提示词里的生活状态
  （`runtime/contributors.py` 的 `self_life`）与界面显示
  （`CompanionLifeCard.vue`）。**不影响收消息的路径。**

而收消息的路径本身没有任何闸门：`ipc/handlers/conversation.py:21` 的
`conversation_send` 直接 `ctx.runs.send(...)`；`runtime/runs.py` 的 `_send`
在 668-671 取消同会话里已在跑的回合，随后无条件插消息行、建 run、预留预算、
调模型。也就是说，她「在忙」时用户发消息，实际效果是**立刻打断她并开始
一轮完整回复**——这既不符合「在忙」这个显式状态的含义，也让「忙」这个
override 在对话里不可信。

## 2. 现状读数

按代码路径逐条核对（本片是行为切片，读数为静态路径证据；行号是改动前
基线 `7d22e07` 的）：

```text
conversation.send
  → ipc/handlers/conversation.py:21  conversation_send
     → ctx.runs.send(...)                       # 无任何 availability 闸门
        → runs.py:399 send → 407 _memory_lock → _send
           → 660  解析/创建 conversation
           → 653  content = sanitize_injected_fences(text)
           → 668  existing run? → cancel(existing)      # 取消旧回合
           → 673  _reserve_chat_request(...)            # 先占预算
           → 694  insert_message(role="user", status=complete)
           → 705  insert assistant row (streaming) + create_run
           → 718  发 conversation.message / conversation.run_state
```

- **无闸门**：`companion_life` 只在提示词贡献（`contributors.py` 的
  `self_life`）与 UI（`life.status`）里出现，收消息路径从不读它。
- **`messages.status` 没有 CHECK 约束**（`store/db.py:149` 的原始建表 +
  0041 迁移用 `_ensure_column` 补列），新增一个状态值不需要改表结构。
- **重启恢复不会误伤**：`recover_incomplete_after_restart()`（`application/
  conversation.py`）只把 `streaming` 行翻成 cancelled，也不自动续跑；
  任何「等忙完再回」的待办必须由本次实现自己补上启动检查。

## 3. 契约

### 3.1 触发：只认显式的「在忙」

只有当 `derive_life_state(now).phase == "busy"`（用户显式设置的 busy
override、且未过期）时，用户消息才进入延迟队列。

**判断（v1 范围）**：`working / overtime / resting / off_duty` 是作息，不是
「别打扰我」的承诺，一律不延迟——「没有明说就不算」，与 Core 不发明忙/病的
既有纪律（companion-life-slice）一致。

### 3.2 收下：立即入库、立即可见、不静默

在忙时收到消息：

- **立即**插入 `role="user"`、`status="deferred"` 的消息行（`MessageStatus`
  新增 `DEFERRED = "deferred"`），并发 `conversation.message`（带该状态），
  让消息原地出现在对话里；
- `conversation.ack` 携带 `{"deferred": true, "reason": "busy",
  "until": <override 到期时间，没设过期就是 null>}`（不带
  `run_id`/`assistant_message_id`）；**壳不显示任何「收到了」标记**——停下的
  消息和已发出的消息长得一样，等的就是她回（2026-10-15 用户要求）；
- **不**创建 run、**不**预留预算、**不**调用模型、**不**写 evidence——
  此刻根本没有回合；
- 队列就是这批行本身：`messages WHERE role='user' AND status='deferred'`，
  按 `created_at` 排序。**不加新表、不加迁移**（status 无 CHECK，
  见 §2）；「原因=busy、到期待交付」都能从当前 override 与行本身推出。

**判断**：忙时排队**不取消**正在进行的回合——如果她正在回上一条消息，让它
回完；新消息只是被收下，并不打断。

### 3.3 交付：忙完了，带背景一次性交给模型

`RunController.flush_deferred(*, conversation_id=None)` 在「不在忙 ∧ 有
pending 行 ∧ 该会话没有在跑的回合」时，按会话交付一轮：

- 这一轮的 user 文本 = 一行说明 + 每条留言一行 `[MM-DD HH:MM] 内容`
  （`created_at` 存 UTC，渲染成当地时间），例如：

  ```text
  （以下几条是我在忙的时候发来的，刚忙完。）
  [10-15 09:12] 在吗
  [10-15 09:15] 中午吃什么
  ```

- anchor（`_commit_user_turn` 的 `message_id`）= 首条 pending 行的 id；
  **不**插入新的 user 行；
- 行在 run 建好后翻成 `complete` 并挂上 `run_id`
  （`ConversationStore.mark_messages_delivered(ids, run_id)`），逐行重发
  `conversation.message`（壳按 id 原位更新，状态标记消失）；
- evidence / 记忆抽取按既有路径走（`_commit_user_turn` 收到的是组合文本，
  证据里记的就是模型实际看到的内容）；
- **历史视图里不重复**：被交付的留言行虽然在库里各自成行（也各自 `complete`
  了），但这一轮的 model history 会把它们全部排除（`_run_stream` 的
  `history_exclude_ids`）——它们已经按时间戳折进 `user_text` 里，
  再作为裸历史出现就是每条读两遍;
- **合并**：不忙时下一条正常 `send` 到来而仍有 pending 行 → pending 行并入
  这一轮（组合文本 = pending 各行 + 新消息；新消息行照常插入
  `complete`，anchor = 新行 id）。
- **合并文本不是需求**（使用者原话「不过很难合并就是了」）：每条留言保留原样
  独立成行，组合只发生在提示词层面。

### 3.4 交付触发的三条路径

- **(a) 显式说忙完**：`life.override_clear` 处理器在 `clear_override()` 之后
  调一次 `ctx.runs.flush_deferred()`（best-effort，失败不影响回包）；
- **(b) 到期/周期**：`app.py` 起一个 30s 的 pump 任务（与生命快照 pump 同
  一写法），每次调一次 `flush_deferred`——override 过期后 `derive_life_state`
  自然读成「不在忙」，由它兜住；
- **(c) 启动后一次**：RunController 建好后立即 `flush_deferred()` 一次
  （重启安全：`recover_incomplete_after_restart` 不会碰 deferred 行，见 §2）。

防重入：`flush_deferred` 自己读一遍 busy（仍忙→跳过）；有在跑的回合
（`has_active_run` / `active_run_for`）→ 跳过，下个 tick 再看。
`flush_deferred` 自己拿 `self._memory_lock` 后直接调 `_send`
（`asyncio.Lock` 不可重入，不能经 `send()`）。

### 3.5 不做的（守住边界）

- 不改她的任务侧闸门（`activity_autonomy` / `copresence` 沿用既有规则）；
- 不做外部队列/消息中间件（`docs/README.md:58` 本地模块化单体）；
- 不给「工作时段/休息」自动扣下留言（没有显式承诺就不猜，§3.1）；
- 不做留言管理界面（v1 只有 `deferred` 状态标记；删除/撤回留给后续）。

## 4. 预注册验证（实现前写死）

`tests/test_deferred_reply.py`（沿用测试的 offline/假模型夹具）：

- **R1 在忙 → 收下**：设 busy override → `conversation.send`：ack 带
  `deferred: true`、`reason: "busy"`、`until`；消息行存在且
  `status == "deferred"`；无 run 行；预算未预留；模型调用次数为 0。
- **R2 忙完 → 交付**：`clear_override` → flush：pending 行翻
  `complete` 且挂上 `run_id`；存在 assistant 回复；模型实际收到的提示词里
  含每条留言与时间戳行；evidence 恰好一条且内容是组合文本。
- **R3 不忙不变**：不设 override 时 `conversation.send` 行为与今天完全一致
  （立即一轮，行 `complete`）。
- **R4 重启安全**：库里留 pending 行 + 不忙 → 启动时的 flush 把它交付；
  pending 行 + 仍忙 → 保留不动。
- **R5 到期**：override 带已过期的 `until` → 读成不在忙 → 可交付。
- **R6 合并**：pending 行 + 不忙时的正常 send → 一轮里两者都在提示词里，
  新行 `complete`、pending 行翻转、只有一条 assistant 回复。
- **R7 不静默**：ack 的 `deferred/until` 逐键核对；壳端 `ChatPane` 对
  `deferred` 状态渲染专门文案（不是通用「未完成」）；壳的 ack 分支只在
  有 `run_id` 时才写 `activeRunId`——停车语义不取消在跑的回合，
  ack 也就不能把它的「停止回应」按钮擦掉。

**负对照**：摘掉 `_send` 里的 park 分支 → R1 红；摘掉
`life.override_clear` 的 flush 钩子 → R2 红；摘掉启动时的 flush → R4 红。

**既有回归**：`test_conversation*`、`test_life*`、`test_copresence*`、
`test_activity_autonomy*` 全绿（本片不触碰它们的路径）。

## 5. 风险与未做

- 覆盖范围只有文本消息（`conversation.send`）；realtime 通话仍按既有
  floor 直接拒绝发送；Omni/语音链路不在本片。
- 多会话各按各自 FIFO 交付，全局顺序不做承诺。
- 忙时连发多条 → 一次交付（不逐条回）；这是设计选择，不是缺陷。
- 交付轮用本地时间显示时间戳（存储仍是 UTC）；跨时区机器上以本机时区为准。
- 「在忙」期间她的主动候选照旧受既有 preempt 规则约束（`preempt_pending`），
  本片不触碰。

## 6. 实现记录

实现状态：代码与测试已写完；本写入环境没有 shell 工具，pytest / ruff /
壳构建 / e2e 由使用者在本地执行（命令见下）。实现日期 2026-10-15，
基线 `7d22e07`。

**改动文件**

| 文件 | 改动 |
|---|---|
| `core/src/sora/application/conversation.py` | `MessageStatus.DEFERRED`；`deferred_messages(conversation_id=None)`；`mark_messages_delivered(ids, run_id)` |
| `core/src/sora/runtime/runs.py` | `_deferred_stamp` / `_deferred_line` / `_deferred_prompt_text`；`_send(deferred_batch=...)` 停车分支 + 组合文本 + 投放翻行重发；`flush_deferred(*, conversation_id=None)`；`_run_stream(history_exclude_ids=...)` 防历史重复 |
| `core/src/sora/ipc/handlers/life.py` | `life_override_clear` 清完 override 后 best-effort `flush_deferred()` |
| `core/src/sora/app.py` | 启动一次 `flush_deferred()`；`deferred-reply-pump`（30s，与生命快照 pump 同一写法）；`finally` 里取消 |
| `shell/src/composables/useCompanion.ts` | ack 分支只在带 `run_id` 时写 `activeRunId`（停车不带 run_id） |
| `shell/src/components/ChatPane.vue` | 停车行不带标记：状态条只在她的消息上（2026-10-15 改为不显示回执） |
| `tests/test_deferred_reply.py` | **15 个用例**：R1–R7 + 防重入 + 多会话 + 历史不重复 + 同微秒到达序 + 作息慢回期间保持停车 + 交付轮的记账失败不影响已交付回合（见 §7） |

**静态核对中抓到并修掉的两处缺陷**

1. **投放轮的历史重复**：`_run_stream_body` 用
   `history(limit=40, for_model=True)` 取历史，而停车行在这一轮的流开始前
   就已被 `mark_messages_delivered` 翻成 `complete`——于是同一条留言既在
   组合 `user_text` 里、又作为裸历史行再出现一次。修法：`_send` 把 pending
   行 id 集合作为 `history_exclude_ids` 传进 `_run_stream` →
   `_run_stream_body`，构造历史视图时排除；固定在
   `test_delivered_rows_go_into_the_turn_not_the_history`。
2. **壳的停止按钮被停车 ack 擦掉**：`conversation.ack` 分支原来无条件
   `activeRunId.value = runId ?? null`；停车 ack 不带 run_id、而停车刻意
   不取消在跑的回合——正在流式的那一轮会因此失去「停止回应」。修法：
   `if (runId) activeRunId.value = runId;`；固定在
   `test_shell_keeps_the_stop_button_and_says_nothing_about_the_park`。

另有一处规格笔误：重启恢复的真实方法名是
`recover_incomplete_after_restart()`（§2 与 §3.4(c) 已改正；该方法不碰
deferred 行，重启安全的前提成立）。

**R1–R7 对应用例**

- R1 `test_busy_parks_the_message_without_a_run`、
  `test_send_handler_ack_carries_the_park_unchanged`
- R2 `test_flush_delivers_after_clear_and_flips_rows`
- R3 `test_without_the_override_nothing_changes`
- R4 `test_parked_rows_survive_restart_and_deliver_on_the_next_controller`
- R5 `test_expired_override_becomes_deliverable`
- R6 `test_free_send_merges_the_backlog_into_one_turn`
- R7 `test_shell_keeps_the_stop_button_and_says_nothing_about_the_park`
- 另加：`test_flush_waits_while_still_busy`、
  `test_flush_skips_a_conversation_with_a_turn_in_flight`（防重入）、
  `test_flush_delivers_each_conversation_once`（多会话 FIFO）、
  `test_delivered_rows_go_into_the_turn_not_the_history`（缺陷 1 的回归固定）、
  `test_flush_stays_parked_while_she_is_resting`（作息慢回与显式 busy 走同一条停车判据）、
  `test_a_bookkeeping_failure_does_not_fail_the_delivered_turn`（翻行失败仍不让已交付的回合失败）

**复核（2026-11-15）**：用例数已按代码更新为 15，两个后加的用例在上表列出；R7 的用例改名与
`ChatPane`「停车行不显示回执」的现行行为一致。`uv run pytest -q tests/test_deferred_reply.py`
15 个用例全绿。

**本地验收命令（待跑，读数贴回本片）**

```powershell
cd core
uv run pytest ../tests/test_deferred_reply.py -q
uv run pytest -q                       # 全量
uv run ruff check src ../tests scripts ../scripts   # 先核对 uv run ruff --version == 0.16.8
uv run python scripts/shell_build.py   # shell/ 改过
uv run python scripts/e2e_ui.py        # 协议/壳改过
```

## 7. Verification（2026-10-16 补跑）与两处真缺陷

本片原先停在「code-complete; local gate run pending」。补跑时抓出**两处真缺陷**，
均已修并固定：

### 7.1 夜间停车走网桥被报成 `interrupted`（409）——生产缺陷

停车语义下 `RunController._send` 返回的 ack **没有 `run_id`**（`{deferred, reason, until}`），
而 `gateway/service.py::_execute` 无条件取 `started["run_id"]` → `KeyError` → 被
fail-soft `except Exception` 吞成 `stop_reason="interrupted"` → HTTP **409**。
即**凌晨从 QQ/微信发来的消息，桥接方被告知「失败」**，而产品意图是「收下、等她回来再回」。
修法（网关侧适配，`runs.py` 未动）：判 `started.get("deferred")` → 持久化 `deferred`、
线上映射成 `202 pending`。持久化写 `deferred` 而非 `pending` 是**防呆关键**：它不在
`gateway/store.py` 的 `recover()` 重标集合 `('pending','running','cancelling')` 里，
所以重启不会把它改回 interrupted。固定在
`test_gateway.py::test_parked_message_is_accepted_deferred_not_interrupted`（用显式 `busy`
override，不读墙上时钟）。

### 7.2 停车交付队列的到达序是随机的（`ORDER BY created_at, id`）

`deferred_messages` 用 `ORDER BY created_at, id` 排队，而 `created_at` 微秒并列时
次级键 `id` 是**随机 UUID4** → 用户在同一微秒发出的两条留言，**交付顺序可能颠倒**。
改为 `ORDER BY created_at, rowid`（`rowid` 是插入序的准确表达），并新增
`test_same_microsecond_parked_rows_keep_arrival_order`（把两行 `created_at` 固定成相同、
并故意让 id 序与到达序相反，负对照 `assert second < first` 写进用例本身）。

### 7.3 门

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 本片用例 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_deferred_reply.py` | **13 passed**；连跑 10 次全绿 |
| 相邻分条/停车 | `... ../tests/test_reply_hold.py ../tests/test_reply_burst.py ../tests/test_reply_pacing.py` | 41 passed（四文件合并）；各连跑 10 次全绿 |
| 网桥/soak | `... ../tests/test_gateway.py ../tests/test_soak.py` | **57 passed**（凌晨时刻连续 3 次） |
| 全量 | `uv run python -m pytest -c pyproject.toml -q` | **2493 passed / 9 skipped / 3 xfailed / 0 failed**（396.24s） |
| lint | `uv run ruff --version` → `ruff check src ../tests scripts ../scripts` | **0.16.8**（== `uv.lock`）；`All checks passed!` |
| 壳 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（exit 0） |
| 浏览器 e2e | `uv run python scripts/e2e_ui.py` | 9/9 PASS，`SHELL_UI_E2E_OK` |

**已知边界（如实记录，本片未修）**：停车被 Core 真正交付后，`gateway_requests` 行仍停在
`deferred`/`run_id=None`，所以**桥接方只能一直看到 202，取不回那句迟到的回复**（桌面端不受
影响，assistant complete 事件照常推送）。补它需要网桥侧建立「deferred 行 → 交付用哪条 run」
的关联，属新的设计决定，不在本片射程。

本片收尾时 `acceptance_smoke.py` 也已补跑：`ACCEPT_SMOKE_OK`（READY / HEALTH / AUTH / BAD_AUTH / STDIO_ISOLATION 全过）。

**未跑（如实记录，不冒充）**：`perf_all.py` 完整 25 步、其余四条
e2e、真机/真模型/签名/冻结。
