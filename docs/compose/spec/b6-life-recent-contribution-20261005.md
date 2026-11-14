# B6：她谈自己的事——只取自真实产物（2026-10-05）

- 状态：已实现并验证（[S5] 落账于 2026-10-05）
- 服务目标：G1/G3（她的生活被真实地谈论，而不是被宣称为性格）
- 路线图归属：§11.5；执行计划 B6（`2026-09-29-overall-plan-and-slices.md`）
- 前置：A3①（trace 可见）、B4（自主一步）、B5 类别投影（已发生/计划）
- 不做：真模型下的措辞质量（F1）；把声明偏好包装成「学来的经历」；
  身体/通勤/离家类断言（`_BODILY_CLAIM` 与 `reply_claims_lived_experience`
  照旧把关，不放宽）；新的第二套事实表

## [S1] Problem

B4/B5 之后，"她完成了什么"第一次有了可信的记录（succeeded 步 + INV-05 的产物行），
但**模型看不见**：prompt 里没有一条贡献装载她的真实活动，于是她谈起自己时只有
声明式的自我生活（`persona.self_life`，静态）——「她在做事」这件事模型无从引用，
用户问"你最近在忙什么"时她只能空谈或含糊。

## [S2] Design

### 一条 allow-listed 贡献：`life.recent`

- **数据**：`ActivityStore.recent_completions(limit=2)`——companion 署名的产物行
  （`project_artifacts.author='companion'`）join active 项目的标题，按创建时间倒序，
  正文截 80 字做摘要。只读，不建第二套事实表。
- **贡献文本**：逐条 `「{title}」第 {version} 版已留下产物：{snippet}`，前置一句
  框定语义：「她最近真实完成的事（产物记录，可追溯；不是生活细节，不得外推）」。
  无产物行 → 返回 `None`（贡献为空是正确状态，不编造）。
- **注册**：`prompt.py` 增加 spec `life.recent`（order 90，kind `life_recent`，
  section `persona`——复用 A3① 已有的预算与 trace 语义，不新增 section；
  priority **38**：低于记忆事实 70，也低于 `persona.self_life` 的 40——
  压力档先挤掉刚做完的事，再挤掉声明的生活，最后才动用户的事实；
  instruction_class `historical_quote`：它是发生过的记录，不是主观解读）。
- **handler**：runs.py 的 `_prompt_life_recent`，`self._activity` 未注入时返回
  None——与 `persona.self_life` 一样，能力必须在运行时可达而不只在测试里。

### 诚实边界（继承设计复核）

- 产物记录是"她做成了什么"，不是"她是什么样的人"：文本自陈「不得外推」，
  回复侧的既有人称边界检查不放宽。
- 可追溯：每条都带项目标题与版本号，用户追问时能对回产物行。
- 声明偏好（self_life）与真实活动（life.recent）是两条不同的贡献，
  后者不得把前者包装成经历。

## [S3] Verification（计划）

| 检查 | 覆盖 |
| --- | --- |
| `tests/test_life_recent_contribution.py`（新增）：recent_completions 的排序/author 过滤/active 过滤/摘要；handler 无产物 None、有产物带标题与版本；注册固定（priority 38 < 40 < 70、not required、section persona） | 单元 |
| `persona/dialogue_eval.py` 增补 `life_recent_contract_ok()`：贡献存在、optional、低于记忆事实且低于 self_life | 契约 |
| `scripts/eval_persona_dialogue.py` 增补「无产物/有产物」对照：捕获 system，无产物时不含标记、种子产物后含标题与版本；own_life_accuracy 保持 1.0 | 离线评测 |
| `scripts/eval_all.py` / ruff / 全量 pytest | 常规门 |

## [S4] Limitations / not accepted

1. 离线捕获的是 prompt（贡献到达了模型），"回复可引用产物版本"的措辞质量
   归 F1 真模型；本片只固定「模型看见了真实产物」与诚实边界。
