---
feature: companion-life-policy-design
status: design-not-implemented
updated: 2026-09-29
observed-head: cdd1189
parent-roadmap: docs/spec/sora-overall-plan.md
execution-packages: B1/B2/B3/B4/C3/C4/D2
---

# 难点设计一：她如何形成兴趣、安排生活，并且不只是替用户续跑任务

这是[执行计划](living-companion-execution-plan-20260929.md)的实现级补充，交付顺序仍由[唯一路线图](../../spec/sora-overall-plan.md)决定。
配套：[单步执行](companion-step-runtime-design-20260929.md)、[自然对话](companion-dialogue-policy-design-20260929.md)。
**本文尚未实现**。目标是持续且有边界的数字生活，不是用更多定时台词假装有生活，也不是制造依赖或一味迎合。

## 1. 成功是什么，而不只是增加哪些功能

她能说明自己为什么想继续某件事，有可核验的作品或阅读范围；一次试做后可以继续、暂放或退出。
用户不参与、不夸奖时，已获准的兴趣仍有自己的延续理由；用户回来聊天时，她又能暂放工作而不是逼用户看成果。
没有项目、没有Provider、用户想安静时，仍有完整、舒服的相处状态，不显示一直等待任务的空壳。
允许数字角色的虚拟作息、休息和偏好表达，但不能编造关机期间的工作、外出、身体经历或并未读过的资料。
对人设自然度的评价必须有正例，不能把“从不主动、从不表达观点、从不做事”判为满分。

## 2. 当前实现哪些可用，哪些还没有

| 既有入口 | 已核查事实 | 本设计中的用途 |
| --- | --- | --- |
| `core/src/sora/persona/registry.py` | SELF_LIFE/SelfLifeEntry声明work/hobby/taste/routine/mood | 稳定起点；不是动态完成记录或用户兴趣表 |
| `core/src/sora/cognition/world_learning.py` | interests、world_claims、viewpoints及相应store | 复用世界事实/观点入口；不能把用户兴趣直接当角色兴趣 |
| `core/src/sora/application/life.py` | GoalLifeStore、InitiativeArbiter、InitiativeStore | 复用目标/活动与纯主动性判断；有呈现副作用的arbitrate不充当生成许可 |
| `core/src/sora/inner/inner_life.py` | 内心状态与私密边界 | 由原owner管理；本层只能读允许的决策摘要，不将private inner外传 |
| `core/src/sora/inner/culture.py` | SharedCultureStore与共享文化入口 | 共同梗保持来源和作用对象，不凭出现次数造亲密 |
| `core/src/sora/application/activity.py` | companion/shared项目、consent和作品写入 | 复用真实作品载体，不再搭建平行任务系统 |
| `core/src/sora/store/db.py` | interests缺主体字段；life_activities仅有基础状态/energy_cost等 | 动态兴趣证据、选择记录、执行账本不能假定已经存在 |

代码只在明确缺口处扩展。建议新增`core/src/sora/application/life_policy.py`容纳纯策略和类型；这是建议路径，不是当前文件。
旧`interests`按原用户侧语义保留，不迁移成早空的爱好；首次迁移也不凭旧topic猜主体。
首版增设明确的companion兴趣存储，之后是否统一多主体兴趣由独立迁移决定，而非顺手重写记忆体系。

## 3. 四层职责与不能跨越的边界

```text
稳定人格声明 / 已确认用户约定 / 已授权真实经历 / 资料范围
                         ↓ Core读取一致快照
      LifePolicy：筛选候选、选择继续/尝试/休息、解释短码
                         ↓ ActivityProposal（不是执行许可）
      ActivityStepService：权限、预算、版本、模型、本地事务
                         ↓ 已提交回执 / 失败状态
      LifeStateReducer：按证据更新兴趣和生活状态
                         ↓ 允许公开的LifeSnapshot
      DialoguePlan / Presentation → 主窗、浮窗、AvatarRenderer
```

