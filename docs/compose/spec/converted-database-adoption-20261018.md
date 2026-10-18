---
feature: converted-database-adoption
status: new capability (guarded adoption); 7 tests; NOT wired to boot
updated: 2026-10-18
baseline: 未提交工作树
---

# 「能被识别」不是「会被清掉」——补上推广这一步

## 1. 起因：上一轮自己写下的那条尖边

上一轮（§6.158）证明了**截断的转换产物会被可读性探针判 False**，
于是写下一句诚实的话：

> **「能被识别」≠「会被清掉」**——证明了半成品**读不出来**，
> 但**没有写"推广前必须删除残留 `dest`"的逻辑或测试**。

**本轮把这一步补上。** 一个只能产出候选文件、却没有任何东西能安全把它
变成"活的数据库"的原语，**在真正接线时等于没写完**：
谁来验、谁来留后路、谁来清残留，三件事都没有。

## 2. 做法：复用 `backup.py` 那个已经验证过的形状

`backup.py` 的 `restore_backup`（§6.22 起）已经把"整库替换"这件事做对过一次，
形状是：**建 tmp → 归档现场做 rollback → 清陈旧 WAL/SHM → 原子 replace**。
`adopt_converted_database` **照抄这个形状**，而不是另发明一套：

```text
1. 先用钥匙验候选（读不出 → 删掉候选，活库一个字节都不动）
2. 归档活库（含 -wal/-shm）到 rollback_dir
3. 删掉活库的陈旧 -wal/-shm（旧 WAL 属旧库，和新主文件配对会描述已不存在的页）
4. Path.replace 原子替换
5. 第 2 步之后任何失败 → 把归档放回去
```

**转换产物本身就是暂存区**：要么被提升（就不存在了），要么被删除，
**所以没有额外的临时文件会泄漏**。

**三条拒绝**（都是实测到的风险，不是假想）：

| 情况 | 行为 | 为什么 |
|---|---|---|
| 候选不存在 | 报 `missing`，不动任何东西 | 常态分支，不该写盘 |
| 候选读不出来 | **删掉候选**，活库不动 | 这就是"清掉"那一步；留着会让下次撞"目标已存在"，也可能被误提升 |
| 活库已加密 | 拒绝 | 替换它需要**它自己的钥匙**，本函数不接收；硬换等于毁掉一个金库保护库且无退路 |

另有 `sweep_converted_leftovers()`：**被 kill 的推广只在下次启动时才能清**，
逐一删除、失败吞掉——**一个删不掉的文件不能挡住启动，也不能挡住其他文件被清**
（与 `backup.py` 的 restore sweep 同一推理）。

## 3. 验证：三种结局都量了

```text
=== A: 好候选 ===
  result             : {'adopted': True, 'reason': None, ...}
  live is plaintext  : False        (预期 False)
  rows via key       : 100          (预期 100)
  converted consumed : True         (预期 True)
  rollback copy      : exists，是明文，且与原文件**逐字节一致**

=== B: 截断候选 ===
  result             : {'adopted': False, 'reason': 'converted file unreadable; removed'}
  truncated removed  : True         (预期 True)
  live untouched     : True
  live plaintext rows: 100          (预期 100)

=== C: 活库已加密 ===
  result : {'adopted': False, 'reason': 'live database is not plaintext; refusing to replace'}
  live untouched : True
  candidate kept : True
ADOPTION_OK
```

**C 第一次没测到**：上一版探针里候选被 rename 到活库路径，
于是先撞上"候选不存在"那条、**我本来想验的守卫根本没跑**。
**够不着的守卫不算守卫**——重建成"活库已加密 **且** 有一个真实可读的候选"，
才得到 `GUARD_REACHED`。

## 4. 变异验证：4/4 全杀，而其中一个幸存者教会我一件事

```
MUT1 不再删除读不出的候选      -> killed by test_an_unreadable_candidate_is_refused_and_removed
MUT2 不写 rollback 归档        -> killed by test_a_rollback_copy_of_the_plaintext_original_is_kept
MUT3 不删陈旧 WAL/SHM          -> 第一次 SURVIVED，修好后 killed
MUT4 去掉"活库已加密"守卫      -> killed by test_adoption_refuses_when_the_live_database_is_already_encrypted
```

