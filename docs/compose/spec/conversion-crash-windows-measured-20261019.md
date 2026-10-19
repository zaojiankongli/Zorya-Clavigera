---
feature: conversion-crash-windows-measured
status: 已实测（三窗口全部恢复，CONVERSION_CRASH_WINDOWS_OK）；已注册 perf_all 的 vault 组件（quick 也跑）
updated: 2026-10-19
baseline: HEAD 0570312 + 本片改动
---

# 转换的三个崩溃窗口：从「读码推断」变成真实 kill 测试（S5 第一半）

## 1. 补的是什么

`privacy-vault-conversion-design-20261019.md` §4.4 用读码给出三条崩溃结论，U4 明写
「崩溃窗口没有实测」，并把「替换成功、陈旧 sidecar 未删」列为**想不到检测办法**的风险。
本片给转换路径加了**测试专用崩溃挂点**，用真实进程 kill 把三个窗口逐一测掉。

## 2. 机制（测试专用，生产不可触发）

新增 `core/src/sora/store/crash_hook.py`：

- 环境变量 `SORA_CONVERSION_CRASH_AT` 指定挂点；命中时 `os._exit(89)`——
  **不是 raise**（raise 会被转换自己的 `except Exception` 吞成一条"失败记录"，那不是崩溃）；
- 三个挂点：`before-swap`（候选已写、活库未动）、`after-swap`（已替换、sidecar 未删）、
  `after-adopt`（adopt 成功、marker 未消费）；
- **生产不可触发**：变量不在 shell 的 `PROVIDER_ENV_ALLOWLIST` 里，用户配置注入不进来；
  `tests/test_conversion_crash_hooks.py` 同时钉住「不在白名单」「三个调用点顺序正确」
  （`after-swap` 必须在 replace 之后、sidecar 删除之前）。

## 3. 验证脚本与读数

`core/scripts/verify_vault_conversion_crash_windows.py`：
每个窗口 →（a）带挂点启动真 Core，断言崩溃后的磁盘形状；（b）去掉挂点再启动，
断言恢复结果；（c）把 db+sidecar 复制出来用钥匙打开，证明**字节真的可读**
（避免和刚被 taskkill 的进程抢文件锁）。

真跑（2026-10-19，`CONVERSION_CRASH_WINDOWS_OK`）：

| 窗口 | 崩溃后 | 恢复后 |
| --- | --- | --- |
| `before-swap` | db **PLAINTEXT**、marker 在、候选 `state.db.enc-candidate` 在 | READY；marker 消费；db **ENCRYPTED**；outcome `converted=true`；可读 |
| `after-swap` | db **ENCRYPTED**、marker 在、**sidecars 全空** | READY；marker 消费；outcome 成功；可读 |
| `after-adopt` | db **ENCRYPTED**、marker 在 | READY；marker 消费；outcome 成功；可读 |

## 4. 更正设计文档的 U4 / R3（这是本片最重要的产出）

设计 §4.4 担心：「替换成功、sidecar 未删」会留下**旧明文库的 -wal**，而下次启动没有流程看它。
**实测：这个状态在转换路径里不存在。** 三个窗口崩溃时 `-wal`/`-shm` 都是 **null**：

- `adopt_converted_database` 在替换**之前**必须先归档，归档前会
  `PRAGMA wal_checkpoint(TRUNCATE)` 并关闭那条连接——WAL 被截断、连接关闭后文件被移除；
- 因此走到 replace 时**根本没有 sidecar 可留**，`after-swap` 的删除循环在转换路径上是 no-op；
- 恢复后看到的 `-wal`（24752 B）/ `-shm`（32768 B）是**恢复启动的 Core 自己的加密 WAL**
  （我们用 taskkill 强杀它，没 checkpoint 而已），不是陈旧明文 WAL；
  复制出来用钥匙能正常读出 `sqlite_master`。

U4 还有一条方法论教训：它说「无法从内容区分陈旧 WAL 与合法 WAL」——这**在头部层面是对的**
（实测 SQLCipher 与明文 WAL 的前 16 字节完全相同：`377f0682...`，只有 page 帧被加密），
但在这个窗口里**不需要**区分，因为该窗口的结构保证 sidecar 在替换前已被清空。

**边界**：唯一调用 `adopt_converted_database` 的是转换路径（`rollback_dir` 总是传），
所以上面的保证只覆盖它；若将来有不带归档/checkpoint 的调用方，需要重新测。

## 5. 进门禁

注册为 `perf_all` 的 **vault** 组件成员：`conversion-crash-windows`（gates、非 long_running、
timeout 300s）。实测 11.9–12.2s，所以 `--quick` 也会跑：

```text
perf_all --component vault   3 steps: sealed-boot 3.2s / vault-boot-matrix 72.6s / crash-windows 11.9s   PERF_ALL_OK
perf_all --quick            11 steps in 38.2s（含 crash-windows 12.2s）                            PERF_ALL_OK
```

## 6. Verification

```powershell
cd core
uv run python scripts/verify_vault_conversion_crash_windows.py   # 三窗口，CONVERSION_CRASH_WINDOWS_OK
uv run python scripts/perf_all.py --component vault             # 3 members, PERF_ALL_OK
uv run python scripts/perf_all.py --quick                       # 11 steps, PERF_ALL_OK
uv run pytest -q -c pytest.ini ../tests/test_conversion_crash_hooks.py ../tests/test_performance_catalog.py
uv run ruff check src ../tests scripts ../scripts               # All checks passed
```

## 6.1 首次全量跑抓到的一个自己的缺陷（已修）

第一次全量 `pytest` 红在 `test_temp_root.py::test_no_directly_runnable_script_builds_scratch_unpinned`：
本脚本在 `readable_with_key` 里用 `tempfile.mkdtemp(prefix="crash-read-")` **没传 `dir=`**——
在这台机器上 ambient temp 会回落到 `core/`，正是该栅栏存在的理由。已改成
`dir=str(ROOT)`（本脚本自己的 `dist/_conversion_crash`）。修后
`test_temp_root.py` **19 passed**，脚本仍 **CONVERSION_CRASH_WINDOWS_OK**。

## 7. 诚实边界

- **S5 只做了第一半**：设计 §9 的 S5 还包含「合并两个 VaultService（R8）」，未做。
- 挂点是**三个语义点**，不是每条指令；「任意时刻 kill」不在覆盖内。
- 恢复启动在 READY 后被 `taskkill /F`，不是优雅退出；因此恢复后 sidecar 的形态含强杀痕迹。
- 只用 **`SORA_DB_KEY`** 路径测；保险库派生钥匙下的同类测试仍缺（设计 U5）。
- `os._exit(89)` 不 flush 日志：崩溃前最后几行 stderr 可能丢失，这是模拟真崩溃的代价。
