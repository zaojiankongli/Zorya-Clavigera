---
feature: backup-encrypted-db
status: implemented; verification recorded in §Verification
updated: 2026-10-17
baseline: 未提交工作树
---

# 加密库上的备份/恢复/巡检：让「备份」在 privacy 模式下不是坏的

## 0. 一句话

`backup.py` 里的每一个连接都是裸 `sqlite3.connect`。11.6 把页级 SQLCipher 接上之后，
**privacy 模式下备份功能整体不可用**，且迁移打包、升级体检、血缘摘要同样受牵连。

## 1. 怎么发现的

读 §11.6 的开放项（加密备份/恢复演练）时，做的是**只读源码考查**：全仓 grep
`sqlite3.connect`。`backup.py` 命中 6 处，全部无 key，而同模块的
`verify_backup` 只哈希字节（与 key 无关）——即**唯一**需要读库的路径都绕过了密钥。

**不是推测，是实测**。先写探针建一个真正页级加密的库（文件头非
`SQLite format 3`），再调 `create_backup`：

```text
plaintext header: False
create_backup: FAILED DatabaseError file is not a database
```

## 2. 为什么现有测试没拦住

不是"忘了写测试"，而是**测试的数据库全是明文**：

| 文件 | 覆盖 | 是否碰到备份 |
|---|---|---|
| `test_sqlcipher_encryption.py` | 驱动本身（开/写/错 key/非明文头） | 否 |
| `test_vault_db_key_wiring.py` | 引擎接线（unlocked 有 key、lock 后拿不到） | 否 |
| `test_backup*.py`（8 个文件） | 备份/恢复/并发/回滚包/临时文件 | 是，但全是明文库 |

两组测试各自都是绿的，中间那道缝没人走。这正是 AGENTS.md 里
「fail-soft 会把错误藏到几层之外」的另一种形状：**两个组件各自正确，接线处为假**。

## 3. 修法

新增一个连接入口，密钥取自引擎**同一个**事实源 `sora.store.db._db_key()`
（先 vault resolver，再 `SORA_DB_KEY`）：

```python
def _connect(db_path: Path) -> sqlite3.Connection:
    key = _db_key()
    if key is None:
        return sqlite3.connect(str(db_path))      # 历史明文路径零影响
    ... sqlcipher3.connect(**build_connect_kwargs(db_path, key))
```

然后把该模块 6 处 `sqlite3.connect` 全部改走它。**关键点是目的地也要带 key**：

- `create_backup` 的 `dest`：否则备份是明文副本；
- `restore_backup` 的 `tmp`：否则换上去的「活库」是明文。

最小改法（"读用 key、写用明文"）能让测试变绿，却会把一个 vault 库的备份变成
**任何人拿到 backups 目录就能读**的文件——那是把安全缺陷包装成功能修复。

### 3.1 顺带修掉的同源缺陷

同一次 grep 暴露了另外三处，都在 vault 用户的实际路径上：

| 位置 | 用户可见后果 |
|---|---|
| `lineage.open_db_read_only` | 血缘摘要 + 备份巡检（`open_backup_read_only`）读不了库 |
| `store/upgrade._integrity_check` | 升级体检（每次启动跑）在加密库上抛错 |
| `continuity/migration` 三处 | 迁移打包与接收端 epoch 轮换失败 |

`open_db_read_only` 的修法是把 key 拼进 URI（与引擎同形）：
`file:...?mode=ro&key=...`，保住只读语义。

**一处刻意不修**：迁移包（`PACKAGE_STATE_DB`）仍写成明文——v1 明确写「包不加密、
传输保护是用户的责任」。在那里加密会**改掉一个写明的契约**，不是修连接。
源码里留了注释说明这个区别。

## 4. 验证

新增 `tests/test_backup_encrypted.py`（6 项，`SORA_DB_KEY` + 真 SQLCipher 库）：

| 测试 | 固定的事实 |
|---|---|
| `test_create_backup_works_on_an_encrypted_database` | 备份按钮在 vault 下不是死的 |
| `test_the_backup_file_stays_encrypted` | 备份**仍是密文**，且无 key 读不出 |
| `test_an_encrypted_backup_restores_readable_content` | 往返：备份什么、回来还是什么，且仍加密 |
| `test_inspecting_a_backup_of_an_encrypted_db_works` | 巡检路径带 key |
| `test_the_upgrade_integrity_check_opens_an_encrypted_db` | 升级体检带 key |
| `test_lineage_digest_reads_an_encrypted_db` | 血缘摘要带 key |

