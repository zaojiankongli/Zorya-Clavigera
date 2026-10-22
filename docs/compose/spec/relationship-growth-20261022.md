---
feature: relationship-growth
status: 已实现并复测（P-113，人格那一列）
updated: 2026-10-23
---

# P-113：关系会随相处长大（审计 G-03 的第二步）

## 1. 缺的是什么

人格标尺写着「**阶段由三个可数指标推进：有效互动轮次 + 相处天数 + 共同完成事项数**」 ✓
（character.md ✓）。P-104 把这三个数**做成可读** ✓，但阶段推导**仍然只看
trust/familiarity 两个浮点数** ✗，而这两个数**只在五个正则命中时才动** ✗——
**普通聊天一千轮，familiarity 停在 0.1，永远「朋友」** ✗。关系「只会因为被感谢或
被抱怨而变」，**不会因为一起待久了而变** ✓（**审计 G-03 剩下的「关系会长」** ✓）。

产品规格 §92 的边界 ✓：**阶段只影响表达，不解锁权限** ✓。所以这一片**不碰 trust** ✓。

## 2. 这一片做了什么

- **一条声明式的天花板** ✓（`cognition/relationship.py::familiarity_ceiling` ✓）：
  **底 0.10** ✓ + 天数（每天 0.003，封顶 0.20）+ 轮次（每轮 0.0005，封顶 0.20）+
  共同完成（每件 0.02，封顶 0.20），**总封顶 0.90** ✓。
  **时间只抬上限** ✓：**它不直接发熟悉度** ✓。
- **一步很小** ✓（`ORDINARY_TURN_FAMILIARITY = 0.0005` ✓）：**每个普通用户回合**加一小步 ✓，
  到天花板就停 ✓。——**200 轮 → 0.2** ✓（**仍然远不到「挚友」的 0.3** ✓）。
- **一个副作用很小的 store 方法** ✓（`grow_familiarity` ✓）：**复用 P-104 的只读指标** ✓
  （**没有新表、没有迁移、没有回填** ✓），一次 `UPDATE relationship_state` ✓。
- **接在回合里** ✓（`runtime/runs.py` 的 `_send` ✓）：在"沉默降温"之后、assistant 行之前 ✓，
  **best-effort** ✓（**失败绝不影响回合** ✓）。
- **trust 一个字都不动** ✓：**权限仍然只由真实信号挣** ✓（产品规格 §92 ✓）。

## 3. 门禁

- `tests/test_relationship_growth.py` **5 项** ✓：**天花板的形状**（有底 / 三维各自封顶 /
  总封顶 ✓）、**200 轮 → 0.2 且阶段仍是朋友** ✓、**60 天只抬天花板、一步只 +0.0005** ✓、
  **1000 轮也到不了「挚友」且 trust 仍是 0.5** ✓、**共同完成抬天花板** ✓
  （且 `shared_done` 计数来自真实 `status='done'` 行 ✓）。
- **相关测试** ✓：`-k "relationship or chat or conversation or initiative or persona or prompt"`
  **368 passed** ✓（**没有被这一片弄坏** ✓）。
- **statement / growth 预算** ✓：`-k "statement_budget or db_growth"` **7 passed** ✓
  （**回合语句预算仍 < 200** ✓；增长是**一行更新** ✓，不是新行 ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3540 passed, 9 skipped, 2 warnings in 958.84s (0:15:58)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3549** ✓（含 9 skipped ✓）；
  **+5 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3535 passed** ✓（P-112 ✓））。

## 4. 边界（这一片**没有**证明的）

- **那些权重是声明的，不是量出来的** ✓：0.0005/0.003/0.02 与各 0.20 的封顶是**产品取舍** ✓，
  没有从真人对话里拟合 ✓。要调就是调声明 ✓。
- **「熟悉」只走表达** ✓：阶段会牵动**称呼**（P-106 ✓）、**主动额度**（P-107 ✓）、
  语气（P-96 ✓）——**trust 不动，权限不动** ✓（**1000 轮的测试就是这一条的反证** ✓）。
- **高信任时阶段仍会长** ✓：trust 0.6 + 1000 轮 → familiarity 0.3 → **「挚友」** ✓
  ——**这是有意的** ✓（**关系会长** ✓），但**这个速度像不像人** ✓ **归人看** ✗。
- **计数口径** ✓：轮次 = **已完成的用户消息** ✓（停着的 deferred 行不算 ✓）；
  天数从**第一条消息**算 ✓；共同完成 = **`shared_projects.status='done'`** ✓——
  **也就是「这件事真的被标成做完了」** ✓，**不按聊天轮数补造** ✓。
- **连发多条 = 多步** ✓：一次连发 5 条，就是 5 步 ✓（**没有做"按会话去重"** ✗）。
- **没有盲评** ✗：**「到这个阶段她说话对不对」** ✓ **仍然只有人看** ✓；**没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**三个可数指标推进阶段** ✓）、
  docs/spec/desktop-companion-revival.md（**§92：阶段只表达、不推权限** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-03** ✓
- 承接：docs/compose/spec/relationship-history-20261022.md（P-104：**三个数可读** ✓）、
  docs/compose/spec/relationship-absence-decay-20261022.md（P-105：**反向** ✓）、
  docs/compose/spec/relationship-address-20261022.md（P-106：**称呼随阶段** ✓）、
  docs/compose/spec/initiative-stage-cap-20261022.md（P-107：**主动额度随阶段** ✓）
- 存根：core/src/sora/cognition/relationship.py（**天花板与一步** ✓）、
  core/src/sora/runtime/runs.py（**每回合一步** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-113
