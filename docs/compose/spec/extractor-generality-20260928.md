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
「做什么工作的」「她喜欢哪个季节」全都在。但没有任何抽取规则能产出这两个谓语。（发现时的读数；同日已修——两个谓语各有规则框架可产出，见第 5 节与第 12 节。）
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
也不把门禁长期固定红 —— 这是仓里既有的「诊断/非门禁」做法，不是把失败抹成绿色。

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

教训记进 auto-memory：**修一个 bug 类别时要把整类扫源码固定**。我 9-23 已经在
memory 写入路径上承认过这条，`share_decisions` 那条读路径却没进当时的扫描面。

## 7. 实机（真实浏览器）验收：呈现层的词表落后于存储词表

`pnpm build` + `core/scripts/e2e_memory.py` 跑通，10 步全绿，其中新增一步是真的把
「我是做平面设计的。／我最喜欢秋天。／我对花粉过敏。／我超爱拿铁。／我家里养了一只三花。」
打进界面，再在记忆面板断言渲染出 `职业：平面设计`、`喜欢的季节：秋天`、`敏感：花粉`、
`喜欢：拿铁`、`宠物：三花`，并直接断言页面上不出现任何 `works_as：`/`likes_season：` 这类
原始谓语码。

这一步的价值不在「抽取到了」，而在**界面根本没有这些谓语的名字**：
`shell/src/components/SettingsPanel.vue` 的 `memoryLabel()` 只写了 5 个谓语（name、
name_avoid、lives_in、likes、dislikes），其余全部回落到英文原名。（这也是发现时的读数；同日补齐后 `memoryLabel` 覆盖全部 12 个声明谓语，并由
`test_predicate_labels.py` 固定，见第 12 节。）也就是说上 §5 让
`works_as`、`likes_season`、`sensitive_to`、`has_pet` 可抽取之后，用户看到的会是
「sensitive_to：花粉」。**抽取与存储都动了，表现层的词表没动** —— 单元测试与 Python
侧评测都不可能看见，只有真实浏览器能看见。

补法不是把清单抄第三遍：`tests/test_predicate_labels.py` 一边 **import** Core 的声明词表
（`_PREDICATE_EMBED`）与规则实际能产出的谓语（`_RULES`），一边**扫真源码**读 Vue 里的标签
映射，要求标签表覆盖两者，且任何标签不许是纯 ASCII（那与回落原名等价）。
它自带两条自查：扫描表达式匹配不到真实形状时断言失败（否则"没缺"等于"没看见"），
以及"删掉一个条目必须被判红"的探针用例。

变异读数：把 `works_as`、`likes_season` 从标签表删掉 → **3 条用例红**；补回 → 4 条全绿。

## 8. 语义那一层：先量，再决定接不接（task #21）

题面给的假设是「怎么改都无法普适就引入语义相似 / BERT 类模型」。上一轮放宽框架已经把
可抽取召回推到 96%，剩下的确实是结构性的，所以这一片去量**语义相似能不能补上那一块**，
结论是：**本地哈希字符 n-gram 补不上，而且它顺手暴露了我第三次自证陷阱。**

### 8.1 做法

`ports/embedding.py` 里加过一个 `LocalNgramEmbedding`（blake2b 把 2/3 字组哈希到定长
向量，零网络、零密钥、跨进程稳定），满足同一个 `EmbeddingClient` 协议；再把整份
42 条数据集喂进去，量每个「规则弃权的子句」与各谓语种子向量的余弦、以及第一第二名的
差（仓外探针 `semantic_sweep.py`，原始读数 17 行）。

### 8.2 读数（同一份数据集，本地 n-gram）

| 弃权子句 | 残串 | 最好谓语 | cosine | 与第二名差 |
|---|---|---|---|---|
| 我周末一般去跑步 | 去跑步 | likes | **1.000** | 0.423 |
| 我平时喝美式 | 喝美式 | **has_pet** | 0.577 | 0.577 |
| 我做了五年数据清洗 | 做了五年数据清洗 | has_pet | 0.333 | 0.333 |
| 我带的团队有六个人 | 带的团队有六个人 | dislikes | 0.277 | 0.277 |
| 我一般十二点以后睡不着 | 十二点以后睡不着 | sensitive_to | 0.258 | 0.109 |
| 我老家在长沙 | 老家在长沙 | sensitive_to | 0.378 | 0.040 |
| 我女儿喜欢跳舞 | 女儿喜欢跳舞 | likes | 0.192 | 0.000 |
| 我在一家小公司上班 | 在一家小公司上班 | likes | 0.149 | 0.149 |
| 我爱人做会计 | 爱人做会计 | works_as | 0.000 | 0.000 |

三条判读：

