# 分类模型层（System One）调研与端口设计（2026-10-11）

状态：调研完成；**端口与 C2 接线已实现（2026-10-11 本批）**——
`ports/decision.py` + `_rewrite_query` 兜底 + app 装配 + PROVIDER_STATUS
`decision` 位 + Rust 白名单 18 项；C3/C4 接线按实测需要触发
触发来源：用户方向指示（2026-10-11）——「分类或意图识别可以优化，支持
引入像 JEFF 这种 System One 模型；Cloudflare 也发布了三款」。

## 0. 事实更正（调研先行，命名必须固定准）

- **没有叫 "JEFF" 的模型**。用户所指是 **Jev**——Typesafe AI 于
  2026-10-09 发布，自称**第一款 "System One Model"**（命名出自 Kahneman
  《思考，快与慢》的 System 1/System 2；System 2 = 慢速推理的 chat LLM，
  System One = 快速、校准、输出结构化决策的模型品类）。
  来源：https://typesafe.ai/blog/introducing-system-one-models-and-jev
- **Cloudflare 的三款**（用户所说「三款 System One 模型」）：**Clef**
  （27B 多模态）/ **Clef-flash**（9B）/ **Clef-omni**（30B MoE，2026-10-09）。
  Cloudflare 自称 **decision models**，不用 Kahneman 叙事，但 API 实现
  「System One API」且官方声明 fully Jev-API compatible——事实上的同类。
  来源：https://blog.cloudflare.com/clef-decision-models/ 、
  https://blog.cloudflare.com/clef-faster-cheaper-multimodal/
- **API 形态**（与 chat LLM 的本质区别）：请求 = `state`（文本/JSON/图像）
  + **类型化 questions**（choice/route/score/noul）；响应 = 每个选项的
  **校准概率**，不生成自由文本。不是 openai-compatible chat，不是
  function calling。
- **关键可用性事实**：Clef 与 Clef-flash 权重开放（HuggingFace
  `cloudflare/clef*`，Apache 2.0；omni 许可证未明示，引用前核对）——
  **可自托管**，这与 Sora 本地优先纪律兼容；Jev 仅 API early access、
  闭源。延迟量级：Clef-flash p50 38.8ms；Jev 宣称 70–500ms。无 GGUF。
- 未查到（如实声明）：Jev 参数量；Jev 许可证；Clef-omni 许可证条款。

## 1. Sora 的分类面盘点（哪些地方今天在「分类/判别」）

| # | 面 | 现实现 | 规则/模型 | System One 适配度 |
|---|---|---|---|---|
| C1 | 问句安全门 | `query_safety.py` 规则注册表 | 纯规则 | 低——封闭集合，规则即正义 |
| C2 | 问句意图（可答性/时间域/谓语） | `query_intent.py` 词元+原型匹配；`interpretation.py` 解释器注册表 | 纯规则+离线 embedding 原型 | **高**——`QueryIntentSource` 枚举里 `"provider"` 已预留、无生产产生者 |
| C3 | 元认知三择（answer/clarify/abstain） | `Metacognition.assess`：hit_count+top_confidence 阈值 | 纯阈值 | **高**——本质是 calibrated choice |
| C4 | 重要性/边界抽取 | `salience.py` 重要性线索表（正则族+否定守卫） | 纯规则 | 中——有失败模式（长尾措辞），但「只能显式声明」是**产品价值观**（见 §3 判定） |
| C5 | 断言抽取 | `encoding.py` 手写模式 | 纯规则 | 中——held-out 已有近重复自查门 |
| C6 | 情绪评佈权重 | `emotion.py`（未核查） | 规则 | 低——慢变量，不急 |
| C7 | 目标达成判定（step_outcome） | `step_outcome.py`（未核查） | — | 中——goals-judge 同构（Hermes 21 篇） |

## 2. Hermes 的答案（21 篇精读，为什么「没有意图分类模型」是刻意的）

Hermes 四层：**确定性前置路由（is_command，零成本）→ slash 注册表分发
（声明式数据）→ LLM 原生自决（工具调用即开放式意图）→ 辅助模型兜底
（clarify/goals-judge）**。信条：**能确定性判定的，绝不交给模型**。理由：
①意图枚举是有损中间表示；②分类错一次全链路错且不可恢复；③90% 操作类
交互本可确定性判定。唯一的「自然语言→命令」改写（restart gateway）窄到
三条全匹配正则——高危自指操作必须走确定性旁路。

`auxiliary_client` 的形状值得抄：**统一解析链 + 按任务覆盖**
（`auxiliary.<task>.<provider|model>`）——所有旁路任务回答同一个问题
「我该用哪个模型」，不各写各的 fallback。

