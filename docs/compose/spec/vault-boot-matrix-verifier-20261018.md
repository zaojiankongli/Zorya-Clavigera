---
feature: vault-boot-matrix-verifier
status: evidence made durable; privacy cases now MEASURED (were inferred); 7/7 matrix, 3/3 bookkeeping mutations
updated: 2026-10-18
baseline: 未提交工作树
---

# 把启动矩阵固化成脚本，并用它量掉两个"只靠推断"的隐私场景

## 1. 起因：上一轮自己留下的两条"未做"

§6.178 结尾写着：

> **隐私保险库 + 加密库仍未修也没测**；**隐私保险库 + 转换标记未单独跑**
> （按机制推断仍 defer，**未实测**）；**五例矩阵脚本已删除、未固化**。

本轮把这三条一起处理：**把矩阵做成常驻脚本，并把隐私场景补进去量掉。**

## 2. 七例矩阵全部通过（`VAULT_BOOT_MATRIX_OK`）

```text
PASS  no vault / plaintext             [db=PLAINTEXT ready=True marker_left=False]
PASS  convenience / plaintext          [db=PLAINTEXT ready=True marker_left=False]
PASS  convenience / conversion staged  [db=ENCRYPTED ready=True marker_left=False]
PASS  convenience / already encrypted  [db=ENCRYPTED ready=True marker_left=False]
PASS  privacy / plaintext              [db=PLAINTEXT ready=True marker_left=False]
PASS  privacy / already encrypted      [db=ENCRYPTED ready=False marker_left=False refused_legibly=True]
PASS  privacy / conversion staged      [db=PLAINTEXT ready=True marker_left=True]
```

**两个原来只靠推断的隐私场景，实测结论与推断一致**，但**现在有读数**：

- **隐私库 + 已加密库**：`ready=False`、`refused_legibly=True`——
  **拒绝启动，而且理由可读**（不是裸 traceback）。
  这是**已知限制**，不是损坏：sealed 保险库在启动期没有钥匙。
- **隐私库 + 转换标记**：`db=PLAINTEXT`、`ready=True`、**`marker_left=True`**——
  **延后了，但标记保留、而且启动照常成功**。
  **这一点很重要**：延后**不会把自己的启动挡住**，安装仍然可用（明文）。

## 3. 脚本的两条纪律

1. **每个场景必须声明期望**（`EXPECT`：期望的库状态 + 是否必须 READY）。
   **没有声明的场景判 FAIL**——仓库里已经有过一次"场景没有必需短语、
   于是通过了好几个月却什么也没证明"的先例。
2. **读输出用守护线程 + deadline**：阻塞 `readline()` 在"进程活着但不再打印"时
   永远不返回，deadline 轮不到检查、脚本会挂死而不是报告
   （AGENTS.md 的性能约定里写着"门自己不能有'永不返回'这个失败方式"，
   我在上一个脚本里刚踩过）。被拒绝的场景**额外断言理由可读**。

## 4. 变异：脚本有牙（2/2）

```text
MUT1 恢复原顺序（保险库在 engine 之后）
     -> killed：convenience/转换 staged 变 PLAINTEXT 且 marker 残留；
                convenience/已加密 ready=False
MUT2 不再对明文库扣留钥匙
     -> killed：convenience/明文 ready=False   <- 就是 §6.23 那个"开不了机"
```

**MUT2 的失败形态正是"砖"**：明文库 + 便利保险库 → `ready=False`，
即**没有那条扣留规则，最普通的安装会起不来**。

## 5. 记账测试：3 项，变异 3/3 杀死

新增 `tests/test_vault_matrix_verifier_bookkeeping.py`（**不启动任何 Core**，
与 §6.176 同样的"贵的一半按需、便宜的一半进门禁"分工）：

- 期望的库状态只能是 probe 真会报的那几个值（**防止 `ENCRYTED` 这种笔误**，
  否则那一例会因为永远匹配不上而**永远看起来像产品故障**）；
- **隐私三例必须在表里且结论写对**——
  最容易被人"整理表格"时删掉的恰恰是**记录限制的那两行**，
  删掉后脚本照样打印 OK，而实测事实就丢了；
- **负对照**：断言"期望拒绝启动"的**只有一个**（privacy/已加密）。
  如果每一行都期望 ready=True，那一列就什么都没断言。

```text
MUT1 删掉隐私行            -> killed by [privacy_cases_are_covered…]
MUT2 让被拒的那例期望 ready -> killed by [privacy_cases_are_covered…, refused_case_is_the_one…]
MUT3 把状态写成 ENCRYTED   -> killed by [expected_states_are_only_the_two_real_ones]
```

## 6. 未做与边界（重要）

- **隐私库 + 已加密库仍然起不来**（本轮只是**量准并固定住**了这个事实，
  没有修）。真正的修法（解锁后再开 engine，或停 Core 的转换流程）**未设计**。
- **隐私库 + 转换标记仍然永远延后**：本轮证明了它**不挡启动**，
  但**没有解决"永远不落"**——每次启动都会重新 defer，
  用户看到的仍是"已记录：将在下次启动时…"。
  §6.173 给面板加的"上次启动未能完成"提示**只覆盖便利模式**下的 defer；
  **隐私模式这条路径没有对应的 UI 说明**（面板只在 `conversion_pending`
  且有 deferred 结果时提示，而隐私模式下**每次启动都会写一条 deferred**，
  所以实际上会显示——**但这一条我没有验证**）。
- **脚本不在常规门禁里**：七个场景要启动 Core 十来次，属于"贵的一半"，
  与 `verify_refusals_reach_the_operator.py` 一样**按需运行**；
  只有记账测试进了套件。**没人跑脚本时，真实启动组合就没人重新验证。**
- **没有测"两个 VaultService 实例状态不一致"**（§6.178 遗留）。
- **没有测 `startup_unlock()` 提前后是否依赖 engine**（§6.178 遗留）。
- 其他开放项不变（真断电、跨机恢复、GiB 规模、`keep_days` 未接 IPC 等）。
