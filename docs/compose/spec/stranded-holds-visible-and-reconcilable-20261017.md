---
feature: stranded-holds-visible-and-reconcilable
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 让"没人能清的占用"看得见、也清得掉——以及一个从来没显示过的字段

## 1. 判据再往前一步：从"谁负责收尾"到"收尾之后，谁看得见"

第 15 轮把 `reconcile()` 修对了，并在结尾诚实记下：它**仍然没有生产调用者**，
所以预算还是会 stranding。本轮就从那一句继续，判据换成：

> **一个状态有写入方、有收尾方法，但那两样连到用户了吗？**

链条一共四环，逐环问"谁接上了"：

| 环节 | 代码 | 本轮之前 |
|---|---|---|
| 产生占用 | `recover_interrupted()` → `accounting_state='unknown'` | ✅ 接上（`app.py:388`） |
| 收尾方法 | `ActivityBudgetStore.reconcile()` | ✅ 正确（第 15 轮修的） |
| 收尾入口 | IPC 命令 | ❌ **不存在** |
| 可见面 | 用户能看到"有东西卡住了" | ❌ **不存在** |

## 2. 顺带发现：`background_budget` 从来就是 `None`

追"可见面"这一环时，去看已有的读面 `EnergyStore.background_budget_view`，
发现它被这样调用（`life.py`）：

```python
budget = getattr(ctx, "autonomy_budget", None)      # ← 这是 BudgetLimits（上限）
limits = getattr(steps, "budget_limits", None)
view["background_budget"] = await ctx.energy.background_budget_view(budget, limits, ...)
```

而 `background_budget_view` 的第一个参数是**账本**，函数体里调 `budget.snapshot(...)`。
于是每次都抛：

```text
AttributeError: 'BudgetLimits' object has no attribute 'snapshot'
```

被函数自己的 `except Exception: return None` 吞掉，上报成"没配置预算"。
**实测**：同一个真账本，按 `life.py` 的传法得 `None`，传对对象得
`{'request_count': 4, 'input_tokens': 400, 'output_tokens': 400}`。

所以 `background_budget` **在每一个构建里都是 `None`**——用户从来没看见过
背景预算，包括它被吞掉的时候。这正是 AGENTS.md 警告过的形状：
**fail-soft 的 `except Exception` 把接线错误伪装成数据形状**。

现有测试之所以全绿，是因为它注入的 fake 把 store 放进了 `autonomy_budget` 槽位
——**fake 跟着 bug 一起写，于是两边一起绿**。

根因是**两个相近名字的不同对象**：`autonomy_budget` 是**上限**（`BudgetLimits`），
真正的账本是 `app.py` 里的 `budget`（`ActivityBudgetStore`），只传给了
`ActivityStepService`，**上下文上根本没有它**。

## 3. 修法

1. **上下文补上账本**：新增构造参数 `CoreContext.autonomy_ledger`，`app.py` 传
   `budget`（真账本）。参数注释写明"`autonomy_budget` 是上限，`autonomy_ledger`
   是记录"，因为这次就是把这两个搞混的。
2. **`life.py` 改读 `autonomy_ledger`**，`EnergyStore.background_budget_view` 的
   首参由 `budget` 改名 `ledger`，docstring 写明两者不同、以及这个参数名是怎么
   引来一次永久 `None` 的。
3. **新增 `ActivityBudgetStore.stranded()`**：列出当前周期还占着预算的 `unknown`
   attempt（按 attempt 聚合，因为人做的判断是"那次调用到底计费了吗"），
   占用数用**共用的 `_held_units()`**，与执行路径同一套规则。
4. **`autonomy.status` 增加 `stranded`**：空列表=没有；`None`=账本读不到
   （让调用方能区分"没有"与"不知道"）。
5. **新增 IPC 命令 `autonomy.reconcile`**：`attempt_id` 清一个、`all` 清本周期全部；
   `charged_units` 是人对"实际计费多少"的回答，省略某维度=该维度没计费。
   参数校验：未知维度 / 负数 / 非整数 / 非对象 / 缺目标 → `invalid_request`；
   指名一个**并不存在**的占用 → `not_found`（**不是**静默成功——那会让用户以为
   清掉了、实际还占着）。

