---
feature: slow-reply-notice
status: 已实现并复测（P-109，人格那一列）
updated: 2026-10-22
---

# P-109：慢的时候，她会说一句「等一下」

## 1. 缺的是什么

人格标尺写着「**不会 7×24 秒回。她在忙就是忙，回得慢会说明原因。**」 ✓
（character.md ✓）。引擎里：

- **作息/忙时那一半早就有** ✓（human-pacing A ✓：不在工作时段或显式忙时**不秒回** ✓，
  停下你的消息、回来时说一句「下面几条是刚才发来的消息…」 ✓）；
- **回合内那一半没有** ✗：模型**首 token 慢**时 ✓（冷启动实测 **13.28 秒** ✓），
  界面**只有同一行灰字「早空正在输入…」** ✗——**她从来不说为什么慢** ✗，
  用户分不清「她在想」和「卡住了」 ✓（审计 G-02 ✓）。

**为什么不用一条消息做提示** ✓：这个回合的 assistant 行**在请求之前就建好了** ✓，
之后插一条提示消息 ✓ **顺序会错** ✓（完成后显示成「回复在前、等一下在后」  ✓）——
**状态行才是对的形状** ✓（壳本来就有那行灰字 ✓）。

## 2. 这一片做了什么

- **阈值** ✓（`config.slow_reply_notice_s` ✓、`SORA_SLOW_NOTICE_S` ✓）：
  默认 **10 秒** ✓（**依据两次实测** ✓：冷启动 13.28s ✓、聊天超时 60s ✓），
  **0 = 关** ✓。
- **台词归语料** ✓（`initiatives.slow_reply_notice()` ✓）：直接取 `self.busy` 的第一句 ✓
  （「等一下，我看完这一段。」 ✓）——**不另造一句** ✓；语料丢了就**安静** ✓。
- **一个看门狗** ✓（`runtime/runs.py` ✓）：首 token 超过阈值 → 发一条
  **`conversation.typing`** ✓（`{run_id, conversation_id, text}` ✓）；
  **首字节一到就撤销** ✓、**finally 也撤销** ✓；**不建消息行** ✓（**历史不变** ✓、
  **回复装配不受影响** ✓、**不多一行增长** ✓）。
- **协议** ✓：`EventType.CONVERSATION_TYPING` ✓，`generate_protocol.py` 重新生成 ✓
  （`envelope.ts` 一行差量 ✓）。
- **壳** ✓：`useCompanion` 新增 `typingLine` ✓（事件设置 ✓，**首字节 / 终止事件清掉** ✓），
  `App.vue` 那行灰字显示 **`typingLine || '早空正在输入…'`** ✓。

## 3. 门禁

- `tests/test_slow_reply_notice.py` **3 项** ✓：**慢 → 一条 typing 事件且内容等于语料那句** ✓、
  **不建消息行** ✓（**历史仍只有 user + 一条 assistant** ✓）、**首字节到了就只有那一条** ✓；
  **快回合不说** ✓；**0 = 完全不说** ✓。
- **壳构建** ✓：`shell_build.py` → **22 个 bundle** ✓、`SHELL_BUILD_OK` ✓。
- **浏览器 e2e** ✓（**真 Core + 真 WS + 真浏览器** ✓）：`e2e_ui` **16 步** ✓、
  `e2e_memory` **13 步** ✓——**全过** ✓（**没有页错误** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3521 passed, 9 skipped, 2 warnings in 1047.67s (0:17:27)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3530** ✓（含 9 skipped ✓）；
  **+3 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3518 passed** ✓（P-108 ✓））。

## 4. 边界（这一片**没有**证明的）

- **她不知道为什么慢** ✓：慢可能是「想得久」也可能是「网关慢」 ✓——所以句子是**语料那句通用的
  「等一下」** ✓，**不编原因** ✓。
- **状态行不进历史** ✓：刷新之后**看不到那行字** ✓——它是**当下的解释** ✓，不是消息 ✓。
- **只有主窗/浮窗那一行灰字** ✓：**语音、QQ 渠道没有这条** ✓（各自的表现层 ✓）。
- **e2e 没覆盖「慢」那一格** ✗：离线模型秒回 ✓，所以浏览器旅程里不会出现那行字 ✓；
  **慢路径由 Core 的单测覆盖** ✓（**真机上的实际观感仍未目视** ✗）。
- **10 秒是工程选择** ✓：没有心理学依据 ✓，要改就改环境变量 ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**不会 7×24 秒回 / 回得慢会说明原因** ✓）、
  docs/persona/initiatives.json（**self.busy 语料** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-02** ✓
- 承接：docs/compose/spec/human-pacing-20261015.md（**作息慢回那一半** ✓）
- 存根：core/src/sora/config.py（**阈值** ✓）、core/src/sora/persona/initiatives.py（**台词** ✓）、
  core/src/sora/runtime/runs.py（**看门狗** ✓）、core/src/sora/protocol/messages.py（**事件** ✓）、
  shell/src/composables/useCompanion.ts + shell/src/App.vue（**那行灰字** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-109
