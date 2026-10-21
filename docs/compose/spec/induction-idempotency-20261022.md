---
feature: induction-idempotency
status: 已实现并复测（P-97）
updated: 2026-10-22
---

# P-97：同一条洞见不该被一遍遍重写

## 1. 缺的是什么

retention-capacity-v1 §14 的「**派生节点幂等键**」 ✓（`source_set_hash` ✓、`derived_type` ✓、
`schema_version` ✓、`model_profile_version` ✓、`policy_version` ✓）与规则
「**相同来源和版本不重复生成**」 ✓。

这一片之前**在归纳路径上没有** ✓：`ReflectionStore.maybe_induct_from_assertions` ✓
**每次调用都新写一行** ✓（**随机 uuid4** ✓，**不是**那个带 uuid5 幂等键的
`record_candidate_once` ✓），于是**同一条洞见被一遍遍重写** ✓。

**P-94 那个五年模拟把它量了出来** ✓：**洞见 23,631 行** ✓，而** distinct 的洞见只有二十来条** ✓
——**占整个派生层约 67%** ✓，而**提示词读到的那一摞** ✓ **大部分是同一条洞见的副本** ✓。

## 2. 这一片做了什么

**归纳路径有了幂等键** ✓：**uuid5** ✓（**house pattern** ✓——`record_candidate_once` ✓
**也是这条路** ✓），键是 **predicate + 来源集哈希** ✓（§14 的 `source_set_hash` ✓）：
**同一条 predicate、同一批来源** ✓ = **同一条洞见** ✓，**只写一次** ✓。

**量出来的变化** ✓（五年模拟，**同一个脚本、同一份代码** ✓，只改了这一个变量 ✓）：

| | 洞见 | 派生行合计 | 每事件（首→末） | max/min |
| --- | --- | --- | --- | --- |
| 修之前 | 23,631 | 34,924 | 3.117 → 3.267 | 1.059 |
| **修之后** | **1,906** | **13,422** | **1.104 → 1.273** | 1.195 |

**洞见少了 12 倍** ✓，**派生层少了 2.6 倍** ✓，而**形状的结论没变** ✓：
**每事件派生行数五年只涨 15.3%** ✓，**不是抬升** ✓（容差 1.25 ✓），
**没有哪个 epoch 炸掉** ✓（max/min 1.195 ✓，上限 1.5 ✓）——**FIVE_YEAR_GROWTH_OK** ✓。

**为什么这不是「少写了点东西」** ✓：写下来的**是同一条洞见** ✓（**同样的来源、同样的话** ✓），
**少的是副本** ✓。**提示词读到的还是那些洞见** ✓，**只是不再被几十份副本淹掉** ✓。

## 3. 门禁

- `tests/test_reflection.py`：**多了一项** ✓（**同一条洞见不会被写第二遍** ✓：
  第二次调用**返回空** ✓，而**表里只有一行** ✓）。
- 既有测试全过 ✓（`test_reflection.py` ✓ + `test_memory_continuity.py` ✓：
  **被忘掉之后不再归纳** ✓ 那条**照样过** ✓）。
- 五年模拟重跑 ✓：**FIVE_YEAR_GROWTH_OK** ✓（**106.42 秒** ✓），**种子固定** ✓，**可复现** ✓。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 uv.lock 一致 ✓）。
- 全量 pytest：**3434 passed, 9 skipped, 2 warnings in 727.07s (0:12:07)** ✅（exit 0 ✅，在 core/ 下跑 uv run pytest -q，不带路径参数 ✅；总数 3409 → 3434 ✅，**没有一项倒退** ✅；+25 正好是**那几个新文件** ✅——`tests/test_capacity.py` 的 **12 项** ✅、`tests/test_disk_full.py` 的 **5 项** ✅、`tests/test_retention_policy.py` 的 **6 项** ✅、`tests/test_scenario_five_year_growth.py` 的 **1 项** ✅、`tests/test_reflection.py` 新增的 **1 项** ✅）。

## 4. 边界（这一片**没有**证明的）

- **键里没有版本号** ✓（§14 列了 `schema_version` ✓ / `model_profile_version` ✓ /
  `policy_version` ✓）——**house 那个 pattern 没有版本** ✓（`record_candidate_once` ✓
  **也是这样** ✓），**这一片跟着它** ✓，**没有自己造一套** ✓。
- **来源集仍是前五条** ✓（**那个上限没动** ✓）——所以**来源集稳定下来之后** ✓，
  **键也就稳定下来** ✓（**一条洞见一行** ✓）。
- **冷却与日预算还是没有** ✓（§14 的那两项 ✓）——**这一片只补了幂等键** ✓。
- **被忘掉的洞见** ✓：来源被忘掉之后 ✓，**那条洞见随源失效** ✓（**既有路径** ✓），
  而**归纳不会从被忘掉的源再来一次** ✓（**那条查询本来就这么写** ✓）✓。
- **这一片没有碰提示词的组装** ✓——**读到的洞见变干净了** ✓，**但没有别的变化** ✓。

## 5. 来源

- 规格：docs/spec/retention-capacity-v1.md §14（派生节点幂等键 ✓、相同来源不重复生成 ✓）、
  §5（派生节点增长控制 ✓）
- 存根：core/src/sora/cognition/reflection.py（`maybe_induct_from_assertions` ✓、
  `_induction_key` ✓）、tests/test_reflection.py（**那一项** ✓）
- 承接：docs/compose/spec/five-year-growth-20261022.md（P-94：把这件事量了出来 ✓）、
  docs/compose/spec/retention-keep-days-enforced-20261017.md（保留上限那侧 ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-97
