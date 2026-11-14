# 完整性能门读数 — 2026-11-08

`uv run python scripts/perf_all.py` 的完整档跑完 49 步，读数写在
`output/perf-all-full-20261108.log`。`--quick` 档只跑 13 步，
完整档把长场景与浏览器旅程一起驱动。

## 读数

- `ran 49 step(s) in 818.1s`；48 个成员打印 `[ ok ]`，
  1 个既有已知项 `privacy-restore-drill`；`PERF_ALL_OK`，退出码 0。
- 静态与构建：lint_scripts、doc_claims、watchdog_check、protocol_drift、
  shell_lint、shell_build、frozen_smoke、verify_sealed_boot、
  vault_conversion_crash_windows。
- 浏览器旅程：e2e_ui / e2e_busy / e2e_float / e2e_goal /
  e2e_copresence_shared / e2e_skills / e2e_qq_pairing / e2e_core_skills /
  e2e_settings_form / e2e_model_failure / e2e_memory / e2e_appearance /
  e2e_life_project / e2e_inner_space。
- 测量：turn_baseline、first_token、cancel_latency、turn_cost、
  db_growth、loop_lag、startup_time、session_stability（400 回合记忆与状态稳定）。

## 已知项

`privacy-restore-drill` 报「privacy mode does not encrypt state.db, and a
staged restore is consumed while the vault is sealed」。`perf_all.py` 把
它列为 KNOWN FAILURES，整体结论仍是 PERF_ALL_OK；`--quick` 档也报同一项。

## Verification（真实跑过的命令与读数）

- `uv run python scripts/perf_all.py` → `ran 49 step(s) in 818.1s`、
  `PERF_ALL_OK (1 known failure(s))`、退出码 0。
- 全档 `verify_tree.py` → VERIFY_TREE_OK 25 gate(s)（P-409 的
  `output/verify-tree-full-20261108-overview-final.log`）。
- `doc_claims.py` → DOC_CLAIMS_OK；ruff 全范围 → All checks passed；
  进度索引双向门全绿。

## 诚实清单（未做项）

- 真实 Provider 复跑、干净机安装、连续使用与发布证据（F1/F2/F3）
  仍需要外部条件。
- 真实 QQ 账号端到端仍需运行中的 SnowLuma 实例并登录。
