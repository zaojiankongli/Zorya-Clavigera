# 记忆 provider 默认选择决策（2026-11-18）

## 结论

默认使用 independent provider（2026-11-18 用户决定）。native provider 保留为对照实现与回退路径。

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

independent 的功能覆盖更完整（七类冲突、情节巩固、半衰期衰减、十维作用域与访问判定），短查询质量与 native 持平，SQL 条数相同。主分支已有它的数据路径（`memory-independent.db`）、导出导入与切换流程，用户选择以它为默认。

## 后续

1. 把 independent 的包迁入主分支，build_memory_provider 支持独立数据库路径。
2. 用共享契约与质量数据集复跑两套。
3. 真实长句与多轮对话下比较，再决定是否切换默认值。
4. 数据导出与导入已实现（memory/transfer.py）：native 的活动断言与情节可导出为记录，由 independent 导入；切换前跑一次导出与导入校验。

## 真实启动验证

- `SORA_MEMORY_PROVIDER=independent`：核心启动成功，`%LOCALAPPDATA%\Sora\data\memory-independent.db` 自动创建（65536 字节），18791 监听、SnowLuma 连接正常。
- 恢复默认 `native` 后核心再次启动成功。
- 独立 provider 的共享契约测试在主分支通过（`tests/test_memory_contract_independent.py`）。


## 2026-11-22 结论

native 已删除，默认选择不再是一个可切换的开关：两套在已验证的维度上没有差别，而 native 的
冲突分类、半衰期衰减、情节巩固与事件日志都没有。默认选择已从「两套里选一套」变成「只剩一套」。
具体改动见 `docs/spec/sora-overall-plan.md` 的 11.19 节。

## 2026-11-21 复测

默认仍是 independent：20 条与 50 条事实集上，recall 与 precision 都是 1.0，与 native 打平；
每次召回平均 SQL 3.0 对 4.0，多出的一条是检索痕迹写入；功能覆盖（七类冲突、半衰期衰减、
情节巩固、事件日志、十维作用域）仍然只在 independent 这边。

相对 native 唯一被量出来的准确度缺口是单值槽位：先「杭州」后「上海」，再查「杭州」，
native 返回 0 条，independent 仍返回旧值。原因在 `upsert_item` 按 `subject + predicate + object`
找前一条。改成按 `MULTI_VALUED_PREDICATES` 分档、单值谓词按 `subject + predicate` 判新旧之后，
两者在已验证的维度上无差别。复测脚本：`evals/memory_provider_compare.py`。