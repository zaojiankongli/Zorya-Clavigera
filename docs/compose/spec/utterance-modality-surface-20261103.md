# 话语台账读数：到达方式与媒体引用 — 2026-11-03

迁移 0041 给 `messages` 加了 `modality`（text/voice/call/image）与
`media_assets`（对象仓引用），omni 通话与语音回合都会写。但这两列只到库为止：

- `conversation.history` 的载荷不带它们，重载后的历史把「通话里说的话」
  显示成和打字一样的纯文字气泡；
- 实时 `conversation.message` 事件也不带，正在发生的语音回合同样看不出来。

同一句话的到达方式在界面上丢了，而库里一直有。

## 范围

- `core/src/sora/ipc/handlers/conversation.py`：`conversation.history_state`
  的每条消息增 `modality` 与 `media_assets`。
- `core/src/sora/runtime/runs.py`：实时事件补齐同一列。
  - 文本回合的 user 行与 assistant 行 `modality = "text"`；
  - omni 回合终帧的 assistant 行带 `ledger_modality`（`voice`）与
    `media_assets`（语音资产引用）；
  - `commit_external_exchange`（实时通话确认后的写入数据库）的 assistant 行
    `modality = "call"`。
- `shell/src/composables/useCompanion.ts`：`ChatMessage` 增 `modality` /
  `media_assets` 两个可选字段；实时事件整包展开，历史读原样接收。
- `shell/src/components/ChatPane.vue`：气泡下增 `chat-modality` 标记，
  只对 `voice` / `call` / `image` 显示（语音 / 通话 / 图片）；`text` 是常态，
  不画任何东西。
- `tests/test_utterance_modality_surface.py`（新增 4 条）：历史带两列、
  文本回合实时事件标 text、通话交换标 call、壳侧按到达方式渲染。

## 语义

- 标记只描述「怎么到达的」，不判断内容；`media_assets` 只是引用，
  字节仍在对象仓，消息行不带二进制。
- `text` 不渲染：绝大多数消息是打字，给每条都加徽章等于噪声。
- 这一列在实时事件与历史读取里必须一致，否则重载会改变一条消息的样子。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_utterance_modality_surface.py`
  → 4 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_shell_testid_inventory.py`
  → 4 passed（新钩子 `chat-modality` 落 STATIC_ONLY：浏览器旅程全程打字，
  到不了 voice/call 分支；账本 305 / 213 / 13）。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_ui.py` → 32 步全 PASS。

## 诚实清单（未做项）

- 入站侧仍然是纯文本（`IncomingMessage.text`）：网关还不能收图片或语音，
  这一片只让已经存在的出站语音记录可见。
- `media_assets` 只透传引用，壳还没有「点开听那一条语音」的播放器。
  读口与播放按钮见 `asset-get-20261103.md`。
