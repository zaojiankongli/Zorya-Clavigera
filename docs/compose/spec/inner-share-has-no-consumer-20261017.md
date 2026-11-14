---
feature: inner-share-has-no-consumer
status: investigated; consequence measured, gap already flagged in §6.83 (§4)
updated: 2026-10-17
baseline: 未提交工作树
---

# 「分享」这个动作，今天不会改变任何事

## 1. 起因：机械扫描 + 并发写者的避让

第 19 轮把"有方法没入口"做成了机械扫描。本轮继续用它，但先做了一件事：
**查并发写者正在改哪些文件**。结果是 `capability/*`、`shell/*`、`app.py`、
`ipc/handlers/autonomy.py` 等 20 多个文件正在被实时编辑（`envelope.ts` 与
`perf_all.py` 的 mtime 就在我查看前一分钟）。

我第 19 轮扫描里**测试调用点最多的那个候选**（`SkillGrowthStore.claim_can_do`，
33 处）恰好落在他们正在写的 `capability/skills.py` 里——**如果我按"测试最多 = 最值得修"
去动手，会和 SkillsPanel 那一片直接撞车，产生丢失更新。**

于是把候选按"文件是否被并发写者占用"分成两组，只从**安全组**里挑：

```text
=== SAFE（写者未占用）===
  tests=15  src/sora/inner/inner_life.py   InnerLifeStore.public_export
  tests= 8  src/sora/store/objects.py      LocalObjectStore.open_bytes
  tests= 6  src/sora/cognition/commit.py   CognitiveCommitter.traces
  ...
=== UNSAFE（写者活跃）: 10 ===
  tests=33  src/sora/capability/skills.py  SkillGrowthStore.claim_can_do   <- 会撞车
```

**这是本轮的第一个产出，也是方法论上的**：并发写者在场时，
"哪个候选最值得修"要和"哪个候选我能安全地修"一起判断。

## 2. 选中 `public_export`：一个 15 处测试的**隐私**方法，零调用者

`InnerLifeStore.public_export`（`inner_life.py:107`）的 docstring 自称：

> The ONLY path for inner content to leave the inner layer (11.9).

它写得**非常讲究**——要求 `visibility='shared'` **且** `share_decisions` 里
**最新**一条是 `share`，理由写在代码注释里：share→hide→regret 不能让旧同意复活；
`ORDER BY created_at DESC, rowid DESC` 的 tiebreaker 还是为修一个真实 flake 加的
（Windows 时钟同 tick 时按随机 `decision_id` 排序，会让 hide 输给更早的 share，
**大约三次运行泄漏一次**）。

## 3. 实测：分享之后，那条思绪从**所有**界面消失

先在代码里确认没有旁路：全仓 `inner_thoughts` **只被两处读**
——`list_private()` 和 `public_export()` 自己。所以**不是泄漏，是反过来的**。

再走真库走一遍：

```text
1. added private thought a8ab3589-...
2. list_private -> [('a8ab3589-...', '我今天其实有点害怕', 'private')]
3. decide_share(share=True)
4. list_private now -> []            <- 分享后从唯一的列表里消失了
5. public_export 直接调用 -> '我今天其实有点害怕'    <- 内容读得出来
6. public_export 的调用点：(none)      <- 只有定义，没有调用者
```

原因很直白：`list_private()` 过滤 `visibility='private'`，而 `decide_share`
把 visibility 改成 `'shared'`。**唯一会列出的面只列 private，唯一能读 shared 的
方法没人调。**

再查界面：`shell/src` 里 `inner.list` / `inner.share` / `inner.hide`
**一个都没有**。所以用户目前**没有**任何入口去分享——也无从观察到分享后消失。

## 4. 诚实定级：这是**已记录的**缺口，不是一个新发现的缺陷

必须写清楚，否则会夸大本轮：

- 交接 §6.83（2026-09-27）**已经**把这件事记为遗留 flag：
  > 「遗留 flag（记入后续 11.9 切片）：**当真实的 `public_export` 消费者落地时**，
  > 补「渲染 prompt 中无私有内容」端到端断言。」
- master plan 第 2929–2933 行也写了这道门"已固定住"，并且**那句话是真的**：
  从"private 内容不会外泄"这个角度，门确实固定住了（6 项探针含 stale-consent）。

所以本轮**没有发现未知缺陷**。本轮新增的是**这个缺口的具体后果**，
而它此前没有被写下来：

> 记录分享同意的那条链路（`decide_share` 写 `share_decisions`）今天**是通的**，
> 但**读的一侧不存在**。于是"分享"是一个**只写不读**的动作：
> 用户的决定被忠实记录，却不改变任何行为，且分享后的内容从他唯一的视图里消失。
> 一旦有人接上消费者，必须同时决定**分享后的内容在哪里可见**，
> 否则接上的是一个"能读但看不到"的洞。

**"门锁着"和"门锁着、而且屋里没人"是两件事**：前者是安全属性（已验收），
后者是关于功能是否可用的判断（未记录）。把这两件事混成一句"已固定住"，
会让下一个读到它的人以为功能可用。

## 5. 为什么本轮不改

- **接消费者是产品决策**，而且 §6.83 已经明确把"补断言"和"消费者落地"绑在一起
  ——在没有消费者的前提下补一个渲染层断言，只能测一个假分支。
- **改 `list_private` 的过滤条件会直接削弱隐私默认**：
  "private 不默认外传"是 AGENTS.md 的硬约束，任何放宽都必须由产品规格驱动。
- 本轮价值是**把后果写成事实**：链路读数、消失行为、界面零入口、
  以及"只写不读"这个结构描述。

## 6. 验证

- `inner_thoughts` 的全部读取点：`grep` 全仓 11 处命中，实际**读**只有
  `list_private`(60) 与 `public_export`(121)；其余是写入、DDL、
  `sources.py` 的遗忘闭合、以及注释。（旁路不存在，故不是泄漏。）
- `public_export` 调用点：`core/src` 与 `core/scripts` 内**只有定义行**
  （文本扫描，人工复核 `ipc/handlers` 与动态派发后确认）。
- 真库走查：分享前后 `list_private()` 由 1 条变 `[]`，而 `public_export`
  直接调用返回内容（§3 读数）。
- 界面：`shell/src` 内 `inner.list`／`inner.share`／`inner.hide` 零命中。
- 工作树避让：按文件把候选分为 SAFE／UNSAFE 两组，只从 SAFE 组选题。

**本轮零代码改动**，故无新测试、无变异；全量 pytest 沿用第 18 轮读数
（**2829 passed, 9 skipped, 3 xfailed**）——**没有改动的轮次不应该声称有验证增益**。

## 7. 未做与边界

- **没接消费者**（见 §5），所以今天"分享 inner 思绪"仍不改变任何行为。
- **没在界面加 inner 面板**：`inner.*` 三个命令在 Core 侧齐全，但壳里没有入口。
  这与并发写者正在做的 `skill.*` 面板是**同一类工作**（Core 齐全、壳没接），
  我**没有**重复他们的做法，也没有碰 `shell/`——避免与其丢失更新。
- 没有测"分享后重启是否仍不可见"（应当是，因为读侧不存在）。
- 没有评估 inner 内容接入 prompt 后对**预算**的影响（`AGENTS.md` 提过
  required 上下文项会挤掉预算）；那要等消费者真的落地。
