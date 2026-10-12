# 上下文压缩（H3）：发送给模型前的视图层有界化

状态：实现中。来源：Hermes 五阶段压缩（hermes-borrowing-design-20261012.md §1 H3）。
前置：12afd0d（H1+H2+H9——context item 稳定性分层 + `build(window_tokens)` 钳制）。

## 0. 问题

`RunController` 每轮拉最近 40 条消息作为 history（`runs.py` 的
`_BUDGET_INPUT_ALLOWANCE_TOKENS = 8000` 只是预算**记账**的粗估余量，
不是发送内容的上界）。40 条中间消息每条可以任意长（Omni 转写、长工具
轮的助手消息），所以原始窗口按 token 是无界的：长会话里第 N 轮的输入
成本随单条消息长度线性增长，且没有任何机制保护「最初的相遇」和
「最近的对话」这两个情感上最重要的区段。

## 1. 设计

### 1.1 形状修正（对照 Hermes 五阶段）

Hermes 的阶段一「剪旧工具结果」在 Sora 无对应物：工具结果不进
`messages`（它们是 cognitive evidence，经 `recent_tool_evidence` 贡献者
按预算竞争）。Sora 的 history 只有 user/assistant 文本消息。所以
五阶段收窄为三阶段，且全部零 LLM：

| Hermes 阶段 | Sora 对应 | 本片 |
|---|---|---|
| 剪旧工具结果 | 无对应物（evidence 走贡献者预算） | — |
| 头保护 | 首轮完整保留（初次见面） | ✅ |
| 尾保护 | 最近对话优先保留 | ✅ |
| 中段 LLM 摘要 | 中段截断 + 单条压缩（`[早前对话已压缩]` 标记） | ✅（零 LLM 版） |
| 增量摘要更新 | 下轮重新计算（无状态，见 1.4） | — |

LLM 摘要阶段**刻意不做**：Sora 的长期记忆系统（cognitive assertions +
检索管线）已经承担「事实跨会话保留」的职责，压缩摘要若再写事实副本
会与记忆系统形成双事实源。原始窗口只欠一个**有界性保证**，不欠一个
第二记忆。这条与设计文档 §1 H3 的「阶段四走 resolve_face」表述相比
是收窄——落地时发现 LLM 摘要的真正风险（事实双源）大于收益（中段
老消息的信息大多已进记忆），故本片只做零 LLM 的有界化；若后续评测
发现中段信息丢失影响对话质量，再评估摘要阶段。

### 1.2 位置：视图层，不改库

压缩发生在 `runs.py` 的 history 读取之后、构造模型 history 列表处。
SQLite 是单机事实库（硬约束），原始行永不丢；压缩只影响「这一轮
发给模型什么」。

### 1.3 新模块 `runtime/history_view.py`

```python
@dataclass(frozen=True, slots=True)
class HistoryView:
    messages: tuple[dict, ...]        # 发给模型的 (role, content)
    original_count: int               # 读到的原始条数
    kept_head: int                    # 头保护保留的条数
    kept_tail: int                    # 尾保护保留的条数
    truncated_messages: int           # 单条压缩的消息数
    estimated_tokens: int             # 压缩后估算
    head_ids: tuple[str, ...]         # 头保护消息的 id（可追溯）

def build_history_view(
    rows,                              # MessageRow 列表（已排除当前轮）
    *,
    max_history_tokens,                # 上界（来自调用方）
    head_keep,                         # 头保护条数（默认 2）
    tail_keep,                         # 尾保护条数（默认 8）
    per_message_cap,                   # 单条压缩阈值+上限（默认 1200 字符）
) -> HistoryView
```

算法（确定性，零 LLM，可独立单测）：

1. 空或总量未超界 → 原样返回（`kept_head=kept_tail=original_count`，
   `truncated_messages=0`）——短会话零行为变化，这是兼容性锚点。
2. 超界时分区：头 = 前 `head_keep` 条，尾 = 最后 `tail_keep` 条，
   中段 = 其余。
3. 中段消息逐条压到 `per_message_cap` 字符（保留开头，结尾加
   `…[早前内容已压缩]` 标记——模型可识别的诚实降级，不是静默截断）。
4. 头尾保护的消息**永不压缩**（哪怕单条超长——保护的意义就是完整）。
5. 若压缩后仍超界：从中段**最旧**开始整条丢弃，直到有界或中段清空
   （中段清空后头尾仍在——保证永不无界，也永不丢首末）。
