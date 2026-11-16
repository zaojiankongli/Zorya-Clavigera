# 自然度观察管道入库（P0-3）

日期：2026-11-16。来源：`.scratch/humanlike-memory-conversation/report.md` 的 §4 与 P0-3。
上游规格：`cognitive-evaluation-v1.md`:205-233、361-387（软指标与盲评）。

## 1. 问题

自然度当前没有任何可运行的度量：既有评测量的是召回/预算/形状，回避黑名单的机械回复
全部通过；回忆时机、情绪承接、话题连贯无度量，盲评评分无消费方。改前/改后无法对账。

## 2. 改动

新增 `core/scripts/reading_humanlike.py`：多轮场景经真实 `RunController`（与产品同一
提示词路径）执行，离线臂用替身模型验证管道形状（零 Provider），`--provider` 臂用已配置
chat 网关跑真实对话。每轮捕获回复气泡、提示词事实行、`memory_retrieval_traces` 选中数，
并算确定性计数（回复非空、引文/中文标签/相对时间在场、expect 命中）。产物：
`transcript.json`、`counts.json`、`blind_review.md`（人工自然度盲评，不带计数）、
`scores_template.json`；`--collect-scores` 读回填的评分并汇总，评分回收有消费方。
文件头写运行方式，临时根经 `pin_scratch_root_or_force` 固定。脚本不被 src import，
评测可达性门禁保持绿。

## 3. Verification

- 门禁：`test_temp_root.py` + `test_script_run_lines.py` 合跑 **27 passed**；
  `test_architecture_layers.py`（分层 + 评测可达性）**3 passed**；脚本 ruff 全绿。
- 离线臂：11 回合，回复非空率 1.0，管道形状（捕获/计数/产物）验证通过，零 Provider。
- 真实臂（chat=agnes-3.0-flash）：11 回合，回复非空率 1.0；记忆闭环的咖啡回忆回合事实行
  为 `{…,"rt":"刚才","pl":"喜欢的东西","q":"我叫阿策，我很喜欢咖啡"}`，回复自然引用原话。
  expect_in_reply 0.667、expect_in_facts 0.333。
- 评分回收消费方实测：填好的样例评分经 `--collect-scores` 汇总出三维均值。
- 管道 surfaced 的真实差距（供后续切片）：纠正「其实我更喜欢茶」后下一轮未检索到茶
  （纠正→采用链路缺口）；11 回合仅 1 回合检索到事实，多数换说法的回忆问句弃权
  （对应报告 B4/B5 的检索 breadth 问题）。

## 4. 诚实清单

- 未注册进 `evaluation.py` 目录（脚本是带运行行的独立仓库资产；目录集成另立切片）。
- 未加 `turn_observation.turn_begin` 发布点（每轮捕获由脚本自身完成；观察总线集成另立）。
- `compose_persona_review.py` 未扩多轮（本脚本自带盲评表 + 评分模板 + 回收消费方）。
- 确定性 expect_in_reply 是子串代理，无法区分「采用」与「提及」，自然度以人工盲评为准。
- 场景为回合制，跨日时钟注入与主动开口 tick 场景未入库（后续切片）。
- 未做干净机、签名；真实臂受网关波动影响（空回复按可靠性计数，不做重试以免重复用户消息）。
