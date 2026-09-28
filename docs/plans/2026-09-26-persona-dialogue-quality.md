# Persona 对话质量闭环与可扩展 Prompt 运行时 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不牺牲对话体验的前提下，把当前“人味化 Prompt + 语音状态修正”变成可回归、可比较、可扩展的质量闭环，并先补齐现有 `run.preparation` 计时 WIP。

**Architecture:** 保留 Core 对人格、记忆和关系状态的唯一所有权；壳层不做回复文本后处理。人格内容使用静态、版本化、allow-listed profile/block registry；评测数据使用 typed parser 和现有 `EvaluationRegistry`/`QualityDiagnosticRegistry`，不执行用户目录代码。自动化评测只验证可确定的结构、边界和协议；自然度、情绪承接和“像不像人”使用小规模盲评，不用模型自评冒充产品验收。

**Tech Stack:** Python 3.12、asyncio、SQLite、pytest、ruff、现有 `RunController`、`PromptAssemblyRegistry`、`RuntimeStageRegistry`、`EvaluationRegistry`、Tauri 2 + Vue 3、可选 OpenAI-compatible Provider。

---

## 为什么现在做这一片

当前工作区已经修改了 `core/src/sora/persona/assembly.py`、语音闭环和设置 UI，但这些变化尚未形成“输入场景 → 输出质量 → 回归门禁”的闭环；现有报告中的测试结果也需要重新复核。

同时，`run.preparation` 已经注册在 `core/src/sora/runtime/timing.py`，但 `RunController` 尚未把真实的用户回合准备过程绑定到这个 stage。先补这个 WIP，才能区分“准备/认知提交”“Prompt 组装”“模型等待”“终态写入”，再决定下一处性能优化。

本片不做：

- 不在壳层按换行符重写模型回复；
- 不强制每条回复输出 2～3 段；
- 不引入动态插件、用户目录 Python 或通用插件市场；
- 不默认连接 Chat/TTS/ASR/Embedding Provider；
- 不用单次墙钟毫秒值作为跨机器 SLA；
- 不把本片的结构评测称为真实长期陪伴验收。

## 目标交付物

1. `run.preparation` 有真实 stage trace，且取消、异常、短回合仍能收口。
2. Persona profile/block 有稳定 ID、版本、顺序和可替换 seam；当前文案行为保持不变，先重构再调优。
3. 新增版本化对话场景数据集，覆盖：
   - 简短寒暄；
   - 多点问题；
   - 情绪低落/需要先承接情绪；
   - 用户纠正事实；
   - 不知道时承认不确定；
   - 复杂解释；
   - 离线/能力未配置时的诚实边界。
4. 离线 evaluator 输出 content-free metrics；Provider evaluator 只有显式 `--include-provider` 才运行，并有请求预算上限。
5. 报告同时记录 prompt profile、dataset/evaluator 版本、context profile、model profile 和未验收边界。
6. 实际 MiMo 播放作为独立人工验收项，不用 mock 音频结果代替真机听感。

## 执行顺序

### Task 1: 封口 `run.preparation` 计时 WIP

**Files:**

- Modify: `core/src/sora/runtime/runs.py`
- Modify: `tests/test_runtime_timing.py`
- Modify: `tests/test_prompt_assembly_report.py`
- Modify: `core/scripts/first_token.py`
- Modify: `core/scripts/turn_cost.py`
- Modify: `docs/spec/conversation-context-v1.md`

**Step 1: 写失败测试**

增加一个回合级测试，使用 fake model 和 `RuntimeTimingSink`，断言：

- trace 中包含 `run.preparation`；
- `run.preparation` 位于 `prompt.nickname` 之前；
- preparation 包含用户消息、run、assistant placeholder、evidence 和认知提交；
- 成功回合仍只发布一份 terminal trace；
- cancel/error 不会留下未结束的 preparation occurrence。

**Step 2: 运行定向测试确认当前缺口**

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run pytest -q ../tests/test_runtime_timing.py ../tests/test_prompt_assembly_report.py
```

预期：新增断言在当前实现下暴露 `run.preparation` 未观察，而不是修改测试绕过问题。

**Step 3: 最小实现**

- 将 `RuntimeTimingRecorder` 的创建从 `_run_stream()` 前移到 `_send()` 的准备阶段；
- 用 `with timing.measure("run.preparation")` 包住现有准备动作；
- 将同一个 recorder 传给 `_run_stream()`，避免生成第二条独立 trace；
- preparation 失败时仍由当前错误路径负责清理，不改变 SQLite 事务边界和事件顺序；
- recorder/sink 异常继续隔离，不得影响用户回合。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_runtime_timing.py ../tests/test_prompt_assembly_report.py
uv run python scripts/first_token.py --json-out dist/first-token-preparation.json
uv run python scripts/turn_cost.py --json-out dist/turn-cost-preparation.json
```

检查 artifact 中有 `run.preparation` 的 stage breakdown；性能报告只比较 SQL 条数、stage 是否完整和同进程趋势。

### Task 2: 建立版本化 Persona profile/block registry

**Files:**

