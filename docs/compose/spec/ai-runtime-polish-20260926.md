---
feature: ai-runtime-polish-20260926
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# AI 链路打磨：真实语义检索首次全量 Provider 验证 + 回合 SQL 批量化

## Report

**What was built** —

按会话目标（性能/评测 → 检索/记忆准确率与重视度 → Hermes 风格可扩展 → 每步留档）
本轮完成两件事，并固化三项基线。

### 1. 真实 Provider 语义检索：`sora-embedding-retrieval-cn-v1` v3 全量通过

11.4 的验收条款要求"真实 embedding 的质量另记 profile/版本/样本"。此前
2026-09-22 只跑过 6 条样本的受限标注集（不作为验收）。本次首次以真实 Provider
跑完**全量数据集**：

- 入口：`eval_all.py --include-provider`（预算保护开启：dry-run 先验证请求计划
  67 inputs → 3 个 embedding batches，上界 9 次请求；实际消耗在其内）
- **结果：embedding-chinese-provider PASS 7/7**（FTS / vector / fused / rewrite /
  open_rewrite / library_raw / vector_policy 七组，32 个稳定 case，含拒答组）；
  统一评测 **10 PASS / 1 Provider SKIP（MiMo 无 Key）/ 208 cases / 0 failed**
- Profile 记录：用户环境变量配置的 OpenAI 兼容 embedding
  （base URL 主机 `api.siliconflow.cn`，模型 `BAAI/bge-m3`，1024 维；
  `SORA_EMBEDDING_PROFILE` 未显式命名时按主机名派生）。密钥只在环境变量，
  未写入仓库、报告与日志
- **边界（沿用 11.4 约定）**：这是数据集级真实语义检索质量证据；开放域重要度
  识别与长期 provider profile 仍开放，11.4 是否验收由用户确认，不因此自动关闭

### 2. 回合热路径 SQL 批量化：每轮 86.3 → 80.3 条

`stmt_attribution.py` 基线显示最大可归并点：每轮写 3 个视角的 episode appraisal
（companion / inferred_user / relationship），各自 3 条 SQL（episode 存在检查 +
MAX(revision) + INSERT），同一 episode 被重复检查 3 遍 → **9 条/轮**。

- 新增批量 seam `add_episode_appraisals_on(conn, *, episode_id, entries)`
  （`cognition/emotion.py`）：整个批次共享 1 次 episode 状态检查 + 1 次按视角
  GROUP BY 的 MAX(revision) 读取 + 1 次 executemany INSERT。视角是已校验的
  三值白名单，IN 子句为固定三槽字面量占位符——**不拼接任何 SQL**（Mimosa
  安全钩子两次拦截 f-string/format 拼 SQL 后改为全字面量语句，语义不变）
- Hermes 风格约定：`add_episode_appraisal_on` 保留为批量的单条退化形式
  （`AppraisalEmotionStore.add_episode_appraisal` 不变），`runs.py` 的每轮
  三视角路径改为注册一批 entries；未来新增评价视角 = 增加一个 entry，
  不改调用方结构。同批同视角仍获得顺序 revision，supersedes 路径保持
  逐条目标行校验
- **测量（provider=disabled，10 turns，同一 fixture）**：
  `sora.cognition.emotion:add_episode_appraisals_on` **9.0 → 3.0 条/轮**，
  全轮 **86.3 → 80.3**（约 -7%）；`commit_many`（14.0）与 `validate_refs`
  （8.0，已是逐批单语句 ×8 次调用）不变，列为下一轮候选

### 3. 本轮固化的基线（后续趋势输入）

| 项 | 结果 |
|---|---|
| 统一离线评测 | 9 PASS / 2 Provider SKIP / 201 cases / 0 failed |
| 统一 Provider 评测 | 10 PASS / 1 SKIP / 208 cases / 0 failed |
| `perf_all.py --quick` | 8 步 PASS / 10 长场景跳过 |
| SQL attribution | 86.3 → 80.3 条/轮 |
| first-token / turn-cost | offline stand-in 同进程观察（非 SLA）：TTFT ~21.8ms、turn local ~16.9ms |
| shell | cargo test 16 passed；tauri dev 运行中（provider-config-ui-20260926 切片） |

