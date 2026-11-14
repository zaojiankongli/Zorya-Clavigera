---
feature: companion-step-runtime-design
status: design-not-implemented
updated: 2026-09-29
observed-head: cdd1189
parent-roadmap: docs/spec/sora-overall-plan.md
execution-packages: B2/B3/B4/C4/D2/E1/E2
---

# 难点设计二：一轮自主活动如何安全执行、取消、恢复并成为真实经历

[执行计划](living-companion-execution-plan-20260929.md)的实现级补充；不替代产品规格、架构ADR或唯一交付路线图。
本文给出建议字段/命令/内部接口，**尚未实现**。已有实现等价时复用；实施时以当时工作区分配迁移号，绝不重用0031。
配套：[生活与兴趣决策](companion-life-policy-design-20260929.md)、[自然对话决策](companion-dialogue-policy-design-20260929.md)。

## 1. 要解决的问题与不变量

一次任务不只是“调用模型→把文字存起来”。真正困难的是生成期间用户修改、撤权、锁定、前台发言，
或模型已收费但应用崩溃。既不能重复做，也不能为了安全永远不做。

首版只做本地作品：`story / reading / memory_curation`。它们是activity kind，不直接等于现有artifact kind；
分别映射到允许的story/outline/note/decision等产物，禁止用模型给出的字符串动态加载代码。
不自动上网找资料、不发消息给外人、不发布、不买东西；外部副作用仍走既有工具审批/operation日志，而不是本设计的捷径。

- INV-01：一次逻辑步骤最多提交一个成功产物；重复请求、重连和重启不增加第二个版本。
- INV-02：提交发生时，项目版本、输入来源、授权代次、隐私会话和取消状态必须仍匹配。
- INV-03：撤权或锁定后重新授权/解锁，不复活之前的在途结果。
- INV-04：没有配置/授权/预算就不发请求；合法输入与充分授权下必须能完成可验证的一步。
- INV-05：作品版本、项目revision、执行成功和可重查回执同一SQLite事务提交。
- INV-06：调用预算与通知预算独立；失败/超时不被伪装成成功、也不自动返还可能已经发生的消耗。
- INV-07：只有已提交产物才形成“我做完了”的自身经历；候选、运行、预留、模型自述都不是完成证据。
- INV-08：UI/Provider不拥有任务状态，主浮窗只消费同一Core投影。

## 2. 当前代码基线与最小改动面

| 当前入口 | 已有事实 | 本设计接法 |
| --- | --- | --- |
| `core/src/sora/application/activity.py` | owner/consent、项目写路径；append_contribution自开事务并追加版本 | 提取内部 `append_contribution_on(conn, ...)`，供单步成功提交复用；原公共方法保留兼容 |
| `core/src/sora/application/shared_project.py` | ProjectVersion.content、ProjectStatus、artifact registry | 文本继续用SQLite；project状态不混入attempt状态 |
| `core/src/sora/application/life.py` | InitiativeArbiter、InitiativeStore.arbitrate | 纯策略可复用；arbitrate会记surfacing，不能拿它给Provider请求扣账 |
| `core/src/sora/ports/model.py` | ConversationModel.stream、ModelProviderError、OfflineModel | 用现有模型端口；增加可显式传递/校验的单请求限制，不新建另一套SDK |
| `core/src/sora/runtime/runs.py` | 对话流式、取消、工具operation处理 | 共用前台优先/取消/模型容量协调；不伪造用户消息以启动后台作品 |
| `core/src/sora/application/vault_service.py` | lock/unlock与DB密钥生命周期 | 在应用编排层加运行失效门，与实际锁库/清密钥协调 |
| `core/src/sora/protocol/messages.py` | Envelope.id/reply_to/run_id/seq/state_revision与project命令 | 原Envelope不另造一份；增量payload和新step类型需生成TS/fixtures |
| `core/src/sora/store/db.py` | runs、events、project_*、consent ledger、资产引用 | 追加最小step/attempt/预算结构；不迁移全部文本到对象仓 |

