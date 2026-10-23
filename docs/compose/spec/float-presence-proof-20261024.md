---
feature: float-presence-proof
status: 已实现并复测（P-138，presence 那一条线）
updated: 2026-10-24
---

# P-138：浮窗的在场心跳也有旅程证明

## 1. 缺的是什么

P-137 给在场信号补了读面 ✓，并在**主窗**的旅程里证明「`main` 真的报过」✓。但当时就写下了
一条边界 ✗：**浮窗的 `float` 心跳没有被任何旅程断言** ✗。

两个窗口各报各的 ✓（`useCompanion(surface)` ✓，同一份 store 里按窗口记 ✓），所以**只测主窗
是不够的** ✓：如果浮窗那半个心跳坏了（名字传错、composable 没挂载、可见性判断写反），
主窗的旅程**照样全绿** ✗。

## 2. 这一片做了什么

- `shell/e2e/float.e2e.mjs` 加一个**第二条 WebSocket** 的 `callCore` ✓（与 `ui.e2e.mjs` 同一形状 ✓），
  在「输入框可达」之后读 `presence.status` ✓；
- 断言 `windows` 里**有 `float`** ✓，否则失败并打印实际列表 ✓；
- 回归测试从「ui 旅程有 `presence.status`」扩成「**两条旅程**各自读回、且各自断言自己的窗口」✓
  （`ui` → `"main"` ✓、`float` → `"float"` ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_screen_presence.py -q
11 passed

$ cd core && uv run python scripts/e2e_float.py
PASS  the float window reports screen presence to the real Core
float e2e passed 6 step(s) / SHELL_FLOAT_E2E_OK   (5 -> 6)

$ cd shell && pnpm lint && pnpm build
exit=0            # 22 bundle
```

**负对照（实跑，不是构造的）**：把 `FloatApp` 的 `useCompanion("float")` 改成 `useCompanion("main")`
（窗口名传错）→ 旅程报 **`the float window never reported presence: ['main']`** ✓、`e2e` exit 1 ✓；
改回后 6 步全过 ✓。也就是说：这一步**真的能抓住**「浮窗心跳坏了但主窗还绿」这件事 ✓。

## 4. 边界（这一片**没有**证明的）

- **只证明「浮窗至少报过一次」** ✓：没证明它在**隐藏/最小化**时停止上报 ✓（那是 store 的
  单元测试覆盖的规则 ✓），也没有在旅程里等第二次心跳 ✓；
- **没有证明两个窗口同时在场时取最大值** ✓（单元测试覆盖 ✓）；
- **`continuous_minutes` 仍不判具体值** ✓；
- **没做真机目视** ✗。

## 5. 来源

- 承接：`docs/compose/spec/screen-presence-20261024.md`（P-134：**信号与 store** ✓）、
  `docs/compose/spec/presence-read-and-proof-20261024.md`（P-137：**读面 + 主窗证明** ✓，
  边界写着「浮窗心跳未断言」✓）
- 存根：`shell/e2e/float.e2e.mjs`（第 2b 步 ✓）、`tests/test_screen_presence.py`（两条旅程 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-138