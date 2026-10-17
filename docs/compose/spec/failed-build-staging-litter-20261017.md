# 失败的冻结构建不再留下空 `dist-staging/`，而且这次是在真产物上验的

日期：2026-10-17（本目标第 35 回合）
本片性质：把上一片自己修的构建脚本**真的跑一遍**，抓出它漏掉的一条失败路径
状态：已修、有对照、有真实产物验证

## 1. 起因：我修过这个脚本，但**从没真的跑过它**

第 16 回合我重写了 `core/scripts/build_core_exe.ps1`：
先建到 `dist-staging`、用 `Test-FrozenBuild` 验过、再换掉 `dist/`，
失败分支不碰旧产物。**写完之后我只跑了源码级用例**（检查脚本文本里有
`Test-FrozenBuild`、`$dist` 只被删一次、`--name` 没改成 staging 名字）。

**「脚本文本里写着安全」和「脚本跑起来是安全的」不是一回事。**
这一回合把真产物建了一遍，发现了两件事。

## 2. 第一件事：`frozen_smoke` 一直在报陈旧，而没人管

```text
WARNING frozen exe is older than core/src/sora by 6.9h -- it does not contain
        the current source. Rebuild before trusting any packaged-Core behaviour
FROZEN_SMOKE_STALE
```

**6.9 小时前的构建**，也就是说本会话前面所有回合的改动**都不在冻结构建里**。
重新构建后：

```text
frozen exe is at least as new as core/src/sora
READY host=127.0.0.1 port=60016 token=[redacted]
HEALTH db_ok=True
AUTH hello.ack
no token in runtime logs
FROZEN_SMOKE_OK
```

**没有 stale 警告，且真的起得来、服务得了。** 这是「安全换产物」逻辑第一次
在**真实产物**上被验证，而不只是在源码文本上。

## 3. 第二件事（真缺陷）：失败路径漏了清理

我用一个**故意写坏的入口**（`def broken(:`）跑真脚本，让它在中途失败。
结果：

```text
build exit: 1                                    <- 对
artifact preserved: True                         <- 对（旧产物完好）
staging left behind: True                        <- 错
```

`dist-staging/` **留下来了**，而且是空的。原因很具体：
清理写的是 `Remove-Item $staging`，也就是 `dist-staging/sora-core` ——
**而 Analysis 阶段失败时这个子目录根本没被创建过**。
空目录 `dist-staging/` 就留在 `dist/` 旁边。

**为什么这不是小事**：脚本自己的注释里就写着
> an empty `dist-staging/` next to `dist/` looks like a build directory that
> failed to fill

**注释知道这件事很糟，代码在一条路径上没做到。** 下一个人看到空目录会去查
一个不存在的构建问题。

修法：三条失败/成功路径全部改成删 `$stagingRoot`（整棵根），不是子目录。

## Verification

| 项 | 命令 / 场景 | 结果 |
|---|---|---|
| 真构建 | `powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1` | **exit 0**，`Built: ...dist\sora-core` |
| 产物完整性 | — | `sora-core.exe` 12,725,849 B + `_internal/` 都在 |
| 冻结烟测 | `scripts/frozen_smoke.py` | **`FROZEN_SMOKE_OK`**（无 stale） |
| 失败路径对照 | 写坏入口再跑 | exit **1**、**产物保持原样（同尺寸）**、**无 staging 残留** |
| 用例 | `pytest ../tests/test_frozen_smoke_gate.py` | **9 passed** |
| lint | `ruff check src ../tests scripts ../scripts` | `All checks passed!` |

### 可证伪性（GREEN/RED/GREEN，实测）

把**一条**失败路径改回 `Remove-Item $staging`（就是被测到的那个 bug）：

```text
baseline (root cleanup) -> GREEN
child-only cleanup       -> RED
restored                 -> GREEN
```

所以新增的 `test_a_failed_build_leaves_no_staging_litter` **真的在约束脚本**，
不是描述它。那条用例还**数**失败路径条数（`exit` 的个数 ≤ 清理语句的个数），
所以将来新加一条失败路径却忘了清理，它也会红。

## 4. 我这一回合差点修一个不存在的问题

第一次跑构建时我看到 **exit code 1**，正准备去查脚本为什么"失败"。
真实原因是：我把输出管道接给了 `Select-Object -Last`，
**管道提前关闭把 PowerShell 的退出码污染了**。
换成重定向到文件再取 `$LASTEXITCODE`：**exit 0**。

**「我看到 exit 1」和「脚本 exit 1」是两件事**，中间隔着一个我自己搭的管道。
这是本会话第三次栽在同一类地方（前两次：`--collect-only` 不触发 `tmp_path`；
`sys.stderr` / fd 2 在 pytest 里都被重定向）。

## 未做（写明）

- **`dist/sora-core-partial.bak` 与 `sora-core.bak-20261013` 两个孤儿目录仍在**
  （`exe=True, internal=False`），是当初那两次坏构建的**物证**，我有意保留。
- **构建没有签名**，`dist/` 不进版本库，真机分发流程仍未验证。
- **`--quick` 快照只跑 8/27 个门成员**，冻结构建与全部 shell e2e 都不在其中
  （这是**写在 hook 注释里的有意取舍**，不是缺陷；但要靠人记得跑全量）。
- 本片没有改 `frozen_smoke.py` 的陈旧判定逻辑，只是让它不再报陈旧。
