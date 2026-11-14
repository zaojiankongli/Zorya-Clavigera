# P0-3 · 被推翻的事实能说出推翻它的是谁（调研 §3.1 P0-3 第一片）

> 调研出处：`new-architecture-and-astrbot-survey-20261031.md` §3.1 · P0-3
> 原文要求：「给断言补『何时为真 / 被什么推翻』的时间轴，并让检索能按时间窗过滤」

## 1. 现状核实——调研的两半各完成多少

| 要求 | 已存在 | 缺失 |
|---|---|---|
| 「何时为真」 | `event_time`（`occurred_at`/`recorded_at` COALESCE）既作投影也作排序信号；payload 里是 `t` 字段 | 检索**没有**时间窗过滤（无任何 `julianday` 范围 WHERE） |
| 「被什么推翻」 | `assertions.superseded_by` **列从 schema 第一天就在**；`_HISTORICAL` 路由也把 superseded 行捞回来 | **投影不带它、payload 不含它**——模型拿到的历史事实无法说「后来改成了X」 |
| 「重要记录保留原文」 | `evidence_quote`（`q` 字段，≤60 字符，E6 预算感知）已上线 | — |

所以本片先做**缺失里最便宜且最高价值的一半**：让 supersede 链真正流到模型。
时间窗过滤（NLU 重的日期解析）单独成片，见 §5。

## 2. 实现位置

| 层 | 改动 |
|---|---|
| 投影 | `_COLUMNS` 加 `a.superseded_by` |
| 数据类 | `Assertion.superseded_by: str | None` |
| 渲染 | `render_memory_fact(..., superseded_by_display=...)` → payload `"sup": "user:lives_in=北京"`；active 事实**没有** `sup` 键（缺席即诚实） |
| 接线 | `runs.py` 的 `_render_fact`：`successor_displays` 映射在本回合已检回的同一槽位里找 successor 的展示形式——** successor 按构造必在槽内，零额外查询** |

为什么 payload 里放的是**展示形式**而不是裸 id：模型要的是能直接说出来的事实
（`user:lives_in=北京`），不是要它再做一次检索——它没有任何理由发起那次检索。

## 3. 验证

| 项 | 读数 |
|---|---|
| `tests/test_memory_supersede_visibility.py`（新） | **6 passed** |
| 负对照 | 实现前 **4 红**：投影无列、数据类无字段、payload 拒绝参数、集成链断 |
| `test_memory_runtime` / `test_query_interpretation` | 49 passed |
| `ruff` | `All checks passed!` |
| 全量 `uv run pytest -q` | 首跑 **2 failed, 4147 passed**（2 红见 §3.3，修复后两门单独复跑均绿：sweep 4 passed、temp_root 24 passed）；测试总数 4149 = 4142 + 本片 6 + 1（接线门替换计数） |

### 3.1 测试固定什么

1. 投影带列（静态）；2. 数据类带字段（静态）；3. **集成**：`lives_in` 上海→北京，
   `以前落脚在哪` 返回**唯一的**历史事实（时间序查询本就只返回一条：earliest/latest），
   且 `superseded_by == successor.id`；4. payload 带 `sup`；5. active 事实**无** `sup`；
   6. **接线门**：`_render_fact` 必须传参（B4 教训：有 helper 无调用方 = 能力不存在）。

### 3.2 踩的坑（如实记）

- **第一个集成场景选错了谓词**：用 `likes`——它是 `MULTI_VALUED_PREDICATES`，
  咖啡→茶按设计**并存**而非推翻（独立偏好保留），旧的永远不会变 superseded。
  换 `lives_in`（单值槽）后链路立刻成立。教训：**测推翻要用单值槽**，
  多值谓词的语义是「并存」。
- **时间序查询只返回一条**是我先当成 bug 后读懂的既有语义（retrieval.py:983，
  earliest/latest 取一条）。测试改成断言 `len == 1` + 链在它身上——不是绕过，
  是把这个语义一并固定。


### 3.3 首跑全量的两红与修复

| 红 | 原因 | 修法 |
|---|---|---|
| `test_order_by_tiebreak_sweep` | 门禁按**行号**登记已知危险点；我在 `Assertion` 数据类加 4 行，把 `store.py:825` 的 retract 查询推到 `:829`——门禁当它是**新站点** | 按门禁自己的规程：核实是同一处查询（同子句、同 LIMIT 1），带日期注释重编号。这不是绕门禁——门禁文档写明「renumbering 前先重核实，站点真消失时重编号反而是错的」 |
| `test_temp_root` | 我的调试脚本（诊断 `以前落脚在哪` 为什么只回一条）用裸 `tempfile.mkdtemp()` 在 `core/` 留下两个 `s.db` 临时目录——**上一片刚犯过、刚写进文档**的同一个错 | 删目录 + 删调试脚本。同一个坑两次：调试脚本也该走 `sora.scratch.pin_scratch_root()`，或干脆用 pytest 的 `tmp_path`（本片最终诊断改用了内联打印，其实 pytest `-s` 一步就够） |

第二个红说明 P0-2 文档里「教训落在两处」少了一处：**教训不是落在文档里就完了**，
它得改变下一次的动作。这次没改变，门禁又替我付了一次学费。

## 4. 与既有「conflict」语义的关系

`_trace_purpose` 已有 `conflict` 分支（选中项含 superseded 时 trace 标 conflict）。
本片让 conflict 从「trace 里记了一笔」升级为「模型能说出冲突的两端」。

## 5. 诚实清单（未做）

- **时间窗过滤没做**（调研要求的另一半）：「上个月」「去年」这类自然语言时间范围
  需要日期解析进 query interpretation，是独立的 NLU 片；ISO 范围参数化检索
  也要先有调用方（e.g. `memory.search` 带日期）再接。
- **`sup` 只带一层**：A→B→C 链中 B 的 sup 指向 C，不会再走一步。一层足够回答
  「后来呢」；要完整历史需要新的检索意图（「全部历史」），不是在 payload 里塞链。
- **baseline 路径不带 sup**（`_append_baseline_facts`）：CRITICAL 基线按定义不被推翻
  （frozen-baseline 语义），这不是缺口。
- **真模型 e2e 未做**：离线模型不触发多轮记忆对话；supersede 链在单测层验证。