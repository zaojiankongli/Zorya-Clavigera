---
feature: 我的理由被自己的读数推翻了——六条旅程搬进树，13 条每次都跑
status: done
updated: 2026-10-29
---

# P-369 一次实测推翻了六条「理由」

## 1. 上一轮我写下的东西

`JOURNEYS_PERF_ONLY` 七条，理由全是**代价**：

| 旅程 | 我上一轮写的理由 |
|---|---|
| `shell-busy-e2e` | 「等一次 paced 回复，**可能两分钟**」 |
| `shell-float-e2e` | 原生窗口几何，树量不到 |
| `shell-qq-pairing-e2e` | 采纳要**重启 Core**，「**逐轮重启太重**」 |
| `shell-skills-e2e` | 前端打桩桥 |
| `shell-copresence-shared-e2e` | 「双端交互**最重**」 |
| `shell-goal-e2e` | 「**旅程长**」 |
| `shell-packaged-journey` | 量产物，不是源码 |

## 2. 然后 P-368 把它们跑了一遍，读数是这样

```
[ ok ] e2e_busy.py               (8.3s)
[ ok ] e2e_float.py              (5.1s)
[ ok ] e2e_qq_pairing.py         (7.0s)
[ ok ] e2e_skills.py             (4.6s)
[ ok ] e2e_copresence_shared.py  (4.3s)
[ ok ] e2e_goal.py               (6.3s)
```

**合计 35.6 秒。** 而我在上一张表里写的是「两分钟」「太重」「最重」「旅程长」。

**同一个我，两轮之间**：第 367 片凭印象写代价，第 368 片把它量出来。**六条理由里有五条被自己的读数推翻**
——只剩「量产物」那条是结构性的（产物不是每次重建）。

## 3. 于是搬进树

`JOURNEYS` 从 7 条变成 **13 条**：

```
e2e_inner_space, e2e_memory, e2e_ui, e2e_life_project, e2e_appearance,
e2e_model_failure, e2e_busy, e2e_float, e2e_goal, e2e_copresence_shared,
e2e_skills, e2e_qq_pairing, e2e_core_skills
```

`JOURNEYS_PERF_ONLY` 只剩一条：`shell-packaged-journey`（209 s，量的是产物，且产物不是每轮重建）。

**代价**：整棵树多 ~29 s。**收益**：六条曾在「只有 perf 才跑」的旅程，现在每轮都跑。

## 4. 新增一条不变量

```python
double_booked = [m for m, s in journey_members.items()
                 if s in journey_scripts and m in perf_only]
assert not double_booked, \"… A member in both places means the reason is stale.\"
```

**搬进树却不删掉理由**，就是这次最容易留下的垃圾：它会让人以为那条旅程仍然「只在 perf」。

## 5. 边界

- **`e2e_qq_pairing` 进树意味着每轮多一次 Core 重启**：实测 7.0 s，**但「重启」这件事在树里的代价不是
  秒数，而是它依赖的时序**（重启后等 READY）。**如果它开始抖，理由应当改回「时序」而不是「时长」。**
- **`shell-skills-e2e` 仍然打桩**：它进树后，`JOURNEYS_PERF_ONLY` 里那条「前端打桩桥」的理由一并消失——
  但**「面板从不碰 handler」这个事实仍然存在**，由 `test_packaged_journey_member.py` 的 `FRONT_END_ONLY`
  和 P-368 加的 `coreTarget` 检查守着。
- **13 条不等于全部**：`shell-packaged-journey` 仍在外（209 s × 每轮，且它的读数是「产物新旧」，不是
  「源码对错」）。
- **没有测量「13 条树」的最坏情况**：我量的是典型运行。**如果某条在慢机器上要 2 分钟，这个决定就要重看**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。