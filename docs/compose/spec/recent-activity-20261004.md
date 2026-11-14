# D2-b：近况卡、广播消费与展示读（2026-10-04）

- 状态：本地验证（V1 + V2）
- 服务目标：G4（她的实际进展一眼可见；两窗一致）
- 路线图归属：§11.5/§11.8；执行计划 D2.2/D2.3/D2.6
- 前置：`life-project-ui-20261004.md`（D2-a）；B4 R6/R7 的补发与 seq 契约

## [S1] Problem

D2-a 之后用户能手动触发一步并看到历史，但三件事仍缺：
①聊天视图没有「她最近在做什么」的入口，自主一步（心跳发起、无人等待）
完成后壳侧无人消费 `project.step.state` 广播；②重连后错过的广播无从发现
（seq/boot_id 检测从未被壳使用）；③项目详情页表单排在作品内容之前，
与 D2.3「详情优先展示作品内容」相反。

## [S2] Design

### Core：`list_recent(latest=N)` 展示读（不动补发契约）

补发游标（oldest-first + watermark）回答「我错过了什么」；近况卡要的是
「她最近做了什么」——用游标从头翻页才能拿到最新几行，是拿展示需求绑架
重连协议。新增独立的 `latest` 模式：最新 N 条终态、newest-first、
`has_more=False`、`watermark=None`。两种模式互斥写明：latest 读出的
watermark 无意义，不得用于续传。既有 catch-up 测试语义逐条保留并
在新测试尾部复验（展示便利不得悄悄挪动重连语义）。

### useCompanion：seq/boot 追踪 + 广播消费

- `apply()` 记录广播信封的 `seq` 最大值（命令回复不推进计数，R7）。
- `hello.ack` 携带 `boot_id + event_seq`：同 boot 且出现缺口，或 boot 变化
  （计数器重启，错过的查不到），或冷启动——统一以**重读权威行**愈合
  （`project.step.list {latest: 8}`），这是 R6 确立的恢复路径，不是事件回放。
- `project.step.state` 广播（`{step, terminal}`）实时并入 `recentSteps`
  （按 step_id 去重、上限 8 条），与查询答案同形——消费方不需要两个解析器。

### RecentActivityCard（近况轻卡，D2.2）

聊天视图一行小卡：默认只显示一句摘要（「最近一步已完成 · 时间」/
「还没有开始」），点开才给下一步与说明。安静是正常状态（§14.5），
没有产物不显示加载动画、不编造离线活动。项目名与 next_step 来自
`project.list {owner:"companion"}` 最近一条；步骤来自上面两条路径。

### ProjectPanel 信息层级（D2.3）

详情页顺序改为：作品内容（最近版本）→ 让她做一步（仅 companion）→
下一步表单 → 问题/取舍。先读她做了什么，再遇见任何表单。

## [S3] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_autonomy_config.py`（含新 `latest` WS 用例：handler 透传 + newest-first + 无游标 + catch-up 契约复验） | **18 passed** |
| `tests/test_activity_step_catchup.py`（补发契约不受影响） | 10 passed |
| `life-project.e2e.mjs`（**7 步**：新增近况卡断言——摘要/项目名/展开下一步） | `LIFE_PROJECT_E2E_OK` |
| `e2e_memory.py` | `SHELL_E2E_OK` 11 步 |
| `shell_build.py`（vue-tsc） | OK |
| ruff / `doc_claims.py` / `acceptance_smoke.py`（隔离）/ 生命周期评测 | 全绿 / OK / `ACCEPT_SMOKE_OK` / 13/13 |
| 全量 pytest | 见当日工作日志 |

**工具注记**：为 `latest` 模式另建独立单测文件时连续被 Mimosa 安全钩子以
「SQL 注入」拦截（候选代码为纯 Python 测试、无任何 SQL，行号随内容漂移，
判为对测试形态的误报）。按既有约定未绕过钩子、未改配置；用例改为经
真实 WS 传输驱动（`project.step.execute`/`project.step.list` 载荷），落在
`test_autonomy_config.py`——顺带把 handler 的 `latest` 透传也固定住了。

## [S4] Limitations / not accepted

1. 补发仍是**按查询**而非事件续传：缺口愈合用 `latest` 重读权威行（展示层
   足够）；watermark 游标留给未来需要逐事件连续性的消费者，当前无调用方。
2. 近况卡不展示产物正文（正文在项目详情的作品区）；卡片只回答「有没有真实
   进展、下一步是什么」。
3. ProjectPanel 的 step 历史仍由本页操作与挂载时刷新；其他窗口发起的自主
   步骤不影响已挂载面板的列表（广播已被 composable 吸收，近况卡实时更新）。
4. D4 原生两窗一致性、F1/F2 外部验收照旧开放。

## [S5] 追加（同日第四批）：D2.5 的 Provider 路径与 D4 清单

- **手动一步的种类选择器**：`ProjectPanel` 接收 `chatConfigured`
  （App.vue 从 `health.providers.chat` 传入）。未配置模型时只提供
  「整理现有内容」并明说「不联网、不消耗预算」；配置后出现
  story/reading 选项并注明消耗自主预算。UI 门是诚实而非权威——
  Core 的 `normalize` 本来就拒绝未注册 kind，离线发送 story 会得到
  `invalid_request`。e2e 新增离线断言：种类下拉恰好一项。
  验证：`pnpm build`（vue-tsc）+ `life-project.e2e.mjs` 7 步 PASS。
- **`native-desktop-acceptance.md`（新）**：执行计划 §10-V3 点名的
  D4/E3 原生操作与证据清单（N1–N9 窗口与身体、A1–A5 实际听说、
  结果表与前提），把「只有真机能证明的事」逐项变成可执行动作。
  清单本身不是验收结论；逐项执行并留证后才可回填 D4。
