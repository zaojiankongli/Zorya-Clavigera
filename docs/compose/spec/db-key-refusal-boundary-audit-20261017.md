---
feature: db-key-refusal-boundary-audit
status: investigation complete; no product change; 2 boundary tests added
updated: 2026-10-17
baseline: 未提交工作树
---

# 我以为找到了绕过；三次实测把它一步步否掉了

## 1. 起因：拒绝只看**主库**，而明文实测住在 `-wal` 里

第 23 轮量到一件事：privacy 库写入一条消息后，**明文在 `state.db-wal` 里找得到、
在主库 `state.db` 里反而找不到**（主库还没 checkpoint）。
而第 24 轮加的那道拒绝，判定依据是**主库文件头**：

```python
if db_path.exists() and header_is_plaintext_sqlite(db_path):
```

`header_is_plaintext_sqlite` 只读 `state.db` 的前 15 字节。
**于是一个显然的问题**：有没有一种可达状态，主库头**不是**明文魔数、
但磁盘上的库**仍然是明文**？那样守卫会放行、SQLCipher 去开它、
于是落回守卫本来要防的那个硬失败。

这轮做的就是这个。

## 2. 第一轮：四种形状，找到两个

| 形状 | 结果 |
|---|---|
| 普通明文库 | **REFUSED**（符合预期） |
| **0 字节主库** | **OPENED**（造出 1MB 加密库） |
| 垃圾头 | `DatabaseError: file is not a database` |
| BOM 后的明文魔数 | `DatabaseError: file is not a database` |

0 字节那一格没被拦住——因为空文件**没有头**，守卫的谓词自然是 False。

## 3. 第二轮：它有害吗？**第一次实测说"有害"，而那是我的探针造的假象**

我构造了"主库 0 字节 + 已填充的 `-wal`"，第一次跑出：

```text
create_engine with key -> OPENED
files after            : ['r.db(1015808B)']      <- -wal 和 -shm 都不见了
```

看起来是**数据被静默销毁**。但我没有就此收工，而是去**证明数据真的在 `-wal` 里**——
结果发现：

```text
after build:  main = 4096B  wal = 12392B
after truncating the main file to 0 bytes:  main = 0B  wal = 0B    <-- wal 也没了
```

**是我的探针自己把 `-wal` 弄没的**：为了检查内容，我用 `sqlite3` 打开过这个库，
SQLite 顺手回放/checkpoint 掉了 `-wal`。**于是"数据丢失"发生在探针里，
而不是产品里。** 不能把一个自己制造出来的缺陷报出去。

## 4. 第三轮：把 `-wal` 保住再测，这回真放行了——但**还没有结论**

改成"在杀掉写进程的同一个进程里、只用裸文件写入把主库截断"，
`-wal` 就活了下来：

```text
built: main=0B  wal=12392B (wal preserved by raw truncate)
marker present in raw -wal bytes: True
create_engine with key -> OPENED
files after            : ['r.db(1015808B)']
```

放行**是真的**。但"数据会不会丢"仍然没答——所以**必须**补对照。

## 5. 第四轮：对照把结论**反过来**了

同样的夹具，两条路各跑一次：

```text
A. no key  -> rows=(table absent -- data lost)   files after: ['c.db(1015808B)']
B. with key -> rows=(table absent -- data lost)   files after: ['c.db(1015808B)']
```

**两条路一样丢。密钥不是原因。** 那么这就**不是**绕过、更不是加密引入的回归。

## 6. 第五轮：机制是 **SQLite 自己的 `-wal` 校验**

用**裸 `sqlite3`**（完全没有产品代码）跑同一夹具：

```text
fixture: main=0B wal=12392B
raw sqlite3 on truncated main -> rows=OperationalError: no such table: t
control (main NOT truncated)  -> files=['m2.db(4096B)','m2.db-shm(32768B)','m2.db-wal(12392B)']
                                 raw sqlite3 on INTACT main -> rows=[('COMMITTED-ROW-IN-THE-WAL',)]
```

主库完好时，裸 `sqlite3` **读得回来**；主库被截成 0 字节时，裸 `sqlite3` **一样读不回来**。
**这是 SQLite 对无法与主库匹配的 `-wal` 的既定行为**——
不是产品删的、不是密钥导致的、也不是守卫被绕过的有害后果。

## 7. 结论

- **第 24 轮那道拒绝没有被有害地绕过。** 它按主库文件头判定，是对的：
  唯一"漏"的那格（0 字节）是**良性的**，而且**应该**放行——
  空文件不含任何数据，拒绝它反而会挡住"崩溃后留下空文件"的恢复。
- **`-wal` 里即使有数据也救不回来**，但那是 SQLite 的语义，
  与是否加密无关；把主库截成 0 字节**本身**就已经破坏了恢复能力。
- **本轮没有改任何产品代码。**

## 8. 留下的是两把锁，不是一段叙述

新增 2 项测试（`tests/test_db_key_on_plaintext.py`，现 **10 项**），
把第 7 节那个"良性放行"的边界固定：

- `test_a_zero_length_file_is_adopted_rather_than_refused`：
  0 字节 + 密钥 → 应**建出加密库**而不是拒绝（否则崩溃恢复被挡）；
- `test_the_empty_file_boundary_does_not_claim_plaintext`：
  绑定**谓词本身**——空文件不得被判为明文。若谓词哪天变了，
  上面那条会是唯一发现者，所以把意图也写成断言。

**变异 2/2 全杀**，且两条新测试都出现在击杀者名单里（不是空跑）：

```text
MUT1 header_is_plaintext_sqlite 把空文件判成明文 : killed（含两条新测试）
MUT2 守卫只要文件存在就拒（连空文件也拒）        : killed（含 test_a_zero_length_...）
```

## 9. 未做与边界

- **没有改产品**（本轮是审计 + 边界测试）。
- **没有测"主库完好但 `-wal` 属于另一个库"**（salt 不匹配）等更偏的形状。
- **没有测真实断电**留下的组合（本轮是构造夹具，不是真掉电）。
- **没有在真机 Windows 崩溃恢复场景下验证**：结论来自 SQLite 语义与裸驱动对照，
  不是来自一次真实崩溃后的启动。
- 前几轮的三项仍开放：明文库→加密库的**转换流程**、
  `SORA_DB_KEY` 与 vault 的**优先级**、其它组件各自的 `.error` 是否也收多行文本。
