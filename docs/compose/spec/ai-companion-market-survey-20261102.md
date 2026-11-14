# AI 伴侣项目全景调研（2026-11-02）

- 状态：**调研完成，未改任何代码**。本文不是 ADR 变更，也不是产品验收；
  所有「借题」只是候选，实施前必须各自立项、走 ADR 与切片流程。
- 目的：回答「市面 AI 伴侣项目在拟人化与记忆两个维度上各有什么机制，
  哪些是一个本地优先 Windows 桌面伴侣值得借鉴的」。
- 与既有调研的分工：AstrBot 框架与插件生态见
  `new-architecture-and-astrbot-survey-20261031.md` 与
  `astrbot-proposal-review-20261031.md`；Hermes 见
  `hermes-borrowing-survey-20261010.md`；SoulLink 情绪引擎见
  `soullink-emotion-engine-research-20260926.md`；Mem0/Zep/Letta/A-MEM
  论文证据见 20261031 调研 §1。本文不重复这些，只覆盖「伴侣产品/项目」本身。
- 引用纪律：外部结论一律给 URL；抓不到一手材料的标「未验证」。

---

## 1. 开源桌面/角色伴侣

### 1.1 SillyTavern（角色扮演前端）

拟人化靠角色卡 + 表情立绘 + TTS 扩展，无内建情绪状态机。
记忆是本次调研中最完整的**触发式**体系：

- World Info/Lorebook 按关键词/正则/向量三种策略激活条目，支持递归扫描、
  token 预算、按深度插入，以及 Timed Effects：sticky（持续 N 条消息）、
  cooldown（冷却）、delay（延迟）
  （<https://docs.sillytavern.app/usage/core-concepts/worldinfo/>）。
- Vector Storage 扩展做语义召回，并可反向激活世界书条目；
  Summarize 扩展做摘要压缩；社区 MemoryBooks 把 AI 生成的 JSON 场景摘要
  写回 lorebook（<https://github.com/aikohanasaki/SillyTavern-MemoryBooks>）。

### 1.2 RisuAI

跨平台角色聊天，Lorebook + HypaMemoryV2/V3（旧对话压缩为长期摘要）+
SupaMemory（上下文管理）（<https://github.com/kwaroran/Risuai>）。
无情绪/作息建模。

### 1.3 Open-LLM-VTuber

Python，语音驱动 Live2D，免提打断（VAD 三态状态机）、屏幕/摄像头感知、
桌宠穿透置顶、内心想法展示、AI 主动说话、情绪映射表情；可全本地运行。
记忆仅聊天记录持久化与续聊，README 曾移除记忆模块
（<https://github.com/Open-LLM-VTuber/Open-LLM-VTuber>；细节未验证）。

### 1.4 Project AIRI（约 5 万星）

Electron 桌宠，Live2D/VRM、实时语音、Minecraft/Factorio 陪玩、30+ Provider。
记忆用浏览器内 DuckDB WASM/pglite，pgvector 在开发中，多项标注 WIP
（<https://airi.moeru.ai/docs/zh-Hans/docs/overview/>）。

### 1.5 Soul-of-Waifu（Windows，GPLv3，与本项目形态最接近）

<https://github.com/jofizcd/Soul-of-Waifu>

- 多巴胺/皮质醇/催产素/疲劳四参数驱动情绪；屏幕事件触发主动对话，
  无聊与疲倦随时间积累；28 类情绪联动 Live2D 表情；全双工语音可打断。
- 记忆四层：心理层、关系档案、情景主题档案（本地嵌入检索）、
  第一人称私人日记，由后台代理持续重写。
- 带情绪衰减、**矛盾自愈**（检测新回复与历史事实冲突后覆盖并记录修正日志）、
  去重合并、原子写入。

### 1.6 Persisto Mate（本地运行）

<https://github.com/m-rui001/Persisto-Mate>

- Plutchik 八情绪 + 对手过程、PAD 心境均值回归、五驱力；无聊由新颖度派生。
- **生物钟从用户真实出现时间学习**（24 相位 bin），rest 驱力学出睡眠谷，
  约 90 分钟做梦周期从白天记忆拼梦；关机后闭式推进状态且明确区分
  「被关停」与「睡眠」。
- 记忆由模型自主调用 remember/ponder 写入，按 **ACT-R 衰减**：
  随真实时间减弱、成功提取加固、情绪强烈衰减更慢，每次醒来 consolidate()。

### 1.7 kimjammer/Neuro（Neuro-sama 复刻）

<https://github.com/kimjammer/Neuro>

模块化 prompt 注入按优先级组成工作记忆；长期记忆可手动添加 + 对话中
自动生成，跨重启持久化；prompter 综合静默时长等信号决定主动发言；
无显式情绪建模。

### 1.8 其余（记录定位，细节未验证）

- Amica：VRM 网页伴侣，情绪标签驱动表情，2025 年 7 月起停止提交
  （<https://github.com/semperai/amica>）。
- ChatdollKit：Unity SDK（口型/眨眼/打断）
  （<https://github.com/uezo/ChatdollKit>）。
