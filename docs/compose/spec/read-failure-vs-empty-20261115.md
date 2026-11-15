---
feature: read-failure-vs-empty
status: 已完成（第十四轮至第十九轮，含验证）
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
一批，剩下的 31 处各自在下面「判断为无害」里说明理由。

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
- **日志级别**：四处只到 `debug` 的失败（在场泵、启动补发、目标推送、清掉忙碌后的
  补发）提到警告。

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
uv run pytest -q tests/test_debug_level_failure_logs.py
uv run ruff check src/sora
uv run python scripts/doc_claims.py
```

每条新增门禁都配过一次负对照：把对应的警告去掉，测试变红（`caplog` 里找不到那句话）；
改回来即绿。旅程侧的重跑记录：`life-project` 17 步、`inner-space` 64 步、`appearance` 23 步、
管理端 `ADMIN_E2E_GATE_OK`、共处 8 步。
