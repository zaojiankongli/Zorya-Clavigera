---
feature: qq-style-chat-bubble
status: 已实现——按用户要求改成 QQ 那种：等待时没有加载气泡，回复整段出现；等待提示挪到输入框旁
updated: 2026-10-19
baseline: HEAD 7361656 + 本片改动
sources: 用户原话「我不喜欢那个他回复会加载那种气泡 发了就发了 没发就没发」「学习qq那种的」
---

# 聊天气泡改成 QQ 那种：没有加载气泡，回复整段出现

## 1. 用户要的是什么

原话：「聊天的时候我不喜欢那个他回复会加载那种气泡，发了就发了，没发就没发」，补充：「学习qq那种的」。

原来的实现：她一开始回话，界面就**立一个空气泡**（正文是「…」，下面一行小字「正在输入…」/「正在回应」），
然后文字一个字一个字填进去；失败时那个泡还是空的，只有「未完成」。

QQ 的做法（这次要学的）：**对话里不留占位气泡**，消息说完才出现一个完整气泡；等待时只有输入框旁边
一行很轻的「对方正在输入…」。

## 2. 改了什么

| 位置 | 改动 | 为什么 |
| --- | --- | --- |
| `shell/src/components/ChatPane.vue` | 新增 `visibleMessages`：**仍在流式中的助手行不渲染**；正文只在有内容时渲染；`chat-st` 只剩「已停止 / 未完成」 | 占位气泡就是用户不要的东西；空正文渲染出来也是它 |
| 同上 → `shell/src/App.vue` | 等待提示**挪到对话区最上面、名称下面那一行灰字**：标题「聊聊吧」下面的副标题「此刻，和你」在她打字时变成「早空正在输入…」（`data-testid="conversation-typing"`，`responding` 由 `activeRunId` 推导） | 用户指定：「就在最上面名称下面一行灰字」——QQ 那样的提示在名字底下，不在对话里也不在按钮旁 |
| `shell/src/composables/useCompanion.ts` | 终态 `run_state(error)` → `message.errorText`（P-17 已做）；**历史快照**里的失败消息也用 `describeRunError` 翻译 | 失败轮次必须自己说原因 |
| `core/src/sora/application/conversation.py` | `snapshot()` 把**失败助手消息的 run 错误**带进 payload（只查失败行） | 刷新后失败原因不能丢：原因在 run 上，消息本身是空的 |

## 3. 顺带修掉的一个不一致

失败原因此前只存在于**当次会话**里：刷新历史后，失败轮次只剩「未完成」——因为壳读的是
`core.snapshot`，而原因存在 `runs.error` 上、消息行是空的。现在 `snapshot()` 会把失败那一行的
run 错误带出来，壳再翻译成中文句子。

## 4. 门禁读数

```text
uv run pytest -q -o asyncio_mode=auto ../tests/test_chat_qq_style_bubble.py     # 5 passed（新）
uv run pytest -q -o asyncio_mode=auto ../tests/test_history_carries_run_error.py  # 3 passed（新）
uv run pytest -q -o asyncio_mode=auto ../tests/test_reply_burst.py                 # 旧断言已按新产品行为改写
uv run python scripts/e2e_model_failure.py   # 7 步 MODEL_FAILURE_UI_E2E_OK（断言已按新行为改写）
uv run python scripts/e2e_ui.py              # 12 步 SHELL_UI_E2E_OK
uv run python scripts/e2e_memory.py          # 13 步 SHELL_E2E_OK
uv run python scripts/e2e_appearance.py      # 14 步 APPEARANCE_UI_E2E_OK
uv run ruff check src scripts ../tests ../scripts  # All checks passed
```

全量 pytest 与打包读数见 `progress-consolidation-20261019.md` §1.6。

## 4.5 后续（2026-07-20）：消息时间与日期分隔——真人聊天还有这一层

QQ 聊天里每条消息旁边有**时间**，消息之间还立着**日期分隔条**（今天 / 昨天 / 7月18日）。
没有它们，「昨天那条」只能靠猜。

- 壳给每条消息一个时间：历史消息用 **Core 的 created_at**（真事实），刚到达窗口的消息用
  **到达时刻**（与 Core 创建它相差不到一秒）——两种来源都写进了文档，不含糊。
- 渲染：气泡下面一行小灰字（时间），跨天时插一条居中的日期分隔条。
- e2e 真跑过：读出第一条消息的时间（形如 `14:05`），并断言当天第一条消息带日期分隔条
  （ui 旅程现在 13 步）。
- **过程中抓到一个自己造的回归**：第一版把渲染改成遍历「带日期的行」，而那份行是从**原始消息表**
  算的——于是「流式中的行不渲染」这条（没有加载气泡）被绕回去了。是静态测试发现的
  （断言渲染必须来自**过滤后**的列表），已修：行从过滤后的列表算。

## 4.6 后续（2026-07-20）：每条消息旁有头像——QQ 最显眼的那块

去掉名字标签之后，说话人只靠**左右与颜色**分辨——而 QQ 那张脸是最显眼的一块。

- 每行消息左边（你发的那边在**右边**）加一个小圆头像：她那边是「早」的字标（默认形象是 Live2D，
  没有一张静止图可用），你那边是一个中性的人形标记。
- 布局照 QQ：**她**的消息头像在左、**你的**头像在右（`flex-direction: row-reverse`）。
- e2e 真跑过：断言两侧都有头像标记（ui 旅程现在 **14 步**）。
- **边界**：她的默认形象是 Live2D，这里用的是字标而不是那张脸——真要在气泡旁放她的脸，
  得先有一个能静态渲染的版本（截图或定格帧），那是另一片。

## 5. 诚实边界

- **没有**去掉「逐字出现」这件事本身：现在是「等她说完整段出现」（因为流式中的行根本不渲染），
  但 Core 仍然逐字推送，存储里也是逐字累积的。若以后想保留流式、只去掉占位泡，
  只需要把 `visibleMessages` 的过滤条件收窄。
- 等待期间界面**没有**她的气泡，只有名称下面那行灰字；如果模型要等很久（>60 s 才会超时），
  这段时间的反馈就只有这一行字与陪伴场景里的「正在回应你」。
- 「已停止 / 未完成」两个旧状态词保留：取消与失败仍需要区分，只是失败现在多了原因句。
- e2e 与旧单测里写死旧形状的断言被**改写**（不是删除）：`model-failure.e2e.mjs` 的失败行改为断言
  原因句，`test_reply_burst.py` 改为断言「不再有占位气泡」。改写处都写了为什么。

## 4.5 后续：整块按「真人聊天」再改一轮（2026-07-20）

用户接着说「根据和真人聊天的界面来对我们界面进行改造」。这一轮改的是**气泡本身**：

- **去掉每行上面的名字标签**（「你」/「早空」）。真人聊天里没有这个——谁在说话靠**左右与颜色**
  就知道了；每行顶上一个名字，反而把对话变成了表格。
- 气泡改成 QQ 的形状：**她**在左、浅灰底、**无边框**，尾巴在左下角（`4px 16px 16px 16px`）；
  **你**在右、强调色底、尾巴在右下角（`16px 4px 16px 16px`）。

失败句与「已停止 / 未完成」保留（P-17 的可读性不能为了像 QQ 而丢掉）。
断言见 `tests/test_chat_qq_style_bubble.py::test_the_bubbles_look_like_a_chat_not_a_table`。
