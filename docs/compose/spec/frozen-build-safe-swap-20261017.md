# 构建失败会毁掉一个能用的产物

日期：2026-10-17（本目标第 16 回合）
本片性质：修上一片挖出来的那个机制——「改名绕过」

## 1. 上一片留下的话

第 14 回合的文档结尾写着：

> **`core/dist/` 里躺着一具坏产物和一个旧备份**：`sora-core-partial.bak`
> （本回合我把坏的那个改名、没删）与 `sora-core.bak-20261013`（**更早一个回合
> 留下的，说明这个问题至少被撞到过两次，第二次的处理方式是改名绕过**）。
> **但「改名绕过」正是让这道门静默 14 个回合的机制**，值得单独处理。

我当时写「不属于本片」就绕过去了。**那一绕，和 `sora-core.bak-20261013` 是同一个动作。**
本回合把它处理掉。

## 2. 那两个 `.bak` 到底是什么

```text
sora-core-partial.bak   exe 12619548 bytes  2026-10-15 17:58   _internal: False
sora-core.bak-20261013  exe 12569516 bytes  2026-10-13 01:16   _internal: False
```

**两具都没有 `_internal/` 的孤儿启动器**——正是第 14 回合诊断出的残缺构建签名，
分别来自 10/13 和 10/15。`dist/` 下没有任何东西会 glob 找构建产物
（只有 `shell_build.py` 找 `dist/assets/*.js`），`frozen_smoke.py` 用的是**精确路径**，
所以这两具对门禁无害——**但它们的存在本身就是证据**：
两次撞到同一个问题，两次的处理都是「改个名字让它别再报错」。

## 3. 真正的缺陷：先删，后建

```powershell
if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }   # 第 21 行
...
& $py -m PyInstaller @pyArgs $entry                          # 第 77 行
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
```

**在第一行就删掉了那个能用的产物，然后才去构建。** 任何一处失败
（PyInstaller 崩、磁盘满、Ctrl-C、COLLECT 中途死掉）留下的都是：
没有产物，或者——如果死在 COLLECT 里——**一个没有 `_internal/` 的 exe**。

而 COLLECT 是**最后一步**，也就是创建输出目录内容的那一步。这是孤儿产物的来源。

**一个能用的产物是真东西。在不知道替代品能不能用之前就删掉它，
就是「一次坏构建搭进去一个能用的构建」。**

## 4. 改法：先构建到 staging，验证过了再换

```powershell
$stagingRoot = Join-Path $core "dist-staging"
$staging     = Join-Path $stagingRoot "sora-core"

function Test-FrozenBuild([string]$path) {
    return (Test-Path (Join-Path $path "sora-core.exe")) -and
           (Test-Path (Join-Path $path "_internal"))
}
```

- `--distpath $stagingRoot`（**只有目录位置变**）
- `--name sora-core`（**不变**，见下）
- 构建失败 → **不碰 `$dist`**，删掉 staging，退原退出码
- 构建成功但 staging 不是可用构建 → 同样**不碰 `$dist`**
- 只有 staging 验证通过 → 删 `$dist`、`Move-Item` 换过去、再验一次

### `--name` 不能改，这是我在自己改动里踩到的坑

第一版我写成 `--name sora-core-staging`。构建「成功」，我的守卫却报
`not a usable build`。查下去：

```text
dist/sora-core-staging/  ->  _internal/  +  sora-core-staging.exe
dist/sora-core/          ->  _internal/  +  sora-core.exe
```

**PyInstaller 用 `--name` 同时命名输出目录和可执行文件。**
这个错误很贵而且很安静：staging 树**看起来是完整的**（有 `_internal/`），
换成只查目录的守卫就会换到位，而 `core_process.rs:675-678` 找的是

```rust
let frozen = self.core_dir.join("dist").join("sora-core")
    .join(if cfg!(windows) { "sora-core.exe" } else { "sora-core" });
```

**精确的 `sora-core.exe`。** 找不到就回退 `uv run`——**应用照常启动，只是从源码起**，
于是没有任何东西看起来是坏的。这就是它值得一条用例的原因。

改回 `--name sora-core`，只让 `--distpath` 指向 staging。实测：

```text
Build complete! The results are available in: ...\core\dist-staging
Built: ...\core\dist\sora-core
_internal
sora-core.exe 12721429
```

