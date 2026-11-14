# AstrBot 改进方案复核（对 GLM 提案的核实与修正）

- 状态：**复核完成，未改任何代码**。本文只做事实核对与取舍判断，
  不新增设计、不替代 ADR。被复核对象是 GLM 提出的「AstrBot 对标 → Sora 改进方案」。
- 方法：把它每一条“Sora 现状”与“Sora 该做”的断言，回到源码/文档里逐条对。
  对得上的留，对不上的修正，会造平行机制的降级或否决。
- 一句话结论：**它的整体判断成立，但有 3 条事实需要修正、2 条建议应当降级或放弃。
  其中「新建 platform_identities 表」与「精力做成 float 参数」两条，
  正好撞上本仓库两条既有的显式设计决定，照做会造平行机制。**

---

## 1. 结论先行

| GLM 的 P1 四条 | 复核结果 |
|---|---|
| ① 把 route_key 升格为协议层一等键 | **部分成立**：route_key 是 SHA-256 摘要（不透明），配置挂不上去；且 `Binding` 是启动时读的配置、不是表。要挂 per-route 配置得先决定「存哪」。 |
| ② 统一入站事件模型进 packages/protocol | **前提不成立**：统一入站模型**已经存在**（`IncomingMessage`），只是**只有 text 一个字段**。真正缺的不是“定义模型”，是“把模型加宽到消息链”。 |
| ③ 平台能力矩阵 + 出站降级链 | **方向对、事实偏乐观**：QQ 适配器**只有文本**（`msg_type=0`），没有 markdown/媒体/流式，所以现在没有“降级链”可封装；有的是分片 + 被动回复上限。 |
| ④ 跨平台身份 `platform_identities` 表 | **应当放弃这一形态**：主体概念已经由 `entities`/`entity_aliases` 拥有，`Binding` 已经承担“这些平台账号就是 owner”。再建一张身份表 = 第二套平行机制。 |

| GLM 的 P3 条目 | 复核结果 |
|---|---|
| prompt 字节稳定化 + 缓存命中率测量 | **完全成立**，且与我上一份调研的 P0-1 是同一件事，可合并立项。 |
| 主动候选拦截原因写入数据库 | **半对**：“提出”的原因已写入数据库；没写入数据库的是“**没提出**”的原因（抑制路径无声返回）。 |
| 精力显式参数化（消耗=基础+字符×系数、每秒恢复） | **应当放弃**：与 `presence/energy.py` 已写死的“三档、绝不 float”设计直接冲突。 |
| 嵌入维度迁移工具 | **已部分存在**（维度探测 + 变更时清缓存重嵌），缺的是“换模型后的一次性迁移”入口。 |
| 召回延迟/条数解耦、幽灵记忆防护 | **未验证**，且我们检索层已有 `NOT EXISTS` 一类的状态过滤，需要单独核过再说。 |

---

## 2. 需要修正的三条事实

### 2.1 route_key 不是可挂配置的键，它是摘要

`core/src/sora/gateway/store.py:15`：

```python
def route_key(key: MessageKey, account_id: str) -> str:
    scope = [key.channel, account_id, key.sender_id, key.conversation_key]
    return hashlib.sha256(json.dumps(scope, ensure_ascii=True).encode("ascii")).hexdigest()
```

它是**不可逆摘要**，用作主键防泄露——设计上是对的（原始 openid 不进主键）。
但“把 per-route 的语气标尺/预算/免打扰/Provider 偏好挂它上面”不成立：
摘要键上挂配置，等于把四元组当外键用，而四元组本身没有被单独存储。

**另外两处事实**：
- `Binding` 是**配置**不是表，且 `desktop-channel-gateway.md:49` 明写
  “Configuration is read once during Core startup. Restart Core to change it.”
  所以 per-route 配置目前无处安放，改一次要重启。
- “已有配置路由雏形可扩展”这句不成立：`Binding` 只有
  `{channel, account_id, sender_id}` 三个字段，没有任何 per-route 策略面。
  真正已有的 per-route 语义只有一条：**会话历史按 route 隔离，
  认知/记忆/人格跨 route 共享**（`desktop-channel-gateway.md:77-78`）。

**修正**：这条应该重述为“**要不要给 route 一个策略面，如果要，它存在哪**”，
是一个待设计的问题，不是一个“升格”动作。

### 2.2 统一入站模型已经存在，缺的是宽度不是定义

`core/src/sora/gateway/config.py:54-66`：

