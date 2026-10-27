---
feature: verify-tree-ten-green
status: 已实测（P-282：一条命令、十道门、计数正确）
updated: 2026-10-27
---

# P-282：一条命令、十道门、计数正确

## 1. 收掉 P-281 的边界

P-281 修了「假计数」但只被 `--fast` 验证过。这一次**完整十道门**重跑：

    VERIFY_TREE_OK 10 gate(s)

计数从 5 变成 **10**（真的是十道门跑过了），而且全绿：

- 静态：ruff / pytest(3951 passed) / doc_claims / shell_lint / shell_build
- 旅程：inner_space / memory / ui / life_project / appearance

## 2. 这一片证明了什么

**「整棵树绿」现在是一句有命令支撑的话**，而不是一句评语：`uv run python scripts/verify_tree.py`。
三十多片局部绿之后暴露的那个回归（P-279），从现在起会在下一次整树跑里被抓住。

## 3. 边界

**仍不含 `perf_all`**：性能与冻结产物门可能过期；**没有真机、没有签名安装包、没有真模型**；
**视觉审查仍未做**（模型不支持读图）；这一条命令**不会自己定时跑**——它仍然要有人记得执行。
