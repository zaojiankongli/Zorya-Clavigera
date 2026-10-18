# 能力门与工具 schema 漂移：机制齐备、测试齐备、**在生产里不可达**

日期：2026-10-18（本目标第 73 回合）
本片性质：核实我的「未做」清单是否还成立 —— 结果发现它**已经过时**，且真实缺口比我写的更深
状态：结论有可复现的证据；**没有改代码**（原因见 §4）

## 1. 我的清单已经过时

我在前几片反复写：

> §12 仍缺 7 个 API（`execute_skill` 等）；§9 权限模型未开始（需结构化 skill 步骤）。

本片核实发现：**§10 的漂移那一半已经由另一个切片做完并测试了**，我那条笔记暗示它未处理，
是错的。已完成的包括：

| 东西 | 位置 |
|---|---|
| 迁移 0052 `parameters_fingerprint`（工具契约） | `db.py`（**已提交**） |
| 迁移 0053 `skill_body_fingerprint`（技能步骤） | `db.py`（**已提交**） |
| `capability_drift(recorded, current)` | `skills.py:121` |
| `fingerprint_parameters` / `fingerprint_skill_body` | `skills.py:85` / `:102` |
| `revalidate_schema`（漂移则停用，fail-closed） | `skills.py:622` |
| 生产写入路径喂 body 指纹 | `skill_files.py:280-284` |
| 专门的测试 | `test_skill_files.py:462/483/523/1172/1215` |

`test_resaving_different_steps_withdraws_the_old_evidence` 正是 §10
「不能静默用新步骤覆盖旧能力」那条性质。**所以不要重复做这件事。**

## 2. 但两件事在生产里都不可达

本片用脚本从真实源码里取证据（可复现，不是转述）：

```text
=== 1. 有内建 ToolSpec 声明 capability 吗？ ===
  ToolSpec(...) constructions: 5
  with a capability argument : 0

=== 2. spec.capability 在 dataclass 之外被赋值过吗？ ===
  assignment sites: 0

=== 3. 谁在 src 里调用 capability_enabled / revalidate_schema？ ===
  capability_enabled       non-definition mentions: 4
      skills.py:239 / :273 / :628   （全是 docstring 里的引用）
      tools.py:582                   （唯一真实调用）
  revalidate_schema        non-definition mentions: 0     <- 一个调用者都没有
  fingerprint_parameters   non-definition mentions: 3
      skills.py:105 / :295 / :636
```

由此：

- **§3 的工具可见性门**（`_capability_hidden_names` -> `capability_enabled`）
  只在 `spec.capability is not None` 时生效，而**内建 spec 一个都没设** ->
  该循环体在产线永远不执行。测试 `test_capability_gating.py` 是它唯一的实际执行者。
- **§10 的工具 schema 漂移检查**（`revalidate_schema`）**没有任何生产调用者**，
  只有 5 处测试调用。

## 3. 更深的一层：光接上调用点是补不上的

自然的接线位置看起来是 `refresh_visibility()` —— 那里同时拿得到 spec（含
`parameters` 实时 schema）和能力名。**但那不够**，原因是：

`capability_drift` 对 `recorded is None` 和 `recorded == NO_PARAMETERS_FINGERPRINT`
**都返回 False**（这是刻意设计，避免首次检查就大规模吊销，见 `skills.py:121-145`）。
而产线里 `fingerprint_parameters` 只在两个地方被调用，两处拿到的都是"没传"：

- `upsert_skill_capability(parameters=...)` —— 唯一调用者 `skill_files.py:280`
  **没传参数**；
- `revalidate_schema(parameters=...)` —— **无调用者**。

**所以每个能力行的 `parameters_fingerprint` 都是 `NO_PARAMETERS_FINGERPRINT`，
漂移检查即使被调用也恒为「未漂移」。** 只补调用点，会得到一个"看起来修好了、
实则永远不会红"的门 —— 正是本会话反复在修的那个形状。

## 4. 为什么本片没有改代码

补齐它需要三个**产品决定**，发明任何一个都是编：

1. **哪个工具实现哪个能力**（谁在 `ToolSpec` 上写 `capability=`）；
2. **能力的 schema 指纹在哪里记录**（注册时？验证时？发现绑定时？）；
3. name 与 id 的解析方向（`revalidate_schema` 收 id，spec 里是 name ——
   要么加一个 by-name 变体，要么每次多一次查询）。

第 3 条是机械的，第 1、2 条不是。**在没有 1、2 的情况下接线，制造的是
「机制已就位」的假象**，而它恰好会让下一个读的人认为漂移已被覆盖。

这与 AGENTS.md 的完成定义一致：不把「设计完成」说成「应用验收通过」。

## Verification

| 项 | 结果 |
|---|---|
| 证据脚本（AST + 源码扫描） | 上文三段读数 |
| 迁移 0052/0053 是否已提交 | 是（`git show HEAD:...db.py` 可见）；`db.py` 工作区另有他人 44 行无关改动 |
| 指纹写入路径是否已接线 | 是（`skill_files.py:280`，已提交） |
| `capability_enabled` 生产调用者 | 恰好 1 个（`tools.py:582`），且被 `spec.capability is None` 短路 |
| `revalidate_schema` 生产调用者 | **0** |
| 本片是否改了源码 | **没有** |

## 未做（写明）

- **没有改代码**，理由见 §4；这是本片刻意的结论，不是遗漏。
- 没有核对该缺口是否已在 `docs/spec/sora-overall-plan.md` 的路线图里登记。
- 没有评估「若把 5 个内建工具都绑上能力」的产品后果（会把哪些工具从模型视野里
  隐藏掉，取决于那些能力是否 enabled）。
- 我的旧笔记「§12 缺 7 个 API」中，`execute_skill` / `expand_execution_plan` /
  `validate_information_flow` 等**确实仍缺**（需 §9 的展开与权限模型）；
  本片更正的是它们**并非**因为「漂移没人做」而阻塞。
