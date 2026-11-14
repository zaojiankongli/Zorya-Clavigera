---
feature: restore-tmp-cleanup
status: implemented
updated: 2026-10-15
implementation-baseline: 7d22e07
implementation-state: verified-full-suite
---

# 还原崩溃窗口：一个永久的孤儿数据库副本

归属[路线图 11.10](../../spec/sora-overall-plan.md#1110-发布验收开放最后收口)的
「**下载中断与失败恢复**」。接
[migration-backfill-edges-20261015.md](migration-backfill-edges-20261015.md)
与 [schema-generation-guard-20261015.md](schema-generation-guard-20261015.md)。

## 1. 先核实现状：两段式恢复已有，崩溃窗口没有

`restore_backup` 是四个文件步骤（backup.py:283）：

```text
1) verify 备份
2) 用备份构建 paths.data/state.db.restore-<id>.tmp     ← sqlite3 backup()
3) 把活的 db（含 WAL/SHM）归档成 rollback pack
4) 删陈旧 WAL/SHM，tmp.replace(state.db)
```

**两段式（staged）恢复已有**：`stage_restore` 写 marker，
`apply_pending_restore` 在下一次 `open_store` **之前**消费它
（backup.py:393），且 marker 总是被删——「失败的恢复不能把之后每次启动
都弄砖」。

**但 marker 覆盖不到第 2 步与第 4 步之间**：那段时间里**没有 marker**，
只有磁盘上一个 `.tmp`。

## 2. 探针读数：没有数据风险，但有一个永久孤儿

模拟「第 2 步后崩溃」（建好 `.tmp` 就停，无 marker、无 swap）：

```
simulated crash after tmp build: state.db.restore-20261014T173513Z.tmp exists=True
apply_pending_restore on next start: returned None      ← 无 marker，正确地不做事
.tmp files still on disk: ['state.db.restore-…tmp']     ← 孤儿留在原处
live db present: True
can a real restore still succeed? restored: True
tmp files after: []                                     ← 新的 replace 覆盖了它
```

三条读数，两条好一条坏：

- **无数据风险**：活的 db 完好，下一次还原成功（`tmp.replace()` 天然覆盖
  同名临时文件）；
- **孤儿永久留存**：`.tmp` 是一个**完整的数据库副本**，没有任何代码路径
  会删它——不在成功路径（被 replace 消费）、不在失败路径（无 try/finally）、
  不在下次启动（`apply_pending_restore` 只认 marker）；
- 反复中断 → **反复累积**。每次一个完整 db 的大小。

这不是「 correctness bug」，是 11.10「失败恢复」要的**收尾**：
恢复失败或中断后，系统状态应当是**可预期的**，而不是留一份来路不明的
数据库副本在数据目录里。用户备份/迁移时中断一次，之后在数据目录看到
一个 `state.db.restore-*.tmp`，无法判断它是什么、能不能删。

**同类模式仓库里已有**：`objects.py:121` 在 staging 失败时
`staging.unlink(missing_ok=True)`——本片照抄既有形状，不发明第二套。

## 3. 契约

### 3.1 失败即清（try/finally 收第 2 步的尾）

`restore_backup` 的第 2 步包进 `try`：构建 `.tmp` 之后的任何失败
（归档失败、replace 失败、epoch 轮换失败）都要**删掉自己建的 `.tmp`**。

- 只在**自己建的**那个路径上删（`tmp.unlink(missing_ok=True)`），
  不碰别的；
- 成功路径不受影响（`tmp.replace()` 之后 tmp 已不存在，
  `missing_ok` 使其为 no-op）。

### 3.2 下次启动清扫历史孤儿

`apply_pending_restore` 已在下一次 `open_store` 之前跑，是**唯一一个
「启动早期、引擎还没开、可以动文件」的位置**。让它顺手删掉数据目录里
**所有** `state.db.restore-*.tmp`：

- 只删匹配 `state.db.restore-*.tmp` 的文件（**不碰** `state.db` 本体、
  不碰 `-wal`/`-shm`、不碰 backups/ 目录）；
- 删几个、删掉哪些，记进返回值（`cleaned` 列表），让日志能说清楚
  「启动时清扫了 N 个残留还原临时文件」；
- **一个都删不掉也不许让启动失败**：清扫是尽力而为，包在
  per-file try 里。

### 3.3 为什么两处都要

- **3.1** 处理「本次失败」：调用方立刻看到干净状态，不必等下次启动；
- **3.2** 处理「进程被 kill / 断电」：那种情况 `finally` 根本没机会跑，
  只有下一次启动能收尾。**两者覆盖的失败集合不同**，缺一个就有一类
  孤儿永久留存。

### 3.4 不做

- **不做「崩溃一致性」的强保证**：真正的原子恢复需要 WAL 或 journaling，
  那是设计级改动。本片做的是**可预期的收尾**，不是原子性——spec §2 的
  读数已证明当前实现没有数据风险，缺的只是清理。
- **不删 rollback pack**：那是用户唯一的退路，`test_rollback_packs.py`
  专门固定它必须留着。
- **不加 marker 到第 2 步之前**：那会把「构建中」也变成可恢复状态，
  而构建中的 tmp 没有语义（不知道用户还要不要它）。

## 4. 验证计划（预注册数字）

1. `tests/test_restore_tmp_cleanup.py`：
   - **核心回归 1（失败即清）**：让第 3 步失败（monkeypatch
     `shutil.move` 抛错）→ `restore_backup` 返回失败，且
     **`.tmp` 不存在**、活的 db 未被替换；
   - **核心回归 2（启动清扫）**：手工放两个孤儿 `.tmp` →
     `apply_pending_restore` 返回它们，且**磁盘上没有了**；
   - **成功路径不回归**：正常还原后 `restored=True`、rollback pack 在、
     **没有孤儿**；
   - **清扫不碰别的**：`state.db`、`-wal`、`backups/` 里的文件
     在清扫后**原样存在**；
   - **清扫失败不炸启动**：让一个 `.tmp` 删不掉（只读属性/占用）→
     `apply_pending_restore` 不抛错，其余孤儿照样被删；
   - **清扫只在有东西可扫时才报告**：无孤儿时返回的
     `cleaned` 为空列表（不是 None 混淆「无 pending」）。
2. **负对照**：去掉 3.1 的 finally → 核心回归 1 转红；去掉 3.2 的清扫 →
   核心回归 2 转红。
3. 既有回归：`test_backup`、`test_rollback_packs`、
   `test_backup_allocation_race`、`test_migration_blocking`、
   `test_store_migrations` 相关。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 48）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **`apply_pending_restore` 的返回值形状变了**（多一个 `cleaned` 键）：
  `app.py:198` 只 `logger.warning("applied pending restore: %s", pending)`，
  不解析字段——但 `test_migration_blocking` 等可能断言返回形状，
  先 grep 再改。
- **误删**：glob 写成 `state.db*` 就会连 `-wal` 一起删。模式必须
  **精确**到 `state.db.restore-*.tmp`，并有一条用例固定「不碰别的」。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 失败即清（try/finally） | `core/src/sora/store/backup.py::restore_backup`——第 2–4 步全包进 `try`，`finally` 里删自己建的那个 `.tmp`（`missing_ok=True`） |
| 启动清扫 | 同文件 `sweep_restore_tmp()` + `_RESTORE_TMP_GLOB`，由 `apply_pending_restore` 在 `open_store` 开引擎之前调用 |
| 清扫报告 | `apply_pending_restore` 返回值新增 `cleaned` 键；无 marker 但有清扫时也返回 dict（`{"request": {}, "result": None, "cleaned": [...]}`） |
| 用例 | `tests/test_restore_tmp_cleanup.py`（7 条） |

生产源码只动 `store/backup.py`：无迁移（仍 48）、无协议、无 IPC 命令表变化。

### 6.2 实现时的判断

1. **try/finally 而非 except + re-raise**：清理点相同，`finally` 还覆盖
   return 与意外异常路径；成功路径 `replace` 已消费 tmp，`missing_ok`
   是 no-op——与 `objects.py:121` 的既有形状一致，不发明第二套。
2. **epoch 轮换留在 try 之外**：`_rotate_writer_epoch_after_restore` 在
   `replace` 之后跑，此刻 tmp 已被消费（改名为活库），给它加清理是空
   操作；不放进去也避免改异常传播形状（失败仍照旧由
   `apply_pending_restore` 的 catch 收）。
3. **清扫在无 marker 时也返回 dict——仅当确有清扫**：`None` 已有约定
   含义「无暂存还原」，不能拿它吞掉「启动时清掉了 N 个」；`cleaned`
   非空才返回。
4. **per-file try（`except OSError: continue`）**：清扫是尽力而为的管家
   活——一个删不掉（Windows 占用/权限）不许拦启动、也不许拦别的孤儿。
5. **glob 精确到 `state.db.restore-*.tmp`**：注释里写明**刻意不写**
   `state.db*`——那会把活库本体和 -wal/-shm 一起匹配进来；spec §5 的
   「误删」风险由 `test_sweep_leaves_everything_else_alone` 的六个诱饵
   固定。
6. **`app.py` 不改**：`open_store` 只把整个 dict 交给
   `logger.warning("applied pending restore: %s", pending)`，`cleaned`
   自然随日志出现；改前 grep 过全部调用方，唯一解析字段的既有断言
   只碰 `result`。

### 6.3 负对照读数（两条，均恰红在预注册断言）

- **去掉失败即清**（`finally: pass`）：`test_failed_restore_removes_its_tmp`
  恰红在 `assert _restore_temps(paths) == []`——实读
  `[WindowsPath('.../state.db.restore-20261015T091501Z.tmp')]`，孤儿
  原地不动。
- **去掉启动清扫**（`swept` 直接置空列表）：
  `-k "sweep or orphan or cleaned or nothing"` 选中 5 条中 **3 条转红**
  （两个孤儿用例与「删不掉不炸启动」用例，全部红在没返回 dict：
  `assert None is not None`）。两处均已还原，`git diff` 零残留。

### 6.4 Verification

- `tests/test_restore_tmp_cleanup.py` **7 passed**：失败即清（monkeypatch
  `shutil.move` 抛错——恰落在归档步，返回 failed 且活库未动）、成功路径
  无孤儿且 rollback pack 在、启动清扫双孤儿、无 marker 无孤儿返回
  `None`、有 marker 无孤儿 `cleaned == []`、清扫不碰六个诱饵、删不掉
  不炸启动（Windows 打开句柄占住，非 nt 跳过）。
- **定向 28 passed**：本文件 7 + `test_backup` 9 + `test_rollback_packs`
  3 + `test_backup_allocation_race` 4 + `test_migration_blocking` 5。
- **全量 pytest 2422 passed / 9 skipped / 3 xfailed**（756.94s = 12:36），
  零失败；比上一条基线 2415 恰多本片 7 条。
- ruff 0.16.8（与 `uv.lock` 一致）全范围 `src ../tests scripts ../scripts`：
  `All checks passed!`。
- `doc_claims.py`：**DOC_CLAIMS_OK**（迁移仍 **48**）。

### 6.5 未做（明确不冒充）

- **不做原子性/崩溃一致性保证**（spec §3.4）：断电恰好落在 `replace`
  一步的窗口不在本片射程；本片只保证「不在数据目录留一份无人认领的
  整库副本」。
- **不删 rollback pack、不给构建中的 tmp 加 marker**：前者是用户唯一
  退路（`test_rollback_packs.py` 固定），后者会把「构建中」变成有语义
  的可恢复状态。
- **物理断电/kill 注入未做**：核心回归 2 用「手工放孤儿 + 无 marker」
  模拟 kill 窗口（与 spec §2 探针同一手法）。
- **完整 25 步 `perf_all` 未跑**（原因见 §6.6）——补跑前本片末道门未
  闭合，front-matter 停在 `implemented-suite-verified`。

### 6.6 末道门

- 全量 pytest **2422 passed / 9 skipped / 3 xfailed**（12:36），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 48，本片不加迁移）。
- **`perf_all.py`（完整 25 步）：本片收尾时未跑**——当时应用正以
  `pnpm tauri dev` 使用中，vite 持有 :1420（`strictPort: true`）且 cargo
  持 `shell/src-tauri/target` 锁，e2e 五条与 `shell-cargo-test` 无法
  并行；须待应用关闭后补跑并回填此节。
- 协议未改动，故无需重生成。

### 6.7 Verification（2026-10-16 补跑，读数贴回）

在后续切片（her-day / human-pacing / deferred-reply / life-schedule）一起收尾时
重跑了全套门，**本片读数随之刷新**：

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 本片用例 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_restore_tmp_cleanup.py` | **7 passed** |
| 全量 | `uv run python -m pytest -c pyproject.toml -q` | **2493 passed / 9 skipped / 3 xfailed / 0 failed**（396.24s） |
| lint | `uv run ruff --version` → `ruff check src ../tests scripts ../scripts` | **0.16.8**（== `uv.lock`）；`All checks passed!` |
| 壳 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（exit 0） |
| 浏览器 e2e | `uv run python scripts/e2e_ui.py` | 9/9 PASS，`SHELL_UI_E2E_OK` |
| doc_claims | `uv run python scripts/doc_claims.py` | `DOC_CLAIMS_OK`（迁移现为 **49**，本片之后的 `0050_life_day` 所加） |

全量从 2422 涨到 2493，是本片之后四个切片（作息例外、停车队列、她的一天、按人来做）
新增用例所致；本片 7 条在其中。

本片收尾时 `acceptance_smoke.py` 也已补跑：`ACCEPT_SMOKE_OK`（READY / HEALTH / AUTH / BAD_AUTH / STDIO_ISOLATION 全过）。

**仍未跑（如实记录，不冒充）**：`perf_all.py` 完整 25 步、其余四条 e2e、物理断电注入、
真机/真模型/签名/冻结。
