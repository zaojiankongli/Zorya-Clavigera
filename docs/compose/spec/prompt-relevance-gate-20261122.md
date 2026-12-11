---
feature: prompt-relevance-gate
status: 已实现并复测
updated: 2026-11-22
---

# 提示词只带与这句话有关的东西

## 1. 缺的是什么

四条提示词贡献者在每一轮都无条件进入提示词，与对方这句话说什么无关：

| 条目 | 优先级 | 每轮内容 |
| --- | --- | --- |
| `relationship.history` | 60 | 「你们认识第 N 天；来回聊过 M 轮；一起做成过 K 件事」 |
| `reflection.list_active` | 45 | 最近三条她自己的反思 |
| `temporal.landmarks` | 40 | 最多五条纪念日与它们的日期 |
| `episodes.list_open` | 55 | 最多两段进行中的共同经历 |

对方说「在吗」，这四行照样在。产物是播报：一个人不会每轮汇报认识多少天；
一段与当前话题无关的共同经历摆在那里，只会把回复拉向「我们之前那个」。
同一个提示词预算里，这四行还占着用户事实的位置。

规格把「每条回复都回顾关系和过去」列为失败模式（conversation-context-v1.md）。

## 2. 这一片做了什么

两个纯函数放在 `runtime/contributors.py`，判定全部确定性，不调用任何模型：

- `shares_topic(user_text, material, minimum=2)`：中文 bigram 重合。先去掉代词与
  虚词组合（「我们」「这个」「什么」「今天」等 26 个），再去数重合的组合数。
  材料短于门槛时按它全部的组合算，于是「面试」这样的两字标签重上一个组合就算同题。
  没有可对照的内容返回 False。
- `asks_about_us(user_text)`：计数词（多久／多少／几天／几次／几回／几件／第几）
  与关系词（我们／咱们／认识／相处／聊过／说过）同时出现才算在问这段关系。
  「你回来多久了」只有计数词，不算。

四条贡献者接上判定：

- `relationship.history` 只在 `asks_about_us` 为真时出现，措辞改成回答用的一行：
  「相处的事实（对方在问这段关系，用这几个数回答，不要主动报数）」。平时的远近
  由 `relationship.address` 与 `relationship.prompt_snippet` 表达。
- `reflection.list_active` 读最近 8 条，只留与这句话沾边的最多 3 条；一条都不沾边就不出现。
- `temporal.landmarks` 读最近 20 条，只留 label 与这句话沾边的最多 3 条；框架句保留
  「别当成庆祝」的纪律。
- `episodes.list_open` 读最近 5 段，只留标题或摘要与这句话沾边的最多 2 段。

优先级、section、可选可丢的注册都没有变。

## 3. 本机读数

本机 `state.db` 只读读数（复制到临时目录后查询，原库未改动）：

| 读数 | 值 | 这一片之后每轮是否还进提示词 |
| --- | --- | --- |
| 有效互动轮次 | 214 | 只有问起这段关系时 |
| 相处天数 | 56 | 只有问起这段关系时 |
| 一起做成过（status=done 的项目） | 0 | 这一句本来就不出现 |
| 活跃反思 | 0 | 本来就不出现 |
| 纪念日 | 0 | 本来就不出现 |
| 进行中的共同经历 | 1 | 只有这句话沾边时 |

也就是说这台机器上每轮被去掉的是两行：相处天数的播报（46 字）与那一段经历
（53 字），按 `estimate_token_cost` 的字符数除以 4 口径合计约 26 token 每轮，
那份预算还给同一次提示词里的用户事实。

## 4. 边界

- 判定是字面重合，不做语义判断：换了说法而字面不重合的旧事仍然不会因为这一片被想起。
  语义通道需要 embedding 或 decision 模型，属于另一片。
- 判定宁严勿宽：漏掉一条旧事只是没提，每轮播报的代价更大。
- 没有中文组合的句子（英文、纯符号）判不出同题，四行都不出现。这是这条判定的
  已知边界，方向与「宁严勿宽」一致。
- 主动开口的候选链路（`initiative_speaker` 的 recall / anniversary / commitment）
  不受这一片影响：那里本来就是「该开口的时候才开口」。
- 没有做真机目视，也没有跑真实模型对话；本片的门禁全部是离线确定性测试。

## 5. 门禁

- `tests/test_prompt_relevance_gate.py` 10 项：两个纯函数的同题与不同题判定、
  四条贡献者各自的「沾边才出现」、随口一句话不产生这四行、真回合的提示词里同样成立。
- `tests/test_relationship_history.py` 7 项：随口一句话不报数，问起时才有那一行。
- `tests/test_temporal_landmark_prompt.py` 7 项与 `tests/test_temporal_landmark_remove.py`
  5 项改用沾边的问句，并钉住「没碰上的不提」。
- 结构门禁 70 passed（分层、建表单源、ADR 表、CoreContext、IPC 分派、provider 变量、
  提示词注册表、临时根、脚本运行行）；`doc_claims.py` 与 `lint_scripts.py` 通过；
  `scripts/prompt_assembly.py` 复跑 PROMPT_ASSEMBLY_OK。
- ruff 全范围 All checks passed。
- 全量 pytest **5426 passed, 9 skipped**（45 分 07 秒；上一轮 5414 passed，
  多出的 12 项正好是这一片新增的测试）。

## 6. 来源

- 差距分析：`.scratch/humanlike-memory-conversation/report.md` 的 P1-5 与 E3。
- 规格：docs/compose/spec/conversation-context-v1.md（每条回复都回顾关系和过去是失败模式）、
  docs/compose/spec/temporal-rituals-v1.md §7（共同经历不是庆祝）、
  docs/compose/spec/relationship-history-20261022.md（三个数的来源）。
- 代码：core/src/sora/runtime/contributors.py、core/src/sora/runtime/runs.py（绑定）。