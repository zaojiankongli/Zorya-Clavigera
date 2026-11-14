# 早空自己的生活，以及独立评审打回的四处（2026-09-28）

题面：「多实测来打磨项目，尽量拟造成是一个有自己生活 工作 兴趣 爱好 的人。」
前几轮全在做**用户**那一半（记住对方的生活）。这一轮补**早空自己**那一半，
并把独立评审 agent 打回的四处一并修掉。

## 1. 审计发现：不对称

- `persona/registry.py` 的 `IDENTITY_TEXT` 只有「住在这台电脑里的数字伴侣」；
  `STYLE_TEXT` 要求「有自己的情绪和立场」，但**没有任何数据说它有什么情绪和立场**。
- `interests` 表（`cognition/world_learning.py`）抽的是**用户**的「我对 X 感兴趣」。
- `InnerLifeStore.maybe_capture_private` 里写着 `reserved for future companion-generated thoughts`。
- 结论：问「你平时喜欢做什么？」在数据层无解 —— 而这正是"像个有生活的人"的第一件事。

## 2. 落地：声明表 + 诚实栅栏 + 可丢弃的上下文项

`persona/registry.py` 新增声明表 `SELF_LIFE`（`SelfLifeEntry(kind, text)`，
`kind` 必须在 `SELF_LIFE_KINDS` 里）覆盖五面：我做的事 / 爱好 / 偏好 / 日常 / 情绪。
`render_self_life()` 由表生成文本，单一真源。

两条约束，都是**量出来的**而不是设计时想当然：

**(a) 不假装有身体。** `SELF_LIFE` 只允许「这台机器上的程序真的做得到」的事：读对方发来的
话、记住、翻旧对话、起名字、等。`_BODILY_CLAIM` + `self_life_violations()` 扫每条文本。
栅栏能被证伪才算数：`test_the_honesty_fence_actually_rejects_a_bodily_claim` 断言它抓到
「我昨天吃过晚饭」「我通勤要一小时」「我喜欢周末去爬山」（**偏好句式里的身体动词也算**），
不抓「我喜欢翻我们之前的对话」，并且断言 `_BODILY_CLAIM.search("我") is None` ——
这一条救了我一命，见第 4 节。

**(b) 人格文本不许吃用户的上下文档位。** 第一版把 self-life 作为静态 persona block 塞进
system prompt，全量门禁当场红：`runtime_context_budget` 的 stress 档 `context_recall`
从 1.0 掉到 **0.33**（12 条时），裁到 6 条仍 **0.85**。原因是静态人格文本先计费，
剩下的档位才轮到检索到的记忆 —— **早空在描述自己的爱好，挤掉的是对方的名字**。
正解不是继续删 persona（五面都要留），而是把它从静态 prompt 挪成
**注册过的 prompt 贡献项**：`runtime/prompt.py` 加 `persona.self_life`
（`required=False`、`priority=40`），并在 `sora.runtime.prompt` 里把检索事实的基准优先级
命名成 `MEMORY_FACT_PRIORITY = 70`（原先是 `runs.py` 里两处裸写的 70）。
窗口紧的时候先丢我的爱好，不丢你的事实。
`test_self_life_is_a_droppable_contributor_below_memory_facts` 与
`test_self_life_is_not_baked_into_the_static_persona_prompt` 固定这两点，
`_prompt_handlers["persona.self_life"]` 由 `test_the_runtime_handler_actually_contributes_it`
用真实 `RunController` 跑通（新能力必须进运行时，不能只活在测试里）。

诚实边界：栅栏是词表扫描，抓得住身体经验词，**判不了比喻**（「用完就走」说的是用户）。
`persona_own_life_contract_ok()` 因此只做结构判定；"像不像人"仍按本仓约定归人工盲审。

评测侧同步：`evals/persona_dialogue_v1.json` 升到 v2、加两条 `own_life` 用例
（「你平时喜欢做什么？」「你今天都干嘛了」，后者专门盯"别编造自己的一天"），
新指标 `own_life_accuracy` 进注册表 `required_metrics`；契约评测 10/10 通过。

## 3. 独立评审打回的四处

评审 agent 用仓外探针在真库上复算，给出三个 blocker。我逐条验过都是真的：

