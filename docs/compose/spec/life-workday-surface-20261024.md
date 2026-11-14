---
feature: life-workday-surface
status: 已实现并复测（P-146，生活卡那一条线）
updated: 2026-10-24
---

# P-146：她的作息看得见，也改得了

## 1. 缺的是什么

生活卡一直收到 `workday: {start, end}` ✓（每个 `life.state` 载荷都带 ✓），`life.workday.set` 也早就在
协议里 ✓、Core 里带校验 ✓——但**壳里没有任何调用者** ✗：

- 一个人能改她的**例外**（今天休假 / 在忙）✓，却不能改她的**作息** ✗；
- 连「她的作息是几点到几点」都看不到 ✗——而她的上班/休息判断正是从这两个数来的 ✓。

这是同一类「命令可达但用户点不到」✓，也和 P-142 是同一族：**能力在，入口不在** ✓。

## 2. 这一片做了什么

把入口放在**例外旁边** ✓（两者回答的是同一个问题：她今天在不在 ✓）：

- 一行「作息：09:00–18:00」 ✓（`data-testid="life-workday"` ✓）；
- 「改作息」→ 两个 `<input type="time">` + 保存 / 先不 ✓；
- 保存发 `life.workday.set {start, end}` ✓（就是 Core 分派的那个名字 ✓，`test_shell_command_names` 再校验一层 ✓）；
- **本地只做形状检查** ✓（下班必须晚于上班 ✓）；**Core 的拒绝句子照原样显示** ✓（不翻译、不再编一句 ✗）；
- 保存成功用回复里的 `life` 更新卡片 ✓（不自己改内存里的数 ✗）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_life_workday_surface.py ../tests/test_shell_command_names.py -q
7 passed          # 显示/输入/保存 / 发的是声明的命令 / 形状检查 + Core 句子不被吞 / 旅程用这个入口

$ cd core && uv run python scripts/e2e_busy.py
PASS  the workday is set from the card
busy e2e passed 9 step(s) / SHELL_BUSY_E2E_OK      (8 -> 9)

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过
```

**负对照**：把卡片里的命令名改成 `life.workday_SET` ✓ → 两条红 ✓：`test_saving_sends_the_declared_command`
（固定错了名字 ✓）与 `test_every_shell_command_literal_is_dispatched_by_core`（命令不存在 ✓）；改回 7 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有量过「改作息会不会打断正在进行的回合」** ✗：作息只影响**之后的**判断 ✓（`reply_hold` 在每条消息到达时读 ✓），
  但这一片没有实测「改成不在之后，一条正在等待的停放消息会怎样」✗；
- **两个时间输入的移动端布局没有实测** ✗（390px 下这张卡有 56px 上限 ✓，新行可能在卡内滚动 ✓——但没有量 ✓）；
- **没有做「恢复默认作息」** ✓（Core 的默认值仍只能在数据层改 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 命令：`core/src/sora/ipc/handlers/life.py`（`life_workday_set` ✓）、
  `core/src/sora/presence/companion_life.py`（`set_workday` 的校验 ✓）
- 存根：`shell/src/components/CompanionLifeCard.vue`（作息行 + 编辑 ✓）、`shell/e2e/busy.e2e.mjs`（用这个入口 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-146
