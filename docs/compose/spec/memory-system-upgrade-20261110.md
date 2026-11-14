# 记忆系统升级：抽取、经历、向量召回与归纳（2026-11-10）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/spec/memory-architecture-v1.md`（四层模型与管线）、
  `docs/spec/companion-architecture-v3-proposal-20261102.md` §5（记忆管线）、
  `docs/compose/spec/companion-optimization-backlog-20261102.md`（记忆借题清单）。
- 本片把「记忆足够优秀」这一条链上仍然空着的四段补齐：能抽出什么、一段对话算不算
  经历、语义不同的问法能不能召回、归纳到底说了什么。

## 1. 范围

六段，按依赖顺序：

1. **抽取扩容**：新增六类谓词（家人、宠物名字、近期计划、身体状态、最近经历、人生
   节点），并让一个子句可以陈述两件事（家里有只狗叫豆豆 = 有狗 + 狗叫豆豆）。
2. **前瞻记忆扩容**：双方约定（明晚我们继续写故事）与用户近期日程（我明天下午去
   面试）进入同一张 `prospective_intentions`，到期走既有 `intention_due` 生产者。
3. **经历（Episode）生命周期**：普通对话也能形成经历、跨轮续接、静置后停止吸收；
   已静置的经历仍可按标题被问句召回。
4. **独立向量召回**：词面一个候选都没有时，向量通道可以自己在活动缓存里找。
5. **归纳**：断言归纳写出事实本身（咖啡、茶），不再写「用户多次提及与 likes 相关的
   事」；新增按经历生成的 `episode_insight`。
6. **结构化抽取通道**：配置了决策模型时，把规则弃权的子句交给它做封闭选项分类，
   未配置时一次调用都不发生。

## 2. 设计

### 2.1 谓词与抽取

新增谓词（`core/src/sora/cognition/predicates.py`）全部是多值：

| 谓词 | 内容 | 例子 |
|---|---|---|
| `relation_person` | 亲属与亲近的人 | 我有一个弟弟 |
| `pet_name` | 宠物名字 | 我家猫叫咪咪 |
| `upcoming_plan` | 近期计划 | 我明天下午要去面试 |
| `health_state` | 身体状态 | 我最近有点感冒 |
| `recent_event` | 最近经历 | 我昨天加班了 |
| `milestone` | 人生节点 | 我去年毕业了 |

三条纪律决定了这些槽能收什么：

- **关系槽是封闭表**。`_KINSHIP` 只有称谓，所以「我有一个问题」继续弃权；
  用开集名词做关系槽会让每一个「我有一个…」都变成一个人。
- **状态与经历是封闭动词表**。`_HEALTH_TERMS`、`_EVENT_VERBS` 只收常见的自述
  症状与自述动作，「我最近有点累」「我今天很开心」「我昨天在书里看到」继续弃权。
  累与开心是状态，不是症状也不是事件。
- **计划要求时间词加意图动词**，并且值不能以状态词开头，所以「我明天会很忙」弃权。

复合子句：`RuleOutcome` 增加 `secondary`，`_match_rule` 在 has_pet 上先做嵌套切分
（狗叫豆豆 → 狗 + 豆豆），两半各自过与主值相同的守卫。一个子句可以在同一次提交里
产出两条断言。

撤回同步扩容：`我没有弟弟了`、`我明天不去面试了`、`我感冒好了` 各自撤回对应谓词。

### 2.2 前瞻记忆

`extract_user_intentions` 在原有提醒帧之后追加两条：双方约定
（`明晚我们继续写故事`）与用户日程（`我明天下午去面试`）。cue 取动作本身，因为
「写故事」是用户下次真的会再说出来的词。提醒帧保持原样，新增的两帧才受「动作不能
以状态词开头」的守卫约束——收窄提醒帧会让真实的「下次提醒我别忘带伞」消失。

`_due_at` 改成表驱动：日前缀（大后天/后天/明天/今天/今晚/下周/下个月/周末）加
时段后缀（早上/上午/中午/下午/晚上）。一切仍按 UTC 日期计算，结果不随机器时区
变化。