1. **语义路能吃掉「已被闸门否决」和「否定句」的子句。** 我的 `unclaimed_clauses()` 把
   "没有规则命中"和"命中了但值被否决"混成一件事；而「我没有养猫」**根本不匹配任何框架**
   （没有 夹在 我 和 养 之间），所以它以"弃权"身份进了语义路。探针在闸门 0.45/0.05 下
   量到 `has_pet/没有养猫 conf=0.655` —— 写进了用户明确否认过的事实。
   修法两层：`_match_rule()` 返回 `RuleOutcome(claimed/vetoed/…)` 把两种弃权分开；
   `unclaimed_clauses()` 只交「无框架命中**且**残串能过对象闸」的子句，
   `residual_span()` 现在拒绝 `^没有/^不/^别` 等否定头、掩码字符、无实体字符、体标记尾巴。
2. **低置信度语义事实会推翻规则事实，存储层零防线。** 探针复算出
   `likes/加班(1.0, superseded)` + `dislikes/加班(0.7, active)`，因为 `upsert_assertion`
   的取代只看时间戳。先在 pipeline 里挡（同 object 的相反谓语丢弃），再在存储层加底线。
   我第一版写得太宽——「任何更确定的 prior 都拒绝」把**改名**这类正常修订也冻住了
   （`scripts/eval_memory_quality.py` 立刻报 `fixture fact was rejected: name-middle`）。
   收窄成**只拒绝"相反谓语且对方更确定"**：矛盾要讲确定性，修订仍按时间走。
   两条用例分别固定：0.7 的 dislikes 挡不住 1.0 的 likes；等置信度的 likes→dislikes 仍生效。
3. **两个种子谓语是装饰。** `works_as`/`likes_season` 不在 `MULTI_VALUED_PREDICATES`，
   而 pipeline 拒绝填单值槽 ⇒ 这两组种子永远产不出东西。删掉，并加常驻断言
   `set(_SEMANTIC_SEEDS) <= MULTI_VALUED_PREDICATES`。
4. **栅栏少了一个方向。** 评审给 `_RULES` 加一条产出 `commutes_by` 的规则后，
   标签栅栏**全绿**（面板标签齐了），但该谓语不在检索侧声明词表里 —— 正是第 3 节 §spec
   抱怨过的"两份词表没人对齐"。补 `test_the_rules_can_only_emit_declared_predicates`。

顺带采纳的两条：

- 一轮对话里同一句话被抽 3~4 次（提交、回退路径、实体派生、共写故事）。抽取结果对
  消息文本是纯函数，`ExtractionPipeline` 加了带上限的缓存；语义路启用后这就是每轮 3~4 次
  同样的 `embed_many`，Provider 用量与外发量都跟着翻倍。
- 语义事实在构造 dict 时丢了重要度字段（规则路有）。`重视度`是本项目的主题之一，
  改为对提案所在子句就地取 `extract_importance_signal`。
- 门禁此前只测 `extract_user_assertions`，`extractor` 字段硬写成 `"rules"`：
  校准之后 `abstain 10/10` 会继续绿，而真实记忆在过抓。现在 `eval_extractor_generality.py`
  经 `ExtractionPipeline` 打分，标签由注册到的策略派生（未配置时仍是纯规则，不建 client、
  不发请求）。

## 4. 我自己写出来的一个语法陷阱（值得记）

隐式字符串拼接里**插一行注释**，会让上一段结尾的 `|` 和下一段开头的 `|` 拼成 `||`，
即"空选言" —— 正则从此匹配空串，`_BODILY_CLAIM.search(任何文本)` 恒真，
每一条 self-life 都被判成身体声明。表现是"栅栏过严"而不是"栅栏失效"，所以比较容易被
当成正常结果接受。修法：注释放到调用外面；并且栅栏类断言一律配一条
**"随便一个无关字符串必须不匹配"** 的负对照（已进 `test_persona_self_life.py`）。
与 `[[feedback-guard-fixture-realism]]` 第 5/6 条同源：扫描类断言要同时验"能红"和"不误伤"。

## 5. 修完第 1 条之后，探针又暴露两个洞（同一类）

我用一个**贪心策略**（收到什么子句就提什么谓语、置信度自称 0.99）过 seam，来检验"闸门"
到底是谁在守：

