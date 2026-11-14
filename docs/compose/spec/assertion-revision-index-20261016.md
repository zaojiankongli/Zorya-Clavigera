---
feature: assertion-revision-index
status: implemented; verification recorded in §4
updated: 2026-10-16
baseline: 7d22e07
implementation-state: code landed 2026-10-16 (D/E/F + §2.2 site-2 补全；§5 未验收条款不变)
---

# 逐条 revision → 活的 source_revision 与 outbox 水位

本片关掉路线图 §11.4 里那句明确的验收条件：

> 完成缓存回填、outbox 追平、影子 generation 校验/切换及回退，**不能只递增计数**。

在此之前，`embedding_cache.source_revision` 是一根**写死的 0**：每一行缓存都声称自己
来自「版本 0」，而没有任何东西会去比较它是否还是当前版本的向量。于是
`catch_up` 只补 `vector IS NULL` 的空洞，一个**已经变了含义的事实**能永远留着旧向量；
`rebuild_index` 的验收是**记录条数相等**，而条数相等恰恰在「某一行带的是旧向量」时照样
成立；`index_progress.confirmed_cursor` 记的是 `now`（一个时间戳），读起来像水位，
其实没有下界语义。

本片把 revision 从「装饰性字段」变成**索引正确性的依据**：事实侧每条 assertion 有
自己的 `revision`，缓存侧记下向量**是从哪个 revision 算出来的**，读路径则把
「缓存版本 ≠ 当前版本」的行**排除在候选之外**。条数是结果，不是证据；证据是逐行的
版本一致性。

## 1. 为什么 0 是有意义的，而不是占位符

迁移给 `assertions` 加 `revision INTEGER NOT NULL DEFAULT 0`。
**0 不是「还没实现」的占位值，它承担一条兼容语义**：

- 迁移前的历史行，事实侧是 `0`；
- 迁移前写下的历史缓存行，来源侧也是 `0`；
- 两者**相等**，所以历史数据不会被误判为过期，迁移不需要回填、也不会在升级瞬间
  让整库缓存集体失效；
- 迁移之后的**任何一次写入**都会 bump 到 `>= 1`，于是「这次写入之后的旧向量」
  与「新事实」立刻不再相等——**过期是自动可判定的**，不需要额外的时间戳比较。

把新行 born at `1`（而不是从 0 开始新老混在一起）是同一道理：写入即产生一个
**可区分的**新版本号。

## 2. 冻结接口

### 2.1 A. Schema：`0051_assertion_revision`

- 迁移 id `0051_assertion_revision`，追加在 `MIGRATION_IDS` 末尾
  （当前末尾是 `0050_life_day`）。
- 只加一列：`assertions.revision INTEGER NOT NULL DEFAULT 0`，走 `_ensure_column`。
- **不新建表**。因此 ADR §5 表组**不需要新增任何行**——这一列长在已经列在表组里的
  `assertions` 表内部（见任务 T-DOCS 第 2 部分对 §5 的确认要求）。
- 建表单源纪律照旧：DDL 仍只声明一次，迁移与 store 的 `ensure_schema` 共用同一入口
  （`tests/test_ddl_single_source.py` 守）。

### 2.2 B. 四个 bump 站点

`revision = revision + 1` 只在**能改变这个事实对索引意味着什么**的写路径上发生。
本片恰好四处：

| # | 站点 | 触发 | 语义 |
|---|---|---|---|
| 1 | `cognition/store.py` 的 `INSERT INTO assertions` | 新事实写入数据库 | 新生行 **born at revision 1**（不是 0） |
| 2 | `cognition/store.py` 的 `UPDATE`（`source_evidence_id` / `confidence` 列） | 同一事实的证据或置信度被修正 | 事实的**支撑**变了，旧向量不再代表它 |
| 3 | `cognition/store.py::_retire_assertion` | supersede / retract | 事实**退出**当前状态，缓存必须跟上 |
| 4 | `cognition/lifecycle.py` 的 forget / delete 路径 | 遗忘 / 删除 | 同上；遗忘来源后派生向量不得继续命中 |

