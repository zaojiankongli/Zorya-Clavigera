---
feature: temporal-landmark-remove
status: 已实现并真机复测（P-70）
updated: 2026-07-21
---

# P-70：收起来——你拿回来的那件事，她也不能再提

## 1. 缺的是什么

temporal-rituals §7：「两个人一起发生过的事」。

P-69 补了「**你记得下**」那一半 ✓（壳上那张卡能记一条 ✓）。但那张卡**只进不出** ✓——记错了的
一行、或者本来就不该在那儿的一行，**没有路可以拿回来** ✗。梗那张卡有「收起来」 ✓，这一张
没有 ✗。

## 2. 这一片做了什么

- Core：一条 `temporal.landmark.remove` ✓（存根里本来没有这条路 ✓——只有 add 与 list ✓）+
  一个 handler ✓（在 `ipc/handlers/inner.py` 的表里 ✓，不是 `handle_command` 里的 if ✓）。
- **真删** ✓，不是软标记 ✓：表里**没有 status 列** ✓，所以「拿回来」意味着「**它没了**」 ✓，
  而不是「它被藏起来了」 ✓。
- **她也不能再提** ✓：提示读的是**同一批行** ✓，行没了 → 提示里就没有了 ✓。**这一条是这一片
  真正的重点** ✓——一个她还能提起的「你拿回来的那件事」，等于没拿回来 ✓。
- 壳：那张卡上每一行有一个「**收起来**」 ✓。
- 协议：`temporal.landmark.remove` 进了 `CommandType` ✓，`packages/protocol` **重生成过** ✓
  （只有那一条 union 变了 ✓，**零多余漂移** ✓）。

## 3. 门禁

- `tests/test_temporal_landmark_remove.py`：**5 项** ✓（拿回来 → 那一行**真的没了** ✓；拿回来 →
  **她接不到了** ✓（提示里不再有它 ✓）；拿一个**不存在的** → **不炸** ✓、回一个「没删掉」 ✓；
  命令在协议上、也有 handler ✓；壳上**有那个按钮** ✓）。
- 真浏览器 inner-space **28 步** ✓（多出的那一步：「**你拿回来的那件事能被拿回来**」✓）。
- 协议**重生成** ✓（`uv run python scripts/generate_protocol.py` ✓，`packages/protocol` 只有
  `envelope.ts` 那一行 union 变了 ✓）。
- 壳的构建：`scripts/shell_build.py` → **SHELL_BUILD_OK** ✓（`pnpm build` 含 `vue-tsc --noEmit` ✓，
  所以**类型也过了** ✓）。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 `uv.lock` 一致 ✓）。
- 全量 pytest：**3338 passed, 9 skipped, 2 warnings in 632.78s (0:10:32)** ✅（exit 0 ✅）——在 core/ 下跑 uv run pytest -q ✅（不带路径参数 ✅）。比上一次多的 **5 项** 正好是这一片新增的 tests/test_temporal_landmark_remove.py ✅；总数 3342 → 3347 → 51 → 3342 ✓，所以**一项没有倒退** ✅。

## 4. 边界（这一片**没有**证明的）

- **拿不回来** ✓：这是**真删** ✓，所以**没有**「先收起来、以后再翻出来」 ✓——规格 §7 里那个
  `status` 字段**还没有** ✗（要它得加一列 ✓，也就得加一条迁移 ✓，**这一片没做** ✗）。
- **只影响以后** ✓：提示里那一行**不留在缓存前缀里** ✓（landmark 那一层是 volatile ✓），但
  **已经发出去的那一轮**仍在模型的上下文里 ✓——这一片管不了已经发生的事 ✓。
- **界面上仍然只有一句话** ✓：`kind` 还是调用方的分类 ✓，界面选不了 ✓。
- **不证明她真的不再提** ✓：这一片证明的是「**提示里不再有那一行**」 ✓；她**会不会**在别的
  时候提起那件事（从别处知道的），这一层**没测过** ✓。
- **不做提醒** ✓：规格 §7 里的 `reminder_policy`（纪念日怎么提醒）**仍然没有** ✗。

## 5. 来源

- 规格：docs/spec/temporal-rituals-v1.md §7（TemporalLandmark）
- 承接：docs/compose/spec/temporal-landmark-prompt-20260721.md（P-68：她接得到）、
  docs/compose/spec/temporal-landmark-surface-20260721.md（P-69：你记得下）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-70
