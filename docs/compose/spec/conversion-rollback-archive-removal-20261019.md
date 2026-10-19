---
feature: conversion-rollback-archive-removal
status: P-02 已拍板并实施——明文回滚副本只在 swap 期间存在，成功即删，崩溃残留下次启动清扫；探针实测 archive_exists=false
updated: 2026-10-19
baseline: HEAD 77665bd + 本片改动
sources: core/scripts/probe_conversion_rollback_archive.py（实测）；tests/test_conversion_rollback_archive_removal.py（新）
---

# P-02 落地：明文回滚归档不再长期存在

## 1. 决定

用户的回复是「这个你自己来做呗」，于是由工程侧拍板（决策全文见
`conversion-rollback-archive-decision-20261019.md` §8）：**选 B1 的短生命周期变体**，
A（告知）保留为兜底。理由一句话：这份副本的全部用途是让 swap 可逆；转换产物在 swap
**之前**已通过钥匙验证可读、swap 是原子替换，所以「成功后还需要它」只在「产物后来损坏」
时成立，而那时用户要的是能读的库，不是也需要同一把钥匙的密文副本；B2/C 的收益（副本
受保护）要换一整套密钥来源与恢复路径，工作量与风险都远大于本次要解决的问题。

## 2. 实现（三个位置，各管一种寿命）

| 位置 | 做什么 | 为什么在这里 |
| --- | --- | --- |
| `sqlcipher_driver.adopt_converted_database(..., keep_rollback_archive=False)` | swap + 清 stale sidecar 成功**之后**同进程 `unlink` 副本；失败只记 `rollback_archive_removal_failed`，不抛 | 失败路径仍需要副本「放回去」，删除只能在成功之后 |
| `backup.sweep_conversion_rollback_archive(paths, key)` | 启动清扫：仅当 live 库**加密**且**钥匙打得开**时删除归档目录里的文件 | 覆盖「swap 与删除之间被杀」的窗口；证明不了就不删 |
| `ipc/handlers/continuity.conversion_rollback_status` | 语义改为「尚未清掉的残留」 | A 的提示现在只在残留时渲染，正常情况下 `exists=false` |

`keep_rollback_archive=True` 是唯一的保留开关：给「需要检查归档内容」的测试与诊断用
（归档完整性、WAL 行数、真实恢复演练这三类测试继续有效）。

## 3. 实测（同一探针，决定前后）

| 读数 | 决定前 | 决定后 |
| --- | --- | --- |
| `converted_db` | ENCRYPTED | ENCRYPTED（转换照旧成功） |
| `recovery_boot_ready` | true | true |
| `marker_consumed` | true | true |
| `archive_exists` | **true** | **false** |
| `archive_header` | PLAINTEXT | MISSING |
| `archive_bytes` | 1,015,808 | null |
| `archive_sqlite_tables_without_key` | 237 | null |
| `archive_file_count_in_dir` | 1 | 0 |
| VERDICT | `PLAINTEXT_WHOLE_DB_ARCHIVE` | `NOT_A_PLAINTEXT_WHOLE_DB` |

## 4. 测试（`tests/test_conversion_rollback_archive_removal.py`，9 项）

1. 真转换路径（`stage_conversion` → `apply_pending_conversion`）结束后归档目录为空；
2. 直接 `adopt_converted_database`（默认）删除副本且 `rollback_archive_removed=True`；
3. 保留是**显式**的（`keep_rollback_archive=True` 才有文件，且是明文原库）；
4. 崩溃残留（live 已加密）被清扫；
5. live 还是明文时**不**清扫（失败尝试仍需回退点）；
6. 钥匙打不开 live 库时**不**清扫（删掉唯一可读副本是最坏结果）；
7. 清扫不越界（同目录的非归档文件保留）；
8. 转换后 `conversion_rollback_status` 报 `exists=False`（A 的提示自然不渲染）；
9. 静态断言 `apply_pending_conversion` 真的调用了清扫（防「加了个没人用的函数」）。

既有 3 项归档完整性测试改为显式 `keep_rollback_archive=True` 后仍全绿
（`test_converted_database_adoption.py`：22 passed）。

## 5. Verification

```text
cd core
uv run pytest -q -o asyncio_mode=auto ../tests/test_conversion_rollback_archive_removal.py \\
  ../tests/test_converted_database_adoption.py
  22 passed in 14.7s
uv run python scripts/probe_conversion_rollback_archive.py
  archive_exists: false | VERDICT: NOT_A_PLAINTEXT_WHOLE_DB
uv run ruff check src scripts ../tests
  All checks passed!
```

全量 pytest、壳构建与 e2e 读数见 `progress-consolidation-20261019.md` §1.6。

## 6. 诚实边界

- **没有**实现 B2（加密归档）或 C（纳入保险库）。若产品将来要求「转换后仍保留可回退的
  副本且不落明文」，那是新切片：需要密钥来源、解密恢复路径、矩阵与崩溃窗口的扩展。
- 崩溃窗口的清扫只在「live 库加密且钥匙可读」时执行。隐私库里若钥匙还没到（sealed），
  清扫不发生，残留副本会留到下一次能解锁的启动——这段时间它与决定前相同，提示会渲染。
- 删除失败（文件被占用）只会被记录并在下一次启动重试，不会让启动失败；此时提示会告诉
  用户它还在。
