---
feature: encrypted-db-without-key-is-named
status: diagnostics fix; 5 tests; mutation-verified; analysis completed
updated: 2026-10-18
baseline: 未提交工作树
---

# 加密库 + 没有钥匙：从"file is not a database"到一句能读的话

## 1. 起因：为了回答"能不能只改转换那一步"

上一轮结论是"转换功能只在显式 `SORA_DB_KEY` 时可用"，并把顺序问题归为产品决策。
本轮先问一个更基础的问题：**如果只把"转换"这一步挪到保险库之后就够了吗？**

答案的关键在于**转换之后的每一次启动**。实测（真实三次启动）：

```text
[1] boot 1（无 key）      -> ready=True   db=PLAINTEXT
[2] boot 2（staged+key）  -> ready=True   db=ENCRYPTED      <- 转换成功
[3] boot 3（无 key）      -> ready=False  exit=1            <- 起不来了
    | sqlite3.DatabaseError: file is not a database
CONVERTING_BRICKS_KEYLESS_BOOT
```

**转换之后，下一次无钥匙启动就起不来。** 因为 `create_engine` 在
**保险库构造之前**执行，而钥匙正是保险库提供的。

## 2. 两个方向都会弄坏某类安装——所以确实是产品决策

- **只挪转换步骤**：转换能成功，但**下一次启动打不开**（本轮实测）。
- **把保险库整体挪到 engine 之前**：转换与后续启动都能工作，但
  **"已有明文库 + 便利保险库"的安装会撞 `PlaintextDatabaseWithKeyError`**
  （§6.23 实测过：那是**开不了机**）。

**两条路各弄坏一类安装，取舍必须由产品决定**——这条结论现在有双向证据，
不再只是推断。

## 3. 本轮做的事：把失败说清楚

上面第 3 次启动的错误是
**`sqlite3.DatabaseError: file is not a database` + 26 行 traceback**——
**它既不说原因，也不说怎么修**，而用户的保险库其实是好好的。

新增 `EncryptedDatabaseWithoutKeyError`（`store/db.py`）：
`create_engine` 在 **`key is None` 且文件存在、非空、且不是明文** 时，
**在构建 engine 之前**抛出它，消息说明：

> `state.db is an encrypted database, but no page key is available at this point in
> startup. If this install uses the vault, the key is derived from it and becomes
> available after unlock; a privacy vault must be unlocked, and a convenience vault
> unlocks automatically. Nothing was modified.`

三个要点：**点名文件**、**点名原因（启动阶段拿不到钥匙）**、
**明确"什么都没改"**（否则用户会以为数据被动了）。

**仍然是拒绝，不是回退**：把加密文件当明文打开，要么之后照样失败，
要么看起来像空库——而"看起来像空库"会诱导一次覆盖式恢复。

## 4. 三个相邻状态都必须是对的（5 项测试）

守卫**放错位置比原来的 traceback 更糟**——所以三面都固定：

| 状态 | 期望 |
|---|---|
| 加密 + 无钥匙 | `EncryptedDatabaseWithoutKeyError`，消息含文件名/原因/"未修改" |
| **已存在的明文库 + 无钥匙** | **正常打开**（绝大多数安装） |
| 加密 + 有钥匙 | 正常打开且能读数据 |
| 空文件 + 无钥匙 | **当成明文采纳**（不能拒绝，否则首次启动被挡） |
| 明文 + 无钥匙（新建） | 正常打开 |

## 4b. 这个改动**改了**一个已有测试的失败点（必须记录）

`tests/test_vault_db_key_wiring.py::test_sealed_vault_blocks_new_engine_on_encrypted_file`
在本轮之前是：锁上保险库 → `create_engine` 成功 → **`apply_migrations` 抛 cipher 错**
（`pytest.raises(Exception)`）。加了前置守卫之后，**失败提前到 `create_engine` 本身**，
于是那个测试在全套件里红了。

**这不是回归**：该测试的**意图**是"必须关闭失败，绝不能把加密文件当明文读"——
**意图完好，只是机制前移**，而且**更早、更有名**。修法是**把断言改成具名异常并移动位置**，
并在注释里写明原因（而不是放宽成 `pytest.raises(Exception)` 让它变绿）。

**顺带说明一件事**：`create_engine` 现在**真的会在某些输入下抛异常**了——
这本身是行为变更（以前它几乎总是返回一个 engine，把失败留给第一次查询）。
`app.py` 已经 `except PlaintextDatabaseWithKeyError` 之后 `raise`，
而新异常**不在那个 except 里**，所以它会直接冒到 `run_forever` 的 traceback——
**这正是本轮想要的效果**（一句能读的话 + 非零退出），但它**走的是未捕获路径**；
若将来要在 `app.py` 里给它加专门的日志处理，那是**下一步**，不是现在。

## 4c. 让启动日志也说出那句话（本轮补的第二步）

第 4b 节记录的事实是：新异常**不在 `app.py` 已有的 except 里**，
所以它直接冒到 `run_forever` 的 traceback。**"最后一行能读"不等于"用户看得到"**——
它的孪生兄弟 `PlaintextDatabaseWithKeyError` 早就享受了更好的待遇：
**先 `logger.error` 说一句，再 `raise` 保持非零退出**。

