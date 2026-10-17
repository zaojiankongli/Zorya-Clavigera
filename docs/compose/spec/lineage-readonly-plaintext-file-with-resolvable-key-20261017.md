---
feature: lineage-readonly-plaintext-file-with-resolvable-key
status: implemented and verified (§4)
updated: 2026-10-17
baseline: 未提交工作树
---

# 同一道缝的第 7 次：`open_db_read_only` 也在问解析器、不看文件

## 1. 由来：把上一轮的修法**当成一条判据**去扫全树

上一轮（`backup-plaintext-file-with-resolvable-key-20261017.md`）的根因可以抽出成
一句话：

> **页密钥"能解析"与文件"是加密的"是两件事；任何现问 `_db_key()` 去开文件的
> 代码，都在二者不一致时会答错。**

上一轮只修了 **`store/backup._connect`** 这一个入口。本轮不靠读代码"看哪行可疑"，
而是把这句判据当成**一次全树扫描**：所有消费 `_db_key()` / 自己拼 SQLCipher
连接的地方，是否都按文件而非解析器决策？

扫描结果（`core/src` 全部 `_db_key()` 与 `sqlcipher3.connect` 调用点）：

| 位置 | 判据 | 结论 |
|---|---|---|
| `store/backup._connect`（第 52 行） | 文件头 | ✅ 上一轮已修 |
| **`continuity/lineage.open_db_read_only`（第 73 行）** | **只看解析器** | ❌ **本轮缺陷** |
| `store/db.create_engine`（第 325 行） | 只看解析器 | ✅ **这是设计**（启动时读一次，见 §5） |
| `store/upgrade._integrity_check` | 走 `_connect` | ✅ 自动继承 |
| `continuity/migration._open_live_query_only` | 走 `_connect` | ✅ 自动继承 |
| `continuity/migration` 包内 `sqlite3.connect`（第 102 行） | 明文 | ✅ **写明的契约**（v1：迁移包不加密） |
| `store/sqlcipher_driver.backup_encrypted_db` | 显式传入 key | ✅ 不是解析器路径 |

**恰好扫出第二个实例。**

## 2. 缺陷与实测

`lineage.open_db_read_only` 读 `_db_key()`，非 None 就拼 `&key=` 的 SQLCipher URI，
**从不看文件**。于是"刚建完保险库"那个窗口里（文件明文、密钥可解析）它必然失败。
它的消费者是 `store/backup.open_backup_read_only`（备份巡检）与 `digest_db_file`
（血缘摘要 / 迁移包根哈希）。

真实 Core 复现（创建保险库 → 建备份 → 巡检）：

```text
backup.create  -> backup.state OK 20261016T235742Z
backup.inspect -> error {"code": "internal_error", "message": "command failed"}
live db plaintext: True
```

traceback 落在 `backup.py:611` 的巡检查询上：

```text
File ".../store/backup.py", line 611, in open_backup_read_only
  "messages": int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]),
sqlcipher3.dbapi2.DatabaseError: file is not a database
```

即：**建完保险库后，备份巡检整条功能内部错误**——而备份文件本身完全正常。

## 3. 修法

与上一轮同形，判据换成文件头：

```python
key = _db_key()
if key is None or (path.exists() and header_is_plaintext_sqlite(path)):
    return sqlite3.connect(base, uri=True)   # 历史明文路径
...sqlcipher3.connect(f"{base}&key={key}", uri=True)
```

`path.exists()` 是**必要的**：`digest_db_file` 也会被喂不存在的路径（迁移包里缺文件
时），此时 `.read_bytes()` 会抛，而"文件不在"本来就该走明文分支、让 SQLite 自己报错。

## 4. 验证

真实 Core（非单元桩）：

| 检查 | 修前 | 修后 |
|---|---|---|
| `backup.inspect` | `internal_error` | `backup.state`，`ok: true, read_only: true`，带真实计数 ✅ |
| `backup.verify` | — | `ok=True` ✅ |
| `digest_db_file`（明文 + 密钥可解析） | 抛 | 返回摘要 ✅ |
| **只读性质仍在**：写操作被拒 | — | `OperationalError` ✅ |
| **加密库不回归**：`backup.inspect` | — | ✅ |
| 加密库文件仍加密 | — | ✅ |

**端到端**：`scripts/e2e_ui.py` **9 步全绿**（含 `settings: backup create + verify`
与 `settings: lineage identity`）。

**变异验证**：把判据改回"只看解析器"（MUT1）**只打红新加的那一个用例**，报
`error decrypting page 1`（= `file is not a database`），其余 10 项不受影响。
新增 1 项；备份/血缘/迁移/vault 五套 33 项全绿；ruff 干净。

## 5. 为什么**不改** `create_engine`

`create_engine` 也只看解析器、不看文件，但它**不该**按本轮方式改：

- 它在**启动时读一次**，那时保险库状态已经确定（`startup_unlock` 在它之前跑），
  不存在"之后才解锁"的窗口；
- 而且"启动时没有密钥 → 明文路径"正是 **ADR/引擎 docstring 写明的契约**
  （"Unset keeps the historical plaintext path so existing installs are untouched"）。
  在引擎里加文件头判断，等于让引擎去猜一个它本来就有明确答案的问题。

真正的结构性问题是：**"建保险库"没有把已有库加密**，于是"密钥"与"文件"可以长期
不一致。本轮只让**所有读取方**对这一事实保持一致（按文件判），没有引入 re-encrypt——
那是独立的、更大的决策（要处理中断、回滚、旧备份兼容），已在上一轮的 §6 里说明。

## 6. 未做

- **未做真机目视确认**：修的是真实 Core 行为与 e2e 断言，没有在手点桌面应用里
  走一遍"建保险库 → 备份 → 巡检"。
- **未加"第三条"防线**：目前是两个入口各自按文件判。若要防止将来出现第三个，
  更稳的做法是把"按文件决定是否加密"收成**一个共享助手**（现在 `backup._connect`
  与 `lineage.open_db_read_only` 各写了一遍判断）。本轮没有合并，因为两者的连接
  形态不同（URI vs kwargs、只读 vs 可写），合并需要先决定放哪一层；记在这里备查。
- 未验证 Windows 之外或非 DPAPI 的 convenience 路径是否行为一致。
