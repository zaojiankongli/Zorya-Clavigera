# 抽取器普适性与「一个人的一生」容量（2026-09-28）

主题：把早空当成**有自己生活、工作、兴趣、爱好的人**来打磨。这一片不新增渲染，做的是
一件更底层的事：用户真实说出口的日常中文，早空到底能记住多少。结论由实测给出，
评测集 `sora-extractor-generality-cn-v1` 已进仓成为常驻门禁。

## 1. 为什么会做这一片

上一轮用 Playwright 打真实浏览器时，`我对花粉过敏。` 没有被记住，而组件测试全绿。
沿这条线索写的临时探针（**用例是我自己照着规则能匹配的形状造的**）量出一个可疑的
高召回，于是把方法反过来：先只问「一个真人这话是什么意思」，再拿去问代码。

## 2. 修正前的实测（42 条，标签来自人话而非规则）

| 指标 | 数值 |
|---|---|
| 应记住的事实（capture）精确三元组召回 | 7/24 = **29%** |
| 只看谓语是否命中 | 8/24 = 33% |
| 不该记住的（abstain）保持干净 | 8/10（2 条误抓） |
| 谓语词表能容纳的自我陈述 | 75%（8 条无处安放） |

误抓的两条是贵方向：`我爱人做会计。` → `likes/人做会计`，`我养花种草都挺在行的。`
→ `has_pet/花种草都挺在行的`。早空会把「配偶的职业」记成用户的喜好。

漏掉的 17 条不是同一件事没做好，是三类：
① 程度/习惯副词不在那三个词里（`最` `超` `平时` `最近`）——**`我最喜欢秋天` 抽取为空**；
② 谓语动词是开集（迷上、着迷、过敏、起疹子、不耐、是做X、是一名X）；
③ 类型根本没有槽位：作息、老家、所有物、技能年限、团队。

## 3. 顺手挖出来的一条结构性事实

`works_as`（职业）与 `likes_season`（季节偏好）**在检索侧早就注册齐了**：
`_PREDICATE_EMBED`、`PREDICATE_PROTOTYPES`、`test_query_interpretation.py` 的
「做什么工作的」「她喜欢哪个季节」全都在。但没有任何抽取规则能产出这两个谓语。
`evals/memory_retrieval_open_cn_v1.json` 里 `我是做平面设计的。` 这条证据是
**直接 `upsert_assertion` 注入的**，绕开了写入路径 —— 于是这条链路一直全绿，而真实对话
里用户说同样的话，早空答不上来。「评测集注入事实」正是这类缺口最省事的藏身处。

## 4. 「规则改不到普适」这句话我之前说不出口，因为它没被证伪过

我没有直接下结论，而是做了一次受控放宽（仓外探针 `widen_tradeoff.py`）：把程度副词槽
加宽、再加 5 个谓语框架，同一份 42 条数据集上量：

- 召回 29% → **42%**，误抓 **保持 2/10 不变**。

所以规则还没到天花板，**「规则不可能普适」是假话**。真正的分界在别处：
残余的漏抽取需要的是「吃虾会起疹子 ⇒ 对虾敏感」这种跨句语义，而不是第 6 个框架；
而 `爱人`、`养花种草` 这类误抓靠加词只会更多不会更少 —— 那是词法切分问题，
不是词表容量问题。

## 5. 本片落地的改动

`core/src/sora/cognition/encoding.py`：

- 共享词槽**声明一次**：`_DEGREE` `_HABIT` `_SEASONS` `_REACTIONS` `_OCCUPATION_SUFFIX`
  `_AMBIGUOUS_AFTER_AIS` `_FURTHER_PREDICATION`，由
  `predicates.alternation()` 生成分组选言（`|` 优先级最低，不包组会把整条模式拖进最后一个分支）。
- 新增框架：`works_as` 三型、`likes_season` 两型（排在通用 `likes` 之前，否则
  `likes/秋天` 会让季节查询筛不到）、`sensitive_to` 过敏/起疹子/不耐、
  `likes` 着迷/迷上了/爱好是、`dislikes` 不能吃、`has_pet` 家里有。
- 两道**保精确**的守卫（本项目的错误不对称：记错比弃权贵）：
  `爱(?!人|好)` 挡住 爱人/爱好；`_FURTHER_PREDICATION` + `_VALUE_HEAD` 挡
  住「值里混进了第二个谓语」（都/挺/在行/叫/了五年）。
  数量词头（`一只三花` → `三花`）只在多值谓语上剥。
- `evals/extractor_generality_cn_v1.json` + `core/scripts/eval_extractor_generality.py`
  + 注册表条目 `c0-extractor-generality`（离线、零 Provider，进 `eval_all.py`）。
  capture / abstain / **gap** 三类分开计分，因为混在一起就是缺口变隐形的方式：
  gap 类断言「今天什么都不产才是对的」，同时充当负对照。
- 评测器守自己的前提：标签与 kind 矛盾（abstain 却期望三元组、capture 却期望空、
  gap 却点了谓语）**直接报错而不是跑出一个数**；期望谓语必须真在 `_PREDICATE_EMBED` 里。
  这两条当场抓住我两处自伤：我把 `我不喜欢咖啡` 放进「不该记住」，以及手点条数写成 41。

修正后同一数据集：**capture 23/24 = 96%，abstain 10/10 干净**。唯一剩下的失败是
`我家有只狗叫豆豆。`（嵌套小句给出名字，需要语义）。它标了 `"gating": false`，
评测器给它单独的 `KNOWN` 状态并计入 `known_limitation_open`：**仍然报告，不再算成通过**，
也不把门禁长期钉红 —— 这是仓里既有的「诊断/非门禁」做法，不是把失败抹成绿色。

