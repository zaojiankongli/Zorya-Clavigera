# 她的全部发言皆记录：模态无关的发言账本与注册表化模型面（方案，2026-10-11）

状态：**v3 已实现（2026-10-11，U0–U4 全落）**——两级注册 + Hermes 式自举 + 适配器能力声明 + fail-soft 探针 + 发言账本 + 上下文统一收尾；验证见 §9。
修订动因：用户指出 v1 缺顶层（2026-10-11）：「Hermes 最高层有注册表，
声明及使用；万一加触觉传感器或别的大模型，理想状态是先在顶层注册
声明，使用则在适配层（模型面注册表）再注册一次」。
上游：context-unification-20261011（上下文同源）、omni-voice-plan-20261011
（P1/P2 已落地）、用户产品洞察（2026-10-11）：
「人会发语音、打电话、发文字、发图片——既然会发，就要记录；
从注册表到记录的链路要为后续扩展（新模态、换模型）设计。」

## 0. 思路整理（先立骨架，三层从下往上）

这个问题的本质分三层，混在一起谈会乱：

```
┌─ 第三层：呈现/回放（壳按消息流展示文字/音频/图片气泡）      ← 不在本方案
├─ 第二层：发言账本（utterance ledger）——「她说过什么」的     ← 本方案核心
│   单一事实源：一次发言 = 一行，模态是行上的属性，不是分表
├─ 第一层：模型面注册表（capability registry 的推广）          ← 本方案地基
│   「这次发言由哪个模型家族、经哪条通道产生」成为声明式数据
└─ 第零层：上下文同源（context-unification，已在做）           ← 已有方案
    任何模型发言前拿到的「她是谁、记得什么」来自同一装配源
```

**核心判断**：Sora 已有的资产恰好是这三层的雏形——
- 第一层雏形 = `ToolRegistry`（Hermes 化的工具注册表，05fa5a9）+
  `PROVIDER_STATUS`/`model_profiles`；
- 第二层雏形 = `messages` 表（role/content/status/run_id）+ 对象仓
  （`AssetRef`：asset_id/object_key/media_type/sensitivity/加密态）；
- 第零层 = RunController 装配管线（H1/H2 已固定）。
缺的是把「**发言**」从「文本消息」升级为「**带模态与资产引用的发言**」，
并把「谁产生的」从硬编码 if 链变成注册表数据。

## 1. 与你的想法、Hermes 做法的对比（用户点名要）

**你的想法：每类模型一个上下文适配器 + 全链路注册表化**。
- 上下文适配器：上一轮已对比——**倒转**成立（装配器拥有知识、模态只
  选投影），本方案 §3 延续该判定：投影是注册表上的**声明字段**，
  不是每个模型一份代码。
- 注册表直觉：**完全正确且本项目已有先例**——工具面走通了
  （ToolSpec/ToolRegistry），模型面照做就是正解（§2）。

**Hermes 的做法（13 篇 Gateway + 05 注册表 + 21 意图）**：
- 多平台 = 多**入口**（Telegram/Discord/CLI），每个平台一个 adapter，
  **共享同一条 `AIAgent.run_conversation` 核心循环**——「多入口一核」。
  它的 adapter 适配的是**传输**，不是上下文；上下文永远是「会话历史
  + SP」一个来源。
- 对 Sora 的映射：模态（文字/语音/通话/图片）之于 Sora ≈ 平台之于
  Hermes——都是「她与你的接触面」，都应**多入口一核**：入口不同
  （chat 流/voice.speak/realtime WS/未来 vision），核心同一
  （RunController 装配 + 发言账本 + 认知提交）。
- 差异：Hermes 的平台 adapter 不持久化「模型在哪个平台说过什么」的
  统一账本（SessionDB 按平台分会话）；Sora 的产品本体要求**一个她、
  一本账**——这是我们必须自己做而无处抄的部分。

## 2. 第一层：模型面注册表（ModelFaceRegistry）

不是新发明，是既有三块的收敛与推广：

