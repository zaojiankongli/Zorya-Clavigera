# S-C 设计：object scope 层级化——粒度错配与同谓词打平两类问题（2026-10-09）

- 状态：已实现（[S5] 已回填，2026-10-10；commit `f5d9808`）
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
固化成契约」），所以现状既没被固定也没被修掉。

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
4. E4 的 0.85 阈值是标定的工程值：正例对照固定「一字之差必抓」，
   阈值本身的泛化误差如实记录，不当准确率指标。
5. 36/36 与 false_answer_rate 0.0 是既有 dataset 上的门；粒度类新语义的
   开放域质量仍未验收（与 11.4 总口径一致），真人多日试用不在本片。

## [S5] Verification（实际执行结果）

2026-10-10 实测（机器：本开发机；数字为当轮命令输出）。实现 commit `f5d9808`。

**与设计正文的偏差/修正（全部记录，不静默）：**

1. **引用更正——「上下文格式化」的真实位置**：[S2] 引的 retrieval.py:985/:1009
   实为 `encode_fact_for_embedding` / `encode_query_for_embedding`（**向量面**）。
   按本片自己的「向量面零改动」承诺，诚实限定不落在 embedding 文本，而落在
   真实的模型上下文格式化面：`runtime/context.py::render_memory_fact` 新增可选
   `g` 字段 +（`runtime/runs.py` 调用点按 `granularity_gap(predicate,
   user_text, object)` 逐事实计算）。两个 embedding 编码器字节未动。
2. **探针例替换**：第一类示例「她家那个社区叫什么」在现行解释链不可达谓词
   读数（focus 抽取后残余「家」是内容词，判拒）；强行读通需要为特定问法加
   正则，被 [S2]「不要为户口本加正则」明令禁止——**规则优先于示例**，探针
   换为「她一般住在哪个社区」（走已声明的 `住在哪` 模式 + 社区 marker）。
3. **保守类描述与实况不符，负对照重固定**：「她喜欢什么（多读数打平）」实为
   单读数 (likes, None) 解析，并非打平；「她喜欢什么颜色的饮料」实际由
   legacy_pattern 的 `喜欢什么颜色` 子串命中解析为 (likes, color)，并非 S4.3
   说的拒读。破平不扩大的负对照因此重固定为三层：合成 tie 无 marker 命中仍拒
   （单元级，含跨谓词/多 scope/错误 predicate_ids/带残余四个变体）、无标记
   类目问句不附 scope（集成级 3 条探针）、`_match_predicates` 裸 tie 在无
   问句文本时仍拒（既有顺序无关测试继续固定）。现状行为如实 pin，不美化。
4. **新增必要机制——声明域补齐**：`_parse_query` 对 `predicate_only=True` 且
   `object_scope=None` 的读数补 `infer_object_scope(query, predicate)`（与
   `QueryIntent.from_prototype` 在语义原型路径上的既有行为同构；`infer` 在多
   scope 同现时弃权）。没有它，探针表第四行「她在吃的方面喜欢什么」到不了
   预注册的 (likes, "food")——food 域只有 scope 声明没有 prototype，词法 tie
   不存在。exact-object 读数（`predicate_only=False`）**不动**：「爱喝咖啡不」
   的对象门是等值匹配，附 scope 会把等值语义换成域过滤（实测确认未变）。
5. **GranularityLevel 增加 `label` 字段**（可读中文限定语用），比 [S2] sketch
   的 id/markers 多一个字段；声明表仍封闭、词法、零 SQL。
6. **E4 当场抓出第二处历史近邻**（设计只预言了「她对什么比较敏感」）：
   「她喜欢哪个季节」与 OPEN-P05「她最喜欢哪个季节」ratio 0.93。两条都已
   替换（→「她对哪些东西敏感」「她中意哪个季节」），三元组扫描覆盖
   ALL_HELD_OUT + UNANSWERABLE + CLASSIFIED 全量，带一字之差正例对照
   （0.875 ≥ 0.85 阈值校准）与同三元组真泛化负例对照；检测器自检独立成测
   （M4 变异靶）。本片自己的探针在新测试文件里跑同一套扫描。
7. **LIFE-04 预算回归（真缺陷，集成门抓到并修正）**：`memory.policy`
   （required=True）无条件加长 g 字段说明后，stress 预算档下关键边界断言被
   挤出 memory section（`critical_boundary_retained` 红，5/5→4/5）。修复：
   **g 字段说明随字段走**——仅当本轮渲染事实确有 granularity_gap 时才追加
   该句，无 gap 回合的 policy 文本与旧版字节一致。lifecycle 恢复 5/5。
   教训：required 上下文项的每个字节都参与预算竞争。

**实测门（全部当轮输出）：**

- open cn v1 **36/36** 离线、`eval_all.py` **EVAL_ALL_OK**（13 组件过、
  791 cases 0 failed、4 provider-skip——离线零 Provider 边界未动）；
  C1 contract **582**、quality 15、lifecycle 5/5。
- 全量 pytest **1809 passed / 9 skipped / 3 xfailed**（终测；含新
  `tests/test_object_scope_hierarchy.py` 17 条与升级后的
  `test_query_interpretation.py`）。
- **零 SQL 承诺实证**：`dist/stmt-attribution-sc.json` 与 S-B 的 sb.json
  **逐字节一致**（809/80.9、validate_refs 2.0/轮不变）。
- ruff 0.16.8 全范围绿；HOTPATH_PLAN_OK；DOC_CLAIMS_OK；`perf_all.py --quick`
  PERF_ALL_OK。dataset 未新增 case（36 条原样）；栅栏固定小区级 marker
  （小区/片区/社区）永不进 dataset 文本。壳零改动 → shell build 免跑。
- 变异反打：M1（摘掉 city 级声明→3 条粒度探针红）、M2（带 scope 无条件
  优先→3 条保守对照红）、M3（标注不进出格式化→KeyError 'g' 红）、
  M4（三元组自查退回整句比对→检测器自检红）全部 CAUGHT；`git grep MUTATION`
  无残留。
