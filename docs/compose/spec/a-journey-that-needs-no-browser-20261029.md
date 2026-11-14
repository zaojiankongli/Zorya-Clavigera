---
feature: Core 的 skills 半边搬进自己的旅程——一条不需要浏览器的契约旅程
status: done；含三次失败的建设过程
updated: 2026-10-29
---

# P-358 `ui.e2e` 少了一段，多了一条更快也更严的旅程

## 1. 起点：我上一轮自己写下的警告

P-357 的边界：

> **`ui.e2e.mjs` 又长了一步**：这条旅程已经承担了很多互不相关的检查（日记、技能、求助…），**它正在变成
> 「什么都验一点」的旅程，下一次再加东西前应该考虑分成多片。**

而同一片又写着：**skills 只覆盖了「读」的两个命令**，`skill.enable` / `skill.disable` /
`skill.competence` 仍未在任何旅程里被真实 Core 调用。

**这两条放在一起给出唯一合理的下一步**：不是在 `ui.e2e` 里再加，而是给它一个自己的家。

## 2. 一条不需要浏览器的旅程

新文件 `shell/e2e/core-skills.e2e.mjs`：起一个真 Core（`coreTarget.mjs`，所以能用
`SORA_E2E_CORE_EXE` 指向产物）、连真 WebSocket、跑协议。**没有 vite、没有 playwright、没有页面。**

理由写在文件头：**这些是协议契约，加一个页面只会增加「因为别的原因失败」的方式。**

五条断言，全部来自单测里已经写明的契约：

| 命令 | 期望 |
|---|---|
| `skill.list` | `skill.state` + `capabilities` 数组 |
| `skill.explain` 未知 id `tea` | **`skill.limit`**，`reason=unknown_skill`，`can_claim=false` |
| `skill.explain` 畸形 id `../escape` | **`error`**（畸形是输入错误，不能长得像答案）|
| `skill.explain` 缺 id | **`error`** |
| `skill.competence` 未知 id | `skill.competence.state` |

（比 P-357 塞进 `ui.e2e` 的那两条**更严**：那边只断言「不是 error」，这边断言了**是哪个事件、哪个原因**。）

## 3. 建它的过程中连红三次，每次都不是契约问题

**① 秒失败：`timeout waiting for core READY`。** 我先用 `mkdtempSync` 建了数据目录——**`ui.e2e.mjs` 的注释
早就写着「预留但不要创建：Core 自己 bootstrap 数据根，预先存在的目录会拒绝它建文件」**。

**② 还是 READY 超时。** 去掉预创建后仍然失败，**而当时我只有「timeout」一个词**。加上 stderr 捕获后真相
立刻出现：

```
PermissionError: [WinError 5] 拒绝访问。: 'C:\Users\…\AppData\Local\Temp\sora-core-skills-…'
```

**同一份 `ui.e2e.mjs` 的注释也写着**：「用仓库下的路径，不用 `%TEMP%`——这台机器上 Core 子进程写不了
`%TEMP%`」。两条我「已经读过」的注释，我一条都没照做。

**③ 全部 PASS 却 exit 1。** `CORE_SKILLS_E2E_OK` 打印了，然后 `rmSync` 抛 `EPERM`——Windows 还握着数据根的
句柄。**清理失败不是契约失败**：改成重试 + 失败只警告，不让一次清理把绿变红。

## 4. 接进门

- 包装器 `core/scripts/e2e_core_skills.py`（标记 `CORE_SKILLS_E2E_OK`，无 `node_modules` 时诚实跳过）；
- 注册为 perf 成员 `shell-core-skills-e2e`（`long_running=False`，**6.3 s**，所以 `--quick` 也会跑）；
- **加进打包旅程** `JOURNEYS`——P-351 那道门会强制这一点（它 import 了 `coreTarget.mjs`）；
- **把 19 行从 `ui.e2e.mjs` 里撤回**。

## 5. 实测

```
$ uv run python scripts/perf_all.py --only shell-core-skills-e2e
[  ok  ] e2e_core_skills.py  core's skills contract over the real websocket, no browser  (6.3s)
PERF_ALL_OK

$ uv run python scripts/e2e_ui.py
shell ui e2e passed 32 step(s)        # 33 -> 32：撤回了 P-357 塞进去的那一段
SHELL_UI_E2E_OK
```

目录测试 30 passed（成员数 **47 → 48**，且 shell 成员顺序按注册表真实位置固定）。

## 6. 边界

- **`skill.enable` / `skill.disable` 仍然没有契约测试**：我不知道它们对未知 id 的期望形状，**没有猜**。
  这一片把「读」那半边搬全并加固，**写那半边仍然空着**。
- **这条旅程只测协议，不测面板**：`_skills-panel.e2e.mjs` 仍然打桩，**面板与真实 Core 的连接方式仍然
  没有端到端证明**（面板读的是 `skills.status` 一类的桥调用，而桥是真 Tauri 才有的）。
- **它 6.3 s 就进了 `--quick`**：`perf_all --quick` 从 19 个成员变成 20 个，成本可忽略。
- **`ui.e2e` 仍然是那条「什么都验一点」的旅程**：这一片只撤回了它最新的一段，**没有做真正的切分**。
- 没有安装包/签名/干净机/真模型。