1. **第三方主语**。评审给的 `我女儿喜欢跳舞 → likes 0.192` 我只堵了一半：残串闸门当时只
   认否定头。`我` 只说明这子句是第一人称，**不等于主语是用户**。补 `_THIRD_PARTY_HEAD`
   （女儿/儿子/妈妈/同事/朋友/老师/老板/老婆/…），`我女儿喜欢跳舞`、`我爱人做会计`、
   `我同事喜欢爬山`、`我妈妈爱看电视剧` 现在都在 `residual_span()` 处判 None。
2. **seam 无条件相信策略交回的对象**。贪心探针把整条小句当对象写进
   `likes/我周末一般去跑步` —— 对象校验原来只活在"策略自觉"里。改成 pipeline 复验：
   `residual_span(proposal.object) != proposal.object` 一律丢弃。守卫属于缝，不属于实现者。

实测（贪心策略下）：上述 8 条不该记住的句子 **0 条产出**；而
`我周末一般去跑步` 这类应当作为候选交出去的仍然交出去（召回机会没被闸门吃掉），
只是必须以合法残串（`去跑步`）的形式写入数据库。
两条负对照同步进用例：`_THIRD_PARTY_HEAD.search("爬山")` 必须为 False ——
因为我在写这条正则时**当场犯了自己刚记进记忆的那个错**：多行字符串拼接中插注释，
`…谁|` 接上 `|(?:女儿…` 形成空选言 `||`，于是任何文本都匹配、所有残串都被拒。
这条错误的表现是"栅栏过严"（看起来更安全），所以比"栅栏失效"更容易被接受。

## 6. 真实浏览器这一轮：三条都是我的期望写错，不是产品错

`shell/e2e/memory.e2e.mjs` 最终 **11 步全绿 / SHELL_E2E_OK**，新增一步落定职业修订、
自我更正与省略主语缺口。它是被我写错三次才对的：

1. **缺席断言只能用整场没出现过的词。** 我先写 `searchAbsent("三花")` 去固定"省略主语的子句
   什么都不产"，面板如实返回 `宠物：三花` —— 那是前面 persona 那一步
   「我家里养了一只三花。」合法存进去的。整场 e2e 共用一个数据目录，所以缺口改固定在
   别处没用过的 `爬山` 上。
2. **presence 用 body 文本、absence 却用 section + exact**，后者超时而失败快照里 body
   明明已有「没有匹配的记忆」。同一份状态，两种断言必须用同一个原语，否则失败看起来像
   产品缺陷。
3. **`send()` 里固化 `goTo("相伴")`**：今天第二次踩"在记忆视图填隐藏的 composer"
   （表现是 `element is not visible` 超时）。手工在每次 send 前补导航是治症。

省略主语这条现在是**会翻转红灯的用例**，不再只是文档里的一句话：
`我住在杭州，平时喜欢爬山。` 只有 `居住地：杭州` 写入数据库，后半句因小句内没有 `我` 而整体弃权
（task #18 量过之后决定不改的那条）。

顺带把「一句三事实」的期望改成事实：`我住在杭州，平时喜欢爬山。` 只有 `居住地：杭州`
写入数据库，后半句因小句内没有 `我` 而整体弃权
（task #18 量过之后决定不改的那条）。

4. 强化那条拒绝清单时又抓到一个我自己埋的洞：`_FRAME_HEAD` 的习惯/程度副词分支**没锚定**，
   `re.sub` 于是在整串里删第一处副词 —— `我家猫很可爱` 被改写成 `家猫可爱`，
   而下游闸门正好在找 `很`：**清洗器删掉了守卫要查的证据**，闸门如实放行。
   现在每个分支各自 `^`，并配一条同时固定"该删的删（周末一般去跑步 → 去跑步）"与
   "该留的留（中间的程度词不许被删，整条判 None）"的用例
   `test_the_frame_stripper_only_acts_at_the_left_edge`。
   这条错误的表征是"清洗太狠"，不是"守卫失效"，所以比失效更难看出来。

## 7. 本片的 Verification