```python
# core/src/sora/capability/faces.py（新）
@dataclass(frozen=True, slots=True)
class ModelFaceSpec:
    id: str                      # "chat-text" | "voice-omni-chat" | "voice-realtime"
                                 # | "tts-chained" | "decision-system-one" | "vision-*"
    family: str                  # adapter 家族：omni_chat / realtime / openai_chat /
                                 # clef / mimo_tts / disabled —— 决定构造哪个适配器
    modality_out: tuple[str, ...]   # ("text",) / ("audio",) / ("text","audio") / ("image",)
    ledger_modality: str         # 该面产生的发言在账本里的模态标记（§3）
    context_projection: str      # 上下文投影名：full / instructions_snapshot /
                                 # style_line / none（第零层的消费端参数）
    requires: dict[str, bool]    # 声明式能力前提（key 齐/探针过），缺则 face 不可用
    settings_keys: tuple[str, ...]  # env/provider-env 键（白名单与设置页由此驱动）
```

- **注册处唯一**：`build_model`/`build_synthesizer`/`build_decision`/
  realtime 工厂全部改为从注册表解析（family → 构造器），`PROFILES`
  与 `PROVIDER_STATUS` 的枚举由注册表派生——现状是四处各自 if 链，
  换模型/加模态要改 N 处，注册表化后改一处。
- **与工具注册表同构但分立**：工具面回答「她能做什么动作」，模型面
  回答「她以什么形态说话」——合并会让审批流（工具）与发言权（模型）
  的边界变糊，不合并。
- 扩展新模态 = 注册一个 face + 一个 adapter 家族 + 一个账本模态枚举值。
  Hermes 的教训（05 篇）：**声明即注册、存在≠可见、check_fn 探针**——
  全部沿用。

## 3. 第二层：发言账本（utterance ledger）

**发言是本体，模态是属性**。落法不是新表，是 messages 的**模态扩展**
（迁移 0041）：

```sql
ALTER TABLE messages ADD COLUMN modality TEXT NOT NULL DEFAULT 'text';
  -- text | voice | call | image | mixed（枚举封闭，新模态=迁移加值）
ALTER TABLE messages ADD COLUMN media_assets TEXT;  -- JSON 数组：[{asset_id,
  -- object_key, media_type, role("speech"|"utterance"|"visual"), duration_ms?}]
ALTER TABLE messages ADD COLUMN produced_by TEXT;   -- ModelFaceSpec.id（她这
  -- 句话由哪个面产生；用户消息恒 "human-input"）
```

- **为什么在 messages 而不是新表**：发言的既有一切语义（会话归属、
  记忆抽取挂钩、H3 清洗、seq、状态机）全部复用；新表 = 第二处真相。
- **字节进对象仓，引用进账本**（既有硬约束）：音频/图片 = AssetRef
  落 `LocalObjectStore`（sensitivity/DPAPI 语义已有），messages 只存
  `asset_id + object_key`。SQLite 是事实库不是字节库——这条不破。
- **每个现有发言路径的记账**（全部走 `insert_message` 加默认值，
  行为零变化的路径不用改代码）：
  | 发言场景 | 记账形态 |
  |---|---|
  | 文本回合（chat/omni chat） | `modality=text`（现状即默认）；omni chat 的音频资产**追加引用**（P1 的 audio_base64 顺手落对象仓——今天它只活在 delta 里，进程重启即丢，这是真缺口） |
  | chained TTS（voice.speak） | 音频资产落仓；**同 message 行追加引用**（她是「把这句台词念了出来」，不是新发言） |
  | Realtime 通话（P2） | `commit_external_exchange` 已落两条消息；补 `modality=call` + 双方音频资产引用（assistant 侧音频 delta 当前只广播不写磁盘——同 P1 的缺口） |
  | 用户语音输入（ASR 后） | `modality=voice`（转写文本照旧进 content；原始音频可选落仓） |
  | 她发图片（未来 vision） | `modality=image`，content=她的图片说明文字，资产=图片——枚举已备，不预建生成器 |

- **记忆抽取不感知模态**：认知管线消费的始终是 content（转写/文字）；
  资产是回放与审计用的旁证。图片的「视觉内容」等 vision face 真接入
  时再议（走受控调用，不旁路）。
- **遗忘传播**：`forget` 已按 evidence/message 链关闭（0037/0038 后
  KNOWN_UNCOVERED_PROPAGATION 清零）；资产引用随消息行清理，对象仓
  内容寻址（content_hash）天然幂等——无账可漏。

## 4. 全链路（把三层串起来回答「万一要扩展呢」）