**Sora 对照判定**：Sora 已经是这个形状——C1/C2 的规则层=第①层，
`Metacognition`=第④层的雏形，主模型工具调用=第③层（工具注册表已 Hermes
化）。Sora 与 Hermes 的差异在**产品语义**：Sora 的分类面（C2/C3/C4）
都是**中文口语的模糊判别**，规则表永远追不完长尾——这正是 System One
模型的靶区（校准概率输出 vs 规则的二值判定）。因此 Sora 的方向不是
Hermes 的「拒绝分类模型」，而是**第三条路：规则优先、模型兜底、
模型缺位时规则即全部**（fail-soft to rules）。

## 3. 设计：DecisionModel 端口（端口先行，接线待配置）

### 3.1 形状

```python
# core/src/sora/ports/decision.py（新）
class DecisionQuestion(TypedDict, total=False):
    kind: Literal["choice", "score"]     # 对齐 System One API 的类型
    question: str                         # 自然语言问题（中文）
    options: list[str]                    # choice 的封闭选项集
    description: str                      # 选项语义说明（给模型看）

class DecisionModel(Protocol):
    """Fast calibrated classifier for bounded questions (System One).

    System 2 (ConversationModel) 生成回复；System One 在旁路做毫秒级
    校准判定。返回与选项同序的概率列表；缺位实现返回 None 表示
    「本问无可用的判定者」，调用方回落规则——概率不是必须的。
    """
    async def decide(
        self, state: str, questions: list[DecisionQuestion]
    ) -> list[list[float]] | None: ...

class DisabledDecision: ...   # decide 恒 None（零 Provider 默认）
class ClefDecision: ...       # Workers AI REST：state+questions→probs
                               # （SORA_CLEF_ACCOUNT/API_TOKEN 配置后启用）
```

- 配置：`SORA_DECISION_PROFILE` = `disabled`（默认）/`clef-flash` …，
  走既有 provider-env 白名单注入（DPAPI 加密后写入磁盘同 SORA_OPENAI_API_KEY）。
- **密钥纪律沿用**：token 不进 URL/日志；provider-env.json 白名单加
  `SORA_CLEF_*`。
- `decide` 的调用点都包在「规则已给高置信答案就跳过」的外层里——
  System One 只接规则打不动的那部分长尾（Hermes 21 篇第①层优先原则）。

### 3.2 三条先行接线（每条都是「规则优先、模型兜底」）

1. **C2 查询意图**：`_rewrite_query` 的词元/原型未命中且
   `query_needs_semantic_rewrite` 为真时，问 System One
   「这句话在问什么类型的记忆事实」（choice：当前/最早/任何 × 谓语类），
   产生 `QueryIntent(source="provider")`——枚举已预留，置信度可校准。
   规则命中（绝大多数）不花钱不延迟。
2. **C3 元认知三择**：`assess` 的 medium 带（阈值模糊区）问 System One
   「检索到的记忆足以回答这个问题吗」（choice：足够/不足/无关）。
   low/high 带是明确的，不问。
3. **C4 重要性线索**（最低优先，产品语义约束下只做**辅助**）：
   线索表未命中但句式可疑时问「用户是否在声明重要边界」。**输出只
   进 `importance_basis='provider_assisted'` 的新 basis，不冒充
   explicit_boundary**——「只能显式声明」的产品价值观不破：模型辅助
   的判断要有不同的认识论标签，抽取器的 held-out 近重复门照常适用。

### 3.3 不接的面

- C1 安全门：封闭集合，规则即正义（Hermes 同判）。
- C5 断言抽取主体：结构化抽取的确定性是记忆系统的地基，模型参与
  只会让 evidence 链条失去可解释性；长尾由 held-out 门推进规则表。
- 工具选择：模型原生自决（第③层），不前置分类。

### 3.4 验收样式（实现切片时）

- 端口单测：DisabledDecision 恒 None；ClefDecision 的请求/响应
  形状对齐官方 API（mock 传输）；密钥不进日志有断言。
- 每条接线一条「规则命中不调模型」断言（计数器 fake）。
- 每条接线一条「模型缺位时行为与现状逐字节一致」断言（回落的
  诚实性——这是零 Provider 纪律的验收形态）。
- C4 的 provider_assisted basis 进 salience 契约测试的枚举断言。
- eval：C0/C1 全量过（规则路径不动，读数不降）。

## 4. 存储扩展点 posture（用户已定，记录在案）

