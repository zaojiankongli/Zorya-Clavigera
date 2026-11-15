# R3：两档说话节奏（2026-11-12）

- 状态：**实现完成，验证见 §4 与 §5**。R3 分两片：节奏层（§2–§4）与高频循环（§5–§6）。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R3）、
  `docs/spec/value-policy-v1.md` §1 与 §10、
  `core/src/sora/persona/initiatives.py` 的阶段上限表。

## 1. 为什么先做节奏层

原计划把「60 秒 tick」直接换成「100–200 ms 信号循环」。真正先要定下来的是**循环
按什么节奏放行**：没有两档节奏的声明，换循环只会把同一个上限跑得更勤。本片先把
节奏做成数据，并把 1 个开关接上，下一片再把循环接上。

## 2. 改动

| 层 | 改动 |
|---|---|
| L3 应用 | 新模块 `sora/application/cadence.py`：`CadencePolicy`、`COMPANION`、`STAGE`、`policy_from_env()` |
| L3 应用 | `InitiativeSpeaker` 收一个 `cadence`；四处 `daily_cap_for_stage(...)` 改成 `self._cadence.cap_for_stage(...)`，冷却基准改用 `self._cadence.cooldown_min`（抖动规则不变） |
| L6 装配 | `app.py` 用 `policy_from_env()` 构造 speaker |

## 3. 两档的定义

| 字段 | companion（默认） | stage |
|---|---:|---:|
| `daily_cap` | 5 | 60 |
| `cooldown_min` | 45 | 5 |
| `poll_interval_s` | 1.0 | 0.2 |
| `min_gap_s` | 90 | 8 |
| `respects_stage_table` | 是 | 否 |
| `per_hour_cap` | 无 | 10 |

小时窗是后来加的（见 `output-filter-and-stage-pacing-20261112.md` §3）：只有当天上限
时，前两小时可以说掉大半份额，后面十小时只剩沉默。两条路径（启动与高频循环）
的冷却基准都取自当前档的 `cooldown_min`。

**为什么 stage 不叠乘关系阶段表。** 那张表量的是「对同一个人多久打扰一次」：陌生
一天一次、默契一天五次。直播面对的是观众，不是同一个人，把这张表乘上去只会让
stage 的上限退回 5，两档就没有区别。这是一个明确的产品判断，写在
`respects_stage_table` 上，不藏在分支里。

**stage 仍然有界。** 六十条一天、每小时十条、五分钟冷却、八秒最小间隔；重复拦截、送出前复核、
勿扰与用户在场退让一条不减。把 stage 做成无限制会把陪伴侧的预算承诺带坏。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_cadence_policy.py` →
  **10 passed**（2026-11-15 复核；六个测试函数，其中「非法构造」按五种情形参数化）。
  覆盖：companion 在各关系阶段等于阶段表；stage 在同样四个阶段都等于
  自己的上限；stage 的四个数值都大于零且冷却与最小间隔都小于 companion；空值、
  `stagee`、`live` 与全空格都退回 companion；注册表名字唯一；五种非法构造当场
  抛 `ValueError`。
- 与既有主动性测试合跑
  `test_initiative_speaker / stage_cap / cooldown_jitter / mode / rejudge` →
  **68 passed**，说明换成策略对象之后阶段上限与抖动读数没有变。
- `uv run ruff check src/sora/application/cadence.py src/sora/application/initiative_speaker.py src/sora/app.py`
  → `All checks passed!`

## 5. 高频循环（R3b）

``sora/application/pulse.py` 的 `PresencePulse` 每 `poll_interval_s` 醒一次，
只回答一个问题：现在能不能去问她要不要开口。

| 判定 | 依据 | 为什么在这里 |
|---|---|---|
| `run_in_flight` | `runs.has_active_run()`，纯内存 | 一回合在跑时不去打扰 |
| `too_soon` | 距上次她真的开口不足 `min_gap_s` | 挡住「刚说完又开口」 |
| `spoke` | `on_ready()` 返回了一条 | 记账并重置间隔 |
| `quiet` | `on_ready()` 返回 None | 不启动间隔，下一个 tick 继续看 |

关键取舍：**昂贵的问题留在 `on_ready` 里**。它要读最近一条用户消息、跑候选与抑制
链；200 ms 轮询如果每次都做这些，就是每秒五次数据库读。循环只碰内存事实。

原来的 90 秒快照泵保留：它负责刷新 speaker 读到的状态。两者分工是「谁去问」与
「问什么」。

`autonomy.status` 增加 `pulse` 一节（档位名与四个计数器）：一个在跑但从未开口的
循环，与一个根本没在跑的循环，从 `heartbeat_running` 一个布尔量上看不出区别。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_presence_pulse.py
../tests/test_core_context_contract.py ../tests/test_cadence_policy.py` →
**18 passed**；再加上 `test_autonomy_config / test_autonomy_diagnostic /
test_assemble_runtime_ctx_completeness / test_initiative_mode` →
**68 passed**。CoreContext 契约门要求新属性既被声明又被读取，所以
`presence_pulse` 一边进 LATE_BOUND 名单，一边在 `autonomy.status` 里读出来。

### 5.1 复核（2026-11-15）

`test_presence_pulse / test_core_context_contract / test_cadence_policy` 复跑 **18 passed**，
与 §5 的读数一致；`test_cadence_policy.py` 单独复跑为 **10 passed**（§4 已按此更正）。
`PresencePulse` 的四个判定（`run_in_flight` / `too_soon` / `spoke` / `quiet`）与
`autonomy.status` 的 `pulse` 一节（档位名 + 四个计数器）都在代码里。§6 原先「高频循环没做」
那一条已按事实更正。

### 代码审查

`cadence.py` 走完一轮 `ocr scan`（session `1baf1cbf`）：**0 条评论**。

`pulse.py` 走完一轮（session `36700f14`）：**1 条**，核验为真并修复。
`PulseState.last_fired_at` 原本标成 `Any | None`，但它只被赋成 `clock.now()`
并在 `tick_once` 里参与减法；误赋一个 ISO 字符串或 epoch 数字会在运行时抛一个
难读的 `TypeError`。收紧为 `datetime | None`。`runs` 与 `on_ready` 保持 `Any`
是鸭子类型端口，不改。

## 6. 诚实清单

- **切换开关只有进程环境变量**：`SORA_CADENCE=stage`。它不在设置页，也不进
  `provider_env` 白名单（那份白名单是 Provider 凭据，不是行为开关）。要让用户在
  界面里切，需要一次设置面板的切片。
- **高频循环（R3b）已交付**：`poll_interval_s` 与 `min_gap_s` 由 §5 的 `PresencePulse` 消费；
  尚未覆盖的部分是「真实 Core 里的长时段读数」，写在下面两条里。
- **没有真模型读数**：stage 的六十条上限没有在真实长时段里跑过，纯粹是声明值。
- **R3b 的循环只有单元测试**：`tests/test_presence_pulse.py` 用假时钟与假 runs 验证
  四条判定；它没有在真实 Core 里跑过一整段会话，也没有量过 200 ms 轮询的实际开销。
- **`min_gap_s` 与 speaker 自己的冷却叠加**：companion 档的 90 秒间隔比 45 分钟冷却
  短，实际不起作用；stage 档的 8 秒间隔与 5 分钟冷却叠加，也不会互相抵消。这个组合
  没有真实读数。
