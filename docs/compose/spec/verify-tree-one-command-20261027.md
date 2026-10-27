---
feature: verify-tree-one-command
status: 已实现并复测（P-280：一条命令跑完整棵树）
updated: 2026-10-27
---

# P-280：一条命令跑完整棵树

## 1. 为什么

P-244 把 e2e_ui 弄红了三十多片，因为「整棵树还绿吗」只在我想起来的时候才做。
scripts/verify_tree.py 把它变成一条命令：五道门依次跑，逐条打印，最后给结论与退出码。

## 2. 一次真实运行（并且抓到脚本自己的 bug）

ruff          All checks passed!
pytest        3951 passed, 10 skipped, 2 warnings in 1272.68s (0:21:12)
doc_claims    ModuleNotFoundError: No module named sqlalchemy
shell_lint    ModuleNotFoundError: No module named sora
shell_build   ModuleNotFoundError: No module named sora
VERIFY_TREE_FAIL doc_claims, shell_lint, shell_build

**这三个红是脚本自己的 bug**：它用裸 python 起子进程，落到了没有 sora 的解释器上。
改成 sys.executable 后重跑三道具名门：DOC_CLAIMS_OK / SHELL_LINT_OK / SHELL_BUILD_OK。

## 3. 边界

**修好之后没有整条重跑**（那要再 21 分钟 + 构建）：三道具名门是单独跑过的，pytest 与 ruff 本轮也各自绿过；
**不含 e2e 与 perf_all**：它覆盖的是更便宜、更容易被忘记的那一半；
**没有真机、没有签名、没有真模型、没有视觉审查**。