- **向量检索**：现状 SQLite + sqlite-vec（可选启用）。**Milvus 仅留
  扩展位，不预建**——单机伴侣的数据规模（万级断言）远不需要分布式
  向量库；扩展缝 = `store/vector.py` 的加载逻辑已经隔离在单文件，
  真要换时以 `EmbeddingClient`/检索 SQL 为界整体替换，不动调用方。
- **对象存储**：现状 `store/objects.py` LocalObjectStore（本地目录 +
  DPAPI/密码加密类）。**rustfs（MinIO 同类）仅在需求出现时评估**——
  扩展缝 = ObjectStore 的 put/get 接口已是唯一入口，加 S3 兼容实现
  是加一个类，不是改架构。**结论：两个都不立项，缝已天然存在
  （端口化隔离），预建实现是负资产。**

## 5. 工具粒度与「实践经验文档化」（Hermes 借鉴的最后一个主题）

用户洞察：Hermes 工具封装是**最小颗粒度**且封装有道理；实践经验
「换个人来执行也会写成文档/skill 传给另一个人」。对照判定：

- **已等价**（05fa5a9 工具注册表切片已闭）：声明即注册、存在/可见/
  执行三层分离、check_fn TTL 探针、args/runtime 结构隔离、toolset
  纯数据分组。Sora 内置三工具（notify/open_link/save_note）粒度核对：
  每个工具=一个动词+最小参数面，无复合工具——粒度纪律已对齐。
- **最小颗粒度的判据**（从 Hermes 07 篇提炼，供未来加工具时自查）：
  ①一个工具只做一件事（分开都不独立才合并）；②参数面=模型必须
  提供的全部、runtime 注入的零暴露；③后果分级（IDEMPOTENT vs
  MUTATING）显式声明——Sora 的 risk: low/medium/high +
  requires_approval 已同构。
- **经验→文档→skill 的闭环**：Sora 的对应物**不是**模型自写技能文件
  （调研已判「明确不学」——伴侣的成长走 reflection 证据链）。Sora 的
  对应物是：reflection（带证据的成长结论，已有）+ 切片文档
  （docs/compose/spec/*.md，工程经验的事实库，已有）。step→reflection
  的候选证据接线也已在（`step_outcome.make_step_success_observer`，
  产物 lineage → 一次性候选），闭环缺的只剩「reflection 结论回写
  提示词面」一段，属 C3 域，不因本片重排。

## 6. 实现记录（2026-10-11 本批，[S2]–[S4]）

按用户裁定「逐项出计划组装进来，有必要才做」执行的最小集：

- **做了**：`ports/decision.py`（DecisionModel Protocol / DisabledDecision /
  ClefDecision / build_decision；settings 解析 env>provider-env，密钥只进
  Authorization 头）；C2 接线（`_rewrite_query` 结构重排：安全门 → 词法
  gate → embedding 原型 → **decision 兜底**；provider intent 用原型
  canonical 文本，不携带原始问句——`retrieval_query()` 的契约对 provider
  源同样成立）；`_DECISION_REWRITE_MIN_PROB=0.6`（弱猜测不缩窄候选集）；
  `QueryIntentSource="provider"` 首次有了生产产生者；app.py 装配；
  PROVIDER_STATUS 加 `decision` 位；Rust PROVIDER_ENV_ALLOWLIST 14→18。
- **没做（记录触发条件）**：C3 元认知三择接线（等 C2 实测证明分类质量
  值得）；C4 provider_assisted basis（等 salience 长尾实测缺口）；Clef
  真实 API 冒烟（等用户配 token；适配器形状按公开文档实现，响应解析
  宽容多形态、解不出返回 None 不猜）。
- 一个实现自由度：`_rewrite_query` 原逻辑 embedding 缺位时直接 return
  None（vector gate 短路一切）；重排后 decision 兜底在 embedding 缺位时
  **也可达**——这是有意的（System One 不依赖 embedding，纯文本分类），
  测试 `test_provider_intent_produced_with_prototype_canonical` 在
  vector_mode="disabled" 下驱动即证明此路径。
- Verification：`tests/test_decision_model.py` 14 用例（Disabled 恒 None/
  缺 token 不启用/请求形状+token 不进 URL/响应两形态+解不出不猜/HTTP
  失败回落/规则命中零调用/缺位与现状逐字节一致=rewrite None/低概率拒绝/
  provider intent 产生且 canonical 为原型文本/none 选项阻断/time_scope
  公开复用）；test_provider_status 固定住值更新；定向 55 passed；全量
  **1910/10/3** exit 0；ruff 全绿；`cargo check` 过（白名单 18 项）。
