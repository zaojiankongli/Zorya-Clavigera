---
feature: 18 个 shell 成员，每一个都得说清「产物是不是它的对象」
status: done；含负对照
updated: 2026-10-29
---

# P-352 上一层的同一个坑

## 1. 起点

P-351 的边界：

> **判据覆盖「启动 Core 的旅程」，不覆盖其它成员**：`shell-cargo-test`、`shell-build`、`shell-lint`、
> `shell-visibility`、`shell-face-shape` **不受这条门约束**，它们该不该上产物**没有判断**。

**这和上一轮是同一个坑，只是上移了一层**：「哪几条旅程没上产物」变成了「哪些 shell 成员不该上产物」，
而答案仍然在我脑子里。

## 2. 逐个看，而不是笼统说「不重要」

`shell` 组件共 **18 个成员**。其中 12 个是启动 Core 的旅程（P-351 已经全部跑在产物上），剩下 6 个各有
**不同**的理由：

| 成员 | 它做什么 | 为什么不上产物 |
|---|---|---|
| `shell-lint` | 对壳源码跑 ESLint | 静态检查，什么都不运行 |
| `shell-build` | 构建 web bundle | 它**产出**应用的输入，不和 Core 说话 |
| `shell-cargo-test` | Rust 侧白名单/DPAPI 门 | 打包的 Core 不参与 |
| `shell-face-shape` | 转译一个 TS 函数并断言 | 没有 Core，没有窗口 |
| `shell-skills-e2e` | vite + 打桩桥 | **实测**：假 `SORA_E2E_CORE_EXE` 下仍然 `SKILLS_PANEL_E2E_OK` |
| `shell-visibility` | 量**原生浮窗** | **它自己把 Core 固定在源码树上**（见下） |

`shell-visibility` 值得单独说：

```python
# core/scripts/verify_shell_visibility.py:179
env["SORA_CORE_CMD"] = f"{VENV_PY} -m sora"
```

**它硬编码了源码树的 Core**，不读 `SORA_E2E_CORE_EXE`。这不是疏漏——它的**测量对象是 Windows 上的
浮窗**（置顶 / 不占任务栏 / 穿透 / 拖动），Core 只是被叫起来的背景。**要不要让它也能指向产物，是一个
独立问题**，本片没有改它。

## 3. 于是写第二道门

`test_every_shell_member_is_classified_for_the_artifact`：

- 一个 `shell` 成员**要么**其脚本在 `JOURNEYS` 里（即已经跑在产物上）**要么**在这张排除表里；
- 排除表里每条**必须写理由**（空理由 → 红）；
- 表里列了但注册表里没有的成员 → 红（防止表变成化石）。

**负对照（实跑）**：往注册表里塞一个假的 `shell-brand-new-e2e` →

```
AssertionError: these shell members are not classified for the artifact:
['shell-brand-new-e2e']. Either run them against it, or add them to
SHELL_MEMBERS_NOT_ON_THE_ARTIFACT with the reason they cannot be.
FAILED ::test_every_shell_member_is_classified_for_the_artifact
```

恢复后 5 passed（本文件）、29 passed（含目录测试）。

## 4. 现在这两道门合起来说的是什么

| 门 | 它保证的事 |
|---|---|
| P-351 的旅程门 | **凡是启动 Core 的旅程，都跑在产物上** |
| P-352 的成员门 | **凡是不跑在产物上的 shell 成员，都有书面理由** |

合起来：**「产物是不是这个检查的对象」这件事，不再有未回答的条目。**

## 5. 边界

- **排除表里只有「理由」，没有「复查日期」**：`shell-visibility` 将来若改成也支持产物，**这张表不会
  提醒任何人来更新它**——它只会继续写着「不测产物」，而那时它是旧的。（对比：P-332 给 known failure
  加了到期日，这里没有做。）
- **只覆盖 `component == "shell"`**：其它组件的成员（`vault`、`gateway`、`ai-runtime` …）**没有做
  同样的分类**，也没有被要求。
- **这道门不判断理由是否成立**：只要写了字就通过。**一条说得通但已经过时的理由会一直通过。**
- **`shell-visibility` 没有改造**：让它能指向产物是一个独立决定（它量的东西本来不是 Core）。
- **依然是零 Provider、没有安装包、没有签名、没有干净机。**