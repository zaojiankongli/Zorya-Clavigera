---
feature: relationship-address
status: 已实现并复测（P-106，人格那一列）
updated: 2026-10-22
---

# P-106：称呼会随关系阶段变

## 1. 缺的是什么

人格标尺的阶段表有一列**称呼** ✓（character.md ✓）：

| 阶段 | 称呼 |
| --- | --- |
| 陌生 | 你 / 用户昵称 |
| 熟悉 | 昵称 |
| 好友 | 昵称 / **偶尔带尾音** |
| 亲密 | 自定义称呼 |

引擎里**只有一句与阶段无关的称呼说明** ✗：
「对方的称呼：「X」。聊天时自然地用这个称呼，但不要每句都带」 ✓——
**她对陌生人和对很熟的人一个口气** ✗（审计 G-03 的「称呼」那一列 ✓；
P-104 做了三个可数的数 ✓、P-105 做了反向 ✓，**称呼一直没动** ✗）。

## 2. 这一片做了什么

- **一张声明的表** ✓（`cognition/relationship.py::STAGE_ADDRESS_MANNER` ✓）——
  **四个引擎阶段各一句** ✓，方向照标尺 ✓：
  - **新识**：「你们刚认识：称呼保持一点距离，**先别用昵称或亲昵的叫法**。」 ✓
  - **朋友**：「你们已经熟了：**用昵称**，可以偶尔开个小玩笑。」 ✓
  - **挚友**：「昵称就好，**偶尔带一点尾音**也可以，也可以直接吐槽对方。」 ✓
  - **默契**：「不叫名字直接说话也可以，**允许只说半句**。」 ✓
  - **未知阶段返回 None** ✓（不编一句）。
- **一个贡献者** ✓（`contributors.relationship_address` ✓）：读 `prompt_view()` ✓ →
  用**同一个** `relationship_stage()` ✓（**不另算一套阶段** ✓）→ 渲染
  「**称呼的分寸：…**」 ✓；**没有关系库就安静** ✓（不发明亲密度 ✓）。
- **名字不重复** ✓：昵称仍是**静态后缀里的事实** ✓（「对方的称呼：「X」。」 ✓），
  这一句只说**分寸** ✓——两份文本各管一件事 ✓。
- **注册** ✓（`relationship.address` ✓、**order 19** ✓、**priority 46** ✓）：
  **在用户事实（70）之下** ✓、**可丢** ✓（**风格注记不压在事实上面** ✓）；**绑定** ✓（`runs.py` ✓）。

## 3. 门禁

- `tests/test_relationship_address.py` **5 项** ✓：**四个阶段各一句且方向对** ✓
  （**陌生不许昵称** ✓、**亲密允许半句** ✓、**没有身体词** ✓、**未知阶段 None** ✓）、
  **阶段换了那句就换** ✓（四句互不相同 ✓）、**没有关系库就不说** ✓、
  **注册在事实之下且可丢** ✓、**真回合的提示词里带着挚友那一句** ✓。
- **相关测试** ✓：`-k "relationship or prompt_registry or persona"` **185 passed** ✓。
- **增长读数** ✓：多一个上下文项 → `db_growth` **439.1 → 440.6 MiB/年** ✓
  （**+82 B/turn** ✓——**一个被检索轨迹持久化的上下文条目** ✓），**仍在 1024 MiB 预算内** ✓；
  **顺带修掉一处把读数写死的测试** ✓：`test_db_growth_budget.py` 以前断言过 `439.1` ✓——
  **任何合法的新提示项都会让它红** ✗；现在只断言**它把数字说出来** ✓
  （`projected <n> MiB/year` ✓ / `measured <n> bytes/turn` ✓），**预算本身仍然可失败** ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3514 passed, 9 skipped, 2 warnings in 688.76s (0:11:28)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3523** ✓（含 9 skipped ✓）；
  **+5 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3509 passed** ✓（P-105 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只做「分寸」，没做「自定义称呼」** ✗：亲密阶段的「自定义称呼」需要**用户能设定、
  能存、能改** ✓——那是状态与界面的一片 ✓，**这一片没有假装它存在** ✓。
- **主动性没按阶段变** ✗：标尺的阶段表还有「熟悉一天 1–2 次 / 好友一天 3–5 次」 ✓，
  引擎仍是**全阶段同一个日上限 5** ✓（P-93 的语料成本政策 ✓）——那是主动消息的片 ✓。
- **这是文字引导，不是语音/行为** ✓：「尾音」「半句」在文本里是写法 ✓，
  **语音的尾音、真的停顿** 不在这一片 ✓。
- **模型不一定听** ✓：「她会不会真的按这个分寸叫人」**归人看** ✓（盲评表 ✓）。
- **每轮多一个上下文项** ✓：`+82 B/turn` 的库增长 ✓（那份条目会被检索轨迹持久化 ✓），
  **一年约 +1.5 MiB** ✓——**在预算内** ✓，**但它不是零成本** ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**阶段表** ✓、**称呼列** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-03** ✓
- 承接：docs/compose/spec/relationship-history-20261022.md（P-104：**三个可数的数** ✓）、
  docs/compose/spec/relationship-absence-decay-20261022.md（P-105：**反向** ✓）
- 存根：core/src/sora/cognition/relationship.py（**STAGE_ADDRESS_MANNER** ✓）、
  core/src/sora/runtime/contributors.py（**relationship_address** ✓）、
  core/src/sora/runtime/prompt.py（**relationship.address** ✓）、
  core/src/sora/runtime/runs.py（**绑定** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-106
