---
feature: identity-history-surface
status: 已实现并复测（P-153，身份那一条线；含一个 e2e 抓到的真 bug）
updated: 2026-10-24
---

# P-153：她怎么变成现在这样——身份版本可看、可回退

## 1. 缺的是什么

她的身份是**一版一版**记下来的 ✓（11.9：append-only ✓、drift-linked ✓），`identity.history` /
`identity.revert` 都在 IPC 上 ✓、Core 里带规则 ✓——但**壳里没有任何调用者** ✗：

- 一个人看不见她**怎么**变成现在这样的 ✗；
- 也不能回到某一版 ✗（`revert` 的语义是**追加**一个新版本 ✓，不删历史 ✓）。

## 2. 这一片做了什么

在记忆视图加一节「她怎么变成现在这样」 ✓：

- **读**：`identity.history {limit: 20}` ✓，按 Core 给的顺序（最新在前 ✓）列出「第 N 版 · 时间」+ 立场 ✓ +
  备注 ✓ + 「这一版记过一次变动」✓（**不显示 severity 数值** ✓——那会把它做成分数 ✗）；
- **回退**：两步 ✓（「回到这一版」→「确认回到第 N 版？」✓）→ `identity.revert {target_version}` ✓；
- 回执说清**历史不会删** ✓：「已按第 N 版的内容记下了新的一版（第 M 版）。旧的版本都还在。」✓；
- **最新一版没有回退按钮** ✓（「现在就是这一版。」✓）；
- 空态是一句话 ✓（「还没有记下她对自己的看法。」✓）；
- 进记忆视图时随世界卡一起读 ✓；另有「再看看」按钮 ✓（e2e 用它，因为种子版本是在首读之后才写进去的 ✓）。

## 3. 这一片自己抓到的真 bug

第一版把「这一行在问」和「回退正在发送」用**同一个 `revertingVersion`** ✓。于是第一次点击把它的值设成该行版本 ✓，
第二次点击（确认）走进 `revertIdentity` 的第一行守卫 `revertingVersion !== null` ✓ → **直接 return，什么都没发** ✗。
界面看起来毫无反应 ✓，没有错误 ✓——**只有真浏览器 e2e 能看见** ✗（静态测试当时是绿的 ✓）。修法 ✓：分成
`confirmingVersion`（在问 ✓）与 `revertingVersion`（在发 ✓）两个状态 ✓；确认时先清「在问」再发 ✓。

**第二个 bug** ✓：回执里的版本号读的是 `payload.version` ✓，而 Core 的载荷是 `{reverted: {...}}` ✓——
界面会漏掉「第 M 版」✓。修成 `payload.reverted?.version` ✓。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_identity_history_surface.py ../tests/test_shell_command_names.py -q
9 passed          # 两个命令 + 五个 testid / 两个状态 / 文案 / 回执键 / 当前版无按钮 / 旅程

$ cd core && uv run python scripts/e2e_ui.py
PASS  settings: her identity history can be read and stepped back
shell ui e2e passed 22 step(s) / SHELL_UI_E2E_OK      (21 -> 22)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**两条负对照**：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 状态合并 | 把 ask 判断改回 `revertingVersion !== row.version` | `test_asking_and_sending_are_two_states` 红 ✓ |
| 真浏览器 | 同上的早期版本 | 卡片毫无反应、`rows` 仍是 2、`error` 为 null ✓（就是上面那个 bug ✓）|

## 5. 边界（这一片**没有**证明的）

- **`identity.drift` 没有界面** ✓：版本是靠协议种进去的 ✓（e2e 用第二条 WS ✓）；「她什么时候改了自己的看法」
  这件事**没有人能触发** ✗——那是另一个决定 ✓（漂移应当由她的行为触发 ✓，不该给用户一个「改她身份」的按钮 ✓）；
- **没有对比两版** ✓：`identity.compare` 仍在协议里没人调用 ✓（名字差异/重叠度 ✓）——这一片只做「看」与「回」✓；
- **e2e 只回退到最早一版** ✓，没有试「回退到中间某版」或「回退后再回退」✗；
- **没有真机目视** ✗。

## 6. 来源

- 能力：`core/src/sora/cognition/care_identity.py`（`history` / `revert` ✓，`revert` 的 docstring 写着
  「never deletes history」✓）、`core/src/sora/ipc/handlers/self_model.py` ✓
- 存根：`shell/src/components/SettingsPanel.vue`（`identity-history` 段 ✓）、`shell/e2e/ui.e2e.mjs`（8c 步 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-153
