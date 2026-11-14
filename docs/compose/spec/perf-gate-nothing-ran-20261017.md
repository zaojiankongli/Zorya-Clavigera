# 「跑完了 0 步」也算绿：`perf_all --quick` 的空门禁

日期：2026-10-17（本目标第 11 回合）
本片性质：**门禁自身的缺陷**，不是产品代码

## 1. 怎么发现的

第 9 回合改完壳（技能面板）后，本回合补跑**一直推后没跑的性能门**：

```powershell
uv run python scripts/perf_all.py --quick --component shell
```

输出：

```text
[ SKIP ] shell_build.py        the shell still compiles
[ SKIP ] e2e_memory.py         the shell drives a real Core end to end
[ SKIP ] e2e_ui.py             ...
...（9 条全部 SKIP）

ran 0 step(s) in 0.0s
PERF_ALL_OK          <<< 退出码 0
```

**9 条全被跳过、一步没跑，却打了同一句 `PERF_ALL_OK` 并退 0。**

`shell` 组 9 条**全部**是 `long_running`，而 `--quick` 跳过所有 `long_running`
（`perf_all.py:111`）。于是「快跑一下壳」，实际是**一步都没检查**，
而读终端的人（包括我）会把它当成壳的门是绿的。

同一天 `--quick --component storage` 也是同一个形状：2 条全跳、`ran 0 step(s)`、OK。

## 2. 为什么这很危险

AGENTS.md 里反复强调的正是这一类：

> **门自己不能有「永不返回」这个失败方式**

这句话管住了「挂住」，但没管住**「跑完 0 步」**。两者的后果是同一个：
**从外面看，「还在跑」「没跑」和「已经过了」是同一个样子。**

而我第 9 回合正是把壳的改动**当成已经过门**的：那一回合的文档写了
「`pnpm build` 绿」——那是真的——但**整条壳门禁从未执行**，
我在第 10 回合被 checkpoint 吃掉之后，第 11 回合才第一次真跑。

## 3. 修法

`PERF_ALL_OK` 之前加一条**执行数下限**（`perf_all.py:173`）：

```python
ran = len(selected_specs) - len(skipped)
...
if selected_specs and ran == 0:
    print(f"every one of the {len(selected_specs)} selected step(s) was skipped"
          " -- nothing was checked")
    print("PERF_ALL_NOTHING_RAN")
    return 1
print("PERF_ALL_OK")
if skipped:
    print(f"(partial: {len(skipped)} step(s) skipped by --quick)")
```

两处设计：

- **只在「选中了但一步没跑」时失败**。真正空目录（`selected_specs` 为空）
  仍然是 OK——那是「没有可跑的东西」，不是「跳过了所有东西」。
- **部分跳过仍然 OK，但把「这是部分」打出来**。`--quick` 本来就是为了快，
  不该因为跳过而变红；但它**不能读起来像全跑过**。

## 4. 报告其实一直是诚实的

值得记下：`--json-out` 的报告**从没骗人**：

```json
"summary": {"selected": 9, "passed": 9, "failed": 0,
            "skipped": 0, "missing": 0, "gating_failures": 0}
```

`skipped` 是分开统计的，`build_performance_run_report` 还会在结果没覆盖整个
选择目录时抛 `ValueError("performance results must cover the selected catalog")`。

**骗人的只有终端那一行**——而终端那一行正是人真正会读的东西。

## 5. 顺带修掉：`--component` 传两次只跑最后一个

`--only` 一直是 `action="append"`（可重复），而 `--component` **不是**：

```python
# 修前
parser.add_argument("--component", choices=..., help="...")
# 修后
parser.add_argument("--component", action="append", choices=..., help="... (may be repeated)")
```

于是 `--component storage --component protocol` 只跑 protocol，
**storage 的两条根本没被选中**，而命令读起来像是跑了两组。
这和 §1 是**同一个形状的假绿**：看起来覆盖了，实际没覆盖。

`PerformanceRegistry.select()` 同步放宽为接受一个名字**或一串名字**
（单个字符串照旧可用），并加了判据：

| 输入 | 行为 |
|---|---|
| `"protocol"` | 照旧（向后兼容） |
| `("protocol","tooling")` | 并集，保持目录顺序 |
| `("protocol","protocol")` | `ValueError: components must be unique` |
| `("protocol","")` | `ValueError: component must be non-empty` |
| `()` | 等同不过滤（不是「什么都不选」） |

**实跑**：`--quick --component storage --component protocol` 现在
**storage 的 `db_growth` / `loop_lag` 出现在输出里**（被 `--quick` 跳过，
符合预期），证明两组都进了选择。

