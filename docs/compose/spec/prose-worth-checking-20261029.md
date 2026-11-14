---
feature: 七条只在 perf 的旅程，19/19 全过；两条「散文理由」变成可核对的事实
status: done；含灵敏度对照
updated: 2026-10-29
---

# P-368 先证明排除没有藏东西，再把两条理由固定

## 1. 上一轮的两条边界

> **`perf_only` 的理由是散文，不是判据**：门只检查「存在且不短」，**不检查它是否仍然为真**。

## 2. 先跑一遍：排除有没有藏腐烂

七条旅程只在 `perf_all` 里——**上一次跑它们是什么时候，我没查过**。所以先跑：

```
$ uv run python scripts/perf_all.py --component shell
[ ok ] e2e_busy.py              … (8.3s)
[ ok ] e2e_float.py             … (5.1s)
[ ok ] e2e_ui_packaged.py       every journey that launches Core runs against the packaged Core (209.1s)
[ ok ] e2e_qq_pairing.py        … (7.0s)
[ ok ] e2e_skills.py            … (4.6s)
[ ok ] e2e_copresence_shared.py  … (4.3s)
[ ok ] e2e_goal.py              … (6.3s)
ran 19 step(s) in 476.6s
PERF_ALL_OK
```

**19/19 全过。** 「只在 perf 里跑」目前**没有藏着坏掉的东西**——这是一个读数，不是一句安慰。

## 3. 再把两条理由变成可核对的事实

其余五条仍然是散文，但这两条**可以机器核对**：

| 理由 | 怎么核 |
|---|---|
| `shell-packaged-journey`：「量的是产物，不是源码树」 | `e2e_ui_packaged.py` 必须真的通过 **`SORA_E2E_CORE_EXE`** 把产物交给旅程——那是唯一能让产物被量到的通道 |
| `shell-skills-e2e`：「打桩桥，从不碰 handler」 | `_skills-panel.e2e.mjs` **不许 import `coreTarget.mjs`**，且打包门必须仍把它归为 `FRONT_END_ONLY` |

```python
assert "SORA_E2E_CORE_EXE" in packaged
assert "coreTarget.mjs" not in panel_src
assert "_skills-panel.e2e.mjs" in packaging_gate
```

**灵敏度控制**：给面板旅程插一句 `import { coreExe } from "./coreTarget.mjs"` →

```
E  AssertionError … "the skills panel journey now launches a real Core, so \"it stubs the
   bridge\" is no longer true and it belongs in JOURNEYS"
```

**它红了，并说明了该做什么。** 恢复后 23 passed。

## 4. 实测

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q    # 23 passed
$ uv run ruff check ../tests                            # All checks passed
$ uv run python scripts/verify_tree.py                  # 见账本行
```

## 5. 边界

- **五条理由仍然是散文**：`shell-busy-e2e`（等两分钟）、`shell-float-e2e`（原生几何）、
  `shell-qq-pairing-e2e`（要重启 Core）、`shell-copresence-shared-e2e`（交互重）、`shell-goal-e2e`（旅程长）
  ——**它们描述的是代价与形状，不是可断言的谓词**。**我选择不伪造判据。**
- **19/19 是一次的读数**：它证明「此刻没烂」，**不证明「以后不会烂」**——这七条仍然不会被每次整棵树跑到。
- **打包成员 209.1s**：它是这 19 步里最贵的，**而它量的正是产物**。
- **`e2e_memory` 与 `shell-e2e` 同脚本、不同名**这件事仍然靠人读（未改）。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。