---
feature: handoff-20260922-after-11.3
status: handoff
updated: 2026-09-22
implementation-baseline: 1242d86
implementation-state: uncommitted-worktree
---

# 交接：11.3 已收口，下一片是 11.4

> **2026-09-22 晚更新：本文件仍有效，但有一处已过时。**
> 迁移执行器在本文件写成之后又被改过一次：手写的 20 段 `if MIGRATION_ID not in applied` 分支链
> 已换成 `_STATIC_MIGRATIONS` + `_numbered_migrations()` 表驱动计划，每段不再重读
> `schema_migrations`，WAL pragma 也移到了连接事件上。
> 迁移名单单一来源（`MIGRATION_IDS`）这条结论不变，还多了一个 `0024_hotpath_indexes`。
> 见 [handoff-20260922-perf-polish.md](handoff-20260922-perf-polish.md)。

给下一个智能体。先读本文件，再读文末列出的规格。不要从 M0 重做，不要删测试套件。

## 用户要求与实际处理

用户先要求跑测试。随后发现失败来自过期断言，要求「删除测试，再按文档改造升级，并写交接记录」。

没有删除测试。失败的是两份手抄迁移名单停在 `0019_care_identity`，数据库已经应用到 `0022_episode_shared_history`。删掉断言会让「跑了哪些迁移、顺序是否正确、第二次是否为空」失去检查。按路线图第 12 节，行为变化应补回归，而不是删掉检查。

已做的改造是把迁移名单收成一处：

- 权威名单：`core/src/sora/store/db.py` 的 `MIGRATION_IDS`。
- `core/src/sora/store/backup.py` 的 `ALL_MIGRATIONS` 改为 `list(MIGRATION_IDS)`。备份和跨设备包的 `migrations_expected` 因此从 `0019` 对齐到 `0022`。
- `tests/test_core.py`、`tests/test_vault_store.py` 改为 `assert first == list(MIGRATION_IDS)`。

新增迁移时只改 `MIGRATION_IDS`，并在 `apply_migrations()` 增加执行函数。不要再抄一份字符串列表。

## 当前产品位置

提交基线仍是 `1242d86`。C1、11.2、11.3 都在未提交工作区，都只是本地切片，不是里程碑验收。

| 切片 | 状态 | 记录 |
|---|---|---|
| 11.1 记忆可靠性 | 本机已验证，未提交 | [c1-memory-continuity.md](c1-memory-continuity.md) |
| 11.2 统一认知提交 | 本机已验证，未提交 | [c2-cognitive-commit.md](c2-cognitive-commit.md) |
| 11.3 共同历史 | 代码和 7 项测试已在工作区；2026-09-22 核对通过并回填路线图 | [c3-episode-shared-history.md](c3-episode-shared-history.md) |
	| 11.4 检索与索引 | 影子重建、过滤 trace、固定中文 FTS、显式承诺已接通。时序/矛盾/拒绝臆造由 `facts_for_query` 约束。查询/事实 embedding 走 `status-predicate-v3`，无约束最近邻另加余弦下限 0.78。配置后 outbox 用编码后的事实文本回填空向量。词法解析不到谓词时，运行时可对封闭谓词原型做余弦分类再走 `interpreted_as`。likes/dislikes 用口语示例句；职业、宠物、季节是未记录原型。时序词含「从前」；「什么/啥」后的类别字必须出现在原型文本里。六问 `VECTOR_RAW_GATE` 现为 pass；实服 `VECTOR_REWRITE_GATE` 现为 pass；`VECTOR_OPEN_REWRITE_GATE` 现为 fail（户口本）。仍不是开放域验收，不进入 11.5 | [c4-retrieval-index.md](c4-retrieval-index.md) |

11.3 已接通的入口：共同故事回合在 `core/src/sora/runtime/runs.py` 创建或继续 Episode；生命周期在 `core/src/sora/cognition/episode.py`；多视角评价在 emotion 的 `add_episode_appraisal`；遗忘关闭在 `core/src/sora/cognition/lifecycle.py`。

不要把 11.3 说成完整记忆系统。没有用户可见的修正历史界面，跨日证据只是同一数据库的再次读取，不是真实睡眠或重启。

## 下一片怎么做

按路线图 11.4，不要跳到 Vault、语音或形象，也不要因为六问 `VECTOR_RAW_GATE pass` 就进入 11.5。

	还没验收的缺口仍是开放域语义质量。有界原型改写已接通：likes/dislikes 用口语示例句，「她平常爱吃啥」落到 likes，「她不爱吃啥」落到 dislikes；职业、宠物、季节是未记录原型。时序词含「从前」等历史词；「什么/啥」后的类别字必须出现在原型文本里，否则拒答。`VECTOR_REWRITE_GATE pass` 仍是封闭原型集，不是开放域 NLU。`VECTOR_OPEN_REWRITE_GATE fail` 才是出集改写的诚实结果：户口本仍分类为空，需要世界知识才能落到姓名。不要为户口本加正则、示例句或再调一次下限来宣称 11.4 通过。入口仍是实际上下文装配：版本化中文预处理、实体/时间/Episode 候选、按配置融合 embedding；承诺保存为 Prospective Intention，到期或情境线索只提出候选。索引必须完成缓存回填、outbox 追平、影子 generation 校验和切换，失败能回退。已有非空旧向量不会自动按 v3 重算。

