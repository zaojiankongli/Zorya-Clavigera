# Sora 11.1—11.10 全路线图 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 把路线图第 11 节的 11.1—11.10 全部分成可执行的实现、评测、性能和发布计划，按依赖逐片完成，不把局部探针或旧报告误写成产品验收。

**Architecture:** Sora 继续采用本地模块化单体：SQLite 是唯一事实库，Core 拥有记忆/情绪/关系/项目状态，Shell 只渲染语义 Presentation，Provider 只通过端口接入。扩展使用静态、不可变、allow-listed registry/manifest；内容包与程序插件分离，不扫描用户目录，不在热路径执行动态代码。

**Tech Stack:** Python 3.12 + asyncio + SQLite/SQLAlchemy、Tauri 2 + Vue 3 + TypeScript、Pydantic AI slim/HTTP adapter、FTS5/可选 sqlite-vec、PyInstaller onedir、NSIS、pytest、ruff、版本化 JSON evaluation dataset。

---

## 0. 总执行规则

### 0.1 权威顺序

实现时始终按以下顺序解释冲突：

1. `docs/spec/desktop-companion-revival.md`
2. `docs/spec/companion-architecture-v2.md`
3. `docs/spec/sora-overall-plan.md`
4. `docs/compose/spec/*.md`
5. 本计划

本文件是执行计划，不替代产品规格、架构契约或路线图。

### 0.2 不可违反的边界

- SQLite 是单机事实库；对象仓只存字节。
- 未配置 Provider 时不连接 Chat/TTS/ASR/Embedding/Vision/Omni。
- WS token 只在首条 `auth` 消息中传递，不进 URL 或日志。
- Core 只发语义 Presentation；Shell 不拥有角色状态。
- 记忆、情绪、关系、项目和成长状态不能由 UI 或 Provider 私自维护。
- `forget`、revision、CAS、cancellation generation 必须阻止旧状态重新进入上下文。
- private inner 不默认送外部 Provider。
- disabled 语音只能降级为文字，不能伪装成已播放。
- 所有新扩展先进入静态 registry/port/typed contract，再进入业务路径。

### 0.3 当前工作区规则

当前工作区有大量未提交改动。执行本计划时：

- 不执行 `git reset --hard`、`git clean` 或覆盖式复制；
- 先复核当前工作区的测试和报告，不把历史报告直接当作本次证据；
- 每个切片只提交自己明确修改的文件；
- 如果一个切片失败，保留失败证据和失败 case，不用改标签或删测试来“变绿”。

### 0.4 统一验证门

Core 切片默认执行：

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -q
uv run python scripts/eval_all.py --json-out dist/eval-report.json
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite.json
uv run python scripts/doc_claims.py
git diff --check
```

改动 `shell/` 或协议时追加：

```powershell
uv run python scripts/shell_build.py
uv run python scripts/e2e_memory.py
```

改动热路径、索引、保留策略或启动路径时追加：

```powershell
uv run python scripts/perf_all.py --json-out dist/perf-suite-full.json
uv run python scripts/explain_hotpaths.py
uv run python scripts/stmt_attribution.py --turns 10
uv run python scripts/tool_reliability.py --runs 2
```

性能报告主要记录 SQL 条数、caller attribution、query plan、stage completeness 和质量趋势，不使用跨机器绝对毫秒值作为门槛。

---

## 1. 依赖总图与阶段状态

```text
11.1 记忆可靠性与用户控制
  ↓
11.2 统一认知提交
  ↓
11.3 Episode / 多视角共同历史
  ↓
11.4 深度检索 / 未来意图 / 可重建索引
  ↓
11.5 共同项目 / 关系约定 / 跨日生活
  ↓
11.6 Vault 锁定 / 加密存储 / 恢复
  ↓
11.7 实际音频 / 同一角色语音对话
  ↓
11.8 形象 / 窗口迁移 / 安静共处
  ↓
11.9 有证据的成长 / 长期保留
  ↓
