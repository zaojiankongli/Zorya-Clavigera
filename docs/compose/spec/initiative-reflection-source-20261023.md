---
feature: initiative-reflection-source
status: 已实现并复测（P-118，人格那一列）
updated: 2026-10-23
---

# P-118：她自己的念头，也能让她先开口（候选来源 3/10）

## 1. 缺的是什么

语料里 `life.reflection`（`self.opinion` ✓）的三句都是**通用**的 ✓：
「我想说个事，你别嫌我烦。」/「我今天想了很久一件事，想跟你说说。」/
「有句话我憋了一天了。」 ✓——它们**不宣称具体内容** ✓，但此前**没有任何来源** ✗
（P-115 量到 10/15 不可达 ✓，P-116/P-117 之后剩 7 个 ✓）。

## 2. 这一片做了什么

- **一个真实来源** ✓（`_reflection_candidate` ✓）：**她自己记下的 reflection 行** ✓——
  `status='active'` ✓、**非 provisional**（还没经过人判断的候选不算 ✓）、
  **最近 3 天内** 记的 ✓ → 她可以先开口 ✓；**episode = reflection id** ✓，
  **一条只提一次** ✓。
- **不把私下的原文倒进聊天** ✓：语料只说"我最近在想一件事" ✓；
  你要是问"什么事"，**下一轮提示词里本来就有** `reflection.list_active`（P-40 的贡献者 ✓），
  她**在那时**才说内容 ✓。
- **排序** ✓：纪念日 > 到期约定 > 自己的念头 ✓（最具体的最先 ✓）。
- **一处小扩展** ✓：`ReflectionStore.list_active` 的输出**补了 `created_at`** ✓
  （"最近"需要一个时间；没有它，一年前的念头会被当成"刚想到" ✗）。
- **同一套规则** ✓：阶段闸门 / 日上限 / 冷却 / 30 分钟沉默门槛 ✓ 全部复用 ✓；
  `self.opinion` 是 `llm_rewrite=True` ✓，所以有模型时**会走 P-117 的改写与回退** ✓。

## 3. 门禁

- `tests/test_initiative_reflection.py` **4 项** ✓：**最近念头 → 她先开口且消息行带理由** ✓、
  **十天前的念头不再提** ✓、**provisional 候选不算来源** ✓、**同一条只提一次** ✓。
- **相关测试** ✓：`-k "initiative or reflection or app"` **188 passed** ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3562 passed, 9 skipped, 2 warnings in 930.18s (0:15:30)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3571** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3558 passed** ✓（P-117 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只接了 3/10 个来源** ✓：还剩 **7 个没有输入** ✗（`life.activity` 的 4 条 /
  `emotion.user_low` / `presence.return` / `presence.continuous_work` /
  `memory.recall_pending` ✓）。
- **"最近 3 天"是声明的** ✓（不是量出来的 ✓）。
- **provisional 一律不碰** ✓：它们是**等人判断**的候选 ✓，拿来当"她自己的想法"会**冒充** ✓。
- **没有真模型读过这一格的改写** ✗（P-117 的真读数只有纪念日/约定两句 ✓）；
  **"这句像不像她"归人看** ✗。
- **reflection 内容不会被她主动说出来** ✓（这是设计 ✓，不是遗漏 ✓）；
  她只**示意**她想说 ✓。
- **e2e 不覆盖主动消息** ✗；**没做真机目视** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md:128（**候选来自真实来源** ✓）、
  docs/persona/character.md（**主动** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓
- 承接：docs/compose/spec/initiative-candidates-20261023.md（P-116 ✓）、
  docs/compose/spec/initiative-rewrite-20261023.md（P-117：**True 条目的改写** ✓）
- 存根：core/src/sora/application/initiative_speaker.py（**`_reflection_candidate`** ✓）、
  core/src/sora/cognition/reflection.py（**`created_at`** ✓）、
  core/src/sora/app.py（**接线** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-118