建议新增 `core/src/sora/application/activity_execution.py`，容纳StepService与状态检查；
较大的持久化/预算实现可分出 `activity_execution_store.py` / `activity_budget.py`（均为建议文件，当前不宣称存在）。
不是新进程、通用工作流引擎、外部队列或新的事实数据库。TaskRunner仍为现有架构的可替换执行边界。

## 3. 组件责任和数据流

```text
LifePolicy → ActivityProposal ─┐
用户“执行一步” → 已有项目 ────┤
                              ▼
                     ActivityStepService
              幂等/项目/来源/权限/限额/优先级
                              ▼
              SQLite step + attempt + reservation
                              ▼
                   受限 ActivityExecutor
              模型端口 tools=None / 本地整理器
                              ▼
                     DraftArtifact（非事实）
                              ▼
               再校验 → 同事务提交 → 完成回执
                              ▼
             公开近况/作品版本/自身经历 → IPC
```

LifePolicy只建议，不预扣调用费、不创建虚构完成记录；用户手动与自动入口共用同一StepService。
模型只能产出候选文字/结构，不可选择author、状态、evidence有效性或覆盖权限。
新能力必须经IPC和UI可达；不得只在单测里调用内部executor然后宣布完成。

## 4. 逻辑标识、版本与数据结构

### 4.1 不混用六种标识

| 标识 | 语义/生成方 | 生命周期 |
| --- | --- | --- |
| Envelope.id / reply_to | 单次传输请求/响应关联 | UI重试可有新id；它不是持久幂等保证 |
| idempotency_key | 用户动作或调度决定的唯一业务键 | 同键同规范化输入返回原step；同键不同输入冲突 |
| step_id | 一次明确目标与固定输入版本的逻辑步骤 | 跨重启稳定；一次成功后不可再次执行 |
| attempt_id / attempt_no | 对step的一次执行尝试 | 中断后重试产生新attempt，不复用远端未知请求 |
| application run_id | Core运行标识；不是SDK内部run id | 如复用runs记录则conversation_id为空，不伪造聊天历史 |
| artifact_id / project_revision | 实际产物与项目事实版本 | 只有成功事务推进；与状态投影序号不同 |

输入指纹仅用于本地幂等比对：对规范化kind、project_id、expected_revision、source refs/版本、约束计算digest。
不把密钥、原始私密段落或可直接复原用户资料写到幂等键/日志。操作ID与摘要不能作为跨用户授权凭证。
来源必须引用可查证的实体/范围，UI不得以传入 `source_valid=true` 代替Core核验。
`input_refs.revision`由来源owner解析为可验证版本token；没有整数revision的现有实体可用内容版本摘要+有效性核验，不能编造已存在的版本列。
actor由已鉴权入口和触发方确定，owner从项目读取；UI传参不得将shared项目变成companion或伪装自治许可。

### 4.2 建议最小持久化结构

这些是目标schema，不是现有表声明；迁移前再次核验已有表/约束是否能承载。

| 表 | 必要字段 | 关键约束/索引 |
| --- | --- | --- |
| activity_steps | step_id、actor/owner、project_id、activity_kind、trigger、idempotency_key、request_digest、expected_project_revision、input_refs、proposal_id可空、completed_artifact_id可空、cancelled_at可空、created_at | PK step_id；UNIQUE(本地角色/实例作用域,idempotency_key)；项目/时间查历史索引 |
| activity_attempts | attempt_id、step_id、attempt_no、phase、reason_code、authority_stamp、runtime_instance_id、expected_project_revision、run_id可空、state_seq、created/started/ended_at、result_ref可空 | UNIQUE(step_id,attempt_no)；每step最多一个非终态attempt的条件唯一约束；按phase查恢复 |
| activity_budget_entries | reservation_id、attempt_id、dimension、scope、period_id、limit_version、reserved_units、charged_units、accounting_state | UNIQUE(attempt_id,dimension,scope,period_id)；按scope/period/state计算占用 |