本轮给它同样的处理（`app.py` 新增 `except EncryptedDatabaseWithoutKeyError`）：

```text
ERROR sora refusing to start: state.db is encrypted but no page key is available
at this point in startup. If this install uses the vault, its key is derived from
the vault (a privacy vault must be unlocked; a convenience vault unlocks
automatically). Nothing was modified.
```

**真实启动验证**（不是只读代码）：`exit=1`、**`refusing to start` 这行在日志里**、
异常仍具名 → `KEYLESS_BOOT_EXPLAINS_ITSELF`。

并加一项静态测试固定这段处理：断言既有 `logger.error(`、又有 `raise`、
又有"Nothing was modified"——**将来谁删掉这个 except，测试会红**，
而不是让解释悄悄消失。

## 4d. 壳到底看得到什么？——量 `CORE_TAIL_LINES`（本轮第三步）

上一节验证了**Core 日志**里有那句话。但**壳从不看日志**：
Rust 监督器**只报最后 `CORE_TAIL_LINES`（=12）行**。

实测（真实启动、27 行输出、取末 12 行）：

```text
--- 第 4b 节版本（logger.error + raise）---
  stack-ish lines in the 12-line window: 6/12      <- 一半是调用栈
  final line: sora.store.db.EncryptedDatabaseWithoutKeyError: state.db is an
              encrypted database, but no page key is available ... Nothing was modified.
  refusing to start        : no    <- 我精心写的那行在窗口之外
  no page key is available : YES
  Nothing was modified     : YES
```

**结论要说准**：壳**确实拿到了完整解释**（三个关键短语都在最后那行），
所以用户并非"没有理由"——**但 12 行里有 6 行是调用栈，解释被埋在最后。**

**修法：这个条件改成干净退出（不打印 traceback）**——
`logger.error(...)` 之后 `raise SystemExit(1) from None`。理由写进代码注释：
**这个条件是完全已知的结构状态，那句话就是全部信息**；
traceback 只增加噪声，不提供诊断价值（它的孪生兄弟保留 traceback 是有用的，
因为它指向 codec 内部状态，那才是需要诊断的）。

**改后的实测**：

```text
  stack-ish lines in the 12-line window: 0/12
  final line: ERROR sora refusing to start: state.db is encrypted but no page key is
              available at this point in startup. ... Nothing was modified.
  refusing to start / no page key is available / Nothing was modified /
  convenience vault unlocks automatically : 全部 YES
  exit=1
```

**并且把这条依赖关系固定成测试**：新增
`test_the_supervisor_tail_is_what_makes_the_clean_exit_matter`——
读 `core_process.rs` 的 `CORE_TAIL_LINES`，断言它在 4..40 之间，
注释说明**为什么这个数字决定了"干净退出"是否合理**
（太小则装不下那句话，太大则又会把调用栈装进来——两者都要重新测量）。
这样将来谁改了尾巴长度或把 `SystemExit` 换回 `raise`，测试会红。

## 5. 变异验证：3/3 杀死，而第一个幸存者补出了缺的测试

```text
MUT1 关掉守卫（if False）        -> killed by [encrypted_without_key_is_named]
MUT2 去掉"文件非空"判断          -> killed by [empty_file_not_mistaken]
MUT3 去掉"不是明文"判断          -> 第一次 SURVIVED，补测试后 killed
```

**MUT3 的第一次幸存是真缺口**：去掉加密判断后守卫会变成"文件存在就拒绝"，
但当时**没有任何测试构造"启动前就存在的明文库"**——
新建库在 check 时还不存在，空文件 size=0，两个测试都绕过去了。
补 `test_an_existing_plaintext_database_without_a_key_still_opens`
（**先写出一个真明文库再 create_engine**）后 MUT3 被杀死。

另外：**MUT1 第一次报 `<error>`**——我删掉整个 `if` 块却留下孤立的 `raise`，
**模块无法解析**，那是 collection error 不是行为学杀死。
改成 `if False:` 并先用 `ast.parse` 证明可导入，才拿到真的一杀。
（同 §6.148/§6.155/§6.159/§6.170 的纪律：异常先诊断。）

## 6. 未做与边界（重要）

- **结构问题没修**：`create_engine` 依然在保险库之前，
  **所以"转换后的保险库安装能否启动"仍然取决于产品决策**。
  本轮只改了**报告**，没改**行为**（仍然拒绝启动）。
- **便利模式转换后同样会撞这个错误**：本轮实测用的是 `SORA_DB_KEY` 场景，
  **没有实测"便利保险库 + 已加密库 + 启动"**——按同样推理它也会拒绝，
  但**未直接测量**。
- **没有 UI 面**：这个错误只出现在 Core 启动日志里；壳会显示"core 启动失败"，
  **还没有把这条解释送到用户眼前**（`core_status` 已有 `error` 字段，
  **但没有验证它包含这条消息**）。
- 既有开放项不变：真断电未测、跨机恢复需第二台机器、归档目录只留最近一份、
  `conversion_supported` 只看环境变量。
