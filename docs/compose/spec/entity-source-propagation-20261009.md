# entity 来源传播：名字被遗忘后实体不再进上下文（2026-10-09）

- 状态：已实现（[S5] 已回填，2026-10-09）
- 服务目标：G3/P3（用户要求遗忘的东西不再从任何投影里回来）
- 路线图归属：§11.1 自述遗留的收口；A1 注册表的最后一个未接面
- 前置：care 来源传播（`care-source-propagation-20261007.md`，trace 闭包先例）；
  `KNOWN_UNCOVERED_PROPAGATION` 注册表与 fail-closed 完备性检查
- 不做：`observations` 的传播（见 [S4]——该表当前没有任何生产读面）；
  `attention_focus` 的实体槽（forget 事务已整表清空，无残留路径）

## [S1] Problem

「我叫阿策」经回合抽取（`predicate == "name"`）派生 `entities` 行 + `entity_aliases`，
`runs.py` 每回合调 `candidates_for` 把命中别名的实体注入模型上下文
（`ContextItem(kind="entity_alias")`）。但派生路径**不记录任何来源**：
- `runs.py` 两处 `_post_commit_derived`（回合后派生，holder 里有 `evidence_id`
  却没传给 `resolve_or_create`）；
- `ipc/server.py` 的 `ENTITY_RESOLVE`（用户显式解析，同样无来源）。

于是用户遗忘「我叫阿策」这条证据后：断言本体关闭（name/name_avoid）、
onboarding 昵称清空（`clear_forgotten_nickname`）——**但实体与别名照活**，
下一回合「阿策」仍命中 `candidates_for` 继续进 prompt。这是
`KNOWN_UNCOVERED_PROPAGATION` 上最后一个登记项。

### 为什么不能照抄 care 的 trace 闭包（独立设计的实义）

care 的写入发生在认知提交事务里，`commit_traces` 已记 `pref_id` ↔ 证据。
entity 的写入在提交**之后**的只读派生段（`_post_commit_derived` 明确注释
「projections; a failure here never rewinds the committed owner state」），
不属于任何 owner 的 commit——trace 闭包无账可查。实体是多对多聚合
（多次提及共用一行），行级生命周期语义也不同（`active/merged` 而非投影
status）。**闭包键应是「派生它的事实证据」而非 trace 变更 id**。

## [S2] Design

### 事实链（先落账，再谈闭包）

1. **迁移 0038**：`_ensure_column(conn, "entity_aliases", "source_evidence_id",
   "TEXT")`——可空；`entity_aliases` 是别名→实体的映射行，派生来源记在
   别名行上（一个别名一条派生记录，实体行是聚合）。不另建新表：本仓
   先例（interests/culture/inner/care）都是「目标表补列」，且别名行
   粒度恰好等于「一次派生」。
2. **写面带账**：`EntityRegistry.resolve_or_create` 加可选参
   `source_evidence_id: str | None = None`——新插别名行时落该列；
   既有别名命中（`created=False`）不动来源（首个来源保留；多源支持
   属过度设计，见 [S4]）。`add_alias` 同加该可选参（实现时补的：
   多别名实体的第二别名也来自证据派生，不留账则第二来源的遗忘
   关不掉它）。`runs.py` 两处派生调用传
   `source_evidence_id=holder.get("evidence_id")`（legacy 路径传局部
   `evidence_id`）；IPC `ENTITY_RESOLVE` 不传（用户显式操作非证据派生，
   保持 NULL——语义上等同「无账」，遗忘不闭，与「用户手动建的不被
   自动遗忘连坐」一致）。
3. **规则**（sources.py，`action="source_column"` 家族——行上有来源列的
   闭包走这里，先例：prospective_intentions）：
   - 遗忘证据 → `entity_aliases` 中 `source_evidence_id IN :ids` 的行删除
     （别名是纯映射，无投影文本，删除比置空干净；`memory_tombstones`
     落 `target_type='entity_alias'`）；
   - 删后**孤儿实体关闭**：`entities` 行若**不再有任何别名**（含
     merged 指向它的不算），置 `lifecycle_status='forgotten'`、
     `canonical_label=''`，tombstone 落 `target_type='entity'`。
     仍有其他别名的实体存活——多对多聚合的正确闭包粒度是「该来源
     派生的别名」，不是整个实体。
4. **读面 fail-closed**：`candidates_for` 已带
     `lifecycle_status='active'`（现状即可，新增 forgotten 自然被滤）；
     `resolve_or_create` 的 alias 查询已同款。**无读面改动需要**。
5. **摘除登记**：`KNOWN_UNCOVERED_PROPAGATION` 删 `entity` 条目（变空 dict）。
   entity 不在 `COMMIT_OWNER_INVENTORY`（不经 committer），完备性检查
   的口径不受影响；`_KIND_TABLES` 不加 kind（闭包挂在既有 `evidence`
   kind 的 source_column 家族下，注册表按 kind 的完备性测试仍绿）。

