---
feature: 重建冻结产物——安装包终于包含这几轮修的代码
status: done；三支「陈旧」门恢复为测当前构建
updated: 2026-10-29
---

# P-343 重建那个 37 小时前的产物

## 1. 上一轮留下的洞

P-342 的边界：

> **本片没有重建冻结产物**：那三个成员**仍然在旧产物上通过**。它们现在是「绿色但已标注」，不是
> 「已验证当前代码」。**要真正关掉这个洞必须重建**（`build_core_exe.ps1`），本片没做。

**这不只是门的问题**：`core/dist/sora-core/` 是**壳启动 Core 时会用的路径**（`core_process.rs` 找的
就是 `dist/sora-core/sora-core.exe`）。一个 37 小时前的产物意味着**打包分发出去的产品不含
P-337/P-338/P-340/P-341/P-342 这些修复**——包括那个「日记把陈旧心情词永久写进行里」的用户可见缺陷。

## 2. 构建

```
$ powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
...
83749 INFO: Build complete! The results are available in: ...\core\dist-staging
```

（`-ExecutionPolicy Bypass` 不是装饰：默认策略会以「not digitally signed」拒绝，构建根本没开始。）

**这个脚本的设计值得记一笔**：它建到 `dist-staging/`，`Test-FrozenBuild` 验过之后才替换 `dist/`。
脚本头部写着为什么——2026-10-17 之前它先删 `dist/` 再建，于是任何失败都让机器失去一个能用的产物；
如果 COLLECT 中途死掉，留下的是一个**没有 `_internal/` 的 exe**（有启动器、没解释器，运行什么都不打印）。

## 3. 验证：只构建不等于能跑

```
$ Get-Item dist/sora-core/sora-core.exe
LastWriteTime : 2026/10/29 4:53:33    Length : 12961539
$ (newest file under src/sora).LastWriteTime
2026年10月29日 4:37:54          # exe 比源码新

$ uv run python scripts/frozen_smoke.py
frozen exe is at least as new as core/src/sora
READY host=127.0.0.1 port=63576 token=[redacted]
HEALTH db_ok=True
AUTH hello.ack
no token in runtime logs
FROZEN_SMOKE_OK
```

**能起、能服务、token 不进日志**——这才是「产物可用」。

## 4. 三条原本报陈旧的成员，现在测的是当前构建

```
$ uv run python scripts/perf_all.py --component distribution
[  ok  ] frozen_smoke.py          the frozen Core starts and serves  (1.5s)
[  ok  ] frozen_staleness.py      the packaged Core contains the current source  (0.2s)
ran 2 step(s) in 1.7s
PERF_ALL_OK                                        # 没有 STALE ARTIFACTS 行

$ uv run python scripts/perf_all.py --only shell-packaged-journey
[  ok  ] e2e_ui_packaged.py       the settings journey runs against the packaged Core,
                                 not the source tree  (25.9s)
PERF_ALL_OK
```

对照 P-342 的读数（同一个 `--component distribution` 组合当时会带 `STALE ARTIFACTS`，
`PERF_ALL_OK (1 stale-artifact member(s), see above)`）——**现在是干净的两条 ok**。

## 5. 边界

- **没有签名**：产物仍是未签名 exe，**Windows SmartScreen 会拦**；这不是本片能解决的，路线图上仍然
  挂着。
- **没有干净机安装**：我只在本机构建并跑通，**没有在一台没装过 Python/uv 的机器上装过**。
- **`shell-packaged-journey` 跑的是 `e2e_ui_packaged.py`（设置旅程）**：它是**一条**旅程，
  **不是全部五条**。其余四条只跑在源码树上（`e2e_*` 成员），**打包产物上没有对应旅程**。
- **没有真模型**：产物在零 Provider 下启动与自检，**没有接真模型跑过一轮对话**。
- **构建时间 ~80 秒**：这次是增量（`build/pyinstaller` 已有缓存）。冷构建会更久，我没有量。
- **产物没有被 git 跟踪**（`dist/` 忽略），所以这次重建**不留 commit 痕迹**——将来的人只能从这份文档
  知道 2026-10-29 04:53 的产物包含哪些修复。**这是 artefact 天生的可追溯性缺陷。**