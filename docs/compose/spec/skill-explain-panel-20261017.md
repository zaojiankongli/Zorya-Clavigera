# 「为什么」按钮：让 `skill.explain` 走到人能看见的地方

日期：2026-10-17（本目标第 13 回合）
本片性质：上一片的**消费端**——把 §12 的解释接进壳，并让它进正式门禁

## 1. 为什么这是下一片

第 12 回合做完了 `explain_skill_limit`，并在自己的文档里写下：

> **壳还没有消费 `skill.explain`。** 面板只显示「还没试过 / 还在练习」这类标签，
> 没有「为什么」。

Core 侧能力齐了、门禁绿了——**但用户仍然问不出「为什么」**。
AGENTS.md 的完成定义写得很清楚：

> **新能力必须进 IPC/运行时，不能只存在于测试**

上一片满足了「进 IPC」，这一片要满足的是**「进产品」**：一条从按钮到
`skill.limit` 再到屏幕的完整路径。这和第 8→9 回合的形状一样：
Core 命令存在了 8 个回合，`shell/` 一次都没发过。

## 2. 界面：只问「不能」的行

`can_claim` 为真的行**不显示**「为什么」——「为什么她**能**做这件事」不是问题。
测试把这条固定住了（`only un-claimable rows offer 为什么` = 2 个按钮，
`a claimable row offers no 为什么`）。

点开之后，面板渲染的是 **Core 的 `detail` 原文**：

```vue
<p v-if="limits[skillId(c)]" class="skills-why"
   :data-reason="limits[skillId(c)]!.reason">
  {{ limits[skillId(c)]!.detail }}
</p>
```

**这一条是刻意的**：如果面板自己从 `can_claim` 推一句话，就等于**两处各算一遍同一个
判决**，它们有自由互相矛盾——那比不显示更坏。理由写在组件的注释里，
并由 `test_the_shell_prints_cores_sentence_instead_of_inventing_one` 守住。

## 3. 解释按需取，不进列表缓存

`explainSkill` 单独发一条 `skill.explain`，结果按 skill id 存进 `skillLimits`：

```ts
const reply = await send("skill.explain", { skill_id: skillId }, ["skill.limit"]);
skillLimits.value = { ...skillLimits.value, [skillId]: reply.payload as unknown as SkillLimit };
```

**不并进 `skills` 列表**：解释是从账本**当场**合成的（试炼、连败、
状态都在动），刷新时缓存一份过期解释，放在一个实时判决旁边是最糟的组合。
按 id 存也让两行同时展开时不会互相覆盖。

## 4. 它必须进正式门禁，否则会烂掉

`shell/e2e/_skills-panel.e2e.mjs` 是第 9 回合写的，**一直没有东西在跑它**——
和 `ui.e2e.mjs` 当年一模一样。`scripts/e2e_ui.py` 的 docstring 早就写过这件事：

> It existed as ``shell/e2e/ui.e2e.mjs`` for weeks as a script nothing ran

所以这一片**把教训应用一次，而不是重复一次**：新增
`scripts/e2e_skills.py` 包装脚本并注册进 `perf_all.py` 的 `shell` 组件
（26 → 27 个成员，`shell` 组 9 → 10）。

包装脚本抄了 `e2e_ui.py` 的两条判据：

- **只有 marker 不算证据**：打了 `SKILLS_PANEL_E2E_OK` 却一条 `PASS` 都没有
  → 拒绝计入（`refusing to count that`）；
- 超时走 `run_bounded`（杀整棵进程树）。

## 5. 中途被两个门禁各拦了一次

**第一次：e2e 自己红了。** 加了断言后 `14/15`，死在：

```text
FAIL  harness ran to completion — page.waitForSelector: Timeout 5000ms exceeded
      - waiting for locator('.skills-why') to be visible
```

根因不是产品，是我：`addInitScript(({ rows, limits }) => ...)` 我只把 `{ rows: ROWS }`
传了进去，**`LIMITS` 根本没进页面**，于是 stub 落到 `unknown_skill` 兜底、
`.skills-why` 永远不出现。这正是我第 9 回合亲手写进该文件注释里的那个坑
（「`addInitScript` 收到的是**副本**」），这次是它的另一个面。
改成 `{ rows: ROWS, limits: LIMITS }` 后 19/19。