11.10 发布验收
```

| 切片 | 当前状态 | 本计划动作 |
|---|---|---|
| 11.1 | 本地切片已验证 | 补全全域来源传播、原生 UI 验收和保留规模证据 |
| 11.2 | 本地切片已验证 | 扩展首个纵向提交为全域 owner/依赖/CAS 验收 |
| 11.3 | 本地切片已验证 | 补真实跨日重启、修正历史和来源删除传播 |
| 11.4 | Provider 质量门槛已达标（带限制验收） | 已完成；进入 11.5，保留离线/长期/发布限制 |
| 11.5 | 进行中：首个 typed/backend vertical 已验证 | 完成 ProjectPanel、全域 forget/initiative 传播和真实多日验收 |
| 11.6 | 待实施 | 在真实语音和发布前完成敏感数据门禁 |
| 11.7 | 待实施 | 完成 ASR→Core→TTS→播放→打断闭环 |
| 11.8 | 待实施 | 完成真实形象、primary body lease 和安静共处 |
| 11.9 | 待实施 | 完成可回退成长、技能试用、反思和容量保留 |
| 11.10 | 开放、最后收口 | 干净 Windows、升级、签名、恢复和长期试用 |

---

## 2. 11.1 C1：记忆可靠性与用户控制

**权威规格：**

- `docs/spec/memory-architecture-v1.md`
- `docs/compose/spec/c1-memory-continuity.md`

### 目标

确保用户表达的事实可以被保守记录、解释、纠正和遗忘；来源关闭后，所有已接入的检索、上下文、Episode、情绪、关系和工具附件都不能继续复活旧内容。

### 当前剩余工作

- 全域 owner 的来源传播和派生失效仍未形成统一清单；
- 整条消息来源粒度可能导致多个事实一起失效；
- 原生 Tauri UI 的来源查看、确认和遗忘流程尚未替代浏览器桥完整验收；
- 大规模 retention/cleanup 仍需至少 50,000 行数据验证；
- 精细 evidence fragment 和逐项派生重算仍待后续切片。

### 实现任务

**Files:**

- Modify: `core/src/sora/cognition/store.py`
- Modify: `core/src/sora/cognition/sources.py`
- Modify: `core/src/sora/cognition/lifecycle.py`
- Modify: `core/src/sora/cognition/indexing.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `shell/src/App.vue`
- Modify: `shell/src/composables/useCompanion.ts`
- Modify: `tests/test_memory_continuity.py`
- Modify: `tests/test_memory_runtime.py`
- Create/extend: `tests/test_forget_propagation.py`

1. 建立静态 `SourcePropagationRegistry`，列出每类来源可影响的 owner、派生表、上下文 source 和索引 outbox。
2. `forget` 在一个 revision boundary 内关闭来源和已注册派生对象；未知 owner 不得静默继续保留。
3. 旧上下文、待批准工具、working memory、retrieval trace context merge 和音频草稿都必须检查 revision/generation。
4. UI 展示删除范围、保留的原始聊天证据和重新学习边界；不把 SQLite 内部 ID直接显示成用户解释。
5. 加入 50,000+ 行 retention/cleanup fixture，验证索引、批量删除、WAL checkpoint 和失败重试。

### 评测与验收

- 两项偏好同时存在，纠正其中一项不误删另一项；
- 共享来源的事实按当前明确规则一起失效，并在确认前告知；
- forget 后检索、prompt、working memory、Episode/反思/工具附件不再返回旧值；
- 新证据可以重新学习；
- 时钟回拨、并发 forget、取消和重启不绕过 revision；
- 原生 Shell 流程完成来源查看、确认、forget、刷新、重新学习；
- 50,000+ 行清理无失败、无全表扫描回归；
- `EXPLAIN QUERY PLAN` 命中既有索引或明确记录允许的扫描。

### 交付文档

- 更新 `docs/compose/spec/c1-memory-continuity.md` 的 Verification/Limitations；
- 增加来源传播表和未接入 owner 列表；
- 未完成全域传播时，不能写“全域删除完成”。

---

## 3. 11.2 C2：统一认知提交

**权威规格：**

- `docs/spec/cognitive-runtime-v1.md`
- `docs/compose/spec/c2-cognitive-commit.md`

### 目标

一次用户回合或工具结果形成统一、可解释、可回滚的认知提交；各 owner 只能产生 proposal，由统一 committer 校验来源、revision、权限和 cancellation generation 后原子提交。

### 当前剩余工作

- 当前主要是用户回合首个纵向，尚未覆盖所有 owner 的依赖图；
- 部分旧 adapter 仍保留独立写入回退；
- commit trace 尚未形成完整用户可见解释链；
- `commit_many` 的 per-change trace 和 `validate_refs` 仍有可归并的热路径；
- snapshot、Presentation、后台主动任务和 Provider/音频阻断仍需统一 revision gate。

### 实现任务

**Files:**

