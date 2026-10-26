---
feature: full-suite-green
status: 已实测（P-278：连做三十多片后的第一次全量绿）
updated: 2026-10-27
---

# P-278：连做三十多片后的第一次全量绿

## 1. 为什么要跑

从 P-245 之后，连续三十多片都只跑「相关的那几门」。这是**第一次跑全量**——
不是因为它变了，是因为我一直在局部绿里工作。

## 2. 读数

    $ cd core && uv run pytest -q
    3951 passed, 10 skipped, 2 warnings in 1319.82s (0:21:59)

    $ uv run python scripts/shell_build.py   -> SHELL_BUILD_OK
    $ uv run python scripts/shell_lint.py    -> SHELL_LINT_OK
    $ uv run python scripts/doc_claims.py    -> DOC_CLAIMS_OK
    $ uv run ruff check src ../tests scripts ../scripts -> All checks passed!

对比 P-245 那次：**3938 passed** → 现在 **3951**（+13 条测试，全部是这三十多片新加的）。

## 3. 这一片证明了什么

**这三十多片的改动没有互相破坏**：源码、迁移、门、壳、协议都在一起跑过。
这是「完成定义」里的那一条，而它上一次被满足是三十多片以前。

## 4. 边界

**只跑了 pytest，没有跑 perf_all**：性能门与冻结产物门仍可能过期；
**没有跑其余四条浏览器旅程**（memory / ui / life_project / appearance）；
**没有真机、没有签名安装包、没有真模型**；视觉审查仍未做。