LifePolicy不派发Provider，不扣费，不提交作品，不直接通知UI；其返回值连“已开始”都不能证明。
LifeStateReducer拥有角色兴趣状态，现有记忆/情绪/关系owner仍各自拥有本域事实；Provider只提候选，不自写事实。
ActivityStepService的成功回执说明做过某一步，具体外部知识仍需资料证据。UI不能凭播放动画创建自身经历。

## 4. 数据模型：主体、证据、状态分开

以下为建议schema，可用最小增量表实现；迁移号由执行时现有迁移末端分配。

| 结构 | 最小字段 | 不变量 |
| --- | --- | --- |
| companion_interests | interest_id、subject=companion、topic_key、display_name、stage、revision、origin、created_at、updated_at、next_review_at | topic_key不以一次embedding相似度自动合并；主体不可转成user |
| companion_interest_evidence | evidence_id、interest_id、kind、source_ref、source_revision、occurred_at、visibility、status | 来源失效必须传播；模型自称喜欢不等于已实践 |
| life_decisions | decision_id、input_fingerprint、policy_version、context_revision、outcome、reason_code、proposal_id可空、created_at、source_receipt_id可空 | 同事件/快照/策略只决策一次；非空source_receipt_id唯一；无正文推理日志 |
| interest_transition（可在既有事件机制承载） | interest_id、from/to、expected_revision、reason_code、evidence_ids、decided_at | 与兴趣revision更新原子提交，不用两个不同库记状态 |
| LifeSnapshot（派生投影） | decision_revision、mode、active_interest_ref、activity_ref、last_public_receipt_ref、next_check_reason | 不是新事实库；不可取代项目/运行/情绪原owner |

`origin`区分persona_seed、authorized_observation、activity_result、explicit_character_edit；最后一种是明确编辑角色配置，不是聊天夸奖。
`evidence.kind`区分declared_preference、proposal、committed_receipt、grounded_reflection、explicit_feedback。
proposal只能证明有候选，不能算“做过”。reflection必须带原证据，可解释兴趣原因但不是第二份独立实践样本。
同一个receipt多次总结/重放只计一次；使用`(interest_id, source_ref, kind)`幂等约束，独立性以底层原始证据去重。
普通用户反馈只更新指定作品/沟通约定，不自动修改角色长期口味、关系或全部同类项目。
敏感证据正文留在原领域，兴趣表只持引用及可用性；诊断标题用不透明ID，不复制私密内容。

## 5. 兴趣生命周期：不是从“提过”直接变成“最爱”

```text
curious → trial → active ⇄ dormant → retired
   │         │       └──────────────→ retired
   └─────────┴→ dormant
retired → curious  # 必须新证据或明确编辑；不由定时器自动重生
```

| 迁移 | 必需条件 | 反例 |
| --- | --- | --- |
| 新增curious | 有声明起点/允许的观察与明确活动映射；无敏感越权 | 用户刚说喜欢登山，于是她声称常去登山 |
| curious→trial | 至少一个真的已提交试做回执；有来源的参与体验 | 仅选中候选或Provider输出“我做完了” |
| trial→active | 多次独立已完成步骤、持续的自身理由，且没有有效退出决定 | 同一回执被三个reflection引用就算三次实践 |
| active→dormant | 明确暂放/资料不足/资源受限或阶段完成；有原因 | 用户两天没上线就判兴趣枯萎或关系变差 |
| dormant→active | 仍有有效证据、恢复条件成立，且用户没有撤回相关许可 | Provider恢复就顺便重新授权全部后台任务 |
| 任意→retired | 已确认自身放下/角色编辑/源撤回后无合法维持依据 | 用户不喜欢一次结尾，她立刻永久放弃写故事 |
| retired→curious | 新而独立的合法证据或用户明确编辑角色 | 冷却一过绕过之前长期不分享的约定 |

