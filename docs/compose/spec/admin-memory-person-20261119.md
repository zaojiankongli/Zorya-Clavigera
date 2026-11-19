# 管理端人物档案（2026-11-19）

## 1. 目标

「数据与记忆」分区的记忆洞见里有一个人物列表，此前只能看到名字、关系、作用域与备注。
这一片给每一行加一个可以点开的档案：通过 Core 的 `memory.person` 读这个人的条目，
以及他在同作用域里说过的事实。

## 2. 读

| 命令 | 方向 | 说明 |
|---|---|---|
| `memory.person` | 读 | payload `person_id`；应答 `memory.state` payload `{person: {person, facts, fact_count}}` |

人物条目字段：`id`、`name`、`relation`、`scope`、`notes`、`created_at`。

事实字段：`id`、`type`、`narrative`、`subject`、`predicate`、`object`、`confidence`、`recorded_at`。

Core 的事实查询条件是 `state = 'active'` 且 `scope` 等于人物作用域、`subject` 等于人物名字，
按 `recorded_at` 倒序最多取 40 条。`fact_count` 是这次读到的条数，不是这个人的事实总数，
面板把这一上限写在档案里。

## 3. 界面

- `AdminMemoryInsights.vue` 的人物列表每一行加「查看档案」按钮，再点同一行是「收起档案」。
- 点开后是人物档案块：姓名、关系、作用域、备注、创建时间；偏好按谓语聚合
  （喜欢、不喜欢）；共同事件按天合并，另有一行按标题跨天聚合的次数；下面列出事实
  （叙述、类型、置信度、记录时间）。没有叙述的事实退回陈述三段。
- 空状态：人物列表为空时沿用「还没有记下的人物。」；档案里没有事实时写
  「这个人物名下还没有可读的事实。Core 只收同作用域、主语等于他名字的记忆。」
- 读取失败独立一行：「人物档案读取失败：<Core 的拒绝>」。换人时旧档案先消失，
  失败不会显示成空档案；人物列表本身的读取失败仍然只显示洞见整块的错误行。
- 洞见刷新时如果档案开着，一起重读；收起之后不再读。
- 390px 下档案字段与事实行都会换行，不横向破版（e2e 溢出审计 memory=0）。

## 4. 数据层

`shell/src/admin/memoryData.ts` 增加 `MemoryPersonFact`、`MemoryPersonProfile` 类型、
`MEMORY_PERSON_FACT_LIMIT = 40`、`normalizePersonProfile` 读法与 `personFactText`：

- 没有 `person` 字段或人物条目没有 `id` 时读成 `null`（没读到，不是零个人物）；
- 没有 `id` 的事实丢掉；`fact_count` 缺失读成 `null`，不推算数字；
- 人物条目的读法从 `normalizeInsights` 里抽成 `normalizePerson`，两处共用一份。

`shell/src/admin/useAdminMemorySystem.ts` 增加 `personProfile`、`personLoading`、
`personError`、`selectedPersonId` 与 `openPerson` / `closePerson`：

- `openPerson` 用 ticket 只让最新一次读取写回，连点两个人时先发后到不会盖住新档案；
- `closePerson` 作废在途读取；
- `refreshAll` 在档案开着时一起重读这个人。

`shell/src/admin/AdminMemoryPanel.vue` 把档案状态与动作传给洞见组件。

## 5. Verification

- `uv run --project core --directory core python scripts/shell_lint.py` → SHELL_LINT_OK。
- `uv run --project core --directory core python scripts/shell_build.py` → SHELL_BUILD_OK
  （17 个 js bundle）。
- `cd shell && node e2e/adminMemoryData.test.mjs` → ADMIN_MEMORY_DATA_OK（新增人物档案读法、
  缺 id 的事实丢弃、缺 `fact_count` 读成 null、没有人物条目的应答读成 null、事实文案回退）。
- `uv run --project core --directory core python scripts/e2e_admin.py` → ADMIN_E2E_GATE_OK。
  新增步骤全部 PASS：人物档案显示条目与他说过的事实（小林 1 条）、没有事实的人物显示
  真实空事实（老王 0 条）、人物档案读取失败显示 Core 的 not_found、洞见重读后名单不再
  包含被删掉的人物（10 → 9）。`SEEDED_PERSON {"name":"小林","fact_count":1,"facts":["小林喜欢钓鱼。"]}`
  是这条旅程写进真实独立记忆库的人物与事实。
- `uv run --project core --directory core python -m pytest ../tests/test_admin_memory_person.py -q`
  → 9 passed（node 行为检查 + 人物行入口、档案字段与事实四个字段、只发 `memory.person`、
  ticket 写回、失败不显示成空档案、上限披露、面板接线、旅程接线）。
- 相关门禁：`../tests/test_admin_memory_candidates.py`、`../tests/test_shell_command_names.py`、
  `../tests/test_admin_error_ordering.py`、`../tests/test_e2e_list_position.py`、
  `../tests/test_e2e_row_scoped_clicks.py`、`../tests/test_e2e_predicate_reads.py`、
  `../tests/test_command_surface_inventory.py` → 全过。

## 6. 截图

`output/playwright/admin/`：`memory-person.png`（小林档案与 1 条事实）、
`memory-person-empty.png`（老王档案的空事实）、`memory-person-error.png`
（人物被删掉后 Core 的 not_found 错误行）。

## 7. 未完成与限制

- 管理端没有「新建人物」入口；人物条目由 Core 从 relationship 记忆与群发言人写入。
- 档案读没有分页：Core 每条档案最多取 40 条事实，更早的事实读不到；面板写明这个上限，
  不假装知道总数。
- `memory.person` 只在 independent provider 上实现；native provider 返回 `unavailable`，
  页面显示 Core 的拒绝。
- 人物名下没有事实是常见情况（Core 只收同作用域、主语等于人物名字的条目）；空态文案
  写明了这条来源条件。
