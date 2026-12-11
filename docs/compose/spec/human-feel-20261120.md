# 活人感：从提示词之外补齐现场、记忆、节奏与示例（2026-11-20）

## 1. 目标

「回复不像人」不能只靠加提示词解决。提示词决定措辞，决定不了她为什么说、
凭什么说、什么时候说。这一片补齐四件提示词之外的事：

- 她知道自己正处在对话的什么位置（连着几条没接、上一条隔了多久）；
- 她记着还没定下来的事，并且能自己提起一次；
- 记忆检索把置信度算进排序，用户亲口说的排在视频总结前面；
- 停顿会自己回来，几秒之内接上，而不是挂在队列里等 30 秒的补投。

## 2. 会话现场

新增提示词贡献者 `session.context`（`sora.runtime.contributors.session_context`），
`PromptAssemblySpec` 排 `order=12`、`priority=42`、`section="session"`，
`stability="volatile"`、`audience_scope="public"`。预算单独一节 `session: 128`，
免得它跟人格装饰抢同一份。

它读三样：本会话最近的消息、`TurnScope`（本回合自己写进去的消息 id）、注入的时钟。
产出三种形状：

- 第一句：「这一段对话：这是你们这个会话的第一句。」
- 连着几条没接：「对方连着发了 N 条还没等到回复。先接住最后那条。」
- 普通接续：「上一条是对方说的，几个小时前。接着聊就行，不用重新开场。」

时间只给分档（刚刚 / 刚才那一会儿 / 几个小时前 / 半天前），不给时刻：P-122
量过，把分钟交给小模型，它会念出来。

回合身份用 `sora.runtime.turn_scope` 的 contextvar 传递，`_run_stream` 进出时
设置与还原。用 contextvar 不用控制器字段：不同会话的回合会并发，实例字段会被
后开始的回合覆盖。

## 3. 未完成话题

`ProspectiveStore` 增加 `open_intentions(limit)`：只读 `status='open'` 且
`followed_up_at IS NULL` 的行，按记下的时间从近到远。它与 `propose` 互补——
`propose` 只在对方这句话里出现 cue 时才开口，一条约定如果对方一直不提，就永远
不会被接回来。

新增贡献者 `intentions.open_loops`（`order=81`、`priority=52`、`section="intentions"`），
最多三条，每条带「今天说的 / 昨天说的 / N 天前说的 / N 周前说的」，并写明
「可以自然地问一句，问过就算了，别追着问」。

## 4. 记忆排序

`IndependentMemoryStore.search` 的分数由相关性主导：

```
score = 相关性 * (0.6 + 0.4 * 强度) * (0.5 + 0.5 * 置信度) * (0.5 + 0.5 * 时间衰减)
```

相关性为 0 的条目不是候选：强度和新鲜度只在相关条目之间排序。视频总结写进来的
条目是 0.5，用户亲口说的是 1.0，相关性相同时后者排在前面。低于 1.0 的条目在
`reasons` 里带 `confidence`，检索痕迹里看得出为什么排在后面。

## 5. 停顿会自己回来

`ReplyPacing` 增加 `beat_s(seed)`：停一拍的时长落在 1 到 4 秒之间，由消息自身
决定、可复现，与「停不停」用不同的 salt。`RunController` 在 dawdle 停放后起一个
`_deliver_after_beat` 任务，等这一拍过去再补投。

没有这一步，停一拍的消息要等 30 秒一轮的补投泵；在 QQ 版面上，30 秒之后才回
等于没回。

## 6. 说话的样子

新增 `PERSONA_EXEMPLARS_TEXT` 与贡献者 `persona.exemplars`（`order=11`、
`priority=41`、`section="persona"`）：三段短对话，覆盖接情绪、被催、聊剧。
只给 `conversation-v2`；`conversation-v1` 是回滚基线，保持原样。

示例排在输出规则前面：规则给的是禁令，示例给的是形状。

## 7. 盲评素材

`core/scripts/persona_blind_review.py` 把真实消息配对成「对方说的 / 她的回复 /
对方下一句」，附四类问题（客服腔、急着给建议、总结腔）的关键词命中，输出 JSON
供人工打分。脚本不做判定：`persona/dialogue_eval.py` 只查结构，自然度只能人看。

## 8. Verification

- `uv run pytest ../tests/test_session_context.py -q`：5 passed（第一句、本回合
  自己的消息不算历史、连发计数、时间只给分档、无回合身份时不贡献）。
- `uv run pytest ../tests/test_open_loops.py -q`：5 passed（未完成约定带年龄、
  跟进过的不再提、已完成的不提、最多三条、没有 store 时不贡献）。
- `uv run pytest ../tests/test_reply_pacing.py ../tests/test_reply_hold.py -q`：
  23 passed（新增「停一拍自己回来」，等一拍过去后消息被接回并答完）。
- `uv run pytest ../tests/test_memory_contract_independent.py -q`：2 passed
  （新增置信度打破平手：同文本重合时 1.0 排在 0.5 前面）。
- `uv run pytest ../tests/test_prompt_registry.py ../tests/test_prompt_context.py
  ../tests/test_prompt_stability.py ../tests/test_persona_rules_generation.py
  ../tests/test_persona_dialogue_eval.py -q`：59 passed。
- `uv run pytest ../tests/test_cognitive_commit.py -q`：20 passed（175 与 210
  两档 stress 下事实仍入选、引文仍能落地）。
- `uv run --project . python -m pytest -c pyproject.toml -q ../tests`：
  5421 passed，9 skipped。
- `uv run ruff check src ../tests scripts`：All checks passed；
  `scripts/lint_scripts.py` 通过；`scripts/doc_claims.py` 通过。

## 9. 现场读数

- 启动脚本 `SORA_PACING` 从 `off` 改成 `human`；Core 日志确认
  `reply pacing holds=True`、`text window s=2.5`。
- 真实会话 `beichen/deepseek-v4.1-flash`（Magpie，`http://127.0.0.1:3425/v1`）：
  「今天好累啊」→「嗯，累成这样就别硬撑了。」
- 盲评素材脚本在真实库上跑出 70 个回合，关键词命中 0 条。

## 10. 未做与限制

- 「像不像人」只有人能判，这一片只把素材与计数器准备好，没有做人工盲评。
- 主动性没有打开：`SORA_AUTONOMY_ENABLED` 仍是关，主动消息只走已有的引导路径。
- 会话现场只读最近 8 条与一次分档，看不出「对方正在打字」「对方离开了」这类状态。
- 未完成话题只从 `prospective_intentions` 读，日记与反思里的未完成线索还没接。