Verification（真实输出）：`uv run python scripts/eval_all.py --only c0-extractor-generality`
→ `PASS c0-extractor-generality: 41 passed, 0 failed, 0 skipped`、`EVAL_ALL_OK`；
裸跑脚本可见 `KNOWN GEN-C23`；`ruff check src ../tests scripts ../scripts` 全过；受影响面
`test_inner_privacy / test_memory_encoding / test_memory_retrieval / test_query_interpretation /
test_episode_shared_history / test_salience_cues / test_evaluation*` 共 **622 passed, 9 skipped,
3 xfailed**；全量 1230+ passed（见下节那条既有 flake）。

## 6. 顺带修掉的一个隐私缺陷（同类缺陷第二次出现）

全量套件里 `test_later_hide_reseals_against_stale_share` 间歇红。根因与 9-23 修过的
「写入时序不依赖同 tick 下的 UUID tie-break」是**同一类**，只是漏在了另一条链路上：
`inner_life.public_export` 取「最新一条分享决定」用的是
`ORDER BY created_at DESC, decision_id DESC`，而 `decision_id` 是随机 UUID。
Windows 时钟粒度让相邻两次 `decide_share` 落在同一 tick 时，谁算「最新」变成抽签 ——
`hide` 输给早先的 `share`，私密内容被导出，实测 8 次红 4 次。

改法：并列键换成插入序 `rowid`。
`tests/test_inner_privacy.py::test_same_tick_decisions_resolve_by_insertion_order`
把 created_at 强制成同一个值，**红/绿不再靠运气**；并带一条正向对照（同 tick 下
先 hide 后 share 仍须导出），证明规则是「插入序」而不是「hide 永远赢」。

变异读数：把并列键换回 `decision_id DESC` → 8 次里 4 failed / 4 passed；
换回 `rowid DESC` → 8 次全过。

教训记进 auto-memory：**修一个 bug 类别时要把整类扫源码钉住**。我 9-23 已经在
memory 写入路径上承认过这条，`share_decisions` 那条读路径却没进当时的扫描面。

## 7. 实机（真实浏览器）验收：呈现层的词表落后于存储词表

`pnpm build` + `core/scripts/e2e_memory.py` 跑通，10 步全绿，其中新增一步是真的把
「我是做平面设计的。／我最喜欢秋天。／我对花粉过敏。／我超爱拿铁。／我家里养了一只三花。」
打进界面，再在记忆面板断言渲染出 `职业：平面设计`、`喜欢的季节：秋天`、`敏感：花粉`、
`喜欢：拿铁`、`宠物：三花`，并直接断言页面上不出现任何 `works_as：`/`likes_season：` 这类
原始谓语码。

这一步的价值不在「抽取到了」，而在**界面根本没有这些谓语的名字**：
`shell/src/components/SettingsPanel.vue` 的 `memoryLabel()` 只写了 5 个谓语（name、
name_avoid、lives_in、likes、dislikes），其余全部回落到英文原名。也就是说上 §5 让
`works_as`、`likes_season`、`sensitive_to`、`has_pet` 可抽取之后，用户看到的会是
「sensitive_to：花粉」。**抽取与存储都动了，表现层的词表没动** —— 单元测试与 Python
侧评测都不可能看见，只有真实浏览器能看见。

补法不是把清单抄第三遍：`tests/test_predicate_labels.py` 一边 **import** Core 的声明词表
（`_PREDICATE_EMBED`）与规则实际能产出的谓语（`_RULES`），一边**扫真源码**读 Vue 里的标签
映射，要求标签表覆盖两者，且任何标签不许是纯 ASCII（那与回落原名等价）。
它自带两条自查：扫描表达式匹配不到真实形状时断言失败（否则"没缺"等于"没看见"），
以及"删掉一个条目必须被判红"的探针用例。

变异读数：把 `works_as`、`likes_season` 从标签表删掉 → **3 条用例红**；补回 → 4 条全绿。

## 8. 仍未做（不说成已做）

- 24 条 capture 之外的世界：开集谓语（`我周末一般去跑步`、`我吃虾会起疹子` 之外的变体）
  仍靠框架枚举，每个新说法都要人手加一条。这条路的尽头不是普适。
- 5 类事实无处安放：作息、老家、所有物、技能年限、团队 —— `slot_coverage 75%`。
  加槽位是设计变更（谓语词表 + 查询原型 + 保留策略三处一起动），不是本片范围。
- **语义层尚未实现**（下一片的题目，已开 task #21）：抽取器目前没有 seam
  （`runtime/runs.py` 三处直连 `extract_user_assertions`）。设计方向是规则路（常开、
  离线、高精度）+ 可选语义候选路（复用已有 `EmbeddingClient`/`DisabledEmbedding`
  降级与 `PREDICATE_PROTOTYPES` 那套原型余弦 + margin，只给规则弃权的子句补候选，
  置信度低于规则命中，且必须继续过 `_NON_ASSERTION`/`_QUESTION`/`_FURTHER_PREDICATION`
  三道闸）。零 Provider 是硬约束：没配密钥时语义路不存在，不是降级成猜。
  若要走 BERT 类本地模型或硅基流动，需要先定「离线可下载/可回退」的边界，再谈取模型。
- 真实机（Playwright）回归只覆盖了上一轮那批句子；本片新增的谓语还没在真实浏览器里
  跑过一轮，属于下一片必做的验收。干净机、签名、真 Provider 全量仍未做。
