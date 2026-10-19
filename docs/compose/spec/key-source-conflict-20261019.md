---
feature: key-source-conflict
status: U9 收口（工程半）——两个钥匙来源的冲突从「36 帧 codec traceback」变成有名字的拒绝；优先级本身未改（仍待产品拍板）
updated: 2026-10-19
baseline: HEAD 14a54f7 + 本片改动
sources: core/scripts/probe_key_source_conflict.py（新）；经实测的启动输出；tests/test_database_key_rejected.py（新）
---

# U9：两个数据库钥匙来源与「钥匙不对」的失败形状

## 1. U9 是什么

`privacy-vault-conversion-design-20261019.md` 的 U9 原文大意：`SORA_DB_KEY` 与
vault 派生钥匙的**优先级从未产品化**。字面看像一个文档问题；实测之后它是两个问题：

1. **优先级是隐式的**。`store/db.py:_db_key()` 先问注册的 resolver（vault 解锁后
   由 `VaultService` 注册），拿不到才读 `SORA_DB_KEY`。两者都在且不同时，
   vault 赢、环境变量被**静默忽略**，日志里一个字都没有。
2. **「钥匙不对」没有名字**。既不是「明文库 + 钥匙」（有 `PlaintextDatabaseWithKeyError`），
   也不是「加密库 + 没钥匙」（有 `EncryptedDatabaseWithoutKeyError`），而是第三种：
   钥匙有、库也加密、但钥匙打不开它。这条以前是 sqlcipher3 worker 线程里
   `DatabaseError: file is not a database`，谁读了都不知道该怪哪个来源。

可复现路径（都是照文档做）：用 `SORA_DB_KEY` 转换过库 → 后来建了便利保险库 →
重启时 vault 钥匙胜出 → 库是环境变量那把钥匙加密的 → 打不开。反向同理
（vault 加密的库、之后照文档设了 `SORA_DB_KEY`，能开只是因为 vault 先赢；一旦
vault 重建，环境变量也救不了）。

## 2. 实测（修前，`probe_key_source_conflict.py`）

| 读数 | 值 |
| --- | --- |
| 库 | `state.db`，1,015,808 B，ENCRYPTED |
| 两来源并存且不同 | `_db_key()` 返回 vault 钥匙；环境变量被忽略；**零日志行** |
| 只有环境变量且是错的 | `DatabaseError: file is not a database`，**36 帧** traceback |
| 真 Core 启动（单把错钥匙） | 合并输出 **112 行**，末尾是 36 帧 traceback，**没有一句能照做的话** |
| 对照：明文库 + 钥匙 | `PlaintextDatabaseWithKeyError`（已有名字） |
| 对照：加密库 + 没钥匙 | `EncryptedDatabaseWithoutKeyError`（已有名字） |

## 3. 修了什么（不改数据、不改优先级）

- `store/sqlcipher_driver.py`：新增 `verify_page_key(db_path, key)` —— 一次连接、
  一次 `SELECT count(*) FROM sqlite_master`，只读；`wrong_key_is_rejected()` 改为它的反向。
- `store/db.py`：新增 `DatabaseKeyRejectedError`；`create_engine()` 在「钥匙有 + 库加密 +
  验证不过」时**在造引擎之前**抛出（与两个兄弟条件同一位置、同一种拒绝语义）。
  消息点名两个来源、说明哪个赢、声明「Nothing was modified」，并诚实写出
  「或者 page 1 损坏」——这一层分不清错钥匙与坏页，说确定就是撒谎。
- `store/db.py`：`_db_key()` 在两来源并存且不同时**每进程告警一次**，说明 vault 钥匙
  胜出、环境变量被忽略。优先级本身**没动**：哪把钥匙该赢，是产品决策（U9 的另一半）。
- `app.py`：新增 `except DatabaseKeyRejectedError`，记一句可照做的错并
  `raise SystemExit(1) from None`（不留 traceback），与三个同类拒绝一致。