```python
class MessageKey(BaseModel):
    channel: Channel
    sender_id: Identifier
    conversation_key: Identifier
    message_id: Identifier

class IncomingMessage(MessageKey):
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]
```

这就是“统一入站事件模型”。它已经抹平了渠道差异、已经承载幂等键、已经被
QQ 适配器与 loopback 桥共用。**它缺的只有一件事：`text: str` 这个字段太窄。**

而且存储侧早就比入站侧宽：`messages` 表有 `modality`（text/voice/call/image）
与 `media_assets`（对象仓引用，字节不进库，`conversation.py:205`）。
也就是说**下游已经能表达多模态，只有入口是纯文本**。

**修正**：这条不是“定义模型进 packages/protocol”，而是
“**把 `IncomingMessage` 从单段文本加宽成消息链，并让它与既有的
modality/media_assets 对齐**”。这个区别很重要——前者是新建一套类型，
后者是给既有契约加宽度，代价差一个数量级。

顺带一条：`packages/protocol` 现在只有 **8 个文件**，内容是 `envelope.schema.json`
+ `envelope.ts` + fixtures，由 `core/scripts/generate_protocol.py` 从
`sora.protocol.Envelope` 生成。它是**壳↔Core 的 IPC 协议**，
不是 bridge↔Core 的 HTTP 契约。把入站事件模型放进去，要先回答
“它是不是 IPC 协议的一部分”——**这两个协议目前是分开的**，混进去是有代价的决定。

### 2.3 QQ 适配器是纯文本的，所以“降级链”暂时无处封装

`qq_protocol.py` 的发送体只有一种：`{"content": ..., "msg_type": 0, ...}`
（:382-397，注释写明 `msg_type` 不匹配是错误码 22006）。没有 markdown 段、
没有图片/语音段、没有流式。真正已实现的是两件别的事：

- **分片**：`MAX_QQ_TEXT_CHARS = 1500` 是保守值（官方只给错误码，未给字符数，:41-42）；
- **被动回复上限**：单聊 4 次 / 群聊 5 次（:37，已按官方 `message/overview.html` 核对）。

所以 GLM 说“markdown 失败→纯文本重试→被动转主动、媒体切段、流式仅私聊全部
封装在适配器内”——那是 **AstrBot** 的实现，我们这边**一条都还没有**。
它把 AstrBot 的能力写成我们的现状了。

**修正**：能力矩阵不是“把已有降级链搬进契约”，而是**先有第二个平台或第一段
富媒体出站，才需要矩阵**。在那之前它是一张空表。现在值得写的只有一行：
“QQ 出站 = 纯文本 + 1500 分片 + 被动 4/5 次”，而这行已经在协议注释里了。

---

## 3. 应当放弃或降级的两条

### 3.1 `platform_identities` 表 → 放弃这个形态

这是整份提案里风险最高的一条。理由不是“不需要”，是**需要的东西已经有了两个半**：

| 已有机制 | 位置 | 它已经回答了什么 |
|---|---|---|
| `entities` / `entity_aliases` | `store/db.py:1151-1172` | “提到的这个东西是不是同一个实体”，含 `entity_type` / `merged_into` / 生命周期 |
| Entity Registry 规格 | `entity-world-model-v1.md:11-16` | 明写它**拥有**实体 ID、别名、合并、切分和提及解析 |
| `Binding` 白名单 | `gateway/config.py:44-51` | 这几个平台账号就是 owner（跨平台同一人，历史按 route 隔离） |
| 产品/ADR 边界 | `desktop-companion-revival.md:218`、`companion-architecture-v2.md:68` | 首期不做多用户账号；单用户、单一活跃角色 |

`presence/energy.py:16-20` 记着本仓库对这类事的判据：
“A new table would need its own entry in SOURCE_PROPAGATION_RULES or a forgotten
source would leave the row behind (A1), and two of the four fields would then
exist twice —— the **second parallel mechanism** the architecture-evolution
proposal §0 warns against.”

一张新的 `platform_identities` 表就是那个“第二次”。**而且它和产品边界冲突**：
“多用户账号”是首期明确不做的，而身份表的存在意义就是支持多主体。

**真正缺的是一条边，不是一张表**：从 `sender_id` 到 `entity_id` 的链接。
现在 gateway 知道“这个 openid 是 owner”，entity registry 知道“这些人是谁”，
**两者之间没有一条记录说“这个 openid 就是 entity X”**。这可以是一个已有表上的
一列（entities 的来源别名）或 entity_aliases 的一条特殊别名，
而不是一套新的身份系统。**建议立项前先证明这条边不能用既有表表达。**

