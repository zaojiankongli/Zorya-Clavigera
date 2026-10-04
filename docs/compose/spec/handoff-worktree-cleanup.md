# Handoff — 工作树清理（已完成）

上一份同名文档（`handoff-worktree-cleanup-blocked.md`，记录 `pwsh` 全不可用、
清理未开始）已被本次会话取代并删除：那个阻断在本次会话里**没有复现**
（每个 `pwsh` 调用都正常返回），因此文档里的恢复计划已执行完毕。

## 终态

| 项 | 清理前 | 清理后 |
|---|---|---|
| `git worktree list` | 27（主树 + 26 个） | **1**（只有主树） |
| 本地分支 | 27 | **2**（`master` + `rescue/worktree-cleanup-20261005`） |
| `.git/worktrees/` 管理目录 | 26 个 | 0（`git worktree prune` 后） |
| `shell/src-tauri/target/` | 9.2 GB | 已回收 |
| C: 可用空间 | 59.6 GB | **71 GB** |
| 未提交改动 | 12 改 + 3 未跟踪 | 已提交（见下） |

## 做了什么

1. **先救内容，再删树。** 26 个 worktree 的 `HEAD` 全是 `master` 的祖先、
   `master..HEAD` 为空，但其中两个带着**只存在于工作区**的残留：
   - `confident-boyd-2127e2`：`docs/plans/2026-09-29-overall-plan-and-slices.md`
     （36 KB）——`master` 里没有这个路径，`git worktree remove` 会直接销毁它。
   - `codex-docs-reconcile-1242d86`：三份文档的工作区改动，与主线**双向分歧**
     （不是简单过时）。
   两者原样存入 `rescue/worktree-cleanup-20261005`（该分支**未并入 master**，
   是删除之所以可证明无损的依据）：
   - `docs/plans/2026-09-29-overall-plan-and-slices.md`
   - `docs/_quarantine/codex-docs-reconcile/{README.md,forward-plan-after-m5.md,sora-overall-plan.md,sora-overall-plan.diff}`

   取回方式：`git show rescue/worktree-cleanup-20261005:<path>`，或
   `git checkout rescue/worktree-cleanup-20261005 -- <path>`。

2. **提交在途 WIP**（`226237e`）：`activity_execution.py` 的来源存在性门
   （审计 F-4）+ `tests/test_step_source_gate.py` 等。ruff 绿、本轮 12 个测试
   文件 137 passed。

3. **回收 9.2 GB 的 Rust `target/`**：gitignored、未被跟踪、可由 `cargo` 再生；
   `shell_build.py` 只跑 `pnpm build`（vue-tsc/Vite），不依赖它，故删除不会
   破坏任何门（代价只是下次 Rust 构建变冷）。

4. **删除 26 个 worktree + 26 个已合并分支**，`git worktree prune` 清掉管理目录。
   `git fsck` 只剩 dangling blob（stash 操作的正常垃圾），无损坏、无缺失对象。

5. `.gitignore` 补上 `.workbuddy/`（本地会话记忆，与已忽略的 `.mimosa/`、
   `.slim/` 同类；此前只是碰巧没被跟踪）。

## 未做 / 遗留

- **`rescue/worktree-cleanup-20261005` 尚未处置。** 它保存着上面那份 36 KB 计划
  文档与三份分歧文档，**需要人来决定**：并入主线、还是确认无用后删除该分支。
  在决定之前不要删它。
- **`RetentionStore.apply_retention()` 在 50k 积压下失败**（既有缺陷，非本次清理
  引入）：`sqlite3.OperationalError: unable to open database file`
  （SQLITE_CANTOPEN），失败语句是
  `UPDATE reflections SET status='invalidated' WHERE rowid > ?`。
  已在 stash 掉当轮改动后于 HEAD 复现。定位见下节。

## 既有缺陷：保留策略在真实积压下的 SQLITE_CANTOPEN

对应测试 `tests/test_perf_hotpaths.py::test_capacity_archival_costs_statements_per_chunk_not_per_row`
（50k 行、33,333 活行、上限 100）**一直是红的**。

已排除：磁盘满（70 GB 可用、50 MB 写入正常）、权限（`-shm` 可写）、TEMP 盘
（工作区目录同样复现）、SQL 形状本身（纯 sqlite3 同 schema 同工作量成功）。

已定位的触发条件：

- 同一 schema、同一工作量，**纯 sqlite3 成功**，经 `sora.store` + aiosqlite **必失败**。
- 失败与 **WAL 大小**相关：成功时 WAL 约 235 KB，失败时约 1.13 MB；
  `-shm` 恒为 32768 字节（WAL-index 只有一档）。
- 改 5 行索引列 OK；改 450 行**非**索引列 OK；改 450 行 `status`
  （`0036_reflection_archive_index` 建的部分索引列）FAIL。
  → 即**大批量部分索引维护**把 WAL 顶过阈值。
- 阈值**不锐利、且随进程漂移**：同一形状下 700 行 FAIL / 750 行 OK / 800 行 FAIL；
  逐行 INSERT 在 15,000 行 OK、20,000 行 FAIL，但换一次跑 18,000 又 OK。
  说明还牵涉时序/资源争用，不只是行数——所以**不要**把这个数字当常量写进断言。

### 同一根因的第二个受害者：`scripts/loop_lag.py`

`loop_lag.py` 逐行插入 20,000 条 message 时抛**同一个** `SQLITE_CANTOPEN`
（`m19960` 处），并在 `stash` 掉本轮改动后于 HEAD 复现，同样与本次清理无关。
它只被 `lint_scripts.py` 检查、不在 `perf_all.py` 的 registry 里，所以**没有门
在跑它**，一直没暴露。

两个受害者指向同一条规则：**大批量写入把 WAL 顶过某个约 1 MB+ 的规模时，
经 aiosqlite 的连接会 `SQLITE_CANTOPEN`。** 纯 sqlite3 复现不出。

按本仓约定，**这不许被标成"既有问题"当背景噪声**：持续失败的门是待办。
下一步建议：查 aiosqlite 在该连接上的 WAL-index 重建/关闭时序，
或考虑把大批量写入分批提交（与 `323270f` 分块归档同思路）。

