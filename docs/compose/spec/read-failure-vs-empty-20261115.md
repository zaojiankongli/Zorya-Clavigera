---
feature: read-failure-vs-empty
status: 已完成（第十四轮至第四十轮，含验证）
updated: 2026-11-15
---

# 读失败与空态要分开（2026-11-15）

一批捕获把「读不到」安静地折算成「没有内容」：面板上是空，日志里没有字。
用户看到的是「她没有」「她忘了」「今天没发生」，而事实可能是存储坏了、网关断了、
权限不对。两种结论的可行动程度完全不同，读的人无法分辨。

## 规则

1. **每一处把异常折算成空值的捕获，必须留一条痕。** 留痕的最小形式是指名来源的
   `logger.warning(..., exc_info=True)`；已经有计数（`status()` 读得到）或返回了可见
   错误（`make_error`、`{ok: false, error}`）的路径，算作已经留痕。
2. **行为不变。** 一处坏读数不该掀翻整张快照、整页诊断或整个回合；仍然是空值、
   仍然是降级路径。改变的是可追性，不是结果。
3. **debug 级的失败日志等于没有。** 说明里写着「失败不拖垮调用方」的路径，日志级别
   必须是警告；`debug` 只在默认看不到的地方。

## 扫描器

只读扫描：遍历 `core/src/sora` 的每一个 `except` 块，函数体只包含 `pass`、`continue`
或裸返回（不含 `logger.`、`self.`、`.report_`、自增）的算作候选，排除 `evaluation*`
（那批代码从 `sora.__main__` 不可达）。第一遍约 50 处候选，逐条判断后修掉有意义的
一批；收尾时还剩 26 处，逐个核对后确认都在下面「判断为无害」里能找到理由。

## 已修补（按片分组）

- **会话快照与诊断**：`core.snapshot` 的八段读数、`diag.state` 的六段读数，各自记
  带段落名的警告；`app.py` 里「她还没问出口的问题」「没做完的东西」两处补警告。
- **提示词来源**：`runtime/contributors.py` 八处内层自护 + `runs.py` 里丢弃来源那条
  外层日志（内层吞掉异常时外层接不住）。
- **后台行为**：`life_loop.py` 的生产者已在记；`initiative_speaker.py` 八个候选来源
  补警告；`activity_autonomy.py` 的待办探测、`activity_execution.py` 的终态广播、
  `activity.py` 的项目问答两处。
- **日记与时钟**：`diary.py` 七处素材失败；`clock_recovery.py` 五步修复。
- **好奇心与负荷**：`curiosity_producer.py` 三处、`energy.py` 的预算账本读数。
- **检索降级**：`runs.py` 六处（查询向量、原型批量/单条嵌入、重嵌入、改写向量、
  谓词判定）与 `indexing.py` 的宽度探针；`runs.py` 里证据引文与两条观测出口。
- **台账与所有者写入**：预算结算/标未知/释放、抢占提议、步骤失效，以及情绪、关系、
  梗、兴趣、敏感五路写入；`store/backup.py` 的加密探针失败也留痕。
- **日志级别**：几十处只到 `debug` 的失败提到警告，横跨在场泵、启动补发、目标推送、
  清掉忙碌后的补发、内在空间的三条广播、关怀提议的信号反馈、语音风格、好奇清扫、
  语音合成风格、实时通话的记忆笔记、休息与忙碌提示、缺席衰减、回来时的招呼、关系增长、
  慢回复提示、私密想法记录，以及心跳里五处整项被跳过的失败（需求信号、日记、定时主动、
  谷底归纳、生活快照泵）。
- **解析失败**：相处天数的首条时间戳、传播闭包里的变化载荷、成就与关系的阶段读数。
- **存储与清理**：暂存文件、明文回滚残留、还原临时孤儿、转换结果文件、换库留下的
  临时目标、建隐私库时的 DPAPI 包装。
- **保险库**：元数据读不出来时的模式未知；创建前用 `stat` 再确认一次，读不动的路径
  按故障拒绝创建（`Path.exists()` 会把读不动报成不存在，那会覆盖掉唯一凭据）。
- **网关与适配器**：存储准备、端口绑定（带端口号）、监听器启动、投递收尾的停跑；
  QQ 回执记录的读与写。
- **健康与维护**：健康探针失败的原因、库维护每条语句的跳过、向量检索探针失败。
- **能力与端口**：语法坏掉的面模块（能力会像不存在一样消失）、读不动的技能文件；
  模型网关兜底只记异常类型（正文可能含密钥，绝不进日志）。
- **壳侧：失败不许冒充事实**（这本账的后半）：`CompanionLifeCard` 读 `life.status`
  失败时整块消失；`RecentActivityCard` 读项目或进展失败时说成「她还没开始」；
  `CoPresencePanel` 两处读取失败时是一块空地并给出误导的引导。三处都改成
  `role="alert"` 的说明行，并进了 `FAULT_ONLY` 桶（旅程注入不了读失败）。

## 两张账本

有些「没有读者」和「没有句子」不是故障，而是没人接的决定。两处各有一份账，避免
下一次悄悄长出来：

