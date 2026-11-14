---
feature: backup-plaintext-file-with-resolvable-key
status: implemented and verified (§4)
updated: 2026-10-17
baseline: 未提交工作树
---

# 刚建完保险库，「创建备份」就坏了：密钥在、文件还是明文

## 1. 怎么发现的（不是读代码读出来的）

`scripts/e2e_ui.py` **红**，失败在 `.backup-list li code` 超时。上一片
（`capability-shell-panel-20261017.md` §4）已经把这条**报成事实但没下结论**，
理由是"红线不在本片改动上"。本轮把它查到底。

关键是把"选择器找不到"与"列表真的是空的"分开。DOM 探针给出确切读数：

```text
backup lis:      ["暂无备份"]      <- 只剩占位行（模板里 <li v-if="!backups.length">）
code elements:   0
.error:          ["Error: command failed"]
backups 目录:    ["state-20261016T233131Z.manifest.json"]   <- 文件其实写出来了！
```

**备份文件在磁盘上、面板却是空的、还带一个错误**——这三件事同时成立，
说明失败发生在"写完文件之后的某一步"。而且 `"command failed"` 正是第 8 轮
那个 `internal_error` 边界的固定文案，于是去 Core 的日志里拿 traceback。

## 2. 根因

真实 Core 子进程 + 真实 WS 复现（`onboarding.set_vault{convenience}` → `backup.create`）：

```text
backup.create -> error {"code": "internal_error", "message": "command failed"}
  File ".../ipc/handlers/continuity.py", line 81, in backup_create
  File ".../store/backup.py", line 194, in create_backup
  File ".../store/backup.py", line 62, in _read_lineage
sqlcipher3.dbapi2.DatabaseError: file is not a database
```

同一次复现里读出的文件状态是决定性的：

| 读到的 | 值 |
|---|---|
| vault 状态 | `unlocked` |
| `state.db` 文件头 | `SQLite format 3` → **明文** |
| `vault.json` | 存在 |

**所以是"密钥能解析、文件还是明文"。** 第 6 轮修的是反过来的那一半
（文件加密了、连接没带密钥），本片是它的镜像。

## 3. 为什么会有这个窗口（机制，不是猜测）

1. `create_engine`（`store/db.py`）在**启动时读一次** `_db_key()`；此时没有保险库
   → 引擎按老路径开**明文**连接。它的 docstring 明说"unset keeps the historical
   plaintext path so existing installs are untouched"。
2. 之后引导流程创建并解锁保险库，`set_db_key_resolver` 的解析器**立刻开始返回页密钥**。
3. **树里没有任何一步去重新加密已有的数据库**（`vault_service.py` / `vault.py` 里
   都搜不到 reencrypt/migrate；只有派生密钥）。这是对的——但不重新加密就意味着
   解析器给出的"有密钥"与文件的"是明文"可以长期不一致。
4. 而 `backup.py` 的 `_connect()` 是**独立于引擎**的、每次现问 `_db_key()` 的路径：
   拿到密钥 → 交给一个明文文件 → SQLCipher 答 `file is not a database`。

于是**引擎读得好好的，备份按钮却是死的**——这正是"两个相邻的正确行为，
边界没人负责"的第 5 次出现（前四次见 §6.128–§6.132）。

## 4. 修法

判据从"解析器有没有密钥"换成"**文件头是不是明文**"（`header_is_plaintext_sqlite`
这个现成助手就是为这件事准备的）。密钥只在文件确实是加密的时候才交出去。

`create_backup` / `restore_backup` 的目的地是**还不存在**的新文件，
探针必然答"明文"，所以加了 `encrypted=` 显式参数，由**源连接**决定：
`_is_encrypted_connection(conn)` 读 `PRAGMA cipher_version`。这样两件事同时成立：

- 明文源 → 明文备份（否则备份与源加密方式不同，恢复不回去）
- 加密源 → **备份仍然加密**（不把保险库数据泄成明文副本，这是第 6 轮固定过的性质）

## 5. 验证

**先证明缺陷，再证明修好**——都是真实 Core，不是单元桩：

| 检查 | 修前 | 修后 |
|---|---|---|
| `onboarding.set_vault` | OK | OK |
| `backup.create` | `internal_error` | `backup.state` ✅ |
| `backup.list` | 空 | 1 条 ✅ |
| 备份文件是明文 sqlite（与源一致） | — | `True` ✅ |
| `backup.verify` | — | `ok=True` ✅ |
| 备份之后引擎仍可服务 | — | ✅ |
| **`SORA_DB_KEY` 加密库**：库仍加密 | — | ✅ |
| **`SORA_DB_KEY` 加密库**：备份**仍加密** | — | ✅ |

**端到端**：`scripts/e2e_ui.py` 从 **红**（5 步后 `.backup-list` 超时）
转为 **`SHELL_UI_E2E_OK`，9 步全过**，其中包含此前一直红的
`settings: backup create + verify`。

**回归**：`test_backup_encrypted.py` 10 项、连同 backup/vault 四套 32 项全绿；
ruff `All checks passed!`。

**变异验证**（两项，各自只打红新加的那一个用例）：

| 变异 | 结果 |
|---|---|
| **MUT1**：`encrypted` 探针恒为 `True`（即回到"只看解析器"） | 只红新用例，报 `error decrypting page 1`（= `file is not a database`） |
| **MUT2**：`create_backup` 的目的地不给 `encrypted=`，让它自己探 | 只红新用例（目的地走了加密分支，明文源备份失败） |

## 6. 未做

- **未做真机目视确认**：修好的是 e2e 断言与真实 Core 行为，没有在有窗口的
  桌面应用里手点一遍。
- **未处理"数据库要不要在解锁后重新加密"**：本片只让两条路径**互相一致**，
  没有引入 re-encrypt。那是一个独立的、更大的设计决策（会把已有明文库变成
  加密库，必须处理中断、回滚与旧备份兼容），不该顺手塞进一个修红的切片。
  现在明文库保持明文、加密库保持加密，是**一致**的。
- 未验证其它"引擎启动后才出现密钥"的路径是否还有同类窗口；本轮只覆盖
  `backup.py` 这一个（`migration.py` / `upgrade.py` 共用同一个 `_connect`，
  因此**已经被这次改动一并覆盖**，但没有各自的专项用例）。