- Modify: `core/src/sora/cognition/commit.py`
- Modify: `core/src/sora/cognition/sources.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/application/conversation.py`
- Modify: `core/src/sora/cognition/emotion.py`
- Modify: `core/src/sora/cognition/relationship.py`
- Modify: `core/src/sora/cognition/lifecycle.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `tests/test_cognitive_commit.py`
- Modify: `tests/test_stream_persistence.py`
- Modify: `tests/test_tool_reliability.py`
- Create/extend: `tests/test_commit_dependency_graph.py`

1. 定义 typed `OwnerChange`、`ProposalDependency`、`CommitTrace` 和 `CommitRevision`。
2. 把 evidence、assertion、episode、emotion、relationship、care、intentions、index outbox 的来源检查统一收束到 committer。
3. 为每个 owner 声明接受的 revision、来源类型、失效动作和重算动作。
4. 发生 CAS 冲突、权限收紧、forget 或 cancellation generation 变化时，旧 proposal 必须整体丢弃或按依赖重新生成。
5. 工具结果继续使用幂等 operation key；未确认、未知或重复结果不能再次执行副作用。
6. 合并 `commit_many` 的结构化 trace 写入和 `validate_refs` 的跨 owner 批量校验，但先用 attribution 证明收益。
7. `core.snapshot`、PromptContext 和 Presentation 只能读取同一 committed revision。

### 评测与验收

- 任一 owner 失败，evidence/计数/trace 全部回滚；
- 并发新输入、forget 或权限收紧使旧 proposal 不写入数据库；
- 重试不重复工具副作用；
- 每个状态变化都有 evidence、owner、revision 和 commit trace；
- offline/provider 模式共用同一状态协议；
- 未配置 Provider 时不发生外连；
- snapshot、prompt、presentation 的 revision 一致；
- 批量提交优化不改变可见事件顺序和状态语义。

### 交付文档

- 更新 `docs/compose/spec/c2-cognitive-commit.md`；
- 增加 owner responsibility matrix；
- 若完成 batch 优化，追加 SQL attribution 和 transaction 形状，不引用单机绝对毫秒。

---

## 4. 11.3 C3：Episode 与多视角评价形成共同历史

**权威规格：**

- `docs/spec/memory-architecture-v1.md`
- `docs/spec/appraisal-emotion-v1.md`
- `docs/compose/spec/c3-episode-shared-history.md`

### 目标

把共同故事、具体分歧或共同活动形成可继续/可关闭的 Episode；保存原始证据、当时理解、参与者、时间和多视角 appraisal，并允许后续修正而不覆盖历史。

### 当前剩余工作

- 当前有 Episode 和多视角评价的运行时接线，但真实跨日重启证据不足；
- 用户可见的修正历史尚未完整；
- 删除来源到 Episode、appraisal、relationship projection 的传播需要纵向验收；
- 共同活动、项目和 Episode 之间仍需统一 next step。

### 实现任务

**Files:**

- Modify: `core/src/sora/cognition/episode.py`
- Modify: `core/src/sora/cognition/emotion.py`
- Modify: `core/src/sora/application/activity.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/cognition/lifecycle.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `tests/test_episode_shared_history.py`
- Modify: `tests/test_cognitive_commit.py`
- Create: `evals/episode_shared_history_v1.json`
- Create: `core/src/sora/cognition/episode_eval.py`

1. 明确 Episode lifecycle：open、paused、continued、closed、invalidated。
2. 同一 Episode 的 companion/user/relationship 评价按 view 保存 revision，不覆盖旧评价。
3. 允许后续 evidence 对“当时理解”做 re-appraisal，但不能改写原始 evidence。
4. Episode 摘要、项目产物和用户事实分开；共同创作内容不能自动变成用户现实经历。
5. 删除来源时，Episode 摘要、appraisal 和关系投影按来源图失效或重算。
6. 重启后通过 Episode ID、原始 evidence 和 next step 恢复，而不是只恢复一段摘要文本。

### 评测与验收

- 跨日重启能恢复原始事实、当时理解、最新修正和下一步；
- 同一经历可同时有不同视角效价；
- 重读负面记忆不自动增加负面情绪；
- 后续修复能与原始经历一起召回；
- 删除来源不删除无关 Episode；
- 共同创作内容不会被写成用户现实事实；
- repeated read 不新增 appraisal 或重复强化情绪。

### 交付文档

- 更新 `docs/compose/spec/c3-episode-shared-history.md`；
- 记录真实重启/跨日脚本和 fake clock 的边界；
- 不能用单元测试代替跨日真实流程验收。

---

## 5. 11.4 C4：深度检索、未来意图与可重建索引

**权威规格：**

- `docs/compose/spec/c4-retrieval-index.md`
- `docs/plans/2026-09-26-open-retrieval-quality.md`

### 目标

在不越过硬过滤和事实边界的前提下，完成开放域语义检索、重要度排序、拒答、未来意图、可重建索引和真实 Provider profile 验收。

### 当前执行计划

直接执行独立计划：

1. 固化 v11/v3 离线和 Provider dry-run 基线；
2. 新建独立 held-out open retrieval dataset，不污染历史 v11；
3. 将 query intent、hard filter、ranking、final selection typed 化；
4. 增加 semantic route、candidate pool、policy、abstain、temporal、importance、trace completeness 指标；
5. 显式 Provider 评测和重复 profile；
6. 只按 attribution 和 query plan 做性能优化；
7. 达到门槛后才关闭 11.4。

### 当前工作区进度与下一步

以下统一评测接入已于 2026-09-26 完成：

1. `core/scripts/eval_open_embedding_retrieval.py` 真实 Provider 运行时逐条输出
   `OPEN-*` case 的 `PASS/FAIL`；预算超限输出统一可识别的
   `PROVIDER_BUDGET` skip case。
2. `core/src/sora/evaluation.py` 已注册
   `c1-open-memory-retrieval-provider`，保留
   `SORA_EMBEDDING_API_KEY`、`SORA_EMBEDDING_BASE_URL` 和
   `SORA_EMBEDDING_MODEL` 的显式配置边界。
3. `open-retrieval-lines` 与 `open-embedding-metrics-json` parser 已将 case、
   cohort、请求预算、模型 profile 和 trace completeness 纳入统一报告。
4. `c1-open-memory-retrieval-quality` 已以 `diagnostic_only` profile 纳入统一
   `eval_all.py`；当前 11/36 通过、25 个质量失败会显示 `DIAGNOSTIC`，不会掩盖
   缺口，也不会把评测基础设施误判为失败。
