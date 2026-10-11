# 上下文统一：Realtime 会话的伴侣上下文快照与失效（2026-10-11）

状态：[S1] 设计定稿，**属实性核实完成**——待用户确认后实现
触发：用户问题（2026-10-11）「omni tts chat vl 模型上下文相互独立，缺少
人际交流连贯性，是否属实、如何改进」。

## 1. 属实性判定（逐面核实，2026-10-11）

| 模型面 | 上下文来源 | 判定 |
|---|---|---|
| chat（文本） | RunController：persona+nickname+记忆检索+关系+情绪+care+基线+history | **同源良好** |
| omni chat（P1） | 同 chat——同一 RunController 流（P1 设计核心） | **同源良好** |
| decision（System One） | 单问句无会话——分类面本该如此 | **不是问题** |
| vision | **不存在任何适配器**（仅 PROVIDER_STATUS 槽位） | **不是问题（没有接）** |
| TTS（chained） | `synthesize(text)` 纯台词，零上下文 | **部分断裂**：规格 §4 的「风格指令」通道存在但未接；同一句「好。」不随情绪/关系变化 |
| Realtime WS（P2） | `instructions` = **环境变量静态字符串**；`update_context` 端口**零调用者** | **实质断裂（最重）**：WS 里的「她」无 persona/记忆/关系/nickname——与文本聊天里的「她」是两个存在；规格 §2.2「会话启动时取得 context_revision，变化后收到增量」**未实现** |

结论：用户指出的「缺少连贯性」在 **Realtime 会话**上完全属实、最重；
TTS 次之（语气不随状态变化）；chat/omni-chat/decision 不存在该问题。

## 2. 设计（S1）

原则：**不造第二套上下文管线**——一切从 RunController 既有的
`assemble_system_prompt` + `_collect_prompt_context_items` + budget 选择
复用；Realtime 只是把「每轮重建」改为「启动快照 + revision 失效增量」。

### 2.1 Realtime 启动快照（会话即长回合）

`RunController.realtime_context_snapshot()`（新方法，纯读）：
- base = persona 装配（同文本回合：含 nickname）
- items = `_collect_prompt_context_items("")` 全量收集（空问句：检索
  空转，但 persona/关系/情绪/care/基线/agreements 全在场）
- 经 default 预算档选择后 `rendered` 拼接为 instructions
- 同时返回 `memory_revision`（committer 快照或 memory_context_state）
- 这个 rendered 与同刻文本回合的 system prompt **同字节同源**——
  「同一个她」由构造保证

`OmniRealtimeSession.start()` 签名扩展：
`start(instructions: str, context_revision: int)`——instructions 不再
从环境变量读（`SORA_OMNI_REALTIME_INSTRUCTIONS` 保留为**追加覆盖**，
向后兼容）；IPC `voice.omni.start` 在启动时调快照方法传入。

### 2.2 revision 失效增量（update_context 的第一个消费者）

装配点：`app.py` 心跳已持有 committer；给 `RunController` 挂一个
**realtime 失效钩子**——在 `_commit_user_turn` 成功后（revision 必然
递增处）检查活跃 realtime 会话的 `context_revision`，落后则调
`session.update_context(delta)`，delta 内容 = 快照方法重跑的
**diff 说明**（成本考量：不传全量重渲染，传「自会话开始以来记忆/关系
发生了变化，以下是当前要点」的紧凑摘要）。

诚实边界：OpenAI Realtime 的 instructions 在会话中**不可变**（协议
限制），增量走 `conversation.item.create` system 消息（P2 已实现的
`update_context` 通道）——语义是「补充通知」而非「重写人设」，这与
规格「不支持的 provider 重建会话」相比是更轻的正确解；真需要硬失效
（persona 版本升级）时 close+restart 走快照重建，本片不做自动重建。

### 2.3 TTS 语气上下文（chained 模式的最小接法）

MiMo TTS 的规格通道是「可选 user 消息承载语音风格指令」。最小接法：
`voice.speak` 的 IPC 处理器在合成前查**情绪状态**（AppraisalEmotionStore
当前 mood）与**关系温度**（SelfRelationshipStore），拼一行紧凑风格指令
（如「此刻情绪：平静偏暖；关系：亲近」）作为 TTS 的 user 消息传入。
不进记忆、不进检索、不改变台词本身（optimize_text=false 的纪律不变）。
情绪/关系读不到（None/未装配）时行为与现状逐字节一致。

### 2.4 vision 的诚实记录

vision 无适配器，不在本片范围；将来接入时**必须**走 11.x 的受控调用
路径（进 RunController 语义，不旁路）——写进 spec 防走偏。

## 3. 测试与验收（S2 计划）

- 快照同源测试：同一 fixture 下 `realtime_context_snapshot().rendered`
  与同刻文本回合的 system 逐字节相等（persona 部分至少前缀相等 +
  items 集合相等）。
- 失效钩子测试：快照后一次 `forget_assertion`（revision 递增）→
  钩子触发 `update_context`（mock session 断言收到调用）；revision
  未变不触发。
- TTS 风格测试：情绪 store 有值时 voice.speak 载荷带风格 user 消息；
  无值时载荷与现状一致。
- 回归：全量 pytest；P2 既有 16 测试零改动通过（start 新参数有默认值）。

## 4. 明确不做

- 会话中 instructions 热替换（协议不支持，走 §2.2 的增量通道）。
- 自动 close+restart 重建（触发条件未定，留 F1 后评估）。
- vision 适配器（不存在的东西不预建）。
