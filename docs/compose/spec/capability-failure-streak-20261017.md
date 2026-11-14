# §10「连续失败」：把「能力下降」变成「能力被撤销」

日期：2026-10-17（本目标第 7 回合）
本片承接：`capability-skill-lifecycle-20261017.md`

## 1. 这一片修的是什么

补完「用户启用」之后，`claim_can_do` 终于可能为真了。但**为真之后没有出口**：
规格 §10 列出了六种使技能进入 degraded/suspended 的变化，其中一种就是**连续失败**。

实际状态是：失败会让 confidence 按 −0.2 递减，
**但递减不是撤销**——

- confidence 是渐近趋近 0 的，**永远不会自己跨过某条线**；
- `claim_can_do` 要求 `confidence >= 0.6`，所以**两次失败之后**它就自己不为真了；
- 但 `status` 仍然是 `enabled`。于是 `capability_enabled("skill:tea")` **仍为 True**，
  任何挂在该能力上的工具**照旧出现在模型 schema 里**。

也就是说：**她说不出「我会」，但工具照样给模型用。** 这不是 §10 要的
「suspended」，只是分数变低了。而且 confidence 有下限 0.0——
只要历史上有过足量成功，一串失败也压不到 0.6 以下。

## 2. 设计

### 2.1 阈值取 3

`FAILURE_STREAK_LIMIT = 3`，理由写进常量注释：**一次失败是首次尝试最常见的结局**，
按一次就撤销等于惩罚「新」。三次足够在被无限拉长的失败里及早止损。

### 2.2 `partial` 中断连败

`consecutive_failures` 从最新往回数，**遇到第一个非 `fail` 就停**。
`partial` 特意**打断**连败：部分成功是「她有时做得到」的证据，
与「反复彻底失败」是两种处境。忽略它就会在她刚开始有起色时撤销。

### 2.3 排序要稳定

按 `created_at DESC, trial_id DESC`。同一瞬间记录的两条 trial 必须有**可重复**的顺序，
否则两次相同的读取会给出不同的连败数。

### 2.4 成功**不能**自动解封

这是本片第二重要的一条。用户手动启用之后，如果一次成功就把 `status` 悄悄改回
`enabled`，那么：

- 撤销变成「暂时性」的，而调用方看不出来；
- 用户取消的决定被一次偶然成功覆盖。

所以恢复 = **用户重新启用（`set_skill_enabled`）+ 新证据**，不是成功自发逆转。
（注意与上一片的区别：**禁用可逆、退休不可逆**。）

### 2.5 撤销要长在引发它的那次 trial 上

`record_trial` 的返回值带上 `suspended` 与 `consecutive_failures`。
「调用方看不见的撤销」就是技能**无声消失**的成因。

## 3. 我自己在这一片里犯的一个错

第一版只给 `fail` 分支加了 `suspended` / `consecutive_failures` 两个键，
于是 `success` / `partial` 的返回值**形状不同**。探针里 `p['suspended']` 直接
`KeyError: 'suspended'`。

修法是把两个键**提到所有分支之前**，并加一条用例
`test_every_trial_outcome_returns_the_same_reading_shape` 固定「三种 outcome
返回同一组键，且报出的连败数恒等于表里真实值」。

教训：**返回值形状是契约，不是实现细节。** 按分支加键会让调用方必须知道
「哪种 outcome 带哪些键」——而这正是契约不成立的信号。

## 4. 改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/capability/skills.py` | 新增 `FAILURE_STREAK_LIMIT`、`consecutive_failures()`、`suspend_on_failure_streak()`；`record_trial` 在失败后调用并回读 |
| `tests/test_skill_files.py` | +4 条用例（37 → 41） |

**没有改协议、没有加 IPC 命令**：这是账本内部的触发条件，不是新的用户动作。
用户动作（启用/禁用）上一片已经有了。

## 5. 不做

