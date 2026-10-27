---
feature: skips-are-not-pass
status: 已实现（P-284：跳过不是通过）
updated: 2026-10-27
---

# P-284：跳过不是通过

## 1. 抓到的假绿

第一次跑 `verify_tree.py --perf`：

    == perf_all_quick
       (partial: 26 step(s) skipped)
    VERIFY_TREE_OK 11 gate(s)

**26 个步骤被跳过，工具却说 OK。** 这正是我一直在追的那种「假绿」——它长得像成功。

## 2. 修法

最后一行里出现 `partial:` 或 `step(s) skipped` 的门，记为 **PARTIAL**，退出码 1
（`--allow-skips` 可显式放行）。同时修掉两个连带 bug：

- `pytest` 的「10 skipped」被误判成跳过工作——它用的词是 `passed, ... skipped`，不是 `step(s) skipped`；
- 只有 PARTIAL 时仍打印 `VERIFY_TREE_FAIL ` （空名单）——现在 FAIL 只列真失败。

## 3. 验证到哪一步

**改完没有整条重跑**（又是 30+ 分钟）。已验证：`ruff` 通过、文件 `ast.parse` 通过、
并且**被上一次真实运行验证过的那一行输出**（`(partial: 26 step(s) skipped)`）正好匹配新判定。

## 4. 边界

**新判定未在完整运行中复验**；**`perf_all` 那 26 个跳过仍未逐一查清原因**；
**没有真机、没有签名、没有真模型、没有视觉审查**。
