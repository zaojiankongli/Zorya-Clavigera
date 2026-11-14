# E9 设计：Referential Act 高亮与共同阅读进度（2026-10-10）

- 状态：设计-待实现（波次二批 3 后半；完成后回填 [S5]）
- 服务目标：11.8 增量尾部「Referential Act 高亮、共同阅读进度…仍开放」；
  plan-review §2.1 E9 行
- 判定性质：范围判定（用户已授权代做产品判定，判定理由如实记录）
- 前置：E8 的 speaking 生命周期（`onSpeakingChange/isSpeaking`）已在位
  ——「念到哪」的权威时钟；SharedActivityStore（Core，6 测试）与
  joint attention IPC 在位但 SharedActivity **无 IPC/壳接线**；
  `ModelStepExecutor` 的 reading kind（离线 provider 拒绝）在位

## [S1] Problem 与范围判定

「Referential Act 高亮、共同阅读进度」在路线图里是一句话，落到产品
面是两个不同大小的东西：

**判定 1——「共同阅读」的产品含义收窄为本片可实现的最小真闭环**。
产品规格 §4.1/4.2 说「读一份给定材料」是首批活动之一、「她在看书
意味着有实际提供的材料、读到的位置和形成的看法」。完整共同阅读
（双方各读各的、实时看到对方读到哪）需要真实 Provider 的分段产出
（她「读到第几段」来自模型 step 的分段理解输出）——离线档位没有
模型，编造阅读位置违反「不假装」。**本片判定**：共同阅读进度 =
`SharedActivity` 单行双参与者进度（已有 Core 语义）+ 壳侧可见的
进度面（谁进行到哪一步、共享进度计数、贡献序列）。「她读到哪」
在离线档位如实显示为「本机整理步骤」，不虚构模型阅读位置；
真模型阅读位置归 F1 后续。**这个收窄的理由**：进度行是
SharedActivityState 契约的原生字段（user_step/companion_step/
shared_progress），把它接出来是「能力进 IPC/运行时」的完成定义
要求；虚构模型阅读位置是违反硬约束的假装。

**判定 2——「Referential Act 高亮」降级为「共同注意对象的高亮」**。
「Referential Act」在产品规格中无定义（grep 零命中），11.8 增量
提到它时的语境是共同注意（joint attention）：双方同时注意同一对象。
完整语言学意义上的指涉行为识别（她说「这个」时解析指涉链）是研究
课题不是工程切片。**本片判定**：高亮 = 壳侧在共同注意会话激活时，
把注意对象（target_ref）显示为当前界面的高亮上下文条（「你们都在看：
〈对象〉」），shared activity 进行中时进度条随贡献步进。这是
共同注意已有 Core 状态（joint.state）的呈现，不发明新认知能力。

## [S2] Design

### Core（补 IPC 接线，SharedActivityStore 已有实现）

1. 协议新增 5 个命令（packages/protocol/envelope.ts CommandType +
   Python CommandType 同步）：`shared.activity.start` /
   `shared.activity.contribute` / `shared.activity.status` /
   `shared.activity.pause` / `shared.activity.resume`。应答类型为
   命令名本身（reflection.* 先例），载荷即 `SharedActivityStore`
   的 dict 返回。`pause/resume` 映射 `set_status`（paused/active）。
2. `CoreContext` 增 `shared_activity` 槽；`app.py` 装配传入
   `SharedActivityStore(engine)`（与 joint_attention/copresence 同处）。
3. 零迁移（0029/0030 已建表）；零 Provider。

### 壳（CoPresencePanel 扩展）

4. `CoPresencePanel` 增「共同进行」区：joint attention
   `jointly_attending` 时可「一起做一件事」（start，默认
   alternating 轮替）；进行中显示 user_step / companion_step /
   shared_progress 与最近贡献；暂停/继续按钮（waiting_on 如实显示）。
   贡献输入框：用户一步（文本，≤200 字）。
5. 共同注意高亮条：`joint.state` 的 `jointly_attending` 会话存在时，
   共处页顶部显示「你们都在看：〈target_ref 摘要〉」；无会话不渲染。
   （不挂在主聊天窗：共同注意是共处域的事实，不干扰聊天。）

### 不做（判定理由进 [S4]）

- 她的自动贡献（companion_step 由模型推进）——离线无模型，本片
  companion 侧只显示「等待她（需要模型）」；真模型推进归 F1。
- 指涉链解析（真 Referential Act）——研究课题，未立项。
- 阅读位置的分段解析——同判定 1。

### 测试（预注册）

1. Core WS 测试（真实 create_ipc_app + 真实 SQLite，仿
   test_shared_activity.py 的环境）：start→contribute→status→pause→
   resume 全链 over the wire；未 jointly_attending 时 start 被拒
   （既有 Core 语义的 IPC 面）；未初始化时 unavailable。