1. **那个 1.000 是假的** —— 我的种子表里有 `去跑步`，而数据集那句剥掉主语和习惯副词后的
   残串也正是 `去跑步`。我把考题抄进了答案。这是本会话第三次「夹具自证」，形态是新的：
   **种子表与评测集共享字面串**。已经做成一条常驻用例
   `test_no_seed_copies_a_span_the_eval_dataset_feeds_it`（它会算出评测集实际喂给语义路的
   每个残串，断言与种子表不相交，并且断言这个集合非空，防止整条测试空转）。
2. **阈值挑不出来**：`喝美式 → has_pet` 是「高分 + 高 margin 的错谓语」，margin 闸门对这种
   无效；而 `爱人/女儿` 这类**第三方陈述**的分数（0.000–0.192）和真正有用的分数区间重叠。
   任何一条 `min_cosine` 都同时决定「漏掉有用」与「放进有害」，两边不可分。
3. 因此 `SEMANTIC_MIN_COSINE / SEMANTIC_MIN_MARGIN` 保持 **None**（未校准），
   `semantic_strategy_from_env` 在被 env 打开时仍然返回 None。`LocalNgramEmbedding` 已删，
   不留一个「看起来能用、实测不能分」的实现给后人误接。
   要启用必须先对真模型（例如 BERT 类或硅基流动的 embedding）重做一遍 8.2 的量，
   并且**评测集与种子必须分成两份**（本片没做数据切分，这是接下来校准的前置工作）。

### 8.3 落地的 seam（这部分是可用的，与阈值无关）

- `cognition/extractors.py`：`ClauseStrategy` 协议 + `ExtractionPipeline`。规则表永远第一，
  置信度 `RULE_CONFIDENCE=1.0`；后续策略**只看规则弃权的子句**，这些子句由
  `encoding.unclaimed_clauses()` 给出——它复用同一趟切分与同一批抑制守卫（引文、角色扮演、
  转述、假设、疑问），所以语义路**不可能重新打开一道已被关上的闸门**。
  为此 `encoding.py` 把主循环分成 `_claimable_sentences()` / `_match_rule()`（单一真源，
  两处共用），切分后**全量套件结果不变**。
- 三条硬护栏，都由用例固定：只允许产品已声明的谓语；**单值谓语（name/lives_in）永远不许
  语义填充**；种子表出现未声明谓语直接 `ValueError`。并列同分**弃权**（不靠排序取名）。
- 运行时已经走这条缝：`RunController` 构造 `ExtractionPipeline`，三处写路径
  （`_commit_user_turn` / `_ingest_user_memory` / 实体派生）不再直连规则函数，
  并把 `confidence` 传给 `upsert_assertion`。默认仍是**纯规则**，零 Provider 不变。
- 未配置/未校准时的行为是「一次都不给子句打分」：种子向量整批拿不到就把子句挡在外面。
  这条也是测出来的——第一版实现里种子全 None 时字典仍非空（每个值是空列表），
  子句照样被送去编码；用例 `test_an_unconfigured_embedding_never_scores_a_clause` 把它抓住了。

## 9. 仍未做（不说成已做）

- **开集谓语的长尾**仍靠框架枚举：`我平时喝美式`、`我周末一般去跑步` 这类没有任何谓语提示
  的句子，规则一条也接不住，每个新说法都要人手加一帧。这条路的尽头不是普适。
- **5 类事实无处安放（同日已补 3 类，见第 12 节）**：作息、老家、所有物、技能年限、团队。
  加槽位是设计变更（谓语词表 + 查询原型 + 面板标签 + 保留策略四处一起动），不是本片范围；
  面板标签那条已经做成跨语言栅栏，加槽位时不会再漏第 7 节那种渲染缺口。
- **语义路已实现但未启用**，缺两件事，缺一件都不该打开：
  ① 评测集与种子必须切成两份 —— 本片的种子被我抄进过考题（8.2 的 1.000），
  在同一份数据上量出来的任何阈值都是自证；
  ② 必须对真模型重做 8.2 的量并填 `SEMANTIC_MIN_COSINE` / `SEMANTIC_MIN_MARGIN`。
  校准需要用户提供 embedding 配置（`SORA_EMBEDDING_*`，密钥我不碰），
  所以这一步现在做不了，不是忘了做。
- **跨轮前指重要度仍未修**（task #19 只剩这一半）。同一句之内的跨句继承已修：
  实机先证明 `我对花粉敏感，这事很重要。` 存成 `imp=1`，把逗号换成句号就变 `imp=None`，
  原因不在词表而在 `extract_user_assertions` 把 `sentence_keys`/`pending_signal` 声明在
  逐句循环内部 —— 而"两句写法"才是人真正会敲的形式。把两个变量提到消息作用域即可，
  继承仍由 `importance_signal_refers_to_previous_fact()` 把关，所以新的普通事实句不会被
  上一条提示词染上重要度（用例显式固定 `我住在杭州` 不许带 importance 字段）。
  变异读数：还原成逐句重置 → `test_anaphoric_importance_crosses_a_sentence_boundary_in_one_message`
  红在 `KeyError: 'importance_level'`；改回来 → 绿。
  剩下的回合之间那一半需要存一份"最后提到的事实"，是产品决策不是正则改动。
