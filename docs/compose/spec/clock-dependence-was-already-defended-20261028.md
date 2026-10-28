---
feature: 时钟依赖真正被防住的地方不是「没人读时钟」，是那个 24 小时作息的夹具——而我绕过了它
status: done；补一支 flush-while-resting 测试 + 一道窄门
updated: 2026-10-28
---

# P-335 我上一轮说「不知道」，其实仓库早就防住了

## 1. 上一轮那句边界

P-334：

> **我没有审计其它测试是否也依赖真实时钟**——全仓有多少测试在 `09:00–18:00` 之外会失败，
> **不知道**。这是一个真实的、未被测量的风险。

## 2. 第一步：那个「不知道」其实有读数

整棵树在 **23:26–23:57** 跑过：`VERIFY_TREE_OK 14 gate(s)`，`3991 passed`。
**也就是说，工作时段之外跑，一套测试全绿。** 这不是猜测，是已经发生过的读数。

## 3. 第二步：静态审计（9 处）

`grep` 测试里的 `date.today()` / `datetime.now()` / `time.time()`：**9 处，全是可以的**：

| 位置 | 形态 |
|---|---|
| `test_gateway.py`（我上一轮加的） | 钉住 `hour=14`，真实读取只用来取时区 |
| `test_initiative_arbitration.py` | `_at_local(hour, minute)`，同样钉住 |
| `test_reply_hold.py` ×2 / `test_reply_pacing.py` ×2 | `_window_outside(now)`：把窗口**移开 10 小时**，
  任何时候都不包含 now —— **自适应** |
| `test_prompt_stability.py` | 用今天的日期当**针**，断言它**不在** persona 里（反过来才对）|
| `test_verify_tree_gate.py` | `time.time() + 60` 当「未来的 started_at」——相对偏移 |

**没有一处把环境时钟当期望值。**

## 4. 第三步：真正防住它的机制，我上一轮没看见

`test_deferred_reply.py` 的 `rig` 夹具第 59 行：

```python
await life.set_workday(start="00:00", end="23:59")
```

**它故意把作息设成 24 小时，好让没有一支测试会因为「跑的时候她正好在休息」而变红。**

**这才是这个仓库防住时钟依赖的方式** —— 不是「大家小心点」，是一个夹具。

**而我的 P-327 测试绕过了它**：我自己 `CompanionLifeStore(engine)` + 真实时钟，于是继承了默认的
09:00–18:00。**我不是遇到一个没有防线的问题，我是走了一条没有防线的路。**

## 5. 补上虚线的那一半：`flush_deferred` 在休息时段拒绝交付

`test_flush_waits_while_still_busy` 覆盖了 busy override；**「作息窗口外」那一半在 flush 路径上
从来没有测试**（`test_reply_hold.py` 只测纯函数 `reply_hold(phase)`，不测它的使用处）。

```python
class _RestingClock:
    """23:00 local: outside her 09:00-18:00 workday, so `reply_hold` says resting."""
    def now(self):
        return datetime.now().astimezone().replace(hour=23, minute=0, second=0, microsecond=0)

async def test_flush_stays_parked_while_she_is_resting(rig, events):
    await life.set_workday(start="09:00", end="18:00")   # the rig pins 24h; this wants a real window
    ...
    assert await runs.flush_deferred() == []
```

**失败过一次**：第一版没改正作息，`rig` 的 24 小时窗口让 flush 照常交付 → 测试红。**这恰好证明了
夹具确实在起作用。**

## 6. 一道窄门（只禁真正危险的那一种）

`tests/test_no_wall_clock_dependence.py`：**只禁「断言里读环境时钟」**。

```python
# 第一版错在这里：把所有 .now() 都算上，于是诬告了 42 个文件——
# clock.now() 是 INJECTED clock，正是让测试确定的办法，不是危险。
if receiver in {"datetime", "date", "time"} and name in {"now", "today", "utcnow"}:
```

改精确后全仓只有 **1 处**命中，而它是安全的（`time.time() + 60` 当未来时间戳），于是有了一条带理由的
白名单。新增任何一处 → 门红，并被要求写清理由。

**负对照（实跑）**：在 `test_deferred_reply.py` 的一个断言前插一句 `assert datetime.now().year > 2000`：

```
AssertionError: test_deferred_reply.py reads the ambient clock inside an assertion (1x,
allow-list says 0). An expected value taken from now() makes the test a function of when
it ran. ...
```

恢复后 15 passed。

## 7. 边界

- **这道门抓不到我真正踩的那个坑**：P-327 的测试自己没读时钟，是**生产代码在测试期间**读了它。
  静态扫测试文件看不见这种形态。**它挡的是直接形态，不是间接形态。**
- **「23:26 全绿」只覆盖了那一夜**：别的时刻（比如 00:00–09:00、月末、夏令时切换）没有逐个验证。
- **只审计了测试**：`core/scripts/` 与 `src/` 里读环境时钟的地方没有做同样的审计。
- **无真机**。