5. `tests/test_evaluation_catalog.py`、`tests/test_evaluation.py` 和
   `tests/test_open_retrieval_provider.py` 已覆盖 catalog、budget、parser 和
   no-network 回归；默认 `eval_all.py` 只显示 Provider `SKIP`，只有
   `--include-provider` 才允许触网。
6. 未触网 dry-run 已验证：

   ```powershell
   cd C:\Users\饶策\Desktop\me\ai计划_new\core
   uv run python scripts/eval_open_embedding_retrieval.py `
     --dry-run --max-requests 2
   ```

   结果为 50 inputs、32+18 两批、request upper bound=2，未触网。

7. AI runtime attribution 后已完成一处低风险热路径收束：
   `commit_many` 使用 `UPDATE ... RETURNING revision` 合并 writer fence 与
   revision read；验证为 69.3 → 67.3 SQL/turn，未改变提交语义。
8. 11.4 已运行首个真实 embedding profile，并补上
   `memory_instruction` safety registry；拒答安全通过，但 semantic/temporal/
   importance 门槛未通过，继续保持 `partial-not-accepted`。

下一步是用户明确允许后运行真实 Provider profile，先用不超过预算上限的单次样本，
再重复至少两个 profile 样本；在此之前继续只跑离线评测和 dry-run。

这一步完成前，11.4 仍保持 `partial-not-accepted`，不能把离线词法基线、
Provider dry-run 或一次真实 Provider 样本写成开放域质量验收。

### 预注册验收门槛

- 旧 C1 hard gates 无回归；
- held-out answerable final Recall@5 ≥ 0.90；
- unknown/abstain false-answer rate ≤ 0.05；
- current/earliest/late-evidence consistency = 1.0；
- importance business precedence ≥ 0.90，eligible pair coverage = 1.0；
- 每个失败能定位到 route/policy/signal/final-selection；
- Provider 请求不超过 dry-run 上界；
- 不把封闭 prototype 或一次 Provider 样本写成开放域能力。

### 不满足时的处理

保持 `docs/compose/spec/c4-retrieval-index.md` 为 `partial-not-accepted`，记录失败 case 和下一条假设，不进入 11.5。

### 11.4 当前结论（2026-09-26）

本节的历史“不满足时处理”仍适用于当时失败 profile；当前最新证据已经满足
预注册门槛。`ObjectScopeRegistry`、typed `QueryIntent.object_scope` 和对象域
hard filter 已接入生产检索路径，连续两次显式 Provider profile 均为：

- 36/36 held-out cases PASS；
- final Recall@5 = 1.0；
- false-answer rate = 0；
- temporal consistency = 1.0；
- importance pair coverage / business accuracy = 1.0 / 1.0；
- trace completeness = 1.0；
- 42 inputs、`[32, 10]` 两批、2 请求。

11.4 标记为 `accepted-with-limitations`，下一步进入 11.5。离线诊断仍保留失败
样本用于证明无 Provider 时的安全降级；干净 Windows、真实 Shell/UI、长期稳定性、
签名和发布验收不由本片替代。

---

## 6. 11.5：共同项目、关系约定与跨日生活

**权威规格：**

- `docs/spec/goals-life-v1.md`
- `docs/spec/decision-initiative-v1.md`
- `docs/spec/temporal-ritual-v1.md`
- `docs/compose/spec/c0-shared-activity-agreements.md`

### 目标

让用户和 Sora 共同完成一段可恢复的项目/故事：双方贡献、产物版本、取舍、未决问题和 next step 都可追溯；关系约定影响后续倾听、建议、主动候选和沉默，但不变成 UI 私有状态。

### 当前进度（2026-09-27）

已完成首个 Core/SQLite/IPC 纵向，详见
`docs/compose/spec/shared-project-lifecycle-20260926.md`：

- Migration `0026_shared_project_lifecycle`；
- 不可变 typed domain 与 `ProjectArtifactRegistry`；
- actor/source evidence/state revision/status/waiting；
- decisions、next steps、问题状态和 agreement supersede 元数据；
- bounded `project.get/list` 与 query-plan gate；
- `project.question.*`、`project.decision.add`、`project.next_step.set`；
- 原生 `ProjectPanel` 已通过 WS/IPC 接入创建、暂停/恢复和 next step；
- `sora-shared-project-lifecycle-v1` **6/6 PASS**。

本状态不是 11.5 完成：forget 派生传播、initiative
抢占/cooldown/quiet-hours 和真实跨日 UI 尚未完成。

### 实现任务

**Files:**

- Modify: `core/src/sora/application/activity.py`
- Modify: `core/src/sora/application/life.py`
- Modify: `core/src/sora/cognition/episode.py`
- Modify: `core/src/sora/presence/temporal.py`
- Modify: `core/src/sora/cognition/relationship.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `packages/protocol/src/envelope.ts`
- Create: `shell/src/components/ProjectPanel.vue`
- Modify: `shell/src/App.vue`
- Modify: `shell/src/composables/useCompanion.ts`
- Create: `evals/shared_project_lifecycle_v1.json`
- Create: `core/src/sora/application/shared_project_eval.py`
- Create: `core/src/sora/application/shared_project.py`
- Create: `core/scripts/eval_shared_project_lifecycle.py`
- Create/extend: `tests/test_shared_project_lifecycle.py`
- Create/extend: `tests/test_shared_project_lifecycle_eval.py`

