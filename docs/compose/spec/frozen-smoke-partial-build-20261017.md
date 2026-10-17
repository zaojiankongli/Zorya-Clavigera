# 「冻结」这道门 14 个回合没跑过：一次真跑 + 一个诊断缺陷

日期：2026-10-17（本目标第 14 回合）
本片性质：**跑一道从未跑过的门禁**，修它把「没有构建」和「构建是坏的」混为一谈

## 1. 怎么想到跑它的

前几个回合我把 `perf_all.py` 的成员一个一个补跑（第 11 回合补了 `shell`、`storage`、
`tooling`、`protocol`）。`distribution` 组一直没轮到——它只有 1 个成员，
且每次看目录都排在最后。

它检查的是 `core/dist/sora-core/sora-core.exe`：**壳在不从源码起的时候，
启动的就是这个文件**（`core_process.rs` 的顺序是先找 `dist/sora-core/sora-core.exe`，
找不到才回退 `uv run`）。整个测试套件测的都是源码树，
**一个「能构建但起不来」的冻结产物对所有测试都是不可见的。**

第一次跑，它是红的：

```text
[ FAIL ] frozen_smoke.py          the frozen Core starts and serves  (0.6s)
         exit=1
         | FAIL could not parse READY line: ''
         | FROZEN_SMOKE_FAILED
GATING FAILURES: frozen-smoke
```

## 2. 根因不是产品，是一具残缺的构建产物

`frozen_smoke.py` 本该在 exe 不存在时**干净地跳过**（打印 `FROZEN_SMOKE_SKIPPED`、
退 0）。它却报了 FAIL，说明 `EXE.exists()` 是 **True**。手工跑那个 exe：

```text
[PYI-10436:ERROR] Failed to load Python DLL
  '...\core\dist\sora-core\_internal\python312.dll'
```

`core/dist/sora-core/` 里**只剩 12.6 MB 的 `sora-core.exe`**（10/15 17:58），
**没有 `_internal/`**。PyInstaller 的 onedir 布局把解释器和所有收集到的库
放在 exe 旁边；`build_core_exe.ps1` 第 13 行是

```powershell
if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
```

——**先删后建**。所以一次被打断的构建（或一次丢掉了隐藏目录的拷贝）留下的
正是这个状态：exe 在、`_internal/` 不在。

产物本身是 `.gitignore` 的（`dist/`），不是仓库里的东西，也不是产品缺陷。
**但门禁给的诊断是错的**：它跑了那个孤儿启动器、读到空 stdout，
然后说「could not parse READY line」——**指向 Core 的 READY 协议**，
而真相是「这个产物根本不是一次构建」。

## 3. 修法：把三种状态分开

```python
if not EXE.exists():
    print("FROZEN_SMOKE_SKIPPED"); return 0      # 没构建过：跳过，不是失败
if not INTERNAL.is_dir():
    print("frozen exe exists but _internal/ is missing: ...")
    print("this is a partial build, not a missing one -- rebuild with ...")
    print("FROZEN_SMOKE_INCOMPLETE"); return 1    # 残缺产物：必须红，且说清为什么
```

三条判据：

| 状态 | 行为 | 理由 |
|---|---|---|
| 没有 exe | **SKIP，退 0** | 没冻结过的机器不是坏机器；假失败的门会被忽略，比没门更糟 |
| 有 exe、没有 `_internal/` | **FAIL，退 1，说明是 partial** | 残缺产物**不能**静默放过，否则门在「明摆着起不来的构建」上变绿 |
| 有 `_internal/` | 真跑：`--port 0` → READY → `/health` → WS `auth` | 见下 |

## 4. 然后我真的冻结了一次，把门跑绿

诊断再准也不算验证——**这个成员的意义是「冻结的 exe 真的能服务」**。
所以本回合执行了真实的 PyInstaller onedir 构建
（`powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1`，
约 44s），产物 `_internal/` + `sora-core.exe`（12.7 MB），然后：

**`uv run python scripts/frozen_smoke.py`（本会话第一次对真构建运行）**：

```text
READY host=127.0.0.1 port=53691 token=[redacted]
HEALTH db_ok=True
AUTH hello.ack
no token in runtime logs
FROZEN_SMOKE_OK
```

**`perf_all.py --component distribution`**：

```text
[  ok  ] frozen_smoke.py          the frozen Core starts and serves  (3.6s)
ran 1 step(s) in 3.6s
PERF_ALL_OK
```

