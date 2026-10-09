# S-C 设计：object scope 层级化——粒度错配与同谓词打平两类问题（2026-10-09）

- 状态：设计-未实现（待集成负责人评审；评审通过后按 [S3] 执行并回填 [S5]）
- 服务目标：11.4 质量债收口；离线诚实回答能力（不编造、不误拒、不假装粒度）
- 路线图归属：§11.4「仍未做」——「object scope 层级化（同时修『她住哪个小区』与
  『她喜欢颜色』两类粗粒度/打平问题）」；附带评估 E4「反过拟合自查升级为按
  (subject, predicate, object_scope) 三元组去重」
- 前置：解释链已收口（safety_gate → legacy_pattern → focus_category →
  predicate_lexicon → elliptical_object）；`_match_predicates` 已按
  (predicate, object_scope) 整读数做键（interpretation.py:350，M14 教训：
  不得按 prototype id 做键）；`_unique` 打平保守拒读（interpretation.py:401-418）；
  不许回退的门：open cn v1 36/36、false_answer_rate 0.0（一票否决）、Provider 上界 1
- 不做：开放域 NLU；为特定问句加正则（仓规「不要为户口本加正则」）；
  把「小区→城市」粗粒度匹配固化成契约测试；地名志（gazetteer）式事实分级；
  向量 hard filter 的召回面扩大

## [S1] Problem

**(a) 粒度错配（「她住哪个小区」）**：`_ATTRIBUTE_QUESTIONS` 的
`住在哪|住哪|落脚在哪|落脚|的住址` 模式（retrieval.py:101）命中「住哪」→
lives_in 谓词读法（predicate_only）。资格门对 predicate_only 直接返回 scoped
（retrieval.py:923-924），于是**城市级事实原样通过**：问「哪个小区」得到
「北京」。这不是编造（事实为真）但是**粒度谎言**——回答没有承认所问层级
细于记录层级。路线图明令该问法不进测试（「把粗粒度匹配写进测试会把限制
固化成契约」），所以现状既没被钉住也没被修掉。

**(b) 同谓词打平（「她喜欢颜色」）**：`_match_predicates` 命中两个读数——
(likes, None)（likes-now 覆盖「喜欢」）与 (likes, "color")（color prototype
覆盖「颜色」，retrieval.py:319-325）。覆盖度打平 → `_unique` 保守拒读
（interpretation.py:401-418）→ 转 Provider（预算 ≤1）。键修复后打平**诚实到达**
了拒读，但用户明明说了「颜色」这个已声明 scope 的查询标记
（object_scope.py:115 `query_markers=("颜色",)`）——显式域标记应当能打破平局，
而不是把可读的问题推给 Provider。

**(c) 反过拟合自查漏检（E4）**：`test_held_out_forms_are_absent_from_the_dataset`
（tests/test_query_interpretation.py:189-203）只做**整句精确串**交集比对；
「她对什么比较敏感」与 OPEN-S01 只差一个字即查不出——held-out 声称的
「数据集之外」在同读数近串面前是假的。

## [S2] Design

### 声明模型一：粒度层级（查询侧，静态、封闭、fail-closed）

新静态声明（与 `PREDICATE_PROTOTYPES` 同层的模块级 frozen 表，放
object_scope.py——域与粒度同属「对象语义」家族）：

```python
@dataclass(frozen=True, slots=True)
class GranularityLevel:
    id: str            # 如 "neighborhood" / "city"
    markers: tuple[str, ...]   # 问句与该级事实对象共用的有界词（如 "小区","片区","社区"）

GRANULARITY_LEVELS: dict[str, tuple[GranularityLevel, ...]] = {
    "lives_in": (neighborhood, city),   # 细 → 粗 有序声明
}
```

- 单一声明处、认新级别是加一行（与 `IMPORTANCE_CUES` 家族同构）；未声明
  谓词无粒度语义（现状不变）；不做地名推断——**级别只由声明的 marker 词识别**。
- 解释输出：`Interpretation`/`_Query` 增加可选 `granularity: str | None`
  （查询命中的最细级别 marker）。`_parse_query` 在谓词读法确定后查表一次，
  零 SQL、零 Provider。

### 粒度错配的诚实行为（关键产品语义，预注册）

事实侧**不**新增粒度列、不推断事实级别（gazetteer 是过拟合温床）。规则：

- 查询声明了级别 L，候选事实的 object 文本**含** L 的 marker → 精确粒度，
  照常返回；
- object 不含 L 的 marker → 事实级别未知/更粗 → **仍然返回**（不误拒：
  lives_in 事实是真事实），但结果携带 `granularity_gap=L` 标注；
- 上下文格式化（retrieval.py:985/:1009 的「落脚地/住址」bits 处）把标注
  变成一句诚实限定：「（她只记录到较粗的落脚地，未记录到『小区』级）」——
  模型据此如实回答「我只知道你落脚在北京，没记录小区」。
  **不假装、不编造、也不把真事实藏掉**：与「disabled 语音不假装出声」同一原则。
- 选择「带标注返回」而非 abstain 的理由：abstain 会把一个有真答案（粗粒度）
  的问题推给 Provider，违反「离线档位诚实能力最大化」；false_answer_rate 的
  口径是编造/错误答案，带显式粒度限定的真事实不构成编造（新 held-out 探针
  按此口径预注册断言）。

### 声明模型二：显式域标记破平（打平类）

`_unique`（interpretation.py:401-418）在「拒读」之前加一条**保守破平规则**：

