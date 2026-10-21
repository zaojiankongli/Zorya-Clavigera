---
feature: temporal-landmark-surface
status: 已实现并真机复测（P-69）
updated: 2026-07-21
---

# P-69：「你们一起经历过的事」在壳上——看得见、记得下

## 1. 缺的是什么

temporal-rituals §7：TemporalLandmark 是「两个人一起经历过的事」。

P-68 补了「**她接得到**」那一半 ✓：提示里带着那些里程碑 ✓。但**壳上一次都没露过面** ✓——
`shell/` 里一处 `temporal` 都没有 ✓（又是 P-19 那个形状 ✓）：那一行被写下、然后**没有任何人读** ✓。
Core 那两个命令（`temporal.landmark.add` ✓ / `temporal.landmark.list` ✓）**早就有** ✓，只是没有人
从界面发过它们 ✓。

## 2. 这一片做了什么

- 一张「**你们一起经历过的事**」的卡 ✓：列出来 ✓（标签 + Core 盖的日期 ✓），还能**记一条** ✓
  （一个输入框 + 一个「记下」✓）。
- 卡**不因为空就消失** ✓：空的时候它就是记第一条的地方 ✓。**这与梗那张卡不同** ✓——那张卡
  没有东西时藏起来是对的 ✓，因为它**没有输入框** ✓；这张卡**有** ✓，藏起来就永远记不了第一条 ✓。
- **不替她庆祝** ✓（§7 ✓）：卡上不写「庆祝」 ✓，写的是「一起经历过的事」 ✓。
- 记下来的是**你说的那句话** ✓，不是某句套话的形式 ✓。
- 写失败时**输入框里那一句留着** ✓（写丢了就等于没写 ✓）。

## 3. 门禁

- `tests/test_temporal_landmark_surface.py`：**5 项** ✓（空的时候卡**也在** ✓——那正是记第一条
  的地方 ✓，顺带用梗那张卡**作正对照** ✓：它**确实**会藏 ✓；卡上列的是 label 与日期 ✓；
  卡上**不写庆祝** ✓；壳**真的发那两个命令** ✓；记下来的**就是你说的那句话** ✓）。
- 真浏览器 inner-space **27 步** ✓（多出的那一步：「**你们一起经历过的事能被记下来、并且看得见**」✓）。
- 壳的构建：`scripts/shell_build.py` → **SHELL_BUILD_OK** ✅（`pnpm build` = `cubism:build` + `vue-tsc --noEmit` + `vite build` ✅，所以**类型也过了** ✅）。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 `uv.lock` 一致 ✓）。
- 全量 pytest：**3333 passed, 9 skipped, 2 warnings in 635.83s (0:10:35)** ✅（exit 0 ✅）——在 core/ 下跑 uv run pytest -q ✅（不带路径参数 ✅）。比上一次多的那 **5 项** 正好是这一片新增的 tests/test_temporal_landmark_surface.py ✅（没有一项倒退 ✅）。

## 4. 边界（这一片**没有**证明的）

- **取不回来** ✓：Core 的 store **没有**删 landmark 的路 ✓（`temporal.landmark.*` 只有 add 与
  list ✓）——所以这张卡**不能**像梗那张卡一样「收起来」✓。**要能收回还缺一条命令** ✗。
- **不能分类** ✓：界面上只有一句话 ✓，`kind` 是调用方的分类 ✓（Core 那边默认 `milestone` ✓），
  界面上**选不了** ✓。
- **只列最近的一条** ✓：Core 的 `list_landmarks` 默认 limit 10 ✓，卡上照着列 ✓；更早的那些
  **在库里、但不在卡上** ✓。
- **不证明她真的提起过** ✓：这一片只证明「她**接得到**」（P-68 ✓）+「你**记得下**」✓；
  「她**提不提**、**怎么提**」取决于模型 ✓，那一层**没测过** ✓。
- **壳上的这条命令是 IPC** ✓：走的是 `temporal.landmark.add` ✓，与 Core 已有的那条是**同一条** ✓
  （不是另造一条路 ✓）。

## 5. 来源

- 规格：docs/spec/temporal-rituals-v1.md §7（TemporalLandmark）
- 承接：docs/compose/spec/temporal-landmark-prompt-20260721.md（P-68：她接得到）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-69
