---
feature: 审计 src 里的 75 处读时钟——约定存在且被一致遵守，所以这一轮不加门
status: done（否定结果）；docs-only，无代码变更
updated: 2026-10-29
---

# P-336 把 P-335 剩下的那条边界查了

## 1. 起点

P-335 的边界：

> **只审计了测试**：`core/scripts/` 与 `src/` 里读环境时钟的地方没有做同样的审计。

## 2. 读数：75 处 / 47 个文件

AST 扫 `core/src/sora`，找 `datetime.now()` / `date.today()` / `time.time()` / `utcnow()`：

```
ambient clock reads in src/sora: 75
files: 47
  8  gateway/store.py
  7  store/backup.py
  6  presence/companion_life.py
  3  cognition/relationship.py, store/db.py
  ...
```

**75 处很多，但大多数不是问题。** 分类后：

| 类别 | 数量 |
|---|---|
| 写时间戳（`isoformat()` / `ts` / `updated_at` / `created_at`） | **55** |
| 其余（可能是行为判断） | **20** |

## 3. 20 处里的形态：几乎全是「可选参数 + 环境默认」

```python
application/diary.py:_moment          return now or datetime.now(UTC)
application/diary.py:maybe_write      moment = now or datetime.now(UTC)
cognition/encoding.py                 moment = now or datetime.now(UTC)
cognition/relationship.py             moment = now or datetime.now(UTC)
persona/initiatives.py                moment = now or datetime.now()
presence/mood_vocab.py:is_fresh       moment = now or datetime.now(UTC)
presence/life_day.py:_local           clock.to_instant(clock.to_local(...))   # 注入的 clock
performance.py                        today = today or date.today()           # P-332 加的
```

**这就是 seam**：参数存在、默认值是环境时钟、测试可以传固定值。20 处里剩下的只有：

- `ports/clock.py:now` —— **时钟端口本身**，它就是那个默认实现，读环境时钟是它的职责；
- 几个模块级 `_now()` / `_utc_now()` / `_local_now()` 助手 —— 同样是**默认时钟**的角色，
  调用它们的行为函数（energy / curiosity / agenda）各自另有可注入的 seam（`test_curiosity_sweep.py`
  里就定义了自己的 `_Clock`）。

## 4. 结论：约定存在、被一致遵守、而且已经写在文档里

`ports/clock.py` 的第一段：

> Life paths need injectable time so multi-day behaviour (quiet hours, budgets, expiries,
> missed rituals) is testable without sleeping and without a second wall-clock truth.
> Anything that needs the current time in the initiative / prospective / ritual / runtime
> paths reads a ``Clock``; the default assembly wires :class:`SystemClock`, tests wire
> :class:`FakeClock`.

**它不是一条要我去建立的约定，是一条已经在的文件约定，而且遵守率是 20/20（除端口自身）。**

## 5. 所以这一轮不加门（这是判断，不是偷懒）

P-335 我给测试侧加了一道窄门，因为那里**真的有过一次失败**（我自己写的）。

`src/` 这边**没有缺陷可修**：75 处里 55 处是无害时间戳，20 处全部有 seam。
**在这个前提下写一道静态门，只能靠「时间戳 vs 判断」的启发式**——而那个启发式
（`isoformat()` / `ts` / `updated_at`）**本身就是模糊的**：一段写 `X.isoformat()` 的代码也可能是个判断。

**一道会误报的门比没有门更糟**：它教人忽略门。P-323 那一轮我正是因为没读一条已存在的约定，
差点把 `frozen-staleness` 改成「会失败」，被它自己的测试拦下。这次我先读了约定。

## 6. 想重算这份审计（一条命令）

```python
import ast, pathlib
ROOT = pathlib.Path("core/src/sora")
AMBIENT, SUFFIX = {"datetime", "date", "time"}, {"now", "today", "utcnow"}
# 对每个 Call，取点号链的倒数第二、最后一段：倒数第二段是 AMBIENT 模块名、最后一段在 SUFFIX 里，
# 或者链是 time.time —— 就计一处。再按 isoformat()/ts/updated_at/created_at 分成「时间戳」与「其余」。
```

## 7. 边界

- **分类是启发式的**：55/20 这个切分来自代码文本关键词，**我没有逐处读那 55 处**。可能有时间戳写入
  里藏着判断，也可能反之。
- **只看 `src/sora`**：`core/scripts/`（含 47 个测量脚本与几十个 probe）**没有统计**。
- **没有验证那 20 处的 seam 真的被测试用过**：`now or ...` 存在 ≠ 有人传过 `now`。
- **这一轮没有代码变更**：只加了文档；`doc_claims` 与进度索引重建通过，未跑整棵树
  （没有代码改动，ruff/pytest 不受影响——**这一点是判断，不是读数**）。
- **无真机**。