**关键发现（诚实记录）** —

- 真实 Provider 评测的预算保护链路（dry-run → 上界检查 → SKIP 语义）按设计工作，
  未发生超预算触网。
- 本机用户注册表当前只配置了 EMBEDDING 三件套；chat/TTS 的 Provider 变量在
  任何层级都不存在，"未配置"显示属实（壳层注册表回退见 provider-config-ui 切片）。
- `validate_refs` 的 8 条/轮不是 N+1（函数本身已是批量单语句），是每轮 8 次
  独立调用；合并需要跨 owner 变更收集 refs，动 `commit_many` 契约，留待下片
  单独设计。

## Verification

- `uv run pytest -q`：**777 passed**（776 基线 + 本片新增
  `test_batched_appraisals_keep_sequential_revisions`，episode 定向 16/16）
- `uv run ruff check src ../tests scripts`：All checks passed
- `uv run python scripts/eval_all.py`：EVAL_ALL_OK（201 cases / 0 failed）
- `uv run python scripts/eval_all.py --include-provider`：**EVAL_ALL_OK（208 cases / 0 failed，
  embedding-chinese-provider 7/7）**——真实 Provider 质量首次入档
- `uv run python scripts/perf_all.py --quick`：PERF_ALL_OK（8 步 PASS）
- `uv run python scripts/stmt_attribution.py`：86.3 → 80.3 条/轮（见上表）
- `uv run python scripts/doc_claims.py`：DOC_CLAIMS_OK

## [S1] Problem

11.4 的"真实语义检索"验收缺口始终没有数据集级真实 Provider 证据；AI 回合热路径
存在可归并的重复 SQL（每轮 3 视角评价 9 条语句）。

## [S2] Design

- 评测只跑用户已显式配置的 Provider（零 Provider 约束不破坏），先 dry-run 校验
  请求计划再实跑，预算上限沿用既有 `--max-provider-requests` 机制。
- SQL 批量收在 emotion 模块内的静态 seam：调用方注册 entries，模块内固定语句，
  单条 API 保持兼容；不做动态插件。
- 性能只引用语句条数与结构（机器无关），墙钟仅作同进程相对观察。

## [S3] Out of Scope / 下一步

- `commit_many` 的 per-change trace INSERT 循环与 `validate_refs` 的 8 次调用合并
  （需要跨 owner 设计，动提交契约，单独切片）。
- 开放域重要度识别、长期 provider profile 质量曲线（多次真实运行入 trend）。
- 11.4 是否关闭由用户基于本片证据确认。

## 4. Cognitive writer-fence revision read（2026-09-26）

按新的 AI runtime attribution 继续收束 `commit_many`：原先先执行
`UPDATE cognitive_state SET revision = revision` 再执行独立
`SELECT revision ...`；现改为同一个带 `RETURNING revision` 的 writer-fence
语句。SQLite 仍在同一事务内取得写锁并读取当前 revision，没有改变 CAS、
owner 顺序、evidence 校验、trace 或回滚语义，也没有新增迁移。

Verification（offline / Provider disabled）：

- `stmt_attribution.py --turns 10`：**69.3 → 67.3 SQL/turn**；
- C2 attribution：**18.2 → 16.2 SQL/turn**；
- `commit_many` caller：**8.0 → 6.0 SQL/turn**；
- matched one-fact：plain **58 → 57**、explicit importance **60 → 59**，
  importance delta 仍为 **2**；
- `perf_baseline.py --only turn`：**44.6 → 43.2 statements/turn**；
- `explain_hotpaths.py`：`HOTPATH_PLAN_OK`；
- cognitive commit / perf hotpath / stream persistence / memory runtime 定向回归：
  **43 passed**。
- `first_token.py`、`turn_cost.py`：均输出完整 stage breakdown 并通过；
  墙钟只作为同进程观察，不用于跨机器比较。
- 接入 writer-fence 优化后的全量 pytest：**835 passed**，2 个上游弃用警告。

墙钟只作同进程观察，交付依据仍是 SQL 条数、事务形状和语义回归。
本轮没有连接 Provider，也没有改变开放域检索质量结论。
