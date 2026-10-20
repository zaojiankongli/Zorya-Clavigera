---
feature: person-voice-surfaces
status: 已实现（P-32）
updated: 2026-07-20
---

# 界面上关于她的话，用她自己的说法（P-32）

## 1. 这次的指令

用户说：**「把她当成一个真实的人来设计」**。

这句话不能落成一句口号，所以先把它翻译成一条可验收的判断：

> **界面上任何一句关于早空的话，要么是她自己说的，要么是系统转述的事实；
> 不许出现系统用自己的口吻在替她说话。**

「像真人」不是把字换成可爱的说法，而是**谁在说话**：一个真人不会让人读到自己
心情的「档位」，也不会让人读到自己什么时候能被打扰的「闸门」。系统可以转述
事实（她今天做了什么、她的项目到哪一步），但**关于她的内心与状态，句子必须
是她的**。

## 2. 量到的四件事（2026-07-20 读界面）

### 2.1 她自己的话本来就在壳手里，被丢掉了

Core 早就为八个调节信号写了**她自己的句子**
（sora.presence.needs_vocab.NEED_LINES），并随生活快照下发
（needs.significant_lines）。生命卡收到之后**没有渲染**，改印了背后的档位：

- 用户看到的：她近期在意：连接偏高
- 她本来会说的：她最近很想和人交流

模型提示里用的就是后者（runtime/contributors.py 的 needs_signal 块），所以
**她对自己怎么说话是对的，对用户怎么说话是错的**。

### 2.2 「她的一天」记的是她自己的活，却写成第三人称

life_day_events 的行由成功步骤在同一事务里写下，标题是「她今天」，内容却是
「把「X」往前推了一步：…」——同一屏里，标题说「她」，句子说的是「某系统观察
到某人」。事实没错，人称错了。

### 2.3 提议面板把 Core 的机器讲给用户听

原文：「提议由 Core 的闸门决定何时出现：安静时段、冷却和每日预算都在 Core 判断，
不由页面决定。」——这是运维说明，不是同伴说的话；而且被拦下的理由直接印原始
代码（quiet_hours / daily_budget / cooldown）。

### 2.4 反思队列管自己的词

「有 N 条待确认的观察」「凭 N 条来源 · 尚未确认」。

## 3. 做了什么

### 3.1 Core

| 位置 | 改动 | 为什么 |
| --- | --- | --- |
| presence/needs_vocab.py | 补上 curiosity/low、expression/low 两条句子 | 八个信号 × 两个档位原本缺两句，卡片会退回到印标签（见 §4） |
| application/activity_execution.py | 步骤完成的当天记录改成**第一人称**（我把「X」往前推了一步：…） | 事实不变，只换说话的人；她的活她自己记 |
| presence/life_day.py | 模块说明补上「用自己的声音写」这一条 | 表的纪律要写下来，否则下一个人会把它改回第三人称 |
| persona/assembly.py | 提示里的两个槽位改成「你告诉过我的事」「我们之间还没定下的」 | 提示是她读到的第一段文字，不该用仓库给槽位起的名字 |
| application/life.py | INITIATIVE_REASONS 从注释变成**代码**（闭合集合，构造时校验） | 壳要给人话，就必须能对照 Core 的全集 |

### 3.2 壳

| 位置 | 改动 |
| --- | --- |
| components/CompanionLifeCard.vue | 渲染 significant_lines（她的句子），**删掉**档位标签；lifeSnapshot 类型补上 needs |
| components/RecentActivityCard.vue | 「最近一步已完成」→「她刚做完一件事」；「她的下一步」→「她接下来想做」；空态改成她的话 |
| components/InitiativesPanel.vue | 标题「早空的主动提议」→「她想说的话」；导语去掉 Core/闸门/冷却/预算；空态「她想开口时会先挑时机」；拦截理由走 initiativeReasonText；去掉裸 reason_code |
| components/ReflectionReview.vue | 「有 N 条待确认的观察」→「有 N 条她还没确定是不是自己的话」；「凭 N 条来源 · 尚未确认」→「有 N 处依据 · 等你点头」 |
| composables/useCompanion.ts | 新增 initiativeReasonText(reason)：Core 的八个理由 → 一句人话（与 RUN_ERROR_TEXT 同一套做法：Core 拥有闭合集合，壳拥有句子） |

## 4. 门禁

**tests/test_person_voice_surface.py（7 项）**：

1. 生命卡渲染 significant_lines，且界面上**不再出现**档位（偏高/偏低/level_band）；
2. 四个面板的**模板**里没有系统口吻（闸门/冷却/每日预算/Core 的/最近一步/待确认的观察）——
   只查模板，注释是写给下一个人的，不是给用户读的；
3. 没有任何面板把原始闸门码或 step.reason_code 直接印出来；
4. **Core 的每一个闸门理由都在壳里有句子**（对照 INITIATIVE_REASONS）；
5. **每个信号的两个档位都有人话**（对照 NEED_IDS × high/low）——这条当场抓到
   expression/low 原本没有句子；
6. 当天记录是第一人称；
7. 提示槽位是写给她的话。

**浏览器旅程**（shell/e2e/ui.e2e.mjs）：新增一步「关于她的面板说她的词，不说仪表盘的话」
——直接读对话栏正文，断言里面没有上面那批系统词（15 步）。

## 5. 边界（这一片**没有**做什么）

- **她的内心生活仍然是空的**：inner_thoughts 现在几乎没有生产者
  （maybe_capture_private 只在用户说出「我先记一下」这类短语时触发，而且抓的是
  **用户**的话，不是她的）；inner.share 决定分享之后**没有任何读者**。这是
  「把她当人」的下一块砖，本片没碰。
- **技能面板仍然是管理面**（「她会做的事」带启用/停用/删除）：那些是真开关，先留着。
- **没有改她的生成层**：本片改的是**界面怎么转述她**，不是她怎么回答；她的语气仍在
  人格组装与提示层。
- **没有改 Core 的所有权规则**：心情/关系状态仍然只有 Core 拥有；壳只是把 Core
  已经写好的句子显示出来（第一条纪律：不许 UI 私自拥有状态）。

## 6. 来源

- 路线图：docs/spec/sora-overall-plan.md §11.5 增量（2026-07-20）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-32
- 交接：docs/compose/spec/handoff-20260922-perf-polish.md §6.227