这一条覆盖的是**打包后才成立**的性质：PyInstaller 漏收子模块 → 启动即崩；
`--data-dir` 隔离没生效 → `/health` 的 providers 与期望不符
（脚本自己把 `SORA_DATA_ROOT` 指到临时根再算期望值）；
token 进了日志 → 最后的泄漏检查会红。

## Verification

**三条路径都实跑过**：

| 输入状态 | 实跑输出 | 退出码 |
|---|---|---|
| exe 不存在 | `frozen exe not found` / `FROZEN_SMOKE_SKIPPED` | **0** |
| exe 在、`_internal/` 不在（本回合真实遇到的坏产物） | `_internal/ is missing` / `FROZEN_SMOKE_INCOMPLETE` | **1** |
| 真构建（本回合新建） | `READY` / `HEALTH db_ok=True` / `AUTH hello.ack` / `FROZEN_SMOKE_OK` | **0** |

**新增回归用例**（`tests/test_frozen_smoke_gate.py`，3 passed）：

- `test_no_build_skips_rather_than_fails` —— 没构建必须退 0（按 exe 缺失分支取块断言，
  不按 marker 切，否则 `return 0` 落在切面之外）；
- `test_a_partial_build_is_distinguished_from_a_missing_one` —— 有 `_internal` 检查、
  残缺必须**退 1**、消息里出现 `INCOMPLETE` 与 `partial build`；
- `test_the_partial_check_cannot_replace_the_real_check` —— 防止「只改消息」
  被当成「验证过构建」：`/health`、`hello.ack`、`FROZEN_SMOKE_OK`
  与 token 泄漏检查必须都还在。

**可证伪性**：`test_no_build_skips_rather_than_fails` 第一版就**当场转红**
（我把分支按 marker 切开，`return 0` 被切掉了），说明这条断言真的在读代码，
而不是恒真。改成分支取块后 3 passed。

`ruff check ../tests/test_frozen_smoke_gate.py scripts/frozen_smoke.py` → `All checks passed!`

**全量 `uv run pytest -q` → `2861 passed / 9 skipped / 3 xfailed / 0 failed`，
exit 0（635.90s）**，`FAILED`/`ERROR` 行为零。

**计数说明（不硬把别人的增量算成自己的）**：第 13 回合是 2850，差 **+11**。
本片新增的 `tests/test_frozen_smoke_gate.py` 只有 **3 条**（已用
`--collect-only` 确认三条都在收集里）。**另外约 8 条来自同时在跑的另一个切片**
——`git status` 显示 `tests/` 下十几个文件被它改过（activity_budget、
autonomy_diagnostic、backup_concurrency…），本会话没碰它们。
**本片可归因的增量是 +3。**

`ruff check src ../tests scripts ../scripts` → `All checks passed!`；
`scripts/doc_claims.py` → `DOC_CLAIMS_OK`；`scripts/lint_scripts.py` → `LINT_SCRIPTS_OK`。

## 仍然存在的问题（写明）

- **`core/dist/` 里躺着一具坏产物和一个旧备份**：`sora-core-partial.bak`
  （本回合我把坏的那个改名、没删）与 `sora-core.bak-20261013`（**更早一个回合
  留下的，说明这个问题至少被撞到过两次，第二次的处理方式是改名绕过**）。
  两者都在 `.gitignore` 的 `dist/` 下，**我没有删**——不属于本片。
  **但「改名绕过」正是让这道门静默 14 个回合的机制**，值得单独处理。
- **`build_core_exe.ps1` 需要 `-ExecutionPolicy Bypass`**：本机默认策略拒绝未签名
  脚本，直接 `powershell -File` 会失败。脚本自己的用法注释（第 2 行）没写这一条。
- **冻结不在任何自动化里**：本回合是手工跑的。`perf_all.py` 会在产物缺失时
  跳过它，所以 CI/交接**不会**因为「忘了重新冻结」而红——
  这正是它 14 个回合没被跑到的原因。
- §12 的 13 个 API 里**仍有 8 个不存在**；选项 B（真实工具）、C（§9 权限模型）未开始。
- §10 四个漂移触发点未接线；`record_activity_outcome` 仍无生产调用者。
- **全量 pytest 仍没有配超时**（第 11 回合撞到一次真挂起）。
- **仍未提交。**
