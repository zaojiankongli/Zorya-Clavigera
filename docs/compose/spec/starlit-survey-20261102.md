# 星伴 Starlit 调研（2026-11-02）

- 状态：**调研完成，未改任何代码**。所有「借题」只是候选，实施前各自立项。
- 对象：用户指定的 <https://unclecheng-li.github.io/starlit.com>。
- 方法：官网仓库只含官网与访问统计，应用源码闭源；研究 agent 下载了
  Release v1.0.0-rc.11 的 Android APK，直接核实包内 Python 模块与数据库
  schema。研究材料保留在 `dist/research-starlit/`（gitignored）。
- 引用纪律：结论给包内文件路径或 URL；未核实的集中列在 §5。

## 1. 项目认定

本地优先二次元角色伴侣，Windows/Android 双端，10 个蔚蓝档案角色，当前 RC11。
仓库 <https://github.com/Unclecheng-li/starlit.com> 只含官网（`docs/`）与
Cloudflare 匿名访问统计，应用经 Release 安装器分发（Windows 约 919MB、
Android 约 27.6MB）。Android 用 Chaquopy 内嵌 Python 3.13 后端
（`assets/chaquopy/app.imy`，含 memory/think/state/autonomy 等模块），
前端 WebView，依赖仅 aiohttp+PyYAML；默认模型 DeepSeek 官方 API
（deepseek-v4.1-flash），OpenAI 兼容接口，识图用同一模型；
QQ 经 OneBot/NapCat 接入，支持多角色群聊。

## 2. 记忆设计（APK 内 companion.db schema 与 memory/store/think 模块）

- 每角色一个 SQLite；`memories` 表情节/情绪/语义，带 vec、weight、
  text_hash 去重、root_id/previous_id/version/superseded 版本链、
  source_turn_id 证据。
- `self_fact_records` 状态 candidate/confirmed/conflict/superseded；
  事实仅 confirmed 注入长期身份，确认要求「实际发送正文能支持」
  且排除否定语境。
- `chat_sessions` 存 topic+summary+source_turn_ids；另有
  shared_agreements/anniversaries/diaries。
- 检索纯本地：256 维字符 n-gram blake2b 哈希向量加余弦，recall_top_k=6，
  明确不调 embedding API，无 FTS。
- 会话摘要为确定性摘录，只引用真实消息；撤回/修改后摘要对照现存原文复核；
  日记须全部来源回合可核验才进上下文。
- 遗忘仅见于兴趣图谱（自身兴趣不衰减、「听过」桶快速衰减）；
  memories 表未见衰减或保留策略。

## 3. 拟人化机制（state/bond/schedule/presence/autonomy/act 模块）

- 情绪/关系为持久化状态机，数值+衰减+事件增量；情绪按阈值外化为具体
  说法规则，一轮只露最重一种；UI 只给三档「天气」。
- 等待与重逢行为用约 3.7 万条真实私聊样本校准。
- 角色级睡眠/午睡作息；用户手动在线状态作为主动性乘数。
- 主动消息四档混合随机节奏（1–8 分钟至 12–48 小时），受孤独/焦虑/社交
  电量调制；七层抑制链：免打扰、间隔、冷场计数、电量、LLM「有话可说」、
  送出前复核（引 arXiv:2610.05159「到期不等于授权发送」）、本地 n-gram
  重复拦截；冷场后静默指数增长；每日上限 14，额度仅在实际发送后扣减。
- 活跃会话窗口 25 分钟内自主补话，按气泡计数上限、退避、重开上限、
  「说多了的词」刹车。
- 自主浏览（searx）静默入库、选择性分享，过搜索词模板、SEO 黑名单、
  LLM 终审三道质量关卡。
- 发送层随机延迟、按句子切分多条、表情包分开发、全局发送锁、
  用户插话时旧回复代际中止。
- 恋爱关系为全局单例 JSON，其余角色自动降格朋友。

## 4. 判决

### 值得借鉴（候选，按价值排序）

1. **送出前复核 + 确定性重复检测**：Sora 有配额冷却，缺「发送前按当前
   上下文重判」与确定性重复检测；星伴记录的两次事故（同话题追问二十余条、
   一晚复读六次）证明必要（`autonomy/suppress.pyc`、`heartbeat.pyc`）。
2. **self_fact 确认须发送正文支持并排除否定语境**：与 Reflection
   evidence 纪律同构，可用于断言确认（`memory.pyc`）。
3. **shared_agreements 的 pending→confirmed→followed_up 加 due_at**：
   把主动关心变成可核验的约定跟进（`companion.db`）。
4. **确定性摘要加 source_turn_ids、撤回后复核、日记来源核验后才进
   上下文**（`store.pyc`、`shared_life.pyc`）。
5. **情绪外化规则与「天气」UI**：解决「面板有数值、聊天感受不到」
   （`state.pyc`）。
6. **额度按实际发送扣减；不规则多档节奏；手动在场状态**，
   不猜测用户是否在电脑前（`suppress.pyc`、`presence.pyc`）。

### 应当拒绝

1. 字符哈希向量作主检索：其自认质量不如真 embedding，Sora 已有
   FTS5/sqlite-vec，仅可留作离线降级思路。
2. memories 无保留策略：Sora 保留策略更完整，不引入无界增长。
3. 恋爱状态存 SQLite 之外的 JSON 文件：违反「SQLite 是单机事实库」；
   单例概念可保留，存储必须进库。
4. 自主浏览加外部分享：增加出站连接与内容注入面，与零 Provider 默认
   冲突；三道质量关卡恰证明该管线的垃圾风险。
5. 多角色群聊经济（吃醋冷却、ambient 插话、按成员配额）：与桌面伴侣
   主路径无关。
6. 「被晾越久越委屈焦虑」的状态升级：方向易滑向情感施压；
   Sora 情绪机宜保留关心、去除讨债语义。

## 5. 未验证

- Windows 安装器内部与实际运行行为（只核实了 Android APK）。
- memories 是否存在代码外清理。
- 官网「情节/画像/既定事实」三层说法与代码「画像/情节/情绪」措辞存在
  差异（`docs/index.html` 对比 `memory.pyc`）。

## 6. 本文没有做的

没有改代码、没跑测试、没做产品验收；没有把任何借题变成 ADR 或路线图条目。