6. 连续性：若中段某消息被整条丢弃，在模型 history 里它的位置放一条
   `assistant` 占位 `[此前的部分早期对话未展示]`（仅一次，防止模型
   把不连续当成对话损坏）。头/尾之间不插占位。

### 1.4 无状态：为什么不做增量摘要缓存

Hermes 的摘要可以增量更新是因为它有会话级缓存对象。Sora 每轮独立
调 API、无进程内缓存（H1 的决策），所以每轮重算是唯一正确的形状
——有界性由算法保证（第 5 步），成本是 O(history) 的确定性计算，
可忽略。无状态也意味着没有「旧摘要失效」的一致性问题。

### 1.5 上界从哪来

`RunController` 常量 `_HISTORY_VIEW_MAX_TOKENS = 2000`（估算口径与
`estimate_token_cost` 一致：`len//4`）。这个数与
`_BUDGET_INPUT_ALLOWANCE_TOKENS = 8000`（记账余量）同量级但独立
——记账余量覆盖 persona+context+history 的**粗估**，history 视图
上界是**实际发送内容**的硬保证。FaceSpec 窗口元数据仍是开放项
（不虚构数值），所以取保守常量；将来 FaceSpec 有窗口字段后改为
`min(常量, face_window)`。

### 1.6 可观测

`timing.increment("history_view_original_count" / "history_view_kept_count"
/ "history_view_truncated_messages")`；`HistoryView` 本身是纯数据，
测试直接断言。

## 2. 验收（设计文档 §1 H3 的验收映射）

1. **200 轮注入首轮 token 有界**：注入 200+ 条长消息，模型收到
   `system + history + user_text` 的估算 token ≤ 上界 + 头尾保护条数
   的自然长度（头 2 + 尾 8 条即使每条 1200 字符也不超过
   10×300 + 2000 = 5000 token）——精确断言：压缩后 history 估算
   ≤ `max_history_tokens`（除非头+尾本身超界，此时断言它们完整在场）。
2. **头两轮完整在场**：注入长会话，`head_ids` 的原始内容逐字节等于
   视图输出对应位置。
3. **可追溯**：`HistoryView` 的计数（original/kept/truncated）可断言；
   timing 计数器写入。
4. **短会话零行为变化**：总量未超界时输出与旧逻辑（原样传递）逐条
   相等——兼容性锚点，防回归。
5. **SQLite 原始行不动**：压缩后 `store.history()` 读回完整内容。

## 3. 测试

`tests/test_history_view.py`：

- 纯函数单测（`build_history_view`）：短输入直通、头尾保护、中段截断
  标记、逐条丢弃顺序（最旧先丢）、有界性不变量（随机化 50 组输入，
  断言估算 ≤ 界或头尾完整）、占位消息出现且仅一次。
- 装配 pin：`RunController` 真实回合里注入超长 history，断言模型替身
  收到的 `history` 参数条数 ≤ head+tail+中段压缩后余量，且首条消息
  内容等于库里第一条。机制测试 + 装配 pin 各至少一条（方法论纪律）。

## 4. 不做

- LLM 中段摘要（理由见 1.1）。
- api_content 双列（H1 遗留开放项，与压缩正交）。
- FaceSpec 窗口元数据（H9 数据侧开放项）。
- cooldown/反抖（无 LLM 调用，无成本波动，无抖动源）。

## Verification

- `tests/test_history_view.py` 9 passed：直通锚点、头尾 verbatim（显式
  per_message_cap 触发 Phase A 标记）、绝对上界（含单条超长病理界）、
  最旧先丢、占位恰一次、随机化 50 组（3 不变量：绝对上界/最新在场/
  首条在场或标记化）、非法参数拒绝、装配 pin（真实 RunController 回合
  60 行注入：模型收到的 history 估算 ≤ 2000，窗口首条 verbatim 在场，
  SQLite 原始行不动）。
- 算法侧 6600 次模糊（7-11 种子 × 600，界 10–1500 token，消息长度
  混合短/中/长）：worst overrun 0、最新消息违例 0——绝对上界与
  「最新永不在场外」两不变量成立。实现中修掉的真缺陷：
  ① Phase E 固定两步在取整颗粒度下不收敛（死循环，fuzz 抓出）；
  ② tail 区 room 漏算兄弟消息；③ 短会话分区让最新消息落入可丢区；
  ④ Phase E 只调 tail[-1] 而贵的是 tail[-2]。
- 全量 `uv run pytest -q`：2026 passed, 10 skipped, 3 xfailed。
- `uv run ruff check src ../tests scripts ../scripts`：All checks passed。
- 提交：（本节由提交号回填）
