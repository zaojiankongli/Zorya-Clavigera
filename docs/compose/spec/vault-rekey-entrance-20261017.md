---
feature: vault-rekey-entrance
status: implemented and verified (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 换密码这件事一直会做，只是没人能叫它做

## 1. 起因：把前两轮"只查不修"的欠账收回来

第 19、20 轮连续两轮**零代码改动**，产出都是"已查明、等产品决策"。
本轮换做法：从自己列出的三个"有实现、没入口"里挑一个**范围自足、不需要产品决策**的补上。

三个候选的性质并不相同：

| 方法 | 性质 | 本轮能否修 |
|---|---|---|
| `try_collect_garbage` / `delete_reference` | 附件是否随记忆删除 = **产品决策** | ✗ |
| `InnerLifeStore.public_export` | 分享后在哪可见 = **产品决策** | ✗ |
| **`Vault.rekey_password`** | 换密码 = **已规划但延期的增量** | ✓ |

判据不是"哪个最严重"，而是**哪一个的规格已经写好了**：
`vault-lock-20260927.md` §已知边界 第 195–196 行明确记着

> 密钥生命周期（**换密钥/rekey**）、与 VaultService VMK 的接线**属后续增量**。

**规格已经决定了要做什么，缺的只是那一段路。**

## 2. 为什么这个候选是"能修的"

`Vault.rekey_password`（`vault.py:286`）不是半成品：它

- 重包**同一个 VMK**（`key_version + 1`），不重新加密对象——所以已有对象和派生 DEK 都能继续读；
- 走 `_write_meta` 的 **tmp-file rename**，任何一步失败都留在旧 meta（fail-closed）；
- 已有 6 项测试（`tests/test_rekey_and_restore.py`）覆盖语义本身。

**缺的只有入口**：全仓 `grep rekey_password` 只有定义行，零调用者。

## 3. 做了什么

| 层 | 改动 |
|---|---|
| `application/vault_service.py` | 新增 `VaultService.rekey()`（异步）与 `VaultRekey` 结果类型 |
| `protocol/messages.py` | 新增 `VAULT_REKEY = "vault.rekey"` |
| `ipc/handlers/continuity.py` | `vault` 处理器增加 rekey 分支 + `HANDLERS` 注册 |
| `packages/protocol/src/envelope.ts` | 重新生成（`CommandType` 含 `'vault.rekey'`） |
| `tests/test_vault_rekey_ipc.py` | 新增 12 项（服务层 7 + IPC 层 5） |

**为什么"叫起来"要带两处校验，而不是只靠 vault：**

- **vault 不存在**：没有 VMK 可重包。不先拦，用户看到的会是空状态里冒出来的
  `VaultLockedError`（"先解锁"），而真实原因是"根本没有保险库"。
- **vault 已封存但有 `current_password`**：先用它解锁再重包。
  这是"确认旧密码才允许换"这条安全习惯**唯一**能落地的地方——
  否则调用方可以先无条件解锁，确认步骤就变成可选的了。
  复用 `unlock()` 而不是自己解，是为了让"旧密码错"和普通解锁失败**报同一个错**，
  不会被误报成 rekey 失败（那会把人指向错误的修法）。

## 4. 过程里最重要的一段：变异存活暴露了我自己的重复代码

第一版 `VaultService.rekey` 里我写了：

```python
if not new_password:
    raise VaultServiceError("new password required")
```

变异 **MUT1（删掉这一句）存活**。追下去发现原因不是测试不够：

```text
1. Vault.rekey_password('') -> VaultError: new password required
2. VaultService.rekey('')   -> VaultServiceError: new password required
```

**`Vault` 自己就拒绝空密码**，而我的方法把每个 `VaultError` 都映射成同文案的
`VaultServiceError`，两条路到 IPC 都是 `vault_error`、**文字完全一样**。
所以这句检查**行为上不可达**，任何测试都分不出两种实现。

**处理方式是删掉它，而不是补一个把重复当契约的测试**——与第 17 轮 MUT2
同一条教训。顺手把注释改成记录**为什么这里故意不查**。

同时保住了 IPC 那一层的同类检查，并**给出它存在的理由**：
`invalid_request`（调用方把字段漏了）和 `vault_error`（保险库拒绝）是**两个不同的答案**，
调用方能据此分别处理。所以**该检查属于线边界，不属于服务层**——
新增的 `test_the_ipc_guard_is_distinguishable_from_the_vault_guard` 就是固定这一点。

## 5. 验证

**端到端（真 Core 进程 + 真 WS + 真磁盘）** 8 项全过：

| 检查 | 结果 |
|---|---|
| `onboarding.set_vault` 建 privacy 保险库 | OK |
| `vault.rekey` 返回 | `vault.state`, `key_version=2` |
| rekey 后 `vault.status` | `unlocked` |
| 缺 `new_password` | `invalid_request` |
| 回复中不含任何密码 | OK |
| **磁盘上 `key_version`** | **2** |
| **旧密码解锁** | **被拒** |
| **新密码解锁** | **通过** |

最后三项用**新的 `Vault` 对象**（等价于另一个进程视角）验证，
所以"轮换真的发生了"不是靠命令自己说 ok。

**变异 6/6 全杀**（含改写后的 MUT1：把 vault 的拒绝吞掉→返回 key_version=0）。

**新增测试 12 项**；全量 pytest 见交接 §6.144。

## 6. 第二个教训：我在全量里弄红了一个**和 vault 无关**的测试

第一次全量 pytest 报 **1 failed**：

```text
FAILED test_wire_care_backup.py::test_migration_prepare_verify_retire_ws
TypeError: backup() argument 1 must be sqlcipher3.dbapi2.Connection,
           not sqlite3.Connection
```

那个文件里 `vault|rekey` **零命中**，单独跑 **6 passed**，和我读的另外两个文件
一起跑也 **13 passed**。**"单跑绿、全量红"正是泄漏的形状**，不是随机 flake。

按顺序复现（这是个 4 格对照，不是猜）：

| 顺序 | 结果 |
|---|---|
| **我的测试在前** | **FAIL** |
| 我的测试在后 | PASS |
| 那个测试单跑 | PASS |
| **既有** `test_rekey_and_restore.py` 在前 | PASS |

既有 rekey 测试在前是绿的 → **是我引入的，不是既有缺陷。**

原因：`VaultService.__init__` 会调 `_register_db_key_resolver()`，而
`set_db_key_resolver` 写的是 **`sora.store.db` 里的模块级全局**
（`_DB_KEY_RESOLVER`），不是实例状态。我的文件构造了好几个 `VaultService`，
最后一个泄漏出去的 resolver 让后继测试里**明文**的 engine 看起来"该加密"，
于是 `sqlcipher3.backup()` 收到 `sqlite3.Connection` 就抛了。

**修法在测试侧，不在产品侧**：`set_db_key_resolver(None)` 就是官方的注销方式
（它的 docstring 原话：*"Passing None unregisters — used by tests"*），
所以加一个 `autouse` fixture 在每条用例后注销。四格对照全部转绿。

**值得记的是这条检索路径**：全量里出现一个与你改动**毫无关系**的失败时，
不要先归因于"环境/并发写者"，先做**顺序对照**——"我的在前 vs 在后"、
"既有同类在前"，两格就能把归属定死。我一开始确实怀疑是并发写者的
`migration.py`/`lineage.py`，直到对照证明是他们**没动过**（mtime 04:42 / 08:00，
不在我的运行窗口内）。

## 7. 验证

**端到端（真 Core 进程 + 真 WS + 真磁盘）** 8 项全过：

| 检查 | 结果 |
|---|---|
| `onboarding.set_vault` 建 privacy 保险库 | OK |
| `vault.rekey` 返回 | `vault.state`, `key_version=2` |
| rekey 后 `vault.status` | `unlocked` |
| 缺 `new_password` | `invalid_request` |
| 回复中不含任何密码 | OK |
| **磁盘上 `key_version`** | **2** |
| **旧密码解锁** | **被拒** |
| **新密码解锁** | **通过** |

最后三项用**新的 `Vault` 对象**（等价于另一个进程视角）验证，
所以"轮换真的发生了"不是靠命令自己说 ok。

**变异 6/6 全杀**（含改写后的 MUT1：把 vault 的拒绝吞掉→返回 key_version=0）。

**顺序对照 4/4 全绿**（§6 的泄漏修复，含"我的测试在前"这一格）。

**新增测试 12 项**；全量 pytest 见交接 §6.144。

## 8. 未做与边界

- **壳里没有入口**：`vault.rekey` 进 IPC 了，但设置页改密码按钮仍属产品设计。
  §11.6 的「Windows Hello」与「跨设备恢复演练」也仍未做。
- **没有改密码强度策略**：实测 `rekey_password("   ")`（纯空格）**被接受**。
  这是**既有行为**——`create_privacy` 和 `unlock` 用的是同一句 `if not password`，
  所以不是 rekey 引入的。改它要同时改三处，属产品决策，本轮不动，仅记录。
- **没有做"改密码后重启仍可用"的跨进程断言**：探针用新 `Vault` 对象读了 meta
  并解锁成功，但没有真的重启 Core 进程再连一次。
- **没有拍照/导出密钥流程**，所以 `release-readiness-20260927.md:36` 提到的
  "跨设备需要 rekey/导出密钥"只解决了前一半。
