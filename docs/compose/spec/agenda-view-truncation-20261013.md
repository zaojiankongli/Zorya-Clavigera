---
feature: agenda-view-truncation
status: implemented
updated: 2026-10-13
implementation-baseline: 8201207
implementation-state: verified
---

# Agenda 视图：count 在说谎，而且无日期的行没有稳定次序

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §7](../../spec/goals-life-v1.md)（休眠后重新评估）。

## 1. 先核实现状：休眠是对的，视图在说谎

探针分两趟。**第一趟证明休眠行为正确**：6 天睡眠后卡片仍然同时显示
迟到的与未来的（迟到的保持可见）、`expire_overdue` 只关掉真正过期的、
第二次清理找不到任何东西——「重新评估，不逐分钟补跑」这条**已闭环**。

**第二趟发现两处真缺陷**（60 条无日期 open 承诺）：

```
count returned: 50          # 实际 60
items returned: 50
keys in the payload: ['count', 'items', 'now']
missing ids: n50..n59       # 静默丢弃，且丢的是最新的
```

### 缺陷 A：`count` 是「返回了几条」，不是「一共有几条」

`view()` 返回 `{"count": len(items), ...}`，而 `items` 被 `LIMIT 50`
截断。于是一个有 60 条承诺的系统**报告自己有 50 条**。
§7 说 Agenda 是「计划视图」——一个会把 60 条说成 50 条、且**没有任何
截断信号**的视图，是**用省略说谎**。

壳侧只拿到 `count`，无从知道被截断了；用户看到 50 条，
结论是「一共就这些」。

### 缺陷 B：无日期的行没有稳定次序

`ORDER BY due_at IS NULL, due_at` 对**无日期行彼此之间没有 tiebreak**，
SQLite 于是按扫描顺序返回——`n50..n59` 被丢掉不是「最旧」，
只是「排在后头」。

这正是 `activity_autonomy.py:313-317` 为候选立过纪律的同一族：
**「她选了哪个」不能取决于 SQLite 的扫描顺序**，否则就是
「刷新一下她的想法就变了」。`project.py:347`、`shared_project.py` 的
读路径都已用 `(created_at, id)` 固定，唯独 agenda 视图没有。

## 2. 契约

### 2.1 `count` 变成真总数，并新增 `shown`

```python
{"items": [...], "count": <真实总数>, "shown": len(items), ...}
```

- `count` = **不带上限的真实条数**（一次 `COUNT(*)`，与 LIMIT 无关）；
- `shown` = 本次实际下发了几条；
- `count > shown` 即截断信号，**壳可以据此显示「还有 N 条」**，
  而不是把截断误读成全部。

**为什么不是 `has_more: bool`**：布尔丢掉「还差多少」这个用户真正想
知道的信息；`count`/`shown` 两个数字都下发，各自可单独使用。

### 2.2 稳定 tiebreak

两处查询都加 `, <id> ASC` 作为最终 tiebreak（intention 用
`intention_id`，next_step 用 `next_step_id`）——与
`activity_autonomy` 的 `(created_at, candidate_id)`、`project.py` 的
`(created_at, project_id)` **同一形状**。

**这同时修掉缺陷 B**：无日期行按 id 稳定排序，于是

- 哪 50 条被返回是**确定的**（`n0..n49`，即 id 最小的 50 条）；
- 「刷新一次就变」不可能发生。

### 2.3 不做

- **不取消 LIMIT**：它是防线（卡片不该无限长）；本片修的是
  **上限要诚实**，不是取消上限。
- **不改 `expire_overdue`**（探针证明它已正确）。
- **不改卡片文案**：壳怎么显示「还有 N 条」属 D2；
  本片只保证**数据里有这个事实可显**。

## 3. 验证计划（预注册数字）

1. `tests/test_agenda_view_truncation.py`：
   - **核心回归 A**：60 条承诺 → `count == 60`、
     `shown == 50`（**不是** `count == 50`）；
   - **核心回归 B**：连续两次 `view()` 返回的 id 序列**逐字相同**
     （无日期行不再取决于扫描顺序）；
   - **截断信号可用**：`count > shown` 可判定，且差值等于被丢弃的条数；
   - **恰好等于上限时不谎报**：50 条 → `count == shown == 50`；
   - `expire_overdue` **不受影响**（休眠纪律不回退）；
   - 两种 kind 各自独立计上限（intention 50 + next_step 50
     不是合计 50）。