**第二次：目录计数。** 注册进 `perf_all.py` 后
`test_default_performance_registry_is_complete_and_selectable` 报
`assert 27 == 26`。改计数**并**把 `shell-skills-e2e` 加进固定的顺序列表里
（顺序也是被固定住的，不是只改个数字）。

## Verification

**浏览器旅程（`node e2e/_skills-panel.e2e.mjs`）13 → 19 checks，全过**：

```text
PASS  only un-claimable rows offer 为什么          （2 个按钮）
PASS  a claimable row offers no 为什么
PASS  为什么 sends skill.explain with the bare id  （skill_id === "coffee"）
PASS  shows Core's own sentence, not a locally invented one
PASS  the explanation carries its reason for styling  （data-reason）
PASS  a different row gets a different reason
PASS  no uncaught page errors
```

**可证伪性（负对照，实跑）**：把 `{{ ...detail }}` 换成一句**硬编码**
「没试过就是没试过。」→ 两条判别性检查当场转红，`17/19`：

```text
FAIL  shows Core's own sentence, not a locally invented one  — 没试过就是没试过。
FAIL  a different row gets a different reason                — 没试过就是没试过。
```

还原后 `grep` 确认 0 处残留、19/19。**一个把同一句话印给所有行的面板
能过前面所有检查，却正是这个 bug**——所以那条「两行必须拿到不同理由」是承重的。

**门禁本身的可证伪性**：把面板改坏 → `scripts/e2e_skills.py`
返回 1 并打 `SKILLS_PANEL_E2E_FAILED`（不是静默 ok）。还原后
`skills panel e2e passed 19 step(s)` + `SKILLS_PANEL_E2E_OK`。

**门禁实跑**：

```text
[  ok  ] shell_build.py           the shell still compiles  (7.4s)
[  ok  ] e2e_memory.py / e2e_ui.py / e2e_qq_pairing.py     ...
[  ok  ] e2e_skills.py            the skills panel: two Core gates as two words,
                                  and why she can't claim one  (3.5s)   <<< 新
[  ok  ] shell_cargo_test.py / e2e_appearance.py / e2e_life_project.py /
         e2e_model_failure.py / e2e_copresence_shared.py

ran 10 step(s) in 68.6s
PERF_ALL_OK
```

`pnpm build`（含 `vue-tsc`）通过；`ruff check src ../tests scripts ../scripts`
→ `All checks passed!`；`test_skill_shell_reach.py` 4 → **6 passed**；
`test_performance_catalog.py` / `test_temp_root.py` / shell 相关合计 **28 passed**。

**全量 `uv run pytest -q` → `2850 passed / 9 skipped / 3 xfailed / 0 failed`，
exit 0（814.66s）**，`FAILED`/`ERROR` 行为零。第 12 回合是 2848，
**+2 正好是本片在 `test_skill_shell_reach.py` 里新增的两条**
（`test_the_explanation_waits_for_its_own_event`、
`test_the_shell_prints_cores_sentence_instead_of_inventing_one`）。

`scripts/doc_claims.py` → `DOC_CLAIMS_OK`；`scripts/lint_scripts.py` → `LINT_SCRIPTS_OK`。

## 仍然存在的问题（写明）

- **`skill.explain` 只在技能面板里被消费**。她自己在对话里仍然说不出
  「我为什么不会」——那需要把 `explainSkill` 接进回合的词法/工具路径，
  是另一片（且涉及「模型能主动调什么」的产品决定）。
- §12 的 13 个 API 里**仍有 8 个不存在**：`execute_skill`、`run_skill_trial`、
  `create_skill_draft`、`validate_skill`、`expand_execution_plan`、
  `verify_skill_outcome`、`validate_information_flow`、`get_competence`。
- 面板**删除仍然没有二次确认**（`skill.delete` 是硬删除）。
- 面板**没有 i18n**，文案是中文硬编码。
- §10 四个漂移触发点仍未接线；`record_activity_outcome` 仍无生产调用者。
- 选项 B（真实工具）、C（§9 权限模型）仍未开始。
- **全量 pytest 仍没有配超时**（第 11 回合撞到一次真挂起）。
- **仍未提交。**
