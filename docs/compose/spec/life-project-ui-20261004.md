# D2-a 壳侧纵向：她的作品与自主推进可被看见、可被控制（2026-10-04）

- 状态：本地验证（V1 + V2）
- 服务目标：G4 / G5（看得见她的实际工作；运行时可暂停、可撤权）
- 路线图归属：`docs/spec/sora-overall-plan.md` §11.5/§11.8；执行计划 D2.1/D2.4/D2.5 的最小纵向
- 切片：`living-companion-execution-plan-20260929.md` §7 D2（「D2 先覆盖手动闭环」）
- 基线：R12 之后的工作区；协议 `autonomy.configure` 已就绪

## [S1] Problem

B4 R1–R12 把自主一步的 Core 链路全部打通了，但用户看不见也摸不着：
授权同意没有界面（只能发协议消息）、她的项目和共同项目混在一个列表里、
手动一步没有按钮、自治开关只能改环境变量。R12 的收尾明确「设置页 UI 属 D2」。

## [S2] Design

### ProjectPanel：同一列表，两种归属（D2.1）

- `project.list` 透传 `owner` 参数（存储层 0031 起就有过滤器，IPC 一直没接）；
  非法 owner 值 fail-closed 为 `invalid_request`，不猜。
- 列表项与详情头部带归属徽章（共同项目 / 她的作品），筛选是**请求级**的
  （发给 Core 的 owner 参数），不是前端把一份混合列表重新过滤。
- 同意开关（`project.companion.consent`）：新增**只读查询**——无 `action`
  字段时返回当前状态、不写账本（读取不是决定）；grant/revoke 走原有事件路径。
  撤回的文案写明：停新写入、作品保留。

### 手动一步（D2.5 的最小闭环）

- 详情页对 companion 项目显示「让她做一步」：`project.step.execute`
  `actor=companion, trigger=manual, kind=memory_curation`（零 Provider 恒可用）。
- **来源诚实**：按钮只在 `next_step.source_evidence_id` 存在时可用——
  companion 完成需要证据是 Core 的既有门（R1），UI 不绕过它，没有来源就
  明说「先写一个带来源的下一步」。真实使用里这个证据来自产生下一步的那次
  交互（她的回合/用户的请求）。
- `execute()` 同步等到终态才回执，回执即快照：成功→刷新项目（版本 +1、
  产物可见）+ 执行历史（`project.step.list` 按权威行查询，不是事件回放）；
  失败/被打断→给出阶段与原因文案，不静默重试。

### AutonomyPanel（设置页新 tab「她的自主推进」，D2.4）

- 只读 `autonomy.status` 渲染：开关状态、心跳是否运行（`heartbeat_running`，
  R12 新增）、首要待解 `blocked_by`、允许时段、三维预算、最近一次决定
  （`last_event`，含账本证据）。
- 写路径只有 `autonomy.configure`：开关、时段（成对提交）、预算（留空=
  本次不决定该项；0 = 今天不再新增）。回执就是紧接着的 status（Core 侧
  同一个载荷构建器），页面不留本地影子副本——R10 的教训在壳侧同样成立。
- 面板文案明确三件事相互独立：同意维护（项目页）≠ 自动推进（本开关）≠
  联网预算（下面的数字）。

### e2e：`shell/e2e/life-project.e2e.mjs`（计划点名的 D2 门禁）

真实 Core + 真实 WS + 真实浏览器，6 步：引导 → 同意（UI）→ 她的项目经
协议 socket 创建（模拟真实使用中由她的回合产生）→「她的作品」筛选可见 →
手动一步（版本 v1 + 产物 + 历史「已完成」）→ 撤权（按钮失效、作品保留）→
设置页自治开关打开且**心跳真的启动**（R12 按需启动的端到端证明）。
脚手架沿用 memory.e2e 的桥接替换；测试侧的协议调用走页面内一次性
WebSocket（auth 首条，token 不落日志）。

## [S3] 本片抓到并修复的真 bug：心跳在生产装配里从未运行过

e2e 的自治开关步骤超时，Core stderr 指向 `int(<coroutine>)`。追下去是
**同一根因的三处**（全部来自未提交的 R 系列装配，测试全绿是因为测试注入
的都是假值或同步替身）：