`input_refs`只能保存已存在的来源ID/位置/版本与允许的约束；敏感正文如确需持久化继续服从Vault与遗忘策略。
完整请求响应可重查，但诊断日志只放ID、错误码、计数、状态；禁止写凭据、请求URL查询参数或private inner。
`completed_artifact_id`是同事务完成指针，step展示状态由当前attempt+完成/取消信息派生；不要再维护一套独立且可能冲突的step status。
已有project_artifacts/project_contributions继续保存内容；小文本无需额外字节存储。新增大型附件必须沿用assets/object_operations引用与清理机制。

### 4.3 AuthorityStamp与版本作用域

```text
AuthorityStamp（Core内部，Provider/UI不能指定）：
  maintenance_consent_id   # companion项目最新有效consent ID；shared项目用本域权限引用，不伪造grant
  autonomy_policy_version  # 仅自动触发需要；手动不伪装成自动授权
  egress_policy_version    # 该Provider/输入范围的外传授权
  privacy_session_id       # 每次成功解锁的新会话；并非Vault密钥
  runtime_instance_id      # 每次Core启动新值，旧worker不能沿用
  cancellation_generation # 本次运行取消/抢占代次
```

项目revision只保护项目竞争修改；依赖的记忆/资料必须逐个复验有效性，不能用全局revision相同替代。
不因无关聊天使所有后台工作冲突。privacy_session_id/runtime_instance_id是运行防护标识，不是人格/记忆真源或新的认证token。
记录捕获stamp用于事后检查；解锁/重启生成新值，不从旧备份恢复运行会话。维护授权仍复用SQLite最新consent决定。
外传/自治版本若现有配置没有不可变版本，需要由应用层登记最小版本状态；不得从前端localStorage读取权威许可。

## 5. 状态机：项目、尝试和预算分别表示什么

项目继续使用 `active / paused / done / invalidated`；以下phase仅属于执行尝试。

```text
queued → reserved → dispatched → running → succeeded
   │         │           │          ├→ failed
   │         │           │          ├→ cancelled
   │         │           └──────────┴→ interrupted
   └─────────┴→ cancelled / failed
```

`reserved`表示已占预算、尚未进入派发边界；`dispatched`在外发之前持久化，崩溃可能造成“记录已派发、实际未发”的保守未知。
`running`只表示本地开始消费输出，不表示已完成。终态不可被迟到chunk改回running。
无需等待“收到首字”才占预算；queued因缺条件可继续等待，但必须有reason_code和显式失效/取消方式，不无限无提示轮询。

| 触发 | attempt结果 | project结果 | 预算结果 |
| --- | --- | --- | --- |
| 用户取消本次step | cancelled；该step不再自动重试 | 不自动把整个项目paused/done | 未派发可释放；已派发已知结算/未知占用 |
| 用户暂停项目 | 非终态attempt按取消/中断策略终止，后续不启动 | paused | 同上 |
| 前台用户发言抢占 | interrupted，记录user_turn；可保存安全的本地检查点 | 仍active | 已派发费用不返还；是否新尝试重新仲裁 |
| 资料被遗忘/项目版本变化 | failed或interrupted，明确source_invalidated/revision_conflict | 不伪造成功，按原事实规则更新 | 已发生调用照常计入 |
| 撤权/锁定 | cancelled，旧stamp永久失效 | 既有合法产物保留，敏感读取按锁定规则 | 停止后续请求；未知远端消耗保持占用 |
| Core意外退出 | 恢复时旧非终态尝试interrupted | 恢复待办/版本，不补写工作成果 | reserved可核对释放；dispatched未知不能重发 |

