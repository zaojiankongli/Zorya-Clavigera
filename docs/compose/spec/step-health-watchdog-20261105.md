# 进度看门：steps 部件进健康看板 + 服务层 dispatch 期限 — 2026-11-05

Super-agent 借题卡与目标闭环架构 v3.2 的「注意力与健康」视图里，
HealthBoard 只看失败、五个部件（runtime/gateway/indexing/voice/models）
没有覆盖后台步骤。本片把步骤管线接进看板，并补上 dispatch 环节的
确定性期限。

## 两个缺口

1. **步骤成败不上报**：一次 attempt 的失败（执行器崩溃、期限到点）与
   成功对诊断面完全不可见——「安静的停滞」和「连续失败的步骤」读起来
   一样。
2. **dispatch 环节无期限**：`ModelStepExecutor` 自带 60s 单请求墙钟期限
   （`test_activity_deadline` 已固定住），但项目读取与非模型执行器没有
   任何期限；一个挂起的执行器会让 attempt 永远停在 dispatched、预算
   永远占用（代际门也收不回这笔账）。

## 范围

- `core/src/sora/health.py`：`PARTS` 增 `"steps"`（闭词汇的常规扩展，
  diag 投影自动带出）。
- `core/src/sora/application/activity_execution.py`
  - `ActivityStepService` 增可选 `health` 与 `dispatch_deadline_s`
    （默认 `STEP_DISPATCH_DEADLINE_S = 300.0`，0/负值显式关闭）。
  - dispatch 区段（项目读取 + 执行器运行）包 `asyncio.timeout`；到点
    走既有 `deadline_exceeded` 出口，预算按 unknown 结算，健康看板记
    一次失败。`asyncio.timeout(None)` 承载关闭路径，代码只有一条路。
  - 上报口径：`provider_failed` 与 `deadline_exceeded`（含内层超时映射）
    记失败；`empty_draft`/`no_material`/预算拒绝等是设计内的暂停或
    另一部件的故障，不上报；一次成功清零连续计数。
- `core/src/sora/app.py`：HealthBoard 构造上移到步骤服务之前，装配传入。
- `tests/test_activity_step_health.py`（新增 4 条）：三连失败 → failing、
  一次成功清零、empty_draft 不上报、停滞执行器被期限终止
  （deadline_exceeded + 预算停留 held + 失败计数）。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_activity_step_health.py`
  → 4 passed。
- activity 全家：test_activity.py / autonomy / budget / deadline / modes /
  outcome / preemption / reclaim_interrupted / step_catchup / checkpoint /
  step_events / step_ipc / step_lifecycle / step_runtime / step_health
  → 161 passed。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 全量与 OCR 复审读数见下（本片代码冻结后启动）。

## 诚实清单（未做项）

- 「方向是否一致」的进度检查（借题的另一半）没有做：它需要任务语义的
  中间产出对比，确定性检查只能先覆盖「停滞」这一半。
- empty_draft 不计入 steps 的口径是选择：它发生在模型一侧，models 部件
  才是它的家；models 部件对文本流失败的上报已由 health-wiring 覆盖。
- 300s 服务层期限是常量，高于内层 60s 与一次多请求执行的上界；不可配置。