- 打平的读数们谓词相同，且其中**恰有一个**带 object_scope、且该 scope 的
  `query_markers` 在查询文本中显式命中（复用 `applies_to_query` 的既有判定，
  object_scope.py:45-51）→ 选该带 scope 读数；
- 其余一切打平（多 scope 同现、无显式标记、跨谓词）→ 维持拒读，逐字不变。

不改键（仍 (predicate, object_scope)，M14 教训保留）；不新增正则；规则是
`_unique` 内一段可枚举的分支 + 声明表驱动。

### E4：三元组去重自查（同片做——它就是本片两类新探针的防线）

升级 tests/test_query_interpretation.py:189-203：

1. 每条 held-out 问法与每条 dataset case 各自算归一化读数三元组
   `(subject, predicate, object_scope)`（走同一解释入口，不手标）；
2. 同三元组配对内做**字符级近重复检测**：`difflib.SequenceMatcher.ratio() ≥ 0.85`
   （确定性、有界、无第三方依赖；阈值由正例对照标定——「她对什么比较敏感」vs
   OPEN-S01 必须 ≥ 阈值）判红：held-out 与该 dataset case 过近，不算数据集之外；
3. 既有整句交集断言保留（更严的旧规则不放松）；
4. 检测器自检：合成一字之差样本必须被抓（正例对照），同三元组但措辞真正
   不同的既有 held-out 必须通过（负例对照——否则规则等于禁止同读数泛化测试，
   与 open-retrieval-quality 的预注册口径冲突）。

本片的粒度/破平新 held-out 探针全部先过这道升级后的自查。

### 向量面与 SQL 面

- 向量 hard filter、scope 淘汰（retrieval.py:773-774,1216-1233）、
  final selection 语义**零改动**：granularity 只是词法侧标注与格式化限定，
  不进资格门条件（防召回面扩大）；破平发生在解释层，产物仍是既有
  (predicate, object_scope) 读数。
- 零新增 SQL：声明表与标注全在内存；`facts_for_query` 及其上游查询形状不变。
  如实现中发现任何需要查库的路径，视为设计失败退回评审。

### 明确不做

- 事实侧粒度列/迁移（写时标注粒度属独立片：extractor 与存量回填都要动，
  与本片查询侧收口正交）；
- residence 之外的粒度家族（等第二个真实用例出现再声明，防户口本）；
- 把「她住哪个小区→北京」写进 dataset（粗粒度契约化，明令禁止）。

## [S3] Verification（计划）

既有门全绿（逐位引用，不许回退）：open cn v1 **36/36** 离线、
**false_answer_rate 0.0**、Provider 请求上界 **1**；C1 contract 376、
salience contract、`eval_all.py`、全量 pytest（基线 1771）、ruff、`doc_claims.py`。

新增 held-out 探针（自撰、不进 dataset、过升级后的三元组自查，每类 ≥3）：

| 类 | 例（实现时各配「人为什么这么读」一句话） | 期望 |
|---|---|---|
| 粒度-细问粗录 | 她住哪个小区 / 她住在哪个片区 / 她家那个社区叫什么 | lives_in + granularity=neighborhood；城市级事实带 gap 标注返回；格式化文本含诚实限定 |
| 粒度-平级 | 她住在哪个城市 / 她落脚在哪个市 | granularity=city 或 None；事实 object 含市级 marker 时无 gap 标注 |
| 粒度-细问细录 | （夹具事实「阳光小区」）她住哪个小区 | 精确命中，无 gap 标注 |
| 破平-显式域 | 她喜欢颜色 / 她偏爱什么颜色（非 dataset 串）/ 她在吃的方面喜欢什么 | 前两条读 (likes,"color")，第三条读 (likes,"food")——query_markers 显式命中破平 |
| 破平-保守 | 她喜欢什么（无域标记，多读数打平） | 仍拒读（负对照：破平不扩大） |

变异反打（≥3，逐个红→复原）：M1 摘掉粒度声明表（granularity 恒 None）→
粒度类探针红；M2 破平规则改成「带 scope 读数无条件优先」（不看显式标记）→
破平-保守负对照红；M3 gap 标注不进出格式化 → 「诚实限定」断言红；
M4 三元组自查退回整句比对 → 合成一字之差正例对照检出失效。

SQL/性能：`stmt_attribution.py` 一次读数证明逐位不变（本片零 SQL 承诺）；
`explain_hotpaths.py` 不涉及（无查询形状变化，声明记录）。壳零改动 →
shell build 免跑（理由记录）。dataset 不新增 case（粒度问法明令不进 dataset；
破平类若评审认为值得进 dataset，走独立 case 提案流程，本片不做）。

## [S4] Limitations / not accepted

1. 粒度识别是**词法的**：只认声明过的 marker；「她家楼下那个花园属于哪儿」
   之类未声明问法维持现状（拒读或粗答，不由本片假装能力）。
2. 事实级别未知时按「更粗」处理并标注——若事实其实恰是小区级但 object
   文本不含 marker（如「阳光苑」），会被多标一个 gap（保守方向：多一句
   诚实限定，不产生错误答案）。
3. 破平只处理「同谓词、恰一个显式 scope」的最小类；两个 scope 同现
   （「她喜欢什么颜色的饮料」）维持拒读——那是解释歧义，不是本片债务。
4. E4 的 0.85 阈值是标定的工程值：正例对照钉住「一字之差必抓」，
   阈值本身的泛化误差如实记录，不当准确率指标。
5. 36/36 与 false_answer_rate 0.0 是既有 dataset 上的门；粒度类新语义的
   开放域质量仍未验收（与 11.4 总口径一致），真人多日试用不在本片。