这张表是**接口的一部分**：任何将来的写路径只要可能改变「这个事实对索引意味着什么」，
就必须进这张表并 bump；否则它写出的行会带着一个与缓存相等的 revision，而缓存里
装的是错的向量。

### 2.3 C. `Assertion` dataclass 与读取

`cognition/store.py::Assertion` 追加**尾部**字段 `revision: int = 0`（尾部 + 默认值，
保持既有位置参数调用不破）。`get_assertions` 的 SELECT 增加 `a.revision`，
`_assertion_from_row` 取值。**读出来的 revision 是后续一切比较的基准**。

### 2.4 D. `cognition/indexing.py::EmbeddingIndexStore`

四个改动点，各自对应一个具体的错误模式：

**(1) `_embed_missing_payloads(rows)` → `(vectors, failed, embedded_revisions: dict[str, int])`。**
返回值新增 `embedded_revisions`：**每个向量是从哪个 revision 算出来的**。这是整片的关键
——有了它，写入侧才有东西可比。注意签名从「两个返回值」变成「三个」，调用点必须同步。

**(2) `drain_outbox`：来源 revision 门。**
在写事务里按行读 `status, revision`：

- 把字面量 `0` 换成 `source_revision = <该行当前 revision>`；
- upsert 子句加 `DO UPDATE SET vector, source_revision, updated_at`
  （否则**重新 embed 一个已变的事实**永远修不好：行还在，向量被覆盖，
  source_revision 却留着旧值）；
- **门**：若向量来自 provider，且 `embedded_revision != 当前 revision`，
  **不写**。该 outbox 行留 `pending` 并计入 `skipped`。
  理由一句话：**一个向量绝不能被存放在它不是从那个 revision 算出来的版本之下**。
- 返回值**仍然恰好是 `processed / skipped / failed` 三个键**（不增不减，
  既有调用方与测试的契约）。

**(3) `_enqueue_null_cache_rows`：空洞条件从「空」扩到「旧」。**
条件变成 `(c.vector IS NULL OR c.source_revision <> a.revision)`。
这一条让 `catch_up` 从「只补空缓存」升级为「**也治过期向量**」——正是本片存在的理由。

**(4) `rebuild_index`：追平 + 逐行版本校验 + 原子切换 + 回退。**

- **(a) 追平**：在打开切换事务**之前**先把 pending outbox 排干，且是**有界循环**
  （`while processed > 0`，最多 20 批）。provider 调用**绝不能**在切换事务里——
  事务里做网络调用会把持锁时间交给对端。
- **(b) branch 2** 写 `a.revision`，替换字面量 `0`。
- **(c) 影子校验加逐行版本一致性**：除 `copied == expected` 之外，
  还要求 `COUNT(*) ... c.source_revision <> a.revision` 必须为 **0**。
  这一条直接封掉「条数相等但某行带旧向量」——ADR §5.2 明令「不能只比较两边记录总数」，
  而计数校验单独存在时**恰恰会放过**这种行。
- **(d) `index_progress.confirmed_cursor` = 该 space 下 `done` 的 `index_outbox`
  行的 `rowid` 十进制最大值**，即**真实 outbox 水位**，不再是 `now`。
  语义差别是实质的：时间戳给不出「到哪一行为止已经确认」的下界，rowid 最大值可以。
- **(e) 返回 dict 新增 `stale_rows` / `drained` / `confirmed_cursor`，
  **不删除任何既有键**。

**`stats()`** 新增 `confirmed_cursor` 与 `confirmed_generation`，既有键保留。

### 2.5 E. 读门：`VectorCandidateHit.source_revision`

ADR §5.1 的契约原文是：

> `Hit` 返回 `memory_id, source_revision, raw_score, metric`；不返回权威正文。

本片把 `source_revision` 真正接上：

