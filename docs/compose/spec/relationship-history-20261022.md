---
feature: relationship-history
status: 已实现并复测（P-104，人格那一列）
updated: 2026-10-22
---

# P-104：她记得你们认识多久、一起做成过什么

## 1. 缺的是什么

人格标尺写着「阶段由三个可数指标推进：**有效互动轮次 + 相处天数 + 共同完成事项数**」 ✓
（character.md ✓），而且**反向也要能发生** ✓。引擎里（审计 G-03 ✓）：

- 阶段 = `relationship_stage(trust, familiarity)` ✓，**只看两个浮点数** ✓；
- 这两个数**几乎不因聊天变化** ✗：只有**五个正则**命中才动 ✓
  （谢谢 / 你很烦 / 别叫我 / 对不起 / 没关系 ✓），**普通聊一千轮，信任与熟悉度一动不动** ✗；
- **「相处天数」与「共同完成事项数」根本没有计数实现** ✗（全仓 grep 只有两处文案 ✓）；
- 于是提示词里关于「你们」的只有**一句阶段语气 + 边界** ✓——
  **她没有一句「我们已经走了多久」** ✗。

**一个不记得和你认识多久的人，不像人** ✓。

## 2. 这一片做了什么

**三个数从已经存在的行读** ✓（`SelfRelationshipStore.activity_metrics` ✓）——
**没有新表、没有回填、没有补造** ✓：

| 指标 | 读的是 | 不是什么 |
| --- | --- | --- |
| **有效互动轮次** | `messages` 里 **role='user' 且 status='complete'** 的行 | 停车中的（deferred）行**不算** ✓ |
| **相处天数** | 第一条消息行以来**经过的整天数** | 不是安装时间戳 ✓（新档案重置不掉它 ✓） |
| **共同完成事项数** | `shared_projects` 里 **status='done'** 的项目 | active / paused / invalidated **都不算** ✓ |

**一句话进提示词** ✓（`contributors.relationship_history` ✓）：
「**相处的事实（对方在问这段关系，用这几个数回答，不要主动报数）：你们认识第 N 天；来回聊过 M 轮；一起做成过 K 件事。**」——
**零项就省略那一句** ✓；**两样都是零就整行不说** ✓（**新装的机器没有历史，就不编** ✓）。
**只在对方问起这段关系时出现** ✓（2026-11-22 起，见
`prompt-relevance-gate-20261122.md` ✓）；平时的远近由阶段称呼与关系片段表达 ✓。

**注册** ✓（`relationship.history` ✓、**order 21** ✓、**priority 60** ✓）——
**在用户事实（70）之下** ✓（它是**关于两边的历史** ✓，不是关于用户生活的事实 ✓）、
**可选可丢** ✓（紧窗口先丢它 ✓）。**绑定** ✓（`runs.py` ✓）。

**阶段阈值没有动** ✓：产品规格 §92 写着「阶段可以用于表达，**但不能由聊天轮数直接推导所有权限和行为**」 ✓——
这一片**只让她说出来** ✓，**不拿轮数开门** ✓。

## 3. 门禁

- `tests/test_relationship_history.py` **6 项** ✓：**新装什么都不说** ✓、
  **三个数都是真的** ✓（**只有 done 的项目算「一起做成过」** ✓、active/paused/invalidated 都不算 ✓）、
  **停车中的消息不算一轮** ✓、**没有共同的事就不编那一句** ✓、
  **注册在事实之下且可选可丢** ✓、**真回合的提示词里有那一行** ✓。
- **离线评测照旧** ✓：**15 项 PASS** ✓、0 失败请求 ✓、四项准确率 1.0 ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3504 passed, 9 skipped, 2 warnings in 734.39s (0:12:14)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3513** ✓（含 9 skipped ✓）；
  **+6 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3498 passed** ✓（P-103 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只表达，不推进** ✓：阶段**仍然**由 trust/familiarity 决定 ✓；
  **「相处天数到了就升阶段」没有做** ✗——那会碰 §92 的边界 ✓，要单独决定 ✓。
- **相处天数是整天数** ✓（不足一天的算第 1 天 ✓）；**不是日历天** ✓（23:59 与 00:01 不会跳两天 ✓）。
- **共同完成只认 status='done' 的项目** ✓：别的共同经历（一起读完的材料 ✓、
  一起做完的步骤 ✓）**没有算进来** ✗——那需要各自主人的表给出完成事实 ✓，是后面的片 ✓。
- **反向仍未做** ✗：冷落/冲突**没有**让这三个数或阶段往回走 ✓（审计 G-03 的另一半 ✓）。
- **称呼仍不随阶段** ✗（character.md 的四个称呼列 ✓ 还没落地 ✓）。
- **数字是事实，语气归人看** ✓：她知道「认识第 3 天」✓，**怎么提这件事像不像人仍然归人** ✗。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**三个可数指标** ✓、**反向机制** ✓、**四个阶段** ✓）、
  docs/spec/desktop-companion-revival.md §92（**阶段不得由轮数推权限** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-03** ✓
- 存根：core/src/sora/cognition/relationship.py（**activity_metrics** ✓）、
  core/src/sora/runtime/contributors.py（**relationship_history** ✓）、
  core/src/sora/runtime/prompt.py（**relationship.history** ✓）、
  core/src/sora/runtime/runs.py（**绑定** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-104