## 6. 第 9 回合那条「e2e_ui 是红的」结论**是错的**

第 9 回合我报 `scripts/e2e_ui.py` 红、死在 `.backup-list`，并推断是别的切片的锅。
本回合复核：

- `uv run python scripts/e2e_ui.py` → **9 步全过**，含我当时失败的那一步
  `settings: backup create + verify`；
- 整条壳门禁 9/9 ok（`shell_build`、9 条 e2e、`shell_cargo_test`）；
- 成因查明：`shell/e2e/ui.e2e.mjs` 的 mtime 是 **10/17 07:40:14**，
  **晚于**我那次运行（约 06:00–06:27）——它的所有者在此之间修好了它
  （修法是 `env: { ...process.env, SORA_PACING: "off" }`，关掉回复停顿，
  夜里跑不会因为 pacing 抛硬币而停顿）。

所以当时**「不是我的锅」对，「它坏了」也对**——那是一处真实故障，不是 flake。
我当时因为 stash 对照被别的切片 WIP 干扰而「只报事实不报结论」，这个克制是对的，
但**之后两个回合没再复核**，于是「可能是别人的问题」在文档里挂了很久。
**无法对照时留下的怀疑，必须在下一个回合结掉。**

## Verification

**修法本身（实跑四向）**：

| 情形 | 命令 | 结果 |
|---|---|---|
| 选中 9 条、跑 0 条 | `--quick --component shell` | **`PERF_ALL_NOTHING_RAN`，exit 1** |
| 全跑 | `--component protocol` | `PERF_ALL_OK`，exit 0 |
| 全跑（3 条） | `--quick --component tooling` | `PERF_ALL_OK`，exit 0 |
| 部分跳过 | `--quick --component ai-runtime` | `PERF_ALL_OK` + `(partial: 6 step(s) skipped by --quick)`，exit 0 |

**可证伪性（负对照，实跑）**：把判据改成 `if False and selected_specs and ran == 0`，
`--quick --component shell` 立刻**退回 exit 0 + `PERF_ALL_OK`**——假绿被精确复现；
对应的新用例 `test_a_run_that_executes_nothing_does_not_report_ok`
同时**转红 1 failed / 14 passed**。还原后 15 passed。

**新增回归用例**（`tests/test_performance_catalog.py` 14 → 16）：

- `test_a_run_that_executes_nothing_does_not_report_ok` —— 真跑 CLI 两个方向：
  空跑必须非 0 且**不得**出现 `PERF_ALL_OK`，真跑必须 0 且出现它。
  带上「反向」，这条门就不可能靠「永远失败」蒙过。
- `test_repeating_component_selects_every_group_named` —— 重复 `--component`
  取并集、单字符串仍可用、重复名与空名报错、空序列等同不过滤。

**这一回合第一次真正跑过的门**：

```text
[  ok  ] shell_build.py           the shell still compiles  (6.9s)
[  ok  ] e2e_memory.py            the shell drives a real Core end to end  (9.2s)
[  ok  ] e2e_ui.py                the settings journey: diag, backup verify, lineage, memory search  (9.7s)
[  ok  ] e2e_qq_pairing.py        adopting a QQ openid restarts Core so the new allowlist is read  (5.6s)
[  ok  ] shell_cargo_test.py      the Rust shell: env allowlist, DPAPI secrets, Core supervision  (1.2s)
[  ok  ] e2e_appearance.py        the appearance and theme journey, including the 390px layout claim  (8.2s)
[  ok  ] e2e_life_project.py      turn -> evidence -> next step -> interrupt -> restart recovery  (5.7s)
[  ok  ] e2e_model_failure.py     the model failure and recovery surface  (8.1s)
[  ok  ] e2e_copresence_shared.py joint attention highlight and shared activity progress (E9)  (4.7s)

ran 9 step(s) in 59.3s
PERF_ALL_OK
```

即**第 9 回合的技能面板确实过了壳门禁**（`shell_build` 含 `vue-tsc`）。

`storage` 组**全量** 2/2 ok（`db_growth` 4.2s、`loop_lag` 10.4s）——
`loop_lag` 正是覆盖「批量迁移时事件循环不卡」的那条，与第 8 回合的 `0053` 迁移相关。

`tooling` 3/3 ok（`lint_scripts` / `doc_claims` / `watchdog_check`）；
`protocol` 1/1 ok。
`ruff check src ../tests scripts ../scripts` → `All checks passed!`；
`scripts/lint_scripts.py` → `LINT_SCRIPTS_OK`；`scripts/doc_claims.py` → `DOC_CLAIMS_OK`；
`scripts/acceptance_smoke.py` → `ACCEPT_SMOKE_OK`。

