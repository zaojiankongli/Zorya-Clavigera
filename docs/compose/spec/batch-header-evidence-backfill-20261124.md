---
feature: batch-header-evidence-backfill
status: implemented
updated: 2026-11-24
---

# 旧证据批次头回填（2026-11-24）

## 1. 目标

2026-11-21 之前，`_deferred_prompt_text` 把连续多条消息拼成带框文本写进证据：
首行说明，每条消息有时间戳和说话人前缀。事实抽取作用在整段文本上，
`我叫阿策` 被批次头挡住，只剩 `likes/喝咖啡`。新数据已经去掉批次头
（`memory-write-and-voice-20261121.md`），旧证据需要一次性回填。

## 2. 脚本

`core/scripts/backfill_batch_header_evidence.py`：

- 默认 dry-run，只读并打印将新增的事实，一行不写；`--apply` 才写。
- `--apply` 前用 SQLite `Connection.backup()` 给 `state.db` 与
  `memory-independent.db` 做一致快照，输出 `*.backfill-<YYYYMMDD-HHMMSS>.db` 并打印
  备份路径；若加密或打不开才退回文件复制，并连 `-wal/-shm` 一起拷。
- 启动时用 `tasklist` 检测 `sora-core.exe` / `Sora.exe`，运行中直接拒绝。
- 来源判定：只读 `state.db` 的 `evidence_events JOIN conversations LEFT JOIN messages`；
  `conversations.title LIKE 'Gateway:%'` 或 `messages.produced_by = 'text-surface'` 当作
  Gateway 来源跳过；`title='对话'` 且 `produced_by` 为空才是主人私聊；其余
  `unknown-source` 跳过并计数。
- `strip_batch_header` 只剥首行说明与 `[MM-DD HH:MM]` 时间戳。冒号后的内容不再无条件
  切成「昵称：正文」：`朋友说：我喜欢猫` 必须保留完整原话交给抽取守卫，避免被误记成
  `user/likes/猫`；`我的爱好：跑步` 也不会丢掉主语。只有当前缀等于 `onboarding_state`
  中已知的说话人显示名时才剥；拿不到显示名就不剥。
- 每条三元组走 `CognitiveCommitter.commit`（`owner='memory'`、`evidence=['evidence:<id>']`）
  包裹的 `CognitionStore.upsert_assertion(..., source_evidence_id=<原 evidence id>, _conn=conn)`；
  没有另写 SQL 绕过存储层。提交成功后按运行时 `_mirror_facts_to_provider` 的谓词映射
  镜像到 `IndependentMemoryProvider.remember`，`source` 仍是原 evidence id，`extra`
  标了 `backfill: true`。
- 幂等：只处理 `assertions.status='active'` 中不存在的三元组；重复运行时
  `upsert_assertion` 的 replay 检查也会拦住。

## 3. Verification

环境：`core/`，`UV_PROJECT_ENVIRONMENT=C:\sora-venv`。真实库只读，所有写入都发生在
`.scratch/devflow/backfill-copy2/`（从 `%LOCALAPPDATA%\Sora\data` 复制）。

命令：

```text
uv run python scripts/backfill_batch_header_evidence.py --data-dir ../.scratch/devflow/backfill-copy2
uv run python scripts/backfill_batch_header_evidence.py --apply --data-dir ../.scratch/devflow/backfill-copy2
uv run python scripts/backfill_batch_header_evidence.py --apply --data-dir ../.scratch/devflow/backfill-copy2
```

读数：

```text
evidence rows: 115; processed owner rows: 65
skipped: {'gateway-source': 50}
new facts: 2
WOULD ADD user/name/阿策 | source: [11-18 15:16] 我叫阿策，我喜欢喝咖啡。
WOULD ADD user/likes/喝茶 | source: [11-18 15:21] 我喜欢喝茶。
DRY_RUN_OK (nothing written)
```

复审后在新拷贝库 `.scratch/devflow/backfill-copy3` 重跑。第一次 `--apply` 打印
两份 `Connection.backup()` 备份路径，输出 `APPLY_OK`：

```text
backups: ['..\.scratch\devflowackfill-copy3\state.backfill-20261124-164045.db', '..\.scratch\devflowackfill-copy3\memory-independent.backfill-20261124-164045.db']
```

核对拷贝库：

- `assertions` 中相关的 active 三元组：
  `user/likes/喝咖啡`、`user/name/阿策`、`user/likes/喝茶`。
- `assertion_sources` 对应关系：
  - `user/name/阿策` -> `a63deaac-2014-46a2-bbdf-103d963953d7`
  - `user/likes/喝茶` -> `21178cb6-47a3-453f-9c4e-809342045550`
  - `user/likes/喝咖啡` -> `a63deaac-2014-46a2-bbdf-103d963953d7`（原有）
- `commit_traces` 有两条 `owner='memory'`、`kind='backfill-batch-header-evidence'` 的
  记录，`evidence_json` 是 `["evidence:<原 id>"]`。
- provider 镜像两条：`user叫阿策`、`user喜欢喝茶`，`source` 仍是原 evidence id，
  `extra` 有 `backfill: true`。

复审后的真实库只读 dry-run 输出：

```text
evidence rows: 115; processed owner rows: 65
skipped: {'gateway-source': 50}
new facts: 2
WOULD ADD user/name/阿策 | source: [11-18 15:16] 我叫阿策，我喜欢喝咖啡。
WOULD ADD user/likes/喝茶 | source: [11-18 15:21] 我喜欢喝茶。
DRY_RUN_OK (nothing written)
```

第二次 `--apply`：

```text
evidence rows: 115; processed owner rows: 65
skipped: {'gateway-source': 50}
new facts: 0
APPLY_OK (nothing to write)
```

新增 `tests/test_backfill_batch_header_evidence.py` 锁住转述守卫与备份快照：
`朋友说：我喜欢猫`、`我的爱好：跑步` 不再被无条件按冒号切，只有已知说话人前缀才剥；
SQLite 可读库走 `Connection.backup()` 得到完整快照。

跳过原因只有 `gateway-source: 50`；没有 `unknown-source`。主人私聊 65 条处理完只新增
2 条事实，其余消息没有可抽取的自述事实。

全量 pytest 与结构门禁、ruff、doc_claims、lint_scripts 一并通过门禁顺序；全量失败清单与
环境基线逐条一致（25 failed + 3 errors，均为 ACL/sqlcipher3/watchdog 等环境原因）。

## 4. 未做与风险

- 真实数据目录未执行 `--apply`；用户确认后自行运行。
- 旧情节叙述里的批次头原文没有重写；本脚本只补事实，不改写历史记忆。
- 网关来源与来源判断不了的证据一律跳过，不做猜测归属。
- `text-surface` 是唯一显式排除的 produced_by 值；若未来出现新的非主人 `produced_by`
  会落进 `unknown-source` 被跳过。
