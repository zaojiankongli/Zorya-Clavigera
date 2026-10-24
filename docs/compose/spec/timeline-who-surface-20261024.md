---
feature: timeline-who-surface
status: 已实现并复测（P-151，共同项目那一条线）
updated: 2026-10-24
---

# P-151：走到这一步的经过——谁说的

## 1. 缺的是什么

时间线（P-58）回答了**什么时候**与**什么** ✓，却没回答**谁** ✗：

- 她做的取舍与**你**做的取舍在行里长得一样 ✗；
- 而分歧这一行，整个意思就是「两个人不一致」✓——却不说**哪一半是谁的** ✗。

Core 从 P-58 起就在每个节点上带 `who` ✓（`PROJECT_ACTORS` = user / companion / system ✓，
`normalize_actor` 把 `assistant`/`sora` 归一成 companion ✓）；壳只是从来没渲染 ✗。

## 2. 这一片做了什么

**一个小标** ✓：`user` → 你 ✓、`companion` → 她 ✓、`system` → 系统 ✓、**别的原样显示** ✓
（壳不替 Core 编身份 ✓）。没有新字段、没有改 IPC ✓（`who` 早就在载荷里 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_timeline_who_surface.py -q
3 passed          # 每行渲染 who / 词表声明 + 未知原样 / 旅程读回人自己那条

$ cd core && uv run python scripts/e2e_inner_space.py
PASS  the trail says whose turn each node was
INNER_SPACE_E2E_OK 33 step(s)      (32 -> 33)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：删掉那一行标 ✓ → `test_every_trail_row_says_who` 当场红 ✓；还原后 3 passed ✓。
旅程那一步等的是**同一个 testid** ✓，所以同一个改动也会让它超时 ✓——但**那一次我没有实跑** ✗
（只跑了静态这一条 ✓）。

## 4. 边界（这一片**没有**证明的）

- **只标「谁」，不解释「为什么是这个人」** ✓：`system` 的节点会显示「系统」✓，但**系统**在这个项目里
  具体是谁的动作（迁移？定时？）没有说 ✗；
- **旧节点** ✓：`who` 来自 Core 的读 ✓，所以历史行也有标 ✓——但**没有专门验证一条 P-58 之前写入的**
  行的显示 ✗（形状相同 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 数据：`core/src/sora/application/shared_project.py`（`timeline()` 的 `who` ✓、`PROJECT_ACTORS` ✓）
- 存根：`shell/src/components/ProjectPanel.vue`（`WHO_LABELS` / `whoLabel` / `timeline-who` ✓）、
  `shell/e2e/inner-space.e2e.mjs`（读回人自己那条 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-151
