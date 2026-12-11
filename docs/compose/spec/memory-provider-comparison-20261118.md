# 记忆 provider 对比报告（2026-11-18）

## 范围

同一组长期记忆场景分别跑两套实现：

- native：`core/src/sora/memory/providers/native/provider.py`，投影现有 `assertions` 表，作用域记录在 `memory_scope_map`。
- independent：`memory-independent` 分支的 `providers/independent/`，自带事件日志、统一记忆对象与检索。

## 运行命令与结果

native：

```
uv run --project core python evals/memory_long_horizon_native.py
{ "cases": 3, "recall_accuracy": 1.0, "forget_hit_rate": 1.0, "scope_leak_rate": 0.0, "passed": true }
```

independent：

```
uv run --project core python evals/memory_long_horizon.py
{ "cases": 4, "recall_accuracy": 1.0, "conflict_accuracy": 1.0, "forget_hit_rate": 1.0, "scope_leak_rate": 0.0, "passed": true }
```

## 能力矩阵

| 能力 | native | independent |
| --- | --- | --- |
| 事实写入与召回 | 支持（assertions） | 支持（统一对象） |
| 关系记忆 | 支持（relationship 映射） | 支持（relationship 类型） |
| 情节与自传 | 支持 episode 写入与召回（episodes 表），自传未接入 | 支持（episode 巩固） |
| 冲突七类 | 依赖 assertions 既有规则 | 支持 ADD/REINFORCE/REFINE/SUPERSEDE/CONTRADICT/RETRACT/NOOP |
| 作用域隔离 | 支持（memory_scope_map） | 支持（多维 MemoryScope + AccessEngine） |
| 遗忘 | 支持（forget_assertion） | 支持（软删、硬删、衰减归档） |
| 衰减归档 | 未接入 | 支持（半衰期与 TTL） |
| 检索排序 | 活动断言顺序 + 文本包含 | 意图重排 + MMR + 预算分配 |
| 事件日志 | 复用 evidence_events | 独立 append-only 事件表 |
| 可重建 | 依赖现有迁移与断言来源 | 事件重放与投影重建 |

## 结论

两套实现都能通过基础场景：事实召回、遗忘、作用域隔离。独立实现在冲突分类、情节巩固、衰减与检索排序上覆盖更完整；native 与现有表、迁移和 CoreContext 的集成更直接，启动路径已经在真实核心上验证（migrations=0068_memory_scope_map）。

## 后续

1. native 补 episode 与 consolidate，把 `episodes` 表投影进统一契约。
2. 两套 provider 用同一份契约测试文件跑，输出统一报告。
3. 真实对话场景下对比召回质量与延迟，再决定默认 provider。

## 质量对比（20 条事实、10 个查询）

| 实现 | recall@10 | 平均命中条数 |
| --- | --- | --- |
| native | 1.0 | 1.0 |
| independent | 1.0 | 1.2 |

独立实现补齐单字与短词 token 后，recall 从 0.8 提升到 1.0；平均命中 1.2，比 native 略高，来自单字匹配的召回更宽。两套的召回质量已经对齐，后续用更大数据集观察精确率。

运行命令：

```
uv run --project core python evals/memory_quality_native.py
uv run --project core python evals/memory_quality_independent.py
```

## SQL 语句数对比（20 条事实、10 个查询）

| 实现 | 每次召回平均 SQL 条数 |
| --- | --- |
| native | 2.0 |
| independent | 2.0 |

native 把断言与作用域、情节与作用域各合并为一次 JOIN，召回共两次 SQL；independent 是一次记忆检索加一次检索痕迹写入。两套的 SQL 条数已经对齐。

运行命令：

```
uv run --project core python evals/memory_sql_count_native.py
uv run --project core python evals/memory_sql_count_independent.py
```

## 大规模质量对比（50 条事实、20 个查询）

| 实现 | recall@10 | precision@10 | 平均命中条数 |
| --- | --- | --- | --- |
| native | 1.0 | 1.0 | 1.0 |
| independent | 1.0 | 1.0 | 1.0 |

独立实现最初在 50 条规模下精确率只有 0.0875，原因是单字 token 匹配过宽；后来改为字面包含过滤，精确率与召回都到 1.0。真实长句仍需要语义召回，当前结论只适用于短查询。

## 长句召回

独立实现补了中文 bigram 回退：当查询不是字面包含时，若与记忆共享至少两个中文二元组且覆盖查询二元组的一半以上，视为相关。长句「用户喜欢喝什么咖啡」可以召回「用户喜欢喝咖啡」，短查询「食物0」仍然只命中对应条目。

native 也补了同样的中文 bigram 回退（`_matches`），两套实现的长句召回行为一致；语义改写仍需要 embedding。