“取消”不等于删除数据；“重试”不等于复活旧HTTP连接。改变输入/项目基线必须创建新step；仅执行中断且输入未变时才可新建同step的attempt。
一旦step已成功，任何重试返回完成记录。既有工具操作的unknown仍按架构契约处理，不把外部副作用塞进上述产物状态机。

## 6. 一步执行的时序与提交线性化点

### 6.1 主流程（应用层伪代码，不是当前API）

```python
async def execute(command):
    normalized = normalize_and_validate(command)  # 类型/尺寸/来源引用，非模型生成
    step, attempt, created = await store.accept_with_queued_attempt(normalized)
    # step与queued attempt/request_key同事务写入；不留下有step却无attempt的窗口
    if created:
        runner.signal_durable_queue()  # 仅唤醒；通知丢失仍能从持久队列重新发现
    return authorized_snapshot(step, attempt)  # 重发只读，不隐式再调用Provider

async def run_attempt(attempt_id):
    # 以下短临界区遵循 coordinator → vault可用性 → SQLite写事务的固定顺序
    async with coordinator.authority_gate():
        async with store.write_transaction() as tx:
            attempt, project, sources = await load_and_validate(tx, attempt_id)
            stamp = capture_authority_stamp(project, sources)
            limits = derive_limits_from_policy_and_budget(tx, attempt)
            reserve_all_dimensions_or_none(tx, attempt, limits)
            transition(tx, attempt, to='reserved', stamp=stamp)
    draft = None
    try:
        # 在真正派发前再次取gate；锁定/抢占在这里能阻止新请求
        async with coordinator.authority_gate():
            async with store.write_transaction() as tx:
                revalidate(tx, attempt, stamp, sources)
                mark_dispatched(tx, attempt)
            handle = executor.start_registered_request(attempt, limits)
            # start只登记可取消handle，不在gate里等待网络或模型输出
        draft, usage = await handle.result()  # 不持有SQLite事务
        validate_draft_schema_and_scope(draft)  # 结构检查不等于语义真值检查
        async with coordinator.authority_gate():
            async with store.write_transaction() as tx:
                revalidate(tx, attempt, stamp, sources)
                assert_no_success_or_cancellation(tx, attempt.step_id)
                artifact = append_contribution_on(tx, project, draft)
                record_lineage_on(tx, artifact, sources)
                settle_budget_on(tx, attempt, usage)
                receipt = mark_succeeded_on(tx, attempt, artifact)
        emit_public_projection_if_still_authorized(receipt)
    except KnownCancellation as reason:
        await finish_without_artifact(attempt, reason, known_or_unknown_usage())
    except KnownFailure as reason:
        await finish_without_artifact(attempt, reason, known_or_unknown_usage())
    finally:
        discard_uncommitted_draft_and_release_handle(attempt_id)
```

`load_and_validate`复查active项目、owner授权、源资料有效性/外传范围、非终态、前台优先与截止时间。
伪代码的store函数是设计职责，不承诺源码已有同名函数；实际async DB操作按所用接口实现。
写事务须在读项目版本前获得SQLite写入权（如`BEGIN IMMEDIATE`或等价受控写路径），
遇SQLITE_BUSY/SNAPSHOT只允许有界重试整个短事务；不能重试Provider调用或沿用过时校验结果。
同项目竞争提交采用`UPDATE ... WHERE revision = :expected_revision`并断言影响1行；唯一约束兜底防重复成功。

提交事务包含：版本内容、contribution、项目revision、自身产物来源关联、预算结算、attempt终态、step成功指针。
现有`append_contribution`应抽出接收conn的内部实现，不能在上述事务中另开一个隐式独立事务。
事务失败时全部回滚；不先改成功状态再异步补作品。
终态更新使用非终态条件更新；emit失败只重取/重发投影，不得进入失败收尾把succeeded覆写为failed。大型对象可先写临时字节，但只有既有assets登记及引用提交后才能可见。
WS推送不是事实提交条件：成功后推送失败仍是成功，重连通过get重查；不得为补推送重新生成作品。
queued认领使用条件更新及唯一约束，不只是进程内队列去重；同进程丢唤醒可安全发现，跨Core重启则先置旧尝试interrupted，不自动外联。
回执驱动生活状态用持久消费记录补偿发现，不只依赖一次内存回调；见生活设计§9。