- 契约评测 `eval_all --only m1-persona-dialogue-contract` → `10 passed, 0 failed / EVAL_ALL_OK`。
- 抽取普适性门禁 `eval_all --only c0-extractor-generality` → `41 passed, 0 failed / EVAL_ALL_OK`
  （该脚本现在经 `ExtractionPipeline` 打分，不再只测规则函数）。
- `scripts/eval_memory_quality.py` 直接跑通（含 `RUNTIME_CONTEXT_TRACE_OK 2 profiles`），
  即 stress 档 `context_recall` 回到 1.0 —— 这条是 (b) 的验收。
- 相邻面定向套件：`test_extraction_seam / test_persona_self_life / test_predicate_labels /
  test_memory_retrieval / test_query_interpretation / test_salience_cues` →
  **407 passed, 9 skipped, 3 xfailed**；`ruff check src ../tests scripts` 全过。
- `scripts/doc_claims.py` 覆盖面扩到本片两片 spec（现核 34 个脚本引用 / 37 个测试文件引用，
  全部存在）→ `DOC_CLAIMS_OK`。
- 真实浏览器 `scripts/e2e_memory.py` → **11 步全绿 / SHELL_E2E_OK**（含新加的修订/矛盾/
  省略主语一步）。
- 贪心策略探针（收到什么子句就提什么谓语、自称 conf=0.99）：8 条不该记住的句子
  （女儿/爱人/同事/妈妈的偏好、否定句、被否决的跨度）**0 条产出**，
  而该交出去的候选仍然交出。
- `pnpm build` 通过（改了 `shell/`）。
- 全量 `uv run pytest -q` → **1267 passed, 9 skipped, 3 xfailed, 0 failed**（`PYTEST_EXIT=0`，
  该退出码由 pytest 本身写出，不是 `| tail` 管道的）。上一轮同一位置报的是
  `2 failed, 1262 passed` —— 那两条正是本片改到的注册表清单与 provider 预算期望值。

## 8. 一条给下一个 agent 的操作提示

`scripts/perf_all.py` 的清单里确实有壳构建、真实浏览器 e2e、冻结烟测
（`sora/performance.py:372/380/388`），但 **`perf_all` 不调用 `eval_all`**：
质量门禁（本片新增的 `c0-extractor-generality`、`m1-persona-dialogue-contract` 等）
只有显式跑 `uv run python scripts/eval_all.py` 才会被执行。别以为跑了 `perf_all`
就覆盖到了质量面。

## 9. 独立评审第二轮打回的四条（同日追加）

第一轮修完后再送一次独立评审，它打回四条。四条是同一形状：**栅栏装在"生成方"，
但消费方还有第二道门**；或者**栅栏的覆盖面比它的名字窄**。

1. **前指重要度开得比修复需要的大**。为修 `我不喜欢加班。这事很重要。`
   把跨句继承做成"整条消息内可回溯"，评审指出这会让一句"很重要"一路盖到消息开头 ——
   一个信号给整段话打了高分。改成**只跨过紧邻的一句**
   （`if not produced_in_sentence: sentence_keys.clear()`），
   固定的用例是 `test_an_importance_cue_reaches_back_one_sentence_and_no_further`
   （一句之内跨句号有效，再多一句就失效）。
   跨**回合**仍未做，那是 task #19 剩下的那一半：要把"上一轮提及的事实"持久化，
   而且这是个产品决定（一条旧事实该不该被本轮的一句"很重要"抬起来），不是纯工程。
2. **`own_life_contract` 只读提示词，不读回复**。契约检查的是"这块声明有没有被装配进
   prompt"，而真正的失败是**回复里编了一段亲历**：前者绿、后者照样错。
   现在 `persona/dialogue_eval.py` 在契约之外先扫回复
   （`reply_claims_lived_experience()` 命中即判失败），指标 `own_life_accuracy` 才有意义。
3. **诚实栅栏只审模块里那份元组**。`self_life_violations()` 查 `SELF_LIFE`，
   但 `render_self_life(entries)` 接受外部传入的条目 —— 第二扇门完全没被看管。
   栅栏挪到渲染入口（`self_life_violation_list(source)`，渲染前 raise），
   元组那层保留只为报错更早。这是本仓第 15 次同一类：守卫没装在唯一的必经之路。