#### 3.1.1 这条证明做完了：`entity_aliases` **不能**承载这条边（2026-10-31）

上一轮留下的「立项前先证明」，这一轮核完了。结论与预期相反，值得记下来：

```sql
CREATE TABLE entity_aliases (
    alias TEXT PRIMARY KEY,      -- 全局唯一
    entity_id TEXT NOT NULL,
    source_evidence_id TEXT
)
```

四条**读代码得到的事实**：

1. **`alias` 是全局主键，没有作用域列。** 两个渠道给了同名标识
   （或同一个 openid 在两个账号下）就只能有一个胜者，另一条 `INSERT OR IGNORE`
   **静默丢弃**——身份链接会安静地少一条，而不是报错。
2. **这张表的读者是记忆，不是鉴权。** 读它的两处都在认知层：
   `cognition/world.py:87` 的 `candidates_for`（`instr(:q, a.alias) > 0`
   对用户的话做**子串匹配**）与 `cognition/lifecycle.py:404/426`（forget 闭包）。
   把一个 openid 塞进去，它会成为一条能被 `instr` 命中的别名——
   一个纯数字 openid 恰好出现在某句话里就会命中。
3. **`merge()` 会把整张表的 `entity_id` 重指**（`world.py:125`：
   `UPDATE entity_aliases SET entity_id = :to WHERE entity_id = :from`）。
   身份若住在这里，**合并两个记忆实体就会静默地把信使身份搬走**。
   而 `store/db.py:2752-2763` 说明这张表是有源传播规则覆盖的，
   forget 闭包会按 `source_evidence_id` 继续删（`cognition/lifecycle.py:426`）——
   **用户忘记一条记忆，可能顺手删掉一个身份链接**。这是数据层事故，不是设计洁癖。
4. **写入口在错误的层。** `EntityRegistry.upsert`（`world.py:27`）属于
   `ctx.entities`（`app.py:58/892`），是认知层；而 QQ 适配器
   （`gateway/adapters/qq_bot.py`）**没有任何 engine / store 访问**——
   它是纯协议适配器。要让它写 alias，等于把网关接到数据库上，
   破坏 gateway → runs.send 这条唯一的边界。

**结论**：这条边**不该**塞进 `entity_aliases`，也**还不该**新开表。它现在确实
没有消费者——台账上只有 `Binding` 一处，而 `Binding` 已经是 owner 白名单
（`sender_id` → 是否允许入站），它回答的是**准入**不是**身份**。
等第一个真实消费者出现（跨渠道同一人、或"这个 QQ 号就是她认识的那个人"）
再立项；届时正确的形状是**渠道作用域的身份边**（`channel + account_id + sender_id`
→ `entity_id`，可空、可多对一），既不是全局别名，也不是并行身份系统。

**所以这一条从「建议放弃」升级为「已证明不能复用，且暂无消费者 → 搁置」。**

### 3.2 精力参数化 → 放弃

GLM 提议“消耗 = 基础 + 字符数 × 系数，每秒恢复，点名豁免”。
`presence/energy.py` 已经把这件事**做成相反的样子并写明理由**：

```python
# Three bands only, never a float: the shell and the prompt both get a
# word, the same discipline needs §3 uses (a score invites reading a
# dashboard as a mood).
BAND_LOW, BAND_MID, BAND_HIGH = "low", "mid", "high"
```

模块头还写明它**不建表、不写行**，四个资源字段里两个是投影
（`cognitive_energy = companion_needs.rest`）、一个是读别人的账本
（`background_budget` 读 `ActivityBudgetStore.snapshot`），
理由是“两个字段各存两份 = 平行机制”。

改成 float 系数会同时破坏两件事：**外壳与 prompt 拿到的是词不是分数**
（分数会被读成仪表盘），以及“不重复记账”的纪律。
**这一条不建议动**。如果确实觉得精力没有反馈，正确的动作是给**band 之间的
转移**加可观测，而不是把 band 换成数。

---

## 4. 两条半对的，重述后才有价值

### 4.1 “主动候选拦截原因写入数据库”：提出有、没提出没有

`initiative_candidates` 的 DDL 有 `kind / reason / payload / state / expires_at`
（`db.py:1513-1521`），状态流转有 proposed / accepted / rejected / deferred / surfaced。
**“提出来的候选为什么提出”已经全部写入数据库了**，而且 `initiative_speaker.py:379`
还专门写了“她为什么现在说这句：{reason}”上屏（audit G-11）。

