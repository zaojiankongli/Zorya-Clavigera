# B3 · 只读观察点（观察不看改写）

> 调研出处：`new-architecture-and-astrbot-survey-20261031.md` §3.2 · B3
> 验收样式：「类型上无法返回修改后的 payload（不是靠约定）」

## 1. 借了什么，没借什么

AstrBot 的钩子系统提供两类能力：

| | AstrBot | 本片 |
|---|---|---|
| **观察**（`on_agent_begin/done`、`on_llm_tool_respond`、`after_message_sent`） | 有 | **借**——做成只读订阅 |
| **改写**（改 `system_prompt`、改输出链） | 有 | **不借**——设计上做不到 |

不借改写的理由不是洁癖：改 system prompt 正好打掉 prompt 缓存不变量（B1 上一片
刚把缓存命中做成门禁）与人设稳定性。所以这里的目标是把"观察"这一半引进来，
同时让"改写"**写不出来**。

## 2. 实现范围：`core/src/sora/runtime/turn_observation.py`

```
TurnObservation    frozen + slots 的内容无关事实：moment / run_id / conversation_id
                   / at_ms / subject / outcome / counters / annotations
TurnObserver       Protocol，__call__(observation) -> None
TurnObservationBus 订阅与广播，逐订阅者 fail-soft
publish_turn_observation(...)  构造并广播，永不抛出
```

### 为什么"内容无关"不是矫情

这个结构的用途就是**被记录**。任何自由文本字段都会让 prompt、私人想法或密钥距离
一条日志只有一个 `logger.info`。所以字段只有 id、枚举、计数、时长；
`test_every_observation_field_is_typed_and_content_free` 同时禁止
`dict[str, Any]` 逃生舱和 `text/content/prompt/message/body/args` 这类字段名。
将来真需要内容，得**新增一个带自己决策记录的字段**，而不是加个 dict。

### 类型保证是怎么固定的

`test_the_observer_protocol_returns_none` 有一个真实的坑，我第一版就踩了：
模块有 `from __future__ import annotations`，所以
`inspect.signature(...).return_annotation` 拿到的是**字符串** `'None'`。
用 `is None` 比较会误红；更糟的是，与字符串 `'None'` 比较会**误绿**——
一个只是拼写正确的错误注解也能通过。所以改用
`typing.get_type_hints()` 真正解析，再断言 `is type(None)`。

## 3. 接线：挂在**已经存在**的回合收尾处

`runtime/runs.py` 的 `_run_stream` 有一个唯一的 `finally`，
里面本来就调用 `_publish_timing_trace(timing, outcome)`。观察点就挂在那儿，
并且**用同一份 trace 构造**，不新增插桩：

```python
publish_turn_observation(
    "turn_end",
    run_id=trace.get("run_id") or "",
    outcome=outcome,
    counters={"stages": len(trace.get("stages") or ()), **已有计数器},
)
```

用同一份 trace 是关键：两份账本各算一次，迟早会对不上，而对不上的那天没人知道该信哪个。
`test_the_runtime_publishes_turn_end_from_the_existing_trace` 固定这一点。

## 4. 验证

| 项 | 读数 |
|---|---|
| `tests/test_turn_observation.py` | **11 passed** |
| 全量 `uv run pytest -q` | **4090 passed, 10 skipped, 2 warnings in 1494.33s (0:24:54)**，0 failed（4079 → 4090，+11 条即本片门禁） |
| `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| 分层门禁 | `turn_observation` 落在 `runtime/`（L4），无需改 `LAYERS` |

### 4.1 负对照（两个都跑了）

| 注入的缺陷 | 结果 |
|---|---|
| `TurnObserver.__call__ -> TurnObservation`（开放回写通道） | `FAILED test_the_observer_protocol_returns_none`，报 `got <class 'TurnObservation'>` |
| `@dataclass(frozen=False, ...)` | `FAILED test_the_observation_is_frozen_and_slotted`，报 `DID NOT RAISE FrozenInstanceError` |

另有一条**顺序**负对照：`test_one_broken_observer_does_not_blind_the_others`
把坏订阅者注册在好订阅者**之前**——如果 `publish()` 遇错即停，好订阅者就拿不到
观察。逐订阅者 catch 才让它成立。这条防的是最要紧的失效：诊断因为某个插件崩了而整体失声。

## 5. 诚实清单（未做）

- ~~**没有订阅者就没有收益**~~ → **已补**，见
  `b3-turn-diagnostics-window-20261031.md`：诊断窗口订阅总线，`diag.get` 输出、
  设置页渲染，并有 e2e 端到端证明。
- **只接了 `turn_end` 一个点**。`turn_begin` / `model_request` /
  `tool_result` 三个 moment 已在闭集里声明，但**没有任何调用方**——
  `TurnObservationBus.subscribers` 在生产里还是空的，测试之外没有订阅者。
  形态已定、接线待做。
- **没有订阅者就没有收益**。诊断面板、日志输出、审计查询都还没消费这个总线。
  诊断窗订阅者已在 `b3-turn-diagnostics-window-20261031.md` 接上；
  `model_request`/`tool_result` 的生产发布点已在
  `turn-observation-wiring-20261110.md` 接上。
- **没有真实回合的 e2e 读数**。本次只验证了总线自身的行为与接线位置，
  **没有**在一条真实对话回合里断言"观察确实到达订阅者"。
- **未接 `RuntimeTimingRecorder` 之外的信息**。工具调用、模型重试这些 richer
  moment 需要各自的插桩，本片没做。

## 6. 与调研验收的关系

调研给 B3 的验收样式是"类型上无法返回修改后的 payload（不是靠约定）"。
这一条**已达成并被固定**（§4.1 第一行负对照）。但 B3 的**价值**在于"审计与诊断的天然插入点"
——那要求真的有订阅者，目前为零。所以：**形态完成，能力未上线**。