1. 统一 `SharedProject`、`ProjectVersion`、`Contribution`、`Decision`、`OpenQuestion`、`NextStep` typed domain objects。
2. 项目写入必须携带 source evidence、actor、revision、status 和 created/updated time。
3. 助手贡献只有在实际执行/产生产物后才能标记完成；计划、建议和假设必须保持独立状态。
4. 项目暂停/重启恢复具体产物、当前版本、未决问题和下一步，而不是只恢复标题。
5. 关系 agreement 通过 revision/supersede 影响 prompt、initiative 和 silence policy。
6. 用户回合到来时抢占后台主动候选；busy、cooldown、quiet hours、budget 和未确认工具必须有效。
7. 离线模型不可编造外部经历、工具结果或已经完成的项目动作。
8. 项目视图只调用 IPC，不直接维护 project/relationship state。

### 评测与验收

数据集覆盖：

- 创建项目；
- 用户与助手各自产生贡献；
- 产物版本迭代；
- 分歧/取舍；
- 暂停后重启；
- 未执行动作不报完成；
- 关系约定 supersede；
- 用户回合抢占 initiative；
- 错过仪式不惩罚关系；
- 离线不虚构经历。

验收要求：

- 恢复原产物和 next step；
- `project.*` IPC 与 Core 状态一致；
- 共同经历和用户事实边界清晰；
- forget/deletion 能传播到项目摘要、Episode、关系投影和主动候选；
- 多日脚本与真实 UI 流程结果一致。

### 性能与扩展

- `project.get/list` 使用固定 bounded query 和 query-plan gate；
- 版本读取不加载全部历史正文；
- 新 project artifact 通过 typed contribution kind 注册，不增加 UI 特判；
- 主动候选只读 committed snapshot，不创建第二份关系状态。

### 交付文档

- `docs/compose/spec/shared-project-lifecycle-20260926.md`
- 更新路线图 11.5 的入口、验收和限制。

---

## 7. 11.6：Vault 锁定、加密存储与恢复

**权威规格：**

- `docs/spec/privacy-vault-v1.md`
- `docs/spec/instance-continuity-migration-v1.md`
- `core/src/sora/continuity/vault.py`

### 目标

锁定时统一阻断 UI、WS、后台任务、Provider、音频和缓存访问；convenience 使用 DPAPI current-user，privacy 必须密码 KEK；错误密钥不能生成空库覆盖旧库；加密库可在另一个 Windows 用户/设备按设计恢复。

### 先行安全决策

在修改数据库之前先写 ADR，比较：

- SQLite page-level authenticated encryption；
- 加密 SQLite/WAL/FTS staging；
- 明文事实库 + 加密对象的不足；
- 备份/恢复、迁移、崩溃恢复和密钥轮换成本。

不得把“排除 `vault.json`”或“复制普通 SQLite”称为完成加密。

### 实现任务

**Files:**

