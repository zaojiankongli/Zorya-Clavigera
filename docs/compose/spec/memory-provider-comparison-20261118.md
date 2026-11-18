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
| independent | 0.8 | 0.8 |

independent 的差距来自 token 化对单字查询与部分短词的覆盖不足；native 的字符串包含召回更宽。这组差异说明检索分词需要统一，后续把独立实现的 token 化补上单字与短词，再复测。

运行命令：

```
uv run --project core python evals/memory_quality_native.py
uv run --project core python evals/memory_quality_independent.py
```
