# 记忆 provider 切换与回滚流程（2026-11-18）

## 切换：native 到 independent

1. 停止核心进程。
2. 导出：`uv run python evals/memory_export.py --db %LOCALAPPDATA%\Sora\data\state.db --out memory-export.json`。
3. 导入：`uv run python evals/memory_import.py --db %LOCALAPPDATA%\Sora\data\memory-independent.db --source memory-export.json`。
4. 设置环境变量 `SORA_MEMORY_PROVIDER=independent`，启动核心。
5. 验证：日志出现 `SORA_CORE_READY`；`%LOCALAPPDATA%\Sora\data\memory-independent.db` 已创建；打开 `SORA_MEMORY_INJECT=1` 时回合提示词包含 provider 召回的记忆。

## 回滚：independent 到 native

1. 停止核心进程。
2. 设置环境变量 `SORA_MEMORY_PROVIDER=native`，启动核心。
3. 主库未改动，回滚后原有记忆直接可用。

## 数据边界

- native 的记忆在主库 `state.db`；independent 的记忆在独立文件 `memory-independent.db`。
- 切换只影响新写入与读取路径，两边数据都不会被删除。
- 从 independent 切回 native 时，独立库中新写入的记忆需要反向导出：`export_independent` 读取独立库的活动对象，再由 `import_records` 写入 native。
- 独立表不在迁移清单里，备份时需要同时备份 `memory-independent.db`。
- 往返演练会看到条数变化：independent 导入时按自己的冲突规则合并同键对象，同一主张、同一值的重复记录会合并为一条，反向导出只取活动对象。迁移以导出的 JSON 为准，导入后核对条数并记录合并数量；需要完整保留原始数据时保留 JSON 文件。

## 验收清单

- 导出条数与主库活动断言数量一致。
- 导入报告 `imported` 与 `total` 相等。
- 核心启动日志无异常，18791 监听正常。
- 共享契约测试 `tests/test_memory_contract_shared.py` 与 `tests/test_memory_contract_independent.py` 通过。