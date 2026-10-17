# 技能的生命周期：把 §6 第 7 步的另一半补上（用户启用）

日期：2026-10-17（本目标第 6 回合）
本片承接：`capability-user-control-20261017.md`（上一回合补 `skill.disable` / `skill.delete`）

## 1. 这一片修的是什么

上一回合补完「禁用/删除」后我核对账本方法的**生产调用方**，得到一个结构性事实：

```text
claim_can_do              5  -> 全在 capability/skills.py 内部（零外部调用）
record_activity_outcome   0  <- 零调用方
capability_for_skill      0  <- 零调用方
revalidate_schema         1  -> 只有自己的文档字符串
```

实跑一次「学会三个技能」：

```text
skill:tea      status=disabled  confidence=None  can_claim=False
skill:coffee   status=disabled  confidence=None  can_claim=False
skill:notes    status=disabled  confidence=None  can_claim=False
```

**每一个学到的技能都是永久不可 claim 的。**

`upsert_skill_capability` 把技能注册为 `disabled` 是**对的**——
「知道步骤不等于会做」正是 §7 的要求。问题在于**没有任何生产路径能把它打开**。
§14 的生命周期 `draft / trial / verified / enabled` 实际只实现了第一档：
技能永远停在 draft，`claim_can_do` 恒为 False。

规格 §6 第 7 步写得很清楚：

> 满足能力门槛**且用户启用**后进入 enabled。

**两个条件，只实现了一个。** 本片补的是「用户启用」。

## 2. 设计：两个门必须独立，且各自都能否决

这是本片唯一需要小心的决定。

`claim_can_do` 的实现是：

```python
status == "enabled" and confidence is not None and confidence >= 0.6
```

如果「用户启用」这一步顺带把 `can_claim` 也开了，那就等于
**用户点一下鼠标就制造出一个能力声明**——恰好是 §7 禁止的
「不能因模型知道步骤就说自己会」。所以她回到 `enabled` 的状态是：

```text
status = enabled, confidence = None, can_claim = False, needs_practice = True
```

即「她有这个流程，但还没证明自己能做」。**两个门独立，任一未过都不可 claim：**

| 场景 | status | confidence | can_claim | 含义 |
|---|---|---|---|---|
| 刚学会 | disabled | None | False | 没被准许，也没练过 |
| **用户启用，未练** | **enabled** | **None** | **False** | **有流程，没证明** |
| 启用 + 两次成功 | enabled | 0.8 | True | 两个门都过 |
| 练过但禁用 | disabled | 0.8 | False | 用户否决 |
| 启用但练砸了 | enabled | 低 | False | 证据否决 |

返回体**直接把判定和原因一起给出来**（`can_claim` / `needs_practice`），
这样界面不必自己重推规则，也不会出现「按了没反应」的死开关。

## 3. 禁用/启用共用一条代码路径

上一回合的 `skill_disable` 有自己的函数体。本片把两者改成
`skill_set_enabled(ctx, env, *, enabled=...)` 的两个薄包装。

理由：它们是**同一个转变的两个方向**。各写一份实现，迟早会漂成不对称的
（比如一个校验 skill_id、另一个忘了），而测试只会各自覆盖自己那一半。
共用之后，路径栅栏、`skill_id` 校验、返回体形状对两个方向**天然一致**。

## 4. 改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/capability/skills.py` | 新增 `SkillGrowthStore.set_skill_enabled()` |
| `core/src/sora/protocol/messages.py` | 新增 `SKILL_ENABLE` |
| `core/src/sora/ipc/handlers/inner.py` | 重构出 `skill_set_enabled`；新增 `skill_enable`；`HANDLERS` 加一行 |
| `packages/protocol/src/envelope.ts` | 重新生成（`CommandType` 再 +1，`git diff` 确认只改 1 行） |
| `tests/test_skill_files.py` | +3 条用例（34 → 37） |

## 5. 不做

- **不做自动启用。** §6 第 7 步要「用户启用」，不是「系统达标就自动开」。
  自动开会把「用户同意」这一档悄悄抹掉。
