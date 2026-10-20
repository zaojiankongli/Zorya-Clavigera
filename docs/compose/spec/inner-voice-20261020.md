---
feature: inner-voice-private-self
status: 已实现（P-33）
updated: 2026-07-20
---

# 她的心里话：有里，也有面（P-33）

## 1. 这一片补的是哪块砖

上一片（P-32「把她当成一个真实的人来设计」）把**界面怎么转述她**改了；这一片改的是
**她自己的里面**：她的私密空间。

规格（inner-life-private-self-v1）早就写好了：她有「未完成的想法、创作冲动、尚未准备
分享的偏好」，用户「可以要求查看私密自我」，分享要走 relevance / timing /
share_policy / privacy / user_burden / truthfulness 六道检查。Core 里也确实有
inner_thoughts 这张表和分享决定。

但量出来的结果是：**有表、有决定、没有人。**

## 2. 量到的两件事

### 2.1 方向反了：用户的话被存成她的心事

捕捉私密话术的调用点（runtime/runs.py）一直传的是**用户的消息**：

- 用户说「我先记一下：周三要交报告」→ 落进 inner_thoughts，kind=draft；
- 表是**她的**私密空间（规格 §3：她自己的草稿、未成熟的想法）。

这正是规格 §9 点名的失败模式：「**私密空间成为隐藏用户事实的后门**」。而捕捉函数
自己的 docstring 写的是「companion-side content」——**意图与调用点相反**，代码里
那句「reserved for future companion-generated thoughts」也说明这一直是没接上的预留。

### 2.2 有里没有面：分享是「只写不读」的动作

路线图 §11.6 的「缺陷十四」早就量过并写下了后果：

> 记录同意的链路是通的、**读的一侧不存在**，于是「分享」是**只写不读**的动作，
> 用户决定被忠实记录却不改变任何行为，且分享后内容从他唯一视图里消失。
> **「门锁着」和「门锁着、而且屋里没人」是两件事。**

inner.list 只读未分享的那一半（list_private），public_export 在生产树里**零调用者**
（只有定义行），壳里 inner.* 零命中。于是她答应了要说给你听，那条路是断的。

## 3. 做了什么

### 3.1 Core

| 位置 | 改动 |
| --- | --- |
| inner/inner_life.py | 捕捉改名为 capture_private_thought，**只认她的话**，并只取**那一句**（一行心事，不是一整段回话） |
| inner/inner_life.py | 新增 list_shared：她放出来的那些。**它经过 public_export 那道闸**（唯一出口），候选查询**不读 content 列**，正文由闸给 |
| runtime/runs.py | 用户回合不再往她的私密空间写（统一提交与旧式写入**两条路都删**）；她的回话说完之后才捕捉 |
| ipc/handlers/inner.py | inner.list 一次给两半（thoughts / shared）；share / hide 也回带两半，界面不需要再问一次 |

### 3.2 壳

- 新卡 **「她心里的话」**（components/InnerThoughtsCard.vue）：收起时一行
  「她有 N 句还没说的」；展开后分两段——**「她还没说的」**（每条一个「告诉我」）与
  **「她告诉你的」**（每条一个「收回」）。
- **她没话说的时候这张卡不出现**：安静是正常态，不是等内容的空面板。
- 界面**不拥有**任何一条心事：两份名单都来自 Core 的 inner.list；她说完一句话就重读
  一次（她在同一口气里说了什么，卡就出现在同一口气里）。

### 3.3 隐私边界没有松

- list_shared 走 public_export：仍然是**唯一**出口，仍然要求「visibility=shared」
  **且**最新决定是 share；分享后再收回（share → hide → 后悔）**重新封上**。
- 私密内容**不默认倾倒**：卡片默认收起，用户点开才看得见（规格 §4 允许用户要求查看）。
- 提醒层/人格层仍然读不到私密内容：读 content 的地方仍然只有 inner 层（静态门
  tests/test_inner_privacy.py 继续守这条）。

## 4. 门禁

**tests/test_inner_her_voice.py（7 项）**：

1. 她的话带话术 → 那一句进她的私密空间（**两条写入路径各验一遍**：统一提交 /
   旧式逐条写入——生产走前者，只验一条会漏掉另一条）；
2. **用户**说同样的话 → 什么都不进（同样两条路径）；
3. 捕捉给的是**一行**，不是整段回话；
4. 分享过的心事读得到；再收回一次重新封上；
5. inner.list 一次给两半。

**变异反打**（这一片自己踩到的坑）：第一版测试**变异存活**——因为测试台没装
committer，走的是旧式路径，而变异打在统一提交那条路上；补上 cognition/committer
之后又发现旧式路径缺 cognition store 会让回合**早夭**，断言于是**空过**（vacuous）。
修法两条：两条路都装上 cognition+committer，并在断言前**先读她真的说过了那句**
（_assistant_replies），让「什么都没存」不可能是「回合没跑成」的别名。
再变异：两条路各杀一次（2 failed），复原后 7 passed。

**tests/test_inner_surface.py（5 项）**：壳侧静态——卡片读的是 Core 的两份名单、
两个动作不多不少、她没话说时卡不出现、卡片上不出现系统口吻、App 真的挂了它。

**浏览器旅程**：ui.e2e.mjs 16 步（新增「她的私密空间在真 WebSocket 上回答两份名单，
且她没话说时界面不出声」）。

## 5. 边界（这一片**没有**做什么）

- **她的内心生活仍然稀薄**：捕捉靠话术（「我先记一下 / 先不说 / 心里想 / 默默记下」），
  她平时不会天天说这些，所以这张卡多半是空的。规格 §2 那一整套
  （private_focus / curiosity_queue / creative_impulse …）**没有**建。
- **分享后不会自动变成一句聊天里的她**：她答应告诉你之后，内容出现在卡片里，
  **不会**作为一条新的消息出现在对话中（那是另一片：把 inner 的出口接到会话）。
- **没有删除**：Core 有 forget 传播（源被遗忘时内容被清空并封存），但界面没有
  「删掉这一句」——Core 没有这条命令，界面不发明。
- **没有「她主动想说」**：分享的触发仍是用户点「告诉我」；规格 §6 的
  propose_share / accept-reject_share 那一半还没建。

## 6. 来源

- 路线图：docs/spec/sora-overall-plan.md §11.9 增量（2026-07-20）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-33
- 交接：docs/compose/spec/handoff-20260922-perf-polish.md §6.228
- 前一片：person-voice-surfaces-20261020.md（P-32）
