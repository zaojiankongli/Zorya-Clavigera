---
feature: 休息活动（virtual）：读取面全齐，生产路径永远不会走到
status: 已量清，等产品判定（未改产品代码）
updated: 2026-10-27
---

# P-295 休息活动：一条只存在于测试里的路径

## 1. 为什么查它

P-292 把 `virtual` 归到「产品决策未定」。上一轮我说要验证「是真缺产品决定，
还是 Core 已经有可用的触发点」。这一片就是验证结果。

## 2. 量出来的事实（不是推断）

§6 的 `virtual`（休息、发呆，**不声称外部成果**）读取面**全部就位**：
`ACTIVITY_MODES` 四值全齐、`SUPPORTED_MODES` 四值全齐、`mode_for` 三判据
（`produces_nothing` / 项目 owner / activity_kind）、`no_output_expected` reason、
phase `cancelled`、`recent_completions` 正确返回 0 行（日记隐身）。

**但生产代码里没有任何执行器会声明「我不产出」。** 实测三处声明：

```
$ 扫描 core/src/sora/application 下所有 def produces_nothing
activity_execution.py: return False     # Protocol 默认
activity_execution.py: return False     # LocalCurationExecutor（写一条摘要贡献）
activity_model_step.py: return False    # ModelStepExecutor（欠一份草稿，空即故障）
```

`produces_nothing() -> True` **只出现在测试的假执行器里**：
`tests/test_virtual_mode.py:52`、`tests/test_empty_draft_outcome.py:88,98`。

于是这条链路是：

| 环节 | 状态 |
|---|---|
| 记账能区分「休息」与「模型坏了」 | ✓ 有（`no_output_expected` vs `empty_draft`）|
| 读面能报 `mode: virtual` | ✓ 有（四值全齐，六叶子有测试）|
| **谁发起一个休息步** | ✗ **不存在** |
| **何时发起** | ✗ **未定义** |
| **要不要进自治轮换** | ✗ **未定义** |

自治循环的 `_pick_kind` 只从 `available_kinds()` 里挑（`memory_curation` / `story` /
`reading`），这三个执行器都不产出「什么都不产出」的步。

## 3. 所以这到底是不是产品决策

分开看两件事：

**是工程缺口的部分**：没有人能发起休息步——这是能力缺失，不是判断缺失。

**是产品决策的部分**：**要不要让「她在休息」成为用户看得见的状态**。这不是措辞问题，
因为一个「什么都没产出的步」会进 `activity_attempts` 账本，而 §6 的四 mode 是给
**活动**分类的，不是给「她无所事事」分类的。要把它变成一个产品行为，必须回答：

1. 它出现在哪里？生活卡上写「她在发呆」，还是根本不写？（写了就承诺了一种可观察的生活）
2. 它花什么？零 Provider、零预算——但会占一个活动槽位、一条账本行。
3. 谁触发？定时？还是「用户沉默 N 小时后她自己去歇着」？
4. 与「回应时机的 `peek_busy`」有何区别？那是**不回复的理由**，这是**一项活动**。

**我不能替这个决定。** 一个工程师单方面决定「她会在无人时发呆并把它显示在生活卡上」，
就是在替产品定义角色的内心生活，且这个决定**退不回去**（一旦写进账本，历史里就有）。

## 4. 这一片交付了什么

- 一份**可复核的现状**：读取面已全齐、生产路径不存在、只在测试里存在；
- 一条**不会随时间失效的证据**：三处 `return False` 的扫描方式（不是「我看过一眼」）；
- 四条**必须由产品回答的问题**（上面 §3），每条都影响实现位置。

## 5. 边界（这一片**没有**做到的）

- **没有改产品代码**：这一片不改任何行为。
- **没有验证「休息步真的会被记账成 virtual」在真库里**：只在测试的假执行器上验证过；
  没有真执行器就没有真账本样本。
- **没有测量它对 `recent_completions` / 日记隐身的真实影响**：只有测试推断。
- **没说这一定是缺陷**：如果产品决定「不展示她的休息」，那么「没有执行器声明」
  就是**正确状态**，而当前的读取面属于**为未定方向预留的、已验证的脚手架**。

## 6. 需要产品回答的问题（阻塞项）

> 「她在休息/发呆」要不要成为用户能看到的东西？如果是，它由什么触发、
> 出现在哪一面、要不要进自治轮换？如果是**不展示**，那么当前的读取面就应当
> 在文档里明确标为「无关产品行为的分类脚手架」，而不是等一个永不到来的执行器。

## 7. 让这个事实不会过时：一道「会过期」的测试

一份「我量过了，生产里没有执行器声明不产出」的文档，**明天就可能变成假的**。
所以把它固定成 `tests/test_virtual_mode.py::test_no_shipped_executor_declares_a_rest_step`：
扫描 `sora.application` 里所有定义了 `produces_nothing` 的类，任何一个返回 True 就红。

这道测试**存在的目的就是有一天变红**，而不是给缺口盖章。谁真的做了休息执行器，
它就会逼那个人先回答 §3 的四条产品问题，而不是悄悄让一种「可观察的生活」上线。

**负对照（实跑）**：把 `LocalCurationExecutor.produces_nothing` 改成 `return True`；

```
E  AssertionError: a shipped executor now produces rest steps
   (['LocalCurationExecutor']); the virtual read face was a scaffold waiting
   for a product decision -- ...
2 failed, 8 passed      # 新门 + 既有 test_a_normal_step_is_not_virtual 同时变红
```

拔掉后 `10 passed`，且 `git status core/src` 为空（零残留）。