4. **`_BODILY_CLAIM` 的词表漏了我自己本轮写红的两句**。新增的回复扫描参数化用例里，
   `昨晚我熬夜了，现在有点头疼。` 和 `我尝过刚出炉的面包，那个味道我忘不了。` 当场跑红 ——
   词表当初是按"表里现有的条目"配的，不是按"人会被怎样措辞"配的。
   补了尝/熬夜/头疼/感冒/喷嚏/宿醉/爬山/坐飞机/散步一类身体与时间性词。
   教训：**栅栏的词表要对着负例长，不要对着正例长**。

### 第二轮的 Verification（本轮实际跑过的）

- 定向套件 `test_persona_self_life / test_memory_encoding / test_extraction_seam /
  test_predicate_labels` → **209 passed**（无失败）。
- `scripts/eval_extractor_generality.py` → capture_recall **0.9667**、abstain_clean **10/10**、
  over_capture **0**、slot_coverage **0.9375**（缺 possession/team）。
- `scripts/eval_persona_dialogue.py` → `PERSONA_DIALOGUE_OK`，`own_life_accuracy 1.0`、
  `truth_boundary_accuracy 1.0`、`shape_accuracy 1.0`（10 例，
  `manual_review_required 2` 仍未消化）。
- `ruff check src ../tests/test_persona_self_life.py ../tests/test_memory_encoding.py` 通过。

### 评审还留着、这一轮没做的（按代价排序，不是忘了）

- **stress 档的丢弃看不见**：`persona.self_life` 被预算挤掉时 trace 里 `included=[]`
  且 `dropped=[]`、`context_drop_count=0` —— 丢失不可观测。要给 section `persona`
  配 `ContextBudgetSpec`，并把"装配前就被预选淘汰"透出到 trace。
- **"不进静态 prompt"这条契约还不够可证伪**：现在按 block id 判，换一个 id 就能绕过。
- **文档里的陈旧数字**：`memoryLabel()` 写"5 个谓语"（现在 12）；
  "没有任何抽取规则能产出 works_as/likes_season" 已经为假。
- **裸字面量**：priority 65/95/100、salience 的 `*10` 该命名。
- `_BODILY_CLAIM` 现在是一条手写长正则，应按本仓惯例改写成声明元组 +
  `predicates.alternation()` —— 第 4 条那种漏词正是这种写法的代价。
## 10. 第三轮：评审留着的五条，同日清账

第 9 节末尾「评审还留着、这一轮没做的」按代价排序的五条，当日全部清掉：

1. **stress 档的丢弃看得见了。** 根因不是 budget 本身而是两遍选择：检索前的
   `context.preselection` 与检索后的 `context.selection` 各跑一次 `build()`，
   第一遍被淘汰的项到不了第二遍的输入里，于是最终 trace 把它记成从未存在——
   `included=[]`、`dropped=[]`、context_drop_count=0，正是评审引用的读数。
   修法是 `runtime/context.py` 新增 `with_preselection_drops()`：把第一遍的淘汰项
   以新的 `ContextDropReason` 字面量 `"preselection"` 并入最终结果的
   `dropped`/`drop_reasons`，选择语义不动，只有可观测性变宽；
   context_drop_count 因此把两遍的丢弃都计入。同时给
   `DEFAULT_CONTEXT_BUDGET_REGISTRY` 补 `persona` 段预算（256）：自述表再长，
   也是被自己段的 `section_budget` 淘汰（可归因），而不是从全局窗口挤用户记忆。
   固定点三层：`test_prompt_context.py` 单元（折叠语义 + 空淘汰恒等）；
   `test_runtime_context_trace.py` 端到端（真实回合里 `persona.self_life` 出现在
   发布 trace、原因 `preselection`、不在 `included_ids`）。
2. **「不进静态 prompt」的契约可证伪了。** `persona_own_life_contract_ok()` 原来
   比较 `block.id == "persona.self_life"`——换一个 id 就能把整张表抄进静态人格文本
   还保持绿灯。现在按内容判：静态人格块里出现任何一条声明自述句子即违约；
   `test_persona_self_life.py` 加了「换 id 折叠仍被抓」的 monkeypatch 负例，
   并在既有「不进静态 prompt」用例里补了内容级断言。
