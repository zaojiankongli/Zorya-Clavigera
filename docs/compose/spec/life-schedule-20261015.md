---
feature: life-schedule
status: implemented
updated: 2026-10-15
implementation-baseline: 7d22e07
implementation-state: verified-full-suite
---

# life-schedule：她自己的作息，和偶尔的例外

本片回答用户的原话：

> 「首先 我需要他和正常聊天一样 没回就是没回 不用说什么已经收到了  其次 上班时间是双休 早9晚6
> 但有时候会请假 有时候会加班 周末和节假日照常上班」

两句话各对应半片：前半片（不显示回执）落在 `deferred-reply` / `human-pacing` 两片的停车语义上，
已经改完并在那两份文档里记录了；这份文档记后半片——作息与例外。

## 1. 现状读数（改动前）

- `presence/companion_life.py` 的派生只有四种相位：`working` / `overtime` / `resting` / `off_duty`
  （周末一律 `off_duty`），加上四种**整体替换时钟**的覆盖：`vacation` / `sick_leave` /
  `personal_leave` / `busy`。没有「周末照常上班」「今天加班」这两种例外的表达方式。
- 例外只能由用户设置（`life.override_set`）。她说「手上的事还没收尾」时没有办法记下自己
  排的这一天工作——不是不说，是系统里没有这个事实的位置。
- `human-pacing` 已经给 `busy` 与「在窗口外的时段」装了回复 hold；休假/病假/事假仍然秒回
  （她人在，只是没上班）——这一条经复核是正确的，不改。

## 2. 契约

### 2.1 两种新的例外（`presence/companion_life.py`）

| kind | 摘要 | 标签 | 语义 |
|---|---|---|---|
| `workday` | 今天照常上班 | 照常上班 | **不替换时钟**，只取消「周末 → `off_duty`」这一条分支；9:00–18:00 → `working`，18:00–23:00 → `overtime`，其余照常走夜里的 hold |
| `overtime` | 今天加班，还没收工 | 加班 | 替换时钟：phase = `overtime`，**没有 hold**——她只是晚，不是不在 |

- 两者都在 `OVERRIDE_KINDS` 里，和其它覆盖一样**到期即失效**（到期后读回时钟派生）。
- 夜里的 hold 照旧：周六 03:00 带 `workday` 覆盖时 phase 是 `resting`，摘要仍是
  「今天照常上班」，`hold_until` 指向当天 09:00。
- 摘要必须留在「在场/不在场」词表里（不说身体词），这条纪律没有变。

### 2.2 例外从哪来（两条，且只有两条）

1. **用户记一笔**：设置页「她的日常」卡片新增一排按钮——
   `今天休假 / 病假 / 事假 / 在忙 / 照常上班 / 加班 / 清除`，走既有的
   `life.override_set`（`{kind, days?}`）与 `life.override_clear`。卡片仍是展示优先：
   记事实不是编辑器。
2. **她自己的安排**：新 producer `run_schedule_exception_producer`
   （`application/life_loop.py`，注册为 `ProducerSpec("schedule_exception", requires=("companion_life", "activity"))`）。
   规则：
   - **休息日**（派生相位恰为 `off_duty`）且**没有任何未过期的覆盖**时才判断——
     她已经记过的 `workday` 自己就是「一天只决定一次」的闸门（它到当晚午夜失效）；
   - 依据是她**已承诺过的工作**：`activity.list_projects(limit=5, owner="companion")` 里存在
     `status == "active"` 且 `next_step` 非空的项，即「手上的事还没收尾」；
   - 满足则 `set_override(kind="workday", note="她自己的安排：手上的事还没收尾", until=次日零点)`；
   - 纯本地读 + 一条 UPDATE，不经过任何 Provider；任何读失败都静默跳过（producer 纪律）。
   - 这个 producer **不产生候选**：写入本身就是记录，tick 循环不为它 surface 任何东西。

## 3. 不做的边界（刻意为之）

- **不自动生成「加班」**：晚上 18:00–23:00 的 `overtime` 时钟本来就会派生出「过了下班点还在
  收尾」；把工作时段再往后延是用户记的 `overtime` 覆盖，不是她自己加时。她「偶尔加班」的
  后半句要靠真实的收尾信号（工具/项目完成）才有根据，现在没有这条通路，宁可不做。
- **不生成请假**：设计文档的原文就是「never invents its own illness」；本片继续「请假 = 用户记的
  事实」这一条。`sick_leave` 绝不会由她自己的判断写进去。
- **节假日不建日历**：没有假日表，节日和普通工作日一样看待；「节假日照常上班」目前只能靠用户
  记一笔 `workday`。给节假日建表需要数据源，本片不做。
- **不动用户优先权**：`desktop-companion-revival.md` 表格那行「后台活动中用户开口 → 立即让出
  交互优先级」不受影响——`workday`/`overtime` 只改她「在不在班」，不改她「在不在」。
- **不动 hold 语义**：休假/病假/事假仍然不是 hold（她在，可以回，只是没上班）。

## 4. 验收对照（R-list）

