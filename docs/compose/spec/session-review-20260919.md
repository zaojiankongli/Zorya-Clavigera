---
feature: session-review-20260919
status: delivered
updated: 2026-09-19
branch: master
commits: fc1d979..HEAD
---

# 会话复审：对全部已交付切片的真刀真枪审查

## Report

**审查方法** — 逐片重读实现 + 用可执行复现验证怀疑点（不靠回忆和自觉），
发现的真实缺陷按严重度修复并补回归测试，复审后全量门禁 + 真实模型烟测复跑。

**发现并修复的真实缺陷（2 个）** —

1. **模型请求中用户消息重复**（中等，浪费 token/可能扰动模型）：
   `RunController` 构建 history 时包含刚插入的当前用户消息，而适配器又单独追加
   `user_text` → 提供给模型的 messages 里同一句话出现两次。用捕获型模型实证
   （"user turn occurrences in request: 2 → DUPLICATED"）。
   修复：构建 history 后从尾部剔除该轮用户条目（由 user_text 单独承载）；
   回归测试锁住（`test_auto_tool_loop_executes_and_continues` 断言 user_turns==[]）。
   缺陷源自最初适配器，非本会话引入，但被沿用到真模型路径。
2. **壳重连后残留失效批准请求**（低）：Core 重启后 `pendingApprovals` 不清空，
   旧 operation_id 的批准会得到 "unknown"。修复：hello.ack 鉴权成功时清空队列。

**加固（1 处）** —

- `open_backup_read_only`：备份缺表/结构异常时原本抛 `sqlite3.OperationalError`
  会炸断整个 WS 连接——改为返回 `{"ok": false, "error": ...}` 数据。

**复审过但确认无问题的区域（采样）** —

- 时间戳字符串比较（restore 新旧检测）：全链路 `_utc_now()` 统一 UTC ISO，无混时区
- `restore_backup` 顺序：先建替换文件再归档当前库（上次审查已修），失败窗口已闭合
- `soak` 子进程 stop/terminate、WAL 持久化、READY 解析
- `compare_states`/`digest_db_file` 的 int()/编码边界
- 工具环 `seq`/`assembled` 跨轮闭包累加、超时路径、取消传播
- 硬约束逐条：SQLite 单机事实库 ✓ 零 Provider ✓ token 不进 URL/日志 ✓
  ADR-09 数据不进安装目录（卸载实测）✓ vault 不进备份 ✓ disabled 不假装出声 ✓

**复审后验证** —

- `ruff` PASS；`pytest -q`：**164 passed**（+回归测试）；`pnpm build` PASS
- 真模型烟测 6/6 复跑（REALMODEL_SMOKE_OK，DashScope qwen-flash）：
  流式/持久化/取消/取消纪律/记忆闭环/工具环在修复后行为不变

**复审中确认的已知限制（非缺陷，记录在案）** —

- `LineageRegistry.fork()` 更新与历史写入非原子：极端崩溃窗口丢一条 history 条目
  （epoch/branch 变更本身是主信号，检测不受影响）
- `prepare_migration` 对对象仓无体积护栏（本地盘打包，网络传输由用户负责）
- MiMo TTS 非流式：首音延迟依赖语句队列层（设计文档已记录）

## [S1] Problem

多切片快速交付后缺少一次整体性的怀疑式复审。

## [S2] Design

怀疑点必须用可执行复现证实/证伪；证实即修 + 回归测试；复审结论分
"修复/加固/确认无问题/已知限制"四档如实记录。

## [S3] Out of Scope

对 M0-C5 早期切片（本会话之前）的同等深度复审。

## Tasks

- [x] T1: 复现证实用户消息重复并修复 + 回归测试
- [x] T2: 壳重连批准队列清理 + open_backup_read_only 加固
- [x] T3: 全量门禁 + 真模型烟测复跑
- [x] T4: 复审报告