2026-09-22 已补上索引重建，不再只递增 generation。`EmbeddingIndexStore.rebuild_index` 把有效 assertion 缓存写入 `old + 1` 影子代；复制行数与过滤后的旧代一致才把 `embedding_spaces.generation` 切过去。墓碑、非 active、待删除目标不复制。校验失败时删除影子行，旧代保持 active。待删除行只在切换成功后从旧代清掉。`tests/test_embedding_outbox.py` 5 项通过。

同日继续补了两块。`retrieve_assertions` 的 trace 对未入选候选写 `filter_reason`（主体/谓词不符、对象不精确、无字面匹配）。`ProspectiveStore` 使用迁移 `0023_prospective_intent`：`propose` 先把已过 `due_at` 的 open 行改为 expired，再只返回仍 open、线索出现在本轮用户话里、且来源未被墓碑的意图。`complete` / `forget` 之后再次提出不会返回它们。

随后把意图从测试表接到运行时。`extract_user_intentions` 只认显式「下次…的时候提醒我…」「明天/后天/今晚提醒我…」「下次/以后提醒我…」。`RunController` 在统一认知提交里与记忆同一事务写入，记下承诺的那一轮不把自己提出来；遗忘来源证据时把仍 open 的意图标 forgotten。测试在 `tests/test_memory_encoding.py`、`tests/test_prospective_intent.py`、`tests/test_episode_shared_history.py`。

过期迁移名单断言已从 `tests/test_core.py` 与 `tests/test_vault_store.py` 删除。两个函数仍检查首次迁移非空、第二次为空。权威顺序仍是 `MIGRATION_IDS`，不要再把名单抄回测试。

中文检索由 `_ATTRIBUTE_QUESTIONS` 识别属性问句，`facts_for_query` 再按状态和时序词裁集合：最早/以前看 superseded，现在只看 active，没有对应谓词就空。`retrieve_assertions`、`vector_candidates` 和评测脚本共用这一函数。`RunController` 装配上下文时调用 `search_active`，开启 embedding 后只在策略仍允许的 FTS 选择上，对 `encode_query_for_embedding` 的文本取查询向量并重排，空选择不请求。统一提交把 assertion id 放进 holder；回合后 `catch_up` 追平 outbox。`memory_retrieval_traces.purpose` 现标 `rewrite`、`reference`、`temporal`、`conflict`；没有命中时仍是 `answer` 且 `selected` 为空，这就是拒绝臆造，不另造 purpose。修复证据在选中行的 `source_evidence_id`。`preprocess_chinese` 现带 `PREPROCESS_VERSION=cjk-space-v1`，未知版本抛错。embedding 文本版本是 `EMBED_TEXT_VERSION=status-predicate-v3`：短 `query:` / `passage:` 词串，当前/最早用互斥时效词，住址编码不带「时效现在」，颜色问句只编码「颜色」，否定词不写。无约束最近邻走 `nearest_or_abstain`，下限 `VECTOR_ABSTAIN_MIN_COSINE=0.78`；策略门不用这个下限。configured 时 `drain_outbox` 对空 payload / 重建留下的空行调用 `encode_fact_for_embedding`，HTTP 在 SQLite 事务外；disabled 时写成 null 向量且不请求。环境变量配齐时，Core 启动才把 `PROVIDER_STATUS["embedding"]` 翻成 configured。2026-09-22 用用户环境的 SiliconFlow 复跑样本，密钥未写入仓库或本文。profile=`siliconflow`，地址=`https://api.siliconflow.cn/v1`，embedding=`BAAI/bge-m3`（1024 维），rerank=`BAAI/bge-reranker-v2-m3`。`FTS_GATE pass`，`FUSED_GATE pass`，无约束 `VECTOR_RAW` 六问均通过（住址 0.5957、颜色 0.5541 被下限拒绝）；`VECTOR_RAW_GATE pass`；策略门 `VECTOR_GATE pass`，脚本退出 0。`VECTOR_RAW_GATE pass`、`VECTOR_GATE pass` 和时序四条通过都不是验收。未配置时运行时仍是 disabled。

索引删除后，`rebuild_index` 从仍 active 的 assertions 主库补进影子代，不只依赖旧缓存。`drain_outbox` 遇到 generation 与当前 space 不一致、目标已墓碑或已非 active 的任务会标 dropped，不写回缓存。测试在 `tests/test_embedding_outbox.py`。

	这仍不是开放域改写。词法路径对「人家平时怎么叫她」「她平常爱吃啥」「她不爱吃啥」「她养了什么」仍空；configured 时运行时把原句对 `PREDICATE_PROTOTYPES` 做余弦分类，再把规范问句交给 `interpreted_as`。likes/dislikes 用口语示例句；职业、宠物、季节是未记录原型。时序词走 `_earliest_query`，现含「从前」。问句里「什么/啥」后的类别字必须出现在原型文本里。实服 `VECTOR_REWRITE_GATE pass`（爱吃/喝落到 likes，不爱吃落到 dislikes，宠物/季节拒答）。`VECTOR_OPEN_REWRITE_GATE fail`（7 句 1 失败：户口本仍为空；从前自称落到旧名，外号/听歌/上瘾拒答）。`VECTOR_LIBRARY_RAW_GATE pass` 仍是下限拒答。不要把 `VECTOR_RAW_GATE pass`、`VECTOR_GATE pass`、`VECTOR_REWRITE_GATE`、`VECTOR_OPEN_REWRITE_GATE`、时序四条通过或本记录写成 11.4 验收完成。