- 干净机、代码签名、真 Provider 全量评测仍未做。

## 10. 本片的 Verification

- 语义 seam 落地后：`test_extraction_seam / test_predicate_labels / test_memory_encoding`
  → 183 passed；`eval_all --only c0-extractor-generality` → `41 passed, 0 failed / EVAL_ALL_OK`；
  真实浏览器 `scripts/e2e_memory.py`（写入路径已经走 `ExtractionPipeline`）→ 10 步全绿
  `SHELL_E2E_OK`；`ruff check src scripts ../tests` 全过；
  全量 `uv run pytest -q` → **1248 passed, 9 skipped, 3 xfailed, 0 failed**（上一片是 1236，
  多出的 12 条就是 `test_extraction_seam.py`），所以 `encoding` 主循环的切分是行为等价的。
- 这条用例是**先红后绿**的：`test_an_unconfigured_embedding_never_scores_a_clause` 第一次跑就
  失败（种子向量全拿不到时 `propose` 仍去给子句打分），修完才通过；不是写来凑数的绿。

## 12. 同日补上三个谓语槽位：作息 / 老家 / 技能

第 9 节记的"无处安放"当天就动了一半。新增 `routine`（作息习惯）、`origin`（老家）、
`skill`（技能年限）三个谓语，四处一起改（这正是上一片把栅栏做成跨语言的价值：漏一处就红）：
`_PREDICATE_EMBED` 标签、`PREDICATE_PROTOTYPES` 查询原型、`MULTI_VALUED_PREDICATES` 基数、
壳的 `memoryLabel` 面板中文名，再加规则框架，并把数据集里 6 条从 gap 改判成 capture
（`sora-extractor-generality-cn-v1` v1 → v2，注册表指纹同步）。

同一份数据集上的读数：**slot_coverage 75% → 94%**，capture 用例 24 → 30，
精确三元组召回 **97%**（新增 6 条里 5 条命中），abstain 仍 10/10。

两个只有实测才能给的答案：

1. **框架之间会抢，顺序就是语义。** `works_as` 的「做+X」框架先吃掉了
   `我做了五年数据清洗`（值 `五年数据清洗`），随后又被"值不许以数量词开头"的闸门否决，
   于是 `skill` 永远产不出东西。把更具体的时态框架排在 `works_as` 之前才有解。
   单看任一条规则都"没错"，这是纯粹的组合缺陷。
2. **"某谓语的值为动词短语"这个豁免太粗。** 作息里 `我平时十二点以后都睡不着` 的 `都`
   属于动词短语本身，应允许；但同一豁免给到 `skill` 之后，
   `我养花种草都挺在行的` 被存成 `skill/养花种草都` —— abstain 门禁当场报红。
   正确范围是**只有 `routine` 豁免**：`在行` 类结构的宾语本来就是名词短语，
   `都/挺` 在那里正好是两段谓语的分界。这条修完 abstain 回到 10/10。

仍缺：所有物与团队两类槽位；以及一条新发现的漏召回 —— `我喜欢的歌手是陈绮贞`
既没被规则收，也没作为候选交给语义路（小句里有 `我`、有 `喜欢`，但结构是"cleft + 是"）。

## 勘误（2026-09-28 晚核）

本片与第 12 节结尾写「仍缺：所有物与团队两类槽位；cleft 漏召回」已过时。同日
后端会话已把三件一起做完——**目前以未提交改动形态留在工作区**（本会话早期
误记为 cd25e4e 已提交，经 git diff 对照更正）：

- possession（所有物）/team（团队）槽位：四处一起动的模板照旧（`_PREDICATE_EMBED`、
  `PREDICATE_PROTOTYPES`、`MULTI_VALUED_PREDICATES`、壳的 `memoryLabel`），数据集
  GEN-G05/G07 由 gap 改判 capture；
- cleft 帧（`encoding.py` 的 cleft 名词槽，排在通用 likes 之前，由帧自己消费
  `的` 与名词头），`tests/test_extraction_seam.py::test_a_cleft_sentence_is_claimed_rather_than_vetoed`
  固定 claimed 而非 vetoed；
- 数据集升 v3（46 例，含 3 条 possession abstain 负例）。

复核实测（本会话重跑）：`uv run python scripts/eval_extractor_generality.py` →
capture_recall 0.9697、abstain_clean 13/13、over_capture 0、slot_coverage **1.0**、
known_limitation_open 1（GEN-C23 仍报告）。第 9 节其余开放项口径不变：
语义路启用（阈值校准需用户提供 embedding 配置）与 task #19 跨回合那一半（产品决策）。
