# `get_competence`：规格里的十个字段，这个库只存得下七个

日期：2026-10-17（本目标第 22–30 回合）
本片性质：补上 §12 的第 9 个 API，并把「规格与实现差在哪」写清楚
状态：**已实现、已进 IPC、已实测**；三项字段**明确报告为不可表示**，不是零值

## 1. 做了什么

`SkillGrowthStore.get_competence(skill_id, environment=None)`（§12）
加上 `skill.competence` 命令与 `skill.competence.state` 事件。

`explain_skill_limit` 回答的是「**她能不能声称会做，为什么不能**」；
这个回答的是「**证据到底说了什么**」。两者刻意分开：这个只报数字、
**一句人话都不写**，免得某个界面从数字里自己推出结论、再和门打架。
同理它**不返回 `can_claim`**——那会是第二份门的实现。

## 2. 核心发现：规格 §7 列了 10 个字段，库表只支持 7 个

读**真实 schema**（不是读文档）：

```text
capabilities        (capability_id, name, version, status, risk, created_at, ...)
skill_trials        (trial_id, capability_id, outcome, note, created_at)
competence_profiles (capability_id, confidence, last_calibrated_at)
```

`competence_profiles` **只有三列**。§7 的十个字段里：

| §7 字段 | 来源 | 状态 |
|---|---|---|
| `skill_id` | `capabilities` | ✅ |
| `trial_count` | `COUNT(*)` on `skill_trials` | ✅ 推导 |
| `success_count` | `COUNT WHERE outcome='success'` | ✅ 推导 |
| `failure_count` | `COUNT WHERE outcome='fail'` | ✅ 推导 |
| `partial_success_count` | `COUNT WHERE outcome='partial'` | ✅ 推导 |
| `last_verified_at` | `competence_profiles.last_calibrated_at` | ✅ |
| `status` | `capabilities.status` | ✅ |
| `environment_profile` | **无任何列** | ❌ 报告为不可用 |
| `calibration_error` | **无任何列** | ❌ 报告为不可用 |
| `known_limits` | **无任何列** | ❌ 报告为不可用 |

计数是**从 trial 历史推导**的，不是存的计数器——这样它没法与证据脱节。
实测确认 `success_count`/`failure_count`/`trial_count` 这些名字在**整份源码里
一个都不存在**（`Select-String` 全空），所以这不是「改个名」，是真的没有。

### 为什么不能填 0

`calibration_error: 0.0` 读起来是「**测过，且完全校准**」；
`known_limits: []` 读起来是「**已知没有任何限制**」。
两个都是**编的**——库里没有任何东西能算出它们。
所以三个名字进 `unavailable_fields`，字段本身**不出现**。
这和 `measured` 要区分「没测过」与「测出 0 分」是同一个道理。

## 3. 两处「形状必须一致」

`get_competence` 对**未登记的技能**也作答（和 `explain_skill_limit` 一致），
但要求**键集与已登记时完全相同**——否则调用方要为同一个问题分支。

我第一版就违反了自己写的这条：未登记分支多返回了一个 `detail`。
**是我自己的用例抓到的**：

```text
AssertionError: the unknown-skill answer must have the same keys as the known one;
only in unknown: {'detail'}; only in known: set()
```

而且它同时违反了这条方法「不写人话」的约定。删掉 `detail` 后一致。

## 4. `environment` 参数：回显，但**不参与筛选**

schema 是**单环境**的——没有任何列可以按环境 key 一次把握度。
所以 `environment` 原样回显为 `requested_environment`，
而 `environment_profile` 恒为 `None`。
用例断言：**换一个环境，数字必须一模一样**（因为没有任何列能让它们变），
`environment_profile` 恒为 `None`。

要是哪天数字真的因环境而异了，说明有人开始按一个不存在的字段筛选了。

## Verification