### 2.3 经历

`record_turn_episode_on`：

- 先把本会话里静置超过 `EPISODE_IDLE_CLOSE`（2 小时）的经历收成 `closure_state='idle'`；
- 还有 open 经历就续接（追加证据），没有就只在**这一轮产出了持久事实**时新开一段；
- 标题取用户原话前 24 字，摘要取事实的中文标签列表（没有事实时取原话前 80 字）。

`idle` 与 `closed` 分开：closed 是「有人宣布结束了」，idle 是「这段停下来了」。
`list_echoable` 同时读这两种里的 idle 与 open，memory_echo 生产者改用这个方法——
只读 open 会让「很久没聊完的话题」永远看不到任何东西（静置的经历恰好就是那个形态）。

`candidates_for` 从「只读 open + 标题整串出现」放宽到「status='active' 全部」加两条
确定性路由：标题整串出现在问句里；或**已经停下来的经历**的标题里至少有 4 个连续
汉字原样出现在问句里（「共同故事写到哪了」对标题「共同故事第三版」）。4 字是精确
重叠的下界，短于它会把「好的」这类短标题挂到任何一句话上；而这条路由不对仍在进行
的经历开放——一段进行中的对话与它的每一个追问都共享四字片段，放它进来等于把当前
这段经历换个名字再塞一遍提示词，还会挤占记忆预算。

共同写故事的回合归项目自己的经历（activity_id 指向项目），通用经历跳过它，否则
同一句话会同时长出两条经历。

### 2.4 独立向量召回

`VectorCandidateScope.active_space()` 是唯一一个不带词面窗口的构造：它让向量通道
自己找候选，词面窗口为空时也有一手。

边界写在三处：

- SQL 带与词面路由完全相同的 `_ANSWERABLE`（活动状态、来源存活、墓碑）；
- `classify_query_safety` 先过：任何向量命中都不得绕开安全检查；
- 问了具体对象的问题由词面路由拥有（相等性余弦证明不了）。问句只点了类别、没有点
  具体对象时（`predicate_only`），向量通道在**该类别与主体内**收窄后参与排序：
  「我喜欢什么」与事实没有一个共同字时仍能靠措辞不同的事实答上，同时不会扩到
  别的槽。`tests/test_memory_system_upgrade.py::test_vector_recall_reaches_a_paraphrase_inside_a_known_slot`
  钉住这一条。

`fuse_ranked_assertions` 增加 `allow_secondary_only`（默认 False）：默认语义不变
（secondary 不能加事实），只有这个已经自己过完资格门的调用方传 True。

运行时的顺序也改了：向量召回在 `metacog.assess` 之前完成，`action` 基于融合后的
候选。否则「词面为空 → 判定 abstain → 随后才融合 → 但答案门已经关上」。

独立召回一次最多扫 `ACTIVE_SPACE_SCAN_LIMIT`（400）条缓存：余弦是纯 Python 计算，
没有上限时一个用了两年的库会在每一轮把全部缓存扫一遍。

### 2.5 归纳

`maybe_induct_from_assertions` 改成读活动断言、按谓词分组、只归纳有至少两个不同对象
的谓词，文本写成「用户说过的喜欢：咖啡、茶（归纳自断言，非新事实）」。谓词标签来自
`_PREDICATE_EMBED`，不是第二份副本。

`induct_from_episodes` 只读 idle 或 closed 的经历：还在进行的对话不是可以回顾的东西。
每条 `episode_insight` 引用该经历的证据，所以忘记来源会连同这条归纳一起失效。
每条归纳自己开一个写事务——在只读连接上写的行永远不会提交，而一条「写成功」却不
没有真正写入的归纳会让下一次调用再写一遍（实测踩到过）。

### 2.6 结构化抽取通道

`StructuredModelClauseStrategy` 用既有的 `DecisionModel` 端口（System One 分类器），
把规则弃权的子句做成封闭选项分类：选项是全部多值谓词加 none。它继承的守卫与语义
策略完全相同——只看 `unclaimed_clauses`（已滤掉引文、转述、假设、疑问、虚构）、
只能产出已声明谓词、置信度上限 0.85（低于规则表的 1.0）、单值槽永远不在选项里。