- `candidate_scope.VectorCandidateHit` 追加**尾部**字段 `source_revision: int = 0`，
  并纳入 `as_trace()`（trace 是这套东西的可回读证据）。
- `vector_candidate_hits` 的 SELECT 增加 `c.source_revision`，
  并**排除 `c.source_revision <> a.revision` 的行**。
- 这条读门与 §2.4(3) 的 enqueue 门是**两层**：enqueue 门防止过期向量被列出，
  读门保证即使库里已有过期行也**不会**进入候选。修一处不代表另一处安全。

### 2.6 F. `cognition/vector_eval.py`

把写死的 `source_revision 0` 换成 **fixture 里那条 assertion 的真实 revision**。
否则评测 fixtures 会系统性地造出一批「必然被读门排除」的缓存行，
量出来的不是质量，是自己的过期判定。

### 2.7 G. IPC

`index_stats` 已经直接返回 `stats()`，因此新字段经**既有** `index.state` 到达应用，
**不需要改 handler**。这一条是刻意记录的：新能力必须进 IPC/运行时，但「进」不等于
「新加一条命令」。

### 2.8 H. 既有测试的编辑（由 Lead 持有）

新行为会让**测试里手工 seed 的** `embedding_cache` 行变成过期行（它们的
`source_revision` 是 0，而 assertion 的真实 revision 是 1+）。因此需要同步 seed 的
测试由 Lead 编辑，测试作者不碰既有测试文件：

- `tests/test_goal_types.py` 的迁移尾部 pin → 新 id；
- `tests/test_embedding_outbox.py` 的 seed 改用 assertion 的真实 revision
  ——**注意**：该用例的 fusion-refusal 属性是关于 `status` 的，不是关于 staleness 的，
  所以它必须在改动后**继续通过**，而读门由**一条新用例**覆盖；
- `tests/test_episode_shared_history.py`、`tests/test_memory_continuity.py` 的 seeds；
- 交接文档迁移计数 49→50 属本文档 owner。

## 3. 不变量（本片承诺的，可逐条证伪）

1. **新行 born at 1**：迁移后写入的每条 assertion，`revision >= 1`。
2. **写入即过期**：任一 bump 站点写入后，该 fact 的既有缓存行
   `source_revision <> a.revision` 成立，因而被 enqueue 门与读门**同时**排除。
3. **向量只能存在它被算出的版本之下**：不存在
   `c.source_revision != 它被 embed 时的 assertion.revision` 的缓存行。
4. **追平先于切换**：`rebuild_index` 的 provider 调用不发生在切换事务内部。
5. **条数相等不是通过条件**：影子校验里 `c.source_revision <> a.revision` 的行数必须为 0。
6. **cursor 是水位不是时间**：`confirmed_cursor` 等于 `done` outbox 行的 rowid 最大值，
   因此单调、可比较、可作为下界。
7. **迁移不需要回填**：0 与 0 相等，升级不使既有缓存集体失效。
8. **返回键集合兼容**：`drain_outbox` 仍是 `processed/skipped/failed`；
   `rebuild_index` 与 `stats()` 只增键不减键。

## 4. Verification

**已跑（2026-10-16）。** 代码落地后由 Lead 执行 V1–V4、V6（真实读数见下表），
V5 归 verifier2。下表 `结果` 一列只登记 Lead 亲手跑出的原样数字；V5 由
verifier2 回填。**在回填之前，本文档不主张 V5 通过。**

