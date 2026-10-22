---
feature: initiative-candidates
status: 已实现并复测（P-116，人格那一列）
updated: 2026-10-23
---

# P-116：她先开口的理由，可以是一件真事

## 1. 缺的是什么

P-115 量到：语料 **15 个 trigger 只有 5 个能被两个入口产生** ✓——`app.first_launch` /
`app.launch`（开机）、`clock.late` / `idle.long` / `relationship.neglect`（心跳） ✓。
**另外 10 个没有任何候选来源** ✗，而语料里 `llm_rewrite=True` 的 8 条**全在这 10 个里** ✓
——所以**单接改写不会生效** ✓。产品规格:128 说候选来自
「**值得继续的话题、约定、共同活动、新发现和适当关怀**」 ✓——
**她只会说"到点了"，不会说"你答应过的那件事"** ✗。

## 2. 这一片做了什么（两个真实来源）

- **纪念日** ✓（`agenda.anniversary` ✓）：**人自己记下的 landmark** ✓，月日与今天相同 ✓、
  年份早于今年 ✓ → 她先开口 ✓。**episode 带年份** ✓——同一天一年只提一次 ✓
  （一小时说一遍「一年前的今天」是通知，不是人 ✓）。
- **到期的约定** ✓（`memory.pending_commitment` ✓）：**agenda 自己的投影** ✓
  （`prospective_intentions` 里 open、且有 `source_evidence_id` 的行 ✓），
  **due_at 已到、且在 3 天宽限内** ✓ → 她来问一句 ✓。**更老的交给 agenda sweep** ✓
  （**过期的承诺是被关掉，不是被唠叨** ✓）。
- **一个门槛** ✓：候选只在**沉默 ≥ 30 分钟**后考虑 ✓——刚答完你一句就抛出一个纪念日，
  像开关 ✓。
- **同一套规则** ✓：候选走**同一个阶段闸门、同一个日上限、同一个冷却** ✓
  （`_pick` 复用 ✓），**没有第二本预算** ✓；候选**优先于**钟点/冷落那几句 ✓
  （两件事都比"到点了"更有内容 ✓）。
- **接线** ✓：`app.py` 把 agenda / temporal 传给 speaker ✓；**None 是合法接线** ✓
  （测试与最小上下文里没有来源，就与从前完全一样 ✓）。
- **理由已经在了** ✓：两个 trigger 在 P-114 的 `TRIGGER_REASONS` 里 ✓，
  所以消息行**自带「她先开口：今天是一个特别的日子。」** ✓。

## 3. 门禁

- `tests/test_initiative_candidates.py` **5 项** ✓：**纪念日让她先开口** ✓
  （**消息行带着理由** ✓）、**到期的约定让她来问** ✓（**来源是真实行** ✓）、
  **过期很久的不催** ✓、**沉默不够就不说** ✓、**候选需要来源才成立** ✓。
- **相关测试** ✓：`-k "initiative or app or snapshot or presence or agenda"` **206 passed** ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3551 passed, 9 skipped, 2 warnings in 997.90s (0:16:37)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3560** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3547 passed** ✓（P-115 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只接了 10 个来源里的 2 个** ✓：没有来源就不编 ✓——`life.activity`（她正在做的事）、
  `emotion.user_low`（用户情绪）、`presence.return`（离开又回来）、
  `memory.recall_pending`（没说完的话题）、`life.reflection`（她自己的念头）
  **仍然没有输入** ✗。
- **纪念日只有"月日对得上"** ✓：**没有农历** ✗、**没有"第几年"计数** ✗
  （语料那句话是通用的 ✓）；同一天有多条 landmark 时**取最近一条** ✓。
- **约定的宽限是声明的（3 天）** ✓，不是量出来的 ✓；`due_at` 允许是日期（**没有时分** ✓），
  所以"到期"的精度是**天** ✓。
- **一条约定只问一次** ✓（episode = intention id ✓）：你忽略了她就不再问 ✓——
  **不是"会一直追"** ✓，这也是日上限的一部分 ✓。
- **会挤掉当天的钟点句** ✓：候选优先 ✓，同一天额度是共享的 ✓。
- **没有模型改写** ✗（`llm_rewrite` 仍然没有生产消费者 ✓；现在至少**有 2 条可达的
  llm_rewrite=False 来源** ✓，8 条 True 的仍不可达 ✓）。
- **"这样像不像人"归人看** ✗；**没做真机目视** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md:128-129（**候选必须来自真实来源** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓（P-115 备注：10/15 不可达 ✓）
- 承接：docs/compose/spec/initiative-speaker-20261022.md（P-93 ✓）、
  docs/compose/spec/initiative-why-20261023.md（P-114：**理由表** ✓）、
  docs/compose/spec/cleanups-20261023.md（P-115：**量到 10/15 不可达** ✓）
- 存根：core/src/sora/application/initiative_speaker.py（**两个来源 + 门槛 + 复用规则** ✓）、
  core/src/sora/app.py（**接线** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-116