`structured_strategy_from_env` 只在决策模型已配置时构造；零 Provider 时返回 None，
一次调用都不发生。

## 3. 改动面

| 文件 | 改动 |
|---|---|
| `core/src/sora/cognition/predicates.py` | 六个新谓词；三个新动词短语谓词 |
| `core/src/sora/cognition/encoding.py` | 新的共享词槽与规则帧；`RuleOutcome.secondary`；嵌套宠物名切分；三条撤回帧；`_due_at` 表驱动；约定与日程两帧 |
| `core/src/sora/cognition/retrieval.py` | 六个谓词标签、六条属性问句、六个查询原型 |
| `core/src/sora/cognition/extractors.py` | `StructuredModelClauseStrategy` 与工厂 |
| `core/src/sora/cognition/episode.py` | `record_turn_episode_on`、`close_idle_episodes_on`、`record_turn`、`close_idle`、`list_echoable`、宽化后的 `candidates_for` |
| `core/src/sora/cognition/candidate_scope.py` | `VectorCandidateScope.active_space` |
| `core/src/sora/cognition/indexing.py` | `_active_space_hits`（谓词收窄 + 共享资格门）与扫描上限 |
| `core/src/sora/cognition/ranking.py` | `fuse_ranked_assertions(allow_secondary_only=...)` |
| `core/src/sora/cognition/store.py` | `fuse_ranked_candidates` 透传；`get_assertions` 改用统一投影；`reinforce_assertions` |
| `core/src/sora/cognition/prospective.py` | `cancel_by_action_on`；到期比较改用 `julianday` |
| `core/src/sora/cognition/lifecycle.py` | 普通经历的失效补齐 `subjective_summary` 与 `closure_state` |
| `core/src/sora/cognition/reflection.py` | 断言归纳改写；`induct_from_episodes`；两个幂等键助手 |
| `core/src/sora/runtime/runs.py` | 通用经历写入提交；向量召回提前到 metacog 之前；日程用注入时钟 |
| `core/src/sora/app.py` | 空闲谷收拢静置经历并生成经历归纳 |
| `core/src/sora/application/life_loop.py` | memory_echo 改读 `list_echoable` |
| `shell/src/components/SettingsPanel.vue` | 六个新谓词的中文标签 |
| `evals/extractor_generality_cn_v1.json` | v4：56 个用例（新增 6 条 capture、4 条 abstain，GEN-C23 转为门禁通过） |
| `core/scripts/eval_extractor_generality.py` | 数据集版本 4 |
| `tests/test_memory_system_upgrade.py` | 62 条新用例 |

## 4. Verification

在 `core/` 下执行，ruff 0.16.8（与 `uv.lock` 一致）：

- `uv run ruff check src ../tests scripts ../scripts` → **All checks passed!**
- `uv run pytest -q -c pyproject.toml ../tests/test_memory_system_upgrade.py` → **62 passed**。
  覆盖：六类新谓词的抽取与弃权、嵌套宠物名、三条撤回、约定与日程的 due、状态句
  不成为计划、结构化通道的选项集合与未配置不构建、普通回合开出经历并续接、无事实
  回合不开经历、静置经历停止吸收但仍可回响、已静置经历按标题片段召回、断言归纳
  写出事实本身且幂等、经历归纳引用证据且幂等、独立向量召回、计划撤回在同一次提交里
  取消前瞻意图（端到端两轮真回合）、续接经历时摘要随回合增长且不重复、遗忘清空经历
  文本与闭包状态、按 id 读断言带事件时间与修正链后继、决策器的菜单由声明词表生成、
  结构化作息槽位保留频度词而名词槽位剥掉它、只由向量通道选进上下文的事实也记一次加固、
  跟进过的承诺不再被 cue 路径提议、墓碑化的来源不进到期生产者、一字撤回短语被拒绝、
  读不存在的意图返回 None、静置阈值拒绝 naive 时刻、超长摘要条目不抹掉已有摘要、
  重建切换后不留第二份世代缓存。
