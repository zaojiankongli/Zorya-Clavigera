# B4 R11：诊断面还缺一道闸门（自我修正之二，同日第九轮）

R10 修完"诊断面撒谎"，这一轮又发现**它漏报了一种状态**。

## [S1] Problem

`diagnose()` 报告的全部是**配置**闸门：`disabled` / `outside_allowed_hours` /
`vault_sealed` / `busy` / `pending_tools` / `consent_required` / `no_executor`。

但 tick 的拒绝原因里有一个高频项 —— **`no_candidate`**（在 tick 逻辑里出现 6 次）
—— **完全不在闸门表里**。

于是这个状态会得到一份"全部通过"的报告：

> 开关开着、时间在窗口内、库开着、不忙、没待办工具、有同意、有可执行器
> → `blocked_by: None`

而她就是不动，因为**队列是空的**。

对用户来说，"配置全对 + 什么都没发生"和"功能坏了"是同一个现象。
这恰恰是这个命令存在的理由，却被我自己漏掉了。

我在 R9 的遗留里写「`available_kinds` 刻意不合并」就翻篇了 ——
那句话其实指向的正是这个洞：**我报告了"她能做什么"，没报告"她有没有事做"。**

## [S2] Fix

新增 `no_work_pending` 闸门，由 `work_is_pending()` 判定。

### `diagnose()` 刻意保持为纯函数

第一版把查询写进了 `diagnose()`，让它变成 async —— 结果 11 条测试变成
"coroutine was never awaited"。那不只是测试问题，而是**分层问题**：
一个职责是"解释世界"的函数不该自己做 I/O。

所以分开：

- `work_is_pending(initiatives)` —— 持有 store 的一侧做**有界存在性查询**
  （`list_proposed(limit=1)`，不是计数：问题是"队列空不空"，
  数没人会看的行是浪费）；
- `diagnose(..., work_pending: bool | None)` —— 纯函数。

### 三态而不是两态

`work_pending` 是 `bool | None`，`None` 表示**查不到**，
报成 `unknown` 而不是 `False`。

理由：一个 store 抛异常时，"查不到"如果被读成"没事干"，
就把一次诊断失败变成了一句自信的假话 ——
而这正是这个函数要消灭的东西。**未知不是失败状态**，所以 unknown 永不阻塞。

## [S3] 闸门顺序是建议，不是 tick 的镜像

我原先在 docstring 里写「`blocked_by` 是**评估顺序上第一个**」。查证后发现这是假的：

- tick 的真实顺序是 `no_candidate`（:301）**在前**、`_pick_kind`（:351）在后；
- tick 把"没有可执行器"直接归入 `no_candidate`（:353），
  所以它**从不**说出 `no_executor` 这个原因。

而我的列表把 `no_executor` 排在 `no_work_pending` 前面。**这在建议上是对的**
（队列为空时装执行器毫无用处），但那句"评估顺序"是假的。

处理方式：**保留建议顺序，把那句话改成实话** —— 顺序是"先修哪个"的判断，
不是 tick 的镜像，并说明为什么在这一处故意不同。

### 这次是测试抓到我自己的不一致

我先改了 docstring 说"顺序是建议"，但**忘了真的去重排列表**。
新写的 `test_the_gate_order_is_advice_not_a_mirror_of_the_tick` 立刻失败：

```
AssertionError: assert 7 < 6
# ['disabled', ..., 'no_executor', 'no_work_pending']  ← 实际顺序与文档相反
```

如果只写文档不固定顺序，这句话会一直假下去。

## [S4] Files

- `core/src/sora/application/activity_autonomy.py`：`no_work_pending` 闸门、
  `work_is_pending()`、`diagnose()` 恢复为纯函数、docstring 改为实话、
  实际重排闸门顺序；
- `core/src/sora/ipc/server.py`：处理器传 `work_pending=await work_is_pending(...)`；
- `tests/test_autonomy_diagnostic.py`：19 条（新增 5 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_autonomy_diagnostic.py` | **19 passed**（新增 5 条） |
| 新增：**配置全对但队列空 → 说"没活干"** | `blocked_by == "no_work_pending"`，而不是全部通过 |
| 新增：**有候选 → 该闸门放行** | 造一个 `intention_due` 候选后 `blocked_by is None` |
| 新增：**store 抛异常 → 报 unknown 而不是 false** | `passing is None` / `unknown is True`，且**不进** `blocked_by_all` |
| 新增：**`diagnose()` 是纯函数** | 无事件循环、无 store、无 await，直接返回 dict |
| 新增：**顺序是建议不是镜像** | `no_work_pending` 在 `no_executor` 之前；两者都未满足时 `blocked_by` 仍指向 work |
| `ruff` / `acceptance_smoke` / `doc_claims` | All checks passed / OK / OK |
| 全量 `uv run pytest -q` | **1676 tests / 0 failed / 12 skipped**（junit 精确统计） |

## [S8] 这一轮的方法

和 R7–R10 一样：**把自己写进遗留清单的句子当真，然后去查它。**
R9 我写「`available_kinds` 刻意不合并」当作收尾，那句话其实是一个
没说出口的问题 —— 配置和能力我报了，**机会**没报。

一个"已知的取舍"和一个"没看见的问题"在文字上很像。
区别在于：取舍有理由，没看见的问题只有一句"先这样"。

## [S9] Limitations / not accepted

- `work_is_pending` 只看**是否有 `proposed` 候选**。候选是否会被仲裁通过
  （安静时段、免打扰、每日上限）**不在这里判断** —— 那些是仲裁器的职责，
  且它们因时刻而变，混进来会让这个诊断变得不稳定。`last_reason` 里能看到。
- `no_work_pending` 为 `unknown` 时（无 store 或查询失败）**不阻塞**，
  这是有意的：不知道不等于失败。
- 自治开关写入口仍**待产品口径决定**（实现约束见
  `autonomy-status-truthful-20261004.md` §S8）。
- B4 其余遗留：seq 不跨重启连续（有意）；补发按查询非订阅；无 checkpoint；
  分享呈现层未做；锁库不取消远端请求；锁库顺序修正只在 IPC 路径。
- 真模型、干净机、原生双窗、签名验收（F1/F2）未做；真 Provider 评测仍 SKIP。