```
用户发 X（任意模态）→ 入口（chat/voice.speak/WS 帧/未来 vision）
   → 第零层：RunController 装配（同一 persona/记忆/关系/情绪）
   → 第一层：face = registry.resolve(该入口)（不可用→诚实降级或拒绝）
   → 模型发言（text / audio / image bytes）
   → 第二层：发言落账本（modality + produced_by + 资产引用进对象仓）
   → 认知提交（revision 递增 → realtime 会话失效钩子（context-unification P2））
   → 呈现层按账本回放
```

- **换模型** = 改 face 的 settings（或换 family 指向新 adapter）——
  账本/装配/抽取零改动。
- **加模态** = ①face 注册 ②adapter 家族（若新协议）③账本枚举加值
  ④入口接线——四处都是**加法**，无一处改既有路径。
- **扩存储**（Milvus/rustfs posture 不变）：对象仓接口已是唯一入口，
  换实现是加类。

## 5. 实施切片（确认后执行，每片独立验收）

| 片 | 内容 | 验收核心 |
|---|---|---|
| U1 | ModelFaceRegistry + 三处 build 收敛到注册表 | 现有 profile 列表/状态逐字节不变；换模型只动配置 |
| U2 | 迁移 0041（messages 三列）+ insert_message 透传 + 用户语音消息标 voice | 既有消息读面零变化（DEFAULT 兜底）；MIGRATION_IDS 同步 |
| U3 | P1/P2 音频资产落对象仓（omni 终 delta 的 audio、realtime 的 assistant 音频聚合）+ 账本引用 | 重启后音频可回放（今天丢）；sensitivity 走 sensitive 默认 |
| U4 | context-unification 的 P2/P3 收尾（失效钩子 + TTS 风格投影）——已在队列 | 既有方案 §3 |
| U5 | （远期，触发才做）vision face + image 模态记账 | 不预建 |

## 6. 与用户想法的最终对账

- 「每一种/多个模型做一个上下文适配器」→ **采纳其精神，倒转其实现**：
  上下文知识集中在装配器（一处维护 H1/H2/预算），模型面的差异化
  （要什么投影、产生什么模态、记什么账）是注册表上的**声明字段**。
  效果与你要的一致（每个模型得到正确上下文），但不存在 N 份会漂移
  的上下文代码。
- 「从注册表一直到这个地方（记录）」→ **完整采纳**：face 注册表
  （谁在说话）→ 装配投影（说什么之前她是谁）→ 发言账本（说了什么、
  什么模态、资产在哪）→ 认知提交（说完之后她记住了什么）——一条链，
  全部声明式可扩展。
- Hermes 对照 → 多入口一核（Gateway 精髓）+ 声明即注册（05 篇精髓）；
  统一发言账本是 Sora 特有（Hermes 无此产品语义），无处可抄、按
  Sora 硬约束（SQLite 事实库/对象仓字节/记忆归 Core）自设。

## 7. 方案 v2 修订：两级注册（顶层能力目录 + 域注册表）

### 7.1 v1 的缺口（用户指正）

