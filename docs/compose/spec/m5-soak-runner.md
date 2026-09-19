---
feature: m5-soak-runner
status: delivered
updated: 2026-09-19
branch: master
commits: (post-5ea4340 settings commit)..HEAD
---

# M5：Soak 仿真 runner（连续运行 / DB 增长 / 重启持久化）

## Report

**What was built** —

- `core/src/sora/runtime/soak.py`：WS 驱动的 soak 钻孔——
  - 子进程拉起真实 Core（`python -m sora`，offline model、零 Provider），
    经 WS auth（首条 auth，token 不进 URL）注入对话负载
  - 每条消息采样 state.db+WAL 字节与进程工作集（psapi，best-effort）
  - **kill/重启持久化演练**：同一数据目录重启 Core，`core.snapshot` 验证历史仍在
  - JSON 报告：sent/acked/failed、db 增长、rss、restart_resumed、错误清单
- `core/scripts/soak_run.py`：CLI（`--messages/--interval/--restart-after/--data-dir/--out`），
  退出码按 acked==sent 判定
- `tests/test_soak.py`：微型 soak（4 条消息 + restart_after=3）断言全链路

**实测记录（本机，沙箱内 CLI）** —

```json
{"duration_s": 6.48, "sent": 30, "acked": 30, "failed": 0,
 "restart_resumed": true, "snapshot_messages_after_restart": 50,
 "db_bytes_start": 602112, "db_bytes_end": 4512024, "db_bytes_growth": 3909912,
 "rss_start": 4980736, "rss_end": 4980736, "rss_peak": 4980736}
```

**Verification** —

- `uv run ruff check src ../tests`：PASS；`uv run pytest -q`：**151 passed**
- CLI 30 消息 + restart-after 20：SOAK_OK（上表）
- 诚实标注：rss 采样在本会话的受限环境中被虚拟化（子进程自报 37.8MB，跨进程查询恒 5MB）；
  报告字段标注 best-effort，请在不沙箱的终端跑 CLI 取真实内存曲线
- soak ≠ 30/90 天长期试用：小时级 soak 可随时运行，真人长期试用仍需墙钟时间

## [S1] Problem

M5 要求「连续运行、睡眠唤醒、数据库增长、任务积压和资源释放测试」，
此前没有任何自动化手段产生这类证据。

## [S2] Design

- 驱动走真实进程 + WS（非 in-process）：覆盖 uvicorn/鉴权/run 控制器/全部 store 的真实路径
- 成功判定忠实于协议：成功回合以 `conversation.delta(done=True)` 收尾，
  终态 `conversation.run_state` 只出现在取消/出错（实现前先读 RunController 源码确认）
- 重启演练复用 Restore 的"重启边界"哲学：数据目录是事实，进程死了连续性还在

## [S3] Out of Scope

小时级 soak 编排、真人 30/90 天试用、多会话并发负载、取消风暴注入。

## Tasks

- [x] T1: soak 驱动 + CLI + 测试
- [x] T2: 全量验证绿 + CLI 实测
- [x] T3: 切片报告