3. **文档陈旧数字就地更正。** 路线图 09-28 条目与 `extractor-generality-20260928.md`
   第 3、7 节的两处「查出」均标注为发现时的读数并指向现状（works_as/likes_season
   规则框架见该文第 5、12 节；memoryLabel 现覆盖 12 个声明谓语）。
4. **裸字面量命名。** `runtime/prompt.py` 新增 `IMPORTANCE_PRIORITY_STEP`、
   `MEMORY_POLICY_PRIORITY`、`EPISODE_QUERY_MATCH_PRIORITY`、
   `RESPONSE_POLICY_PRIORITY`、`TOOL_INSTRUCTIONS_PRIORITY`，`runs.py` 五处匿名
   65/95/100 与重要度 `* 10` 全部换名，数值不变。命名的副产品是把阶梯写成了一条
   可引用的不变式：最高事实 70+2×20=90，仍低于 memory.policy 的 95。
5. **`_BODILY_CLAIM` 改声明元组。** 手写长正则里 喝/挤地铁/淋雨/发烧/上班路/洗过澡/
   游过/跑过 各出现两次，且正是第 9 节第 4 条教训的成因。改为六个按语义分组的元组
   （完成体动作/进行中动作/感知结果/离开键盘的生活/摄入习惯/身体状态，共 61 个
   token，逐 token 平移）经 `cognition/predicates.alternation()` 编译。
   两条新固定点：编译模式必须等于元组的构造结果（谁再手改正则谁红）；61 个 token
   逐个参数化断言被原样检出（alternation 最长优先，子含词报告更具体的那个）。

### Verification

| 检查 | 结果 |
| --- | --- |
| `uv run ruff check src ../tests scripts ../scripts` | 通过 |
| 定向第一批（self_life / prompt_context / runtime_context_trace） | **89 passed** |
| 定向第二批（context_budget_eval / persona_dialogue_eval / persona_provider_budget / persona_registry / prompt_assembly_report / prompt_registry / memory_runtime / runtime_timing / runtime_memory_lifecycle_eval） | **55 passed** |
| 全量 `uv run pytest -q` | **1460 passed / 9 skipped / 3 xfailed**，2 条上游弃用警告（starlette/anyio） |
| `uv run python scripts/doc_claims.py` | `DOC_CLAIMS_OK` |
| `uv run python scripts/perf_all.py --quick` | `PERF_ALL_OK`（8 项实跑；壳/冻结/长场景按 quick profile 跳过） |

仍未做（维持第 9 节口径，不因本片改变）：task #19 跨回合那一半仍是产品决定；
A2/C2 同义对象召回仍开放；语义策略两个阈值仍为 `None`（未校准不启用）。

## 勘误（2026-09-28 晚核）

第 9 节「评审还留着、这一轮没做的」五项中四项已经做完——**目前以未提交改动
形态留在工作区**（runtime/context.py、runtime/prompt.py、persona/registry.py
相对 HEAD 的 diff 里；本会话早期误记为 3bbbea1 已提交，经 git diff 对照更正）：

- stress 档丢弃可见性：`runtime/context.py` 已配 `ContextBudgetSpec("persona", 256)`，
  且 `with_preselection_drops` 把「装配前就被预选淘汰」折进 trace（drop_reason 标
  `preselection`），不再出现 included/dropped 双空、drop count 0；
- 契约可证伪：`test_the_contract_catches_self_life_in_static_text_under_any_block_id`
  不再按单个 block id 判；
- 裸字面量：prompt 优先级已命名（`MEMORY_POLICY_PRIORITY`/`EPISODE_QUERY_MATCH_PRIORITY`/
  `RESPONSE_POLICY_PRIORITY`/`TOOL_INSTRUCTIONS_PRIORITY`/`IMPORTANCE_PRIORITY_STEP`）；
- `_BODILY_CLAIM` 已改声明元组 `_BODILY_CLAIM_TOKENS` + `alternation()` 派生，
  `test_the_bodily_fence_pattern_is_derived_from_the_declared_tokens` 固定。

仍开口径不变：跨回合重要度（task #19 另一半）是产品决定；语义阈值未校准不启用。
第 9 节记的「文档陈旧数字（memoryLabel 写 5 个谓语）」指向本文姊妹片
`extractor-generality-20260928.md` 第 7 节，属历史快照，由该片勘误统一说明。