2. 摘要 80 字、条数 2 是起步值，未做调参；真模型反馈后归 F1 再调。
3. 挤出顺序（38 < 40 < 70）由注册固定住，但 stress 档的真实挤出轨迹依赖 A3①
   的 trace，本片不新增 trace 断言。

## [S5] Verification（实际执行结果）

接手时这份切片的实现已在，但测试与两处 API 误读没跟上。补完与修正如下。

**接手指正的两处（都是运行期才会炸的，不是风格问题）**

- `ActivityStore.append_contribution()` 返回的是**项目行**（`get_project()`，键为
  `current_version`），未提交的改动在评测脚本里按 `artifact["version"]` 取值——
  一旦跑到那一行就是 `KeyError`，`eval_persona_dialogue.py` 当场是坏的。改为
  `current_version`，并加一条前置断言把「返回的是项目行」写成明面前提，否则下次
  换 API 又会静默误用。
- `tests/test_prompt_registry.py` 的注册表 id 顺序固定没有 `life.recent`（本片红过
  一次）；补进去之后又暴露同一文件把自定义步骤写在 `order=90`，与 B6 的新 spec
  撞 `orders must be unique`——`register()` 也走 `__post_init__` 的唯一性校验。
  生产侧 order 保持 90（它就是要在末尾），测试侧的 `custom.context` 改 100。

**新增 `tests/test_life_recent_contribution.py`（12 passed）**

覆盖数据面（companion 署名过滤、项目转 `done` 后不再计数、最新一版在前、
摘要 ≤80 字、空库返回空）、运行时面（`_prompt_handlers["life.recent"]` 可达：
无产物 → `None`；有产物 → 带项目标题与版本号且带「不得外推」框定语；
未注入 activity store → `None`）、注册固定（`required is False`、`section == persona`、
`instruction_class == historical_quote`、`38 < self_life(40) < memory(70)`），
以及契约检查的两条负对照（把标记折进静态 persona 文本、把 spec 摘掉都要变红）。

**变异反打（每次都改完即还原，还原后复绿）**

| 变异 | 期望 | 实测 |
| --- | --- | --- |
| handler 的 `if not rows: return None` → 返回一句兜底活动文案 | 门变红 | `test_the_handler_says_nothing_when_she_has_no_artifacts` FAILED（AssertionError），还原后 12 passed |
| `recent_completions` 的 `pa.author = 'companion'` → `IN ('companion','user')` | 门变红 | `test_only_companion_authored_artifacts_are_hers` FAILED，还原后 12 passed |

一条如实的边界说明：`eval_persona_dialogue.py` 的 `life_recent.empty` 只覆盖**未注入
activity store** 的那条数据集路径（第一组变异之下它依然 PASS），所以「没有产物就没有话」
的承重栅栏是上面那条单测，不是评测里的这项。评测侧真正证明的是反向的一半：种子产物后
标记、标题、版本号一起到达模型（`life_recent.seeded`）。

**读数**

- `eval_persona_dialogue.py`：`PASS life_recent.empty`、`PASS life_recent.seeded`，
  `own_life_accuracy` 保持 `1.0`，`PERSONA_DIALOGUE_OK`；
- `ruff check src ../tests scripts ../scripts` → `All checks passed!`；
- `scripts/doc_claims.py` → `DOC_CLAIMS_OK`；`scripts/protocol_drift.py` →
  `PROTOCOL_DRIFT_OK`（本片不动协议）；
- `test_prompt_registry + test_life_recent_contribution + test_persona_self_life +
  test_persona_dialogue_eval` → 104 passed；
- 全量 pytest（core/ 下无参）：**1751 passed, 9 skipped, 3 xfailed**，EXIT=0
  （= 上一轮 1739 + 本片 12）；`scripts/eval_all.py` → `EVAL_ALL_OK`，
  13 profiles passed / 0 failed / 4 provider skipped，`cases_passed 790`。

**未做**：壳与 IPC 不需要改（贡献在 Core 侧进 prompt）；真模型下的措辞质量仍归 F1，
本片只固定「模型看见了真实产物」与诚实边界，与 [S4] 一致。
