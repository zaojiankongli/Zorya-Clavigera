# E6 设计：证据引用注入——记忆事实带可引用的来源引文（2026-10-10）

- 状态：设计-待实现（波次二批 2；完成后回填 [S5]）
- 服务目标：11.9 C3-b 增量遗留「prompt 只注入正文不带引用」；
  plan-review §2.1 E6 行（归 F1，但离线可先行）
- 前置：`render_memory_fact`（runtime/context.py:43）当前只给
  `src: "user"|"unsourced"` 的二值来源标记；`Assertion.source_evidence_id`
  → `evidence_events.content`（用户原话）在库中存在且是
  `append_evidence` 的第一手记录；F-4（`226237e`）已保证步来源 id
  真的是一行证据
- 不做：episode/entity 项的引用（它们不是 assertion，无 evidence 链）；
  改 `memory.policy` 为无条件长文案（LIFE-04 教训）；引文截断的
  tokenizer 精确化（沿用 `estimate_token_cost`）

## [S1] Problem

模型每轮看到 `{"s":"…","p":"…","o":"…","c":0.9,"src":"user","t":"…"}`，
知道事实「有来源」但**看不到来源说了什么**。后果（路线图 2026-10-04
C3-b 增量原文）：模型转述记忆时只能复述抽象化的 s/p/o，不能引用用户
原话；用户问「我什么时候说过这个」时模型没有任何可锚定的原文。检索
侧（retrieval trace、memory.explain）有完整证据链，但那是审计面——
模型上下文里没有。

产品规格（desktop-companion-revival）对记忆的要求是「可追溯」，而
对话层的可追溯意味着：她说「你上次说你喜欢爬山」时，若用户质疑，
她能指出原话。现在她只能说「记录是这么写的」。

## [S2] Design

**一句核心**：`render_memory_fact` 增加可选 `evidence_quote` 参数，
渲染为 `q` 字段；runs.py 装配处对每个入选 assertion 批量查一次
evidence content（单条 SQL、按 id IN），截断到 60 字符内注入。

### 契约细节

1. `render_memory_fact(*, …, evidence_quote: str | None = None)`：
   `q` 字段仅在引文非空时出现（**随字段走**，LIFE-04：required
   policy 行不为不存在的字段付预算）。`src:"unsourced"` 的事实没有
   引文，形状不变——老消费者（评测 fixture、既有测试）零破坏。
2. 截断规则：60 字符硬上限（CJK 一字一符），截断时尾部加 `…`。
   引文是「锚点」不是「全文」——用户要全文走 memory.explain，模型
   只需要足够定位的原话片段。
3. **预算竞争**：`q` 的 token 计入该 assertion 的 ContextItem
   token_cost（本来就按 content 长度估），无新预算类。policy 行的
   `q` 说明文字**条件化**：仅当入选事实中至少一条带 `q` 时，
   policy_fields 追加「字段 q 为来源原话引文（可截断），引用记忆时
   优先以 q 为准」——与 g 字段先例（runs.py:928-933）完全同构。
4. **SQL 面**：装配处新增一次 `SELECT id, content FROM evidence_events
   WHERE id IN :ids`（入选 assertion 的去重 evidence id 列表）。
   入选典型 ≤8 条 → 单查询 ≤8 id。这是**每轮 answer 动作一次**的
   读，非热路径放大（对比：validate_refs 修复合并后 2.0 条/轮）。
   空列表跳过查询（零 SQL）。墓碑/遗忘的 evidence：检索出的
   assertion 是 active 的，其 source_evidence_id 指向的行若被遗忘
   传播，assertion 本身已非 active（0027 传播链）——查不到 content
   时 `q` 缺省，不阻塞渲染。
5. **超时/异常**：引文查询失败（库异常）时静默降级为无 `q` 渲染，
   不让展示性增强拖垮回合（与 episodes/entities 候选查询同级的
   best-effort）。用 try/except 包住，except 里不吞 assertion 本身。

### 测试（预注册）

1. 单元（context.py）：带 `evidence_quote` 渲染出 `q` 字段且 JSON
   可解析；不带则无 `q` 键（形状 pin）；60 字符截断含 `…` 尾；
   policy 条件化由 runs 侧测。
2. runs 装配（新增或扩展 runtime 装配测试）：带 evidence 的
   assertion 入选后，渲染的 fact 行含 `q` 且与 evidence_events.content
   前缀一致；无 evidence 的入选 fact 无 `q`；policy 行在「至少一条
   有 q」时含 q 说明、全无 q 时不含（防 policy 无条件膨胀）。
3. 预算（stress profile）：8 条全带 60 字引文的 fact 仍能入选
   若干条（不因 q 全军覆没）；具体下限预注册：stress(256) 下
   至少 1 条 fact 入选（引文使单条成本上升 ≤~20 token，8 条全废
   才会破这条线，那说明预算公式错了）。
4. 回归 pin：既有评测 fixture 与 C0/C1 数据集对 fact 形状的断言
   全绿（`q` 只增不破坏）。

### 变异反打（≥3）

- M1 渲染层丢 `q`（参数被忽略）→ 单元 1 与装配 2 红；
- M2 policy 行无条件带 q 说明 → 装配 2 的「全无 q 时不含」红；
- M3 引文不截断（60 上限删除）→ 单元 1 截断用例红。

## [S2.6] 预算回归实测与修法（2026-10-10 实现中发现，预注册风险成真）

