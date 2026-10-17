# `--quick` 跳过的 19 个成员，这回合挨个真跑了一遍

日期：2026-10-18（本目标第 42 回合）
本片性质：把「没人跑过的门」变成「跑过了，结论明确」
状态：13 个成员确认绿；1 个（`loop_lag`）确认红**且原因定位到具体行**

## 1. 起因

前几回合反复撞到同一件事：`perf_all.py --quick` 跳过 19 个成员
（全部 shell e2e、冻结构建、8 个测量脚本），所以**快照绿 ≠ 全量绿**。
第 35–37 回合已经证明过它的代价（冻结构建留垃圾、Rust 门红了一整天）。

这回合把剩下的挨个跑一遍，得到**明确的绿/红清单**，而不是继续猜。

## 2. 跑出来的结果

| 成员 | 结果 |
|---|---|
| e2e_memory | **OK** 13 步 |
| e2e_qq_pairing | **OK** 7 步 |
| e2e_appearance | **OK** 11 步 |
| e2e_life_project | **OK** 12 步 |
| e2e_model_failure | **OK** 7 步 |
| e2e_copresence_shared | **OK** 8 步 |
| perf_baseline | **OK** |
| first_token | **OK** |
| cancel_latency | **OK** |
| turn_cost | **OK** |
| db_growth | **OK** |
| startup_time | **OK** |
| session_stability | **OK** |
| **loop_lag** | **FAILED**（见下） |

**13 个确认绿，58 条 e2e 步骤全过。** 加上前几回合已单独验过的
`shell_build` / `shell_cargo_test` / `frozen_smoke` / `e2e_ui` / `e2e_skills`，
`--quick` 跳过的 19 个里现在**只剩 `loop_lag` 是红的**。

## 3. `loop_lag` 的失败：定位到具体行，且不是路径问题

```text
sqlite3.OperationalError: unable to open database file
```

这个错误的**标准含义是「临时根不可用」**（交接文档里记过），所以我先按那条查。
但实测把它排除掉了：

| 假设 | 怎么否掉的 |
|---|---|
| 临时根不可写（本机已知条件） | 换一个**可写的外部 TEMP** 跑，**照样失败** |
| `pin_scratch_root()` 返回 None 导致 | 同上，失败点不变 |
| 磁盘满 | C: 还有 111.9 GB 空闲 |
| SQLite 需要 spill 文件 | 纯 `sqlite3` 在同一路径写 20000 行**成功** |

然后逐层缩小：

```text
plain sqlite3，同路径同数据      -> 20000 行 OK
raw aiosqlite，同路径同数据      -> 20000 行 OK
单个 SQLAlchemy 连接             -> 20000 行 OK
项目自己的 create_engine         -> 第 19960 行失败
```

**失败点精确到第 19960 行**（`range(20000)` 里倒数第 40 行），不是随机。
连接池也不是原因：三个连接、每个都开 WAL，实测正常。

**这一条我没有修**，理由写进了脚本注释：这个脚本的职责是测事件循环延迟，
不是调试 store。而且**换一台不复现的机器，任何 workaround 都会把真实的 store
问题藏起来**。失败是响亮的，并且指到了具体行号。

## 4. 顺手修掉的真缺陷：`loop_lag` 失败时泄漏临时目录

查这个 bug 的过程中发现，我自己刚才的检查制造了泄漏：

```text
core/sora-miglag-dc4tzb0b/   ← 失败的那次运行留下的
core/sora-miglag-nslec3pf/
```

原因：脚本用 `tempfile.mkdtemp()` 建目录，**全程没有任何清理**。
`mkdtemp` 不会自己删。

修法两层，缺一不可：
1. 用 `TemporaryDirectory(ignore_cleanup_errors=True)` 包住；
2. **在 `with` 退出前 dispose 所有 engine**，并且放在 `finally` 里。

第 2 层是必须的，而且我第一版漏了：`ignore_cleanup_errors=True` 会**吞掉**
删除失败，而 Windows 上打开的 SQLite 句柄正好让删除失败。实测：只加第 1 层，
失败后仍然留下 `state.db` / `state.db-wal` / `state.db-shm`。

原来的 `dispose_engine(engine)` 在 `if obj_mb` **之前**，所以 20000 行插入抛异常时
它根本没被执行 —— 这正是实际发生的那条路径。

## Verification

| 项 | 结果 |
|---|---|
| 失败路径清理 | 跑 `loop_lag`（会在 19960 行失败后）→ **无 `sora-miglag-*` 残留** |
| 成功路径清理 | 0 行迭代 + lineage → **无残留** |
| 13 个成员 | 见上表，全部 OK |
| `pytest test_temp_root + test_performance_catalog` | **34 passed** |
| lint / lint_scripts | 全绿 |

## 5. 这回合我写错的东西（都记下来）

1. **一个自己不会触发的守卫**：我加了一段「临时根不可写就打印原因并退出 2」的
   逻辑，然后实测发现——往 `core/` 写文件**是成功的**，所以那段守卫永远进不去。
   **一个不可能失败的守卫比没有守卫更糟**（和上一回合的 `_inside` 是同一类），
   已删除，改成在真正失败的地方写注释。
2. **`git show > file` 写出 UTF-16**，读回来 `UnicodeDecodeError`。
   改 `[System.IO.File]::WriteAllText` + `UTF8Encoding($false)`。
3. **PowerShell 内联 `python -c` 又一次被引号吞掉**（多行 SQL 字符串）。
   改成写 `.py` 文件。这是本会话第 N 次。

## 未做（写明）

- **`loop_lag` 的第 19960 行失败没有修**，只定位到「项目 engine 独有、
  raw aiosqlite 和单连接 SQLAlchemy 都正常」。这需要单独一片深入 store。
- **`--quick` 仍然跳过 19 个成员**：本片只是把清单变成了事实，
  没有改 `--quick` 的语义（那是刻意的取舍，hook 注释里写明）。
- 8 个测量脚本我只验了**能跑通**，没有校验读数是否合理
  （例如 `db_growth` 投影 50 轮/天一年 439 MiB 是否符合预期）。
- 两个历史挂起（第 3、32 回合）根因仍未知。
