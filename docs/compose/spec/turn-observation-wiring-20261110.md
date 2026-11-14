# 回合观察总线的 model_request 与 tool_result 接线 — 2026-11-10

b3-turn-observation-20261031.md 的诚实清单写着：turn_begin / model_request /
tool_result 三个 moment 已在闭集里声明，但 turn_end 之外的生产发布点是空的——
`TurnObservationBus.subscribers` 在生产里只有诊断窗，`model_request` 与
`tool_result` 形态已定、接线待做。本片把两个 moment 的生产发布点接上。

## 改动

- `core/src/sora/runtime/runs.py`
  - `_consume`（模型轮次消费闭包）：`stream` 调用之前发布
    `model_request`，subject 是模型 profile（`getattr` 缺省空串），
    counters 是 `tools_offered`（本轮提供的工具定义条数；`_tool_context`
    可能返回 None，用 `len(tool_defs or ())`）。
  - `_commit_tool_results`：`_committer.commit` 成功之后发布
    `tool_result`，subject 是本轮提交的工具名（逗号连接），counters 是
    `tool_result_count`。commit 抛异常时不发布——观察面报告的是已记账
    的事实，失败轮由 turn_end 的 outcome 表达，两个面不说矛盾的话。
- `tests/test_turn_observation.py` 增 3 条源码 pin：turn_end 既有 pin
  保持；model_request 的发布点在 _consume 内、stream 调用之前；
  tool_result 的发布点在 commit 之后、except 之前，counters 只带条数。

## Verification（真实跑过的命令与读数）

- `test_turn_observation / test_turn_diagnostics /
  test_runtime_context_trace / test_runtime_timing` 合跑 → **40 passed**
  （新增 3 条 pin；turn_end 既有 pin 保持绿）。
- 探针 `output/qoder_chat/probe_turn_publish.py`：真实 RunController +
  捕获模型跑一轮，assistant 消息 complete（接线后回合无回归）。
- 开发期缺陷留档：首版 counters 写 `len(tool_defs)`，而 `_tool_context`
  可返回 None（零工具配置），离线探针回合以
  `object of type 'NoneType' has no len()` 收 error——runs 表 error 列
  直接点名，改 `len(tool_defs or ())` 后恢复。
- uv run ruff check src ../tests → All checks passed。

## 诚实清单（未做项）

- 探针只验证回合完成与诊断窗计数形状；三个 moment 的端到端读数
  （诊断窗里 model_request 计数随轮次增长）由既有的
  test_the_default_bus_accumulates_at_most_one_diagnostics_window 与
  诊断窗旅程覆盖。
- 探针脚本入口调 `pin_scratch_root_or_force()` 把临时根固定到仓库外
  （`tests/test_temp_root.py` 的谓词门扫 core/scripts 与 scripts 两个根，
  output/ 下的探针靠自觉；本片按 probe_split_diff 的先例补齐栅栏）。
  栅栏补齐后的全量重跑 → **4552 passed / 10 skipped / 0 failed**
  （2177.59s，`output/suite-20261110-observation-final.log`）。
- tool_result 的 subject 是工具名列表，不含参数与结果字节（content-free
  纪律；参数哈希在 tool_operations 台账，那是它自己的读面）。