- `tests/test_shell_error_code_coverage.py`：IPC 处理器能返回的每个错误码在壳里都要有
  中文句子；壳里也不许留没有发送方的句子（模型端口按模板拼出的七个码登记为动态名单）。
- `tests/test_event_consumer_ledger.py`：已声明的事件分两组登记——壳按 `reply_to` 认领
  的应答类型，以及真没人订阅的推送（记忆页按需搜索、生活卡读快照、世界页打开时读取、
  敏感偏好没有页面），每条推送必须写明原因。

## 默认级别

`tests/test_failure_log_levels.py` 把这条规则钉成门禁：扫 `core/src/sora` 里
`logger.debug` 且文案含 fail / skip / unavailable / could not / lost / dropped /
rejected / gave up 的行，凡不在放行名单里的都红。放行名单只收两类——逐条消息的高频
路径（计数与 `last_error` 已进 `status()`）与只影响一次计数或缓存命中的情形，
每条都写明理由；名单里若留着源码中已不存在的行，第二条断言同样会红。

## 收口（第 145 轮重扫）

同一套扫描在收口时给出的数字，作为这片工作的终点：

- **静默捕获候选**：13 处（第一遍约 50 处）。剩下的都在下面「判断为无害」里，
  或已经有计数、可见错误、或由调用方重建。
- **只有 `pass` 的 except**：2 处 `except Exception`（向量加载的回滚、`busy_timeout`
  的恢复），都登记在 `tests/test_no_silent_pass.py` 的放行名单里；另有七处是
  `CancelledError`、连接关闭、50 毫秒轮询等待这类正常路径，同样登记。
- **debug 级失败日志**：10 行（9 条放行规则），全部是逐条消息的高频路径或只影响
  一次计数的事项，登记在 `tests/test_failure_log_levels.py`。

三道门禁把这条纪律固定下来，任何一侧松动都会红：

| 门禁 | 钉住的事 |
| --- | --- |
| `tests/test_failure_log_levels.py` | 失败日志不许只留在 debug；放行名单要写理由且不许有名无实 |
| `tests/test_no_silent_pass.py` | 裸 `except: pass` 必须登记；名单不许替已删除的块长期放行 |
| `tests/test_event_consumer_ledger.py` + `tests/test_shell_error_code_coverage.py` | 事件与错误码的「没人读 / 没人说」各自记账 |

## 判断为无害（不改）

- 配置解析的 `ValueError` 回退：回退值本身就是答案（默认端口、默认阈值）。
- `busy_timeout` 恢复失败：连接即将归还，读不到与否都不影响后续。
- `http.py` 与各 IPC 处理器里的兜底：已经返回 `error_response` / `make_error`，
  调用方看得见。
- `ports/voice.py` 两处：返回 `{ok: false, error}`，界面直接显示。
- `indexing.py` 批量与逐条嵌入的两处：已经有 `failed` 计数进排水结果。
- `sqlcipher_driver.py` 两处：文件里写明「密钥错误与文件损坏在这里无法区分」。
- `store/vector.py`、`store/upgrade.py`、`backup.py` 的转换失败：已记录失败原因或
  返回带错误的对象。
- `capability/broadcast.py` 关闭连接时的 `pass`：关闭失败无所谓。

## 验证

```text
uv run pytest -q tests/test_core_snapshot_read_failures.py tests/test_core_diag_read_failures.py
uv run pytest -q tests/test_initiative_read_failures.py tests/test_presence_read_failures.py
uv run pytest -q tests/test_prompt_contributor_failure.py tests/test_contributor_read_failures.py
uv run pytest -q tests/test_diary_read_failures.py tests/test_clock_recovery_read_failures.py
uv run pytest -q tests/test_activity_read_failures.py tests/test_activity_question_read_failures.py
uv run pytest -q tests/test_retrieval_read_failures.py tests/test_runs_best_effort_read_failures.py
uv run pytest -q tests/test_debug_level_failure_logs.py tests/test_failure_log_levels.py
uv run pytest -q tests/test_event_consumer_ledger.py tests/test_shell_error_code_coverage.py
uv run pytest -q tests/test_memory_commit_failures.py tests/test_persona_read_failures.py
uv run pytest -q tests/test_relationship_days_read_failures.py tests/test_store_sweep_failures.py
uv run pytest -q tests/test_vault_and_conversion_read_failures.py tests/test_vault_metadata_read_failures.py
uv run pytest -q tests/test_health_probe_read_failures.py tests/test_vector_probe_read_failures.py
uv run pytest -q tests/test_gateway_service_read_failures.py tests/test_qq_adapter_read_failures.py
uv run pytest -q tests/test_private_thought_capture_failures.py tests/test_presence_style_and_sweep_failures.py
uv run pytest -q tests/test_continuity_rollback_status.py tests/test_activity_question_read_failures.py
uv run ruff check src/sora
uv run python scripts/doc_claims.py
```

每条新增门禁都配过一次负对照：把对应的警告去掉，测试变红（`caplog` 里找不到那句话）；
改回来即绿。旅程侧的重跑记录：`life-project` 17 步、`inner-space` 64 步、`appearance` 23 步、
管理端 `ADMIN_E2E_GATE_OK`、共处 8 步。
