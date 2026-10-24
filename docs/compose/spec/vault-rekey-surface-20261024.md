---
feature: vault-rekey-surface
status: 已实现并复测（P-148，保险库那一条线）
updated: 2026-10-24
---

# P-148：换密码——能力在，入口也要在

## 1. 缺的是什么

`vault.rekey` 早就在 IPC 上 ✓，`tests/test_vault_rekey_ipc.py` 证明了它真的换 ✓（旧密码失效 ✓、
wrap 版本前进 ✓、sealed 时先解锁 ✓、空密码拒绝 ✓）——但**没有任何界面调用它** ✗：一个人没办法换
自己保险库的密码 ✗。同一族「命令可达但用户点不到」✓（P-142 / P-146 / P-147 ✓）。

## 2. 这一片做了什么

只补入口 ✓，**只对隐私保险库** ✓（`mode === "privacy"` ✓）：

- 便捷保险库上同一个调用会把 VMK 重新包到密码下并**切换模式** ✓（以后每次启动都要密码 ✓）——
  那是一种**后果不同**的动作 ✓，需要单独设计文案 ✓，不塞进这里 ✗；
- **锁着时要现在的密码** ✓、**解锁时不要** ✓：Core 只在 sealed 时才用 `current_password` ✓，
  问一个它不会核对的密码是**表演** ✗；
- 两次新密码必须一致 ✓、空的拒绝 ✓（本地形状检查 ✓）；**Core 的拒绝句子照原样显示** ✓；
- **文案在点击之前**就说清「忘了新密码就打不开、没有找回、数据不会重新加密」✓——安全界面的句子
  必须在前 ✓，不能点完再说 ✗；
- 成功后显示**新的密钥版本** ✓（来自 `vault.state` 的 `key_version` ✓，不是自己编的 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_vault_rekey_surface.py ../tests/test_shell_command_names.py -q
8 passed          # 入口 + 命令 / 只对 privacy / 密码只在 Core 会核对时要 / 后果在前 / 版本来自回复

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过

$ cd core && uv run python scripts/e2e_ui.py
shell ui e2e passed 20 step(s) / SHELL_UI_E2E_OK   # 设置页整页仍无页错误（保险库面板在其中）
```

**负对照**：把命令名改成 `vault.rotate` ✓ → 两条红 ✓（面板那条 + `test_shell_command_names` ✓）；
改回后 8 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有在真浏览器里换过一次密码** ✗：`vault-privacy.e2e.mjs` 不在常规门里 ✓，这一片也没有把它拉进来 ✓；
  Core 侧的行为由既有 IPC 测试证明 ✓，**壳这一侧只证明接线与文案** ✓；
- **便捷保险库转隐私保险库没有入口** ✓（那是一次模式切换 ✓，`mode` 会从 convenience 变 privacy ✓，
  文案与后果要单独设计 ✓）；
- **没有「忘记密码」路径** ✓ —— 那正是文案说的「没有找回」✓（不是缺陷 ✓，是设计 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 能力：`core/src/sora/application/vault_service.py`（`rekey` ✓）、
  `core/src/sora/continuity/vault.py`（`rekey_password` ✓）、`tests/test_vault_rekey_ipc.py` ✓
- 存根：`shell/src/components/VaultPanel.vue`（`vault-rekey` 段 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-148