| # | 命令（`core/` 下） | 执行人 | 结果 |
|---|---|---|---|
| V1 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_embedding_outbox.py` | Lead | **PASS** 17 passed（2026-10-16，与 V2 合并运行共 72 passed） |
| V2 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_goal_types.py ../tests/test_episode_shared_history.py ../tests/test_memory_continuity.py` | Lead | **PASS**（2026-10-16，与 V1、test_candidate_scope.py 合并运行 72 passed in 15.58s） |
| V3 | `uv run python -m pytest -c pyproject.toml -q`（全量） | Lead | **PASS** 2710 passed / 9 skipped / 3 xfailed / 0 failed（2026-10-16 第三轮全量，含 §4.1 三处修复后；前两轮红点均记录于 §4.1） |
| V4 | `uv run ruff check src ../tests scripts ../scripts` | Lead | **PASS** All checks passed!（ruff 0.16.8 == uv.lock） |
| V5 | `uv run python scripts/doc_claims.py` | verifier2（本文档 owner） | 待回填 |
| V6 | 新用例：读门排除过期行、`drain_outbox` 的 revision 门、`confirmed_cursor` 等于 outbox rowid 最大值、影子校验逐行 revision | Lead | **PASS** `../tests/test_assertion_revision.py` 16 passed in 3.48s；另 retrieval 面（test_memory_retrieval/test_prospective_intent/test_query_interpretation/test_open_retrieval_provider）149 passed in 25.93s |

### 4.1 落地过程中发现并修复的三处（记录于此，防止读数被误读）

1. `upsert_assertion` INSERT 路径返回的 `Assertion` 未带 `revision`（默认 0，库里是 1），
   首跑让 vector_eval 全部被读门排除（accuracy 0.2）。修复：返回对象显式 `revision=1`。
   这是规格 §2.3「读出来的 revision 是后续一切比较的基准」自身的缺口。
2. `test_perf_hotpaths.py::test_upsert_assertion_repeat_path_stops_at_four_statements`
   预算 4 → 5：重述路径新增一条真实语句（revision bump UPDATE）。预算的语义是
   「合并三读为四」的结构赢，不是「重述必须零写」；revision 契约要求重述落一条
   UPDATE。测试 docstring 已更新说明该语句的存在理由。
3. `retrieval.py::_COLUMNS` 漏选 `a.revision`：`Assertion(**values)` 落默认 0，
   检索副本与 `upsert_assertion` 返回值不再相等（全量二轮在
   `test_interpreted_as_rewrites_paraphrase_without_new_regex` 抓到）。同因顺带补齐
   `critical_baseline_assertions`/`list_active_assertions` 两个逐行构造点的
   `a.revision` 选择，闭合「新字段必须处处选择或默认」的要求。

纪律：以上读数**不得**由本文档作者代填或转述；只写 Lead 给出的原样数字。
本片**不主张验收结论**——见 §5。

## 5. 未验收（本片**不**证明什么）

本片证明的是**索引记账的正确性**：版本号在写路径上真的在动、过期行真的被排除、
水位真的是水位。它**不**证明下面任何一条：

- **真实语义检索质量**。全部验证走 scripted / mock provider 与固定 fixture；
  「向量能不能找到该找的东西」不是本片的问题，也不因本片变好。§11.4 的
  Provider 质量门槛**不据此关闭**。
- **开放域重要度识别**。与 revision 无关，仍按 §11.4 既有诊断读数看待。
- **真实 provider profile**。本片没有连接任何真实 embedding 服务；
  `SORA_EMBEDDING_*` 未配置时零请求的既有契约不变，但那不等于「真 provider 可用」。
- **§11.4 的带限制验收项**。§11.4 保持「带限制验收」状态：真实 Provider 复跑、
  开放域语义质量、以及 H1–H6 真人/外部条件项**都不因本片落地而完成**。
- **跨后端/换库的端到端切换**。本片校验的是本地 SQLite 侧影子代的逐行版本一致性；
  真实 Milvus 等外部后端的 `ensure_space/upsert/delete` 契约测试不在本片范围。
- **删除的传播**。墓碑路径在有墓碑用例覆盖，但本片没有新增
  「删除后派生索引全面收敛」的纵向证据。

**结论措辞**：本片落地后应表述为「缓存回填与 outbox 追平**不再是只递增计数**，
且有逐行版本证据」，而不是「11.4 已验收」。