验收至少要覆盖：

- 固定中文多日用例：改写、指代、时序、矛盾更新、修复证据、拒绝臆造。
- 检索 trace 说明候选来源、过滤原因和最终进入上下文的内容。
- 意图过期、完成或遗忘后不再重复触发。
- 关闭向量仍可走 FTS。
- 删除索引后能从有效主库和缓存重建。
- 重建过程中的遗忘、迟到任务和 space 不匹配不能把失效内容恢复回来。
- 真实 embedding 另记 profile、版本和样本。替身或离线向量不算实服验证。

做完后写 `docs/compose/spec/` 交付记录，再把路线图 11.4 从「待实施」改为实际验证范围。未测项写明。

## 验证命令

在仓库根目录执行。不要裸跑 `uv run pytest`，否则配置根是仓库根，`asyncio_mode = auto` 不生效，异步测试会被误报成「async def functions are not natively supported」。2026-09-22 这次误报约 189 个。

```powershell
uv run --project core pytest -c core/pyproject.toml -q
uv run --project core --directory core ruff check src ../tests
uv run --project core --directory core python scripts/acceptance_smoke.py
```

	2026-09-22 接上查询向量来源后全量曾是 **475 passed**。显式承诺接入回合后曾是 **490 passed**。接上共享检索策略后曾是 **491 passed**。`status-predicate-v3` 后仍是 491 passed。事实缓存回填后曾是 **495 passed**。同日接上有界原型改写后全量是 **497 passed**（176.20s），`core/` 下 ruff 通过。查询向量来自 `core/src/sora/ports/embedding.py`，只读环境变量，输入是 `encode_query_for_embedding`；`vector_candidates` 先走 `facts_for_query`，再只在允许的 id 内重排。configured 时 drain 用 `encode_fact_for_embedding` 填空向量。词法解析不到谓词时，运行时把原句对 `PREDICATE_PROTOTYPES` 做余弦分类，再把规范问句交给 `interpreted_as`。likes/dislikes 用口语示例句；职业、宠物、季节是未记录原型。时序词含「从前」；「什么/啥」后的类别字必须出现在原型文本里。同日从用户环境复跑 `eval_embedding_chinese.py`：`BAAI/bge-m3` 1024 维，`BAAI/bge-reranker-v2-m3`，`status-predicate-v3`。`FTS_GATE pass`，`FUSED_GATE pass`，`VECTOR_RAW_GATE pass`（住址 0.5949、颜色 0.5543 被 0.78 下限拒绝），策略门 `VECTOR_GATE pass`，退出 0。`VECTOR_REWRITE_GATE pass`（爱吃/喝落到 likes，不爱吃落到 dislikes，宠物/季节拒答）。`VECTOR_OPEN_REWRITE_GATE fail`（7 句 1 失败：户口本，不计入退出码）。`VECTOR_LIBRARY_RAW_GATE pass`。密钥没有写入仓库。这不是 11.4 验收，不要进入 11.5。对话里出现过的密钥应作废。未跑 `pnpm build`。冒烟早前为 `ACCEPT_SMOKE_OK`，core `0.1.1`，六类 Provider disabled；这次全量之后没有重跑冒烟。

## 不要做的事

- 不要删除 `tests/` 或把失败用例标成 skip 来变绿。
- 不要从 M0 或 `milestone-m0-c5.md` 的 `delivered` 重新开工。那些报告不是当前验收。
- 不要把 `rebuild_index` 的 generation + 1 写成索引已可重建。
	- 不要把 `VECTOR_RAW_GATE pass`、策略门 `VECTOR_GATE pass`、`VECTOR_REWRITE_GATE pass`、`VECTOR_OPEN_REWRITE_GATE fail` 或时序四条通过写成 11.4 验收。封闭原型加示例句不是开放域语义检索。不要为户口本加正则或示例句。
- 不要在未配置时连接 Chat、TTS、ASR、Embedding、Vision、Omni。
- 不要把 token 放进 URL 或日志。
- 不要提交，除非用户明确要求。当前 master 上已有大量与本交接无关的未提交改动。

## 建议技能

- `using-superpowers`：先确认是否已有项目技能覆盖本任务。
- `verification-before-completion`：声称测试通过之前，自己跑上面的命令。
- `test-driven-development`：11.4 的回填、影子切换和失效恢复先写失败测试。
- `systematic-debugging`：如果再次出现大面积 async 误报，先查 pytest rootdir，不要改产品代码。