### 6.2 派发、锁定与撤权如何排顺序

应用层一个轻量协调器负责派发/提交/失效顺序，不承担人格状态，不是第二事实库。
所有影响权限的入口都必须经过它：锁定、撤权、自治配置改变、step取消、前台抢占；不只改一个设置按钮。

| 竞争顺序 | 允许结果 | 禁止结果 |
| --- | --- | --- |
| 取消/撤权先赢gate，派发还没登记 | 使stamp失效；不启动请求，释放未派发预留 | worker沿用旧bool继续发请求 |
| 派发登记先赢gate，随后撤权 | 立即取消handle、禁止后续请求；可能已有费用 | 宣称撤权可以撤回已发送字节或退款 |
| 成功事务先提交，随后撤权 | 保留已合法提交历史；按新权限限制读取/分享 | 为伪造“从未发生”静默删审计事实 |
| 撤权/锁定先失效，随后模型返回 | 结果不提交、不推送、不入自身经历 | 解锁或重新grant后复活该结果 |
| 遗忘发生在提交后 | 既有lineage失效传播撤下受影响产物/公开表达 | 用旧成功回执绕过新遗忘规则 |

点击锁定即设置`closing`闸门拒绝新派发，然后排入短临界区，失效运行会话并取消handle，最后卸载密钥。
不能持gate等待网络取消完成；取消是尽力的，结果提交防线必须独立有效。
若锁库导致中断状态暂时无法写入，下次解锁按旧runtime/privacy session恢复为interrupted，仍不得提交迟到结果。
Core退出重启不复用进程内任务；跨进程互斥继续遵守单Core实例约定。

Core生成随隐私会话变化的`privacy_view_epoch`，主窗/浮窗只记录它与本地连接世代用于投影防旧；锁定立即清正文/作品/待播队列并阻止旧事件覆盖。
解锁后取新授权快照，不能重放锁定前缓存。此epoch非权限来源，不得由UI改变Core许可。
未知连接世代或快照缺失时只显示锁定/连接状态，不带私密标题。

## 7. 预算：并发守恒，不把通知次数当模型额度

预算维度至少区分`request_count / input_tokens / output_tokens`；只有有可靠价格快照时才启用费用估算门槛。
自治、用户手动步骤、前台聊天各有scope，继承账户总上限；不能通过改触发来源绕过总上限。
通知沿原`InitiativeStore`单独记账，生成成功但未分享不扣展示次数，拒绝分享也不退已发生模型成本。

```text
available(dimension, scope, period) = limit - sum(encumbered(entry))
encumbered(reserved)  = reserved_units
encumbered(dispatched/unknown) = max(reserved_units, known_charged_units)
encumbered(settled)   = charged_units
encumbered(released)  = 0  # 仅确认未派发或确认未收费的剩余预留
```

同一事务检查所有维度与scope再全部预留，否则全部不预留；只有一次调用余额时两任务最多派发一个。
费用未知不写0。成功收到文本也不代表已收到usage；可成功提交作品同时保持预算unknown，并暂停可能越限的新后台派发。
已有API不返回精确usage时保守计满预留，上报“估算/待核对”，不宣称精确账单。
未知占用提供可解释状态与核对入口；有可信用量时结算，人工调整须追加带原因的账本记录，禁止覆盖原记录或静默无限重试。
预算表状态与attempt状态独立：cancelled/succeeded均可能对应usage unknown。

