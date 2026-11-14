---
feature: persona-dialogue-quality-20260926
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# Persona 对话质量闭环与可扩展 Prompt 运行时（执行报告）

按 [docs/plans/2026-09-26-persona-dialogue-quality.md](../../plans/2026-09-26-persona-dialogue-quality.md)
逐任务执行。目标：把"人味化 Prompt"变成可回归、可比较、可扩展的质量闭环；
先补齐 `run.preparation` 计时 WIP。

## Task 1 — run.preparation 计时接线 ✅

- 先写 4 个失败测试（准备阶段未被观察/取消留尾/准备失败无 trace/模型错误单 trace），
  确认在旧实现下如预期失败，再做最小实现。
- `RuntimeTimingRecorder` 新增 `attach_run_id()`（run 行写入数据库后绑定，首个生效）；
  `_send` 在准备前创建 recorder，`run.preparation` 包住用户消息/run/占位/回合事件/
  evidence/认知提交/共同经历提交；同一 recorder 传入 `_run_stream`，**一个回合只发布
  一份 trace**；准备失败发布 error trace 后沿原错误路径抛出；取消/异常不留未结束
  occurrence。发布逻辑抽为 `_publish_timing_trace`（sink 异常依旧隔离）。
- 验证：`test_runtime_timing.py` + `test_prompt_assembly_report.py` 11 passed；
  `first_token.py`/`turn_cost.py` 产物（`dist/*-preparation.json`）均含
  `run.preparation` stage breakdown。`conversation-context-v1.md` §5.1 已更新。

## Task 2 — Persona 静态 registry ✅

- 新增 `persona/registry.py`：`PersonaBlockSpec` / `PersonaProfile` /
  `PersonaProfileRegistry`（不可变、注册返回新 registry、未知 profile 返回 None
  fail-closed、拒绝空 ID/重复 ID/重复 order/可调用 payload；无目录扫描、无动态导入）。
- `conversation-v1`（version 1）：identity/style/current_state/agreements 四个有序
  block，文本从 PersonaSlots 迁入（行为不变，硬约束原样：未配置明说、离线不冒充、
  不宣布 Shared Episode）。`conversation-v0` 为 A/B 对照基线（无 style block）。
- `PersonaSlots` 只携带运行时槽位（称呼/离线/记忆工作槽/current_state 覆盖），
  `to_prompt()` 按 registry 稳定 order 渲染；`persona_summary()` 增加
  `profile_id`/`profile_version`。壳层不做任何回复文本后处理。
- 验证：`test_persona_registry.py`（9）+ m1/persona/context/trace 定向 35 passed；
  `docs/persona/README.md` 与 `system-prompt.md` 已声明"引擎契约以 registry 为准"。

## Task 3 — 对话质量数据集 + 离线结构评测 ✅

- `evals/persona_dialogue_v1.json`：8 case 覆盖简短寒暄/多点/情绪低落/事实纠正/
  不确定/复杂解释/能力边界七类意图；typed parser（`evaluation_data.py`）拒绝重复
  ID、未知 intent/shape/check、空文本，coverage topic 必须出现在 user_text。
- `persona/dialogue_eval.py` content-free checker：AI 套话黑名单、段落形状边界
  （short ≤2 块；paragraphs 形状离线标 `needs_review`）、多点 fixture 覆盖、
  情绪承接**只验静态契约存在**（style block 含"先接住情绪"与"2~3 个自然段"）、
  离线诚实边界（披露"离线/未配置"）。结果只含 case_id/check_id/verdict/脱敏
  状态标签，不含任何回复或 prompt 正文。
- 脚本 `eval_persona_dialogue.py`（离线模式走真实 RunController + offline stand-in）；
  统一评测注册 `m1-persona-dialogue-contract`（component M1，v1，8 case）+ 两个
  parser；`QualityDiagnosticRegistry` 注册 5 项诊断（shape/boilerplate↓/truth/
  coverage/manual_review⏹）。gate 只放确定性边界与结构；自然度列 advisory。
- 实测：离线 **8/8 PASS**（PERS-03/08 各含 1 项 manual-review），boilerplate 0、
  coverage 1.0、shape 1.0、truth 1.0、manual_review_required=2。