v1 的 ModelFaceRegistry 是**孤立域注册表**：模型面、工具面、未来的
传感器面各自有 registry，但互相不认识——加「触觉传感器」这种**新
类目**时没有统一形状可循，每类都是一次性发明。Hermes 的启示（05 篇）
被 v1 只抄了一半：**声明即注册**抄了，**「一个顶层入口让系统知道
『存在哪些能力类目』」**没抄——Hermes 用 AST 扫描 tools/*.py 顶层
register 实现了它（我们按显式装配纪律改造，不搬 AST）。

### 7.2 两级结构

```
顶层：CapabilityCatalog（能力目录，全系统唯一）
  声明「系统里存在哪些能力类目」：each entry = 类目名 + 域注册表句柄
  + 类目的 spec 类型 + 健康探针。类目今天有三个：
    model_faces（模型面：她以什么形态发言）
    tools（工具面：她能做什么动作——ToolRegistry 直接挂进来）
    sensors（传感器面：触觉/未来的环境输入——本期只立形状，空注册）
  之后加任何新类目（记忆后端、呈现渲染器…）= 向目录 register 一次。

域层：各域自己的 registry（保留全部域语义）
  ToolRegistry（已在）/ ModelFaceRegistry（U1）/
  SensorRegistry（空壳+spec 形状，本期不实现任何传感器）
  域注册表之间不互相 import；顶层只认识「注册表协议」
  （register/resolve/available 三个方法），不认识任何具体 spec。
```

**关键纪律（防第二处真相）**：顶层目录**不承载任何域知识**——它不知道
什么是「工具」什么是「omni」，只知道「有个类目叫 X，句柄是 Y」。
域语义（审批流/上下文投影/探针 TTL）全部留在域注册表。顶层回答
「系统有哪些能力类、各自健康吗」（设置页/诊断面/IPC `capabilities.list`
的单一数据源）；域层回答「这个类目里谁能用、怎么用」。

### 7.3 「注册后再使用，使用在适配层再注册一次」

用户口径的两级映射（以加触觉传感器为例）：

1. **顶层声明**：`catalog.register(SensorCategory)`——系统从此知道
   「有传感器这个类目」；设置页自动出现该类目分区；诊断面自动覆盖。
2. **域内使用**：`sensor_registry.register(TactileSensorSpec)`——
   具体某个传感器（usb-vendor-x）的构造器/采样率/sensitivity 声明在
   域注册表；模型面想消费触觉时，按域注册表 resolve。

加新大模型同理：若只是换 endpoint/模型名 → 域内 face 配置变化，顶层
无感；若是新**家族**（新协议形态，如未来的 video-realtime）→ 域内
注册新 family adapter，顶层仍无感；只有出现**新类目**（如「呈现
渲染器」「记忆后端」独立成域）才动顶层一次。扩展的默认动作发生在
最窄的层。

### 7.4 与 Hermes 的对齐与分岔

- 对齐：声明即注册、存在≠可用（check_fn/可用性探针）、注册表是
  数据不是代码分支。
- 分岔：Hermes 用「AST 扫描 + 进程级可变单例」做自动发现（它是
  开发者工具，装插件是日常）；Sora 是冻结 onedir 的桌面伴侣，
  **显式装配**（`assemble_catalog()` 在 app 启动时一次性构建，
  不可变）——确定性优先，这条在工具注册表切片已判定过，沿用。

### 7.5 对实施切片的修订

U0（新）：CapabilityCatalog + Registry 协议 + 把 ToolRegistry 与
model_faces 挂入 + IPC `capabilities.list`（只读目录视图：类目/数量/
健康）——U1 变为它的第一个消费者。U1–U4 不变，SensorRegistry 只在
U0 立空形状（spec 数据类 + 空注册表），不接任何硬件。

## 8. 方案 v3：用户定标后的最终形态（2026-10-11）

用户三条定标：①第一层注册表**参考 Hermes 去做**；②模型注册面=
**适配器**，适配不同模型并**声明能力**；③每个 face 加 **check_fn**
（环境是否齐全、连接是否通畅），**连接不通不影响整个软件使用**。

### 8.1 顶层按 Hermes 做（Sora 化改造点显式列出）

采纳（逐条对齐 05 篇）：
- **声明即注册**：模块顶层 `registry.register(...)` 即完成手续，
  无中央清单（清单=第二处真相）。
- **进程级单一实例 + `_generation` 版本号**：上层 memo 派生视图。
- **默认拒绝同名覆盖**，`override=True` 显式 opt-in。
- **check_fn 探针 + 30s TTL + 60s 失败宽限**（抖动吸收），探针异常
  =不可用，失败必打 warning。
- **单模块失败 → 降级为少一项，进程照起**（`try/except + warning`）。

Sora 化改造（分岔点，理由在工具切片已判定）：
- **显式 discover 函数替代模块级 import 副作用自举**：Hermes 的
  `discover_builtin_tools()` 在 import model_tools 时跑（AST 扫描 +
  mtime 磁盘缓存）；Sora 冻结 onedir 需要启动确定性——改为
  `discover_capabilities()` 显式调用（AST 扫描保留：扫
  `sora/capability/faces/*.py` 顶层 register，只有真声明的模块被
  import），`assemble_catalog()` 在 app 启动时一次构建、之后不可变。
- **`__slots__` 保留**（Entry 元数据形状写死一处）。

### 8.2 模型面 = 适配器注册表 + 能力声明

```python
FaceEntry(slots):
    face_id            # "omni-chat" / "chat-openai" / "realtime" / "tts-mimo" / ...
    family             # 适配器家族 → 构造器（omni_chat/openai_chat/realtime/mimo_tts/clef/…）
    modalities_out     # 声明：("text",) / ("audio",) / ("text","audio")
    capabilities       # 声明：{"stream": bool, "tools": bool, "interruption": bool, …}
                       # ——不得凭模型名猜（voice-arch 规格纪律），探针/配置证明才算
    context_projection # full / instructions_snapshot / style_line / none
    ledger_modality    # text / voice / call / image
    settings_keys      # 环境键组；check_fn 的环境半边由它派生
    check_fn           # Optional[Callable[[], bool]]：环境齐全 + 连接通畅
    build(settings)    # 家族构造器注入的适配器实例
```

存在（register）→ 可用（check_fn 过）→ 使用（resolve）三层分离，
与工具面同构；`available_faces()` 给设置页/诊断面，探针不过的 face
显示「已配置但不可达」，**软件其余功能照常**。

### 8.3 check_fn 的 fail-soft 契约（用户第 ③ 条的精确化）

- 探针**永远不抛**（异常=False+warning）；带 TTL 缓存（复用
  `_AvailabilityCache` 语义），调用方零成本。
- 探针失败**只影响该 face 的可用性标记**：模型面不可达 → 回落
  （omni→chained 文本、TTS→静音文字、decision→规则兜底——这些回落
  路径全部已存在，零 Provider 纪律的日常形态）；**绝不阻塞启动、
  绝不崩进程、绝不影响其他 face**。
- 连通检查走各家族的最廉价真实调用（如 omni chat 发 1 token 请求、
  realtime 只做 WS 握手不建会话）；「环境齐全」半边纯本地（键存在
  性），不发网络。
- 诊断面（IPC `capabilities.list`）暴露每 face 的
  `{configured, environment_ok, reachable, last_check_at}`——
  「为什么不可用」可回答。

### 8.4 实施切片（v3 终版）

U0 顶层目录 + Hermes 式 discover（AST 扫描 faces/*.py 顶层 register，
显式调用版）+ IPC `capabilities.list`。
U1 模型面适配器注册表：FaceEntry/family 构造器映射/现有三处 build
收敛 + 每 face check_fn（环境半边先行；连通半边 omni/realtime 家族
实现）+ available_faces 诊断。
U2 账本迁移 0041（messages 三列）。
U3 音频资产落仓（P1 终 delta / P2 会话音频）+ 账本引用。
U4 context-unification 收尾（失效钩子 + TTS 风格投影）。

## 9. 实现记录与验证（2026-10-11，U0–U4）

- **U0** `capability/catalog.py`：CapabilityCatalog（类目注册/默认拒绝
  重名/mount 晚挂）+ DomainRegistry 协议（entries/healthy_count/
  diagnostics 三方法，顶层零域知识）+ `discover_capabilities()`（AST
  扫描 faces/*.py 顶层 register，显式调用版；单模块 import 失败降级
  warning）。
- **U1** `capability/faces/registry.py` + `builtin_faces.py`（六个
  face 声明：chat-openai/omni-chat/omni-realtime/tts-mimo/decision-
  clef/chat-offline）+ `assembly.py`（六个 family 构造器绑定现有
  适配器——注册表路由到既有实现，不分叉）。可用性 = 配置齐全 AND
  探针过（复用工具面 `_AvailabilityCache` TTL+宽限；探针异常=不可用
  不上抛）。IPC `capabilities.list`（只读目录视图）；app 装配。
- **U2** 迁移 `0041_utterance_ledger`（messages 三列，DEFAULT 'text'
  兜底，存量读面零变化）；`insert_message`/`complete_run`/
  `MessageRow` 透传 modality/media_assets/produced_by。
- **U3** omni 终 delta 音频经 `_store_utterance_asset` 落对象仓
  （`_UtteranceAssetSink` 包装 LocalObjectStore；vault sealed 返回
  None 降级为纯文本记录——**落不了仓绝不丢消息**）；消息行引用资产、
  modality=voice；`commit_external_exchange` 双行标 call 模态 +
  produced_by（human-input / omni-realtime）。
- **U4** context-unification 收尾：realtime 启动快照进 IPC（§2.1 已
  接线）；revision 失效钩子在泵的交换对提交后触发
  update_context 增量（§2.2）；TTS 风格投影 `_tts_style_line`
  （情绪+关系温度一行紧凑风格，MiMo 走规格 §4 user 消息位，
  `synthesize_styled`；状态读不到时载荷与现状一致）（§2.3）。
- 过程缺陷如实记：①server.py 一次 helper 插入切断了 handle_command
  （函数中间插入造出第二个定义），修复后以 IPC 回归+全量证明完整；
  ②app.py global 声明晚于使用（SyntaxError 于三个 CLI 测试暴露），
  重构为 ctx 前装配+mount 晚挂解决；③测试 double 的流形状与真实
  适配器不一致（首 chunk 应空文本）曾伪装成落仓断言失败。
- Verification：新增 `test_capability_catalog.py` 11 条（AST 发现/
  顶层 register 判定/重名拒绝+override/坏注册表不炸/跨 family 拒绝/
  同 family 刷新/未配置不可用/探针异常隐藏单 face/TTL 缓存/settings
  必需键/装配冒烟）+ `test_omni_voice.py` 扩至 23 条（快照同源前缀/
  落仓引用+modality/无 sink 纯文本幸存/外部交换 call 模态/风格行
  组合与无状态 None/MiMo styled 走 user 槽不动台词）。全量
  **1948/10/3 → 修 doc_claims 计数后 1949 passed**；ruff 全绿；
  协议再生成；handoff §6.112（迁移计数 40）。

## 10. 全面测试记录（2026-10-11 第二批，用户指令「测试不能片面」）

门禁全套（非 pytest 面）：
- acceptance_smoke ACCEPT_SMOKE_OK；eval_all **828 cases 0 failed**
  (EVAL_ALL_OK)；perf_all --quick 8 步 18.1s PERF_ALL_OK；shell_build
  3 bundles OK；e2e 五旅程全过（memory 13 步 / ui 9 / appearance 11 /
  life_project 9 / model_failure 7）。

变异测试（四个关键点，杀死=红、恢复=绿、源码零残留）：
- **M1 System One 阈值 0.6→0.0：初跑存活**——暴露测试真缺陷：
  `test_low_probability_declines_rewrite` 原脚本 [0.3,0.7] 的赢家是
  none 选项，走 none 分支根本没到阈值检查。重写测试（likes 0.3 赢但
  低于阈值）后变异被杀死。教训：**负路径测试的数据要走目标分支**。
- M2 落仓静默跳过（store 恒 None）：`test_omni_turn_persists_audio_asset`
  红。资产持久化有防。
- M3 失效通知静默丢弃（update_context 不调）：**先补测试再变异**——
  泵逻辑内联在 IPC handler 无测试入口，新增 `test_omni_ipc_pump.py`
  三条（快照传入 start/交换对提交+失效触发/无输入转写不提交不通知）
  驱动真实 handle_command；变异后失效测试红。
- M4 TTS 风格行吞掉（恒 None）：`test_tts_style_line_composes...` 红。

过程修复（如实）：泵 fake 初版没镜像 done 事件的完整语义（done 同时
填 `_assistant_done` 与 `_assistant_transcript`），伪装成产品缺陷——
fake 的状态设置必须与真实事件处理器一致。

Verification：全量 **1952/10/3**（+3 泵测试）；ruff 全绿；变异后
`git status` 仅剩测试改动（源码零残留证明）。

## 11. 第二轮跟进（2026-10-11 第三批，用户指令「根据有问题的地方制定计划」）

问题模式（§10 变异批暴露的）：double 语义不一致 → 假阳性。本轮计划
=沿该模式扫新面 double + 对每个可杀死点补变异。

- double 语义核对：泵 fake 的 events() 终止（session_ended 后停）与
  真实一致；critical/capability 测试无新增 double 风险。
- **M5 基线合并去掉**：`test_baseline_merged_into_fact_pipeline` 红
  （H2 核心正确性有防）。
- **M6 文本路径音频字段泄漏**（守卫去掉恒发 audio 字段）：
  `test_text_turn_done_delta_is_unchanged` 红（逐字节不变式有防）。
- **capabilities.list 补测抓到真产品缺陷**：IPC 行为零覆盖，补两条
  （None→unavailable / assembled→目录视图）；首跑即抓到**测试间污染
  形态的产品 bug**——`assemble_catalog()` 二次调用时
  `register_family` 抛 ValueError（同 builder 重装配不允许，但目录
  本设计为可重建）。修法：register_family 幂等（同 builder 刷新、
  不同 builder 同名仍响亮拒绝）。**M7 守卫去掉变异**：
  requires_assembled_catalog 红。

Verification：13+3+23+14 定向绿；全量 **1954/10/3**；ruff 绿；全部
变异恢复后源码改动只剩本批两文件（幂等修复 + 新测试）。