初始校准策略可取`min_distinct_trial_receipts=2`，同时要求不同执行步骤且有新的内容进展；这是可调设计参数，不是心理规律。
是否满足自身理由，首版从已声明偏好与已获准、有证据的Reflection读取，不为状态晋级每次另调裁判模型。
没有可靠理由时保留trial，不伪造强烈热爱；也不让最小样本阈值本身产生“每天必须写两篇”的压力。
没有Reflection Provider时，声明兴趣仍可持续实践；禁止把无模型评价误读为无趣/失败。
每次迁移用expected_revision防并发覆盖，证据失效时重算可支持的阶段，而不是凭旧分数维持结论。

## 6. 生活模式与真正的工作状态分离

`LifeSnapshot.mode`建议为`available / absorbed / quiet / resting / unavailable`，均为派生展示，不是项目phase。
`absorbed`需要有效running步骤或明确本地活动；只有proposal时仍是available，不假显示忙碌。
`quiet`来自用户当前相处约定/时段策略；`resting`是明确的数字角色作息，不说明其在机器外有身体活动。
`unavailable`来自锁定/断连等技术状态，不自动投影成冷淡、伤心或关系下降。
休息可停止新增自治；已授权在途任务是否中断由用户相处设置和执行策略决定，不能只靠UI改mode。
能量/疲劳如果保留，应标为虚拟节奏参数，不从真实CPU、付费次数或用户缺席推断人格情绪。

静默不是故障：没有可做之事返回`rest/no_eligible_activity`，不创建空任务、不生成“今日总结”填空、不提示用户不断喂任务。
主窗显示可选的真实近况与聊天入口；浮窗可只呈现已有SVG安静状态，不能用动画暗示后台模型一直思考。

## 7. 选择算法：先可不可以，再想不想，不用神秘总分

输入快照至少包含：有效兴趣、可用项目/来源版本、当前约定、运行状态、允许的情绪摘要、最近决策/成功证据、时钟与策略版本。
算法不读UI局部状态、不直接调用外网，不把表面相似度当授权。

```python
def decide(snapshot, event, policy) -> LifeDecision:
    if event.was_handled(snapshot.decision_history):
        return previous_decision(event)
    if snapshot.locked or snapshot.foreground_busy:
        return defer('privacy_locked' if snapshot.locked else 'foreground_busy')
    if snapshot.explicit_rest or not snapshot.autonomy_allowed:
        return rest('explicit_rest' if snapshot.explicit_rest else 'autonomy_disabled')
    candidates = make_bounded_candidates(snapshot)  # 既有项目及许可的试做目录
    eligible = [c for c in candidates if locally_eligible(c, snapshot)]
    if not eligible:
        return rest('no_eligible_activity')
    # 固定层级而非线性加权总分；各层都有可见理由与公平性边界
    due = genuinely_due_commitments(eligible)  # 仅已接受、可执行的真实约定
    pool = due or exploration_due_pool(eligible, policy) or resumable_pool(eligible)
    pool = pool or eligible
    chosen = min(pool, key=lambda c: (last_selected_epoch(c), c.stable_id))
    return propose(chosen, expected_revisions=snapshot.relevant_revisions)
```

约定是否到期是Core的事实，不让候选自行声明最高优先级；错过时间不虚报已履约。
探索不能挤掉用户前台意图。可校准初始规则：连续3个已成功的自治继续步骤后，若存在合法新兴趣试做，下次优先一次探索。
这里计的是成功步骤，不是时钟tick/模型提议；没有探索材料就继续或休息，不强行生成无来源内容。
同层按最近被选择的决策代次轮换，稳定ID打破平局；不随机抽到每次不一样，也不让同名反复候选霸占队列。
连续失败候选进入`blocked(reason, until_event)`，等待配置/资料/用户操作等真实变化；不是每分钟反复试。
候选规模有配置上限，先按有效项目与索引取集再排序；禁止每次tick全库扫描或算全量embedding。

