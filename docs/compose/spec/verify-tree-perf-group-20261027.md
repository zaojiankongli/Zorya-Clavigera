---
feature: verify-tree-perf-group
status: 部分完成（P-283：perf 组已接上；整组还没跑完）
updated: 2026-10-27
---

# P-283：perf 组已接上，但整组还没跑

## 1. 做了什么

`verify_tree.py` 多了一个 opt-in 组 `PERF`：`--perf` 时追加 `perf_all.py --quick`。
默认不加——它是最慢、也最少被跑的一组，所以不放在默认路径上。

## 2. 验证到哪一步

**只验证了它接得上**：单独跑 `perf_all.py --quick --only doc-claims` →

    [  ok  ] doc_claims.py            handoff document matches the code  (0.8s)
    PERF_ALL_OK

**没有跑 `verify_tree.py --perf`**：整组 `perf_all --quick` 包含性能测量、冻结烟测等长组件，
本轮时间不够。所以「`--perf` 这条路能走通」**仍未验证**。

## 3. 边界

**整组未跑**（这轮唯一的产出是接线 + 一个组件的实测）；**冻结产物可能过期**（`frozen-staleness` 在组里但没跑）；
**没有真机、没有签名、没有真模型、没有视觉审查**。
