---
feature: privacy-vault-ui-render-verified
status: 2 claims verified by real render; 1 NEW contradiction found and fixed; 7-step journey
updated: 2026-10-18
baseline: 未提交工作树
---

# 真的渲染了一次隐私保险库的面板——发现同一个事件被当成"失败"和"延后"各说了一遍

## 1. 起因：两条挂了两轮没验的断言

`privacy mode` 下面板到底显示什么，我**推理过两次、验证过零次**：

- §6.173 起就断言"隐私模式下会显示 deferred 提示"；
- §6.171 起就断言"隐私模式下不给转换按钮"。

两条都依赖**一段 `v-if / v-else-if` 链**。
**读一段链，和把它渲染出来，是两件事**——本仓库里"读代码得出的结论"已经错过好几次。

## 2. 为什么值得为它写一个真浏览器旅程

shell 里**没有组件测试框架**（`package.json` 无 vitest，无 `*.spec.ts`），
所以"真渲染"只有 Playwright 一条路。
于是新增 `shell/e2e/vault-privacy.e2e.mjs` + 运行器 `core/scripts/e2e_vault_privacy.py`：
**真 Core + 真隐私保险库 + 真浏览器**，数据由 Python 预先建好（隐私保险库意味着引导已完成）。

**旅程自己也踩了坑，值得记**：第一版点了 **数据与工具**，然后**整个保险库面板都找不到**——
面板在 **隐私与保险库** 下面。（`ui.e2e.mjs` 第 290 行本来就点对了，是我抄错了分类。）
第二版又在"三个可能出现的 testid"上 `waitFor`——**这样分不清"面板没渲染"和"面板选了另一行"**，
于是改成先等稳定的 `vault-panel` 锚点，再**把页面上的 testid 打出来**看。
**这两步都不是推理能替代的。**

## 3. 渲染结果：两条断言都成立

```text
PASS  privacy + staged conversion shows the deferred notice — deferred=1
PASS  no conversion button is offered for a privacy vault — button=0
PASS  the panel does not show the plain 'staged for next start' line — staged=0
PASS  the notice names the privacy vault and avoids the wrong remedy
PASS  no uncaught page errors
```

面板原文（截图 `dist/vault-privacy-e2e/privacy-vault-panel.png`）：

> 已记录，但上次启动时无法完成：启动阶段拿不到数据库密钥。隐私保险库在启动时是锁定的，
> 而解锁只对当前这次会话有效——下次启动仍然拿不到钥匙。**免密（便利）保险库没有这个问题。**

**顺带证实了 §6.179 里那条我一直标"未验证"的推断**：
隐私模式下面板**确实**显示 deferred 提示——因为它每次启动都会写一条 deferred 结果。
**那条推断成立，现在有渲染证据。**

## 4. 但截图暴露了一个我自己造的矛盾（本轮最重要的发现）

第一版截图里，**同一个事件被显示了两遍**：

> **上次转换未能完成: no database key available at startup (the vault is sealed)。重试将再次安排在下次启动时进行。**
> 已记录，但上次启动时无法完成：…

**一遍说"失败了，重试还会排到下次启动"，另一遍说"已记录，什么都没尝试"。**

**根因**：`lastConversionFailed` 只判断 `converted === false`——
而这个条件对"**试过但坏了**"和"**根本没试（没钥匙）**"**同样为真**。
我早在 §6.170 就写下"**deferred ≠ failed**"，**而且给 Core 的记录加了 `deferred` 字段**，
**但面板那个 computed 没有用它**。规则在 Core 侧落实了，在 UI 侧漏了。

**修法**：`last.converted === false && last.deferred !== true`。

**这个发现只可能来自"看一眼渲染结果"**——代码读起来是对的，
两条断言各自也都能通过，**是截图让矛盾显形**。
这正是"机器质检不等于艺术/可用性验收"的意思。

修完再渲染：只剩那一条 deferred 提示，`failed=0`。

## 5. 测试与变异

- 旅程新增断言 `a deferral is not ALSO reported as a failure`（`failed === 0`）
  —— **就是能抓住上面那个矛盾的那条**；
- `test_a_deferral_is_not_also_reported_as_a_failure`（静态）：`lastConversionFailed`
  必须含 `last.deferred`；
- `test_the_journey_that_found_it_still_asserts_it`：断言旅程**保留**了那条断言，
  防止有人"整理"时删掉它（删掉后矛盾可以无声回来）。

```text
MUT1 改回 converted === false        -> killed by [deferral_is_not_also_reported…]
MUT2 删掉旅程里那条断言              -> killed by [journey_that_found_it_still_asserts_it]
```

## 6. 旅程的两个工程细节（都是踩出来的）

- **退出**：第一版打完全部 PASS 后**永不退出**——`pnpm dev` 把 vite 当子进程，
  `proc.kill()` 在 Windows 上**杀不到孙进程**，vite 活着就拖着 node 的事件循环。
  改成 `taskkill /T /F` 杀整棵树 + **显式 `process.exit`**
  （AGENTS.md 的"门自己不能有'永不返回'这个失败方式"）。**现在 9 秒跑完。**
- **清理**：本次运行的数据根自己删掉。`output/e2e-scratch/` 里已经堆了**几百个**
  历史旅程目录（`memory-*`/`appearance-*`/`life-project-*`…），
  新旅程没有理由再往里加。

## 7. 未做与边界（重要）

- **旅程不在常规门禁里**：`perf_all.py` 的组件表在 `src/sora/performance.py`——
  **那是并发写入者的地盘**，而且这个旅程要起 Core + vite。故**按需运行**：
  `uv run python scripts/e2e_vault_privacy.py`。**没人跑就等于没人验。**
- **只覆盖了隐私分支**：便利分支的渲染由 `ui.e2e.mjs` 覆盖（第 3 节、§6.180）。
- **核心缺陷仍未修**：隐私保险库的转换**依然永远不落**——本轮只让**显示**正确。
  修法（解锁后停 engine → 转换 → 重建 engine）**未设计未实现**。
- **Core 的错误文案仍是未翻译的英文**：
  截图里 "no database key available at startup (the vault is sealed)" 直接显示给中文用户
  ——**这条早已记录，本轮再次在渲染里看到，仍未处理**。
- **`failed` 那条文案现在是死路**：修好之后，隐私模式下再也走不到它
  （deferred 会拦住）。真实失败路径的渲染**没有单独验证过**。
- **`conversion_supported` 只看 mode**（§6.180 遗留）；跨用户/换机 DPAPI 解不开时报告偏乐观，
  未测量。
- 其他开放项不变（真断电、跨机恢复、GiB 规模、`keep_days` 未接 IPC 等）。