1. `app.py` 心跳门 `tools_pending=conversations.count_proposed_tools`——
   `count_proposed_tools` 是 `async`，LifeLoop 的 Gate 是同步 `Callable[[], bool]`，
   **协程恒真值 → 每次 tick 都以 pending_tools 让路，生产环境心跳从未真正跑过**。
   B2 起的合并 tick、B3 生产器、B4 自治一步在真实装配里全部是 no-op。
2. `app.py` tick 内 `pending_tools=conversations.count_proposed_tools()`——
   协程进了 `> 0` 比较会崩（生产器先跑所以候选还是会出，自治步永远轮不到）。
3. `ipc/server.py` `_autonomy_status_payload` 的 `int(ctx.conversations.count_proposed_tools())`——
   任何接了真实 ConversationStore 的上下文调用 `autonomy.status` 即 500 断连
   （本片 e2e 的原始触发点；R9–R11 的测试上下文都没有 conversations，全绿）。

修法：

- `LifeLoop` 的 Gate 契约升级为 `bool | Awaitable[bool]`，`_resolve_gate`
  统一解析——真实装配的门本来就是异步 DB 读，这是把契约改诚实，不是绕过。
- tick 内显式 `await`；status 载荷显式 `await`。
- 回归固定：`test_life_loop` 新增异步门用例 + 源码形状固定（两处错误形状回潮即红）；
  `test_autonomy_config` 新增**真实 ConversationStore** 下的 status 用例
  （修复前必崩，即反证）。

**教训**：所有 B2–B4 的「全量绿」都建立在门信号是同步假值之上；装配层
（app.py）的接缝没有任何测试真正走过。走真实传输的 e2e（本片新增）第一次
让这条链在真实装配下通电。

## [S4] Files

- Core：`ipc/server.py`（owner 透传、consent 只读分支、status await）、
  `application/life_loop.py`（Gate 契约）、`app.py`（两处 await）。
- 壳：`components/AutonomyPanel.vue`（新）、`components/ProjectPanel.vue`
  （归属筛选/徽章、同意开关、手动一步、执行历史）、`App.vue`（新 tab）。
- 测试：`tests/test_companion_project.py`（owner 过滤真实化 + 只读 consent）、
  `tests/test_life_loop.py`（异步门 + 源码固定）、`tests/test_autonomy_config.py`
  （真实 store 的 status）。
- e2e：`shell/e2e/life-project.e2e.mjs`（新，6 步）。

## [S5] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_companion_project.py` | 6 passed（含加强后的 owner 过滤/只读 consent） |
| `tests/test_autonomy_config.py` + `test_life_loop.py` | 27 passed（异步门 1 + 真实 store status 1 新增；协程崩修复前红） |
| `life-project.e2e.mjs` | **6 步 PASS**（`LIFE_PROJECT_E2E_OK`，含心跳启动断言） |
| `e2e_memory.py` | `SHELL_E2E_OK` 11 步（壳改动回归） |
| `shell_build.py` / `pnpm build`（vue-tsc） | OK |
| ruff（src/tests/scripts） | 全绿 |
| `acceptance_smoke.py`（隔离数据根） | `ACCEPT_SMOKE_OK` |
| `eval_shared_project_lifecycle.py` | `SHARED_PROJECT_LIFECYCLE_OK 13/13` |
| `doc_claims.py` | `DOC_CLAIMS_OK` |
| 全量 pytest | 见当日工作日志 |

## [S6] Limitations / not accepted

1. **近况卡片（D2.2）与作品详情优先级（D2.3）未做**：本片只做了归属筛选、
   徽章与执行历史；「近况」轻卡片与诊断折叠属下一片。
2. **`project.step.state` 广播未被壳消费**：手动一步靠同步回执；后台/自主
   步骤的实时推送呈现（含断线补发 `project.step.list` 的 watermark 续传）
   留给 D2-b。
3. 手动一步目前只有 `memory_curation` 一种（零 Provider 恒可用）；story/reading
   按钮待 Provider 配置面接入。
4. `project.companion.consent` 的 `source_evidence_id` UI 未携带（账本允许
   为空）；要接聊天证据需先有「从对话选择证据」的交互设计。
5. F1/F2（真模型、干净机、原生双窗、签名）照旧开放；原生两窗一致性归 D4。
