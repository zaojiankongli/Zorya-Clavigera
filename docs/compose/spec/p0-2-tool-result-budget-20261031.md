# P0-2 · 工具结果的上下文预算（调研 §3.1 P0-2）

> 调研出处：`new-architecture-and-astrbot-survey-20261031.md` §3.1 · P0-2
> 本片先核实再动手；调研的三个预设**全部成立**，直接落地

## 1. 现状核实（逐条）

| 调研的说法 | 核实 |
|---|---|
| `max_tool_rounds = 3`（runs.py:266） | 属实（本轮不改：3 轮是产品约束，要放大的是**单轮内**的吞吐） |
| 工具结果全文进上下文 | 属实：`exchange.append({"role": "tool", ...})` 无任何预算 |
| 无「超 N token 写盘只给预览」 | 属实：全仓库无此机制 |
| 无重复调用劝退 | 属实：`capability/tools.py` 无任何 repeat 检测 |

**借什么**：AstrBot 的溢出纪律——超预算结果**落到可取回的地方**、模型只读预览 + 指针、
同参重复调用给劝退语。**不搬**数字（27,500/7,000/128）：我们用与上下文预算同一个
chars/4 估法（`estimate_token_cost`），且轮数上限已由产品定死。

## 2. 实现位置（`core/src/sora/runtime/runs.py`）

| 件 | 实现 |
|---|---|
| 预算 | `TOOL_RESULT_WIRE_BUDGET_CHARS = 6_000`：序列化结果超过它就走预览路径；普通结果（日程行、记忆列表）永远碰不到 |
| 溢出 | `_tool_message_content`：预览 1,200 字 + `result_truncated: true` + 指针（有 ledger 提交时是 `evidence:<id>`，否则是「已存档，可通过记忆检索取回」） |
| 指针 | 复用 `_commit_tool_results` **已存在**的 evidence 写入数据库——溢出不是丢弃，是换地方存 |
| 劝退 | 本回合内同工具同参的重复调用，在结果 JSON 里加 `note`：「这个工具、这些参数你在本回合已经调用过，结果已在上方……」。**只劝不拦**——轮数上限已兜底，硬拦会困住合法的幂等重试 |

**关键设计**：指针存在时必须指向 evidence——模型知道去哪取全量，人知道数据没丢。
沉默截断是说谎：模型会用部分数据回答而不知道缺了东西。

## 3. 验证

| 项 | 读数 |
|---|---|
| `tests/test_tool_result_budget.py`（新） | **5 passed** |
| 负对照 | 实现前 2 红：40,036 字符全文未裁（`assert 40036 < 2000` 红）；劝退语缺失 |
| `test_runtime_timing` 等 5 个相关文件 | **57 passed** |
| `ruff` | `All checks passed!` |
| 全量 `uv run pytest -q` | **4142 passed, 10 skipped, 0 failed in 1479.16s (0:24:39)**；唯一一红是 `test_temp_root` 抓到**我的调试脚本**用裸 `tempfile.mkdtemp()` 在 `core/` 留下 `tmpyg7vq1w7/`——正是 AGENTS.md 写的那道栅栏该拦的事，删掉后 24 passed 全绿 |

### 3.1 五条测试各自固定什么

1. `test_a_small_result_is_passed_in_full`：预算内结果原样传递，且**不含**预览字样——
   防止「一律裁剪」的过度实现。
2. `test_a_result_over_budget_becomes_a_preview_with_a_pointer`：40k 字符压到 2k 以下，
   有「预览」、有「取回」，且预览在前。
3. `test_the_pointer_names_the_evidence_when_one_exists`：有 ledger 提交时指针是
   `evidence:ev-123`——直接测 helper（集成路径 cognition=None 拿不到指针，那是诚实的降级）。
4. `test_the_same_tool_and_args_called_repeatedly_get_a_nudge`：重复调用被**告知**（结果旁有
   「已经调用过」），第一次调用不被训斥。
5. `test_a_changed_argument_does_not_nudge`：同工具不同参是真新查询，绝不误伤。

### 3.2 踩的坑（如实记）

- **用锚点做字符串手术第二次出事**：`indexOf` 返回 -1（锚点含不可见差异）时直接 splice
  把文件切成两半，语法错误才暴露。`git checkout` 恢复时把 **P0-1 与别人早前的
  `_record_prompt_cache`**（都在 runs.py、都未提交）一并抹掉。修法：以**多行唯一锚点**
  做 edit，恢复后**立刻跑相关测试**找缺口——这次是 B3 的 publish 块、P0-1 的摘要块、
  以及 `_record_prompt_cache` 三处都被它抓了回来。
- **劝退语写了「已经拿到过」，runs.py 产出的是「已经调用过」**——两个字符串都是中文，
  控制台还全是乱码，靠逐字比对才找到。教训：断言的文案必须**从被测物复制**，不能凭记忆打。
- **模型每轮重收全部历史**：tool_messages 是累计的，断言要落在「存在一条带劝退的消息」
  与「第一条没有」上，而不是「最后一条」——最后一条可能是更早回合的重放。

## 4. 诚实清单（未做）

- **单轮预算只算单条**：一条结果 6,000 字符 × 3 条工具调用仍可能 18,000 字符进交换。
  AstrBot 是按**回合总预算**算的；本片先做单条（最常见爆炸源），总量预算等真实
  多工具场景出现再加——没有证据就先不发明。
- **没有「同参第 3/4/5 次升级劝退」的分级**：AstrBot 有三级。我们的轮数上限是 3，
  同参最多撞 3 次，分级没有可发挥的空间；若未来放大轮数再引入。
- **「拔掉全部工具强制收敛」未做**：AstrBot 超 max_agent_step 时这么做。我们的 3 轮上限
  本身就是那个机制（超限即停止调用工具并告知），不必再抄一层。
- **调试脚本自己也犯过栅栏要拦的事**：`tempfile.mkdtemp()` 裸调在 `core/` 留下临时目录，
  全量的 `test_temp_root` 当场点名。删掉并在此记下——栅栏的门禁版平时看着像形式主义，
  红的那次就是它值班的时刻。
- **预览不感知结构**：1,200 字符可能切在 JSON 中间——对模型是可读性损失，不是正确性
  损失（`result_truncated` 标记在）。结构感知截取等有真实结构化大结果的工具再做。
- **没有真模型 e2e**：离线模型不发 tool_calls，工具循环只被单测覆盖（与
  `test_prompt_stability` 的 H1 harness 同构）。