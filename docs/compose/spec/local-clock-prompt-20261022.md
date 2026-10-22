---
feature: local-clock-prompt
status: 已实现并复测（P-103，人格那一列）
updated: 2026-10-22
---

# P-103：她得知道现在几点

## 1. 缺的是什么

标尺把「**时间上下文**」写成**每一轮**都要有的一段 ✓
（docs/persona/system-prompt.md「组装顺序」第 5 段：「时钟 + 距上次见面」 ✓），
模板第一句就是「**现在是：{{local_time}}，{{weekday}}**」 ✓。

引擎里**两样都没有** ✗（审计 G-10 ✓）：`local_time` / `weekday` 在运行时提示词里
**一次都没出现** ✓；唯一和「多久」有关的贡献者是 `temporal.absence` ✓，
而它**要 ≥1 天**才说话 ✓。于是**她分不清 23:40 和 09:00** ✗——
而**主动消息语料反而知道钟点** ✓（`boot.morning` / `boot.afternoon` / `boot.night` 的
`time_of_day` ✓、`work.late` 的 `late` ✓）。

**一个从来不知道现在几点的人，不住在你同一天里** ✓；「深夜别跟你说早上好」这种分寸 ✓
也**没有依据** ✗。

## 2. 这一片做了什么

- **词表** ✓（`core/src/sora/presence/clock_vocab.py` ✓，和 needs / energy / mood 同一处分法 ✓）：
  **星期几** ✓（`WEEKDAY_LABELS` ✓）与**一行时间** ✓——
  「**现在是：23:40，周四。时间会影响语气（清晨/深夜/周末说话可以不一样），但不要把时间念出来。**」 ✓
  **不声称身体/诊状态** ✓（「困」「睡」「累」这些是人格围栏的词 ✓，一个都没用 ✓）。
- **贡献者** ✓（`runtime/contributors.py::time_context` ✓）：读**注入的钟** ✓
  （`clock.now().astimezone()` ✓——**机器本地时区** ✓，不是 UTC ✓）；
  **没有钟就安静** ✓（不编一个时间 ✓）。
- **注册** ✓（`runtime/prompt.py` ✓）：`time.context` ✓、**order 13** ✓、
  **priority 43** ✓——**在用户事实（70）之下** ✓，但**高于她的情绪线（44）与风格注脚（45）** ✓：
  它是**关于这台机器的事实** ✓，不是主观读数 ✓；仍然**可选可丢** ✓（每一行都在抢同一个窗口 ✓）。
- **接线** ✓（`runtime/runs.py` ✓）：`"time.context": lambda text: _c.time_context(self._clock, text)` ✓。

## 3. 门禁

- `tests/test_time_context.py` **5 项** ✓：**当地钟点 + 星期几** ✓（含**午夜 00:05 / 周日** ✓）、
  **是一条事实且没有身体声明** ✓（**写着不要念时间戳** ✓、围栏词一个都不许有 ✓）、
  **注册在事实之下且可选可丢** ✓、**注入的钟** ✓（**没有钟就安静** ✓）、
  **真回合的 system prompt 里真的有那一行** ✓。（**时区**用「naive → 本机墙钟 → UTC」的
  测试写法 ✓，和仓库其它本地时刻测试一致 ✓。）
- **离线评测照旧** ✓：**15 项 PASS** ✓、0 失败请求 ✓、四项准确率 1.0 ✓、需人工复核 2 ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3498 passed, 9 skipped, 2 warnings in 722.09s (0:12:02)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3507** ✓（含 9 skipped ✓）；
  **+5 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3493 passed** ✓（P-102 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只有钟点与星期几** ✓：**没有**节假日 / 农历 / 天气 / 日出日落 ✗——**没有数据源** ✓，
  **不编** ✓；「**距离上次说话**」仍然由 `temporal.absence` 管 ✓（**≥1 天才说** ✓）。
- **时区是机器的** ✓：换时区后一切按**本机墙钟** ✓（P-87 的作息重锚定是**另一条链** ✓，
  这一行不参与它 ✓）。
- **知道时间 ≠ 会用它** ✓：提示词写着「时间会影响语气」 ✓，**模型不一定听** ✓——
  **「她的口气合不合这个点」仍然归人看** ✓。
- **每一轮都在** ✓（约 **40 token** ✓）：**紧窗口可以丢** ✓（priority 43 < 事实 70 ✓）；
  **它排在情绪线之前被丢** ✓——**事实可以先于主观读数留下** ✓。
- **provider A/B 本轮没重跑** ✓：这一行**两臂都有** ✓、**不参与任何确定性检查** ✓，
  **没有理由为它花 20 个请求** ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/system-prompt.md（**组装顺序第 5 段** ✓、**模板那一句** ✓）、
  docs/persona/character.md（**作息** ✓：清晨最清醒、晚上十点半以后犯困 ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-10** ✓
- 存根：core/src/sora/presence/clock_vocab.py（新 ✓）、
  core/src/sora/runtime/contributors.py（**time_context** ✓）、
  core/src/sora/runtime/prompt.py（**time.context** ✓）、
  core/src/sora/runtime/runs.py（**绑定** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-103
