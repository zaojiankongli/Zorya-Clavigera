---
feature: memory-write-and-voice
status: implemented
updated: 2026-11-21
---

# 记忆写入取真实消息，检索先看相关性（2026-11-21）

## 1. 目标

2026-11-21 的现场读数把两件事摆在一起：记忆库里 20 条情节没有一条读得通，
提示词里每一轮都塞进同一条泛化结论。追下去是同一个形状：**为提示词拼出来的
文本，被当成了对方说的话；而检索把强度和新鲜度当成相关的替代品。**

这一段改两件事：写进记忆的只留对方真正说的字；检索先要求相关，再谈强度。

## 2. 停放的消息按原样进历史

`_deferred_prompt_text` 把停放的多条消息拼成一段带框的文本：

```text
（下面几条是刚才发来的消息；每条前面标了发来的时间，按顺序一起回。）
[11-20 16:49] 我喜欢喝什么
```

这个框随后出现在四个地方：`interaction_evidence.content`、
`memory_events.payload.text`、情节叙述、以及事实抽取的输入。检索查询也用它，
于是「下面几条是刚才发来的消息」成了最强的匹配串——一条世界主张对「哦」也有
0.45 分。

现在停放的消息保留为独立的消息行：模型在历史里按到达顺序读到它们，最后一条
作为本回合的 `user_text`；框架整个删掉。会话现场那一节已经会说「对方连着发了
N 条」和「上一条隔了多久」，时间不必再进用户消息（P-122 量过，把分钟交给
小模型，它会念出来）。

证据、记忆事件、共同故事与事实抽取改用 `spoken`——这一回合答的全部原话，逐条
换行连接。它是同一批字，只是没有框、没有时间戳。

## 3. 检索：相关性先过门

`IndependentMemoryStore.search` 的分数从加数改成乘积：

```text
score = 相关性 × (0.6 + 0.4 × 强度) × (0.5 + 0.5 × 置信度) × (0.5 + 0.5 × 新鲜度)
```

相关性为 0 的条目直接不成为候选。旧公式里强度和新鲜度是加数，一条零字面重合、
强度 2.0 的条目也能拿到 0.5 分；2026-11-21 的现场里，
「伴侣不在家时，宅在家中的人的日常生活构成一类居家生活场景」对「哦」有 0.45 分，
每一轮都进提示词。

成为候选仍要字面证据：整句包含，或中文 bigram 命中一半以上且至少两条。

## 4. 向量只做次序，不做门槛

这个 provider 的余弦不可用于分辨：2026-11-21 用 7 条已存向量对「在吗／哦」实测，
全部落在 0.433 到 0.472，包括一条完全无关的世界主张（0.459）。0.3 的门槛等于
不设门槛，0.45 也一样。

所以向量不参与成为候选，只在字面相关的候选之间做次序微调（`score += 0.02 × 余弦`）。
语义召回要等相似度分布量出来之后再谈；在那之前，字面证据是唯一放行条件。

## 5. 气泡分隔符的第二种写法

模型写分隔符有两种写法：独占一行（`…\n§\n下一句`），或写在下一行开头直接跟正文
（`…\n\n§ 下一句`）。分切只认第一种，第二种的「§」就跟着进了气泡：真实库里
259 条回复有 7 条这样（2026-11-21）。

`_BURST_SPLIT_RE` 现在两种都认，`_BURST_MARKER_RE` 兜底删掉任何残留的标记；
标记前的空行属于断点，不在气泡内容里。

## 6. Provider 状态有一处写入方

`PROVIDER_STATUS` 是运行时（检索门禁、索引门禁）读的字典，
`resolve_provider_status()` 是它唯一的写入方：按当前设置从 `PROVIDER_BASELINE`
重算一遍并原地更新，启动时填一次。

在这之前没有任何地方写它，运行时读到的永远是零 Provider 基线：
embedding provider 按解析结果建好了，向量通路的门禁却一直认为它没配置，
因此无论 `SORA_VECTOR_RETRIEVAL` 怎么设都不工作。

## 7. Verification

- `uv run pytest ../tests/test_reply_burst.py -q`：11 passed（新增「标记在行首」与
  「回复以标记开头」两条）。
- `uv run pytest ../tests/test_deferred_reply.py ../tests/test_text_window.py -q`：
  39 passed（证据行是真实消息、没有框；停放的消息按原样进历史，最后一条是本回合
  `user_text`）。
- `uv run pytest ../tests/test_memory_*.py ../tests/test_forgetting_is_not_deletion.py
  ../tests/test_consolidation_needs_evidence.py ../tests/test_cognitive_commit.py
  ../tests/test_forget_reaches_the_vector_lane.py ../tests/test_memory_system_upgrade.py -q`：
  255 passed。
- `uv run pytest ../tests/test_vector_retrieval_switch.py ../tests/test_provider_status.py -q`：
  10 passed（新增「解析结果写回 PROVIDER_STATUS」）。

现场（独立 data 目录，`beichen/deepseek-v4.1-flash`，`SORA_VECTOR_RETRIEVAL=1`）：

- 连发三条（1.5 秒间隔）后，`memory_events.payload.text` 依次是
  「今天好累啊」「今天好累啊\n刚看了个视频…」「今天好累啊\n刚看了个视频…\n我同事又把活儿甩给我了」，
  没有框、没有时间戳。
- 检索痕迹从 `vector: disabled` 变成 `vector: configured`。
- 对「在吗／哦」，世界作用域从「世界主张 1 条（0.65）」变成 0 条；私有用域只剩
  两条字面命中的旧情节。

## 8. 未做与限制

- 拷贝过来的旧库里那 20 条情节仍然是旧形状（框写进了叙述）。它们不会被改写：
  历史数据保留原样，新数据从这一段之后不再产生这种情节。
- 一回合被取消时，它在取消前写下的证据与记忆事件不会撤回。连发三条会看到
  同一句话按回合数进三次账（`今天好累啊` 出现 3 条记录）。这是下一段的入口：
  记忆写入要跟「这一回合真的答过」对齐。
- 事实抽取仍只有规则表（`extractors.py` 的 `ExtractionPipeline`），98 个会话只
  积累出 1 条用户事实。模型抽取（`StructuredModelClauseStrategy`）要 decision
  provider，当前没配。
- 语义召回没有可用门槛，见第 4 节。