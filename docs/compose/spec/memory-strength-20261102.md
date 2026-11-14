# 记忆强度：提取加固与真实时间衰减（2026-11-02）

- 状态：**实现完成，验证见 §4**。
- 上游：`ai-companion-market-survey-20261102.md` §3.1（Persisto Mate 的
  ACT-R 形态：随真实时间衰减、成功提取加固）；与既有 salience 的关系：
  salience 是「用户明说重要」，强度是「相处中真的被用到」，两个信号独立。
- 一句话：常被想起的事实更容易被再次想起，久未使用的同类事实排序自然
  下降；这不是置信度变化，事实本身一个字节都不改。

## 1. 设计

- 新表 `assertion_retrieval_stats(assertion_id PK, selected_count,
  last_selected_at)`（迁移 `0063`，DDL 单源
  `ensure_assertion_retrieval_stats_tables`，ADR §5 memory_* 组已登记）。
- **写入**：`retrieve_assertions` 在 `trace_mode="persist"` 写检索痕迹的
  同一事务里，对本轮真正选入上下文的断言 upsert 计数。预览/评测
  （`ephemeral`）不产生加固。聚合行独立于痕迹行：痕迹供审计，计数供排序，
  将来清理痕迹不会抹掉加固历史。
- **读取**：候选查询经 `_STATS_JOIN`（主键 LEFT JOIN）带上
  `selected_count/last_selected_at`；`CognitionStore.get_assertions`
  同样带上，向量融合路径的候选不缺这两个字段。
- **评分**：`MemoryStrengthRanker`（`cognition/ranking.py`）：
  `log1p(selected_count) - 0.5 * log1p(距最近一次选中小时数)`。
  从未被选中的断言得 0（中性）：它们的先后由既有事件时间 tie-break
  决定，强度不重复造一个创建时间排序。衰减在评分时现算，
  无后台任务；时钟可注入。注册在 `ExplicitImportanceRanker` 之后：
  用户明说的重要性永远压过使用频率。
- **遗忘**：`invalidate_assertions` 删除受影响断言的计数行（纯派生数据，
  重新学习从新计数开始）；`sources.py` 的 assertion 闭包注释同步。

## 2. 刻意不做

- 不引入情绪加权衰减（salience 模块的纪律：不从情绪强度推断重要性）。
- 不做后台巩固任务（衰减是纯函数，评分时现算）。
- 不改事实置信度与内容（强度只排序，不修改认识状态）。
- 不从痕迹 JSON 现算聚合（痕迹无保留策略、会无界增长，每次检索展开
  JSON 是热路径上的 O(历史)）。

## 3. 改动面

| 文件 | 改动 |
|---|---|
| `core/src/sora/store/db.py` | 0063 迁移 + 单源 DDL |
| `docs/spec/companion-architecture-v2.md` | §5 memory_* 组登记新表 |
| `core/src/sora/cognition/store.py` | `Assertion` 两个新字段（默认值=未观测）；`get_assertions` 带统计 |
| `core/src/sora/cognition/retrieval.py` | `_STATS_JOIN` + 四处候选查询 + 同事务 upsert |
| `core/src/sora/cognition/ranking.py` | `MemoryStrengthRanker` + 默认注册 |
| `core/src/sora/cognition/lifecycle.py` | 遗忘闭包删除计数 |
| `core/src/sora/cognition/sources.py` | 闭包注释同步 |
| `tests/test_memory_strength.py` | 16 条测试 |

## 4. Verification

- `tests/test_memory_strength.py`：**16 passed**。覆盖：同事务计数与
  二次递增；ephemeral 不加固；只有被选中的断言计数；**负对照**——
  无强度信号时新事件在前，加固旧事实后旧事实在前（证明信号真的改变
  排序）；`get_assertions` 带统计；遗忘删除计数；固定时钟下的衰减、
  创建时间起算、重要性优先、时钟回拨不负年龄、非法 decay 拒绝。
- 结构门：`test_ddl_single_source` / `test_adr_tables` /
  `test_forget_propagation` / `test_architecture_layers` /
  `test_salience_cues` / `test_memory_time_window` /
  `test_memory_supersede_visibility`：**311 passed, 9 skipped**。
- `ruff check`：All checks passed。
- `tests/test_memory_retrieval.py` + 本片测试：**121 passed**（首跑抓出
  两处真问题并已修：无时区时间戳按 UTC 补齐；使用统计不参与事实相等性；
  从未选中的断言保持中性，不破坏事件时间 tie-break 的既有不变量）。
- `scripts/explain_hotpaths.py`：**HOTPATH_PLAN_OK**，stats 连接走主键
  索引（`SEARCH stats USING INDEX sqlite_autoindex_assertion_retrieval_stats_1
  LEFT-JOIN`）。脚本的查询镜像同步改为组合 join 常量，缺 join 会在
  计划读数前直接报错而不是静默漂移。
- C1 记忆评测（`scripts/eval_all.py --component C1`）：**EVAL_ALL_OK**，
  5 个离线组件通过、2 个 Provider 组件按零 Provider 纪律跳过，
  678 用例通过、0 失败（含 c1-memory-retrieval-contract 617 条）。

## 5. 诚实清单

- 强度只影响排序，不影响「能不能答」（ eligibility 与时间窗不变）。
- 衰减系数 0.5 是 ACT-R 文献常用值，未在本项目数据上标定；
  标定需要真实长期使用数据，离线评测只能证明机制方向正确。
- 向量融合路径里强度只做融合后的 tie-break（`fuse_ranked_assertions`
  的既有语义），不改融合主分数。