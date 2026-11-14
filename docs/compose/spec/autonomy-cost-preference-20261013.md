---
feature: autonomy-cost-preference
status: implemented
updated: 2026-10-13
implementation-baseline: 60490da
implementation-state: verified
---

# 自治选活：先挑不花钱的那种（§15 第二条失败模式）

归属[路线图 11.5 B4](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §15](../../spec/goals-life-v1.md) 第二条失败模式、
[§9](../../spec/goals-life-v1.md) 的 Routine。

## 1. 先核实现状（探针读数）

§15 列的失败模式第二条：

> 用户不在线时大量调用模型制造生活。

`run_autonomous_step` 每 tick 至多走一步（`max_steps_per_tick=1`），
每步按 `PREFERRED_KINDS` 取**第一个有执行器的**：

```
PREFERRED_KINDS = ('story', 'reading', 'memory_curation')
```

探针读数（不同注册集下 `_pick_kind` 的返回）：

| 注册的执行器 | 选中 | 会花钱吗 |
|---|---|---|
| `{memory_curation}`（离线 Core） | `memory_curation` | 否 |
| `{memory_curation, story}`（配了模型） | **`story`** | **是** |
| `{story, reading}` | `story` | 是 |
| `{}` | `None` | 否 |

**结论要分两半说，不能只说前半：**

- **花费是有界的**：每日预算默认 20 requests / 40k input / 8k output
  （config.py:25-27），不是无上限。所以「大量」不成立。
- **但顺序是反的**：配了模型时，**本机免费且永远可用的
  `memory_curation` 排在最后**，而两个**付费** kind 排在最前。
  于是只要模型在，每个空闲 tick 都先花钱——在一个**本地就能做完**的活上。

## 2. 为什么这仍然是缺陷（有界 ≠ 正确）

1. **同等工作有更便宜的做法**：`memory_curation` 读项目已有内容做
   本机整理，不联网、不耗预算（shell 自己的文案就是这么写的，
   ProjectPanel.vue:261）。优先选付费 kind 等于**为同一件事选贵的**。
2. **零 Provider 承诺只在「没配模型」时成立**：`_pick_kind` 的 docstring
   说「问注册了什么，而不是配置了什么，所以零 Provider 承诺为真」——
   这话对**离线**成立，对**在线**不成立。配了模型就不再有这道保护。
3. **§9 的 Routine 是本机活**：「整理记忆、回顾目标、休息」——这些
   恰恰是 `memory_curation` 那一类。先跑付费的 story/reading，等于
   把她自己的日常挤到队列后面。
4. **「制造生活」的具体形态**：付费 story 每次产出一个**新版本产物**
   （artifact）。反复挑 story 就是在反复制造新版本——而这正是
   §15 要防的「活动只有标签」与「制造生活」的交界。

## 3. 契约

### 3.1 免费优先

`PREFERRED_KINDS` 改为 `("memory_curation", "story", "reading")`。

**这是唯一的行为改动。** 其余一切不变：预算、时段、同意、只做 companion
项目、每 tick 一步，全部原样。

**为什么不是「禁止自治调模型」**：那会砍掉她自主创作的能力，而 §9
明确要她有自己的创作。**「能免费做就免费做，需要花钱时仍允许花」**，
与 autonomy 配置里的预算/时段/开关是同一套「约束而非禁止」的思路。

### 3.2 顺序变成一个被固定的事实

顺序本身**就是**契约——它是这四个值唯一的差别。所以：

- 一条用例断言 `PREFERRED_KINDS[0]` 是不花钱的那个；
- 一条用例**按上表逐格**断言「注册了什么 → 选什么」，把探针读数
  固化成回归；
- **结构 pin**：断言 `PREFERRED_KINDS[0]` 对应的执行器**不触达模型
  端口**（沿用上一片 `activity_modes` 的 AST 判据）。将来有人给
  `memory_curation` 接上模型，这条会红——**顺序与「谁花钱」必须一起变**。

### 3.3 不做

- 不改预算、时段、开关、同意闸、companion-only 限制。
- 不改 `available_kinds()`（问注册表的纪律是对的）。
- 不加迁移。
- **不禁止付费自治**：见 §3.1。

## 4. 验证计划（预注册数字）