## Task 4 — Provider A/B（opt-in，预算先行）✅（代码就绪，实跑待用户配置 Chat 网关）

- `m1-persona-dialogue-provider`（external_provider，`required_any_env`
  SORA_OPENAI_API_KEY/OPENAI_API_KEY——统一 runner 会把本地配置文件的值并入子进程
  env，因此设置页配好网关即视为已配置）。
- **预算先于网络**：`--max-requests N` 在任何请求前做算术检查（case × 2 profiles），
  超限输出 `PROVIDER_BUDGET_FAIL` + `SKIP PROVIDER_BUDGET`、exit 2，零网络；
  未配置输出 `PERSONA_DIALOGUE_PROVIDER_SKIPPED`、exit 0，零网络。
  两路都有 subprocess 测试固定（`test_persona_provider_budget.py`）。
- `compose_persona_review.py`：读取 provider 产物 → 随机化变体顺序（带 seed）→
  输出本地盲评 markdown（评分表：自然度/情绪承接/回答完整性/边界诚实/分段合适度；
  揭盲表留白）。评分结果永远不伪装成自动 gate。
  （Mimosa 提示弱随机：评审洗牌需要可复现的种子随机，非加密用途，维持 `random`。）
- **实跑 A/B 待用户在设置页配置 Chat 网关后执行**（命令见计划 Task 4 Step 2）。

## Task 5 — 语音验收与体验保护 ✅（自动化部分）

- 自动化契约矩阵已有测试覆盖（三态 Provider 状态、`voice.speak` 音频契约、
  disabled 不假装出声、DPAPI 加密后写入磁盘、MiMo 适配器 Mock 分层）——已在
  [persona-voice-acceptance-20260926](persona-voice-acceptance-20260926.md) 列成矩阵。
- 诚实缺口：壳层播放行为（历史不重播/新回合停播/错误占位不朗读/单 owner）在
  `useCompanion.ts`/`speak.ts` 实现，但 shell 无 vitest 基建，**无浏览器端单测**，
  由人工验收清单覆盖；真机 MiMo 听感（主窗/浮窗 6 项）留用户填写，不以 mock 或
  WAV 产物冒充"真实播放通过"。

## Task 6 — 收口

- 全量验证（本轮执行时点）：ruff PASS；`git diff --check` 干净；`doc_claims` OK；
  统一离线评测 **13 项：10 PASS / 3 Provider-SKIP（均未 opt-in）/ 210 cases /
  0 failed**（含新增 persona contract 8/8）；`perf_all.py --quick` 8 步 PASS；
  全量 pytest 见下方 Verification。
- 性能决策门（按计划 Step 3）：`run.preparation` 已接线，stage 归因可用后——
  `commit_many`/`validate_refs` 已在本会话前序切片收束（69.3 条/轮）；prompt/context
  source 占比与 provider wait 的取舍待 `--include-provider` 真实回合数据再决策；
  若质量 gate 退化先回滚 prompt profile（registry 按版本可回退）。

## Verification

- `uv run pytest -q`：**811 passed**（本轮新增：runtime timing 4、persona registry 9、
  persona dialogue eval 12、provider budget 2、catalog/diagnostics 更新）
- `uv run ruff check src ../tests scripts`：PASS；`git diff --check`：干净
- `uv run python scripts/eval_persona_dialogue.py`：PERSONA_DIALOGUE_OK（8/8）
- `uv run python scripts/eval_all.py`：EVAL_ALL_OK（10 PASS / 3 SKIP / 210 cases）
- `uv run python scripts/perf_all.py --quick`：PERF_ALL_OK（8 步）
- `uv run python scripts/doc_claims.py`：DOC_CLAIMS_OK

## 未验收边界（诚实声明）

- 当前工作区改动未提交；未做干净机/签名/长期试用。
- 盲评表未执行（需先配置 Chat 网关跑 A/B）；自然度结论尚不存在。
- MiMo 真机听感未执行（见 persona-voice-acceptance 清单）。
- 不因本片关闭路线图 11.4，也不宣称 11.5。
