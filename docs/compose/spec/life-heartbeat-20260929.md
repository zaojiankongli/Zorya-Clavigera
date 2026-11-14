# 生命节拍：单任务心跳（2026-09-29）

对应 Claude 执行排序计划的 **B2**（缺口 G1 的调度前置）。依赖 A1（来源传播）与
B1（Clock 端口）已就位；B3（主动候选生产者）与 B4（自主一步）在其上接入。

## [S1] Problem

Core 内没有任何后台任务：`run_forever` 起完 uvicorn 就只剩被动响应。「她有自己的
事在做」这条产品目标（P2）需要一个节拍器；但节拍器是常驻代码，装错地方会把
用户回合、Vault 密封、待批准工具都变成自主行为的触发器。本片先把节拍本身
做对，tick 里做什么留给 B3/B4。

## [S2] Design

- **单个 asyncio 任务**：`application/life_loop.py` 的 `LifeLoop`——`start()` 建任务、
  `stop()` 取消并等待、`tick_once()` 为无睡眠的可测单步。不引入调度依赖。
- **默认关闭**：`sora.config.autonomy_enabled()` 读 `SORA_AUTONOMY_ENABLED`
  （严格真值拼法，默认 False）；`app.py` 只在该开关为真时构造 LifeLoop，
  否则连任务都不存在。
- **一次合并 tick**：长时钟空档（睡眠/唤醒/机器暂停）产生**一次**回调，
  结果携带 `merged_intervals`（合并掉的间隔边界数，8 小时 @60s = 479）——
  B3/B4 据此做一次合并 reconcile，绝不逐间隔补偿，也绝不补编「我一直忙到现在」。
- **门禁先行**（defer, not lose）：busy（`RunController.has_active_run`，新增）→
  pending tools（`ConversationStore.count_proposed_tools`，新增：proposed 状态计数）→
  vault（`vault_service.status().state ∈ {unlocked, missing}`）任一关闭即跳过，
  reason 是封闭集合 `ran|busy|pending_tools|vault`；被跳过的窗口在恢复后折叠进
  下一次成功 tick 的合并数（若此前从未执行过则为 0——没有「错过」可言）。
- **关停顺序（A5）**：`finally` 里先 `await life_loop.stop()`，再关 gateway、
  embedding、engine——心跳先于它能观察到的任何东西消失。
- tick 异常只记日志不杀任务（下一间隔重试）；`FakeClock.advance` 拒绝非正步长。

## [S3] Scope / Out of Scope

In: LifeLoop、配置开关、三路门禁信号、装配与关停顺序、FakeClock 验收。
Out: tick 内容（B3 候选生产者 / B4 自主一步）、`soak_run --days`（E2，B1 已就位）、
桌面推送式出现（B5）、vault sealed 之外的恢复语义。

## [S4] Files

- 新增：`core/src/sora/application/life_loop.py`、`tests/test_life_loop.py`；
- `core/src/sora/config.py`（`autonomy_enabled`）、`runtime/runs.py`
  （`has_active_run`）、`application/conversation.py`（`count_proposed_tools`）、
  `app.py`（构造/启动/关停顺序）。

## [S5] Evaluation dataset and gates

无新数据集。SP-08/09（抢占与多日时间线）语义不变；`eval_shared_project_lifecycle`
与 C1 组件档照常全绿。真心跳路径待 B3 接入生产者后才有可断言的内容产物。

## [S6] Performance evidence

心跳每 60s 一次，空转开销为三个门禁闭包调用（内存布尔/一条带状态过滤的
`tool_operations` COUNT）。未触碰热路径与索引；`explain_hotpaths.py`
`HOTPATH_PLAN_OK`（A1 片已验，本片无新增 SQL 路径进热路径清单）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_life_loop.py` | **9 passed**：开关默认关/严格拼法；tick 在注入时刻执行；8 小时跳变 = 1 次回调 + merged 479；三门各自零执行且恢复后折叠（含「从未执行则 merged=0」的诚实语义）；reason 固定求值序；start/stop 即时取消且 stop 后无 tick；app.py 关停顺序结构固定（stop < gateway.close < dispose_engine） |
| `uv run python scripts/soak_run.py --messages 12 --interval 0.1 --restart-after 6` | `SOAK_OK`（重启恢复演练，真实 Core 进程 + WS） |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `eval_all.py --only c3-shared-project-lifecycle` | `EVAL_ALL_OK` |
| 全量 `uv run pytest -q` | **1506 passed / 9 skipped / 3 xfailed / 0 failed**（+9 条心跳验收） |

测试首版自身两处红：`"on "` 被我写进 falsy 清单而实现按 strip 后判真（决定保留
strip 宽容、修测试）；8 小时跳变用例把「两次 wake 两次回调」误断成一次（修正为
断言每次 wake 恰一次回调 + merged 计数）。门禁语义的「从未执行则 merged=0」
由 gated 用例第一段固定。

## [S8] Limitations / not accepted

- **不宣称「她在做事」**：B2 只提供节拍；tick 回调当前为空（B3 接生产者、
  B4 接自主一步）。
- `SORA_AUTONOMY_ENABLED` 未做 IPC/设置页暴露（等 B4 的产品口径一起做）；
  开关是启动级决定，运行中改环境变量不生效（有意为之）。
- 关停顺序为结构固定（源码顺序断言），非真实进程注入故障演练；A5 的
  SQLAlchemy CancelledError 清理仍开放（Claude 计划 G10，属 A5 剩余）。
- 干净机/签名/真模型照旧未验收，本片不改这些边界。
