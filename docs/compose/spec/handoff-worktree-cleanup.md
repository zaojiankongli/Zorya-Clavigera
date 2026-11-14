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

- **`rescue/worktree-cleanup-20261005` 已处置（2026-10-05 收尾轮，已删分支）。** 五个文件
  全部并入 master，`git diff rescue -- <这五条路径>` 为空（逐字节相同）之后才删分支，
  所以删除是无损的：
  - `docs/plans/2026-09-29-overall-plan-and-slices.md` 保留在原路径。它自己写明
    「定位：执行排序文档，**不是新的路线图**」，编号沿用路线图 §11.1–11.10，
    与同目录 `2026-09-26-*` 两份同级、排在权威层级最末，不会被误读成第二份路线图。
  - `docs/_quarantine/codex-docs-reconcile/` 四件（README、forward-plan-after-m5、
    `sora-overall-plan.md`、`sora-overall-plan.diff`）按原样进 quarantine。README 自称
    基线 `1242d86`、更新 2026-09-19，比 master 现有的 `docs/README.md` 与路线图旧，
    且当时判定为双向分歧，所以只作对账凭据，不参与权威层级、不被任何索引引用。

- **`RetentionStore.apply_retention()` 在 50k 积压下失败**（当时判为既有缺陷）：
  `sqlite3.OperationalError: unable to open database file`
  （SQLITE_CANTOPEN），失败语句是
  `UPDATE reflections SET status='invalidated' WHERE rowid > ?`。
  已在 stash 掉当轮改动后于 HEAD 复现。定位见下节。
  **门禁轮更正：这一条不是产品缺陷，也不是保留策略路径**——语句是测试夹具自己的，
  根因是临时目录，已在 `tests/conftest.py` 与 `core/scripts/perf_all.py` 修掉，
  全量测试由 1 failed 变 0 failed。

## 既有缺陷：保留策略在真实积压下的 SQLITE_CANTOPEN

> **本节的定位已被下面两节取代。** 保留下来是因为发现过程本身有用，但结论是错的：
> 「已排除」里那条 *TEMP 盘（工作区目录同样复现）* 恰恰就是根因，
> 而失败语句在测试自己的夹具里，`RetentionStore.apply_retention()` 从未被执行。
> 归因实验与修复见「泄漏的根因」与「那条红门是环境产物」两节。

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

## 泄漏的根因：临时目录落回仓库（2026-10-05 门禁轮查实）

上一节把 `SQLITE_CANTOPEN` 归到「WAL 顶过阈值」，但那不是根因。**根因在本机的
临时目录，而且它就是前面三个提交反复在补的「临时库泄漏进仓库」这一类症状的源头。**

机制（每条都在本轮实测过）：

- CPython 的 `_get_default_tempdir()` 判断候选目录能不能用，靠的是**在里面建一个文件**
  （`os.open(..., _bin_openflags)`）。
- 本机 `%TEMP%` 根目录对 agent 派生的子进程**允许建目录、拒绝建文件**
  （`os.makedirs` OK，`os.open`/`open(...,'w')` 一律 `PermissionError`）；
  `C:\WINDOWS\Temp`、`c:\temp` 同样拒绝建文件。
- 候选列表的最后一项是 `os.curdir`。于是全部候选失败后 `tempfile.gettempdir()`
  返回**当前工作目录**——pytest 的 `tmp_path` 根（`pytest-of-<用户>/`）与脚本的
  `mkdtemp` 就这样落在仓库里。
- 读数：`core/pytest-of-饶策/` 一个目录 817 MB；`%TEMP%` 根下 `sora-*` 残留 7,598 个
  目录 1,058 MB；本轮连同前者一共回收 **1.9 GB**（`FREED_MB 1906.9`）。

规避与验证：

- 把 `TMPDIR` 指向一个**由 Python `os.makedirs` 创建**的目录（同类位置里，命令行
  `mkdir` 建出来的目录子进程仍然不能建文件），`gettempdir()` 就落到仓库外；
  实测子进程读回 `C:\Users\…\Temp\sora-probe-dir\gate-tmp`。
- 基线那轮门禁（还靠 `TMPDIR` 手工指路时）前后 `git status --short` 只有当时有意修改的
  `.gitignore`，没有新增 `pytest-of-*`／`sora-*` 泄漏；栅栏装上之后同一检查在
  不带任何环境变量的全量门禁上重复成立。