- Modify: `core/src/sora/continuity/vault.py`
- Create: `core/src/sora/continuity/vault_runtime.py`
- Modify: `core/src/sora/continuity/migration.py`
- Modify: `core/src/sora/store/db.py`
- Modify: `core/src/sora/store/objects.py`
- Modify: `core/src/sora/store/backup.py`
- Modify: `core/src/sora/config.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `shell/src-tauri/src/core_process.rs`
- Modify: `shell/src-tauri/src/lib.rs`
- Modify: `shell/src/components/SettingsPanel.vue`
- Modify: `packages/protocol/src/envelope.ts`
- Create/extend: `tests/test_vault_runtime.py`
- Create/extend: `tests/test_vault_lock_boundary.py`
- Create/extend: `tests/test_encrypted_backup_restore.py`

1. 将 `VaultState`、unlock generation、lock generation 和 active access gate 统一为 Core runtime 状态。
2. lock 时取消/拒绝所有未完成 conversation、TTS/ASR、Provider、index drain、initiative 和 migration task。
3. WS/UI 在 sealed 状态只允许 unlock/status/diagnostics 所需的最小命令。
4. unlock 后只重建已提交状态；不恢复锁定前未提交草稿、旧音频或待批准工具。
5. Provider credentials 只保存 DPAPI/keyring 引用；配置文件、日志和 crash report 不出现明文。
6. privacy mode 使用 password-derived KEK；DPAPI wrap 可以辅助恢复，但不能自动绕过密码要求。
7. backup/export/restore 处理加密数据库、WAL/FTS、对象、manifest、schema 和 key metadata。
8. 错误密钥、损坏包、旧 schema、断电和中途失败必须 fail-closed，不创建空库覆盖原库。

### 安全验收

- convenience 在同一 Windows 用户解锁，换用户失败；
- privacy 无密码不能解锁，错误密码不会破坏原库；
- 锁定后旧任务、缓存、音频和 Provider 请求全部停止或被拒绝；
- 解锁后内容、revision、lineage、对象哈希和 schema 一致；
- 另一个 Windows 用户/设备按设计完成密码恢复；
- crash/WAL/FTS/迁移中断后可恢复；
- 备份篡改、截断、错误 key、错误 manifest 都拒绝；
- 不记录密钥、密码、明文私密内容和音频样本。

### 性能与交付

- 加密读写用 SQL/IO attribution 和增长曲线衡量；
- 50,000+ 行数据库和对象仓做 lock/unlock/backup/restore scale；
- 迁移和备份不能阻塞事件循环；
- 更新 `docs/compose/spec/vault-lock-encryption-20260926.md`；
- 需要 security audit checklist，涵盖 secret handling、access control、path traversal、SQL/command injection 和错误信息泄露。

---

## 8. 11.7：实际音频与同一角色对话

**权威规格：**

- `docs/spec/voice-architecture-v1.md`
- `core/src/sora/ports/voice.py`
- `docs/compose/spec/persona-voice-polish-20260926.md`

### 目标

完成按键录音 → ASR → 同一 Core 对话 → 语义分句 → TTS → Shell 唯一播放 owner 的闭环；文字、记忆、关系、工具和语音必须共用同一角色状态。

### 实现任务

**Files:**

- Modify: `core/src/sora/ports/voice.py`
- Create: `core/src/sora/ports/audio.py`
- Create: `core/src/sora/application/voice.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `packages/protocol/src/envelope.ts`
- Modify: `shell/src/audio/speak.ts`
- Modify: `shell/src/audio/probe.ts`
- Modify: `shell/src/composables/useCompanion.ts`
- Modify: `shell/src/components/AudioSettings.vue`
- Modify: `shell/src/App.vue`
- Create: `shell/src/audio/AudioPlaybackCoordinator.ts`
- Create/extend: `tests/test_voice_ports.py`
- Create/extend: `tests/test_voice_runtime.py`
- Create/extend: `tests/test_audio_playback_contract.py`

1. 把当前整段 `speak_or_decline` 适配器收束到统一 `SpeechSynthesizer` 请求/响应类型。
2. 增加语义分句队列：只在句子边界切分，不按固定字符数切断，不改变最终文字。
3. `AudioFrame` 携带 `utterance_id`、sequence、generation、sample rate、channels、format、final。
4. 新用户发言、停止按钮、cancel、forget、lock、disconnect 都递增 playback generation。
5. 晚到音频 frame 只允许被丢弃，不能重新播放。
6. `AudioPlaybackCoordinator` 作为唯一 Shell 播放 owner；主窗/浮窗不得各自创建播放器。
7. `SpeechStylePlanner` 只发送最小 provider-neutral style，不把 PAD、记忆或 private inner 发送给 TTS。
8. ASR 只生成 transcript，仍由 Core 负责提交 evidence、运行对话和权限检查。
9. MiMo 继续明确标注为整段/分句多请求，不把整段接口写成 streaming。
10. disabled/needs_profile/configured 三态保持真实显示；TTS 失败只降级文字。

### 评测与验收

- 主窗/浮窗听到的文本与最终回复一致；
- 历史消息不重播；
- 播放中发送新消息能停止旧音频；
- cancel/forget/lock/disconnect 清空播放；
- 晚到 frame 不复播；
- 重连不双播；
- 设备拔插后可恢复；
- ASR transcript 与文字对话走同一 Core；
- Provider 未配置时零网络、文字继续可用；
- 记录首音、取消、队列丢弃和设备错误，但不把单次墙钟写成 SLA。

### 真实验收

- 使用用户显式配置的 MiMo profile；
- 记录设备、Windows 音频输出、profile、日期和失败项；
- 不用 adapter 单测、WAV 文件或 mock response 代替真实主窗/浮窗播放；
- 未做 ASR 时不能写“完整语音对话完成”。

### 交付文档

- `docs/compose/spec/voice-runtime-20260926.md`
- 更新 `docs/spec/voice-architecture-v1.md` 的实现状态和未验收项。

---

## 9. 11.8：实际形象、窗口迁移与安静共处

**权威规格：**

- `docs/spec/embodiment-presence-v1.md`
- `docs/spec/companion-architecture-v2.md`
- `shell/src/avatar/types.ts`
- `shell/src/composables/useBodySurface.ts`

### 目标

让真实 AvatarRenderer、语义 Presentation、主窗/浮窗 primary body lease、口型和共同注意形成单一表现闭环；窗口迁移不出现第二身体、第二音频 owner 或 split-brain 状态。

### 实现任务

**Files:**

