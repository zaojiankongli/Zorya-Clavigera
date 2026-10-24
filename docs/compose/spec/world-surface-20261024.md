---
feature: world-surface
status: 已实现并复测（P-149，她认识的世界）
updated: 2026-10-24
---

# P-149：她认识的世界，也要能看见

## 1. 缺的是什么

`world.interest.list` 与 `world.claim.list` 早就在 IPC 上 ✓、Core 里也有写入路径 ✓
（`world_learning` 的 interests / claims ✓），但**没有任何界面调用它们** ✗：

- 她在关心什么 ✗、她以为世界是怎样的 ✗，都看不见 ✓；
- 更麻烦的是 **claims 带来源与把握** ✓（`source_kind` / `confidence` / `valid_until` ✓）——
  一个不能看的判断，**也无法被纠正** ✗。

## 2. 这一片做了什么

一个**只读**的面 ✓，放在记忆视图里 ✓（两者回答的都是「她以为她知道的」✓）：

- 「她在关心的事」 ✓ 与「她以为的世界」 ✓ 两半 ✓；
- 每条 claim 显示**来源的词** ✓（user → 你告诉她的 ✓、system → 系统给的 ✓、inferred → 她自己
  推断的 ✓、别的**原样显示** ✓）、**把握百分比** ✓、**有效期** ✓（有的话 ✓）；
- **空的就说空** ✓（「她还没记下关心什么」✓、「她还没记下关于世界的判断」✓）——
  不是「加载中」✗，也不是编一条 ✗；
- 第一次进记忆视图时才读 ✓（不在启动时多打两个读 ✓）；读失败显示错误句子 ✓，不假装有数据 ✗。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_world_surface.py ../tests/test_shell_command_names.py -q
7 passed          # 两个命令 + 三个 testid / 来源词与回落 / 把握与有效期 / 空态是句子 / 旅程断言

$ cd core && uv run python scripts/e2e_ui.py
PASS  settings: the world card shows what she thinks she knows
shell ui e2e passed 21 step(s) / SHELL_UI_E2E_OK      (20 -> 21)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把 `world.claim.list` 改成 `world.claims` ✓ → 两条红 ✓（面板那条 + `test_shell_command_names` ✓）；
改回后 7 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **只读** ✗：没有「这条判断不对」的纠正入口 ✓（那需要 Core 的写入/失效命令 ✓，`world.claim` 只有读 ✓）——
  这一片让判断**可见** ✓，不可纠正 ✗；
- **e2e 只看到空态** ✓（新的数据根没有 interests/claims ✓）：有内容的渲染只有静态测试 ✓，
  **没有在浏览器里看过一条真 claim** ✗；
- **有效期只显示，不解释** ✓（过期由 Core 的 `expire_old_claims` 处理 ✓，面板不判定 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 命令与数据：`core/src/sora/ipc/handlers/inner.py`（两个读 ✓）、
  `core/src/sora/cognition/world_learning.py`（interests / claims 形状 ✓）
- 存根：`shell/src/components/SettingsPanel.vue`（`world-card` 段 ✓）、`shell/e2e/ui.e2e.mjs`（8b 步 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-149
