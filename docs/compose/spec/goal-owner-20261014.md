---
feature: goal-owner
status: implemented
updated: 2026-10-14
implementation-baseline: 8fbaf2f
implementation-state: verified-full-suite
---

# §3 的 owner 从未落地：三个目标群体混成一个待办列表

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §3](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§3 的 Goal 字段块点名 `owner companion / user / shared`，块下第二句是
产品规则：「用户目标、她的目标和共同目标不能混成一个待办列表」。本片
补的就是这一列。

探针读数（真库、真 store）：

```
migrations: 45 0046_goal_parent
created owner: NO KEY
owner param: NO PARAM (TypeError)
```

没有 owner 列，没有 owner 参数：到此为止每个目标都堆在同一个无差别的
pile 里，读面永远无法只取一份清单——正是那句话禁止的混合，而且混合
一旦发生就再也分不开。

四个候选里选它而不是先做 §14 `explain_active_goal` / candidate 入口：
仓内的 `lineage` 是 continuity 的实例/分支身份链，与目标出处是两个
概念，现在做 §14 是空壳；candidate/accepted 入口的 §4 三条件之二
「成功条件可理解」依赖尚不存在的 success_criteria，先做会是空检查。
owner 与 0044/0045/0046 的逐字段节奏一致，且是后两者（propose 入口、
success_criteria）的前置——提案时就要知道这是谁的目标。

## 2. 契约：闭词表 + 一次只要一份清单

- **写路径闭词表**：`GOAL_OWNERS = ("companion", "user", "shared")`
  （§3 原序）。未知 owner → `ValueError`，不入桶。自由文本的 owner
  可以有三种拼法，三份分离的清单会静默重新合并成一份。
- **默认 companion**：到此为止唯一的写入方是她自己的 goal 路径
  （`goal.create`），存量行回填 companion 是按构造不是按猜。
- **读路径过滤**：`list_goals(owner=...)` 一次只取一份清单——规则只有
  在读者能分开时才被守住。未知过滤值是**错误不是空结果**：「她没有
  user 目标」是一个断言（与 kind 过滤同理由）。
- **迁移回填只碰 NULL**：重跑不覆盖已设值（迁移直调测试固定两点）。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 迁移 0047_goal_owner | `db.py::_apply_0047_goal_owner`（`_ensure_column` + NULL 回填 companion） |
| owner 常量 | `life.py::GOAL_OWNERS`（有序元组，§3 原序） |
| 写路径校验 | `create_goal(owner=...)`：casefold 后查词表，未知拒绝 |
| 读面 | `get_goal` 行带 owner；`list_goals(owner=...)` 过滤（未知值 ValueError） |
| IPC 透传 | `goal_create` payload.owner → store（缺省 companion）；`goal_list` payload.owner → 过滤，两处 ValueError → `goal_error` |
| 测试 | `tests/test_goal_owner.py`（10） |

## 4. 不做

- **不动 candidate/accepted 入口**（§4 的另一半；propose/accept 要带着
  owner 一起做，owner 是它的前置而非替代）。
- **不动 success_criteria**（另一片；本片不假装 §4 的三条件已可检查）。
- **壳侧无 owner 分段 UI**（D2）；shell 不消费 goal.* 命令（既有事实）。
- **协议无需变更**：payload 不逐字段枚举，goal.create/goal.list 透传
  新字段即达。

## 5. 验证计划（预注册）

1. `tests/test_goal_owner.py`：词表 == §3 三型原序；默认 companion；
   三 owner 逐个回转（create→get→list）；未知 owner 拒绝且不留行；
   三清单永不混合（2 companion + 1 user，过滤 + 全量计数）；未知过滤
   值是错误；fresh 迁移有列；迁移直调（旧形表 NULL→companion +
   重跑不覆盖已设值）；WS goal.create 带 owner / 缺省 / 非法 + goal.list
   过滤 / 非法收 goal_error；结构 pin：create_goal 源码读
   `GOAL_OWNERS`（防词表被抄进函数体）。
2. 负对照：A 删写路径校验 → 非法 owner 用例转红；B 删读面过滤子句 →
   混合用例转红。
3. 门：定向（含相邻 goal 测试）→ ruff → doc_claims（迁移 46）→
   全量 argless pytest。

## 6. 实现记录

### 6.1 三处判断

1. **校验在 Python 不在 SQL CHECK**：词表是闭集纪律，CHECK 会把拒绝
   推给 sqlite 的错误形状，而契约是 `ValueError` 讲清三个合法值
   （同 kind/status 的理由）。
2. **回填而不是留 NULL**：NULL 行在 owner 过滤下永远不可见，等于把
   「分不开」换个姿势留着；companion 是这批行按构造的归属。
3. **IPC 两面都接**：`goal_list` 不接 owner，「不能混」就只是写路径
   的一句注释——规则要可调用才算存在。list 的 ValueError 不捕会以
   服务端故障浮出，而它是一个讲得清理由的拒绝。

### 6.2 负对照读数

- A（`if False and normalized_owner not in GOAL_OWNERS`）→ **2 个转红**
  （store 拒绝用例 DID NOT RAISE + WS 非法 owner 收到 goal.state 而非
  error）——写路径承重。
- B（`if False and owner is not None` 于 list_goals 过滤处）→ **2 个转红**
  （三清单混合用例多出一行 + WS goal.list 返回两份）——读面承重。
- 两次对照后已恢复，`git grep NEG-CONTROL` 零残留。

### 6.3 Verification（定向）

- `tests/test_goal_owner.py` **10 passed**；
- 相邻回归 66 passed：goal_tree / goal_types / goal_status_terminal_guard /
  advance_terminal_guard 同轮；
- ruff 全范围 `All checks passed!`；
- doc_claims：迁移 **46**（handoff §6.118 声明处）+ DOC_CLAIMS_OK；
- 全量 pytest：见 §6.5。

### 6.4 教训

- **位置 pin 再次移动**：`test_goal_types.py::test_migration_is_registered_in_the_ordered_list`
  的 `MIGRATION_IDS[-1]` pin 在本片自然转红（0046→0047）。上一片刚把
  它改成 0046，这次再改成 0047——**它红了才是工作正常**，注释里已记
  两轮移动的沿革。
- `create_async_engine` 是**同步工厂**，初稿 `await` 它拿到
  `TypeError: object AsyncEngine can't be used in 'await' expression`。

### 6.5 末道门

- 全量 pytest（core 下 argless）：**2345 passed / 10 skipped /
  3 xfailed**（上一切片 2335 + 本片新增 10，对账吻合）。