| # | 断言 | 位置 |
|---|---|---|
| R1 | `workday` 覆盖下走时钟：周日 12:00 → `working` + 摘要「今天照常上班」+ `override == "workday"` + 无 hold | `tests/test_life_schedule.py::test_a_rest_day_worked_through_uses_the_clock` |
| R2 | `workday` 覆盖 + 周六 03:00 → `resting` + hold `resting` 到当天 09:00，摘要不变 | 同上 |
| R3 | 没有例外时周末仍是 `off_duty`（白天无 hold；夜里 hold 到 09:00） | `::test_a_weekend_without_the_exception_stays_off` |
| R4 | `overtime` 覆盖下周日 23:30 → phase `overtime`、摘要「今天加班，还没收工」、**无 hold**；到期后读回时钟 | `::test_overtime_keeps_her_around` |
| R5 | 未知 kind 在 store 与 IPC 两处都被拒（`ValueError` / `life_error`），合法 kind 返回 `life.state` | `::test_an_unknown_kind_is_refused`、`::test_the_handler_reports_the_same_refusal` |
| R6 | 休息日 + 她有未收尾的活 → 记一条 `workday`（备注「她自己的安排：手上的事还没收尾」，到次日零点）；读项目时 `owner="companion"`、`limit=5` | `::test_she_takes_a_rest_day_when_the_work_is_not_done` |
| R7 | 同一天第二次调用不再写（她记的那条覆盖就是闸门） | `::test_she_only_decides_once_a_day` |
| R8 | 工作日不判断（连项目都不读） | `::test_a_weekday_is_not_a_rest_day` |
| R9 | 她没有自己的活时什么都不写（无项目 / 无下一步 / 已完成三种形状） | `::test_without_her_own_work_nothing_is_recorded` |
| R10 | 已有覆盖（如用户记的休假）绝不覆盖、连读都不读 | `::test_an_existing_override_is_never_overwritten` |
| R11 | 读失败静默（不写覆盖、不抛） | `::test_activity_failures_stay_quiet` |
| R12 | 卡片上真的能记事实（按钮与命令都在） | `::test_the_life_card_can_record_the_facts` |

既有回归面：`tests/test_reply_hold.py`（hold 词表与两态状态条）、`tests/test_deferred_reply.py`
（停车语义）、`tests/test_life*`、`tests/test_copresence*`、`tests/test_ipc_dispatch.py`、
`tests/test_prompt_stability.py`（摘要是一行提示词，字节稳定不受影响）。

## 5. 风险与未做

- 本会话**没有 shell 工具**：`pytest` / `ruff` / `shell_build` / `e2e_ui` / `perf_all` 都**没有跑**，
  以上全部是静态核对的结论；本地门禁命令见 §6。不把「设计完成」说成「验收通过」。
- `workday` 的摘要「今天照常上班」会进模型提示（`contributors.self_life` 一行），
  已核对仍是在场词表。
- 她自己的例外目前只覆盖「休息日仍要收尾」这一种；工具/项目完成驱动的主动加班没有通路，
  已在 §3 写明。

## 6. 实现记录

| 文件 | 改动 |
|---|---|
| `core/src/sora/presence/companion_life.py` | `workday` / `overtime` 两种 kind 与摘要、标签；`derive_life_state` 里 `workday` 不替换时钟、`overtime` 替换且无 hold；文档串补上「例外是记录下来的事实」一句 |
| `core/src/sora/application/life_loop.py` | 新 producer `run_schedule_exception_producer`（`SCHEDULE_EXCEPTION_KIND = "schedule_exception"`），规则见 §2.2 |
| `core/src/sora/app.py` | 导入 + `_run_schedule_exception` 处理器 + `ProducerSpec("schedule_exception", requires=("companion_life", "activity"))` |
| `shell/src/components/CompanionLifeCard.vue` | `LifeStatus.override_until`；`phaseLabel.workday`；例外按钮排（`今天休假/病假/事假/在忙/照常上班/加班/清除`）走 `life.override_set` / `life.override_clear`；`saving` 防连点 |
| `tests/test_life_schedule.py` | 新建，**13 条**（R1–R12 + `test_a_midnight_start_is_honored`，见 §7） |
| `docs/compose/spec/human-pacing-20261015.md` | 补记两种新例外与 hold 的关系 |
| `docs/compose/spec/deferred-reply-20261015.md` | 补记「用户消息不带任何回执标记」 |

## 7. Verification（2026-10-16 补跑）与一处真缺陷

本片原先停在「code-complete; local gate run pending」（写入时环境没有 shell）。补跑时
抓出**一个真缺陷**，已修并固定：

- **`00:00` 的上班起点被静默换成 09:00。** `derive_life_state` 用
  `_parse_hhmm(row["workday_start"]) or 540`——`_parse_hhmm("00:00")` 返回 `0`，
  而 `0` 是假值，于是「午夜开始」被 `or` 吞成默认 09:00。测试夹具恰恰用
  `set_workday("00:00","23:59")` 固定一个自由窗口（`test_deferred_reply` /
  `test_reply_hold` / 本片都这么用），夜里跑时窗口根本没生效。修法是显式判
  `is not None`（`start_raw if start_raw is not None else 540`），并新增
  `test_a_midnight_start_is_honored` 固定。这是「真值假值」类缺陷：`0` 与「缺失」
  被 `or` 混为一谈。

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 本片用例 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_life_schedule.py` | **13 passed** |
| 全量 | `uv run python -m pytest -c pyproject.toml -q` | **2493 passed / 9 skipped / 3 xfailed / 0 failed**（396.24s） |
| lint | `uv run ruff --version` → `ruff check src ../tests scripts ../scripts` | **0.16.8**（== `uv.lock`）；`All checks passed!` |
| 壳 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（exit 0） |
| 浏览器 e2e | `uv run python scripts/e2e_ui.py` | 9/9 PASS，`SHELL_UI_E2E_OK` |

本片收尾时 `acceptance_smoke.py` 也已补跑：`ACCEPT_SMOKE_OK`（READY / HEALTH / AUTH / BAD_AUTH / STDIO_ISOLATION 全过）。

**未跑（如实记录）**：`perf_all.py` 完整 25 步、其余四条 e2e、
真机/真模型/签名/冻结。
