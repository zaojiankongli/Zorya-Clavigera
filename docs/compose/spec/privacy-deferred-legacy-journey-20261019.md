---
feature: privacy-deferred-legacy-journey
status: 已实现并经真跑（写这一片时 sealed 14 步 + legacy-deferred 6 步；2026-11-15 复跑为 sealed 16 步 + legacy-deferred 6 步，两个机器标记都出现）
updated: 2026-10-19
baseline: HEAD ed58ee8 + 本片改动
---

# 把「deferred 通知」这条失去的覆盖补回来（SORA_SEALED_BOOT=0 的 dedicated journey）

## 1. 补的是什么

2026-10-19 的 S4 把 `shell/e2e/vault-privacy.e2e.mjs` 从 11 步重写成 14 步：
sealed 路径会在**同一次启动内**消费暂存的转换，于是「在仍封印的库上渲染 deferred 通知」
（旧 Phase B 的 `deferred === 1`）在这个形状里**不可达**，被删掉了。
替换断言只写「解锁后 failed 与 deferred 两个 count 都为 0」——
**deferred 通知本身从此没有任何行为断言**，这正是 red-suite 文档 §5.1 如实记下的缺口。

本片把这条覆盖补回：给 journey 加一个**显式的旧路径模式**
（`PRIVACY_DEFERRED_LEGACY=1` → Core 以 `SORA_SEALED_BOOT=0` 启动），
在**同一份 journey 源文件**里跑第二条分支。

## 2. 机制（为什么这个形状能渲染 deferred）

`SORA_SEALED_BOOT=0` 时启动不等待解锁：`finish_store` → `apply_pending_conversion(paths, _db_key())`，
此时 `_db_key()` 为空（VaultService 在 engine 之后才建），于是
`store/backup.py` 写入 `{"converted": false, "deferred": true, ...}` 并**保留 marker**。
面板读到 `last_conversion.deferred === true` → 渲染 `data-testid="vault-convert-deferred"`；
`lastConversionFailed` 因 `last.deferred !== true` 而不渲染失败通知。

## 3. 断言（全部真渲染，不是读源码）

legacy 分支（6 步）：

1. `the legacy path starts without the unlock screen` —— `vault-unlock-screen` count = 0；
2. `the legacy start renders the deferred notice` —— deferred count **= 1**；
3. `a legacy deferral is not ALSO reported as a failure` —— failed **= 0** 且 deferred = 1；
4. `the database stays plaintext while the request defers` —— 数据库行含「未加密」；
5. `no uncaught page errors`；
6. `VAULT_PRIVACY_LEGACY_E2E_OK` 机器标记。

runner（`core/scripts/e2e_vault_privacy.py`）现在一次跑**两个模式**并要求两个标记：
`sealed` → `VAULT_PRIVACY_E2E_OK`；`legacy-deferred` → `VAULT_PRIVACY_LEGACY_E2E_OK`。
任一模式 0 个 PASS 行都拒绝计为通过（沿用原纪律）。

## 4. 真跑读数（2026-10-19，本机）

```text
--- mode: sealed ---
  ... 14 PASS ...
VAULT_PRIVACY_E2E_OK
sealed e2e passed 14 step(s)
--- mode: legacy-deferred ---
PASS  the legacy path starts without the unlock screen
PASS  the legacy start renders the deferred notice — deferred=1
PASS  a legacy deferral is not ALSO reported as a failure — failed=0 deferred=1
PASS  the database stays plaintext while the request defers — 数据库 未加密（明文文件）
PASS  no uncaught page errors — []
VAULT_PRIVACY_LEGACY_E2E_OK
legacy-deferred e2e passed 6 step(s)
VAULT_PRIVACY_E2E_OK
```

截图：`dist/vault-privacy-e2e/privacy-vault-legacy-deferred.png`（以及 sealed 的原有截图）。

### 4.1 复跑（2026-11-15）

`uv run python scripts/e2e_vault_privacy.py` 两个模式全过：**sealed 16 步**（原记录 14，
之后又补了两步）、**legacy-deferred 6 步**；两个机器标记 `VAULT_PRIVACY_E2E_OK` 与
`VAULT_PRIVACY_LEGACY_E2E_OK` 都出现。legacy 分支的关键读数与本节一致：
`deferred=1`、`failed=0`、数据库为明文。

## 5. 新增静态栅栏

`tests/test_conversion_entrance_ui.py` 增加一项：journey 必须仍含
`PRIVACY_DEFERRED_LEGACY` / `VAULT_PRIVACY_LEGACY_E2E_OK`，runner 必须两种标记都要求。
理由与上一片那条「旅程删掉断言」的守卫同构：**S4 已经证明过这条断言会被顺手删掉**。

## 6. 诚实边界

- **legacy 是测试专用路径**：开关保留给启动矩阵/拒绝演练；默认产品路径是 sealed。
- 该模式下 Core 仍按 vault mode 报告 `conversion_needs_unlock=true`，所以面板同时渲染
  「下次启动会先请你解锁保险库…」那句；在本模式下它描述的是**默认路径**，
  不是本进程的下次启动。本片只断言 deferred/失败两条，**没有**把这句话改成按开关分叉
  （那需要 Core 知道开关状态，属产品语义改动，未做）。
- **不在任何自动门禁里**：journey 要起 Core + vite + 浏览器，按需运行；
  「没人跑就等于没人验」的代价仍在（与 P-03 同一类）。
- 没有做 S5 崩溃注入（转换中途断电/崩溃）。

## 7. Verification

```powershell
cd core
uv run python scripts/e2e_vault_privacy.py        # 两个模式：14 + 6 步，两个 OK 标记
uv run pytest -q -c pytest.ini ../tests/test_conversion_entrance_ui.py ../tests/test_temp_root.py
uv run ruff check scripts ../tests
```