## 多轮对话（10 轮）

| 实现 | 当前轮召回 | 跨轮召回 |
| --- | --- | --- |
| native | 1.0 | 1.0 |
| independent | 1.0 | 1.0 |

每轮写入一条事实并立即查询当前关键词与上一条关键词；两套都能跨轮召回此前写入的事实。这组场景只覆盖短关键词查询。

## 运行时作用域矩阵

两套 provider 各写入三条记忆（私聊、群聊、公开），在私聊、群聊、直播、公开四个场景下召回，统计泄露条目。

| 实现 | 场景数 | 返回条目 | 泄露 | 泄露率 |
| --- | --- | --- | --- | --- |
| native | 4 | 4 | 0 | 0.0 |
| independent | 4 | 4 | 0 | 0.0 |

脚本：`evals/memory_scope_matrix_runtime.py`。

## 50000 行压力（保留与清理）

| 实现 | 行数 | 召回 SQL | 衰减 SQL | 召回命中 |
| --- | --- | --- | --- | --- |
| native | 50000 | 2 | 1 | 10 |
| independent | 50000 | 2 | 2 | 10 |

independent 的衰减原先逐条 UPDATE（50001 条 SQL），改为一次批量 UPDATE 后降到 2 条。脚本：`evals/memory_scale_pressure.py`。
## 语义召回（硅基流动 BAAI/bge-m3）

配置：`SORA_EMBEDDING_BASE_URL=https://api.siliconflow.cn/v1`、`SORA_EMBEDDING_MODEL=BAAI/bge-m3`、`SORA_EMBEDDING_API_KEY`、`SORA_VECTOR_RETRIEVAL=1`。

验证：写入「用户喜欢喝咖啡」与「用户每天跑步」，查询「我平时爱喝什么饮品」返回「用户喜欢喝咖啡」，`vector_recall` 为 true。脚本：`evals/memory_vector_recall.py`。

50000 行压力下向量写入与检索尚未复测，下一步补。
## 50000 行向量检索

| 行数 | 向量条数 | 检索 SQL | 命中 |
| --- | --- | --- | --- |
| 50000 | 200 | 2 | 1 |
| 50000 | 5000 | 2 | 1 |

脚本：`evals/memory_vector_pressure.py`。
## 多语言语义召回

三条记忆分别为中文、英文、日文；三条对应语言的查询各自命中自己的记忆（top1 全部正确）。脚本：`evals/memory_vector_multilingual.py`。

## 2026-11-21 复测

脚本：`evals/memory_provider_compare.py`（在 `core/` 下 `uv run python ../evals/memory_provider_compare.py`）。
两套 provider 跑同一份 fixture（20 条与 50 条事实）与三个行为探针；SQL 用 SQLAlchemy
的 `before_cursor_execute` 计数，包含检索痕迹写入。

| 项目 | native | independent |
| --- | --- | --- |
| 20 条事实，10 个查询：recall / precision / 平均命中 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| 50 条事实，20 个查询：recall / precision / 平均命中 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| 长句召回（「用户喜欢喝什么咖啡」） | 命中 | 命中 |
| 每次召回平均 SQL 条数 | 3.0 | 4.0 |
| 作用域隔离（群作用域查询是否带出私聊条目） | 不泄露 | 不泄露 |
| 单值槽位换值（先「杭州」后「上海」，再查「杭州」） | 0 条（旧值退场） | 0 条（旧值退场） |

两套的字面门禁现在共用 `sora.memory.text.bigram_overlap`，对原文计算中文二元组。

单值槽位这一格原来是 independent 落后：`upsert_item` 按 `subject + predicate + object`
找前一条，城市名换了之后 object 也变了，两次写入都成为新条目，`memory_conflicts` 留空。
现在判据是检索词表 `_PREDICATE_EMBED`：只有既在词表里、又不在
`MULTI_VALUED_PREDICATES` 里的谓词才按单值槽位处理，即按 `subject + predicate` 找
前一条，置信度相同时把「两条并存」改判成「换值」，旧条目退场。
多值谓词（`likes`、`has_pet` 等）两套都按追加处理；词表里没有的谓词（如世界主张的
`claim`）同样按多值处理——它的 subject 与 predicate 全都一样，按单值会让后一条把
前一条顶掉，一份分享的三句话只剩最后一条。这两类是各自踩过的坑，写在判据里而不是
靠两条平行的名字表。

结论：检索质量、单值槽位、作用域隔离都已打平，SQL 差一条检索痕迹；功能覆盖仍是
independent 更宽（七类冲突、半衰期衰减、情节巩固、事件日志、十维作用域）。