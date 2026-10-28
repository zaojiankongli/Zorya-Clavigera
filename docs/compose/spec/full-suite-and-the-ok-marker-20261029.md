---
feature: 完整档 47/47 跑了一次，以及那把「隐藏在第 5 行之前的告警」放到标记上
status: done；含完整档读数与负对照
updated: 2026-10-29
---

# P-342 一把 47 步的全量跑，和一句只说了一半的 OK

## 1. 先补一个从没跑过的广度缺口

P-330 的边界：

> **广度体检只跑了 `--quick`**：28 个成员被 profile 跳过（含全部 17 个壳旅程与 400 回合稳定性），
> **那部分这一轮没有测**。

这一轮跑了**完整档**（不带 `--quick`）：

```
ran 47 step(s) in 827.3s
STALE ARTIFACTS: shell-packaged-journey, frozen-smoke, frozen-staleness -- a member passed
                 against an artifact older than the source it packages
KNOWN FAILURES (1): privacy-restore-drill: ...
PERF_ALL_OK (1 known failure(s), see above)
```

**47 个成员全部真跑**（`--quick` 只跑 19 个），含 `session_stability.py 400-turn memory and
state stability (39.2s)`、`startup_time.py (15.1s)`、`first_token.py (43.5s)`、`cancel_latency.py
(38.0s)`、`perf_hotpath_ab.py (8.8s)`、全部壳旅程与 cargo 测试。**没有 gating failure。**

## 2. 但最后一行只说了一半

三个成员（`frozen-smoke`、`frozen-staleness`、`shell-packaged-journey`）是在**37.4 小时前的旧产物上**
通过的：

```
! WARNING frozen exe is older than core/src/sora by 37.4h -- it does not contain the current
  source. Rebuild before trusting any packaged-Core behaviour (this run still verifies the OLD build).
```

**而最后一行是干净的 `PERF_ALL_OK`。**

`perf_all.py` 自己在 `stale` 分支里写过为什么这不行：

> `PERF_ALL_OK` alone would be read as "the current code was checked", and for these members
> it was not.

**——然后它照旧打了 `PERF_ALL_OK`，警告在五行之前。** 同一文件里，known failure 和 skipped 都被写
进了标记的括号（P-308、P-286），**只有 stale 没有**。

## 3. 改法：标记自己携带全部 caveat

抽成纯函数：

```python
def marker_line(*, known_failures: int, stale: int) -> str:
    caveats = []
    if known_failures: caveats.append(f"{known_failures} known failure(s)")
    if stale: caveats.append(f"{stale} stale-artifact member(s)")
    if not caveats: return "PERF_ALL_OK"
    return f"PERF_ALL_OK ({', '.join(caveats)}, see above)"
```

**退出码不动。** 这是 P-285 的既有决定：没有重建冻结产物的开发者不该被染红，**把 `STALE ARTIFACTS`
变成失败的是聚合门 `verify_tree --perf`**（`stale-artifact-is-a-failure-20261027.md` 已记录）。
本片只让最后一行不再撒谎，不改门禁的松紧。

## 4. 实测（两条路径）

```
$ perf_all.py --only frozen-smoke        # 产物陈旧
STALE ARTIFACTS: frozen-smoke -- ...
PERF_ALL_OK (1 stale-artifact member(s), see above)
EXIT=0

$ perf_all.py --only cancel-latency      # 干净
PERF_ALL_OK
```

## 5. 测试与负对照

`test_the_ok_marker_carries_every_caveat_the_run_earned`：四种组合（无/仅已知失败/仅 stale/两者），
外加**回归句本身**：`marker(known_failures=0, stale=1) != "PERF_ALL_OK"`。

**负对照（实跑）**：把 stale 从 caveats 里去掉 →

```
AssertionError: assert 'PERF_ALL_OK' == 'PERF_ALL_OK ...), see above)'
- PERF_ALL_OK (3 stale-artifact member(s), see above)
+ PERF_ALL_OK
```

恢复后 24 passed，ruff 全绿。

## 6. 边界

- **本片没有重建冻结产物**：那三个成员**仍然在旧产物上通过**。它们现在是「绿色但已标注」，不是
  「已验证当前代码」。**要真正关掉这个洞必须重建**（`scripts/build_core_exe.ps1`），本片没做。
- **完整档 827.3s 是一次读数**，不是常态：它比 `--quick`（187s）贵 4.4 倍，**没有进任何常规门**
  （`verify_tree --perf` 用的是 `--quick`）。
- **`--quick` 里同样会有 stale**：本片对两条路径都生效，但我只实跑了 `--only` 的两个成员。
- **退出码仍是 0**：一个只看退出码的脚本仍然会把「3 个成员量的是旧产物」当成通过。**这是 P-285 的
  有意取舍**，我只是让**人**看到，没有让**机器**看到。
- **无真机、无签名、无干净机安装**。