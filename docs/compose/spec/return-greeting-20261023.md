---
feature: return-greeting
status: 已实现并复测（P-120，人格那一列）
updated: 2026-10-23
---

# P-120：你回来了，她先认一句（候选来源 4/10）

## 1. 缺的是什么

语料里 `presence.return` 有两条 ✓：`return.short`（15–60 分钟，✓「回来了？我还以为你去吃饭了。」✓）
与 `return.long`（120 分钟以上 ✓「你走了好几个小时。」✓）。**它没有任何入口** ✗
（P-115 量到 10/15 不可达 ✓；P-116/118 之后剩的 7 个里就有它 ✓）——
**她不会认出"你回来了"这件事** ✗，只会按钟点/沉默说话 ✓。

## 2. 这一片做了什么（回合触发的问候）

- **一个回合触发的方法** ✓（`maybe_speak_return` ✓）：**人回来的唯一可观测时刻**
  是沉默之后的第一条消息 ✓——所以它在 `_send` 里、**回复之前** ✓ 说一句 ✓；
  历史顺序是「你：我回来了」→「她：你走了好几个小时。」→「她：答你的话」 ✓。
- **窗口是语料自己的** ✓：**15 分钟到 24 小时** ✓（<15 分钟是"接着说"，不是"回来" ✓；
  ≥24 小时那句「你走了好几个小时」是**假话** ✓——那是沉默降温/absent 的事 ✓）。
- **一天只认一次** ✓（episode = `return:<day>` ✓）：一天回来五次是正常的 ✓，
  人不每次都播报 ✓。
- **同一套规则** ✓：阶段闸门 / 日上限 / 冷却 ✓ 全部复用（`pick_initiative` 带
  `signal=("away_min", gap)` ✓）——它**占的是同一本预算** ✓。
- **接线** ✓：`RunController` 多一个**可选** speaker ✓（最小上下文不需要 ✓）；
  `app.py` 把 speaker 的构造**挪到 controller 之前** ✓（回来的人要在回合里被认 ✓）。
- **理由行已经在** ✓（`TRIGGER_REASONS["presence.return"]` ✓，P-114 ✓）。
- **best-effort** ✓：问候失败**绝不影响回合** ✓（`try/except` 包住 ✓）。

## 3. 门禁

- `tests/test_return_greeting.py` **4 项** ✓：**几小时后回来 → 回复前先认一句**
  （**带理由行** ✓、**顺序正确** ✓）、**5 分钟不算回来** ✓、**30 小时不算问候** ✓、
  **一天只认一次** ✓。
- **相关测试** ✓：`-k "conversation or chat or pacing or deferred or relationship or app"`
  **199 passed** ✓（**回合路径没有被弄坏** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3572 passed, 9 skipped, 2 warnings in 1054.06s (0:17:34)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3581** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3568 passed** ✓（P-119 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只接了 4/10 个来源** ✓：剩 **6 个没有输入** ✗（`life.activity` 4 条 /
  `emotion.user_low` / `presence.continuous_work` ✓，最后这个**需要焦点信号** ✓，
  Core 里不存在 ✓，所以**没有编** ✓）。
- **"回来"只在写到一半的回合里被认** ✓：人回来但**不说话**，她不会自己开口 ✓——
  那是 tick 的活 ✓（钟点/沉默） ✓，不是这一片 ✓。
- **≥24 小时不给问候** ✓（设计 ✓）：那一天以上回来，她会先降温（absent ✓）而不是
  说一句不够真的"你走了好几个小时" ✓。
- **一天一次是声明的** ✓；**问候占日额度** ✓（会挤掉当天别的主动消息 ✓）。
- **e2e 不覆盖** ✗（离线旅程的回合间隔只有秒级 ✓，触发不到 ✓）；
  **没做真机目视** ✗；**"这句像不像她"归人看** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md:128（**候选来自真实来源** ✓）、
  docs/persona/initiatives.json（**return.short / return.long 的窗口** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓
- 承接：docs/compose/spec/initiative-candidates-20261023.md（P-116 ✓）、
  docs/compose/spec/initiative-reflection-source-20261023.md（P-118 ✓）
- 存根：core/src/sora/application/initiative_speaker.py（**`maybe_speak_return`** ✓）、
  core/src/sora/runtime/runs.py（**回合里、回复前** ✓）、core/src/sora/app.py（**接线顺序** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-120