### `_internal` 写在 exe 之后

```text
exe      : 13:24:08
_internal: 13:24:10
```

所以**exe 的存在不是「构建可用」的证据**，必须看 `_internal/` 在不在。
`Test-FrozenBuild` 两个都查。

### `Move-Item` 会留下空目录

`Move-Item` 之后 `dist-staging/` 还在（空的）。一个空的 `dist-staging/`
挨着 `dist/` 看起来像「一个没填满的构建目录」，所以换完删掉。

### `.gitignore` 不覆盖它

`.gitignore` 里有 `dist/`——**它匹配的是恰好叫 `dist` 的名字，不是 `dist-staging`**。
一次失败的构建会把半成品树留在这里，而它是「未跟踪但可见」的，
离被 `git add -A` 当成源码提交只差一步。补上 `dist-staging/`。

## Verification

**一次真实构建实跑**（约 43s）：

```text
dist BEFORE : sora-core, sora-core-partial.bak, sora-core.bak-20261013, qq-pairing-e2e-*
Build complete! ...\core\dist-staging
Built: ...\core\dist\sora-core
dist AFTER  : sora-core (exe=True internal=True), 两个 .bak 未受影响
dist-staging exists: False
```

**换过去的产物真的能起**：`uv run python scripts/frozen_smoke.py` →

```text
frozen exe is at least as new as core/src/sora
READY / HEALTH db_ok=True / AUTH hello.ack / no token in runtime logs
FROZEN_SMOKE_OK
```

**门禁**：`perf_all.py --component distribution` → `[  ok  ] ... PERF_ALL_OK`。

**失败路径实跑**（隔离脚本，构造一个「有 exe、无 `_internal/`」的 staging）：

```text
staging is a usable build? False
old dist still usable?     True
GUARD: PyInstaller reported success but staging is not usable; not touching dist
old dist after guard:      True     <- 能用的那个活下来了
stagingRoot removed:       True
```

**新增 4 条用例**（`tests/test_frozen_smoke_gate.py` 5 → 8）：

- `test_a_failed_build_does_not_destroy_the_working_one`
- `test_staging_keeps_the_pyinstaller_name_because_the_exe_name_is_load_bearing`
- `test_the_staging_root_is_ignored_by_git`

**可证伪性（两个负对照，都实跑，用脚本文件而不是内联 PowerShell）**：

1. 把 `$dist` 的删除**移到 staging 守卫之前**（复现旧顺序）→
   `test_a_failed_build_does_not_destroy_the_working_one` **转红**，
   消息正是 "the old build is removed before staging is known to be usable"；
2. 把 `--name` 改成 `sora-core-staging`（复现 exe 改名陷阱）→
   `test_staging_keeps_the_pyinstaller_name_...` **转红**。

两次还原后都是 8 passed。

**顺带**：`.gitignore` 的 `dist-staging/` 用 `git check-ignore` 验证过生效。

**全量 `uv run pytest -q` → `2873 passed / 9 skipped / 3 xfailed / 0 failed`，
exit 0（1037.08s）**，`FAILED`/`ERROR` 行为零。第 15 回合是 2870，
**+3 正好是本片新增的 3 条**。
`ruff check src ../tests scripts ../scripts` → `All checks passed!`；
`scripts/doc_claims.py` → `DOC_CLAIMS_OK`；`scripts/lint_scripts.py` → `LINT_SCRIPTS_OK`。

## 仍然存在的问题（写明）

- **那两个 `.bak` 我没删**。它们是孤儿（`_internal` 缺失、起不来），
  但删不删都改变不了「孤儿会被造出来」这件事——本片修的是造出孤儿的原因。
  留着的价值是：它们是这个缺陷存在过的物证。
- **`dist/` 下 ~180 个陈旧测量产物**（`eval-*.json`、`perf-*.json`、
  `debug-temporal.db`、`tmp-late.db`、两个 `*.py` 探针）。gitignored，
  不属于本片，但「`dist/` 既是构建目录又是垃圾场」这件事本身值得一个决定。
- **陈旧仍不判红**（第 15 回合的遗留）：只被说出来，不进 CI。
- **pre-push 钩子仍只覆盖 8/27**。
- §12 的 8 个 API、§10 四个漂移触发点、选项 B/C 未开始。
- **全量 pytest 仍没有配超时**（第 11 回合撞到一次真挂起）。
