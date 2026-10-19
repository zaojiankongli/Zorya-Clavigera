---
feature: real-launch-visibility-gate
status: 已进 perf_all（long_running 成员，21.6s，PERF_ALL_OK）；前置缺失时诚实跳过；人工直跑 SHELL_VISIBILITY_OK（31/40 可见、0 弹窗）
updated: 2026-10-19
baseline: HEAD 7b47c85 + 本片改动
---

# 真启动可见性从「零引用脚本」变成门禁成员（P-01 的门禁半）

## 1. 问题

P-01 的核心不是「窗口起不来」这一条 bug，而是：**壳启动后有没有窗口，没有任何自动门禁在看**。
`core/scripts/verify_shell_visibility.py` 早就在树上，但**零引用**——删掉 lib.rs 的接线调用时
`cargo test` 仍全绿（S4 复核实测）。「没人跑」等于「没人验」。

## 2. 改动

1. **诚实跳过 + 自给自足的数据根**：脚本原来在缺前置时 `return 2`（红），直接注册成门禁成员会把
   「没 cargo build / 非 Windows」变成噪声红。现在缺前置都打印
   `SHELL_VISIBILITY_SKIPPED: <原因>` 并退 0，原因写在输出里，跳过不会被误读成通过。
   同时**去掉对本地 staged 数据副本的依赖**：脚本自己用 `apply_migrations` 在
   `dist/_shell_visibility/appdata/Sora/data/state.db` 建一个最小数据根（每次重建），
   所以干净机器上只要构建过壳就能真跑，不再因为「没有 output/appdata」而永远跳过。
2. **保持二值判据**：本机实测可见 streak 在 29–36/40 之间抖动，所以判据仍是
   「窗口**至少出现一次**可见（`best > 0`）+ 原生失败弹窗 `#32770` **零次**」，
   不设阈值；streak 只作为读数打印。
3. **注册为 `perf_all` 成员**：`shell-visibility`（component `shell`、gates、**long_running**、
   timeout 300s）。它真的拉起 `sora-shell.exe`（含 Core），所以 `--quick` 跳过、
   完整 `perf_all` 覆盖；`--only shell-visibility` 可单跑。

## 3. 真跑读数

```text
perf_all --only shell-visibility
  [ ok ] verify_shell_visibility.py  a real launch shows the main window and no failure dialog
  ran 1 step(s) in 21.6s    PERF_ALL_OK

自建数据根后重跑（perf 成员 22.1s）：
  perf_all --only shell-visibility -> ran 1 step(s) in 22.1s  PERF_ALL_OK

人工直跑 verify_shell_visibility.py（自建数据根）：
  visible_samples=33/40  dialog_samples=0  webview_children=1  fallback_dir_files=232
  SHELL_VISIBILITY_OK

（用旧 staged 副本的一次读数：31/40、0 弹窗、254 文件——判据不变，数据根不同而已。）
```

历史读数（同日）：33/40、35/40；本片再测 31/40——都在抖动范围，判据不变。

## 4. 静态栅栏

`tests/test_shell_visibility_gate.py`（3 项）：

- 四种前置缺失都要有 `SHELL_VISIBILITY_SKIPPED`（数一数，≥4）；
- 判据必须仍是 `visible = best > 0` 与 `dialogs = dialog_samples == 0`，且**禁止**出现
  `best >=` 这类阈值（记录过 29–36 抖动）；
- 注册成员必须 `gates=True` 且 `long_running=True`。

## 5. 诚实边界

- **没有解决「根因」**：本机沙箱为什么按进程拒绝写默认档案目录仍未定位。本片保证的是
  「窗口起不来会被门禁发现」，不是「窗口在任何环境都起得来」。
- **仍需要先构建 debug 壳**：没有 `target/debug/sora-shell.exe` 时成员会跳过（输出里有原因）；
  干净机器上「构建」本身仍是前置，不是覆盖。
- 自建数据根是**最小安装**（明文库 + migrations，可能停在 onboarding），它验证的是「窗口能起来、
  无原生失败弹窗」，不是完整安装的 UI 旅程。
- 仍需**真人关掉本沙箱**复跑一次壳做「沙箱 vs 代码」的分隔实验（P-01 的另一半）；
  在那之前，本机读数只能说明「在这个沙箱下，加了回退后的窗口可见」。
- 没有做冻结产物 / `pnpm tauri dev` 的真实路径（沿用既有边界）。
- 成员在 `--quick` 里跳过（设计如此）；完整 `perf_all` 才跑。

## 6. Verification

```powershell
cd core
uv run python scripts/perf_all.py --only shell-visibility   # 1 step, PERF_ALL_OK（21.6s）
uv run python scripts/verify_shell_visibility.py            # SHELL_VISIBILITY_OK（31/40, 0 dialog）
uv run pytest -q -c pytest.ini ../tests/test_shell_visibility_gate.py ../tests/test_performance_catalog.py
uv run ruff check src ../tests scripts ../scripts
```