- 抽取器普适性门 `uv run python scripts/eval_extractor_generality.py` →
  **capture 39/39 = 100%，abstain 17/17 干净，gap 0**，dataset v4。
- `uv run pytest -q -c pyproject.toml ../tests/test_memory_encoding.py
  ../tests/test_predicate_labels.py ../tests/test_extraction_seam.py
  ../tests/test_query_interpretation.py ../tests/test_query_intent.py` → **255 passed**。
- 记忆与结构面合跑（architecture_layers / ddl_single_source / adr_tables /
  adr_packages / core_context_contract / ipc_dispatch 与 15 个记忆测试文件）→
  **568 passed**（27 个测试文件，含 13 个记忆测试文件与 5 个结构门）。
- `uv run python scripts/explain_hotpaths.py` → **HOTPATH_PLAN_OK**，词面路径计划未变。
- `uv run python scripts/doc_claims.py` → **DOC_CLAIMS_OK**。
- `uv run python scripts/shell_lint.py` → **SHELL_LINT_OK**。
- `uv run python scripts/shell_build.py` → **SHELL_BUILD_OK**（26 个 js bundle）。
- `uv run python scripts/e2e_memory.py` → **SHELL_E2E_OK**，18 步全过（真实 Core +
  真实 WS + 真实浏览器，含人格事实中文标签与记忆面板）。
- 全量 `uv run pytest -q` → **4615 passed / 10 skipped / 0 failed**，1133 秒，退出码 0。

## 5. 设计要点

**一件事的两份记录要一起关闭**：`upcoming_plan` 断言与 `prospective_intentions`
记录的是同一件计划。`cancel_by_action_on` 在撤回的同一次提交里把匹配的 open 意图
置为 `cancelled`，到期生产者因此不会再提醒一件用户已经取消的事。`cancelled` 与
`expired` / `completed` / `forgotten` 并列：遗忘是隐私动作，会连源证据一起立墓碑；
取消只表示这件事不存在了。所有读面都过滤 `status = 'open'`，所以取消一发生就同时
从每个表面消失。

**到期时刻是绝对时刻**：日历运算按调用方时区（运行时在调用点转本地，`SystemClock`
给 UTC），写进库前统一 `astimezone(UTC)`。库里的其他时间戳都是 UTC 字符串，比较
按字典序，带 `+08:00` 后缀的值与它们比会错 8 小时；`due_at` 的四处比较一律走
`julianday(...)`。

**独立向量召回接在同一道资格门上**：SQL 直接带 `_ANSWERABLE`（最早值问题用
`_HISTORICAL`），问句点了类别时再按 `predicate` / `subject` 收窄。指名了具体对象的
问句仍然弃权，因为相等不是余弦能证明的。独立通道选进提示词的事实补记一次
`assertion_retrieval_stats`（只记真正进入提示词、且词面没有记过的 id），所以这条
通道也能教会排序器。`get_assertions` 用与检索路由同一份投影，向量融合的事实因此
带上事件时间与修正链后继。

**经历摘要随回合增长**：续接时把新事实按中文标签并进 `subjective_summary`（去重、
按整条截断到 120 字），读回提示词与归纳时看得见整段经历。遗忘路径补齐
`subjective_summary = ''` 与 `closure_state = 'invalidated'`，与项目经历的失效路径
同形。

**决策模型看见的菜单由声明词表生成**：查询改写与结构化抽取共用
`predicate_description`，新增谓词自动出现在两边。`self._decision` 在构造
`ExtractionPipeline` 之前解析，结构化通道拿到的是真正生效的决策器。结构化通道对
名词型槽位剥掉前导频度副词（「我有时候喝咖啡」→ `喝咖啡`），对动词短语型槽位保留
（「我有时候跑步」→ `有时候跑步`，频度就是那条作息本身）。

