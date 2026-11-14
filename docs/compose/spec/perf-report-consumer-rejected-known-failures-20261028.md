---
feature: 每次快速跑的性能报告，`compose_offline_report` 都读不了——校验器的语义和生产者不一致
status: done（真 bug，端到端复现并修好）；schema_version 1 → 2
updated: 2026-10-28
---

# P-333 那个「没人消费」的报告，其实有人消费，而且一直读不了

## 1. 起点：一条我记过两次、三遍没做的边界

P-308 的边界：

> **`schema_version` 仍是 1** 却加了字段，**JSON 消费者（`compose_offline_*`、趋势脚本）没有审计**。

P-332 的边界又写了一遍同一件事。这一轮把它做掉。

## 2. 审计结果：不是「容忍新键」的问题，是语义不一致

消费者是 `sora/reporting.py::_validate_performance_suite`，它**会重算并比对**：

```python
expected_gating_failures = [
    row["id"]
    for row in results
    if row["status"] == "MISSING"
    or (row["status"] == "FAIL" and row["gates"])
]
```

而 P-307 让**生产者**故意把 known failure **排除**在 `gating_failures` 之外。两边对同一件事给了
不同答案。实测：

```
known failure only    -> VALIDATOR_REJECTS: performance suite gating_failures mismatch
ordinary failure only -> VALIDATOR_ACCEPTS   gating=['cancel-latency']
```

**后果**：`uv run python scripts/compose_offline_report.py --performance-suite <任意一次快速跑>`
**必定抛错**——因为快速跑里 `privacy-restore-drill` 每次都会红（它是 known failure）。

**这不是「消费者可能不支持新键」，是一条每天都会踩到的坏命令。** 它从 P-307 起就坏了，
因为**没有人在这之后跑过 compose 那一步**。

## 3. 修法

**① 校验器用生产者的规则**（`known failure` 不 gate）：

```python
or (row["status"] == "FAIL" and row["gates"] and not row.get("known_failure_active"))
```

**② 契约文本仍由目录校验**（防篡改的方向保留）：

```python
if row.get("known_failure") != spec.known_failure: raise ...
if row.get("known_failure_until") != catalog_until: raise ...
if row.get("known_failure_active") and row["status"] != "FAIL": raise ...
```

**③ 判据归谁**：`known_failure_active` 是**报告**说的（它取决于跑的那一天），目录只提供文本与日期。
校验器若用「今天」重算，会**拒绝掉昨天在契约边界另一侧生成的报告**——那是错的。

**④ `schema_version` 1 → 2。** 1.x 期间报告加了 `known_failure`、`known_failure_until`、
`known_failure_expired`、`expired_known_failures`，**而且 P-307 改变了 `gating_failures` 的语义**
却没说——这正是两边漂移的方式。现在读报告的人能知道手上是哪一版契约。

（`performance-metric` 是**另一种**报告类型，它自己的 `schema_version` 保持 1。）

## 4. 验证

### 4.1 单元层（回归固定）

```python
def test_a_performance_suite_carrying_a_known_failure_is_readable():
    suite = build_performance_run_report(... privacy-restore-drill FAIL ...)
    assert suite["gating_failures"] == []
    _validate_performance_suite(suite, DEFAULT_PERFORMANCE_REGISTRY)   # 之前抛 ValueError
```

外加两支：`schema_version: 1` 被拒；行里的 `known_failure` 与目录不符被拒。

**负对照（实跑）**：把校验器改回「FAIL 且 gates」→

```
ValueError: performance suite gating_failures mismatch
FAILED ::test_a_performance_suite_carrying_a_known_failure_is_readable
```

**正是修复前那条命令的报错原文。**

### 4.2 端到端（真的跑那条命令）

```
$ uv run python scripts/compose_offline_report.py \
    --quality-report ../dist/_quality.json \
    --performance-suite ../dist/_suite.json \
    --out ../dist/_profile.json
OFFLINE_PROFILE_OK quality=1 performance=0 suite=yes regressions=0 gate_failures=0
exit=0
```

## 5. 边界

- **只审计了 `compose_offline_report.py` 这一条消费链**：`compose_offline_trend.py`、
  `stmt_attribution.py` 的产物、以及任何读 `dist/perf-suite*.json` 的外部脚本**没有逐个查**。
- **`schema_version` 升到 2 会让旧报告被拒**：`dist/` 里 P-333 之前生成的 JSON 现在读不了。
  它们是过期产物，**我认为拒绝是对的**，但这确实是一个破坏性变更，写在这里而不是让它悄悄发生。
- **没有跑真实的 `perf_all --quick --json-out` + compose 串联**：我用生产者直接生成的套件报告
  做了端到端，**省掉了那 190 秒**，但也没有验证 `perf_all` 写盘那一段。
- **无真机**。