- `tests/test_startup_refusals_reach_the_operator.py`：REFUSALS 从 3 条变 4 条，
  漂移门禁同样覆盖新拒绝。

## 4. 实测（修后，同一个 probe）

| 读数 | 修前 | 修后 |
| --- | --- | --- |
| 单把错钥匙的异常 | `DatabaseError`，36 帧 | `DatabaseKeyRejectedError`，8 帧（且是 probe 自己的包装；Core 启动不留 traceback） |
| 真 Core 启动合并输出 | 112 行，无可用句子 | **4 行，最后一行就是那句可照做的拒绝** |
| 是否含 traceback | 是 | 否 |
| 到达 READY | 否 | 否（仍然拒绝启动，行为不变） |

4 行里前 3 行是 SQLCipher 自己往 **stderr** 打的 `hmac check failed` 一类行：用 logging
spy 实测证实它们**不走 Python logging**，是 C 扩展直接写文件描述符 2，所以既不归
`logging` 管，也不该为它去 dup2 整个进程的 stderr（进程级副作用）。Rust 监督器只取
末尾 12 行，句子在最后一行，落在窗口内。

## 5. 代价（实测，不推算）

`verify_page_key` 一次正确钥匙的耗时：**min 140.30 / median 148.76 / max 181.32 ms**
（20 次，机器空闲时）；同一探针在**全量 pytest 并行跑着**时读到 **min 186.80 /
median 206.72 / max 247.99 ms**（10 次）。两个读数的**量级一致、绝对值随负载漂**，
所以这里能说的只有一件事：它等于**一次** SQLCipher 从口令派生页钥匙的 PBKDF2，
也就是**每一条新加密连接**的代价，不是新引入的开销类型。明文安装（当前默认）
不走这条路径，代价为 0。按本项目的读数纪律，**不要把上面任一个毫秒数当作常量引用**。

没有选「在第一条池化连接的 connect 事件里验证」：那样失败发生在
`create_engine` 返回之后（两个兄弟拒绝都在返回之前），而且 SQLAlchemy 会包装
connect 事件里抛的异常，命名类型会丢。

## 6. Verification

```text
uv run python scripts/probe_key_source_conflict.py
  KEY_SOURCE_CONFLICT_MEASURED {... 'boot_ready_with_wrong_key': False,
    'operator_output_lines': 4, 'operator_output_has_traceback': False,
    'operator_output_has_readable_sentence': True ...}

uv run pytest -q -o asyncio_mode=auto ../tests/test_database_key_rejected.py
  8 passed in 5.8s
uv run pytest -q -o asyncio_mode=auto ../tests/test_database_key_rejected.py \
  ../tests/test_db_key_on_plaintext.py ../tests/test_startup_refusals_reach_the_operator.py
  27 passed in 7.3s
uv run pytest -q -o asyncio_mode=auto <vault/转化/sealed 子集>
  111 passed in 35.8s
uv run ruff check src scripts ../tests
  All checks passed!
```

全量 pytest 与 `doc_claims` 读数见 `progress-consolidation-20261019.md` §1.6 末行。

## 7. 诚实边界

- **没有**决定「两把钥匙都在且不同时，文件该用哪把」。本轮只让这件事不再静默、
  让错钥匙不再是无名 traceback。真正的产品决策仍是 U9 的另一半（见汇总 §6.14）。
- 没有在**真 vault 场景**里复现「用 `SORA_DB_KEY` 转换后再建便利库」的完整路径：
  probe 用 resolver 直接注入「vault 钥匙」模拟同一优先级，因为构造真 vault + DPAPI
  与转换的组合不在本片范围。优先级本身由 `_db_key()` 的代码顺序与既有测试覆盖。
- 验证是「page 1 能读出 schema」，不是「整库无损坏」：错钥匙与坏页在这一层不可区分，
  消息里也这么写。
- 3 行 SQLCipher stderr 未消除（原因见 §4），所以「窗口只剩一句话」这个更强的说法
  **不成立**；成立的是「句子在窗口内且是最后一行」。