2. 壳 e2e：`life-project.e2e.mjs` 加一步太重；新小 e2e
   `copresence-shared.e2e.mjs`（真实 Core + 浏览器）：共处页 →
   发起共同注意（引用一个 memory 对象）→ ack → 发起共同活动 →
   用户贡献一步 → 断言进度行与高亮条内容 → 暂停 → waiting_on 显示。
   选择器用稳定钩子（data-shared-*），不用用户文案。
3. 变异反打（≥2）：M1 IPC 不接 shared_activity（app.py 不传）→
   e2e 与 WS 测试 unavailable 红；M2 高亮条条件反转（无会话也渲染）→
   e2e 的「无会话不渲染」断言红（补这条负断言）。
4. 协议漂移：`scripts/generate_protocol.py` 重跑，fixtures 校验。

## [S3] Verification（计划）

- 定向：新 WS 测试 + test_shared_activity.py（Core 语义零改动应全绿）。
- 集成（批 3 收尾统一）：全量 pytest、五旅程 e2e + 新 e2e、
  shell_build、cargo test、eval_all、ruff、doc_claims、perf_all
  完整档。
- 协议：generate_protocol + TS/Py CommandType 一致性。

## [S4] Limitations / not accepted

1. companion 侧贡献不自动推进（离线无模型）：本片她的一步显示
   「等待她（需要模型）」；F1 后接 ModelStepExecutor 的 reading/story。
2. 「Referential Act 高亮」按判定 2 收窄为共同注意对象高亮；指涉链
   解析未立项未实现，不做语言学研究。
3. 共同阅读的「读到第几段」不做（判定 1）；进度是贡献步进不是页码。
4. 高亮条只在共处页（不在主聊天窗）——共同注意是共处域事实。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。
- 实现位置：协议 +5 命令（`shared.activity.start/contribute/status/
  pause/resume`，TS/Py 双侧 + generate_protocol 重跑 + protocol-drift
  门绿）；`CoreContext.shared_activity` 槽 + app.py 装配（此前 store 有
  6 条测试却零调用方——「能力进 IPC/运行时」的完成定义缺口本片补上）；
  store 扩展两处：`set_status` 允许 paused→active 的 resume（终态仍
  fail-closed，既有 fail-closed 测试同步改固定新错误面）+ `list_active`
  （active/paused newest-first）；壳 `CoPresencePanel` 增共同注意高亮条
  （`jointly_attending` 才渲染）与「一起做的事」区（发起/记一步/暂停
  waiting_on/继续）。
- 判定落地（[S1] 两条判定按授权代做，理由已在 [S1] 如实记录）：
  共同阅读进度 = 贡献步进（离线档她的一侧如实显示「等待她（需要
  模型）」，不虚构阅读位置）；Referential Act 高亮收窄为共同注意对象
  高亮（指涉链解析未立项）。
- 测试：Core WS `test_shared_activity_ipc.py` 3 项（全链 over the
  wire / 未 jointly_attending 拒绝经真实 WS / 未初始化 unavailable）；
  既有 `test_shared_activity.py` 6 项全绿（set_status 语义扩展后）；
  壳 e2e `copresence-shared.e2e.mjs` 8 步（负 pin：无会话不渲染高亮条；
  高亮命名对象；进度 0 起；贡献 +1；暂停 waiting_on 可见；继续清
  waiting_on 且可再贡献；零浏览器错误），已注册 perf_all 为
  `shell-copresence-shared-e2e`（目录 pin 测试 24→25 同步更新）。
- 变异反打（2 个）：M1 app.py 不传 shared_activity → WS 单测**不红**
  （它自建 ctx 直传 store，不经 app 装配——如实记录红面错位），真实
  e2e 红（界面卡 unavailable 超时）；M2 高亮条条件反转 → 负 pin 红
  （joint=null 渲染崩溃 + count 断言）。复原后零 MUTATION 残留。
- e2e 过程修的三处（如实记录）：选择器引号笔误；Vue 裸
  `data-attr="{{x}}"` 应为 `:data-shared-status` 绑定（渲染成字面量
  导致 paused 断言超时）；resume 后 contribute 的 disabled 断言没先
  fill 输入框（:disabled 含空草稿条件）。
- 门（实际执行）：全量 pytest **1852 passed / 9 skipped / 3 xfailed**
  （E6 后 1849 + 3）；eval_all 827 cases 0 failed；ruff 全绿；
  doc_claims OK；protocol drift OK；`shell_build.py` OK（两处 TS
  unknown payload 类型当场修）；**perf_all 完整档 25 步 OK**（208.8s，
  含五旅程 e2e + 新 `shell-copresence-shared-e2e` 成员与冻结烟测）。
