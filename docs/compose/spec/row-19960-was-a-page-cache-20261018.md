# 第 19960 行：一个 SQLite 页缓存太小导致的门失败，被误读成路径问题三轮

日期：2026-10-18（本目标第 43 回合）
本片性质：把上一片「定位到行但没修」的那个红门修好
状态：**`loop_lag` 现在真的绿了**；19 个被 `--quick` 跳过的成员全部验证过

## 1. 症状与误导

```text
sqlite3.OperationalError: unable to open database file
```

这条报错的**标准含义是「临时根不可用」**（项目交接文档里明确记着），
所以前几回合一直在往那个方向查。**方向错了三轮。**

实测把它逐一排除：

| 假设 | 怎么否掉的 |
|---|---|
| 临时根不可写 | 换成可写的外部 TEMP，**照样在第 19960 行失败** |
| `pin_scratch_root()` 返回 None 导致 | 同上，失败点不变 |
| 磁盘满 | C: 还有 111.9 GB |
| SQLite 需要 spill 文件 | 纯 `sqlite3` 在同一路径写 20000 行**成功** |
| 连接池 / 多连接 WAL | 三连接各开 WAL，实测正常 |
| `connect` 事件里那四条 pragma | bare engine + 完全相同的四条 → **20000 行 OK** |
| WAL 自动 checkpoint | `wal_autocheckpoint=0` 与 `=100000` 都**同点失败** |

## 2. 真正的定位过程

关键一步是**换成「已迁移的 schema」**：

```text
bare engine + 四条 pragma，单表 schema   -> 20000 行 OK
bare engine + 四条 pragma，迁移后 schema -> 第 19960 行失败
schema 规模：97 张表 / 136 个索引 / 4 个触发器
```

**是 schema 让每行的字节数变大**，不是 engine。

然后是两个决定性实验：

**① 改 payload 长度，看失败点在不在同一个「行」**

```text
payload= 10 字符 -> 第 19960 行失败
payload= 40 字符 -> 第 19960 行失败
payload=120 字符 -> 第 17685 行失败     ← 更早
```

**失败点跟着字节走，不跟着行数走。**

**② 改页缓存大小**

```text
cache_size=-2048  (2 MB, 默认) -> 第 19960 行失败
cache_size=-8192  (8 MB)       -> 第 19960 行失败
cache_size=-16384 (16 MB)      -> 20000 行 OK
cache_size=-32768 (32 MB)      -> 20000 行 OK
cache_size=-65536 (64 MB)      -> 20000 行 OK
```

**阈值在 8 MB 与 16 MB 之间。** 这是页缓存（内存、每连接），
不是文件大小限制：**单个大事务中途需要换页到磁盘时失败**，
而 SQLite 报的是「打不开文件」而不是「缓存不够」——这就是它像路径问题的原因。

**③ 另一个同样有效的绕法**（说明性质）：

```text
20000 行分成 1000 行一个事务 -> 全部成功
```

## 3. 修法

`store/db.py` 的 `_CONNECTION_PRAGMAS` 加一条：

```python
"PRAGMA cache_size=-16384",   # 16 MB；实测最小可用值
```

选 16 MB 是因为**它是实测能通过的最小值**，不是因为它圆整。
这个 pragma 作用于每个池化连接，所以不存在「只有某些连接够大」的情况。

## 4. 我也修掉了自己上一片引入的一个 bug

修完 cache_size 后 `loop_lag` 仍然失败，但**失败位置变了** —— 变成
`reset_active` 里打开数据库失败。原因是上一片我给 `try/finally` 加了
`dispose_engine(lineage_engine)`，而 `reset_active` 在 `with` 块**之后**
还要用 `lineage._engine`：

**我把一个还需要的引擎提前关掉了。** 上一片那次运行之所以"看起来对"，
是因为 20000 行插入更早就失败了，根本没走到 `reset_active`。
**修好一个 bug 之后，下一个 bug 才露出来。**

## Verification

| 项 | 结果 |
|---|---|
| `scripts/loop_lag.py` 直接跑 | **exit 0**，真实读数：20000 行 + 64 MiB 对象，max lag 6.0 ms |
| 通过真正的门 | `perf_all.py --only loop-lag` → **`[ ok ]` / `PERF_ALL_OK`** |
| 新增用例 | **3 passed**（`tests/test_store_connection_pragmas.py`） |
| 全量 pytest | **2942 passed / 0 failed** |

**被 `--quick` 跳过的 19 个成员现在全部验证过**：13 个绿（上一片）+ 
`loop_lag` 绿（本片）+ 前几片已单独验过的 `shell_build` / `shell_cargo_test` /
`frozen_smoke` / `e2e_ui` / `e2e_skills`。

### 可证伪性（实测，其中一条结论要写明）

把 `"PRAGMA cache_size=-16384"` 那一行删掉再跑两条用例：

```text
常量检查（读 _CONNECTION_PRAGMAS 并断言 >= 16384KB） -> RED   ✓
20000 行批量插入用例                                -> GREEN ✗ 没有区分
```

**第二条用例不加 pragma 也是绿的**，原因已实测：这个失败是
**内存压力**阈值，不是纯字节数——`loop_lag.py` 在**新进程**里第 19960 行触发，
而同样的插入在 **pytest 进程**里能跑完。所以：

- pragma 本身由**常量检查**固定住（它确实红了）；
- 批量插入用例只覆盖「迁移后的 schema 能吃下 20000 行单事务」这个邻近性质，
  **不声称能复现那个 bug** —— 这一点写进了用例 docstring。

**这一条是我这一回合唯一没有做到「用例可证伪」的地方，写在这里而不是藏起来。**

## 未做（写明）

- **16 MB 是在这台机器上实测的最小可用值**，没有在其它机器/其它 SQLite 版本上验证。
- **失败是内存压力相关的，不是纯字节上限**，所以用例里的复现不稳定；
  真正可证伪的固定子只有常量检查。
- **没有给「大事务」加任何保护**：仍然允许一个事务写入 20000 行。
- 报错信息仍然会误导下一个人（`unable to open database file` 指向缓存不足）。
  **只修了行为，没有改报错的可读性。**
- 两个历史挂起（第 3、32 回合）根因仍未知。