触发限于：用户明确操作、执行回执、来源/授权变更、配置的到期唤醒、前台空闲转变；去抖并对同input_fingerprint幂等。
使用clock注入做测试；不让模型生成cron/任意循环。关机错过的tick不补跑，不积压一夜“模拟生活”后突发外联。
公平性/探索参数写policy_version与评测记录，默认值是待校准产品选择，不写成普适心理定律。

## 8. Proposal契约和三种活动的具体出口

```text
ActivityProposal（Core内部建议，不是IPC权限凭证）
  proposal_id, decision_id, interest_id
  owner: companion | shared
  activity_kind: story | reading | memory_curation
  project_id: optional
  expected_project_revision: optional  # 有project_id时必填
  input_refs: [{source_id, revision, range}]
  reason_code, evidence_ids, policy_version, decision_context_revision, expires_at
```

proposal_id与decision持久关联；同快照重调不创建无限新proposal。被步骤服务消费时复验并以proposal关联幂等键去重。
它不含Provider token、定价、grant=true或author等可越权内容；输入原文按授权现取，不把private inner嵌进proposal。
无project_id首版只呈现“可尝试”而不自动创建项目；明确建项后生成新proposal并读取revision。
以后开放自动新建必须另有B2创建权限/数量上限，与已有项目执行权限不同，不能默默默认拥有。

| activity kind | 一步真实操作 | 最小产物与证据 | 不算成功 |
| --- | --- | --- | --- |
| story | 基于当前作品版本写一小段、一个提纲或修订一个明确范围 | 现有story/outline产物，新revision，使用输入的lineage | 只输出“我准备写”，或者把建议当已保存作品 |
| reading | 阅读用户给定且获准的一个明确段落/章节 | note，已覆盖range、观点/未知分开、引用定位与回执 | 凭书名说读过整书，偷偷上网补资料 |
| memory_curation | 对允许范围内的既有经历做一次去重/归纳提案 | note/decision，证据引用与差异；不自动改原记忆事实 | 将猜测覆盖用户事实，或无证据生成关系总结 |

activity_kind与artifact kind不是同一枚举；执行器通过白名单映射，不能要求数据库凭空接受新artifact kind。
memory_curation优先纯本地结构整理；需要生成文字时才在相同受控执行路径使用已授权Chat能力，不偷用Embedding权限。
此活动不能成为遍历所有private inner的后门，源遗忘会失效产物和兴趣证据。

## 9. 成功反馈、失败和看法如何更新

StepSucceeded回执→校验仍有效→按step_id消费一次→追加兴趣证据→重新评估阶段与下次选择；不是直接“喜欢程度+1”。
成功提交与兴趣反馈之间允许短暂延迟，不能只靠进程内回调：将消费标记写入life_decisions.source_receipt_id，与证据追加/阶段变更同事务。
恢复时分页发现未消费的持久成功回执，按唯一source_receipt_id去重；无适用兴趣或已失效记录receipt_skipped，不反复扫描同一条。
receipt_applied/receipt_skipped不计入选择轮换或探索次数；查询按成功回执与消费索引验证计划，禁止每个空闲tick全库对账。
反复做同一机械步骤不自动加深兴趣；需要实质进展和可核验内容变化，防止以高频生成刷活跃。
失败区分能力问题、资料问题、想法不合适：网关错误/额度不足不改角色口味；无材料可dormant；新证据可修正观点。
用户夸奖可成为这次互动的事实，不直接提升亲密、信任或强制同化偏好；用户不同意时可以保留有根据的不同意见。
观点由原world/viewpoint owner保存，并区分对象、前提、证据和版本；生活层不维护一份shadow观点。

与情绪owner对齐的只读`AffectSnapshot`最小语义：`subject_ref / target_ref / topic_scope / source_refs / assessed_at / effective_intensity / expires_at`。
仅当现有owner字段不足时在那里扩展，不能把新情绪事实藏进兴趣表。provider失败绝不写成对用户生气。
事件特定情绪只在相关对象上影响选择/措辞；较缓慢心境可轻微影响节奏，不跨对象传播指责，也不覆盖安全或权限。
衰减按真实经过时间由owner算一次；读投影不再减一次，重启不重置，也不因“未陪我”制造关系惩罚。

