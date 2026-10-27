---
feature: 拒绝信息进得了壳的错误窗口——一个写了却没人跑的验证脚本
status: done
updated: 2026-10-27
---

# P-296 启动拒绝必须读得懂，并且这道验证终于进了门

## 1. 它是怎么被找到的

路线图里有一段反复出现的话：

> 脚本**不入常规门禁**（十余次真实启动，按需）——**按需运行，没人跑就等于没人验**。

这一次不猜，直接对撞两份清单：

1. `sora/performance.py` 的 `DEFAULT_PERFORMANCE_REGISTRY`（**39** 个成员）；
2. `core/scripts/` 下的全部脚本。

差集里有一个名字很扎眼：**`verify_refusals_reach_the_operator.py`**。
它的 docstring 第三行就写着这件事——

> That evidence lived in deleted one-off probes **twice**. This script keeps it
> runnable, so the claim can be re-checked instead of believed.

**它自己是为了「别再靠相信」而写的，然后它自己没有被任何人跑。**

## 2. 它守的是什么

壳**从不读 Core 的日志**：`core_process.rs` 只把最后 `CORE_TAIL_LINES`（=12）行当作
`core_status.error` 交给界面原样显示。于是：

**一个拒绝启动的原因，如果它的句子被 traceback 埋掉或挤出窗口，操作者看到的是栈帧，
不是一句人话。**

实测 2026-10-18（脚本 docstring 记录）：handler 曾经 re-raise，于是明文库拒绝场景
**12 行里 10 行是栈帧**；schema 拒绝场景里 handler 自己那句「Nothing was written」
**完全落在窗口之外**。现在三个 handler 都把句子记进日志、不带 traceback 就退出。

## 3. 这一片做了什么

### 3.1 先跑一遍（不是「应该没问题」）

```
$ uv run python scripts/verify_refusals_reach_the_operator.py
=== a page key + a plaintext db ===
  exit=1  total lines=1  stack-ish in window=0/1
    OK   Nothing was modified
=== encrypted db + no key ===
  exit=1  total lines=1  stack-ish in window=0/1
    OK   no page key is available
=== db from a later schema generation ===
  exit=1  total lines=1  stack-ish in window=0/1
    OK   Nothing was written
=== port-already-in-use ===
  exit=3  total lines=10  stack-ish in window=0/10
    OK   error while attempting to bind
REFUSALS_REACH_THE_OPERATOR_OK
```

四种场景、每一种都**真起一个 Core 进程**并等它退出。36.7s。

### 3.2 把它注册进门

`PerformanceSpec(id="refusals-reach-the-operator", component="startup", gates=True,
long_running=False, timeout_s=300)`——`long_running=False` 意味着它进 `--quick`。

**这才是这一片的重点**：脚本存在不等于验证存在。它此前正是「没人跑」的状态。

### 3.3 证明门真的会执行它

```
$ uv run python scripts/perf_all.py --only refusals-reach-the-operator
[  ok  ] verify_refusals_reach_the_operator.py every startup refusal puts a readable
         sentence inside the shell error window  (57.5s)
PERF_ALL_OK
```

### 3.4 负对照：证明它会红

把 `CORE_TAIL_LINES` 从 12 改成 **1**（模拟一个更窄的错误窗口）：

```
=== port-already-in-use ===
  exit=3  total lines=10  stack-ish in window=0/1
    MISS error while attempting to bind
REFUSALS_NOT_READABLE:
  - port-already-in-use: explanation missing from the window: ['error while attempting to bind']
```

**精确点名哪个场景、缺哪一句**。恢复成 12 后 `REFUSALS_REACH_THE_OPERATOR_OK`，
`git status shell/src-tauri` 为空。

注意这个负对照的价值：它证明脚本读的 `CORE_TAIL_LINES` 是**从 Rust 源码里 grep 出来的**
（脚本第 45 行），而不是自己写死一个常量——否则它守的就不是真实窗口。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `verify_refusals_reach_the_operator.py` | `REFUSALS_REACH_THE_OPERATOR_OK`，四种场景各 1–10 行、`stack-ish 0/N` |
| `perf_all.py --only refusals-reach-the-operator` | `[ ok ] ... (57.5s)`，`PERF_ALL_OK` |
| 负对照（`CORE_TAIL_LINES=1`） | `REFUSALS_NOT_READABLE`，点名 `port-already-in-use` |
| `test_performance_catalog.py` | 39→**40** 成员，18 passed |
| `verify_tree.py` | 见账本行 |

## 4. 边界（这一片**没有**做到的）

- **只补了一个脚本**。差集里还有 `verify_asr_provider.py`（需要 ASR Provider，属外部条件）、
  `verify_staged_conversion_boot.py`、`upgrade_drill.py`、`privacy_restore_drill.py`、
  四个 `probe_*.py`——**没有一个被逐个判断是「该进门的」还是「本来就该按需」**。
  这一片只证明了其中一个该进，而且进了。
- **仍有 4 种拒绝场景没覆盖**：脚本只测启动期的四种。运行期、升级期、锁库期的拒绝
  是否读得懂，**没测**。
- **不测中文字面**：它断言的是「解释句在窗口内」，不是「这句话是中文」。窗口里的
  那句仍是 Core 的英文日志——`RUN_ERROR_TEXT` 那类翻译只覆盖了部分路径。
- **`--quick` 会变慢 57.5s**：它进了快速档，这是有意的（不进就没人跑），代价是
  每次快速门多一分钟。
- **无真机**：四种场景都是进程级黑盒，不涉及界面；字体/换行导致的截断不在其内。