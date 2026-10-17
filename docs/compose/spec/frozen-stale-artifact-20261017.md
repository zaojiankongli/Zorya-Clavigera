# 「冻结过了」不等于「冻结的是现在这份代码」

日期：2026-10-17（本目标第 15 回合）
本片性质：接上一片，把「陈旧产物」这件没人能发现的事变成看得见的

## 1. 上一片留下的那句话

第 14 回合的文档最后写了：

> **冻结不在任何自动化里**：本回合是手工跑的。`perf_all.py` 会在产物缺失时
> 跳过它，所以 CI/交接**不会**因为「忘了重新冻结」而红——
> 这正是它 14 个回合没被跑到的原因。

本回合先去核实这句话，结论比它更糟。

## 2. 三条事实叠在一起，结果是「陈旧永远发现不了」

| 事实 | 依据 |
|---|---|
| **产物缺失就跳过** | `frozen_smoke.py` 在 `EXE.exists()` 为假时打 `FROZEN_SMOKE_SKIPPED`、退 0 |
| **本地钩子跳过长场景** | `scripts/hooks/pre-push` 跑的是 `perf_all.py --quick` |
| **`frozen-smoke` 是 `long_running`** | `PerformanceSpec("frozen-smoke", ..., long_running=True)` |

第二、三条合起来：`--quick` **恰好跳过它**。实测：

```text
$ uv run python scripts/perf_all.py --quick --component distribution
[ SKIP ] frozen_smoke.py          the frozen Core starts and serves
ran 0 step(s) in 0.0s
every one of the 1 selected step(s) were skipped -- nothing was checked
PERF_ALL_NOTHING_RAN
```

（这里第 11 回合加的「空跑不算绿」守卫救了场：否则这一步会打 `PERF_ALL_OK`。）

而钩子整体是绿的、只有 8 步真跑：

```text
$ uv run python scripts/perf_all.py --quick
ran 8 step(s) in 18.0s
skipped by --quick: shell-build, shell-e2e, ... shell-copresence-shared-e2e,
                    frozen-smoke, turn-baseline, first-token, ... session-stability
PERF_ALL_OK
(partial: 19 step(s) skipped by --quick)
```

**27 个成员里 19 个被跳过**——包括全部 10 条壳 e2e 和冻结烟测。
所以「pre-push 过了」实际只覆盖 8 个成员，读起来却像覆盖了全部。

**结论**：一条陈旧的冻结产物，能被**所有现存自动化路径**放过。

## 3. 修法一：产物对源码的新旧，报出来但不算失败

`frozen_smoke.py` 新增 `_report_staleness()`，比较 exe 的 mtime 与
**`core/src/sora` 里最新的 `.py`**：

```python
def _newest_source_mtime() -> float:
    """只扫 core/src/sora —— 被打包的应用代码。
    故意不含 tests/、docs/、shell/：那些一直在动、又不在产物里，
    算进去就会每次都报「陈旧」，然后所有人学会忽略这个答案。"""
```

实跑两个方向：

```text
# 产物比源码新
frozen exe is at least as new as core/src/sora
...
FROZEN_SMOKE_OK

# 模拟陈旧（只 touch 一个源文件的 mtime，不改内容）
WARNING frozen exe is older than core/src/sora by 0.3h -- it does not contain the
current source. Rebuild before trusting any packaged-Core behaviour (this run
still verifies the OLD build).
FROZEN_SMOKE_STALE
...
FROZEN_SMOKE_OK (stale: this verified a build older than the source)
```

**为什么不判红**：产物是 `.gitignore` 的，壳在它缺失时会回退源码，
所以在这里判红等于**惩罚每一个没重新冻结的人**——而被忽略的门比没有门更糟。
这一条写进了被测函数的 docstring。

## 4. 修法二：通过门禁时，警告不能消失

上面那个 WARNING 在 `perf_all.py` 里**看不见**——因为成员输出**只在失败时打印**：

```python
status = "  ok  " if ok else " FAIL "
if not ok:
    ...
    tail = (result.stdout or "").strip().splitlines()[-6:]
```

也就是说 `frozen_smoke.py` 喊了「这是个旧构建」，而**跑它的那道门把它吞了**。
读者看到 `[  ok  ]`，得到的结论是「打包的 Core 已经按当前代码验证过」——
**恰恰是没被验证的那件事**。

改法：成功分支也回显**以 `WARNING` 开头**的行（只回显这一类，
否则摘要在测量噪声里被埋掉），并在摘要里点名：

```text
[  ok  ] frozen_smoke.py          the frozen Core starts and serves  (1.5s)
         ! WARNING frozen exe is older than core/src/sora by 0.5h ...

ran 1 step(s) in 1.5s
STALE ARTIFACTS: frozen-smoke -- a member passed against an artifact older than
the source it packages
PERF_ALL_OK
```

仍然退 0：这个成员**确实证明了一件真事**（那个真实的旧产物能起、能服务），
只是它证明的不是「当前代码」。