- **不把 `can_claim` 简化成 `status == enabled`。** 见 §2。
- **不在禁用时抹掉 competence。** 禁用是「现在别用」，不是「没这回事」；
  抹证据会让重新启用时凭空归零，与上一片「退休要连证据一起删」是**相反**的动作，
  两者的区别在于：禁用可逆、退休不可逆。
- **不做壳侧 UI。** 仍然只保证命令可达。

## Verification

**新增用例（3 条，`tests/test_skill_files.py` 34 → 37）**：

- `test_user_enablement_admits_a_skill_without_faking_competence`
  —— 全表的五个场景；关键断言是**启用后 `can_claim is False` 且
  `needs_practice is True`**，以及练出 0.8 后 `claim_can_do` 转 True、
  再禁用又转 False，且**`competence` 数值不变**（禁用不抹证据）。
- `test_enable_reports_a_no_op_instead_of_a_false_success` —— 未注册的名字
  返回 `applied=False`。
- `test_skill_enable_and_disable_are_symmetric_ipc_commands` —— 同一路径两个方向、
  文件不被删、三个非法 id 全部 `type == "error"`。

**可证伪性（负对照，实跑，两次独立）**：

| 负对照 | 结果 |
|---|---|
| 把 `can_claim` 塌成 `enabled`（两个门合一） | **3 failed**：`test_user_enablement_...`、`test_enable_reports_...`、`test_skill_enable_and_disable_...` |
| 让禁用不生效（`status` 恒为 `"enabled"`） | **3 failed**：上述三条中的核心两条 + `test_skill_disable_keeps_the_file_but_closes_the_claim` |

第二个负对照顺带证明：**上一回合的禁用用例与本回合的启用用例互为交叉检查**——
把禁用弄坏，两组都会红。还原后 37 passed，`ruff` 干净，无 `.bak` 残留。

**端到端（实跑，真 handler + 真 store + 真迁移库）**：

```text
1. learned        status=disabled  conf=None  can_claim=False
2. user enables   status=True  applied=True  conf=None  can_claim=False  needs_practice=True
   >>> enabling alone must NOT grant the claim: True
3. after 2 wins   conf=0.8  claim_can_do=True
4. disable        applied=True  can_claim=False
   >>> withdrawing closes the claim even with high confidence: True
5. unknown id     applied=False (must be False)
6. bad id '../evil' type=error (must be error)
```

**可达性（不是只存在于测试）**：

- 生成后的 `packages/protocol/src/envelope.ts` 含全部四条命令
  （`skill.list` / `skill.enable` / `skill.disable` / `skill.delete`）；
- `CommandType.SKILL_ENABLE` 已进 `HANDLERS` 表；
- `git diff --numstat packages/protocol/src/envelope.ts` = `1 1`
  （只改 `CommandType` 这一行）。

**门**：

- `ruff check src ../tests scripts ../scripts` → `All checks passed!`（0.16.8 == `uv.lock`）
- `pytest ../tests/test_skill_files.py` → **37 passed**
- `test_ipc_dispatch` + `test_protocol_surface` + `test_core_context_contract`
  + `test_capability_gating` → **19 passed**
- `doc_claims.py` → `DOC_CLAIMS_OK`；`acceptance_smoke.py` → `ACCEPT_SMOKE_OK`
- **全量 `uv run pytest -q` → 2770 passed / 9 skipped / 3 xfailed / 0 failed**，
  退出码 0（504.41s）。上一回合为 2766，本片 +3 用例，
  其余 +1 来自同一工作树里其它切片的在制品。

## 仍缺的一环（写明，免得读成「生命周期完成了」）

启用之后**能 claim** 了，但要让 `claim_can_do` 真正转 True 还需要
`record_activity_outcome` 被真实活动调到——它**仍然零生产调用方**。

原因与上一片相同且应当保持：`activity_kind`（reading/story/memory_curation）
与 `skill_id` 是**两个互不相通的正交闭集**，中间没有线。要接上必须由产品决定
「哪一类活动算练习了哪一个技能」。**在那之前不能自己编一个映射**，
否则就是替产品断言一个领域里不存在的关系。
