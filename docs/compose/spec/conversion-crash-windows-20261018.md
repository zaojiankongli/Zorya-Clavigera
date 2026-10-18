---
feature: conversion-crash-windows
status: bug fix (false failure) + verification; 3 tests; mutation-verified
updated: 2026-10-18
baseline: 未提交工作树
---

# 断电窗口：转换成功了，却告诉用户"失败"

## 1. 起因：一条我连续几轮都写在"未做"里的边界

前几轮一直记着 **"「转换中途断电」序列仍无覆盖"**。本轮把它量掉，
**并且量出一个真 bug**。

## 2. 时序拆解

`apply_pending_conversion` 的顺序是：

```text
convert（写候选） -> adopt（换主文件） -> unlink(marker) -> 记录结果
```

两个断电窗口：

- **W1 换主文件之后、删标记之前**：库**已是密文**，但标记还在。
- **W2 写候选之后、换主文件之前**：库**仍是明文**，候选与标记都在。

## 3. W1 是一个真 bug：假失败

重建 W1（库已加密 + 标记仍在）后跑下一次启动：

```text
[state] db=ENCRYPTED marker=True
[next start] {"converted": false, "error": "conversion failed: source is not a
              plaintext SQLite database: ..."}
[db after] ENCRYPTED
[tables via key] 97
FALSE FAILURE
```

**数据库明明是密文、97 张表都能读出来，却被告知"转换失败"。**
根因：重跑正常路径时，`convert_plaintext_to_encrypted` 自己的守卫
（"source is not a plaintext database"）把整件事判成失败——
**失败信息指向的方向正好是错的**：用户会去重试一个**已经成功**的转换。

这属于**反向的半真话**：之前几轮消除的是"让人误以为安全"，这次是
"让人误以为失败"。两者同源：**报告与事实不符**。

## 4. 修法与一个差点写宽的守卫

**修法**：在正常路径之前加一段——**库已加密则视为请求已满足**，
消费标记、记录成功、报告 `already_encrypted: true`。

**第一版写宽了**：只判断"不是明文"就当已加密。结果 round 67 的
`test_a_failed_attempt_is_recorded_where_the_shell_can_see_it` 立刻红了——
那个测试**故意把库头写坏**来构造"真实中途失败"，而**损坏的头也不是明文**，
于是我的守卫把**一个谁都打不开的库**报成了"转换完成"。

**这就是负对照的价值**：假失败与假成功是同一枚硬币的两面。
收窄为 **"不是明文 **且** 用钥匙真的能读出 `sqlite_master`"**——
与 `adopt_converted_database` 要求的"证据"是同一条标准。
并补 `test_a_corrupt_database_is_not_mistaken_for_already_encrypted` 把这条钉住。

## 5. W2：本来就对，但以前没验证过

W2 重建（明文库 + 残留候选 + 标记）后重跑：**成功**。

```text
[state] db=PLAINTEXT candidate=True marker=True
[retry] {"converted": true, "adopted": true, ...}
[db after] ENCRYPTED
[candidate after] False
STALE_CANDIDATE_RETRY_OK
```

原因：`apply_pending_conversion` 开头就调 `sweep_converted_leftovers` 清残留候选
（§6.162 建的），否则 `convert_plaintext_to_encrypted` 会以
"refusing to export into an existing file" **每次都失败**——一个瞬时崩溃变成永久故障。
**这条以前没测过，现在钉住了。**

## 6. 3 项新测试，变异 3/3 全杀

```text
MUT1 去掉"已加密"捷径          -> killed by [crash_after_swap_not_failure]
MUT2 削弱成只看文件头           -> killed by [corrupt_not_already_encrypted,
                                             failed_attempt_recorded]（负对照 + 旧测试）
MUT3 去掉残留清扫               -> killed by [crash_before_swap_retries_cleanly]
```

**MUT2 同时被两个测试杀死**是关键：它既破坏了新加的负对照，也破坏了
round 67 那条"真实失败必须被记录"的测试——**说明收窄守卫不是可有可无的洁癖，
而是它一放宽就会把旧结论推翻**。

新增 3 项（共 15 项）：W1 不报假失败且数据仍可读、W2 干净重试、
**损坏库不得被当成已加密**（负对照）。

## 7. 未做与边界（重要）

- **这是"重建窗口"而非"真断电"**：我直接构造了窗口的状态（加密库+标记、
  明文库+残留候选），**没有在转换过程中真的杀进程**。
  真重启测试需要能在特定系统调用处中断，本轮没做。
- **W1 与 W2 之间的第三态没测**：例如候选**写了一半**就被杀——
  `sweep_converted_leftovers` 会删它，但**删不掉的半文件**（权限/占用）
  会让下次重试继续失败。**没有测"删不掉的残留"**。
- **没有测"adopt 中途失败"**（候选有效、替换失败）：`adopt_converted_database`
  自身有归档/回滚，但**与崩溃窗口的组合没有覆盖**。
- **`already_encrypted` 的结果没有在 UI 上区分**：面板只显示"上次转换成功"，
  不会说"这一步其实上次就完成了"（对用户无差别，但日志/诊断可读性可再改善）。
- 既有开放项不变：错误文本未翻译、无 e2e 失败路径、无 Tauri 人工点击、
  回滚归档无上限/轮转。
