# B4 R6：断线补发语义（2026-10-04）

补齐 R3 起就挂在遗留清单里的「`project.step.state` 只有请求/响应、
丢事件靠重查但没有正式契约」。本片给多窗一致性（M1）一个**诚实**的重连语义。

## [S1] Problem

R5 加了终态广播，但广播只对**当时在线的窗口**有效。
一个断线重连的窗口会漏掉「她做完了」这件事，而设计 §9 要求推送事件有
seq 与重连补发语义。

三条看起来 plainly 的路，都是错的：

1. **加事件日志表。** 硬约束写着「SQLite 是唯一事实源，派生状态不存第二份」。
   事件日志就是 step 历史的第二份拷贝，它会与第一份不一致，而且要配保留策略。
2. **只用时间戳做游标。** 同一时钟 tick 内完成的两个 step 有相同 `ended_at`，
   `>` 会静默丢掉第二个——**而心跳正是一 tick 跑多个 step 的那个**。
3. **用 step_id 做并列消解。** step_id 是随机 UUID，同一时间戳下新插入的行
   可能排在既有行**之前**，于是被游标跳过。随机不是顺序。

## [S2] Design

### 游标是 `(ended_at, rowid)`

`rowid` 是 SQLite 的插入序列：单调、已存在、**不是任何状态的第二份拷贝**。
`activity_attempts` 是普通 rowid 表（TEXT 主键），所以它天然可用。

```text
ORDER BY a.ended_at ASC, a.rowid ASC          -- 由旧到新
WHERE  (a.ended_at, a.rowid) > (:ts, :rid)    -- 严格更新
watermark = 本页最后一行                        -- 即最旧的一行
```

**排序方向是最旧优先**，不是最新优先。这一点我一开始搞反了：
直觉上 feed 应该最新在前，但对重连而言客户端要的是「我**漏掉**的东西」，
也就是比游标**更新**的记录；降序游标得倒着走完整段历史才够得着。
升序 + 取本页最旧一行，翻页就是顺着时间往前走。

### has_more 必须显式

多取一行只为了知道还有没有。静默截断会留下一个「以为追上来了」的客户端——
这与上一页那个丢失的 step 是同一类错误：**看起来对，其实不完整**。

### 只查终态

`WHERE a.ended_at IS NOT NULL`。还在跑的 step 没有 `ended_at`，
它还不是补发材料。

### 迁移 0033

`ix_activity_attempts_ended ON activity_attempts (ended_at) WHERE ended_at IS NOT NULL`。

**是索引而不是事件日志**——理由同上。partial 让 queued/running 行根本不进索引，
而不是进去再被过滤掉。测试直接查 `sqlite_master` 断言它是 partial 的：
不匹配查询形状的索引是最贵的那种「无操作」。

## [S3] Scope / Out of Scope

**做**：`list_recent()`、`project.step.list` IPC、迁移 0033、10 条测试。

**不做**：Envelope 的 `seq` 字段（协议里存在但**全项目无人写入**，
我没有顺手改它——那是一件独立的事，改了要动所有广播方）；
UI 侧的分页消费；跨进程游标持久化（客户端存自己的 watermark 即可）。

## [S4] Files

- `core/src/sora/application/activity_execution.py`：`list_recent()`；
  `normalize()` 增 `proposal_id`；
- `core/src/sora/ipc/server.py`：`project.step.list` 分支；
- `core/src/sora/protocol/messages.py`：`PROJECT_STEP_LIST`；
- `core/src/sora/store/db.py`：迁移 0033 + 注册；
- `packages/protocol/*`：已重生成；
- `tests/test_activity_step_catchup.py`（新，10 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_activity_step_catchup.py` | **10 passed**：无终态时返回空页且 watermark 为 None；**补发载荷与实时广播同形状**（`set(snapshot) == set(broadcast)`，客户端不需要两个解析器）；**只返回 watermark 之后完成的**；**截断时 `has_more=True`**（不撒谎）；**按 watermark 翻页能取全且不重复**；**运行中的 step 不是补发材料**；可按项目收窄；**没有广播器也能补发**（查询不依赖见过事件）；失败/中断的 step 也能补到；命令**经真实 WebSocket 可达**；**0033 索引确实是 partial 的** |
| B4 八组 + vault/对话/网关/生命线/生产者/仲裁/同意门/共享项目 | **204 passed** |
| `acceptance_smoke.py` | **ACCEPT_SMOKE_OK** |
| `eval_shared_project_lifecycle.py` / `doc_claims.py` / `ruff` | **13/13** / **DOC_CLAIMS_OK** / 全绿 |
| 全量 `uv run pytest -q` | **1626 tests / 3 failed / 12 skipped**（3 条为既有 C1 评测） |

## [S8] 我在这一轮犯的一个错误（必须记录）

我用一段脚本批量改文件，最后一行把 `p.write_text(...)` 写成了本该是
`t.write_text(...)` 的样子——**结果把 `core/src/sora/ipc/server.py`
（1300+ 行）整个覆盖成了测试文件的内容**。

恢复过程：`git checkout` 回 HEAD（1247 行），逐条重放我自己的 4 处改动
（step 命令块、`step_coordinator` 参数与赋值、VAULT_LOCK 失效、`project.step.list`）。
前 3 处顺利，第 4 处暴露出一个**更严重的问题**：

**HEAD 版本的 `server.py` 里完全没有同意门代码（`grep -c consent` = 0）。**
也就是说，我覆盖掉的不只是自己的改动，还有**接手时工作区里已存在的、未提交的
C4 同意门改动**。`test_companion_project::test_ipc_consent_round_trip_and_owner_filter`
立刻失败并暴露了这一点。

我按测试期望把 `project.companion.consent` 命令与 `project.create` 的同意检查
重新写回（检查放在 shell 可见的路径上，因为客户端总能跳过客户端检查，
规则必须放在跳不过的地方），全量测试随即回到只剩那 3 条既有失败。

**两个教训：**
1. 批量改文件时，每行都要复核写入目标变量；用 Edit 工具逐处改虽然慢，
   但失败是可见的、且只影响一处。
2. 这次是**运气好**——HEAD 里恰好没有那些未提交改动之外的东西，
   而且有 1600+ 条测试能告诉我恢复了没有。如果被覆盖的是测试文件或迁移文件，
   恢复就不是重放几条改动能解决的了。

## [S9] Limitations / not accepted

- **Envelope 的 `seq` 仍然全项目为 0。** 协议字段存在但无人写入；
  本片没有动它，因为改它要动所有广播方，属于独立一片。
  补发靠 `watermark` 而不是包内的 seq。
- **补发按时间/rowid 游标，不是按订阅**：一个只关心某个项目的客户端要自己
  带 `project_id` 过滤，没有服务端订阅。
- **首次调用（无 watermark）返回最旧的一页**，不是最新一页。
  冷启动想要最近的，客户端要翻到最后一页。这是有意的取舍，已写进 docstring。
- 抢占仍不取消网络请求；锁库三步只做第一步；分享只到"被 C4 仲裁"为止；
  自治开关与预算仍无 UI；无 checkpoint。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
