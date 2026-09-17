# Tauri shell（M0 进程监督）

职责：

- 选定数据根（默认 `%LOCALAPPDATA%\Sora`）
- 以绝对路径启动 Python Core，解析 `SORA_CORE_READY`（含 host/port/token）
- 首条 WS 消息 `auth`（token 不进 URL）
- 关窗进托盘；托盘「退出」结束 Core

开发：

```powershell
# 在 worktree 根
cd shell
pnpm install
pnpm tauri dev
```

环境变量：

- `SORA_CORE_DIR`：core 项目目录（默认 `../core`）
- `SORA_CORE_CMD`：完整覆盖启动命令
- `SORA_DATA_ROOT`：数据根覆盖