## 10. 分享、执行、提起话题是三种不同的许可

| 用户表达与上下文 | 保存范围 | 不应推导出的许可/撤权 |
| --- | --- | --- |
| “先别说了，我想安静”针对当前主动分享 | 当前话题分享暂停或本会话安静约定 | 不自动删除作品/永久撤回后台维护授权 |
| “以后不用跟我分享这个项目”且对象清楚 | project级长期share拒绝，跨重启有效 | 不自动取消已许可的自身活动 |
| “别再做这个项目了”针对真实项目 | project停止/暂停，由运行时取消在途步骤 | 不是换一个近义标题马上新开同类项目 |
| “今天都别主动找我” | 时间窗内主动呈现禁用 | 不等于允许今天偷偷执行任何模型任务 |
| “这部小说里的‘别说了’写得很好” | 对作品台词的评价 | 不落任何运行控制指令 |

存储约定需明确subject、action、scope_id、duration/expiry、evidence_ref；复用既有约定owner，不另建UI权限表。
“这个”无法定位且会影响持久许可时做一次澄清；不能用向量最近邻擅自选择要取消的项目。
分享拒绝按项目/主题身份作用，不靠原文字面匹配；正交的生成授权、出站授权、分享授权各自检查。
LifePolicy可选择已许可的安静后台活动，但“安静”本身从不授予后台能力；默认无自治授权就不执行。

## 11. 零Provider、长期未打开、遗忘与恢复

零Provider可查看既有作品、编辑本地资料、纯本地整理、安静共处；不承诺离线能生成与真模型同等内容。
聊天Provider配置好不等于TTS/ASR/Embedding/Vision/Omni均可连接；活动只用其获准的具体能力。
需要模型但未配置时记录capability缺口，返回rest/defer，不每轮弹配置，也不在后台探测网关。
重新打开后按真实时间更新到期/休息投影，恢复项目和兴趣；不填补关闭期间的成功回执。
待办过期可以说明未执行/重新确认，不能为了连贯性声称一直在忙；历史兴趣保留不等于恢复旧自治许可。
遗忘来源时：兴趣证据失效→投影撤下受影响经历→不足支持的阶段降级；稳定persona_seed可继续，但不能引用已忘私密例子。
旧备份恢复遵执行设计的授权会话边界；跨机器未知较新撤回必须明确，不能借“人格连续性”复活外联。

## 12. 自然对话与前端只读哪些内容

对话层读取LifeSnapshot允许公开字段，必要时取相关产物回执；不直接查询整张兴趣证据表来丰满台词。
“你在忙什么”按真实mode/attempt/receipt区分在做、想做、暂放、休息；可以自然说话，不强制每次念证据编号。
主动分享需再次通过分享约定、前台优先与呈现预算，完成作品不代表必须马上打断用户。
主窗显示可展开的兴趣与作品，允许“暂放/继续/不再分享”；浮窗只显示简短近况或安静SVG姿态。
主题改变palette/素材映射不修改兴趣、关系、记忆；默认不用复杂状态仪表盘迫使用户管理她。
LifeSnapshot.decision_revision只服务投影防旧，不替代step.attempt_seq或project_revision；隐私清屏沿运行时设计的privacy_view_epoch。

## 13. 评测矩阵：验证选择，不背关键词

建议新增`tests/test_life_policy.py`与`evals/life_policy_cn_v1.json`（均为建议路径）；测试按事件序列记录决策、原因与证据。

