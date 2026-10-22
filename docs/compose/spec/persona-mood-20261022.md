---
feature: persona-mood
status: 已实现并复测（P-97，人格那一列）
updated: 2026-10-22
---

# P-97：她的情绪要进到话里

## 1. 缺的是什么

标尺的「**你现在的状态**」 ✓ 要的是**情绪 / 精力 / 正在做** ✓（**每轮** ✓）：
`docs/persona/system-prompt.md` 写着「情绪：{{emotion_label}}（愉悦 p / 兴奋 a / 掌控 d）」 ✓。
引擎里**精力** ✓ 有贡献者、**她自己的生活** ✓ 有表、**正在做** ✓ 有当天记录 ✓——
**只有情绪没有** ✗。

**数据其实早就在** ✓：`mood_state` 存着 valence / arousal ✓，
而且**已经被两处读过** ✓——**TTS 的语气** ✓（`ipc/handlers/voice.py` ✓）与
**IPC 的读面** ✓（`emotion.get` ✓ / `self_model` ✓ / 系统快照 ✓）。
它**只是没进「她说的话」** ✗。

**所以那句框是假的** ✓：`committer.snapshot` 的提示词写着
「**下方记忆、关系、情绪与关怀附件均来自同一已提交状态**」 ✓——
**审计 G-01 量到：它点名的那份「情绪」在提示词里并不存在** ✓，
而**状态段是一句常量** ✗（永远是「可使用本轮提供的记忆与状态；没有可靠依据时承认不确定」✓）。

**还有两层诚实问题** ✓，这一片一起答了 ✓：

- **中性的一天不该说「正常」** ✓：每轮加一行「情绪正常」 ✓ 是纯预算开销 ✓（**安静纪律** ✓，
  和 needs / energy 两个贡献者同一条规矩 ✓）；
- **旧情绪不是「现在」** ✓：`mood_state` **没有任何衰减路径** ✓，
  三周前的一行会一直冒充「此刻」 ✗——**过期的行必须回到安静** ✓。

## 2. 这一片做了什么

**词表** ✓（`core/src/sora/presence/mood_vocab.py` ✓，**和 needs / energy 同一处分法** ✓）：

- **两个带** ✓：valence（**≥0.35 高 / ≤-0.35 低 / 其余中** ✓）、
  arousal（**≥0.65 高 / ≤0.30 低 / 其余中** ✓）；
- **七条非中性的线** ✓（`(mid, mid)` 与 `(mid, low)` **故意没有** ✓——**那就是普通的一天** ✓）；
- **一个框** ✓：写清**「她自己的倾向，不是用户的事实」** ✓、**「不要把数值念出来」** ✓、
  **「也不要每句都提」** ✓；
- **一个新鲜窗口** ✓（`MOOD_FRESH_MINUTES = 12*60` ✓）：**过期的、坏的、读不出来的时间戳一律不新鲜** ✓
  ——**安静，不是猜** ✓。

**贡献者** ✓（`runtime/contributors.py::mood` ✓）：读 `current_mood()` ✓ →
**没有 store、没有行、中性、过期、坏行、读失败** ✓ → **什么都不加** ✓；
否则给**一行** ✓（**23 token** ✓）。

**注册** ✓（`runtime/prompt.py` ✓）：`persona.mood` ✓、**order 14** ✓（**在她自己那份生活之前** ✓）、
**priority 44** ✓——**在用户事实（70）之下** ✓、**在输出约束（45）之下** ✓、
**在她自己那份生活（40）之上** ✓：**紧窗口先丢情绪线** ✓，**不丢事实** ✓。
**接线** ✓（`runtime/runs.py` ✓）：`"persona.mood": lambda text: _c.mood(self._emotion, text)` ✓。

**离线评测多一条** ✓：`persona.mood.seeded` ✓——**种一个强情绪** ✓（valence 0.6 / arousal 0.8 ✓）、
**走真实回合** ✓、**在捕获的 system prompt 里找那一行** ✓。

## 3. 门禁

- `tests/test_mood_prompt.py` **6 项** ✓：**排在事实之下且可丢** ✓、
  **普通的一天什么都不加** ✓（五个中性/接近中性的组合 ✓）、
  **每个非中性带都有词** ✓（**并且词表不声称身体或诊状态** ✓）、
  **过期/坏时间戳不是现在** ✓（**带一个 naive 时间戳按 UTC 读的正例** ✓）、
  **贡献者只在新鲜且强时开口** ✓（**强 / 中性 / 过期 / 坏行 / 读失败 / 无 store** ✓）、
  **真回合里到得了话里** ✓（**强情绪 → 那一行在** ✓；**换成中性日 → 那一行不在** ✓）。
- **离线评测** ✓：**15 项 PASS** ✓（10 个 case ✓ + life_recent 两条 ✓ + **mood.seeded** ✓ +
  输出约束 ✓ + 十条规矩 ✓）、**0 失败请求** ✓、**boilerplate 0** ✓、
  **coverage / shape / truth / own_life 全 1.0** ✓、**manual_review 2** ✓。
- **token** ✓：**情绪线 23** ✓（**只在非中性且新鲜时出现** ✓）、**框架 13** ✓；
  **中性 / 过期 = 0** ✓（**安静纪律** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3475 passed, 9 skipped, 2 warnings in 809.50s (0:13:29)** ✅
  （exit 0 ✅，在 `core/» 下跑 `uv run pytest -q» ✓，不带路径参数 ✓；总数 **3484** ✓（含 9 skipped ✓）；
  **+6 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3469 passed** ✓（P-96 ✓）。

## 4. 边界（这一片**没有**证明的）

- **这不是"懂情绪"** ✓：mood 的来源是**规则表** ✓（**显式情绪词** ✓、**工具成败** ✓），
  它**影响语气** ✓，**不改变事实与记忆** ✓；**「接得对不对」仍然归人看** ✓。
- **没有 dominance** ✓：标尺模板里的「掌控 d」**没有实现** ✗——**不假装有三元组** ✓，
  这一行的两个数是**愉悦 / 兴奋** ✓。
- **数值可能被念出来** ✓：框里写着「不要念」 ✓，**但它不是保证** ✓（**归人看** ✓）。
- **12 小时是工程选择** ✓：因为**没有衰减路径** ✓，旧行会冒充现在 ✓——
  **窗口不是心理学** ✓，是"别拿旧状态当此刻" ✓。
- **provider A/B 没量到它** ✓：那条臂用**新库** ✓、**没有情绪行** ✓，
  所以**提示词里本来就没有这一行** ✓；**接线证据是离线的 seeded case** ✓，
  **不是**"真模型带着情绪说过话" ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：`docs/persona/system-prompt.md`（**你现在的状态** ✓、**组装顺序第 2 段** ✓）
- 审计：`docs/compose/spec/persona-gap-review-20261022.md` **G-01** ✓
  （**逐条证据** ✓、**建议落点** ✓、**归人看的边界** ✓）
- 存根：`core/src/sora/presence/mood_vocab.py`（新 ✓）、
  `core/src/sora/runtime/contributors.py`（**`mood`** ✓）、
  `core/src/sora/runtime/prompt.py`（**`persona.mood`** ✓）、
  `core/src/sora/runtime/runs.py`（**绑定** ✓）、
  `core/scripts/eval_persona_dialogue.py`（**seeded case** ✓）
- 承接：`docs/compose/spec/needs-signal-slice-20261012.md`（**安静纪律** ✓）、
  `docs/compose/spec/energy-load-20261013.md`（**倾向词，非生理指标** ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-97