**MUT3 第一次幸存，而原因不是"零覆盖"，是"我的变异是 no-op"**——
诊断脚本显示：**转换这一步本身就把种下的 sidecar 删掉了**
（导出要打开活库连接，SQLite 在打开时清掉陈旧 `-wal`/`-shm`）。
我把 sidecar **种在转换之前**，于是推广阶段的清理块**有没有都一样**。

**修的是测试，不是产品代码**：把 sidecar **改种在转换之后**，
这样只有推广的清理块能删掉它们。重跑 → **MUT3 被
`test_stale_wal_and_shm_are_dropped_before_the_swap` 杀死**，4/4 全杀。

这与 §6.148/§6.155 的教训同型：**幸存者可能是死代码、零覆盖、或变异本身是 no-op，
三者应对方式完全不同**——先诊断，再改。

## 5. 新增 7 项测试

`tests/test_converted_database_adoption.py`：
验证通过的候选被提升且**行还在**（只断言 `adopted: True` 会在库被写坏时也通过）；
**rollback 归档是原文件的逐字节原件**（不是重新导出，重新导出可能悄然不同）；
读不出的候选**被拒绝且被删除**、活库不变且仍可读；
**活库已加密时拒绝**且不毁候选；
候选缺失时**不归档不改动**；
**陈旧 WAL/SHM 在替换前被丢掉**（种在转换之后）；
**残留清扫**只碰转换残留、绝不碰活库。

## 5.1 补测：不静默时到底会发生什么（同日）

上一版把这条写在"未做"里：**"没有在活跃 writer 存在时测过"**。
本轮把它量掉，**结果既是一个好消息，也是一个我自己的排序 bug**。

**好消息：Windows 让"不静默"失败得安全。** 持有打开的句柄时，
`Path.replace` 抛 `PermissionError`，推广被**拒绝**，活库保持明文，
**已提交的行一行不少**：

```text
result            : {'adopted': False, 'reason': 'swap failed: PermissionError'}
live is plaintext : True          <- 活库仍是原文件
rows via old handle : 25
rows via a fresh handle : 25      (was 25 before adoption)
NO LOSS
```

**也就是说，"调用方必须先停下所有连接"这条纪律，在 Windows 上由文件锁强制执行。**
（这**不等于**可以省掉这条纪律：其他平台的替换语义不同，且**锁只保护"替换"这一步**。）

**坏消息：我的第 3、4 步顺序错了。** 原实现是"**先删 `-wal`/`-shm`，再 replace**"。
`-wal` 里可能有**已提交但尚未 checkpoint** 的行；**先删就等于在可能失败的替换之前
先把它们毁掉**，而调用方只会收到一句"refused"。

这次**没丢数据**，纯粹是因为 Windows **先让 replace 失败**（`unlink` 也失败了），
**顺序上的侥幸不能当作正确性**。

**修法：把删 sidecar 挪到 replace 成功之后**，并且把"失败在哪一步"如实回报：

- 替换失败 → `reason="swap failed: <Exc>"`，并**先把归档放回去**（活库绝不能缺失）。
- 替换成功、但某个 sidecar 删不掉 → **`adopted: True` 且带 `leftover_sidecars` 列表**，
  不再静默——旧的 `-wal` 留在新主文件旁边描述的是**已经不存在的页**，
  调用方必须知道。

**验证（正反两面都量）**：

```text
=== 成功路径 ===
planted stale sidecars: wal=True shm=True
adopted              : True
-wal/-shm after      : False / False
leftover_sidecars    : None
rows via key         : 30        -> SUCCESS_PATH_OK

=== 把顺序改回旧版（变异）===
旧顺序 killed by ['test_a_refused_swap_does_not_destroy_committed_wal_rows']
restored: True
```

**新增 2 项测试**（共 9 项）：
`test_a_refused_swap_does_not_destroy_committed_wal_rows`
（持有句柄 → 替换被拒 → **已提交的 WAL 行必须一行不少**）
与 `test_successful_adoption_still_clears_stale_sidecars`
（顺序改了，成功路径**仍必须**清 sidecar）。
**变异证明**：把顺序改回旧版，**正是第一项把它杀死**。