## 5. 修法三：把这层盲区写进钩子本身

`scripts/hooks/pre-push` 的注释新增一段（**实测数字**，不是估算）：

> WHAT THIS DOES NOT COVER (2026-10-17, measured): --quick skips every
> long_running member, which is all 10 shell e2e journeys, the frozen smoke,
> and 8 of the timing scripts -- 19 of 27 members.

理由：`"quick gate OK"` 单独读很容易被过度信任，而跳过列表虽然每次都打，
但没人会去数 19 个名字。

## Verification

**三条路径实跑**（第 14 回合的两条 + 本回合新增的陈旧）：

| 输入状态 | 输出 | 退出码 |
|---|---|---|
| 无 exe | `FROZEN_SMOKE_SKIPPED` | 0 |
| 有 exe、无 `_internal/` | `FROZEN_SMOKE_INCOMPLETE` | 1 |
| 产物比源码新 | `at least as new` + `FROZEN_SMOKE_OK` | 0 |
| **产物比源码旧**（touch 源文件 mtime 模拟） | `WARNING ... older ...` + `FROZEN_SMOKE_STALE` + `FROZEN_SMOKE_OK (stale: ...)` | **0** |

模拟陈旧时只动 mtime、**内容零改动**（`git diff --stat` 为空），事后 mtime 已还原。

**门禁实跑**：fresh → 只有 `[  ok  ]`；stale → 多出 `! WARNING ...` 与
`STALE ARTIFACTS: frozen-smoke`，两者都退 0。

**新增用例（`test_frozen_smoke_gate.py` 3 → 5，`test_performance_catalog.py` 16 → 18）**：

- `test_a_stale_build_is_reported_without_failing`
- `test_staleness_compares_against_packaged_code_only`
- `test_a_passing_member_can_still_say_something_must_be_seen`
- `test_the_stale_warning_reaches_stdout_not_just_the_member_line`

**可证伪性（三个负对照，都实跑）**：

1. 删掉 `print("FROZEN_SMOKE_STALE")` → `test_a_stale_build...` **转红**（1 failed / 4 passed）；
2. 把陈旧扫描扩到 `shell/` → `test_staleness_compares...` **转红**；
3. 把 stale 判定换成 `False` → 静态用例**仍然绿**，新建的行为用例**转红**。

**第 3 条是本片最重要的发现，也是我自己的一条弱测试**：
`test_a_passing_member_can_still_say_something_must_be_seen` 第一版只做源码字符串断言，
把 `ok_but_stale` 换成 `False` 后**它照样通过**——因为
`STALE ARTIFACTS`、`FROZEN_SMOKE_STALE`、`stale.append(...)` 这些串都还在文件里，
只是永远不执行。于是补了一条**真跑 CLI** 的用例
（`test_the_stale_warning_reaches_stdout_not_just_the_member_line`，
先 `os.utime` 把源文件变新、跑 `perf_all --component distribution`、
断言 summary 里有 `STALE ARTIFACTS: frozen-smoke`，再还原 mtime）。
**没有跑负对照，这条弱测试会一直绿着**。

**顺带发现**：`PerformanceRunResult` **没有 stdout 字段**
（签名是 `(id, status, return_code, skip_reason)`），
所以 **JSON 报告无法表达陈旧**——这也是为什么它必须出现在人读的那两行里。

**全量 `uv run pytest -q` → `2865 passed / 9 skipped / 3 xfailed / 0 failed`，
exit 0（757.69s）**，`FAILED`/`ERROR` 行为零。第 14 回合是 2861，
**+4 正好是本片新增的 4 条**（`test_frozen_smoke_gate.py` 3→5 中的 2 条新增、
`test_performance_catalog.py` 16→18 中的 2 条新增）。

（第 14 回合那次 +11 里有约 8 条来自同时跑的另一个切片；本回合没有这个干扰，
增量可以对上。）

## 仍然存在的问题（写明）

- **陈旧仍然不判红**，只是被说出来。真正的修法是让冻结进 CI/发布流程
  （或让钩子在 `core/src/sora` 有改动时**要求**重新冻结），
  这需要先决定 CI 是否存在——本机没有 CI 配置。
- **`core/dist/` 里仍躺着两具坏产物**（`sora-core-partial.bak`、
  `sora-core.bak-20261013`），gitignored，**我没删**。
- **pre-push 钩子是 opt-in 且只覆盖 8/27**。本片只把这件事**写进注释**，
  没有改它的覆盖面（改覆盖面 = 改「推送前等多久」的产品决定）。
- §12 的 13 个 API 里**仍有 8 个不存在**；选项 B（真实工具）、C（§9 权限模型）未开始。
- §10 四个漂移触发点未接线；`record_activity_outcome` 仍无生产调用者。
- **全量 pytest 仍没有配超时**（第 11 回合撞到一次真挂起）。
- **仍未提交。**