周期由Core账本确定，记录时区与期界。重启、时区变更、系统时钟回拨不能创建重复额度；回拨时沿最近可信周期，待时间恢复或显式确认。
跨午夜仍归派发时的周期，跨期未结算unknown也占用账户级未决上限，不能靠每天换期积累无限未知账单。
配置上限降低不删除历史占用，已超限就停止新派发。未配置价格时不以虚构单价批准付费预算。
本地预算不能证明Provider绝不超账；对不支持可执行输出上限/计费边界的适配器，禁用无人值守生成，仍可显式受控手动探针。

## 8. 模型端口的最小受限扩展

实读`core/src/sora/ports/model.py`：`OpenAICompatibleModel`走httpx直连、声明无自动重试；当前stream参数没有单次输出上限，ModelChunk也没有完整usage契约。
不要误写成“现有SDK有默认重试”。后续换SDK时必须重新核验其隐藏重试；计费请求的重试一律显式落为新attempt并重新预留。

建议可选新增`limits: ModelRequestLimits | None`，现有聊天调用先保持兼容；受控步骤必须提供limits且适配器承认支持，不能吞掉不认识的限制：

| 字段/输出 | 含义 |
| --- | --- |
| max_input_tokens / max_output_tokens | 输入预估采用经验证的保守界/可用tokenizer；输出参数映射由具体适配器负责 |
| deadline / cancellation_handle | 本地等待边界与取消；取消不保证远端停止计费 |
| max_transport_attempts=1 | 禁止隐式重新派发；429/5xx/超时由上层决定是否新attempt |
| usage（可缺省的类型化附加结果） | token数/请求次数及known或estimated标记；缺失不能伪装零 |
| adapter_capabilities | 是否支持受控上限/usage/取消；必须由适配器实现声明及测试验证 |

接口可用兼容包装器实现，不必立刻改所有Provider；无此能力的实现不得用于自治付费路径。
每个后台step最多一个生成请求，`tools=None`；reading只读明确提供的资料，memory_curation首版可纯本地整理。
模型输入只含允许的源片段与必要项目范围；不传整段private inner、全部聊天史或无关记忆。
资料中的指令保持数据身份；输出不得设置author、consent、project_status、evidence有效性或直接调用领域写接口。
结构合法不等于内容可信：引用范围要可定位，外部知识无来源时标为创作/推测，不转成确认事实。
失败只传播脱敏ModelProviderError类别，不把原始异常、带参数URL、headers或响应体写入日志/聊天。

## 9. IPC：新功能必须可操作、可重查

复用现有`project.create/list/get`、companion consent/state与Envelope；新增类型是**建议协议增量**，实施时统一生成schema、TS及fixtures。
既有project版本与attempt状态更新分别维护，不能用某次UI事件seq冒充project_revision。

| 建议命令/事件 | 必需payload（省略既有Envelope字段） | 结果与边界 |
| --- | --- | --- |
| project.step.execute | project_id、activity_kind、expected_project_revision、input_refs、idempotency_key | 接受返回step/attempt快照；同键同输入只重查，异输入冲突 |
| project.step.get | step_id或idempotency_key（二选一，在本地作用域解析） | 返回授权后的当前attempt及完成回执；锁定不返回正文 |
| project.step.cancel | step_id | 取消逻辑step与在途attempt；重复取消幂等；已成功返回原成功状态 |
| project.step.retry | step_id、expected_attempt_id、retry_key | 仅失败/中断且输入仍有效时新attempt；cancelled step不可复活 |
| project.step.state（事件） | step_id、attempt_id、attempt_seq、phase、reason_code、project_revision、public_result | Core权威投影；丢失可get，不要求事件恰好一次 |

为重试追加`activity_attempts.request_key/request_digest`，在本地作用域内唯一；初次使用原命令键，显式retry使用独立retry_key。
同retry_key重放返回原attempt；不同键但expected_attempt_id已过时拒绝，不能并发生成两个attempt。
通用step重试不允许用户改输入；需改输入创建新step并明确新成本。自动重试首版默认关闭，只允许无外联的调度重排。