没写入数据库的是**另一层**：`maybe_speak()` 在四种情况下直接 `return None`
——时段不允许 / 当日配额用完 / 冷却未过 / 这个小时没有条目
（:443-449 的 docstring 把这四条一一列出）。**这四条是被算出来的、
没有写下来的**。所以“她今天为什么一句话都没说”在系统里查不到。

**重述**：「抑制原因可观测」——不是“给候选加 reason”，而是
“**给 maybe_speak 的四个 return None 分支各写一条可查询记录**”。这是纯增量、
不新建表（可以进既有的事件/观测通道），可以直接排。

### 4.2 “定时任务构造虚拟事件唤醒主 Agent”：决策路径已有，缺的是触发源

GLM 说这是“最值得抄的定时设计——主动性走决策路径而非闹钟”。
**我们已经是这个形状**：`life.py:1090` 的 `decide_initiative` 首行注释就是
“Rule-based initiative: **never auto-send** without shell/user accept”，
四条分支产出 `ask / act / wait / silence` 四种候选（:1102-1122），
然后由 `InitiativeSpeaker` 按配额与冷却决定说不说。**这正是“走决策路径”**。

真正缺的是**触发源的种类**：`ProducerSpec.schedule` 只有
`tick | manual` 两个值（`application/producers.py:43`），
没有 cron、没有具体时刻。所以“每天 09:00 提醒她”这种**由时间点触发的
候选生成**确实没有——但这是加一个 schedule kind，不是搬一套架构。

**重述**：「调度触发源扩展」——给 `ProducerSpec` 增加 at/cron 一类的
触发种类（复用既有 tick 语义与幂等），**不要**引入宿主级调度器 + 虚拟事件总线。

---

## 5. 与我上一份调研的口径差异（如实记录）

1. **star 数不一致**。GLM 记 private_companion 591★、LivingMemory 404★、
   Proactive Chat 493★、表情包管理器 520★、Mnemosyne 261★；
   我这边同轮快照记的是 proactive_chat 351★、self_learning 371★、
   meme_manager 365★、livingmemory 290★、mnemosyne 251★。
   两次抓取时间不同、口径可能不同，**我不认为任何一组是权威**。
   结论是：**不要用 star 数当论据**，只用“这类插件存在且被大量使用”这个定性事实。
2. **“AstrBot 宿主没有向量层”不成立**。它有自己的向量实现
   （`core/db/vec_db/faiss_impl/`）。社区记忆插件自建向量存储的原因是
   **FAISS 层不对外开放给插件**，不是“宿主没有”。这个区别对我们有利：
   我们的 sqlite-vec 是单源事实库里的一个 space，不是另一套存储。
3. **“v5 已转向 chain”超出来源**。RFC #1948 原文写的是
   “如草案通过，预计最早在 4.0 版本推出预览”，且它自述的动因确实是
   “主动回复、MCP、function tools 都需要会话级隔离”。RFC 存在、动因存在
   都成立；“已转向”是外推。
4. **AGPL-3.0 只借设计不抄代码**——这条完全同意，我们已有先例
   （`cognition/fence.py:4` 注明 borrowed from Hermes）。

---

## 6. 复核后的推荐开工顺序

按“事实清楚 + 不撞既有设计 + 门禁风险可控”排：

1. **prompt 字节稳定 + 前缀缓存命中率进 perf 门**（与我上一份的 P0-1 合并）。
   两边独立得出同一结论，且没有 ADR 风险。
2. **抑制原因可观测**（§4.1 重述版）。纯增量，能直接回答“她今天为什么不说话”。
3. **入站模型加宽**（§2.2 重述版）。**在第二个 native adapter 或第一段富媒体
   入站之前做**——注意不是“第二个平台”，因为 loopback 桥今天就能用
   `wechat`/`custom` 两个 channel，那条路已经通了。
4. **调度触发源扩展**（§4.2 重述版）。加 schedule kind，不加调度器。
5. ~~platform_identities 表~~ → 改成立项前先证明“sender_id → entity_id”这条边
   不能用既有 `entities`/`entity_aliases` 表达。
6. ~~精力参数化~~ → 不做；有需要就做 band 转移的可观测。

---

## 7. 本文没有做的

没有改代码、没跑测试、没做产品验收；没有把任何一条变成 ADR 或路线图条目；
没有核实 GLM 提到的具体插件源码（只核对了它在**我们仓库**里的事实断言）；
AstrBot 侧的 star 数与分类以其自身快照为准，本文不采用。