1. `tests/test_autonomy_cost_preference.py`：
   - 四格注册表逐格断言选中结果（离线 → 本地；配模型 → **仍本地**；
     只有付费 kind → 付费；空 → None）；
   - `PREFERRED_KINDS[0]` 是免费的那个；
   - **结构 pin**：`PREFERRED_KINDS[0]` 的执行器 `run` 不触达模型端口；
   - **离线行为零回归**：`memory_curation` 仍是 `LOCAL_CURATION_KIND`、
     仍产出 `note`、仍能成功。
2. **负对照**：把顺序改回 `("story", "reading", "memory_curation")` →
   前三格转红。
3. 既有回归：`test_activity_autonomy`、`test_activity_step_runtime`、
   `test_activity_budget`、`test_autonomy_config`、`test_soak`、
   `test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **可能降低自主创作的频率**：配了模型的用户可能希望她多写。
  缓解是它**不是禁止**：当项目里没有可整理的内容、或第一个 kind 不可用
  时，仍会走付费 kind；且用户可在设置里给自治配预算/时段来调节。
  这是**默认值的取舍**，不是硬规则，写进 spec 与代码注释。
- **改动既有排序可能被认为「调参」**：因此用结构 pin + 四格表把它变成
  可验证的契约，而不是一句口味。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 顺序 | `activity_autonomy.py::PREFERRED_KINDS` → `("memory_curation","story","reading")` |
| 理由 | 同一处的模块注释 + `_pick_kind` docstring |
| 测试 | `tests/test_autonomy_cost_preference.py`（9） |

**全部改动共一行代码值**（一个元组），其余是让它可验证的用例与理由。

### 6.2 一处必须写清楚的取舍

本片**不是**「禁止自治调模型」。§9 明确要她有自己的创作，把两个付费
kind 移出轮换等于删掉那个能力。真正的问题是**顺序**：
`_pick_kind` 是**每 tick 问一次**，不是按项目问——问的时候还不知道这一步
要做什么，所以「创作优先」在实现上等于「每个空闲 tick 都先花钱」。

于是定为**默认值**而非硬规则：能免费做就免费做，需要花钱时仍允许，
预算/时段/开关/同意/companion-only 全部原样。写进注释与 §5。

### 6.3 Verification

- `tests/test_autonomy_cost_preference.py` **9 passed**：
  **四格注册表逐格断言**（离线→本地；配模型→**仍本地**；三者齐→本地；
  无本地→付费；空→None），且每格**用 `mode_for` 断言花费**而不是复述期望；
  `PREFERRED_KINDS[0]` 是免费的那个；
  每个 kind 都在 `ARTIFACT_KIND_FOR_ACTIVITY` 与 `mode_for` 里有声明；
  **结构 pin**——领头的执行器 `run` **不触达模型端口**（沿用上一片的
  AST 判据 `MODEL_REACH_MARKERS`）；
  **付费 kind 仍可达**（廉价优先是默认值、不是禁止）。
- 定向 **90 passed**：上表 + `test_activity_autonomy`、
  `test_activity_step_runtime`、`test_activity_budget`、
  `test_autonomy_config`、`test_soak`、`test_architecture_layers`、
  `test_activity_modes`。
- **负对照**：把顺序改回 `("story","reading","memory_curation")` →
  **3 条转红**（「配了模型」两格 + 领头断言）。恢复后 9 passed。
- 全量 pytest **2258 passed / 10 skipped / 3 xfailed**（451s），零失败。

### 6.4 未做（明确不冒充）

- **没有减少每日预算上限**（20 requests / 8k output 仍是默认值）——
  本片改的是选谁，不是上限。
- **不禁止付费自治**（§6.2）。
- 不改预算、时段、开关、同意闸、companion-only 限制、
  `available_kinds()` 的「问注册表」纪律。
- 不加迁移。
- **未测真实 Provider 下的花费差**：本片固定的是「选了不花钱的那个」，
  不是「省了多少钱」；后者要真 Provider 读数，属 F1。

### 6.5 末道门

- 全量 pytest **2258 passed / 10 skipped / 3 xfailed**（451s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py`（**完整 25 步**）**PERF_ALL_OK**。
- 协议未改动，故无需重生成。