- ElizaOS：角色 agent 框架，character file 定义人格，记忆走数据库 + 嵌入
  RAG（SQLite/PGLite/Postgres），偏社交平台机器人，桌面拟人化弱
  （<https://github.com/elizaOS/eliza>）。
- 新兴项目：Miru（可审计 Markdown 记忆 + 屏幕感知）、Aura（Android，
  情绪状态机 + 关系深化）、companion-emergence（夜间做梦 + 赫布记忆），
  见清单 <https://github.com/DasterProkio/awesome-ai-companion>（细节未验证）。

## 2. 商业产品（公开资料）

- **Character.AI**：2026 年重建记忆系统——故事记忆（自由文本，受保护
  不被压缩）、固定消息、自动捕获的「事实」（按人设/角色/配角分类，付费）、
  旧聊天后台自动压缩、记忆用量进度条
  （<https://blog.character.ai/helping-characters-remember-what-matters-most/>、
  <https://unifuncs.com/s/yD7MFjiZ>）。无公开情绪/作息机制。
- **Replika**：可编辑的分类记忆库（人物/目标等）、自动日记（每日聊天摘要）、
  主动问候与「回响」（数周后主动重提旧话题）、游戏化经验值
  （<https://www.woshipm.com/ai/4347941.html>、
  <https://aicompanionguides.com/blog/replika-review/>）。
  2025 底模型更新后用户大量反馈记忆断裂。
- **Talkie/星野**（MiniMax）：重说/回溯/记忆重启/事件簿、卡牌抽卡游戏化；
  主动消息仅 App 内可见；记忆技术细节无一手公开资料，未验证
  （<https://blog.csdn.net/sinat_37574187/article/details/134658389>）。
- **Grok Ani**：好感度 -10~+15 分五等级，逐句加减分，等级解锁服装/模式；
  3D 形象 + 语音。记忆机制无官方说明，未验证；2026 年 Companion Mode
  已下线（<https://m.aitntnews.com/newDetail.html?newId=17017>、
  <https://aiinsightsnews.net/grok-ani-gone-what-happened/>）。
- **Gatebox**：全息投影「妻子」，作息型主动性（叫起床/迎回家/晚安短信）、
  传感器感知存在、记住领养纪念日；初代 2020 年停服导致角色消失
  （<https://shenzhenware.com/articles/12590>）。记忆为脚本化，无 LLM 检索。

## 3. 对照本项目的缺口清单（按价值排序）

本项目已有：结构化断言 + salience、FTS5/可选 sqlite-vec 检索、
Reflection 带 evidence、情绪/关系/精力状态机、主动性候选 + 配额 + 冷却、
零 Provider 默认、Live2D 渲染端口、时间点到期提醒（prospective_intentions）。

1. **记忆强度衰减与提取加固**（Persisto Mate 的 ACT-R 形态）：
   缺「随真实时间衰减、被成功引用则加固、情绪加权」的动态强度。
   纯 SQLite 数值更新，零 Provider 也能运行，直接改善长期检索排序。
2. **学习式作息与睡眠巩固**（Persisto Mate/Gatebox）：
   从本机交互时间戳学习用户活跃相位，精力状态机据此驱动清醒/困倦，
   空闲谷执行记忆巩固（合并/降权）。单机时间戳即可，无需联网；
   「关机不等于睡眠」的诚实语义与本项目 disabled 语音纪律一致。
3. **触发式世界书 + sticky/cooldown/delay**（SillyTavern）：
   检索靠查询驱动，缺「对话内容被动触发条目」通道与条目级持续/冷却语义。
   FTS5 关键词匹配即可实现确定性触发，与主动性的配额冷却机制同构。
4. **矛盾自愈与修正日志**（Soul-of-Waifu）：
   断言库遇新证据与旧事实冲突时自动替代并保留修正链。
   本项目 evidence 纪律天然支持，补齐后长期记忆可信度显著提升。
5. **主动回响**（Replika）：
   从记忆候选中挑「数周前提过的未闭环话题」生成主动消息，
   作为现有候选 + 配额体系的新候选源；本地查询即可选题。
6. **第一人称日记作为可见产物**（Replika/Soul-of-Waifu）：
   把带 evidence 的 Reflection 定期汇编为用户可读日记，
   增强「被记住」的感知；纯本地渲染，private inner 不外传的边界已有。

## 4. 明确不借

- 抽卡/经验值等游戏化付费机制（Talkie/Grok Ani）：与单机诚实状态的产品
  语义冲突，分数会被读成仪表盘（同 `presence/energy.py` 的三档纪律）。
- 后台代理持续重写全部记忆（Soul-of-Waifu）：写者必须单线程、
  改写必须带 evidence 与修正链，不允许无审计的持续重写。
- 浏览器内嵌数据库（AIRI 的 DuckDB WASM/pglite）：本项目 SQLite
  是单机事实库，记忆形态已由 ADR 决定。

## 5. 本文没有做的

没有改代码、没跑测试、没做产品验收；没有把任何借题变成 ADR 或路线图条目；
标「未验证」的项目细节未取到一手材料，只作为线索。