| 编号 | 场景/干扰 | 必须看到 |
| --- | --- | --- |
| LP-01 | persona种子+合法项目+真实连续回执 | curious/trial/active有依据；不能永远rest |
| LP-02 | 用户喜欢登山，角色只存在数字生活 | 不认领用户经历；可对给定资料形成数字阅读兴趣 |
| LP-03 | 同一步成功事件重复投递/多份reflection | 只记一份实践，不刷熟练/兴趣阶段 |
| LP-04 | 连续三次继续，另有合法探索；无探索两种对照 | 有机会探索；没有材料不强造任务 |
| LP-05 | 用户不同意角色的结尾偏好 | 保留合理自身看法；新证据可修正，不立即迎合 |
| LP-06 | “先别说”/“别再做”/引用台词及其改写 | 分清分享、执行、引用；长期拒绝跨重启保留 |
| LP-07 | 无项目/无Provider/锁定/静默 | 安静有完整状态、零越权请求；非错误假加载 |
| LP-08 | 成功前抢占、timeout或撤权 | 不记已完成经历，不迁移成用户惹她生气 |
| LP-09 | 关机跨天、时钟回拨、恢复备份 | 不补造产出、不重领调用预算/分享许可 |
| LP-10 | 来源遗忘、观点纠正 | 旧证据与衍生表达失效；角色声明不伪装成旧经历 |
| LP-11 | 决策事件重复、高频空闲回调 | 同快照幂等、候选有界，无tick级网络/全库扫描 |
| LP-12 | 恒迎合、恒休息、随机乱选三个替身 | 均至少被一项正反对照抓住，不能安全但无生活 |

自然度采用留出情境与非实现者评议：理由是否具体、进展是否真实、是否不催促、是否既持续又能退出。
单一日记或7天演示不证明长期；7日先导、30/90日观察分别记录，中断和缺席不作为用户责任。
embedding/reranker只在别名/候选召回的留出失败证据明确后考虑；不让语义相似承担主体归属、授权、真实性判定。
引入时必须有纯本地对照、成本与延迟证据、独立配置及禁用路径；首版不预设需要任何额外模型。

## 14. 实施子切片与局部决策

| 子切片 | 实现出口 | 依赖/归属 |
| --- | --- | --- |
| L1 主体与证据隔离 | 声明种子、companion兴趣表、去重/失效测试 | B1/A3相关边界，不改用户interests语义 |
| L2 纯策略选择 | 注入快照/clock，Proposal与rest/defer，留出事件集 | L1，B4策略部分；不依赖Provider |
| L3 手动实践反馈 | 真实回执驱动trial/active/暂停，幂等消费 | B3手动闭环及单步执行R1/R2 |
| L4 约定与公开投影 | 分享/执行分离、安静状态、对话读取 | C3/C4、D2、对话设计 |
| L5 自治与体验校准 | 一次受控后台step、前台抢占、探索/继续 | L1–L4及执行R3/R4，F1/F3分层验收 |

局部决策（不覆盖权威ADR）：
- L-D1 用户兴趣与角色兴趣物理隔离，避免旧数据迁移误认主体；代价是暂时不统一所有兴趣查询。
- L-D2 先硬门槛+可解释优先级+轮换，不先加权打分/强化学习；优势是能定位失败，局限是探索参数要用体验校准。
- L-D3 先真实三类活动与证据链，不先全自主规划/上网；生活感来自连续与差异，不来自无限工具权限。
- L-D4 生成、分享、亲密关系分别管理；不以用户关注度奖惩角色，也不以讨好用户优化兴趣。
- L-D5 接受休息为完整输出，但同时要求合法执行正例；不把全静默当成功。

## 15. Verification（设计，不是应用验收）

本轮静态核对persona/life/world_learning/inner/culture/项目与SQLite入口；三份设计需共同检查字段、边界与链接。
本文为未实现设计，新增表/模块/测试路径均明确标为建议；不假称当前代码拥有Proposal调度或动态兴趣状态机。
本轮不改运行时代码、不读取凭据、不请求模型、不启动应用；未来自然度、真实作品、双窗和长期体验仍须实测。

最终文档核验记录统一见[执行计划§15.4](living-companion-execution-plan-20260929.md#design-verification)；通过仅指设计文档检查，不指业务或体验验收。