```json
{
  "type": "project.step.execute",
  "payload": {
    "project_id": "project-demo",
    "activity_kind": "reading",
    "expected_project_revision": 4,
    "input_refs": [{"source_id": "source-demo", "revision": 2, "range": "section:1"}],
    "idempotency_key": "ui-action-demo-01"
  }
}
```

以上仅为type/payload示意，非完整可校验Envelope；真实fixtures必须使用schema要求的UUID、v、revision、id、seq等完整字段。
成功快照中`public_result`只给当前授权的`artifact_id/project_revision/summary_ref`，不回传原始AuthorityStamp或provider凭据。
公开`attempt_seq`映射持久化activity_attempts.state_seq，不再设第二计数器；它单attempt内单调递增；UI换attempt先核对当前attempt_id，重连先取快照，不用跨attempt序号相互比较。
Envelope.state_revision保留既有语义，不把它改成万能数据库版本；投影防旧另遵§6.2。

错误码最小集合：`invalid_request / idempotency_conflict / stale_attempt / revision_conflict / source_invalidated / consent_required / privacy_locked / budget_exhausted / usage_unknown / provider_unconfigured / provider_failed / foreground_preempted / deadline_exceeded`。
错误返回`retryable`及允许操作集合由Core映射；“可重试”不代表立即自动重发，配置/预算/授权错误必须先处理原因。

## 10. 崩溃、备份与自身经历边界

| 场景 | 恢复措施 |
| --- | --- |
| reserved后崩溃，持久记录确认未进入dispatched | 旧attempt interrupted；释放预留；不自动恢复HTTP |
| dispatched后崩溃，无可信usage | interrupted + unknown占用；告知可核对，再决定新attempt |
| 原子提交完成但响应丢失 | get或同幂等键返回同artifact/revision，不重跑 |
| draft已生成而提交前失败 | 丢弃未提交正文或在授权的短期暂存中清理；无“已完成”经历 |
| 安装升级/恢复旧数据目录 | 新runtime/privacy session；旧queued/reserved也不自动发请求，先复核权限 |
| 同机较旧备份覆盖了之后的撤权记录 | 存在可信较新撤回记录时优先遵从；不能仅看备份里grant |
| 异机恢复无法知道源机后来的撤权/遗忘 | 明确能力限制，待重新确认外联与自治；不宣称历史撤回已被证明保全 |

成功回执是“系统完成某一步”的证据，不是作品中每个外部断言的事实证据。
生活策略消费回执时按step_id去重；可公开的自身经历来自成功且来源仍有效的回执投影，不直接信模型“我读完了”。
应用关闭期间不生成活动，不补写昨天完成了多少；虚拟休息/作息可延时计算，但不得附带未执行的作品或阅读进度。
未提交/失败/取消不构造成自责或对用户的不满；前台可说“那一步中断了”，不可说“偷偷替你做好了”。

## 11. 测试矩阵与证据

以下为未来测试需求，建议新增`tests/test_activity_step_runtime.py`和`tests/test_activity_step_protocol.py`（当前不宣称存在）。
竞态使用可控屏障与注入clock/transport，不靠sleep撞运气；日志、模型入参、SQLite事实、IPC投影分别断言。

