# 记忆 provider 默认选择决策（2026-11-18）

## 结论

默认使用 native provider。independent provider 保留为可替换实现，等主分支完成迁移与独立数据路径后再评估是否切换。

## 依据

| 维度 | native | independent |
| --- | --- | --- |
| 短查询质量（20 条与 50 条数据集） | recall 1.0，precision 1.0 | recall 1.0，precision 1.0 |
| 长句召回 | 字面包含，长句弱 | 中文 bigram 回退，长句可用 |
| 每次召回 SQL 条数 | 2.0 | 2.0 |
| 记忆类型 | fact、relationship、plan、self、emotion、skill 映射断言；episode 单独 | 事件日志加统一对象，类型覆盖完整 |
| 冲突与衰减 | 依赖 assertions 既有规则；衰减按保留期 | 七类冲突、半衰期衰减、归档 |
| 运行时集成 | 已接入 CoreContext、生活循环与可选注入 | 尚未进入主分支运行时 |
| 数据位置 | 现有数据库表 | 独立数据库文件 |
| 风险 | 类型覆盖有限，长句召回弱 | 数据与现有表分离，迁移与备份需要单独处理 |

## 理由

native 的集成成本最低，已经通过真实核心启动、CoreContext 契约、生活循环与注入端到端测试；短查询质量与 independent 持平。independent 的功能覆盖更完整，但主分支没有它的数据路径，切过去会让现有记忆数据与运维流程断开。

## 后续

1. 把 independent 的包迁入主分支，build_memory_provider 支持独立数据库路径。
2. 用共享契约与质量数据集复跑两套。
3. 真实长句与多轮对话下比较，再决定是否切换默认值。
4. 数据导出与导入已实现（memory/transfer.py）：native 的活动断言与情节可导出为记录，由 independent 导入；切换前跑一次导出与导入校验。

## 真实启动验证

- `SORA_MEMORY_PROVIDER=independent`：核心启动成功，`%LOCALAPPDATA%\Sora\data\memory-independent.db` 自动创建（65536 字节），18791 监听、SnowLuma 连接正常。
- 恢复默认 `native` 后核心再次启动成功。
- 独立 provider 的共享契约测试在主分支通过（`tests/test_memory_contract_independent.py`）。
