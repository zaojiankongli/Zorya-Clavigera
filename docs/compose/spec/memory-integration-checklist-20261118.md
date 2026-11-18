# 记忆系统合并与集成清单（2026-11-18）

## 分支状态

- `refactor/arch-alignment`（主分支）：完整记忆系统，包含 `MemoryPort`、native 与 independent 两套 provider、十维作用域、四张图、八条不变量、策略版本、导出导入与运行时接入。
- `memory-independent`（独立分支）：独立设计与实现的原型线，与主分支共享 `contract.py`、`scope.py` 与独立 provider；主分支新增的 `graphs.py`、`invariants.py`、`policy.py`、`transfer.py` 只在主分支。

## 合并顺序

1. 以主分支为基线，运行 `tests/test_memory_*.py` 与结构门禁，确认 41 项通过。
2. 独立分支的后续改动按文件对照合入；`contract.py` 已同步，`providers/independent/store.py` 已同步十维与批量衰减。
3. 切换默认 provider 前按 `memory-provider-rollback-20261118.md` 做导出与导入。

## 文件清单（主分支）

| 文件 | 作用 |
| --- | --- |
| `memory/contract.py` | `MemoryPort` 契约与数据结构 |
| `memory/scope.py` | 十维 `MemoryScope`、`AccessContext`、`AccessEngine`、`Projection` |
| `memory/policy.py` | 八条策略规则清单与 `access-v1` 版本 |
| `memory/invariants.py` | 八条不变量校验器 |
| `memory/graphs.py` | 归属、知情、关系、传播四张图 |
| `memory/transfer.py` | native 与 independent 的导出导入 |
| `memory/providers/native/provider.py` | 默认 provider，投影现有表 |
| `memory/providers/independent/` | 独立实现（事件日志、统一对象、冲突、巩固、衰减） |
| `memory/runtime.py` | provider 工厂 |

## 验证命令

```
cd core
uv run python -m pytest -c pyproject.toml -q ../tests/test_memory_native.py ../tests/test_memory_contract_shared.py ../tests/test_memory_contract_independent.py ../tests/test_memory_provider_factory.py ../tests/test_memory_transfer.py ../tests/test_memory_injection.py ../tests/test_memory_scope_access.py ../tests/test_memory_scope_access_independent.py ../tests/test_memory_graphs.py ../tests/test_memory_invariants.py ../tests/test_memory_policy_matrix.py ../tests/test_memory_long_query_native.py
uv run python scripts/doc_claims.py
```

## 已知差异

- 主分支复制文件时部分文件末尾缺少换行，不影响导入与测试。
- 独立分支没有 `graphs.py`、`invariants.py`、`policy.py`、`transfer.py`；这些属于主分支的实现与运维工具。
- 两套数据存储分离，迁移以 `memory/transfer.py` 与导出 JSON 为准。