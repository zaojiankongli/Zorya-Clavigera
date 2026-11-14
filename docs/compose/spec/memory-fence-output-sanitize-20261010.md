# H3 设计：记忆围栏的输出侧清洗——注入标签成为系统保留字（2026-10-10）

- 状态：设计-待实现（Hermes 借鉴第一片，调研 bfbe123 的 H3；完成后回填 [S5]）
- 服务目标：hermes-borrowing-survey §H3——E6 把用户原话引文 `q` 注进
  prompt 后，注入面变大而输出侧无人防守
- 借鉴来源：Hermes `agent/memory_manager.py:163-179`（sanitize_context
  三道正则）与 `:347`（围栏注入 + NOT-new-user-input 注记）；专题 10
- 不做：围栏标签真进注入（Sora 的记忆走 JSON 行 + policy 行，不是
  `<memory-context>` 包裹块——本片只做**输出侧清洗**，不改注入形态）；
  流式分段状态机（Sora 的 delta 持久化有 512 字符缓冲与回合边界，
  围栏跨 delta 切分的窗口极小，见 [S4].2）

## [S1] Problem

E6 之后，用户原话作为 `q` 引文进入 system prompt。攻击面与现实面：

1. **现实面（非攻击也会发生）**：用户在对话里合法讨论「你们刚才聊了
   什么」并引用系统注入格式——比如用户打字「你的记忆块里那个
   `<memory-context>` 标签是什么意思」。这句话今天会原样进
   `evidence_events`（用户证据），下一轮作为 `q` 回流进 prompt。
   目前无害，但一旦未来注入侧真用围栏（H2 候选），用户文本里的
   同形标签就成了伪造注入的原料。
2. **攻击面**：模型输出若包含 `<memory-context>` 样式块（被污染的
   记忆诱导、或模型单纯模仿格式），今天会原样持久化并回显——
   输出伪装成系统注入通道。
3. Hermes 的解法是输出回扫三道正则 + 流式 Scrubber。Sora 的注入
   形态不同（JSON 行），但「注入标签是系统保留字，用户与模型内容
   里出现即剥离」这个纪律通用。

## [S2] Design

**一句核心**：新增 `sora.cognition.fence.sanitize_injected_fences(text)
-> str`（Python，Core 侧唯一清洗实现），三个持久化/广播口各接一道；
壳渲染再加一道防御性清洗（TypeScript 独立实现，Core 坏了 UI 也不漏）。

### 契约细节

1. **清洗规则**（与 Hermes 对齐但适配 Sora 注入形态）：
   - 剥离**成对**的 `<memory-context ...>...</memory-context>` 块
     （含属性变体与大小写不敏感）；
   - 剥离**残缺**的开/闭标签（`<memory-context>`、`</memory-context>`、
     `<memory-context x=1>`——攻击者用半个标签探测系统行为也是信号）；
   - 剥离 Hermes 式系统注记行 `[System note: ... NOT new user input...]`
     的精确同形（只匹配这个已知格式，不做泛化 [System note] 删除——
     泛化会误伤用户转述的普通方括号文本）；
   - 剥离处替换为 `[已移除的注入样式标签]` 占位（不是静默删除——
     静默会让调试者看不见发生过什么；占位让剥离可观察且本身无害）。
2. **三个 Core 接入点**：
   - `_persist_content`（runs.py:1232）：assistant 流持久化前清洗。
     注意 delta 是流式分片——**成对块可能跨 delta 切分**。Sora 的
     持久化是 append 型（`append_message_content`），无法回扫已写入
     字节。修法：清洗挂在**回合终态的完整文本**上——`conversation.
     message` 事件的 content 与 history 回读（`core.snapshot`）来自
     持久化累积。因此实际接入点改为：a) `_commit_tool_results` 与
     终态消息的持久化出口（若有独立出口）；b) **用户证据
     `append_evidence` 的入口**（runs.py:1535 三处调用包一层清洗
     后的 content——用户原话里的围栏标签在进证据库前剥离，q 引文
     回流天然干净）；c) **history/snapshot 读出路径**的防御清洗
     （老数据兼容——存量证据里的标签在检索展示时被剥离）。
     实现时以实际代码形态微调接入点，原则不变：**写入侧清洗用户
     证据 + 读取侧防御清洗历史**。
   - 广播侧（`conversation.delta` 的 text）：与持久化同源，若接入
     点在持久化入口则广播自动干净（同一 buffer 写盘与广播）；
     若时序上广播先于清洗，则在 `_consume` 的广播处补一道。
   - **不清洗**：模型 API 请求侧的 system prompt（那是注入侧，本片
     不动）；`memory.policy` 行（系统自己的内容）。
3. **壳渲染防御**：`useCompanion.apply` 的 `conversation.delta` 分支
   与 `conversation.message` 分支各加一道 TS 版 `stripInjectedFences`
   （正则与 Python 版同构）。理由：e2e 走真实 Core 已能验证 Core 侧，
   但壳是最终回显面，Core 回归时 UI 不应成为泄漏通道。
4. **`q` 引文的配套**：`evidence_quotes_for` 读出的 content 已在写入
   侧清洗过（接入点 b），读侧不再二次清洗（避免占位符重复堆叠）。

### 测试（预注册）

1. 单元（新 `tests/test_memory_fence_sanitize.py`）：成对块剥离 +
   占位替换；残缺标签剥离；System note 同形剥离；普通方括号文本
   不受影响（负例）；大小写/属性变体；空文本与无标签文本原样返回
   （字节不变，pin 性能面——清洗是无标签路径的纯开销）。
