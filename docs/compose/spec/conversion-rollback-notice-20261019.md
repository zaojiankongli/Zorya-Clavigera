---
feature: conversion-rollback-notice
status: 已实现并真渲染（sealed 旅程 16 步；legacy 6 步）；**已被 P-02 决定收窄为「残留提示」**（正常转换不再留归档，见 conversion-rollback-archive-removal-20261019.md）
updated: 2026-10-19
baseline: HEAD adf7714 + 本片改动
---

# P-02 选项 A：把「明文回滚副本」说给用户听（只告知，不改数据）

> **2026-10-19 后续（P-02 已拍板）**：主方案选了 B1 短生命周期——归档在 swap 成功后立即删除，
> 崩溃残留下次启动清扫。因此本片描述的提示现在只在**残留未清**时渲染（正常转换后
> `conversion_rollback.exists` 恒为 false）。文案已改为「转换成功后会立即删除它；看到这条说明
> 删除尚未完成」。实现记录见 `conversion-rollback-archive-removal-20261019.md`。

## 1. 背景

[conversion-rollback-archive-decision-20261019.md](conversion-rollback-archive-decision-20261019.md)
实测：转换成功后磁盘上留着一份 **1,015,808 B 的明文整库**（无钥匙可读 237 张表），
shell 全仓 0 处提及。四路选择（A 告知 / B1 删除 / B2 加密 / C 纳入保险库）里，
A 是工程建议的最小可独立落地项：**不改变任何数据与转换结果，只消除「默默失效」**。

本片实现 A。B/C 仍是产品决定，**没有**删除、加密或迁移任何归档。

## 2. 实现

### Core（payload 加字段，始终存在）

`ipc/handlers/continuity.py` 新增纯函数 `conversion_rollback_status(paths)`：

```python
{"exists": bool, "bytes": int | None, "relative_path": "conversion-rollback/state.db" | None}
```

- 无归档时也返回对象（`exists:false`）——字段消失与「Core 忘了发」不可区分的规则，
  与 `startup_blocked` / `db_encrypted` 一致；
- `relative_path` 由常量拼出，**不含用户绝对路径**（payload 会被渲染与截图）；
- 在 `vault.status` 里 `payload["conversion_rollback"] = ...`。

### Shell（VaultPanel 提示）

- `VaultStatus` 增加 `conversion_rollback` 字段；
- `rollbackArchiveSize` 把字节格式化成 B/KB/MB；
- 新增 `data-testid="vault-conversion-rollback-notice"` 提示：
  「磁盘上还保留着一份转换前的未加密回滚副本（<大小>，位于 conversion-rollback/<db>）。
  它不受保险库保护，转换成功后仍然存在；若不再需要回退，可在文件管理器中手动删除。」
- **没有删除按钮**：删除是选项 B1，属产品决定。静态测试断言
  `vault-conversion-rollback-delete` 不存在。

## 3. 真渲染读数

`e2e_vault_privacy.py`（真 Core + 真隐私库 + 真浏览器）：

```text
--- mode: sealed ---
  PASS  no rollback notice before any conversion has run          <- 负对照
  PASS  the panel reports the database as encrypted after the unlock
  PASS  the panel tells the user a plaintext rollback copy exists — 磁盘上还保留着一份转换前的
        未加密回滚副本（996 …，位于 conversion-rollback/…）
  ...
  sealed e2e passed 16 step(s)  （原 14 + 2）
--- mode: legacy-deferred ---
  legacy-deferred e2e passed 6 step(s)
VAULT_PRIVACY_E2E_OK
```

负对照很重要：转换前（sealed、仅暂存）通知必须**不在**，否则「无条件渲染」也会通过。

## 4. 静态/单测

`tests/test_conversion_rollback_notice.py`（4 项）：

- 无归档 → `{"exists": false, ...}`（不是缺字段）；
- 有归档 → size 正确、`relative_path` 不含绝对路径；
- 面板有 testid 与「未加密回滚副本」文案、**没有**删除入口；handler 必写 payload 字段；
- 旅程同时断言「渲染出来」与「转换前不存在」两步。

## 5. 诚实边界

- **只告知**：明文副本仍在磁盘上、仍不受保险库保护。B（删除/加密）或 C（纳入保险库）
  未做；决策草案里 A 只是「不阻塞后续」的第一步。
- 提示里的路径是**相对路径**；用户需要自己定位到数据根下的 `backups/conversion-rollback/`。
- 没有做「打开文件夹」「一键删除」等操作入口（B1/B2 的 UI）。
- 归档大小以 `stat` 为准；同一次面板刷新内不追踪变化（刷新即重读）。
- 转换失败/延后时不产生归档，不会出现提示（正确）。

## 6. Verification

```powershell
cd core
uv run python scripts/e2e_vault_privacy.py        # sealed 16 + legacy 6，两标记
uv run pytest -q -c pytest.ini ../tests/test_conversion_rollback_notice.py ../tests/test_conversion_entrance_ui.py
cd ../shell; pnpm build                            # vue-tsc + vite，exit 0
```
