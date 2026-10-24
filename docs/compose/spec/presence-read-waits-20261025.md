---
feature: presence-read-waits
status: 已实现并复测（P-169：presence 的读要等心跳；全量 perf 39/39 全绿）
updated: 2026-10-25
---

# P-169：presence 的读要**等**心跳

## 1. 缺的是什么

全量 `perf_all` 里 `shell-float-e2e` 红过一次：

    Error: the float window never reported presence: []

而同一套门里它前后几轮都是绿的（4.1s / 6.7s；这次 3.5s）。根因**不是产品缺陷**：窗口在鉴权后
**异步**上报 presence，而断言是「布局检查完**立刻读一次**」——机器一忙，读就发生在第一次上报
落地之前。

同一个形状 `ui.e2e.mjs` 也有（主窗那一条），只是它读得更早、更容易在心跳之前，一直没撞上。

## 2. 这一片做了什么

- 两个旅程都改成**轮询到出现为止**（15 秒上限），**断言本身不变**——超时仍按「没上报」失败；
- `float` 的 `waitForPresence` 拿**显式传入**的连接信息：它定义在 `try` 之外，闭包 `host/port/token`
  会 `ReferenceError`——**第一次改就是这样挂的，真跑才发现**（静态检查看不出作用域）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_presence_read_waits.py -q
    3 passed          # 两个旅程都等 / 断言仍在 / 不再有一读就断言的形状

    $ cd core && uv run python scripts/e2e_float.py
    float e2e passed 6 step(s) / SHELL_FLOAT_E2E_OK

    $ cd core && uv run python scripts/e2e_ui.py
    shell ui e2e passed 24 step(s) / SHELL_UI_E2E_OK

    $ cd core && uv run python scripts/perf_all.py
    ran 39 step(s) in 465.2s
    PERF_ALL_OK          # 39/39 ok，无 SKIP、无 STALE（P-168 留下的那个缺口关掉）

**负对照**（这次做对了）：把断言改成要求一个**永不上报**的窗口名 →
`Error: the float window never reported presence: ["float"]`，旅程失败 ✓；还原后 6 步全过。
（第一次的负对照只改了**等待的窗口名**、没改**断言**，于是等待超时后仍由断言检查 `float`，
自然通过——**控制本身无效**。这是本会话第二次踩同一个坑：改的是「等」，验的是「断言」。）

## 4. 边界（这一片**没有**证明的）

- **没有统计证据**：轮询能让竞态消失，是「本次全量 39/39 绿」这一个观测 + 明确机理，**不是**「连跑
  N 次都不红」；
- **没测慢机器**：15 秒上限是拍的，没有在负载下量过心跳最长要多久；
- **产品行为没变**：这一片只改测试的读法，presence 的上报时机（鉴权后异步）原样不动——
  如果真人遇到「刚开窗那几秒 diag 里没有主窗」，那是**产品**问题，本片不修也不声称修了。