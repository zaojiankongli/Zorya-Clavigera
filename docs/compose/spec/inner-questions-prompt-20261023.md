---
feature: inner-questions-prompt
status: 已实现并复测（P-121，人格那一列）
updated: 2026-10-23
---

# P-121：她记着的问题，能在聊天里说出来

## 1. 缺的是什么

P-51 已经让她把**没弄明白的问题**写在自己的阅读笔记里 ✓（「我还想知道：…」，
`activity.open_questions` 从她自己的产物里读回 ✓），并且**生活卡**会显示它 ✓。
可**聊天提示词里没有这一行** ✗——于是当人在聊天里问「你上次想知道什么」时，
**她答不出来** ✗：她写下的那句话**不在她会话的那个地方** ✓。

## 2. 这一片做了什么

- **一个可丢的提示词贡献者** ✓（`contributors.inner_questions` ✓）：读**她自己的**
  open questions ✓（最多两条 ✓），渲染成
  「你还想知道的事（还没弄明白，可以找机会问他；**不要编答案**）：「…」；「…」」 ✓。
  **没有问题时完全安静** ✓（**不是空标题** ✓）。
- **注册成 prompt item** ✓（`inner.questions` ✓，order **92**、priority **39** ✓）：
  **droppable** ✓、**在用户事实（70）之下** ✓、volatile ✓——
  它是一条**她自己的**主观线索 ✓，紧窗口先丢它 ✓，不挤用户事实 ✓。
- **接进 controller** ✓（`runs.py` 的 handler 表 ✓）：用的是**同一个 activity store** ✓，
  所以卡上看到的和她嘴里说的**是同一批行** ✓。
- **没做**：`memory.recall_pending` 那个**主动开口**的来源 ✗——那需要一条诚实的话术：
  语料里 `memory.recall` 有一句是「你上次说想去那家店」✓，可我们**没有**"用户没说完的事"
  这个来源 ✓，拿它来说她自己的问题会**冒充** ✓。这一片只保证**她答得出来** ✓。

## 3. 门禁

- `tests/test_inner_questions_prompt.py` **5 项** ✓：**没有活动源 → 安静** ✓、
  **没有问题 → 安静** ✓、**问题原文进提示词且带「不要编答案」** ✓、
  **最多两条** ✓、**规格 droppable 且在用户事实之下、位置正确** ✓。
- `tests/test_prompt_registry.py` 的**顺序声明**跟着改 ✓（`life.today` →
  `inner.questions` → `skills.index` ✓）。
- **相关测试** ✓：`-k "prompt or context or app or chat"` **234 passed** ✓
  （**registry 的"每个 spec 都必须有 handler"检查通过** ✓——否则 controller 构造就红 ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3577 passed, 9 skipped, 2 warnings in 974.97s (0:16:14)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3586** ✓（含 9 skipped ✓）；
  **+5 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3572 passed** ✓（P-120 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只进提示词，没有新的主动来源** ✓：她**答得出来** ✓，但**不会自己拿这个问题开口** ✗
  （那是 `memory.recall_pending` 的来源 ✓，仍未做 ✗）。
- **问题来自她自己的阅读产物** ✓：不是"用户没说完的事" ✓——语料里那句用户向的
  `memory.recall` 变体**仍然不会被说** ✓（没有来源就**不编** ✓）。
- **最多两条** ✓（声明的上限 ✓）：问题多了只带最近的 ✓。
- **"不要编答案"是提示，不是保证** ✗：模型仍可能瞎猜 ✓——**没有自动检查** ✗，归人看 ✓。
- **紧窗口下它会被丢弃** ✓（设计 ✓）；**两条问题约几十 token** ✓，比用户事实先丢 ✓。
- **没做真机目视** ✗；**没有盲评** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**好奇心 / 没弄明白的事** ✓）
- 承接：docs/compose/spec/her-day-20261015.md（her-day ✓）、
  P-51（`open_questions` 的来源：她自己的阅读笔记 ✓）
- 存根：core/src/sora/runtime/contributors.py（**贡献者** ✓）、
  core/src/sora/runtime/prompt.py（**spec** ✓）、core/src/sora/runtime/runs.py（**handler** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-121
