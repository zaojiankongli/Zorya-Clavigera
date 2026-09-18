---
feature: m5-shell-release-installer
status: delivered
updated: 2026-09-18
branch: master
commits: 132bf5d..HEAD
---

# M5：壳 release 构建 + 安装布局修复 + NSIS 实包

## Report

**What was built** —

- **壳 release exe**：`pnpm tauri build`（Rust 1.98 release profile）产出
  `shell/src-tauri/target/release/sora-shell.exe`——首次在 release 模式编译壳
- **安装布局缺陷修复**（`shell/src-tauri/src/lib.rs` `core_dir()`）：原实现只有
  `SORA_CORE_DIR` 环境变量与**编译期** dev 路径两种解析，安装到用户机器后壳永远
  找不到冻结 Core。现改为三级解析：`SORA_CORE_DIR` → exe 旁 `core/`（安装布局）
  → dev 路径。已用 `dist/sora-core` 存在性判定安装布局
- **NSIS 实包**（`installer/assemble_probe.ps1` + `installer/sora.nsi`）：
  - 布局：app → `%LOCALAPPDATA%\Sora\app\{sora-shell.exe, core\dist\sora-core\...}`；
    用户数据 → `%LOCALAPPDATA%\Sora\data`（卸载器明确不删 data 与 backups，ADR-09）
  - 一条命令完成组装 + makensis 编译（NSIS 3.12，winget 本机安装）
  - 产出 `installer/Sora-Setup-probe.exe`（当前用户权限，无签名 probe）
- **冻结 Core 重构建 + 冻结烟雾**：`build_core_exe.ps1` → `freeze_smoke.py` FREEZE_SMOKE_OK，
  确认新增的 lineage/migration 模块正常进入 onedir 包

**Verification** —

- `powershell -File core/scripts/build_core_exe.ps1`：Built dist/sora-core
- `uv run python scripts/freeze_smoke.py`：**FREEZE_SMOKE_OK**（含 0001–0019 迁移、health ok）
- `pnpm tauri build`：release 链接成功，sora-shell.exe 产出
- `powershell -File installer/assemble_probe.ps1`：**Sora-Setup-probe.exe 产出**（27.6MB，
  NSIS 3.12 压缩 51.9%；payload = sora-shell.exe + core/dist/sora-core onedir）
- **安装布局端到端验证**（不真实安装）：把产物复制为 `%TEMP%\sora-install-layout-test\app\`
  模拟安装布局，置 `SORA_DATA_ROOT` 指向临时目录、清空 `SORA_CORE_DIR/CMD`，启动壳 →
  壳经 exe 旁 `core/` 解析成功拉起冻结 Core，`data/state.db` 生成（迁移完成），
  结束后无残留进程。证明修复后的 core_dir 解析在安装布局下工作

**路线图诚实对照**

| 项 | 状态 |
|---|---|
| 冻结 exe + 冻结烟雾 | 完成（本地可重复） |
| 壳 release exe + 安装布局解析修复 | 完成（含模拟布局端到端验证） |
| NSIS 实包构建（未签名 probe） | 完成（构建产物；未在本机真实执行安装） |
| 本机安装/卸载/升级演练 | 未做（真实写入用户机器与开始菜单，留给用户执行安装包） |
| 干净机 / WebView2 缺失 / 签名 | 未做（需外部条件） |

## [S1] Problem

路线图 M5 要求「NSIS 当前用户安装」，此前只有 probe 脚本从未产出实包；
且壳的 core_dir 解析依赖编译期路径，装到用户机器上必找不到 Core——
不修此缺陷，安装包即使构建出来也无法工作。

## [S2] Design

- core_dir 三级解析以「exe 旁 `core/dist/sora-core` 是否存在」判定安装布局，
  dev 布局保持 canonicalize 兜底，环境变量优先级不变（AGENTS.md 壳启动顺序不变）
- 安装目录与数据根分离：binaries 在 `Sora\app`，数据在 `Sora\data|backups`，
  卸载只删 app——把 ADR-09「不写安装目录/不误删数据」编码进卸载器
- 组装脚本化（assemble_probe.ps1）：冻结、壳构建、NSIS 三步可重复执行

## [S3] Out of Scope

签名、WebView2 在线/离线引导、更新通道、本机安装演练、程序/模型分包。

## Tasks

- [x] T1: 壳 release 构建 + core_dir 安装布局修复
- [x] T2: 冻结重构建 + 冻结烟雾
- [x] T3: NSIS 3.12 安装 + 组装脚本 + 实包构建
- [x] T4: 模拟安装布局端到端验证（壳→冻结 Core→建库）
- [x] T5: 切片报告与诚实清单
