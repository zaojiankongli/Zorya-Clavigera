---
feature: m0-acceptance-20260917
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: d68fd24..ac704d4
---

# M0 验收记录（三片）

## Report

**What was built** — 对已交付的 m0-skeleton / m0-vault-store / m0-shell-supervision 做回归验收，并补一条可重复的集成冒烟脚本。

**Verification** — 2026-09-17，worktree `.worktrees/m0-skeleton` @ `ac704d4`：

| 检查 | 结果 |
|---|---|
| `core`: `uv sync --extra dev --frozen` | PASS |
| `core`: `uv run ruff check src ../tests` | PASS |
| `core`: `uv run pytest -q` | PASS 22 |
| `shell`: `cargo test --lib` | PASS 2 |
| `shell`: `cargo check` / `cargo build` | PASS（产出 `sora-shell.exe`） |
| `shell`: `pnpm build` | PASS |
| 协议 fixtures 重新生成 | 无漂移 |
| `core/scripts/acceptance_smoke.py` | PASS（READY+port、HTTP health、WS auth、错误 token 拒绝、providers=disabled） |
| `sora-shell.exe` 短时拉起 | PASS（进程存活，伴随 python Core） |

未在本环境完成：完整 GUI 交互（托盘菜单点击、WebView2 缺失机）、NSIS 安装包、干净机安装、Live2D/音频设备探针。

**Journey log**
1. 验收脚本初版 `parents[1]` 把仓库根算成 `core/`，导致 `CreateProcess` 目录无效；改为 `parents[2]`。
2. PowerShell 包装 `cargo ... | Select-Object` 易被 NativeCommandError 干扰，验收改用直接命令退出码。
3. 壳 GUI 只做进程存活探针，不作为托盘验收证据。

## [S1] Problem

三片实现后缺少一次集中回归与可重复集成证据。

## [S2] Design

验收范围仅覆盖已声明的 M0 切片契约，不扩展到 NSIS/Live2D/音频设备。

## [S3] Out of Scope

安装包、干净机、真实模型、语音设备。

## Tasks

- [x] T1: 自动化回归（pytest/ruff/cargo/pnpm） — acceptance: 全部 PASS (covers: S2)
- [x] T2: 集成冒烟脚本 — acceptance: `acceptance_smoke.py` 通过 (covers: S2)
- [x] T3: 壳二进制进程探针 — acceptance: `sora-shell.exe` 可启动并拉起 python (covers: S2)