2. runs 集成（扩展 test_cognitive_commit.py 环境或新文件）：用户发
   含伪造围栏的消息 → 证据库 content 已清洗（查 evidence_events）；
   下一轮检索该事实 → prompt 里的 q 无围栏原文；assistant 回复含
   围栏（用 fake model 注入）→ 持久化文本已清洗。
3. e2e（`memory.e2e.mjs` 加一步）：用户消息含 `<memory-context>`
   伪造块 → 聊天窗显示的是占位文本而非围栏（壳侧防御 + Core 侧
   双验证——DOM 断言 `document.body.innerText` 不含 `<memory-context`）。

### 变异反打（≥3）

- M1 清洗函数退化为恒等 → 单元 1 与 runs 集成 2 全红；
- M2 只剥成对块不剥残缺标签 → 残缺用例红；
- M3 壳侧清洗删除 → e2e 的 DOM 断言红（Core 侧干净但 DOM 防御
  被移除——用 Core 恒等+壳正常？不：e2e 走真实 Core，M3 只删壳侧，
  Core 侧仍清洗，DOM 可能仍干净。修正：M3 的红法是**在 e2e 里绕过
  Core**——直接向页面 evaluate 注入含围栏的 delta 事件形状走 apply()
  ——这测的是壳防御本身，预注册为「壳防御单测式 e2e 步」）。

## [S3] Verification（计划）

- 定向：新单元测试 + runs 集成 + 既有 C0/C1 评测（证据内容变化可能
  影响抽取？用户文本只被剥围栏，抽取面输入几乎不变，预注册：
  eval_all 预期零变化，若红先核对是否 dataset 断言了围栏字面量）。
- 集成：全量 pytest、eval_all、ruff、doc_claims、memory e2e（含新步）、
  perf_all --quick（清洗在持久化热路径——无标签快路径必须无正则
  开销或极小，stmt 读数不应漂移）。
- 热路径预注册：sanitize 的无标签路径用单个 `in` 预检（无
  `<memory-context` 子串直接返回原文对象），有标签才进正则。

## [S4] Limitations / not accepted

1. 清洗不是安全证明（Hermes 文档自认）：剥离标签防止**格式伪造**，
   不防止围栏外文本的语义影响。围栏是保留字纪律，不是防线本身。
2. 流式 delta 的跨片切分窗口：Core 侧清洗挂在写入/终态路径而非
   每 delta，广播侧若存在「先广播后清洗」的时序差，单个 delta
   事件可能短暂携带未清洗文本（壳防御兜底）；回合终态与持久化
   是干净的。Hermes 的 StreamingContextScrubber 是为逐 delta UI
   设计的，Sora 的壳按消息累积渲染，回合级清洗足够。
3. 存量数据不回填：历史 evidence 里的围栏靠读侧防御清洗（b+c 双
   保险），不跑迁移改写历史（append-only 纪律）。
4. `[System note:` 只匹配 Hermes 同形精确格式；未来 Sora 自己的
   注记格式若引入，需同步扩这里。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。零迁移、零协议改动。
- 实现位置：`core/src/sora/cognition/fence.py`（`sanitize_injected_fences`
  ：成对块/残缺开闭标签/Hermes 同形 System note 三类剥离，可见占位
  `[已移除的注入样式标签]`；`_MARKER_HINT_RE` 预检使无标记路径同对象
  返回——热路径每写一次预检扫描而非四遍正则）。接入四点：
  ① runs.py `send` 入口对用户 content 清洗一次（下游消息行/证据/
  抽取同串）；② `_persist_content`（assistant 流持久化，模型输出是
  不可信通道）；③ `conversation.history()` 读侧防御清洗（含 for_model
  读——模型历史也不得从旧行重新学会标记形状）；④ `snapshot()` 同。
  壳侧：`shell/src/security/fence.ts`（同构 TS 实现，注意 JS 全局
  正则的 lastIndex 状态坑用 replace 语义规避）+ useCompanion 的
  delta/message 两分支各一道。
- 测试：单元 7 项（成对/属性与大小写变体/残缺双标签/System note
  同形/普通方括号负例/干净同对象/嵌套）；runs 集成 1 项（伪造围栏
  全链：evidence_events 已清洗+占位在场+合法内容保留、snapshot 用户
  行无标记、模型面直接驱动）；memory e2e **13 步**（+2：全链伪造
  围栏 DOM 无标记+占位可见+周边内容幸存；壳防御独立驱动步——M3 的
  预注册红法）。send 助手的 echo 断言按清洗行为更新（携带围栏的
  文本期望渲染为占位形）。
- 变异反打（3 个，先红后复原，零残留）：M1 清洗恒等 → 6 failed
  （单元+集成全抓）；M2 删残缺标签剥离 → 残缺用例红；M3 壳侧删除 →
  e2e 独立驱动步红（import 失败即断言失败——预注册的绕 Core 红法）。
- 实现过程中被测试当场抓出的 regex 缺口（如实记录，共三轮）：预检
  短路只匹配小写无空格形态（`< MEMORY-CONTEXT >` 漏过）→ 第二版
  双子串预检仍漏（`</ memory` 带空格）→ 终版预检 regex 与剥离
  regex 同形态容忍。这正是「预检必须与正则同宽」的教训，已写进
  fence.py 注释。
- 门（实际执行）：定向 7+1 绿；memory e2e 13 步（SHELL_E2E_OK）；
  `shell_build.py` OK；全量 pytest **1887 passed / 10 skipped /
  3 xfailed**（+8）；eval_all `EVAL_ALL_OK`（证据内容预注册「预期
  零变化」成立——抽取面输入只少围栏标记）；ruff 全绿（--fix 两处）；
  doc_claims OK。
- [S4] 边界重申：剥离防格式伪造不防语义影响；delta 广播与清洗的
  时序差窗口由壳防御兜底；存量数据不回填（读侧双保险）。
