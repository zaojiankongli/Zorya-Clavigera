---
feature: user-facts-surface
status: 已实现并复测（P-171：「她记得的关于你」能看见、能改）
updated: 2026-10-25
---

# P-171：「她记得的关于你」要能看见，也能改

## 1. 缺的是什么

Core 每次快照都推 `user_facts`（`subject='user'` 的 active 断言，**有界** 200 条）——而壳**从来没读过它**：
想知道她对你持有什么看法，只能**猜一个搜索词**。而「遗忘」那条路早就在了（`memory.forget` + 两段式确认）。

**能删不能看**是半个能力：审计的前提是**看得见全量**。

## 2. 这一片做了什么

- 记忆视图里一段「她记得的关于你」，数据来自**快照**（不新增读命令——快照已经推了）：
  `userFacts`，**上限 20**（快照本身 200 条，界面只列最近的，与 P-157/P-158 的「说了还能打开」一致）；
- 每条一个「忘掉」→ **两段式**（第一次变「确定忘掉？」）→ `memory.forget`；成功后**从本地列表移除**；
- 空的时候说「她还没记住关于你的事。」——**空就是空**，不装作在加载；
- 谓词转中文标签（名字 / 工作 / 过敏 / 口味 / 宠物 / 所在地 / 作息），未知谓词**照原样显示**（不编标签）。

**边界声明**：这些是**关于人的事实**，不是她的内在状态——显示它们不违反「不给内在状态打分」那条纪律。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_user_facts_surface.py ../tests/test_shell_command_names.py -q
    7 passed          # 快照进 store 且有上限 / 忘掉用已声明命令 / 面板三段 testid / App 两半都接

    $ cd core && uv run python scripts/e2e_memory.py
    PASS  she lists what she believes about the person, and forgetting asks twice
    shell e2e passed 14 step(s) / SHELL_E2E_OK      (13 -> 14)

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  settings: the facts section says it is empty when it is
    shell ui e2e passed 25 step(s) / SHELL_UI_E2E_OK      (24 -> 25)

    $ cd shell && pnpm lint && pnpm build
    exit=0

两条旅程覆盖**两个分支**，这是刻意的：memory 旅程先写了五条人格事实，所以那里必有行（列表 + 两段式）；
ui 旅程的数据目录里没有 user 事实，于是它断言**空态**真的说空——**两个分支都被真浏览器证明过**。

**负对照**：把快照那一行改成 `userFacts.value = []`（列表永远空）→ `e2e_memory` 当场红
（"the facts section is empty although five facts were just written"）；还原后 14 步全过。

## 4. 过程中修的三处（都是类型/规范层面，构建才暴露）

1. `export interface UserFact` 一开始被插到 **composable 函数体内** → `TS1184: Modifiers cannot
   appear here`；移到模块顶层 ✓。
2. 面板里本地函数 `forgetFact` 与同名 prop **撞名** → `vue/no-dupe-keys`；本地改名
   `confirmForgetFact` ✓。
3. `App.vue` 只解构了 `userFacts` 却没把 prop 接给面板 → `no-unused-vars` + `TS6133` **两条一起红**：
   这正是这类「接了一半」的接线缺陷会被静态检查抓住的样子 ✓。
4. **第二张谓词标签表**：factLabel 一开始自带一个**部分**的标签表，而 tests/test_predicate_labels.py
   会在面板里找 const labels: ——它读到了**新那张不完整的表**，于是 13 个谓词被判成「没有中文标签」，
   **全量 pytest 三条红**（其中一条还是它自己的「门必须能红」自检）。
   修法：factLabel 直接复用 memoryLabel ——**谓词词表只有一处**，这正是那道门在守的东西。
   （教训：**加一张表**比**复用一张表**便宜，但那道门的存在就是为了让「便宜」不成立。）

## 5. 边界（这一片**没有**证明的）

- **只列最近 20 条**：快照有 200，界面 20，**没有「看全部」**（P-158 给了别的列表，这里没有）；
- **没有排序说明**：按 `updated_at` 倒序（Core 的 SQL 决定），界面没写「最近的在前」；
- **忘掉之后没有 undo**，也不显示被忘掉的原文（与记忆搜索那边的遗忘一致）；
- **`confidence` 不显示**：与身份对比（P-154）同一判断——不给「她有多确定」打分；
- **移动端没实测**；**没有真机目视**。