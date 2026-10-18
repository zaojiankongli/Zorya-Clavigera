# Episode 只增不闭：路线图那句「生命周期尚未闭环」的精确机制

日期：2026-10-18（本目标第 76 回合）
本片性质：把一条含糊的路线图缺口，落到确切的机制与证据上；并修掉一处**与代码不符的注释**
状态：缺口**确认存在**；注释已更正；**没有实现关闭策略**（那是产品判定）

## 1. 路线图说的那句话

`sora-overall-plan.md` §0.1 的 C1 深度记忆行写着：

> Episode 生命周期、证据链接、多视角评价**尚未形成闭环**

本片去查「生命周期」这一半到底缺什么。

## 2. 证据：Episode 被创建、被延续，**从不被关闭**

| 步骤 | 谁做 | 是否在生产中可达 |
|---|---|---|
| 创建 | `create_episode_on` | **是**（`runs.py:3069`、`3081`） |
| 延续 | `continue_episode_on` | **是**（`runs.py:3079`） |
| **关闭** | `close_episode_on`（`episode.py:194`，唯一写 `status='closed'` 的地方，`:208`） | **否 —— 零生产调用者** |

`close_episode` / `close_episode_on` 的唯一调用者是
`tests/test_episode_shared_history.py:646`。**与 `revalidate_schema`（第 73 回合）
是同一个形状：实现了、文档齐、测试过了、生产不可达。**

排除其他可能的关闭路径（都已实测）：

- `UPDATE episodes` 全库只有两处：`episode.py:207`（那个 closer）与
  `lifecycle.py:145/302`（都写 `status='invalidated'`，是**隐私删除**路径，不是关闭）；
- `lifecycle._close_derived_entities` 的名字像会关闭派生实体，但它**不碰 episodes**；
- 全库写 `'closed'` 的地方只有 `episode.py:208` 与 `culture.py:112`（play_sessions，无关）。

## 3. 后果：一个 activity 永远只有同一个 episode

`runs.py` 的项目提交路径（约 :3057）逻辑是「有活跃 episode 就延续，否则新建」。
由于**没有任何东西把 episode 变成非活跃**，那个 SELECT 每次都命中同一行：

```sql
SELECT id FROM episodes WHERE activity_id = :aid AND status = 'active'
ORDER BY started_at DESC LIMIT 1
```

**于是那个「否则新建」的分支实际上是死代码**：一个共同项目从第一天起就只有一个
episode，此后每次提交都追加进去。

## 3.1 更正（第 77 回合）：跨天延续是**刻意的**，我上一轮的框定错了

本片最初把「按天分段从不发生」写成了缺陷的后果。**这个框定是错的**，
纠正它的是测试自己：

```python
async def test_story_continues_across_days_on_same_episode(env):
    ...
    # "Next day": a fresh store view over the same DB restores the open episode.
    ...
    # Closing is idempotent-ish: closed episode leaves the open list.
    closed = await fresh.close_episode(episode_id=eid)
```

**测试名和注释都写明**：episode **就是要跨天延续**的（「next day」后同一个
episode 被恢复是预期），并且它**手工调用 `close_episode`** 来结束。

所以设计不是「按天分段」，而是**「一个 episode 延续到被某件事关闭为止」**。
真正的缺口因此不是「分段没做」，而是**生产中没有任何东西触发那次关闭**
（这也解释了为什么唯一调用 closer 的地方是测试 —— 测试在演示预期用法）。

本片没有改 §3 的机制证据（创建/延续可达、关闭不可达），只改框定。

## 4. 顺带修掉的一处「与代码不符的注释」

那句注释原文是：

```python
# Episode: continue today's open episode for this project, else start one.
```

**「today's」在查询里不存在** —— 没有日期条件。这正是本会话反复在修的一类东西：
**只在散文里成立、没有任何机制核对的声明**。已改成它实际做的事，并把 §2 的证据
写在注释里，好让下一个读的人不必重新推导一遍。

**没有顺手加日期过滤**：episode 该在什么事件上结束（闲置？显式动作？某个项目
里程碑？）是**产品判定**；挑一个是替 owner 拍板，和「让代码符合它自己的注释」
不是一回事。§3.1 的更正也说明：**按天并不是设计意图**，所以加日期过滤更不是
「修回原样」。

## Verification

| 项 | 结果 |
|---|---|
| `close_episode*` 生产调用者 | **0**（唯一调用者在测试） |
| 写 `episodes.status='closed'` 的位置 | 恰好 1 处（`episode.py:208`），且无人调用 |
| 其他关闭路径 | 已排除（`lifecycle` 只 invalidate；`_close_derived_entities` 不碰 episodes） |
| 改动是否只动注释 | 是：`git diff` 为 −1/+17，删除的唯一一行是那句旧注释，其余全是新增注释 |
| `runs.py` lint | 全绿 |
| `test_episode_shared_history.py` | **16 passed** |
| 全量 pytest | 见下 |

## 未做（写明）

- **没有实现 episode 关闭策略**（产品判定，见 §4）。
- **没有实现按天分段**（同上）。
- 没有核对 `list_open` 的上限（`limit=2`）在「永不关闭」下是否足够缓解表面症状 ——
  它限制了 prompt 里出现的条数，所以症状是「旧的仍未结束的 episode 可能被当成当前的」，
  而不是「prompt 无限增长」。这一点是推断（读的是 `open_episodes` 的 LIMIT），
  **没有跑端到端确认**。
- 路线图 §0.1 那一行没有改：该文件当前由另一片在改（避免写入冲突），
  且本片是**确认**它而非推翻它。
