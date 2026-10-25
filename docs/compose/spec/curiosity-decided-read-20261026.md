---
feature: curiosity-decided-read
status: 已实现并复测（P-213：队列的另一半——她问过的、她先不问的，现在看得见）
updated: 2026-10-26
---

# P-213：队列的另一半

## 1. 缺的是什么

P-203 只把 `open` 那一半显示出来：**决定过的两类在界面上完全不存在**。而它们恰恰是「这件事我和你说过」的
记录——**只显示还在排队的，等于把对话的一半藏起来**。

## 2. 这一片做了什么

- **`curiosity.list` 一并返回最近 10 条已决定的行**（`status` + `decided_at`）——没有新命令，账本不动；
- **面板**在「她想知道的事」下面列出它们：**问过了** / **先不问** + 原话 + 时间；
- 打开面板时随其它读一起刷新（与 P-207 的 sweep 行同一块）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_decided_read.py -q
    3 passed          # 已决定的两类都回来且带时间 / 决定就是把一条从 open 搬到 decided / 面板列出决定

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_queue.py ../tests/test_curiosity_sweep_surface.py ../tests/test_curiosity_decided_read.py -q
    12 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 边界（这一片**没有**证明的）

- **只回最近 10 条**：更早的决定在界面上不存在，而且**没有任何「还有 N 条」**（P-189 的规矩在这里还没落地）；
- **没有在浏览器里看过这个列表**：旅程只覆盖了 `open` 那一半；
- **没有撤销**：一条 `dropped` 不能在界面上变回 `open`（只能重新产生一条新的问题）；
- **`dropped` 的永不再问（P-205）与这里的可见性无关**：它们能看见，但不会再被问；
- 移动端与视觉没做。