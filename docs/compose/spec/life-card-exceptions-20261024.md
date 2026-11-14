---
feature: life-card-exceptions
status: 已实现并复测（P-142，生活卡那一条线；含一个上线级缺陷修复）
updated: 2026-10-24
---

# P-142：生活卡的七个例外按钮一直是死的（还有它没说到什么时候）

## 1. 抓到的缺陷

生活卡上那排例外按钮——「今天休假 / 病假 / 事假 / 在忙 / 照常上班 / 加班 / 清除」——
**点了没有任何反应，也没有任何报错**。原因不是 CSS、也不是权限：

- 壳发的是 `life.override_set`（**下划线**），Core 的命令名是 `life.override.set`（**点号**）；
- Core 回 `unknown_command`，卡片把它稳稳吞掉（注释写着「a refused exception needs no alarm」）；
- **没有一条旅程点过这些按钮**，所以它静静坏了很久。

直接探针（真 Core，真 WS）确认了两种拼法的差别：

```text
life.override_set -> error {"code": "unknown_command", ...}
life.override.set -> life.state {"life": {"phase": "busy", ...}}
```

**附带发现**：`gateway.status` 一直以**裸字符串**注册在分派表里，从没进过 `CommandType`，
于是生成的 schema/TS 不承认它存在（渠道面板一直在用它）。已声明并重新生成协议。

## 2. 修了什么

- 卡片改用 **`life.override.set` / `life.override.clear`**；
- `CommandType.GATEWAY_STATUS` 声明 + 分派表按它注册；协议重新生成（`PROTOCOL_DRIFT_OK`）；
- **一道新门** `tests/test_shell_command_names.py`：`shell/src` 里每一个**字面量**的
  `send("…")` / `request("…")` 都必须在 Core 的真实分派表里；分派表里每个键必须在
  `CommandType` 里（裸字符串 key → 红）。这类「壳写了个不存在的命令名」的缺陷**从今往后当场红**。

## 3. 顺带补上的那句话（本来这一片的正题）

例外是**有期限的**：`life.state` 一直带着 `override_until`，壳的类型也声明了它，
但卡片从来没渲染——「今天休假」设成两天和设成今晚**长得一模一样**，「在忙」设成没有天数
**永远不会自己结束**，除非你记得点过「清除」。现在结束时间接在**已有的** summary 行上：

- 有结束时间 → 「 · 到 10/26 09:00」；
- 没有结束时间 → 「 · 没有结束时间（点「清除」恢复）」；
- 不加新行（390px 布局把这卡固定在 56px，加一行曾经把输入框挤出视口）。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_shell_command_names.py -q
3 passed          # 字面量命令都存在 / 分派的命令都已声明 / 卡片用点号

$ cd core && uv run pytest -c pytest.ini ../tests/test_life_until_surface.py -q
3 passed          # 渲染结束时间 / 不新增行 / 旅程两个方向都断言

$ cd core && uv run python scripts/e2e_busy.py
PASS  the busy override is set in Core            # 点的是卡片自己的「在忙」
PASS  the life card shows the override and when it ends
PASS  the parked message is explained with her own words (等一下，我看完这一段。)
PASS  clearing the override also clears it on the card   # 点的是「清除」
PASS  the parked message is answered and the wait line disappears
PASS  no page errors
busy e2e passed 8 step(s) / SHELL_BUSY_E2E_OK   (6 -> 8)

$ cd core && uv run python scripts/protocol_drift.py
PROTOCOL_DRIFT_OK

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照（实跑）**：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 命令名 | 把卡片改回 `life.override_set` | `test_every_shell_command_literal_is_dispatched_by_core` + `test_the_life_card_speaks_the_dotted_names` 红 |
| 真浏览器 | 同一个改动下点「在忙」 | 卡片一直停在「周末」，Core 侧 `life.status` 的 `override` 仍是 `null`（这就是修复前用户看到的样子）|

## 5. 边界（这一片**没有**证明的）

- **只修了这一处拼写**：这道门现在能抓「字面量命令名不存在」，但抓不到「命令存在、载荷字段名错」
  （后者目前靠各自的单元测试）；
- **没有验证每个例外按钮的语义**（休假/病假/事假是否都进了当天摘要）——只证明了「在忙」与「清除」走通；
- **`gateway.status` 的声明是补账**：没有改它的应答类型（仍然是 `gateway.state` 事件）；
- **没有真机目视**；390px 布局这次没有回归（未新增行），但 `appearance` 旅程没有在这一轮重跑。

## 6. 来源

- 缺陷现场：`shell/src/components/CompanionLifeCard.vue`（`setOverride` / `clearOverride`）
- 协议：`core/src/sora/protocol/messages.py`（`CommandType`）、`core/src/sora/ipc/handlers/system.py`
- 门：`tests/test_shell_command_names.py`、`tests/test_life_until_surface.py`
- 旅程：`shell/e2e/busy.e2e.mjs`（第 1 / 1b / 3b 步）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-142


**还有一处值得记下来** ✓：`tests/test_life_schedule.py::test_the_life_card_can_record_the_facts`
一直是绿的 ✓——因为它把**错的命令名**写进了断言 ✓（`life.override_set` ✗）。测试在替缺陷作证 ✓，
而不是在检查缺陷 ✓。这一片把它改成点号 ✓，并把「命令名是否存在」交给新增的 `test_shell_command_names.py`
（对照 Core 真实分派表 ✓）——固定一个字符串不等于固定一个协议 ✓。