- **不做自动恢复**（见 2.4）。
- **不动 `CLAIM_THRESHOLD` 的语义**：分数门与撤销门是两件事，
  本片只补后者。
- **不做「验证方法失效」「Provider 模型变化」「文件格式变化」「权限撤回」**
  这四种 §10 触发条件：它们各自需要新的输入源（验证计划、模型指纹、
  格式版本、权限快照），当前都没有。只做了**能从已有数据推导**的那种。

## Verification

**新增用例（4 条，`tests/test_skill_files.py` 37 → 41）**：

- `test_consecutive_failures_suspend_an_enabled_capability` —— 阈值以下**不**撤销、
  到阈值**撤销**，且 `capability_enabled` 这个**工具可见性门**同时关闭
  （这才是让工具真从模型 schema 里消失的东西）。
- `test_a_partial_breaks_the_streak_and_a_success_does_not_unsuspend`
  —— 两个半边都断言：partial 把计数归零、计数**从 1 重新开始**（不是从阈值附近续）、
  且事后一次成功**不能**解封，只有用户能重新启用。
- `test_every_trial_outcome_returns_the_same_reading_shape` —— 三种 outcome
  键集合相同，且**报出的连败数恒等于 `consecutive_failures()` 的真实值**。
- `test_failure_streak_is_per_capability` —— 一个技能的失败不会连坐另一个。

**可证伪性（负对照，实跑，两次独立）**：

| 负对照 | 结果 |
|---|---|
| `consecutive_failures` 不跳过非 fail（连败永不中断） | **3 failed**：阈值用例（`assert 3 == 1`）、partial 用例、形状用例（`assert 0 == 1`） |
| 让 `success` 顺手把 status 改回 `enabled` | **1 failed**：`test_a_partial_breaks_the_streak_and_a_success_does_not_unsuspend` |

第二个负对照**只**命中那一条——说明「成功不得解封」这句断言真的在守它，
没有靠别的用例顺带覆盖。还原后 41 passed，锚点四处逐一核回，无 `.bak` 残留。

**端到端（实跑，真库 + 真迁移）**：

```text
enabled + 2 wins -> claim: True
fail #1: streak=1 suspended=False conf=0.60 claim=True
fail #2: streak=2 suspended=False conf=0.40 claim=False
fail #3: streak=3 suspended=True  conf=0.20 claim=False
>>> revoked at limit: True
>>> capability_enabled (gate): False
>>> after a success, still suspended (recovery is the user call): True
>>> user re-enables -> capability_enabled: True
```

注意 `fail #1` 与 `fail #2` 之间：`claim` 在 #2 就变 False（分数门），
而 `suspended` 到 #3 才 True（撤销门）。**两个门确实独立**，这正是本片要的。

**门**：

- `ruff check src ../tests scripts ../scripts` → `All checks passed!`（0.16.8 == `uv.lock`）
- `pytest ../tests/test_skill_files.py` → **41 passed**
- **全量 `uv run pytest -q` → 2774 passed / 9 skipped / 3 xfailed / 0 failed**，
  退出码 0（500.69s）。上一回合为 2770，本片 +4 用例，恰好对上。

## 仍缺的四条 §10 触发条件（写明）

§10 共列六条，本片只做了**能从已有数据推导**的两条
（工具 schema 变化 → `revalidate_schema`；连续失败 → 本片）。
剩下四条各自缺输入源：

| 触发条件 | 缺什么 |
|---|---|
| Provider 模型变化 | 没有记录「这个技能是哪个模型验证的」 |
| 文件格式变化 | 没有记录技能依赖的格式版本 |
| 权限撤回 | 没有权限快照/版本 |
| 验证方法失效 | `validate_skill` / `verify_skill_outcome` 均不存在 |

**不要**用「模型名变化就当全部技能失效」这种粗粒度近似去凑数——
那会在用户换一次模型时撤销所有技能，正是 §10 要避免的「静默用新步骤覆盖旧能力」
的反面：一次无差别的大规模撤销。