### 闭包实现位置

`forget_assertion` 的闭包序列里、`invalidate_projections` 之后加
`_close_derived_entities(conn, evidence_ids, reason, now)`：
- 集中一处 SQL（别名删除 + 孤儿关闭 + 两组 tombstone），不分进
  `invalidate_projections`（那是 episode/reflection 的引用图扫描，
  语义不同）；
- 与 prospective_intentions 的内联 UPDATE 同层（forget 事务内）。

### 不随本片改的，如实记

- `_post_commit_derived` 的派生段**不改造进认知提交**（把派生搬进
  commit_many 是架构级变更，超出本片「遗忘能关掉」的目标）；
- `observations` 表不动（无生产读面，[S4] 记账）；
- `merge` 后的别名行来源列不动（merge 语义是实体合并，不是来源派生）。

## [S3] Verification（计划）

| 检查 | 覆盖 |
| --- | --- | 
| `tests/test_entity_source_propagation.py`（新增）：提交回合派生实体（带 evidence_id）→ forget 该证据 → 别名删除、实体 forgotten、`candidates_for` 不再命中、tombstones 两类落账；多别名负对照（第二个别名来自另一证据 → 遗忘第一个证据实体仍活）；IPC 显式解析（无来源）→ 遗忘不闭（固定边界） | 行为 |
| `tests/test_forget_propagation.py` 完备性用例：KNOWN_UNCOVERED 变空后，注册表仍对全部 `_KIND_TABLES` kind 覆盖（既有断言自动变严） | 注册表 |
| 迁移：MIGRATION_IDS + `_apply_0038` 登记与顺序；`test_schema_upgrade` 派生断言自动覆盖 | schema |
| `eval_all.py` / `ruff` / 全量 pytest / `doc_claims.py` | 常规门 |

## [S4] Limitations / not accepted

1. 存量别名行（迁移前）来源列为 NULL：遗忘关不掉，需要按 created_at
   人工审计（与 care 存量行同口径）。
2. `observations` 表无生产读面也无来源闭包：Perception.record 仍是
   无账写入。若日后接入读面，须先补来源（独立切片）。
3. 一个别名只记首个来源：同别名被多个证据再次派生时，遗忘其一不闭
   （首个来源仍活）。多源留账需别名-证据关联表，属过度设计，不做。
4. IPC `ENTITY_RESOLVE` 派生的实体永不因遗忘关闭（用户显式操作）；
   未来若提供实体管理 UI，关闭走显式操作而非传播。

## [S5] Verification（实际执行结果）

2026-10-09 实测（机器：本开发机；数字为当轮命令输出）：

- `test_entity_source_propagation.py` 4 条：**4 passed**。实现过程抓到并修正两处：
  ① 闭包孤儿判定初稿写成「实体已无任何别名」，在 DELETE 前执行恒假——改为
  「有将被删的别名、且没有能在删除后存活的别名」（NULL 来源的别名算存活，
  正确挡住 IPC/存量边界的连坐）；② 多别名测试夹具初稿误用
  `resolve_or_create`（按别名精确匹配，造出第二个实体而非第二别名）——
  夹具错误暴露的是 `add_alias` 不留账的真实缺口，补了可选来源参数。
- `test_forget_propagation.py` 12 条 + `test_care_source_propagation.py` 3 条 +
  `test_entity_attention.py`/`test_integration_c4.py`/`test_episode_shared_history.py`/
  `test_schema_upgrade.py`：全过（合计 38 passed 的定向回归）。
  `KNOWN_UNCOVERED_PROPAGATION == {}` 成为被断言的正向不变量（想再往清单里
  塞条目，得先跟这条测试说明理由）。
- 迁移：`MIGRATION_IDS` 现含 0038；`test_schema_upgrade` 的
  `recorded == set(MIGRATION_IDS)` 自动覆盖。handoff 迁移计数段 36→37
  （doc_claims 按脚本输出订正后 DOC_CLAIMS_OK）。
- ruff 全范围：All checks passed（初跑 2 错：E501/F401，均已修）。
- 全量 pytest：**1771 passed, 9 skipped, 3 xfailed**（基线 1767 + 本片 4）。
- `eval_all.py`：EVAL_ALL_OK（13 过 4 provider-skip；790 cases passed）。
- `doc_claims.py`：DOC_CLAIMS_OK（37 migrations）。
- 读面审计：`candidates_for` 与 `resolve_or_create` 的 alias 查询都带
  `lifecycle_status='active'`，forgotten 实体自然被滤——本片无需读面改动，
  由测试 1 的 candidates 断言固定。