**全量 `uv run pytest -q`（本回合三次）**：

| 次序 | 读数 |
|---|---|
| 第 1 次（改 `--component` 之前） | **2830 passed / 0 failed**，exit 0（718.55s） |
| 第 2 次（当前树） | 1 failed / 2842 passed，exit 1（837.34s） |
| 第 3 次（当前树，带 `--durations=0` 并把输出写出） | **2843 passed / 9 skipped / 3 xfailed / 0 failed**，exit 0（1049.31s） |

第 2 次唯一的红点：`tests/test_wire_care_backup.py::test_migration_prepare_verify_retire_ws`。
**第 3 次没有复现，`FAILED` 行为零。**

**关于那个红点（如实报，含我做不到的事）**：

- 该文件**不属于本片**：最后提交 `06d4bfb`（arch 收尾批），mtime **10/12 21:57**，
  本会话没碰过；`git status` 干净。
- 它**全文零处**引用 `performance`（`grep` 确认）；IPC/backup 路径对
  `performance` 的引用数也是 **0**。本片改的 `perf_all.py`（CLI）与
  `performance.py`（选择逻辑）**不在它的调用路径上**。
- **单跑必过**：单独跑该用例 1 passed；整个文件 **6 passed**；连跑 **5 次全 6 passed**。
- 第 3 次全量（同一条树）**没有复现**。

结论：**一处与本片无关、只在全量负载下偶发的顺序/资源耦合失败**。
**我没有定位到它的根因**（Windows 上没有 `py-spy`，也没有配 pytest timeout，
拿不到挂起时的栈）。**这条红旗留给该文件的所有者**——但它的复现率低到
需要连续多次全量才能碰到，不阻塞本片。

### 附：本回合还撞到一次**真的**挂起（比 §1 更值得记）

第 2 次全量跑到约 55 分钟时，pytest 进程 **CPU 冻结在 221.09s**、
5 秒零增长、50 分钟零输出——**真挂住了**（`Get-Process` 的 CPU 采样是判据，
不是「看起来很久」）。

三条事实：

1. **`pyproject.toml` 里没有配任何 pytest timeout / watchdog**：
   ```toml
   [tool.pytest.ini_options]
   asyncio_mode = "auto"
   testpaths = ["../tests"]
   pythonpath = ["src"]
   ```
   所以一个挂住的用例会**无限期挡住整条全量**，且没有任何东西会报出来。
2. 那一轮我是用 `| Select-Object -Last 4` 收尾的——**管道会把输出缓冲到进程结束**，
   于是**挂住与「还在跑」在终端上完全一样**，我看了 50 分钟才知道。
3. 机器上**还有另一个 pytest 在跑**（PID 25340，12:08 启动、CPU 784s），
   与我这次无父子关系，它在抢 CPU。第 3 次全量因此从 12 分钟变成 **17.5 分钟**。

我做的临时对策（不是修复）：把 `-q` 输出 `Tee-Object` 写出，
并**按百分比轮询**，这样「跑到哪了」可观测。
第 3 次据此看到 12%→22%→…→100% 稳步推进，确认**这次没挂**。

**这也再次印证本片 §1 的论点**：门禁最危险的失败方式不是「报错」，而是
**「跑完 0 步」和「永远不返回」——两者从外面看都像「还在跑」**。
本片修了前者（空跑不再打 OK）；**后者（没有超时）本回合只发现、未修**。

## 仍然存在的问题（写明）

- **全量 pytest 没有配置任何超时**：挂住会无限期挡住整条门，且从外面看
  与「还在跑」一样。本回合撞到一次真实挂起（CPU 冻结 50 分钟）。
  **本片只发现、未修**——加超时需要先决定是加 `pytest-timeout` 依赖
  （要同步 `companion-architecture-v2.md` §3.1 与 `test_adr_packages.py`）
  还是用 `faulthandler` + 外部期限，这是个需要单独一片的决定。
- `--quick` 本身仍是**部分**门禁；新输出会写明 partial，但不会替你跑完。
- `tests/test_wire_care_backup.py::test_migration_prepare_verify_retire_ws`
  在全量中**偶发**失败（第 2 次红、第 3 次绿），根因**未定位**，不属于本片。
- 本回合跑过的门：`shell`（9/9）、`storage`（2/2，含 `loop_lag` 覆盖 `0053` 迁移）、
  `tooling`（3/3）、`protocol`（1/1）。
  **未跑**：`cognition`、`ai-runtime`、`distribution` 的全量组。
- 未跑：`eval_all.py`、冻结烟测。
- §12 的 13 个 API 里 9 个仍不存在；选项 B/C 仍未开始。
- **仍未提交。**