实现后定向门立刻抓到 LIFE-04 红（`critical_boundary_retained` → dropped）：
stress(175) 档下 base=118，无 q 时 boundary fact 22 tokens、剩 34 → 入选；
带 q 后 fact 29 + policy 因 q 说明 +8 = 37 → 剩 20 → 关键边界被挤掉。
这不是测试过敏，是真实的预算竞争（AGENTS.md「required 上下文项的每个
字节都参与预算竞争」条款的直接体现）。

**修法（预算感知截断）**：引文上限不再固定 60，装配处按「本 fact 入选
后剩余预算」自适应：`budget = max(0, remaining_tokens * 4 - 固定开销)`，
quote 长度 = min(60, budget)。剩余不足以容纳任何引文时该 fact 仍**无 q
入选**（事实本身永远优先于装饰），此时 policy 也不解释 q。这样：

- default(4096)：60 字引文照常（与无回归的期望一致）；
- stress：引文被压短或归零，boundary fact 保持入选；
- 语义不变式：**没有一条 fact 因为引文而被挤出**（预注册为测试）。

引文截断在装配处做（runs.py），render_memory_fact 保持纯函数接收
已截断的 quote；60 上限常量留在 context.py 作为全局硬顶。

## [S3] Verification（计划）

- 定向：`tests/test_context_builder*.py`（render 单元）、runtime 装配
  测试（以 glob 实测定文件名）、`tests/test_memory_retrieval.py`。
- 集成：全量 pytest、`eval_all.py`（C0/C1 对话与检索 profile——
  fact 形状变化可能影响对话评测的期望？预注册：C0 dataset 不断言
  prompt 内文，只断言应答，预期零变化；若有 profile 红，先核对是
  否 dataset 断言了 prompt 形状，如实记录）、ruff、doc_claims、
  `perf_all.py --quick`（新增 1 条 SQL/轮，stmt_attribution 读数
  预期 +1 或不变——若 quick 档无 answer 动作则不变，如实记录）。
- statement 读数：跑 `scripts/perf_all.py --quick` 后查看
  stmt_attribution 是否计入新查询（它在 measure 的组件里）。

## [S4] Limitations / not accepted

1. `q` 是截断引文不是全文；全文检索走 memory.explain（产品既有边界）。
2. 只注入 lexical/vector 检索选中的 assertion（`retrieved` 列表），
   episode/entity 上下文项不带引用（无 evidence 链，硬造是撒谎）。
3. 真实对话效果（模型是否真用 q 引用）需 F1 真模型验证；本片离线
   验证止于「注入形状正确 + 预算纪律成立」，不声称「模型会引用」。
4. 引文查询在装配路径同步执行（每轮一次 IN 查询）；若未来检索量
   上限（limit=8）上调，此处需重估（当前上限下 8 id IN 是索引主键
   扫描，无重估必要）。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。
- 实现与 [S2] 的偏差（如实记录）：固定 60 上限的第一版实现当场被定向门
  抓出 LIFE-04 预算回归（stress 175 下 boundary fact 被 q+policy-q 挤掉，
  stash 对照证明 HEAD 绿），按 [S2].6 预注册风险改**预算感知截断**：
  两遍装配（probe 无引文定入选集 + policy 预占席位 → `_quote_for` 按
  headroom 截断/放弃引文 → 最终 build）。probe 预占 policy 是第二个实测
  发现：不预占时 persona 项在 probe 里虚占 headroom（210 档事实有空间
  却无 q），M4 变异固定。
- 端到端实测（真实 RunController + 真实 SQLite + CapturingModel）：
  「我叫阿策，我喜欢猫」→ 下一轮「我喜欢猫吗」的 system prompt 中
  `{"s":"user","p":"likes","o":"猫",...,"q":"我叫阿策，我喜欢猫"}`；
  无来源事实（`src:"unsourced"`）保持老形状无 q；policy 的 q 说明仅当
  至少一条 q 出场（蜥蜴用例固定）。
- 预算单调性实测（175/185/190/200/210/4096 六档）：fact 全档入选；
  q 在 175 无（空间不足，fact 保留）、185+ 有、4096 全长。
- 变异反打（4 个，全部先红后复原，`git diff | grep -c MUTATION` = 0）：
  M1 渲染层丢 q（3 failed）；M2 policy 无条件解释 q（加强后的蜥蜴
  用例红——第一版空转测试当场重写为「无来源事实在场」形态）；M3 不
  截断（60 上限用例红）；M4 probe 不预占 policy（210 档 q 断言红）。
- 门（全部实际执行）：test_prompt_context + test_cognitive_commit +
  test_memory_retrieval + test_context_budget_eval 142 passed；
  `eval_runtime_memory_lifecycle.py` 5/5（LIFE-04 回绿）；全量 pytest
  **1849 passed / 9 skipped / 3 xfailed**（E7 后 1841 + 8）；
  `eval_all.py` 13 profiles、**827 cases 0 failed**（较 E7 前 +5，含
  本片用例）；ruff 全范围绿（F841 死变量当场清）；doc_claims OK；
  `perf_all.py --quick` OK。协议零改动（纯 Core prompt 装配 +
  cognition store 读法），无漂移可检。
- SQL 面：`evidence_quotes_for` 每轮 answer 动作一次 IN 查询（入选
  ≤8 id、主键索引、墓碑过滤与 explain 同构）；空列表/无来源零 SQL。
  stmt_attribution quick 档绿。
- [S4].3 边界重申：离线验证止于「注入形状 + 预算纪律」，模型是否真用
  q 引用属 F1 真模型验证，本片不声称。
