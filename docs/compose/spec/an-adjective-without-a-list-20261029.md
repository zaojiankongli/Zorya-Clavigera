---
feature: 「五条旅程」是一个没写下来的取舍——现在它被枚举了
status: done；两片补进树，七片写明理由
updated: 2026-10-29
---

# P-367 一个形容词缺少它的清单

## 1. 上一轮的边界

> **`model-failure` 不在 `verify_tree` 的五条旅程里**（它是 `perf_all` 成员）——**所以本片新增的断言只由
> `perf_all` 跑**，这本身是个覆盖缺口。

我先去找**为什么**它不在。`verify_tree.py` 的 `JOURNEYS` 上方**没有任何注释**；`AGENTS.md` 说「五条旅程
都在 perf_all 的门里」（那是 perf_all 的事实，不是树的理由）；`docs/compose/spec/mood-reaches-her-face-in-
the-package-20261029.md:80` 只有一句「`e2e_model_failure` 也不在里面（五条旅程之外的那条）」。

**没有任何地方写过理由。** 也就是说：「五条」不是决定，**是当时没写下来的结果**。

## 2. 于是把它变成枚举

`verify_tree.py` 现在有两张表：

- `JOURNEYS`：**每次整棵树都跑**（原 5 条 + 新增 2 条）；
- `JOURNEYS_PERF_ONLY`：**只在 perf 组跑**，每条带一句理由（7 条）。

### 补进树的两条

| 旅程 | 为什么它够格 |
|---|---|
| `e2e_model_failure` | **量的是用户读到的那句话**（回合失败时气泡下方的文案），且用本地故障服务器、~40 s、零付费 |
| `e2e_core_skills` | **6 s、无浏览器**，且是 `skill.list` / `skill.explain` / `skill.competence` / enable+disable 唯一一次对**真 Core** 的集成覆盖 |

### 留在 perf 的七条（现在都有理由）

`shell-packaged-journey`（量产物、不是源码树）、`shell-busy-e2e`（等一次真实 paced 回复，可能两分钟）、
`shell-float-e2e`（原生窗口几何）、`shell-qq-pairing-e2e`（采纳 openid 要重启 Core）、
`shell-skills-e2e`（**前端打桩桥**，从不碰 handler）、`shell-copresence-shared-e2e`（双端交互最重）、
`shell-goal-e2e`（第二个 WS + 旅程长）。

## 3. 门：每个旅程成员必须落在二者之一

```python
unexplained = [m for m, s in journey_members.items()
               if s not in journey_scripts and m not in perf_only]
assert not unexplained, \"…that is how e2e_model_failure was graded only by the opt-in perf group for months\"
stale = [m for m in perf_only if m not in journey_members]      # 理由不能挂在不存在的东西上
thin  = [m for m, r in JOURNEYS_PERF_ONLY.items() if len(r) < 40] # 理由不能是两个字
```

**灵敏度控制**：把 `e2e_model_failure` 从 `JOURNEYS` 里删掉 →

```
E  assert not ['shell-model-failure-e2e']
```

**它点名了那条旅程。** 恢复后 22 passed。

## 4. 写这张表时撞到自己的一个 bug（值得记）

第一版我把每条理由写成两行字符串、**中间用了逗号**：

```python
"shell-busy-e2e": (
    "waits for a real paced reply…",
    " minutes; the tree keeps to the ordinary path",
),
```

**那是 tuple，不是 str。** 类型标注写着 `dict[str, str]`，**没有一个门检查它**——是我的 `len(reason) < 40`
那条断言把它抓出来的（tuple 长度是 2）。

**「标注写了」不等于「被检查了」**——这和我这一整个会话反复撞到的是同一件事。

## 5. 实测

```
$ uv run pytest ../tests/test_verify_tree_gate.py -q      # 22 passed
$ uv run ruff check scripts ../tests                      # All checks passed
$ uv run python scripts/verify_tree.py                    # 见账本行的整棵树读数
```

## 6. 边界

- **仍然不是「全部旅程都进树」**：七条在 perf 组，**要跑它们得显式 `perf_all`**。这一片只保证「不在树里的
  每一条都有理由」，**不保证那些理由永远成立**（例如 `shell-skills-e2e` 哪天不再打桩，就该挪进树）。
- **`perf_only` 的理由是散文，不是判据**：门只检查「存在且不短」，**不检查它是否仍然为真**。
- **两个新旅程让整棵树变长**：`e2e_model_failure` ~40 s、`e2e_core_skills` ~7 s（实测见账本）。
- **`e2e_memory` 与 `shell-e2e` 是同一个脚本**（`e2e_memory.py`），表里按成员 id 记录，**名字不一致这件事仍
  然靠人读**。
- 没有安装包/签名/干净机/真模型；**agnes 生成仍 503 队列满**，**音频路线仍等你的决定**。