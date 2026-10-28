---
feature: 我给 P-327 写的那支测试，只在白天会过——时钟依赖是我自己引入的
status: done；独立成片因为这是一个不同类型的缺陷
updated: 2026-10-28
---

# P-334 一支只在上班时间才通过的测试

## 1. 怎么发现的

P-333 收尾跑整棵树时，`pytest` 报了一支失败——**不是 P-333 改的东西**：

```
FAILED test_gateway.py::test_a_parked_bridge_request_can_collect_the_late_reply
E  AssertionError: the park must be delivered once the hold lifts
E  assert []
```

那是我在 **P-327** 写的测试：停车 → 清掉 busy override → `flush_deferred()` 交付。而它现在
返回了**空列表**（什么都没交付）。

## 2. 原因：`flush_deferred` 会看她的作息

`runs.py` 的 `flush_deferred`：

```python
if self._pacing.holds:
    life = await self._companion_life.derive_life_state(self._clock.now().astimezone())
    if reply_hold(life) is not None:
        return []
```

`reply_hold` 的 hold 有**两个来源**：busy override（我在测试里清掉了），以及**她的工作时段之外**
（默认 09:00–18:00）。

**P-327 那次跑是 19:00 左右——已经过了 `workday_end`，但仍在「还算在场」的宽限里**，所以通过。
**P-333 这次是 23:26**，远在窗口外 → `reply_hold` 返回 resting → `flush_deferred` 拒绝交付 → `[]`。

**这支测试只在白天会过。** 而这一整个会话里，我在别人（和平台）的代码里找的正是这种东西：
`test_a_known_failure_reports_red_without_breaking_the_suite` 用了 `date.today()`、
`reply_pacing` 的硬币取决于日历——**这次是我自己写的。**

## 3. 修法：注入一个工作时段内的固定时钟

`RunController` 本来就接受 `clock=`：

```python
class _WorkdayClock:
    """A clock at 14:00 local: inside her 09:00-18:00 workday window."""
    def now(self):
        return datetime.now().astimezone().replace(hour=14, minute=0, second=0, microsecond=0)

runs = RunController(..., clock=_WorkdayClock())
```

**注意不能改用 `ReplyPacing.off()`（`holds=False`）**：那是「关掉整套作息机制」，于是消息
**根本不会停车**——测试的前提就没了。要的是「会停车、且之后能交付」，所以必须**保持 holds=True，
但让时钟落在工作时段内**。

## 4. 验证

- **在 23:30（窗口外）跑**：`1 passed`——修之前同一时刻是红的；
- 全量 `test_gateway.py` 通过；
- 整棵树 14 道门全绿。

## 5. 边界

- **这个假时钟把「她在上班」写死成 14:00**：它测不到「休息时段不交付」那条规则。
  那条规则由 `test_reply_hold.py` 等覆盖，本片没有复核。
- **我没有审计其它测试是否也依赖真实时钟**：这一片只修了**我自己**新引入的那一处。
  全仓有多少测试在 `09:00–18:00` 之外会失败，**不知道**——这是一个真实的、未被测量的风险。
- **无真机**。