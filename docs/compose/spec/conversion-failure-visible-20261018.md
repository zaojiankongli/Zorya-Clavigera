---
feature: conversion-failure-visible
status: product capability (outcome record + UI); 3 tests; mutation-verified
updated: 2026-10-18
baseline: 未提交工作树
---

# 转换失败要让用户看见——"点了、重启了、什么都没发生"到此为止

## 1. 起因：上一片"未做"里的第一条

§6.168 的边界里写着：**"转换失败没有提示——标记在异常时也被消费，失败后按钮会
回来，但没有'上次转换失败'的提示。"**

实际危害链：**启动日志会滚走**、大多数用户从不看日志 →
失败的用户经历的是"我点了按钮、重启了、什么都没发生"——
**按钮悄悄回来，一句解释都没有**，最坏的情况是用户**无声地重试循环**。

## 2. 做法：启动时把结果写进盘上的一个小文件

**Core 侧**（`backup.py`）：
- `apply_pending_conversion` 结束时（**无论成败**）调用
  `_record_conversion_outcome(paths, result)`，写入
  `backups/last-conversion-outcome.json`：`{at, converted, error}`。
- `last_conversion_outcome(paths)` 读它；**缺失或损坏 → None**（"没东西可显示"，
  **绝不抛**——这条路径在状态处理器里，抛了比空答案更糟）。
- 记录本身 **best-effort**：写失败被吞——**记录失败不能把一次转换失败升级成一次启动失败**。

**Shell 侧**（`VaultPanel.vue`）：
- `VAULT_STATUS` payload 新增 `last_conversion`；
- 面板在按钮**之前**渲染一条 `role="alert"` 的失败说明
  （"上次转换未能完成：<原因>。重试将再次安排在下次启动时进行。"），
  **成功时不显示任何东西**（不需要打扰）。
- 实现为 `computed` 而非方法：**模板里的方法引用永远为真**——
  这正是 TS2774 当场抓出来的，也是 computed 在状态更新时会重算的原因。

## 3. 三项测试，变异 3/3 全杀（其中一次变异是我写坏的）

```text
MUT1 从不记录结果          -> killed by [failed_recorded, successful_recorded]
MUT2 无论成败都记成成功     -> killed by [failed_recorded]
MUT3 损坏的结果文件让读取抛错 -> 第一次报 <error>，诊断后重写，killed by [corrupt_reads_as_none]
```

**MUT3 的第一次写法是坏变异**：我删掉了 `try` 的 except 分支，
**留下一个没有 except/finally 的 try——模块根本无法解析**，
pytest 报 collection error。**"`<error>`" 不是行为学杀死，是结构错误。**
先 `ast.parse` 证明变异后的模块可导入，再把变异改成"**保留结构、只改行为**"
（except 里改成 re-raise），才得到真正的一杀。
这与 §6.148/§6.155/§6.159/§6.162 同一条纪律：**幸存者/异常先诊断是哪一种。**

3 项测试：**失败被记录**（真实中途失败——损坏活库头部让 adopt 失败，而非守卫拒绝；
断言记录存在、`converted is False`、有 error、有时间）；
**成功也被记录**（正对照——只会说失败的记录会把成功显示成坏）；
**缺失/损坏读作 None**（状态路径不许炸）。

## 4. 顺带修的两个小问题

- 模板里 `lastConversionFailed` 第一次写成**方法**（没加括号），
  TS 编译器当场拒绝（TS2774 "condition will always return true"）——
  **类型检查器抓的，比运行时便宜**。
- 探针 `_outmut3.py` 里 `base, _ = run()` 解包错（`run()` 返回 set 不是 tuple）
  ——我自己脚本的低级错误，PS 报 `ValueError` 后逐行看清再修。

## 5. 未做与边界（重要）

- **失败记录不会被自动清除**：用户重试成功后记录会被覆盖为成功（正对照验证），
  但**没有"清除历史"的操作**——它只保留**最近一次**，这是设计而非遗漏。
- **错误文本是 Core 的原始 error 字符串**（"conversion failed: ..."），
  **没有翻译成用户语言**；内容来自异常，**不含密钥**（适配器纪律已保证），
  但**措辞没有产品化**。
- **没有 e2e 覆盖失败路径**：e2e 走的是成功路径（真实 Core 上难以安全构造失败），
  失败可见性由单测 + 截图未验证的 UI 断言承担。
- **没有 Tauri 人工点击**；**断电序列仍无覆盖**；回滚归档无上限/轮转。
- 既有开放项不变。
