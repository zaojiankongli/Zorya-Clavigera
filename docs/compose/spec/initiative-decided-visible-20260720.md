---
feature: initiative-decided-visible
status: 已修——采纳/忽略一个提议之后，那条提议不再凭空消失；面板留下「已采纳 / 先不」
updated: 2026-07-20
baseline: HEAD e739aab + 本片改动
sources: core/src/sora/application/life.py（list_decided）；core/src/sora/ipc/handlers/autonomy.py（initiative.state 带 decided）；shell 侧 compose + panel
---

# 提议处理完要留痕（P-27）

## 1. 缺的是什么

主动提议的处理路径：Core 里有 `initiative_candidates` 表，状态从 `proposed` 变成
`accepted`/`rejected`；壳里点「接受」或「×」都**真的记下来了**。

但 `list_proposed()` **只返回 `proposed` 的行** → 你一决定，那条提议**从面板里消失**，界面上什么都不留。

这是和上一轮「做完了把目标吞掉」**同一类缺陷**：一个动作发生了，却没有任何痕迹。用户视角是
「我刚点的那个提议，到底算不算数？」。

## 2. 这一片做了什么

- **Core**：`InitiativeStore.list_decided()` 读回最近处理过的提议（`accepted`/`rejected`，带原文与
  状态）；`initiative.list` 的应答里同时带上 `candidates` 与 `decided`。存储层是记录，窗口只是读者。
- **壳**：`useCompanion` 多存一份 `initiativeDecided`；决定之后**重新读列表**（而不是本地把行删掉）——
  本地删行会让面板连「你回答过什么」都没有。
- **面板**：下面多一段「最近处理过」，每条标一个词：**已采纳** / **先不**（是词，不是颜色）。
- 原来「没有待处理提议」的空态，现在只在**既没有待处理、也没有处理过**时出现。

## 3. 诚实边界

- **没有浏览器旅程**渲染这一段：要在旅程里造出一个「主动提议」需要自治层真的产出一个候选（真实停滞的
  下一步 + 闸门放行），那是异步调度里的事，本轮没搭。Core 侧有行为测试（存储 + 列表），壳侧是静态断言。
- 提议被**采纳之后她做了什么**（那一步跑起来、产出了什么）仍然在**共同项目**面板里，不在提议面板；
  把两者接起来是另一片。

## 4. Verification

```text
uv run pytest -q -o asyncio_mode=auto ../tests/test_initiative_decided_store.py     # 2 passed（Core 行为）
uv run pytest -q -o asyncio_mode=auto ../tests/test_initiative_decided_visible.py  # 4 passed（壳侧静态）

全量 pytest 读数见 `progress-consolidation-20261019.md` §1.6。