- `.gitignore` 补 `pytest-of-*/`（`git check-ignore -v` 命中该规则）。
  这是兜底，不是修复：真正的修复要么让 `%TEMP%` 根允许子进程建文件，
  要么让测试与测量入口显式指定临时根。

## 那条一直红的门：位置订正

旧写法「保留策略在 50k 积压下失败」把位置写错了。抛 `SQLITE_CANTOPEN` 的语句
`UPDATE reflections SET status = 'invalidated' WHERE rowid > :first` 是**测试自己的夹具行**
（`tests/test_perf_hotpaths.py:693`，用来把 16,667 行标成被遗忘的行），
此时 `RetentionStore.apply_retention()` 还没被调用——被测代码一行都没跑。

归因实验（单变量：SQLite 能在哪里建临时/溢出文件）如下，结论与上一节相反。

## 那条红门是环境产物，不是产品缺陷（2026-10-05 归因实验）

实验脚本与原始输出当时落在仓库外的临时目录里（临时目录的性质见上一节），跑完随缓存一起清掉了；
下表是当时逐臂的读数。现在**复现这条归因不需要任何临时脚本**：`SORA_TEST_SCRATCH_GUARD=off`
就是「A 臂」，去掉它就是「B 臂」，两条命令的差别只有环境变量。每一臂跑的是**整个**
`tests/test_perf_hotpaths.py`，不是单条测试：

| 臂 | `TMP`/`TEMP` 指向 | `SQLITE_TMPDIR` | 结果 |
|---|---|---|---|
| A | `%TEMP%` 根（子进程不可建文件） | 未设 | **1 failed, 25 passed**（EXIT=1） |
| B | 仓库外、Python 建的目录（可建文件） | 同一目录 | **26 passed**（EXIT=0） |
| C 负对照 | 另一个不可建文件的目录 | 未设 | **1 failed, 25 passed**（EXIT=1） |
| D | 可建文件的目录 | 未设 | **26 passed**（EXIT=0） |


读数要点：

- A 与 C 的失败语句逐字相同：`UPDATE reflections SET status = 'invalidated' WHERE rowid > ?`，
  参数 `(33333,)`，抛点在 `aiosqlite/core.py:63`。这条语句是**测试自己的夹具行**
  `tests/test_perf_hotpaths.py:693`，此时 `RetentionStore.apply_retention()` 一行都没跑。
- C 是负对照：换一个同样不可建文件的目录仍然失败 ⇒ 让 B/D 翻绿的不是「设了个环境变量」，
  而是「临时目录能不能建文件」这一件事。
- D 说明连 `SQLITE_TMPDIR` 都不需要：Windows 上 SQLite 走 `GetTempPathW`，读的是 `TMP`/`TEMP`。
- 第二个受害者 `scripts/loop_lag.py` 同因同果：A 臂在 `m19960` 抛同一个
  `unable to open database file`；B 臂跑完 20,000 行并出读数
  （`prepare_migration (current)` 189.9 ms、max lag 11.4 ms）。

所以：

1. 上一节「大批量写入把 WAL 顶过阈值」的定位**是错的**。真正的变量是临时目录的写入权限；
   「700 行 FAIL / 750 行 OK」那种随进程漂移的阈值，是「这一步要不要落临时文件」的边界，
   不是一个可以写进断言的行数。本节取代上一节的结论。
2. 产品侧没有被这条门掩盖的缺陷：B/D 臂下 50k 积压的保留策略整条通过，即测试那四条断言都成立
   （归档计数 `live - ceiling`、活行正好停在 100、16,667 条被遗忘的行状态未动、
   `COUNT` 的计划里出现 `IDX_REFLECTIONS_ACTIVE_CREATED`、总语句数 ≤ 200）。
3. 但这条门在本机默认环境下**仍然是红的**，按仓规不许当背景噪声。已按下一条修掉：
   把测试与测量入口的临时根**显式化**，而不是依赖每台机器的 `%TEMP%` 恰好可用。
   产品代码一行未动——真实用户环境下 Core 由壳启动，`%TEMP%` 本来就是用户可写的目录，
   这条失败只出现在 agent 沙箱派生的子进程里。