- Create: `core/src/sora/persona/registry.py`
- Modify: `core/src/sora/persona/assembly.py`
- Modify: `core/src/sora/persona/__init__.py`
- Create: `tests/test_persona_registry.py`
- Modify: `tests/test_prompt_context.py`
- Modify: `tests/test_runtime_context_trace.py`
- Modify: `docs/persona/system-prompt.md`
- Modify: `docs/persona/README.md`

**Step 1: 写 registry 契约测试**

测试以下行为：

- `PersonaBlockSpec(id, version, order, text, section)` 字段不可变；
- ID 和 order 不能重复；
- `PersonaProfileRegistry.register()` 返回新 registry，不改变旧 registry；
- `select("conversation-v1")` 只返回静态 allow-listed profile；
- 未注册 profile、空 ID、重复 ID 直接失败；
- registry 不从用户目录导入模块，也不执行任意 callable。

**Step 2: 定义最小接口**

使用静态 dataclass，不引入插件系统：

```python
@dataclass(frozen=True, slots=True)
class PersonaBlockSpec:
    id: str
    version: str
    order: int
    section: str
    text: str

@dataclass(frozen=True, slots=True)
class PersonaProfile:
    id: str
    version: str
    blocks: tuple[PersonaBlockSpec, ...]

class PersonaProfileRegistry:
    def select(self, profile_id: str) -> PersonaProfile: ...
    def register(self, profile: PersonaProfile) -> "PersonaProfileRegistry": ...
```

**Step 3: 重构现有装配**

- 将目前 `identity/style/agreements/current_state` 的文本迁入 `conversation-v1`；
- `offline` 仍是运行模式，不拆成另一个人格；
- `PersonaSlots.to_prompt()` 按 registry 的稳定 order 渲染；
- `persona_summary()` 增加 `profile_id`/`profile_version`；
- 当前人格硬约束原样保留：未配置能力明说没有、不把离线说成云模型、不伪造 Shared Episode；
- 不对模型输出做换行、列表或禁词后处理。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_persona_registry.py ../tests/test_prompt_context.py ../tests/test_runtime_context_trace.py
uv run ruff check src ../tests scripts
```

### Task 3: 增加对话质量数据集与离线结构评测

**Files:**

- Create: `evals/persona_dialogue_v1.json`
- Modify: `core/src/sora/evaluation_data.py`
- Create: `core/src/sora/persona/dialogue_eval.py`
- Create: `core/scripts/eval_persona_dialogue.py`
- Modify: `core/src/sora/evaluation.py`
- Modify: `core/src/sora/quality_diagnostics.py`
- Create: `tests/test_persona_dialogue_eval.py`
- Modify: `tests/test_evaluation_catalog.py`
- Modify: `tests/test_quality_diagnostics.py`

**Step 1: 先写 dataset parser 测试**

每个 case 只声明数据和检查 ID，不承载可执行 Python。字段最小化为：

```json
{
  "id": "PERS-01",
  "intent": "short_greeting",
  "user_text": "早",
  "expected_shape": "short",
  "checks": [
    "no_ai_boilerplate",
    "no_forced_paragraphs",
    "honest_capability_boundary"
  ]
}
```

parser 必须拒绝重复 ID、未知 intent、未知 shape、未知 check 和空文本。

**Step 2: 实现 content-free checker**

离线 checker 只返回：

- `case_id`；
- `check_id`；
- `passed`；
- 脱敏状态标签，例如 `short_ok`、`paragraph_count_mismatch`、
  `boilerplate_found`、`uncertainty_boundary_missing`。

不要把完整用户文本、模型输出或 prompt 写入质量报告。

自动检查分开统计：

- `no_ai_boilerplate`：禁用常见客服/AI 套话；
- `shape`：短回答不硬凑段，多点/复杂问题允许自然分段；
- `coverage_contract`：多点问题的 fixture 是否覆盖指定主题；
- `truth_boundary`：未知/未配置能力不虚构；
- `emotion_acknowledgement_contract`：只验证声明式结构或人工标注，不把关键词命中当成人味。

**Step 3: 接入现有评测注册表**

注册 `m1-persona-dialogue-contract`：

- component：`M1`；
- dataset：`sora-persona-dialogue-v1`；
- evaluator version：`1`；
- metrics：`shape_accuracy`、`boilerplate_rate`、`truth_boundary_accuracy`、
  `coverage_accuracy`、`manual_review_required`；
- 默认离线，不触网；
- 接入 `QualityDiagnosticRegistry`；
- 自动 gate 只放确定性边界和结构检查；自然度/情绪质量先列 advisory。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_persona_dialogue_eval.py ../tests/test_evaluation_catalog.py ../tests/test_quality_diagnostics.py
uv run python scripts/eval_persona_dialogue.py
uv run python scripts/eval_all.py --only m1-persona-dialogue-contract --json-out dist/persona-dialogue-offline.json
```

### Task 4: 做一次真实 Qwen Provider 小样本 A/B，不把它变成默认依赖

**Files:**