**先红后绿**：修之前 3 项全红，且都停在 `backup.py:165`
（`DatabaseError: file is not a database`）——红的是**真实缺陷**，不是断言写错。

**MUT1**（把 `create_backup` 的目的地改回裸 `sqlite3.connect`）：3 项全红。
值得记的是**失败形态**——`backup() argument ... TypeError`，即 SQLCipher
**拒绝**把加密库备份进一个明文连接。所以「备份被悄悄降级成明文」这条路径
不只是测试拦着，驱动层也拦着；测试是第二道。

**回归**：备份/迁移/结构共 79 项（8 个 `test_backup*` + `test_rollback_packs` +
`test_restore_tmp_cleanup` + `test_lineage` + 4 个 `test_migration*` +
`test_sqlcipher_encryption` + `test_vault_db_key_wiring` + `test_upgrade_drill` +
分层/ADR 表/DDL 单源）全绿；ruff 通过。

## 5. 第二个缺陷：sealed vault 下的暂存恢复**静默不发生**

修完 §3 之后，同一个 feature 里还有一处更隐蔽的。`apply_pending_restore` 在
`app.py:202` 跑，**早于** `create_engine`；而 vault 解锁在 `app.py:264`。对
privacy 模式，`startup_unlock` 按设计**保持 sealed** 等用户输密码——于是那一刻
页密钥根本不存在。

实测：

```text
restored: False
error: pending restore failed: file is not a database
```

用户点「恢复」→ 重启 → **什么都没发生**，只有一行日志。而且更糟：`finally` 里
**无条件** `p.unlink()`，即那条恢复请求被**当作失败消费掉了**——再重启多少次也不会补上。

### 5.1 修法：把「暂时不行」和「真坏了」分开

两者都表现为打开失败，但处置相反：

| 情形 | 处理 |
|---|---|
| vault sealed（文件是密文、当前无 key） | **保留** marker，下次启动密钥就位后再做 |
| 备份真的坏了 / 库真的读不出 | **消费** marker，不再重试（原设计，避免每次启动都卡） |

判别放在**尝试之后**、且认**文件本身**（`header_is_plaintext_sqlite`，纯字节判断、
不需要 key），不认 vault 对象——否则「一个明文库 + sealed vault」会被误判成可推迟，
而真正读不出的库必须继续 fail-closed。

新增 `_live_db_needs_a_key_we_do_not_have(paths)`；`apply_pending_restore` 返回值加
`deferred` 字段，`app.py` 分开记日志（`pending restore deferred until the vault is
unlocked: ...`），让「还没做」不再看起来像「功能坏了」。

### 5.2 验证

`tests/test_backup_encrypted.py` 增到 **9 项**，其中 3 项固定这条：

| 测试 | 固定的事实 |
|---|---|
| `test_a_staged_restore_defers_while_the_vault_is_sealed` | sealed 时**不消费** marker |
| `test_the_deferred_restore_lands_once_the_key_is_available` | 下次启动**真的补上**（另一半，缺了就是"永远不做"换了种说法） |
| `test_a_plaintext_db_with_no_key_still_restores` | 负对照：推迟必须认文件，不能退化成「无 key 就推迟」 |

**MUT1**（把 `sealed` 写死 False，即回到"总是消费 marker"）：恰好**只**让前两项转红，
另 7 项不受影响——推迟逻辑承重且范围准确。

**回归**：备份/迁移/加密全套 74 项全绿。

## 6. 未做


- **跨设备恢复演练**仍未做（§11.6 开放项，需要第二台机器/另一个 Windows 用户）。
- 迁移包加密是 v1 的**明确不做**，不是本片遗留。
- Windows Hello 未做（§11.6 开放项）。
- ~~本片只覆盖**本地读写路径**；真机 privacy vault 端到端（用户设密码→备份→恢复）
  仍需人工走一遍。~~ **已跑（2026-10-17）**：`core/scripts/privacy_restore_drill.py`
  真 Core + 真 WS + 两次真重启。**它跑出了一个更严重的缺陷**：privacy 库
  **不加密数据库**（`state.db` 一直是明文），所以本片依赖的延迟恢复前置条件
  在产品流程里永远不成立——**延迟恢复代码本身已另行验证为正确**。
  见 `docs/compose/spec/privacy-vault-does-not-encrypt-20261017.md`。