- Modify: `shell/src/avatar/types.ts`
- Modify: `shell/src/avatar/cubismRenderer.ts`
- Modify: `shell/src/components/AvatarStage.vue`
- Modify: `shell/src/composables/useBodySurface.ts`
- Modify: `shell/src/App.vue`
- Modify: `shell/src/FloatApp.vue`
- Modify: `shell/src/audio/AudioPlaybackCoordinator.ts`
- Modify: `core/src/sora/presence/presentation.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `packages/protocol/src/envelope.ts`
- Create/extend: `tests/test_body_surface_lease.py`
- Create/extend: `shell/e2e/avatar.e2e.mjs`

1. `AvatarRenderer` 只接收 semantic presentation，不读取 SQLite、模型 prompt 或 Provider response。
2. Cubism adapter 支持 load/expression/motion/lipSync/dispose，资源授权和模型哈希单独记录。
3. speaking/listening/thinking/quiet/attention 等状态由 Core Presentation 产生。
4. 语音 RMS/viseme 只作为表现数据，不写入记忆。
5. Rust 壳维护 primary view lease、lease epoch、窗口切换和实际 ack。
6. 主窗/浮窗切换时旧 view 先释放，新的 view 再获取 lease；失败时保留旧 lease。
7. 隐藏、最小化、拖动、缩放、点击穿透和关闭遵守 renderer/audio disposal。
8. 缺少真实模型资产时显示明确 stub/degraded 状态，不伪装成真实 Live2D。

### 验收

- 打包资源可加载且有许可/哈希记录；
- 主窗/浮窗任一时刻只有一个 primary body；
- 任一时刻只有一个 audio owner；
- 口型只跟随当前播放 generation；
- 窗口切换不重复播音、不重复渲染、不丢 Presentation；
- hidden/closed renderer 释放资源；
- 无资产、坏资产、设备错误都有可见降级；
- 共同注意证据存在时才形成 shared experience。

### 交付文档

- `docs/compose/spec/avatar-window-presence-20260926.md`
- 记录真实资产、授权、WebView2 和 Windows 行为；stub 通过不能替代真实资产验收。

---

## 10. 11.9：有证据的成长与长期保留

**权威规格：**

- `docs/spec/identity-evolution-versioning-v1.md`
- `docs/spec/capability-skill-growth-v1.md`
- `docs/spec/c5-reflection-retention.md`
- `docs/spec/cognitive-evaluation-v1.md`

### 目标

让 Sora 的 Reflection、观点、Skill trial、Care follow-up 和 identity evolution 都有 evidence、版本、提案、批准/拒绝、回退和删除传播，不把一次模型输出直接写成“成长”。

### 实现任务

**Files:**

- Modify: `core/src/sora/cognition/lifecycle.py`
- Modify: `core/src/sora/cognition/commit.py`
- Modify: `core/src/sora/inner/inner_life.py`
- Modify: `core/src/sora/inner/culture.py`
- Modify: `core/src/sora/capability/skills.py`
- Modify: `core/src/sora/application/life.py`
- Modify: `core/src/sora/continuity/vault.py`
- Modify: `core/src/sora/runtime/runs.py`
- Modify: `core/src/sora/ipc/server.py`
- Modify: `shell/src/components/SettingsPanel.vue`
- Create: `core/src/sora/inner/growth.py`
- Create: `core/src/sora/inner/growth_eval.py`
- Create: `evals/growth_retention_v1.json`
- Create/extend: `tests/test_growth_evidence.py`
- Create/extend: `tests/test_identity_evolution.py`
- Create/extend: `tests/test_retention_maintenance.py`

1. `Reflection` 必须引用 evidence/assertion/episode 等已存在来源，来源删除后失效。
2. `Skill trial` 区分 proposed、attempted、verified、failed、retired；失败后不能继续声称会做。
3. `IdentityEvolutionProposal` 只保存提案和证据，经过统一提交/用户确认后才生效。
4. Persona/identity pack 版本化，支持 diff、migration、rollback；不能每次经历自动改人格。
5. Care follow-up 记录用户反馈、有效期和修订来源；不因缺席或错过仪式自动惩罚关系。
6. 区分 private inner、creative、public knowledge；private inner 默认不外发。
7. retention policy 在容量压力下优先保留承诺、来源、当前关系边界和必要追溯。
8. 归档/压缩/清理产生 lineage 和可恢复包，不能破坏 evidence 链。
9. 删除传播到 reflection、skill state、identity proposal、initiative 和 prompt attachments。

### 评测与验收

- 每个成长变化可查证据、版本和批准状态；
- identity diff 可比较、回退；
- skill 失效后不再声称具备能力；
- private inner 不进入默认 Provider prompt；
- 用户反馈能修订关怀；
- source deletion 能传播到派生策略；
- 50,000+ 行 retention/compaction 后承诺和必要来源仍可恢复；
- 归档/恢复不改变事实 revision 或 lineage；
- 多日场景证明成长来自真实项目/工具结果，不是模型自述。

### 交付文档

- `docs/compose/spec/growth-retention-20260926.md`
- 更新 identity/retention/evaluation 规格的版本和回退矩阵。

---

## 11. 11.10：发布验收与长期试用

**权威规格：**

- `docs/compose/spec/m5-clean-machine-simulation.md`
- `docs/compose/spec/m5-signing-update-channel.md`
- `docs/compose/spec/m5-soak-runner.md`
- `installer/sora.nsi`

### 目标

用锁定版本安装包完成从干净 Windows 安装、配置、日常对话、语音、备份、恢复、升级、签名、卸载到长期试用的最终验收。

### 实现任务

**Files:**

- Modify: `core/scripts/build_core_exe.ps1`
- Modify: `scripts/` build/soak/verification scripts as needed
- Modify: `installer/assemble_probe.ps1`
- Modify: `installer/sora.nsi`
- Modify: `installer/sign_probe.ps1`
- Modify: `shell/src-tauri/`
- Create/extend: `tests/test_release_manifest.py`
- Create: `docs/compose/spec/release-acceptance-20260926.md`

1. 固定 Core/Tauri/Protocol/Schema/Persona/Provider adapter 版本清单。
2. PyInstaller 使用 onedir；用户数据只写 `%LOCALAPPDATA%\Sora\{data,...}`，不写安装目录。
3. NSIS 安装、卸载、数据保留、升级和失败回滚路径固定化。
4. WebView2 缺失、中文/空格路径、无 Python PATH、无网络、无 Provider、错误凭据都要有明确降级。
5. 备份/恢复/迁移与 Vault 加密状态一致；错误密钥/损坏包不能覆盖原库。
6. Authenticode 签名验证、篡改拒绝、更新包 hash 和 manifest 校验。
7. 升级前后 schema、协议、Provider 配置、persona/profile 和旧对话兼容。
8. 做长期 soak：消息、取消、重连、备份、主动候选、语音/静音、窗口切换和锁定。
9. 记录真实安装机、Windows 版本、WebView2、设备、签名证书和失败日志。

### 验收命令

在开发机先执行：

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new
powershell -File core\scripts\build_core_exe.ps1
powershell -File installer\assemble_probe.ps1
powershell -File installer\sign_probe.ps1
powershell -File scripts\verify_m0.ps1
```