## 5.2 更严重的：**空闲的 engine 会让推广"成功"并把 engine 弄坏**（同日）

上一节量的是"**有连接被检出**"。但生产里真正会遇到的形态是 **Core 里有一个活着的
engine**（`app.py:216` 建好、活整个进程）。而"有 engine"和"有连接被检出"**不是一回事**，
两者结果**完全相反**：

```text
=== (a) 有连接被检出 ===
  adoption with a checked-out connection: False (swap failed: PermissionError)
  db still plaintext: True
  that connection still reads: 5 rows          <- 安全拒绝，连接没受影响

=== (b) engine 存在但空闲（没有连接被检出）===
  adoption with an idle engine: True (None)
  db still plaintext: False
  engine BROKEN after adoption: DatabaseError: (sqlite3.DatabaseError)
                                 file is not a database
```

**（b）是"成功但把 engine 弄砖了"，比拒绝更糟。** 根因：`create_engine` 在**创建时**
就决定了这是一份明文库还是加密库，**它不会重新看文件头**——所以文件被换成密文之后，
那个 engine 的连接创建器仍在按明文打开，下一次查询就 `file is not a database`。

**Windows 的文件锁救不了这一格**：没有打开句柄时替换**会成功**。
也就是说上一轮我依赖的那条"文件锁会拒绝"**只在 (a) 成立**，
**不能覆盖 (b)**。

**修法：把"没有 engine"变成调用方必须显式声明的参数**（`caller_has_no_engine`），
不传就**拒绝**。这不是形式主义——库无法可靠地探测"进程里有没有 engine"，
所以让调用方陈述，并**让自然接线方式变成 `apply_pending_restore` 那个形状：
现在暂存，下次启动在 engine 打开之前推广**。
**因此"IPC 里点一下就转换"在进程内不可能正确**——这不是没做，是**不能那样做**。

**新增 2 项测试**（共 11 项）：
`test_adoption_refuses_unless_the_caller_states_there_is_no_engine`
（不声明→拒绝、活库逐字节不变、候选保留）
与 `test_the_refusal_happens_before_any_side_effect`
（守卫必须**早于**归档与删除，否则"拒绝"仍会留下垃圾或毁掉好候选）。
**变异证明**：把守卫整段删掉 → **两项测试同时把它杀死**。

## 6. 未做与边界（重要）

- **仍然没有接进启动流程**，也**没有 IPC/UI 入口**：
  本轮补的是"能安全推广"的能力，**不是"用户点一下就能加密"的产品功能**。
  真正接线还要决定：**什么时候**做（首次启动？用户明示？）、
  **engine 已持有连接时如何收尾**。
- **"不静默会被拒绝"已实测（Windows），但纪律仍必须写明**：
  §5.1 证明持有句柄时替换抛 `PermissionError`、数据不丢；**但这不是可移植的保证**
  ——别平台的替换语义不同，而且**锁只覆盖替换那一步**。
  §5.2 进一步证明：**"有 engine 但没有连接被检出"这一格，文件锁完全不生效**，
  替换会成功并把 engine 弄坏；所以真正的守卫是**调用方显式声明**，不是锁。
  **本函数仍不主动检测活跃 engine**（库做不到），只要求调用方陈述。
- **rollback 归档没有上限**：每次推广都留一份整库副本，
  **没有轮转/清理策略**，反复推广会累积磁盘占用。
- **`sweep_converted_leftovers` 是 best-effort**，**没有测试"一个删不掉的文件
  不影响其他文件被清"**（现有测试只覆盖全部可删的情况）。
- **"sidecar 删不掉"这条新分支没有测试**：`leftover_sidecars` 只在**替换成功、
  但 unlink 失败**时才出现；**没有构造出这个状态的测试**（需要跨平台的文件锁行为，
  本机没构造成功）。
- **仍然没有跨机/跨用户恢复验证**（§11.6 验收要求，需第二台机器）；
  **没有测 GiB 级库**。
- 前几轮开放项不变：`SORA_DB_KEY` 与 vault **优先级**、`public_export` 未接线、
  `keep_days` 未接 IPC、真 QQ 凭据验收未做、Windows Hello 未做。