**承诺的四条读面共用同一组过滤**：`propose`（cue 路径）与 `due_intentions`（到期
生产者）都过滤 `followed_up_at IS NULL` 与 `memory_tombstones`。跟进过的不再提，
墓碑化的来源不进主动开口——这两条以前只写在其中一条查询里。`get` 读不到行时返回
`None`，不再让 `NoResultFound` 从 `remember` 的返回路径上抛出。`cancel_by_action_on`
拒绝一字短语：那会命中每一条动作。

**时间词与到期时刻同表**：`_FUTURE_TIME` 里能抽出来的每个词都必须算出到期时刻。
`明晚` 拆成「明天 + 晚上」两段分别走日期表与时段表；`下周一到下周日` 按星期几
落到下一个自然周里对应的那天。词表里有一个词算不出 `due_at`，`due_intentions` 的
`due_at IS NOT NULL` 就把那条计划整条挡在到期生产者之外。

**计划与它的撤回抽到同一个值**：`upcoming_plan` 的动作短语剥掉句尾「了」
（「我明天要去面试了」→ `面试`），与撤回帧「我明天不去面试了」得到的值相等，
多值键才按值匹配得上。关系称谓帧排在 `has_pet` 之前：后者的「我家…」分支量词
可选，先跑会把「我家有弟弟」读成 `has_pet=弟弟`，关系帧对这类说法永远不可达。
一个子句同时产出主元组与嵌套名字时，后置的重要性线索落主元组
（`sentence_primary_keys`），不给嵌套名字。

**索引的三处记账与缓存对齐**：`_reconcile_space_dim` 先写库再置 `_dim_probed`，
写失败下一回合还会再试；`ensure_space` 行已存在时返回库里的 `model_id`/`dim`/
`distance`，而不是调用方手里那份启动占位的默认值；`drain_outbox` 的 `done` 与
`attempts+1` 两条更新都带 `AND state = 'pending'`，另一条 drain 已结算的行不会被
再改一次。cache hole 扫描一次最多排队 `_CACHE_HOLE_BATCH = 200` 条，剩下的下一轮
接上。`rebuild_index` 切换成功后删掉旧 generation 的缓存行：读面只看当前代，留着
只会随每次重建多存一整份。

## 6. 诚实清单

- `_due_at` 的日历运算用调用方传进来的时区，结果折成 UTC。调用方不传 `now` 时
  默认取本地时区；运行时显式传 `self._clock.now().astimezone()`。
- 独立向量召回的扫描上限是 400 条。更老的库会优先看最近写入的 400 条缓存；
  最早值问题反过来从最旧的 400 条开始扫。
- `EPISODE_IDLE_CLOSE = 2 小时` 与 `ACTIVE_SPACE_SCAN_LIMIT = 400` 都是声明的默认值，
  未经真实使用数据标定。
- 结构化抽取通道的概率门槛 0.6 与置信度上限 0.85 是声明的默认值，没有在真模型上
  标定过；本片只验证了「未配置时不构建」与「选项集合正确」两件事。
- `_title_run_in_query` 是词面重叠，不是语义匹配：同义改写（「合写的那篇」对「共同
  故事第三版」）仍然召回不到。
- 离线评测门 `c0-extractor-generality` 仍只跑规则加语义两路，没有把结构化模型通道
  纳入——它需要真实 Provider，而这道门是零 Provider 门。
- 配置了 embedding 的机器上，词面为空的回合会多一次查询嵌入调用（换取措辞完全不同
  的问句也能召回）。零 Provider 时这条路径一次调用都没有。
- 计划撤回按措辞匹配意图的 `action`（`instr(action, :phrase) > 0`）：用户换一种
  说法撤回（「面试不去了」对动作「面试」）能取消，完全改写措辞时取消不到。
- `_FUTURE_TIME` 里的每个时间词都能算出到期时刻；表外的说法（「下下周」
  「三号」）仍抽不出计划，与规则表其余部分同一限度。
- 结构化通道剥掉的频度副词是一份封闭词表（偶尔/经常/总是/每天…），不是通用语法：
  表外的频度表达仍会留在对象里。
- 没有做的：真模型端到端抽取质量验收、干净机验证、跨月真实使用下的经历切分质量。