2. **负对照**：把 `count` 改回 `len(items)` → 核心回归 A 转红。
3. 既有回归：`test_agenda_view`、`test_agenda_reminder`、
   `test_life_loop`、`test_ipc`、`test_protocol_surface`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 44）→ `perf_all.py`（**完整 25 步**）。

## 4. 风险

- **多一次 `COUNT(*)`**：视图每次调用多一条聚合查询。
  可接受（这不是热路径，卡片按需生成，且 50 行上限下成本固定）。
- **壳若按 `count` 渲染「共 N 项」而 `items` 只有 50**：那正是本片
  要的——壳现在**能**显示「共 60，显示 50」。

## 5. 实现记录

### 5.1 落地清单

| 件 | 位置 |
|---|---|
| 真总数 + 截断信号 | `agenda.py::view` 返回 `count`（真总数）/`shown`（实际下发） |
| 两次 `COUNT(*)` | 两种 kind 各一条，与 LIMIT 无关 |
| 稳定 tiebreak | 两处 `ORDER BY …, <id>` |
| 测试 | `tests/test_agenda_view_truncation.py`（8） |

### 5.2 两处实现时的判断

1. **`count`/`shown` 两个数字，不用 `has_more: bool`**：布尔丢掉「还差
   多少」这个用户真正想知道的信息。两个数字各自可单独使用，壳能据此
   显示「还有 N 条」。
2. **tiebreak 放在 SQL 里而不是 Python 排序里**：SQL 已经在做 ORDER BY，
   在 Python 里再排一次等于承认 SQL 那个不完整——而且 Python 排的只是
   **被 LIMIT 截剩的 50 条**，丢掉的 10 条还是扫描顺序选的。
   **必须在 SQL 里收口，截断才是确定的。**

### 5.3 一次被自己的用例纠正的期望

我第一版断言「cap 丢掉的是 `n50..n59`」（数值意义上的最大）。跑完红了：
实际丢掉的是 `n5..n9`——因为 **id 是 TEXT，`ORDER BY id` 是字典序**
（`n0 < n1 < n10 < n11 < … < n19 < n2`）。

**这不是缺陷，是我的期望错了**：字典序是确定且可复现的，正是本片要的
性质。改成断言「`shown == sorted(shown)[:LIMIT]`」——**固定规则本身
（id 序的确定性尾部）而不是我脑中的数字序**，并把「id 是 TEXT 所以
按字典序」写进注释，将来改排序的人必须同 commit 改这条期望。

### 5.4 Verification

- `tests/test_agenda_view_truncation.py` **8 passed**：
  **核心回归 A**——60 条 → `count == 60`、`shown == 50`（不是
  `count == 50`）；截断可判定（差值恰 10）；**恰好 50 条时不谎报**
  （`count == shown == 50`）；**两种 kind 各自独立计上限**
  （60+60 → `count 120` / `shown 100`）；
  **核心回归 B**——连续两次 `view()` 返回的 id 序列**逐字相同**；
  **确定性尾部**——`shown == sorted(shown)[:LIMIT]`；
  有日期的仍排在无日期之前（卡片顺序不回退）；
  **休眠纪律不回退**（6 天睡眠、只关真正过期的、未来不被预触发、
  第二次清理为空、迟到的保持可见）。
- 定向 **54 passed**：上表 + `test_agenda_view`（19）、`test_life_loop`、
  `test_ipc`、`test_protocol_surface`、`test_architecture_layers`。
- **负对照**：摘掉 intentions 的 `, intention_id` → **稳定性用例转红**
  （`At index 2 diff: 'n2' != 'n10'`，正是字典序证据），休眠用例**不受
  影响**（证明两者独立）。恢复后 27 passed、`ruff` 全范围绿。
- 全量 pytest **2299 passed / 10 skipped / 3 xfailed**（522s），零失败。

### 5.5 未做（明确不冒充）

- **LIMIT 不取消**：它是防线（卡片不该无限长）；本片修的是**上限要
  诚实**，不是取消上限。
- **壳侧不显示「还有 N 条」**：数据里已有这个事实可显，文案属 D2。
- 不改 `expire_overdue`（探针证明它已正确）。
- **协议未重生成**：`agenda.state` 的 payload 多两个字段，但 shell 不
  消费 `count`/`shown`（`test_protocol_surface` 绿）；若壳要用应同片
  重生成——这里没有，故未做。

### 5.6 末道门

- 全量 pytest **2299 passed / 10 skipped / 3 xfailed**（522s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **44**，本片不建表）。
- `perf_all.py`（**完整 25 步**）：见提交信息。
- 协议未改动，故无需重生成。