| 项 | 命令 / 场景 | 结果 |
|---|---|---|
| 新用例 | `uv run pytest -q -c pyproject.toml ../tests/test_skill_competence.py` | **6 passed** |
| 相关门 | + `test_skill_explain` / `test_skills` / `test_capability_gating` / `test_protocol_surface` / `test_ipc_dispatch` / `test_architecture_layers` / `test_adr_tables` | **34 passed** |
| lint | `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| 文档声明 | `scripts/doc_claims.py` | `DOC_CLAIMS_OK` |
| 脚本 lint | `scripts/lint_scripts.py` | `LINT_SCRIPTS_OK` |
| 验收烟测 | `scripts/acceptance_smoke.py` | `ACCEPT_SMOKE_OK` |
| 协议再生成 | `generate_protocol.py` | 只加了 `skill.competence` 与 `skill.competence.state` 两条，**无其他改动** |

### 两处可证伪性（都是实测，不是推断）

**① 协议的 TS union 门真的会拦。** 我先只加了 `CommandType` 和 `EventType`，
没跑再生成，门当场红：

```text
AssertionError: regenerate the protocol: TS missing ['skill.competence.state']
```

这正是它该做的事——**我声明了一个 TS 看不见的事件类型**。

**② `SUM` 的 `or 0` 守卫是承重的。** SQL 里 `SUM(...)` 在零行时返回 **NULL**
而不是 0。把三处 `or 0` 去掉再跑：

```text
baseline (guards present) -> GREEN
SUM guards removed       -> RED
restored                 -> GREEN
```

所以「零 trial 时计数为 0」不是碰巧成立。若没这道守卫，
每个下游的 `+=` 都会在第一次 new skill 上抛异常。

## 5. 接进 UI（第 32 回合补的）

**上一版这一条是「未做」，而且是本片最该被抓的漏洞。**
`skill.competence` 当时只有 IPC 和用例消费它——这正是交接文档里记着的
`skill.list` 连续 8 个回合没人调的那个失败模式。

现在接完了：

- `useCompanion.ts`：`SkillCompetence` 类型 + `readSkillCompetence()` + 导出。
- `SkillsPanel.vue`：每行一个「记录」按钮，渲染
  `trial_count / success_count / failure_count / partial_success_count`
  与 `last_verified_at`。
- `App.vue`：三个新 prop 传下去。
- `_skills-panel.e2e.mjs`：mock 加 `skill.competence → skill.competence.state`
  分支 + `COMPETENCES` 夹具 + 12 条断言（19 → **31** 步）。

`unavailable_fields` **在界面上照实说**：渲染成「这个版本还测不了：
environment_profile、calibration_error、known_limits」。
不显示会读成「查过、没问题」，显示成 0 会读成「测过、完全校准」。

### 这里踩了两个坑，都是本项目已经记过的老坑

**坑一：composable 写好了，没人调。**
我先只加 `readSkillCompetence()` 就以为接完了。**没有 Vue 组件调它**，
所以 e2e 的 mock 分支是**死代码**，而「19 步全绿」对这条路径什么都没证明。
是查 `Select-String -Path shell/src/**/*.vue -Pattern readSkillCompetence`
返回空才发现的。**「测试全绿」和「功能被用到」是两件事。**

**坑二：`addInitScript` 的参数是解构的。**
mock 里我加了 `competences` 夹具，但注入函数签名还是
`({ rows, limits }) => ...`——**`competences` 在页面里是 `undefined`**，
于是每个技能都落到兜底对象、`.skills-record` 永远不出现，
e2e 报的是 `waitForSelector: Timeout`。
这个文件的**头部注释自己就写着**「`addInitScript` 收到的是副本」，
我读过了、还是踩了同一个类的坑：**注入的东西改了，注入签名也要改。**

## Verification（第 32 回合补）

| 项 | 结果 |
|---|---|
| `scripts/shell_build.py` | `SHELL_BUILD_OK`（TS 接受新类型） |
| `scripts/e2e_skills.py` | **31 步全过**（19 → 31） |
| `scripts/e2e_ui.py` | `SHELL_UI_E2E_OK`（9 步） |
| 相关 pytest | 19 passed |
| ruff / doc_claims / lint_scripts / acceptance_smoke | 全绿 |

**可证伪性实测**：把 mock 里那段 `skill.competence` 分支删掉再跑 e2e：

```text
baseline (branch present) -> GREEN
branch removed           -> RED
restored                 -> GREEN
```

所以那 12 条新断言**真的在走新路径**，不是碰巧绿。
（这个对照脚本我第一版写错了：断言用的是 `'skill.competence' not in broken`，
而这个字符串在 `skill.competence.state` 里也有，于是断言恒假。
改成断言**分支标记**才真的验到了。）

## 未做（写明）

- **`environment_profile` / `calibration_error` / `known_limits` 仍未建模。**
  本片只保证它们**不被谎报**，没有实现它们。要真正实现需要加列并同步
  `companion-architecture-v2.md` §5（ADR-04），那是一次 schema 变更，不在本片范围。
- **`calibration_error` 到底该怎么算没有定义。** 它需要「预测概率 vs 实际结果」
  的比较，而 ledger 现在只累加一个标量 confidence，没有任何东西记录「当时预测了多少」。
- **没接进对话/回合路径**：`skill.competence` 现在有 IPC + UI 面板消费，
  但对话里她不会主动引用这些数字（只有用户点「记录」才读）。
- §12 仍缺 7 个 API（`execute_skill`、`run_skill_trial`、`create_skill_draft`、
  `validate_skill`、`expand_execution_plan`、`verify_skill_outcome`、
  `validate_information_flow`）；§10 四个漂移触发点仍未接线。
