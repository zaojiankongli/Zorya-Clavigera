---
feature: presence-read-and-proof
status: 已实现并复测（P-137，presence 那一条线）
updated: 2026-10-24
---

# P-137：屏幕在场要有读面，而且 e2e 真的证明它

## 1. 缺的是什么

P-134 加了一个只观测窗口的在场信号 ✓（`presence.report` ✓），但它**只有写没有读** ✗：

- 壳和旅程都**没法证明**一次心跳真的到过 Core ✗——一个悄悄不再上报的壳，看起来和
  「这个人从没打开过窗口」**一模一样** ✗；
- 单元测试只能测 store 本身 ✓，测不到「**真实浏览器 + 真实 Core** 里那条心跳到底发没发」✗。

## 2. 这一片做了什么

- **读面** ✓：新命令 `presence.status` → `presence.state {windows, continuous_minutes, now}` ✓
  （内容只有窗口名与整分钟数 ✓，协议重新生成 ✓、`PROTOCOL_DRIFT_OK` ✓）。
- **真浏览器旅程加一步** ✓：`e2e_ui` 在引导完成后调 `presence.status` ✓，断言 `windows` 里
  有 `main` ✓、`continuous_minutes` 是数字 ✓。

## 3. 这一步当场抓到的真缺陷

第一次跑 `e2e_ui`：**`the main window never reported presence: []`** ✗。

原因不是测试写错 ✓：壳的 `reportPresence()` 在 `onMounted` 里调 ✓，而它先检查 `authed` ✗——
挂载那一刻 socket 还没认证 ✓，于是**第一次上报被跳过** ✗，下一次要等 **60 秒**的定时器 ✗。
一个只开一小会儿的窗口，**永远不会被记进在场** ✗。

修法 ✓：`watch(authed, ok => { if (ok) void reportPresence(); })` ✓——认证一完成就报第一拍 ✓。
改后 `e2e_ui` **20 步全过** ✓（19 → 20，多的就是这一步 ✓）。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_screen_presence.py -q
11 passed         # +2：读命令的 payload（经真实 handler）/ 旅程真的读回它

$ cd core && uv run python scripts/protocol_drift.py
PROTOCOL_DRIFT_OK

$ cd shell && pnpm lint && pnpm exec vue-tsc --noEmit
exit=0

$ cd core && uv run python scripts/e2e_ui.py
shell ui e2e passed 20 step(s) / SHELL_UI_E2E_OK（真实浏览器 + 真实 Core）
```

**负对照就是这次实跑** ✓：修 `authed` 之前，e2e 报 `the main window never reported presence: []` ✓；
修后 20 步全过 ✓。这不是构造出来的反例，是这一步自己抓到的 ✗。

## 5. 边界（这一片**没有**证明的）

- **只证明「至少一次心跳到了」** ✓：没证明**持续性** ✓（关窗后 Core 是否清掉要看 store 的
  5 分钟过期规则 ✓，由单元测试覆盖 ✓）；
- **`continuous_minutes` 在 e2e 里不判具体值** ✓（真实旅程里它必然很小 ✓，断言一个数字只会
  制造假精确 ✗）；
- **浮窗的 `float` 心跳没在旅程里断言** ✗（`e2e_float` 不会去读 Core 的在场 ✓）；
- **没做真机目视** ✗。

## 6. 来源

- 承接：`docs/compose/spec/screen-presence-20261024.md`（P-134：**信号与 store** ✓）
- 存根：`core/src/sora/ipc/handlers/life.py`（`presence_status` ✓）、
  `shell/e2e/ui.e2e.mjs`（第 3b 步 ✓）、`shell/src/composables/useCompanion.ts`
  （认证完成即报第一拍 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-137