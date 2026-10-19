---
feature: vault-boot-gate-members
status: 已实现并经 perf_all 真跑（quick 含 sealed-boot；--component vault 两成员全过）
updated: 2026-10-19
baseline: HEAD 350d564 + 本片改动
---

# 把 sealed boot 的两条真 Core 判据收进 perf_all（P-03）

## 1. 问题

S4 之后 `sealed_boot_enabled()` **默认 ON**，也就是说「无钥匙启动先等待解锁」已经是
**默认产品路径**。但守住它的两条证据是**按需探针**：

- `core/scripts/verify_sealed_boot.py`（10 项真 Core 断言，5.6s）；
- `core/scripts/verify_vault_boot_matrix.py`（7 种 vault × db × marker 形状，87s）。

两者都不在 `perf_all.py` 的注册表里——「没人跑就等于没人验」，而默认路径恰恰最不该靠记性。
汇总文档 P-03 记的就是这一条。

## 2. 改动

`core/src/sora/performance.py` 新增 **vault** 组件与两个成员（各自带硬期限）：

| id | script | gates | long_running | timeout | 说明 |
| --- | --- | --- | --- | ---: | --- |
| `sealed-boot` | `verify_sealed_boot.py` | True | False | 300s | 无钥匙 boot 等待、解锁后同一 socket 被装配运行时接管、转换落盘 |
| `vault-boot-matrix` | `verify_vault_boot_matrix.py` | True | True | 600s | 七例启动矩阵；每例声明期望，未声明判 FAIL |

- `sealed-boot` 进 `--quick`（实测 5.8s），所以默认路径每次快跑都过一遍；
- `vault-boot-matrix` 是 `long_running`（实测 86.5s），`--quick` 按设计跳过，
  完整 `perf_all.py` 与 `--component vault` 会跑。
- 两个脚本都补上 **sqlcipher3 缺失时的诚实跳过**（打印 `*_SKIPPED`、退出 0）：
  AGENTS.md 明确 `uv sync` 会移除按需安装的 `sqlcipher3`，gating 成员不能在同步后
  假红；跳过标记仍可被读到。

## 3. 测试同步

`tests/test_performance_catalog.py`：

- 注册成员数 **28 → 30**；
- 新增断言 `component="vault"` 的两个 id 与顺序——
  与 shell/storage/ai-runtime 的既有断言同形，防止成员被悄悄删掉。

## 4. Verification（本轮真实读数）

```text
uv run pytest -q -c pytest.ini ../tests/test_performance_catalog.py ../tests/test_perf_members_can_fail.py
  23 passed in 34.45s
uv run ruff check src ../tests scripts ../scripts
  All checks passed

uv run python scripts/perf_all.py --quick
  [  ok  ] verify_sealed_boot.py ... (5.8s)
  ran 10 step(s) in 40.9s
  PERF_ALL_OK

uv run python scripts/perf_all.py --component vault
  [  ok  ] verify_sealed_boot.py ... (5.8s)
  [  ok  ] verify_vault_boot_matrix.py ... (86.5s)
  ran 2 step(s) in 92.2s
  PERF_ALL_OK
```

## 5. 诚实边界

- 两个成员都**真启动 Core**，机器上必须能创建加密库；`sqlcipher3` 缺失时它们打印
  `*_SKIPPED` 并退出 0——**跳过不等于验证过**，产物里能看到跳过行。
- `--quick` 只覆盖 `sealed-boot`；矩阵要完整 `perf_all` 才跑。
- 这不能替代 P-01（**壳窗口可见性**仍不在门禁里：它需要真启动 GUI，不是 Core）。
- 未做 S5 崩溃注入。

## 6. 复现

```powershell
cd core
uv run python scripts/perf_all.py --component vault
uv run python scripts/perf_all.py --quick
```