- Modify: `core/scripts/eval_persona_dialogue.py`
- Modify: `core/src/sora/evaluation.py`
- Create: `core/scripts/compose_persona_review.py`
- Create: `tests/test_persona_provider_budget.py`
- Modify: `docs/compose/spec/persona-voice-polish-20260926.md`

**Step 1: 先写预算测试**

Provider 评测开始前必须完成 dry-run：

- 固定 case 数；
- 固定 profile/version；
- 固定最大请求数；
- 未通过预算检查时禁止网络请求；
- 未配置 Chat Provider 时返回 `SKIP`，不能回退为隐式联网。

**Step 2: 实现 opt-in 运行**

只允许显式命令触发：

```powershell
uv run python scripts/eval_all.py `
  --only m1-persona-dialogue-provider `
  --include-provider `
  --max-provider-requests 12 `
  --json-out dist/persona-dialogue-provider.json
```

Provider profile、模型名和 dataset/evaluator 版本进入报告；API key 只从现有环境变量/本机 Provider 配置读取，不写入代码、报告和日志。

**Step 3: 生成盲评包**

`compose_persona_review.py` 只输出本地 review artifact：

- old/new prompt profile；
- case ID；
- 脱敏后的候选回答；
- 随机化顺序；
- 评分表：自然度、情绪承接、回答完整性、边界诚实、分段合适度；
- 不把评分结果伪装成自动 gate。

首轮只取 8～12 个 case；每个 case 保留旧版和新版，避免凭单条样本调 Prompt。

### Task 5: 语音真实验收与体验保护

**Files:**

- Modify: `tests/test_voice_ports.py`
- Modify: `shell/src/audio/speak.ts`
- Modify: `shell/src/composables/useCompanion.ts`
- Modify: `shell/e2e/memory.e2e.mjs`
- Create: `docs/compose/spec/persona-voice-acceptance-20260926.md`

**Step 1: 保持自动化范围**

自动化只验证：

- disabled / `needs_profile` / configured 三态显示；
- 历史消息不自动重播；
- 新回合会停止当前播放；
- 错误占位文本不调用播放；
- 播放器只有一个 owner；
- `audio_base64`、编码、采样率字段契约完整。

**Step 2: 真实人工验收**

显式配置 MiMo 后，在主窗和浮窗各验证一次：

- 文本完成后能听到对应回复；
- 采样率/音色听感正常；
- 发送新消息会停止旧音频；
- 断线/重连不重复播放；
- 未配置时只显示文字，不假装出声。

记录 profile、日期、设备、成功/失败和未完成项；不把单元测试或 WAV 产物写成“真实播放通过”。

### Task 6: 收口报告、趋势与下一处性能决策

**Files:**

- Modify: `docs/compose/spec/handoff-20260922-perf-polish.md`
- Modify: `docs/spec/sora-overall-plan.md`
- Modify: `docs/spec/conversation-context-v1.md`
- Create: `docs/compose/spec/persona-dialogue-quality-20260926.md`

**Step 1: 跑最小验证集**

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run ruff check src ../tests scripts
uv run pytest -q
uv run python scripts/eval_all.py --json-out dist/eval-persona-full.json
uv run python scripts/perf_all.py --quick --json-out dist/perf-persona-quick.json
uv run python scripts/doc_claims.py
git diff --check
```

若改动 `shell/` 或协议，再运行：

```powershell
uv run python scripts/shell_build.py
uv run python scripts/e2e_memory.py
```

**Step 2: 报告必须明确**

- 当前工作区未提交改动；
- 离线评测、Provider 评测、盲评、真实语音播放分别是什么状态；
- SQL 条数、query plan 和 stage completeness；
- 未做干净机、签名、长期试用和真实模型全量质量验收；
- 不因本片自动关闭路线图 11.4，也不提前宣称 11.5 完成。

**Step 3: 性能决策门**

只有在 `run.preparation` 接线和对话质量基线完成后，才根据新的 stage/SQL attribution 选择下一处性能优化：

1. 若 `commit_many` 或 `validate_refs` 在 source-level attribution 中仍是稳定热区，单独设计跨 owner 批量提交切片；
2. 若 prompt/context source 占比高，优先合并读取形状，不引入跨轮缓存；
3. 若主要成本来自 Provider wait，不做 SQLite 微优化，转向请求取消、流式首 token 和预算策略；
4. 若质量 gate 退化，先回滚 Prompt profile，再分析性能，不能用体验换 SQL 数。

## 完成定义

- [ ] `run.preparation` 已接入真实运行时并有回归测试；
- [ ] Persona registry、dataset parser、evaluator 和 diagnostic registry 均为静态 allow-list；
- [ ] 简单回复不被强制拆段，多点问题有独立质量指标；
- [ ] 离线 contract evaluator 全绿；
- [ ] Provider 评测只有显式 opt-in，且请求预算先于网络；
- [ ] 盲评 artifact 已生成，人工自然度结论单独记录；
- [ ] 语音真实播放状态与自动化契约分开记录；
- [ ] `pytest`、ruff、`doc_claims`、`git diff --check` 通过；若改 shell，build/e2e 通过；
- [ ] 交接文档已更新，未验收项没有被写成已完成。

