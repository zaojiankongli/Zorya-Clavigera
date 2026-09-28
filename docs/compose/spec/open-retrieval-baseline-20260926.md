---
feature: open-retrieval-baseline
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# 开放域检索质量闭环 — Task 1 基线固化（2026-09-26）

对应 [docs/plans/2026-09-26-open-retrieval-quality.md](../../plans/2026-09-26-open-retrieval-quality.md) Task 1。
本片只固化基线，不改产品逻辑。质量门槛按计划**先于后续优化运行预注册**于此。

## 预注册质量门槛（运行前写入，不得事后调整）

| 范围 | 门槛 |
|---|---|
| 旧版 C1 hard gates | 现有已通过 gate 不得回退 |
| 开放域 answerable（held-out） | final Recall@5 ≥ 0.90 |
| 开放域 unknown/abstain | false-answer rate ≤ 0.05 |
| 时序/矛盾 | current / earliest / late-evidence 一致性 = 1.0 |
| 重要度 pairwise | business precedence ≥ 0.90，eligible pair coverage = 1.0 |
| trace | 每个失败 case 可定位 route/policy/signal/final-selection |
| Provider | 请求数 ≤ dry-run 上界；维度/索引/失败可追踪 |

## 离线基线（`sora-memory-retrieval-cn-v1` v11 / evaluator v22）

`eval_all.py --only c1-memory-retrieval-quality` → **EVAL_ALL_OK，15 cases / 0 failed**。

| 指标 | 值 |
|---|---|
| strict_accuracy / hit_at_1 / recall_at_5 / mrr | 1.0 / 1.0 / 1.0 / 1.0 |
| abstain_accuracy | 1.0（5 true abstain，0 false answer，0 false abstain） |
| importance recall@3 | 1.0（5 targets / 5 hits） |
| candidate_pool recall | 1.0（16/16 targets；negative eligible rate 0.0） |
| final_selection recall | 1.0（16/16；false_positive_keys 0） |
| ranker | baseline Hit@1 1.0 / MRR 1.0；rerank 后 0.9 / 0.95（5/10 case 主动改序，已知诊断权衡） |
| salience contract v3 | 29/29（extraction 7 / conflict 7 / revision 9 / binding 4 / lifecycle 2） |
| salience scale（5000 control） | 1/1 |
| importance pairwise | baseline 0/7 → signal 7/7 → business 7/7，signal pair coverage 1.0 |

## Provider dry-run（不联网）

`eval_embedding_chinese.py --dry-run --max-requests 12`：
`sora-embedding-retrieval-cn-v1` v3，67 inputs → 3 batches（32+32+3），
rerank 6 case，**请求上界 9 ≤ 12 预算**。预期拒答分布：fts 2 / vector 2 /
rewrite 2 / open_rewrite 6 / library_raw 2。最近的完整 Provider 实跑为
7/7 PASS（见 retrieval-opt-20260926 切片），本次只固化预算与计划，不重复计费。

## 结构性性能证据

- **SQL attribution**（provider=disabled，10 turns）：**69.3 条/轮**
  （commit_many 8.0、validate_refs 3.0、appraisal 3.0、retrieve_assertions 4.0；
  本会话两批收束后，86.3 → 69.3）。
- **EXPLAIN QUERY PLAN**（`explain_hotpaths.py`）：全部热路径命中既有索引
  （`idx_assertions_active`、`idx_assertion_salience_active`、tombstone/evidence
  主键与覆盖索引），HOTPATH_PLAN_OK，无全表扫描回归。

## 失败分类（静态八类）

| 类别 | 当前失败数 |
|---|---|
| semantic_route_miss | 0 |
| policy_filter_error | 0 |
| salience_signal_missing | 0 |
| temporal_selection_error | 0 |
| abstain_false_answer | 0 |
| final_selection_error | 0 |
| trace_incomplete | 0 |
| provider_contract_error | 0 |

当前 v11/v3 基线无失败 case，八类均为空；分类法预注册于此，开放域 held-out
数据集（Task 2）产生新失败时按此归类，不为单个失败句加正则或示例句。

## 已知非关闭性观察（不作门槛、不据此调优）

1. ranker rerank 后 Hit@1 0.9 / MRR 0.95：RET-02 的"最早"语义与显式重要度
   signal 的排序取舍，最终时序选择仍 100%——保持 advisory。
2. importance pairwise baseline 0/7 是刻意的（无 signal 时基线无法区分显式
   重要度），business/signal 7/7 才是目标量。
3. 这些观察进入 Task 2 held-out 数据集设计参考，不在基线上调参。