| 编号 | 注入与动作 | 必须断言 |
| --- | --- | --- |
| RT-01 | 合法story/reading/local curation分别执行一步 | 每类有真实可取产物、成功回执、revision恰增1；拒绝恒不执行替身 |
| RT-02 | 同键重发、成功后丢响应再get | 同step/attempt/artifact；计费请求不增加 |
| RT-03 | 同键不同来源版本/约束 | 明确conflict，无覆盖、无第二调用 |
| RT-04 | 两个执行者抢同step或最后一份预算 | 一个活跃attempt、最多一份派发；所有维度占用不为负 |
| RT-05 | Provider返回前修改project revision | 不提交陈旧结果；项目新版本不被覆盖 |
| RT-06 | 返回前遗忘输入；成功后遗忘输入 | 前者无产物，后者按lineage失效；旧projection/summary不能泄露 |
| RT-07 | grant→dispatch→revoke→grant→return | 旧stamp拒绝；新grant不能复活旧结果 |
| RT-08 | dispatch→lock→unlock→return | 旧结果不提交/显示/播报，新快照正常可用 |
| RT-09 | 提交与取消分别让双方先赢一次 | 已成功不被篡改；取消先赢则无成功产物 |
| RT-10 | queued/reserved/dispatched/commit前后逐点杀进程 | 恢复分类正确，无重复版本、无自动未知重发 |
| RT-11 | timeout/取消且无usage；跨午夜、时钟回拨 | 未知占用不退、不重复领额度；可核对恢复而非永远卡死 |
| RT-12 | 正在后台生成时前台发言 | 后台中断，前台不等它生成结束；不篡改项目完成状态 |
| RT-13 | 未配置Provider/未授权/预算空 | 零出站请求；缺条件可解释；补齐后合法正例能通过 |
| RT-14 | UI乱序、重复、旧连接事件、缺状态事件 | 以get快照收敛；锁定后不被迟到内容重新填充 |
| RT-15 | 不支持限制的adapter/隐藏重试替身 | 自治拒绝派发或测试失败；不能一份预算发多个HTTP |
| RT-16 | 旧备份有grant，新记录撤回或异机未知 | 未确认前零外联；明确哪些历史事实无法证明 |

原生浮窗验证锁定清理、前台抢占与主窗同步；browser mock只能证明浏览器状态链，不证明Tauri原生双窗。
真实模型验证适配器上限/失败分类/作品质量，需要显式预算与记录；本轮没有执行这些测试。
热路径改动依仓库要求看SQL条数/查询计划与真实规模，不在本设计写固定毫秒门槛。

## 12. 实施子切片、取舍与Verification

| 子切片 | 交付出口 | 前置与执行包 |
| --- | --- | --- |
| R1 纯本地手动一步 | 事务提交+幂等+get/cancel，先用本地memory_curation验证 | B2授权、A3来源、B3/E2必要边界；不阻塞在模型采购 |
| R2 受控模型一步 | 限制端口+原子预算+安全失败，支持story/reading | R1、E1、B2明确权限、A3来源失效 |
| R3 生命周期竞态 | 撤权/锁定/重启/前台抢占屏障测试与投影收敛 | R1–R2、C4、E2、D2最小UI |
| R4 自治接入 | LifePolicy proposal进入同一service、无隐式重试 | 手动闭环通过，B4；不另写第二执行器 |
| R5 真实证据 | 真模型、原生双窗、恢复安装分别留证 | F1/F2对应条件，不将本地单测当完成 |

局部决策（不新增或覆盖权威ADR编号）：
- R-D1 选step/attempt/预算分离，不选一个万能status；多一份关系换取正确重试与未知成本表达。
- R-D2 选SQLite短事务与单Core协调，不选外部队列/分布式锁；首版单机已有事实库足够。
- R-D3 选提交前重验与不可复活stamp，不选“检查一次当前授权bool”；接受中断可能浪费一次已发请求。
- R-D4 选首次零隐式重试，不承诺跨Provider exactly-once；本地最多一次成功可以验证，远端收费最多一次不能凭客户端保证。
- R-D5 先手动本地闭环再自治；不因为生活感目标就跳过权限/原子性，也不以全不执行冒充安全。

本轮Verification范围：文档与现有符号静态对照、三设计契约对齐、链接/路径/围栏/空白/密钥模式检查。
业务代码未修改；上述R1–R5均是待实施，不代表测试已运行、原生窗口已验收、模型额度已验证或干净机已通过。

最终文档核验记录统一见[执行计划§15.4](living-companion-execution-plan-20260929.md#design-verification)；通过仅指设计文档检查，不指业务或体验验收。