## 4. 刻意没做的事

- **没有自动释放 `unknown`**。设计说"超时/崩溃后可能已计费，唯一安全的读法是继续占用"
  （规格第 70 行），这条是对的，不动。本轮给的是**人**的入口，不是替人做决定。
- **没有做成"一键清空"的默认行为**：`all` 是显式参数，且要用户自己给 `charged_units`。
- **`reconcile` 没有接到壳的 UI 上**。命令已进 IPC（满足"新能力必须进 IPC/运行时"），
  但设置页里的按钮属于产品设计，规格第 181-182 行把"预算接入 UI/设置"列为未做。

## 5. 验证

**端到端（真 Core + 真 WS + 真库，非 mock）**——造一个真的 `unknown` 占用，
然后走完整条链：

| 检查 | 结果 |
|---|---|
| `autonomy.status` 指名占用 | `['crashed-step']`，held `{1, 100, 100}` |
| `energy.get` 反映预算被压 | `request_count: 19`（**修前恒为 `None`**） |
| `autonomy.reconcile` | `reconciled: ['crashed-step']` |
| 再查 status | `stranded: []` |
| 预算回来 | `request_count: 20` |
| 再清一次 | `not_found`（拒绝，非静默成功） |

另有 6 项纯命令行检查（命令存在、缺目标/坏维度/负数被拒、`all` 在干净账本上返回空列表）。

**变异验证 8/8 全杀**：

| 变异 | 捕获者 |
|---|---|
| MUT1 handler 把**上限**当账本（=原缺陷） | 4 个测试 |
| MUT2 status 从上限读 `stranded` | 2 个测试 |
| MUT3 `life.py` 把上限传到账本位（=原缺陷） | `test_background_budget_survives_the_real_object_shapes` 等 2 个 |
| MUT4 `stranded()` 不按 attempt 聚合 | 5 个测试 |
| MUT5 `reconcile` 不释放 | 3 个测试 |
| MUT6 缺失的 attempt 被静默接受 | 1 个 |
| MUT7/MUT8 负数/未知维度放行 | `test_reconcile_validates_its_arguments` |

**新增回归测试**（`test_autonomy_diagnostic.py` 6 个、`test_energy_load.py` 2 个）。
其中 `test_background_budget_survives_the_real_object_shapes` **不用任何 fake**：
真 `ActivityBudgetStore` + 真 `BudgetLimits` + 真 handler。之所以专门写这一条，
是因为这个 bug 恰恰藏在"fake 与 bug 一致"里——`_FakeBudget` 被放进
`autonomy_budget` 槽位，与生产代码犯同一个错，所以整套测试一直是绿的。
`test_handler_reads_limits_through_the_real_property` 也一并改成用正确的属性名。

全量 pytest：见交接 §6.139。

## 6. 元教训

1. **"有实现"要问三层：方法存在吗 → 有人调用吗 → 调用的结果有人看见吗。**
   第 15 轮解决了第二层，本轮发现第三层也是空的。
2. **两个相近名字的不同对象，是最容易接线错的地方。** `autonomy_budget`（上限）
   与账本被随手互换，而且**错误被 `except Exception` 吃掉**，表现成"没配置"。
   修法不只是改调用点，而是**把参数名改成能区分的样子**（`budget` → `ledger`）。
3. **测试里的 fake 会和 bug 达成一致。** 一个 fake 放错槽位、而生产代码也放错，
   两边一起绿。**至少要有一条测试用真对象走完整链**，这一条才是接线的证明。
4. **"未做"清单会变成假话。** 规格第 188 行写着 `recover_interrupted()` 未在启动时
   调用；实际 `app.py:388` 一直在调。这条过时记录**恰好掩盖了**真正的问题
   （它在跑，所以真的会 stranding）。限制清单也需要被验证，不能只往下追加。
