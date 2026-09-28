---
feature: release-readiness-local-prep
status: in-progress
updated: 2026-09-27
roadmap: 11.10
---

# 11.10 发布验收：本地可准备项盘点（2026-09-27）

11.10 的完整验收需要外部条件（真实 CA 证书、第二台 Windows 设备、
跨日真人试用）。本盘点把「本地已经能做的」与「必须等外部条件的」分开，
避免把准备说成验收。逐项引用真实存在的脚本/文档，不夸大现状。

## [A] 本地已可执行（脚本与链路已存在）

| 项 | 入口 | 现状 |
|---|---|---|
| 冻结 Core（PyInstaller onedir） | `powershell -File core/scripts/build_core_exe.ps1` → `core/dist/sora-core/` | 链路已用（perf_all 的 frozen smoke 依赖它） |
| 冻结烟测 | `core/scripts/frozen_smoke.py`（已并入 `perf_all.py` 门禁） | 离线真实冻结包启动验证 |
| Tauri release 构建 | `cd shell && pnpm tauri build` → `shell/src-tauri/target/release/sora-shell.exe` | 常规构建可用 |
| NSIS 安装包组装 | `powershell -File installer/assemble_probe.ps1` → `dist/sora-nsis-probe/` + `Sora-Setup-probe.exe` | makensis 探测、payload 组装、打包一条链 |
| 自签名 Authenticode 演练 | `powershell -File installer/sign_probe.ps1` | 自建 CodeSigningCert + Set-AuthenticodeSignature + 篡改拒绝检查（SIGN_OK + HashMismatch 预期验证）；**生产换真 CA 证书同一命令**；注意 assemble 重新打包后需重跑签名 |
| 分钟级 soak（离线模型） | `uv run python scripts/soak_run.py --messages 40 --interval 0.2 [--restart-after N] [--out dist/soak.json]` | 真实 Core 进程 + WS 回合（认证消息）+ 可选重启恢复演练，JSON 报告 |
| 30/90 天仿真的本地近似 | `scripts/soak_run.py` 提高消息数 + 多次 restart | 仅分钟级；不能替代跨日真人试用 |
| 静态验收扫描 | `core/scripts/acceptance_smoke.py`、`eval_all.py`、`perf_all.py`（18 项，其中 10 项为门禁） | 全量门禁的一部分 |
| 干净机仿真报告（历史） | `docs/compose/spec/m5-clean-machine-simulation.md`、`m5-backup-export.md`、`m5-migrate-retire.md` | M5 已做过冻结包迁移/退役演练 |

## [B] 部分可做，但有明确差距

- **隔离安装**：安装包与签名链路在 [A] 已可用；「干净 Windows x64、无
  Python、中文/空格路径、WebView2 缺失分支」需要一台干净环境。当前开发机
  无法证明，只能用虚拟机快照补——尚未建立可重复的 VM 快照流程。
- **备份/恢复**：`backup.create/list/verify/restore` IPC 与
  `docs/compose/spec/m5-*.md` 演练已存在；「另一个 Windows 用户/设备恢复
  加密库」依赖 11.6 的跨设备恢复项（SQLCipher 密钥随 DPAPI current-user
  绑定本机——跨设备需要 rekey/导出密钥流程，尚未实现）。
- **30/90 天仿真**：`soak_run.py` 可加压到长消息序列，但无跨日时钟推进；
  需要扩展 `--days` 式仿真心跳（本地可做，未排期）。

## [C] 只能等外部条件（如实标注，不准备替代）

- 正式 CA 证书购买与信任链（企业/个人身份确认）；
- 真实双机（第二台物理设备）的加密备份/迁移/恢复实测；
- 至少一次跨日真人试用与睡眠/唤醒、资源增长记录；
- 实际更新渠道的签名验证与下载中断恢复（需要真实分发渠道）。

## 结论

11.10 的本地准备度：**[A] 全部可随时执行**，[B] 三项有明确差距
（VM 快照流程、跨设备密钥、soak 跨日推进），[C] 需外部条件。按路线图
约定：这些准备证据不关闭 11.10；发布门槛仍待 [C] 完成后统一验收。