## 已修：临时根显式化（2026-10-05）

改的是门禁入口，不是被测代码：

- `tests/conftest.py`：`_pin_scratch_root()` 在收集之前跑一次。只有当
  `tempfile.gettempdir()` 落回仓库内才动手——此时在本进程原来的 temp 根下建一个
  `sora-test-scratch/`（**由本进程创建的目录**才允许建文件，这是上面实测出来的性质），
  建一个探针文件确认真能写，然后把 `TEMP`/`TMP` 与 `tempfile.tempdir` 一起指过去。
  `TEMP` 必须改，因为 Windows 上 SQLite 走 `GetTempPathW` 读的是 `TMP`/`TEMP`；
  只改 `TMPDIR` 只能救 `tmp_path`，救不了批量写。
- `core/scripts/perf_all.py`：同一条判断在派发子进程之前做一次，改的是父进程环境，
  18 个测量脚本与 node e2e 全部继承。
- `tests/test_temp_root.py`：三条不变量——`tempfile.gettempdir()` 不在仓库内、
  `tmp_path` 不在仓库内、SQLite 用来放溢出文件的目录（`SQLITE_TMPDIR`→`TMP`→`TEMP`→`TMPDIR`）
  不在仓库内**且真的能建文件**。
- 逃生口 `SORA_TEST_SCRATCH_GUARD=off` 只为验证栅栏会咬人而存在。

红绿对照（同一条命令，只切换开关）：

| | `../tests/test_temp_root.py` + 那条保留策略测试 |
|---|---|
| `SORA_TEST_SCRATCH_GUARD=off` | **4 failed**（三条不变量 + 保留策略；前两条 `AssertionError`，第三条 `PermissionError`，第四条 `unable to open database file`） |
| 默认（开关不开） | **4 passed** |

写第三条断言时先错过一次：最初的版本用 `:memory:` 连接 + `PRAGMA temp_store=FILE` +
临时表，负对照下**照样绿**——`PRAGMA database_list` 显示这种连接的 temp 槽位文件名为空，
根本没写出，于是那条守卫是装饰。改成直接在被拒目录里建文件才会红。

`ruff check src ../tests scripts ../scripts` 通过（改完 E501 两次超标也一并修掉）。


## 门禁终态读数（2026-10-05）

| 门 | 命令 | 读数 |
|---|---|---|
| lint | `uv run ruff check src ../tests scripts ../scripts`（ruff 0.16.8，与 `uv.lock` 一致） | `All checks passed!`，EXIT=0 |
| 全量测试（改动前基线） | `uv run pytest`，临时根仍落回仓库 | **1 failed, 1708 passed, 9 skipped, 3 xfailed, 2 warnings in 432.52s**，EXIT=1；唯一失败就是那条归因实验里的 A 臂形状 |
| 全量测试（加了临时根栅栏之后） | `uv run pytest`（`core/` 下无参跑，不加任何环境变量） | **1712 passed, 9 skipped, 3 xfailed, 2 warnings in 445.27s**，EXIT=0 |
| 性能与规模全套 | `uv run python scripts/perf_all.py`（同样不带环境变量） | 第一行打印 `scratch root redirected out of the worktree: …\sora-perf-scratch`，**18/18 ok**，`PERF_ALL_OK`，EXIT=0；含壳构建、真实 Core + 真实 WS + 浏览器的 e2e、冻结包烟测、`lint_scripts`、`doc_claims` |
| 工作树 | `git status --short` | 只有本轮有意修改的 `.gitignore`、`tests/conftest.py`、`core/scripts/perf_all.py`、`tests/test_temp_root.py` 与本文档；没有 `pytest-of-*`／`sora-*` 泄漏 |
| 磁盘 | 清理脚本读数 | 回收 **1.9 GB**（`FREED_MB 1906.9`，7,598 个目录） |

仍未覆盖的：`scripts/loop_lag.py` 不在 `perf_all.py` 的 registry 里（上一节就记着这条），
所以单独裸跑它时仍会撞上同一个临时根问题；栅栏只装在了两个门禁入口（`tests/conftest.py`
与 `perf_all.py`）。给它加门要动 registry 与固定 registry 计数的测试，不该在收尾这一轮顺手做。



