# 实时语音 R2：通话归属、记忆补充与真打断（2026-11-12）

- 状态：**实现完成，验证见 §4**。R2 分为两片，本片是「通话路径与打断」，下一片
  （R2b）是链式路径的本地断句与流式转写。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R2）、
  `docs/spec/voice-architecture-v1.md` §2.2 与 §6、
  `docs/compose/spec/streaming-voice-20261112.md`（R1）。

## 1. 本片修的六个问题

审计在通话路径上查出四个已经在出错的缺陷，加上两个会让「打断」名不副实的问题：

| # | 问题 | 后果 | 修法 |
|---|---|---|---|
| 1 | 成对提交固定传 `conversation_id=None` | 每一问一答落进一个新会话，历史被拆成串 | `voice.omni.start` 接收并记住会话 id，泵用它提交；旧客户端不带就退回建新会话 |
| 2 | 通话快照不跑检索 | 检索类记忆永远进不了通话 | 每次确认过的问答之后，用同一句检索取一遍，经 `update_context` 补进会话 |
| 3 | 通话提交缺助手侧证据与私密想法 | 她的记忆只有对方说了什么，没有自己说过什么 | `commit_external_exchange` 补 `assistant_turn` 证据与 `_capture_her_private_thought` |
| 4 | 双窗手动播放不受所有权门约束 | 两扇窗各点一次各播一份 | `ChatPane` 收 `isVoiceOwner`，非 owner 窗口给一行「语音在另一个窗口播放」 |
| 5 | `send_audio` 每 85 ms 帧提交一次 | 会话声明的 `server_vad` 与逐帧提交并存，一句话被切成十几段 | 只 append；手动提交拆成 `commit_audio()` |
| 6 | `interrupt()` 只发 `response.cancel` | 已排进 AudioContext 的 BufferSource 照旧出声 | 本地先 `stop()` 所有已排源并复位 `playHead`，再通知 Core |

另外补了 `getUserMedia` 的回声消除三件套（`echoCancellation` / `noiseSuppression` /
`autoGainControl`）：她自己说话时扬声器的声音会被麦克风收回去，VAD 与转写都会把
它当成「对方在说话」。

## 2. 两处判断

**为什么把 commit 交给 provider。** 会话配置里本来就写着
`turn_detection: server_vad`（`core/src/sora/ports/omni_realtime.py` 的
`session.update`），provider 按静音断句。壳每 85 ms 再补一次
`input_audio_buffer.commit`，等于在 provider 的断句之上又强行切一刀。本片让
append 只做 append，手动提交留给「关掉断句」的 profile。

**为什么补记忆放在每次问答之后。** 通话开始的那一刻还没有用户文本，快照里能放
的只有常驻基线。真正相关的记忆要等这一句话说完才知道问什么。放在每次确认过的
问答之后补，既拿到了问句，也不会把整段历史重塞一遍。

## 3. 验证

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_realtime_conversation.py` →
  **6 passed**。两项回归直接钉住第 1 个问题：连续两次 `commit_external_exchange`
  之后 `conversations` 表只有 **1** 行、历史四条按序；`assistant_turn` 证据写入
  且 `source='omni-realtime'`；不带会话 id 时仍会新建（旧客户端行为）。
  `realtime_turn_context` 能取回「喜欢什么」对应的事实，空问句返回 None。
- `uv run pytest -q -c pyproject.toml ../tests/test_realtime_conversation.py
  ../tests/test_omni_voice.py ../tests/test_core_context_contract.py
  ../tests/test_model_face_routing.py ../tests/test_speech_stream.py
  ../tests/test_chained_voice.py ../tests/test_architecture_layers.py
  ../tests/test_protocol_surface.py` → **83 passed**。
- `test_omni_voice.py` 里那条钉住「每帧提交」的用例已改写：现在断言 append 出现、
  commit 不出现，再单独驱动 `commit_audio()` 断言它会发 commit。
- `test_core_context_contract.py` 的 SESSION_STATE 增 `_realtime_conversation_id`
  并写明理由；CoreContext 构造里初始化。
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`。
- `uv run ruff check src/sora/runtime/runs.py src/sora/ipc/handlers/voice.py
  src/sora/ports/omni_realtime.py ../tests/test_realtime_conversation.py` →
  `All checks passed!`

## 4. 代码审查

`core/src/sora/ports/omni_realtime.py` 走完一轮 `ocr scan`（session
`a3402fde`，4 条评论，全部核验为真并修复）：

1. **[高] 交换边界跨任务回读，存在竞态**：终态事件入队之后，泵才去读
   `session._assistant_done`；这中间一次抢话的 `response.created` 会把两个标志
   复位，于是这次确认过的问答被静默丢弃，或者与下一段回复错配提交。改为把边界
   随事件带出去（`payload={"final": True}` 与事件里的 `data`），泵不再回读会话
   状态。回归用例：`test_the_final_transcript_carries_its_own_exchange_boundary`。
2. **[高] 同一竞态的复位半边**：复位保留为会话内镜像，但不再承担提交约定。
3. **[中] `response.done` 的 usage 取值假设 `response` 是 dict**：provider 返回
   非 dict 时抛 `AttributeError`，`_read_loop` 的 except 会把整条通话判死。改为
   `isinstance` 守卫。回归用例：`test_a_malformed_response_done_does_not_kill_the_reader`。
4. **[低] 两个无人读取的类属性**（`audio_encoding` / `audio_sample_rate`）：播放
   格式实际由 IPC 层写死，这两个副本只会与它漂移，已删除。

## 5. 诚实清单

- **真机没验**：回声消除与「打断后扬声器真的静音」需要真实麦克风与扬声器，本片只有
  代码路径与类型检查。原生层的声音无法在无头环境里量。
- **本地 VAD 与流式转写不在本片**：链式路径仍然是按键说话、整段转写。R2b 做。
- `realtime_turn_context` 走的是与文本回合相同的词法检索；查询解析判成弃权的口语句
  （「我喜欢喝什么」）取不到词法候选，只能靠被动触发通道按关键词补一手，两条都
  没有时它什么都不加。这是检索层的限度，不是这一片引入的。
- 会话 id 由壳带上；第三方客户端不带时仍然每轮新建会话，行为与修复前一致。
- `ChatPane` 的所有权门只管手动播放历史语音；通话音频仍然只由主窗发起。