然后在隔离/干净 Windows 执行：

1. 安装；
2. 首次启动；
3. 不配置 Provider 的文字对话；
4. 配置 Provider；
5. 备份/恢复；
6. 升级；
7. 锁定/解锁；
8. 语音/窗口；
9. 卸载并验证数据保留策略。

### 发布门槛

- Core、Shell、协议、迁移、Vault、备份、语音和真实窗口验收均有对应证据；
- 干净 Windows/WebView2 路径完成；
- 生产签名和真实更新渠道完成；
- soak 无未解释的状态泄漏、重复事件、重复播放或数据破坏；
- 未完成项显式列出，不能以开发机通过替代发布验收。

---

## 12. 每个切片的统一交付模板

每个 11.x 切片都必须新增或更新对应 `docs/compose/spec/*.md`，至少包含：

```text
[S1] Problem
[S2] Design
[S3] Scope / Out of Scope
[S4] Files and protocol changes
[S5] Evaluation dataset and gates
[S6] Performance evidence
[S7] Verification commands and results
[S8] Limitations / not accepted
```

Verification 必须区分：

- deterministic unit/contract；
- real Core + SQLite；
- Shell build/e2e；
- configured Provider；
- real audio/device；
- clean Windows；
- signed release；
- long-term/soak。

任何一层的通过不能替代另一层的验收。

## 13. 执行节奏

### 第一阶段：当前工作区收口

1. 完成 Persona 对话质量计划中的 `run.preparation`；
2. 完成 Persona registry、对话评测和 MiMo 真机状态复核；
3. ~~完成 11.4 的 `EvaluationRegistry` 接入、parser 和 Provider budget 回归~~
   （2026-09-26 已完成）；
4. ~~完成 11.4 held-out Provider 质量门槛和重复 profile~~（2026-09-26 已完成）；
5. 进入 11.5 共同项目，保留 11.4 的长期/发布限制作为后续验收项；
6. 不继续做没有 attribution 证据的微型 SQL 优化。

### 第二阶段：关闭 11.4 后的产品纵向

1. 11.5 共同项目；
2. 11.6 Vault 安全门；
3. 11.7 语音闭环；
4. 11.8 形象与安静共处。

### 第三阶段：长期连续性与发布

1. 11.9 成长/保留；
2. 11.10 发布验收；
3. 再决定是否引入 Milvus、本地模型、Omni、MCP 或其他可选扩展。

## 14. 总完成定义

- [ ] 11.1—11.3 的残余来源传播、跨日和统一提交证据完成；
- [x] 11.4 达到开放域质量门槛并完成带限制验收；
- [ ] 11.5 项目、关系约定和跨日生活可恢复；
- [ ] 11.6 锁定、加密、恢复和错误密钥边界通过；
- [ ] 11.7 文字/ASR/TTS/播放/打断链路通过真实设备验收；
- [ ] 11.8 Avatar、窗口 lease、音频 owner 和共同注意通过；
- [ ] 11.9 成长、技能、反思、身份和保留都有 evidence/版本/回退；
- [ ] 11.10 干净 Windows、签名、更新、恢复和 soak 完成；
- [ ] 每片测试、lint、评测、性能和文档证据齐全；
- [ ] 没有把设计完成、mock 通过或 Provider skip 写成产品验收。
