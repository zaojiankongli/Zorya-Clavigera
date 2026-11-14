# 健康看板接线：五个部件全部上报 — 2026-11-03

HealthBoard 在最初那一片只有 `runtime` 一个部件在报表（生活 pump 每跑完一圈
报一次健康，抛错时报失败）。其余四个部件名（`gateway` / `indexing` / `voice` /
`models`）已经声明，但它们真正失败的地方全都是

```python
except Exception:
    pass
```

从外面看，一个连续失败的部件和一个健康的部件完全一样——这正是健康看板要
消除的形状。

## 范围

- `core/src/sora/runtime/runs.py`
  - 构造参数 `health`；新增 `_report_health(part, error=None)`（无看板时空操作）。
  - 模型流：`_consume` 里成功的回合报 `models` 健康；`ModelProviderError` /
    传输错误等真实失败报 `models` 失败。用户点「停止」抛出的
    `asyncio.CancelledError` 不算模型故障，不记。
  - 索引：`_index_assertions` 的三条入队路径与 `catch_up()` 全部接入。批量
    入队失败后逐条兜底，兜底也失败时只报一次失败（错误文本取批量那次），
    全部成功时报一次健康。
- `core/src/sora/app.py`：`RunController(..., health=health)`。
- `core/src/sora/gateway/service.py`：`_execute` 在 `finally` 里按本次投递结果
  报 `gateway`；超时、异常报失败，settle 成功与「排到队里等回复」报健康。
  用户取消（`CancelledError`）不记。
- `core/src/sora/ipc/handlers/voice.py`：新增 `_voice_health(...)`；
  `voice.speak`（单段与队列两种）与 `voice.transcribe` 上报 `voice`。
  `disabled` 档位是配置状态，不进看板——未配置语音不构成部件故障。

## 语义

- 看板只投影非健康部件（`failing` / `degraded`），健康部件只出现在名字列表里，
  所以接线不会让诊断页变长。
- 「连续」的定义由 `HealthBoard` 持有：一次成功清零。模型流每回合成功都会
  清零，所以 `models` 只在连续失败时才会出现在诊断页。
- 取消 / 停止是用户动作，不会把任何部件推入 `degraded`。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_health_wiring.py`
  → 8 passed（模型连续失败到 failing、成功清零、取消不入账、索引 catch_up
  失败上报、索引健康清零、TTS 失败上报、disabled 语音不记、ASR 失败上报）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_health_board.py
  ../tests/test_health_wiring.py ../tests/test_active_run_protocol.py
  ../tests/test_voice_ports.py ../tests/test_chained_voice.py ../tests/test_gateway.py`
  → 86 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 全量套件：`cd core && uv run pytest -q` → 4305 passed / 10 skipped。四条红里
  一条是与语音所有权切片相关的那处断言过期（`useCompanion("main")` 已带参数），
  已按实际形状更新；其余三条为并发负载下的计时抖动，单跑通过。

## 诚实清单（未做项）

- 健康状态不持久化：Core 重启后计数从零开始（连续失败是运行时观测）。
- 网关的失败计数只在 `_execute` 里记：HTTP 层的入站拒绝（`gateway_busy`、
  `idempotency_conflict`）是调用方的错误形状，不算部件故障。
