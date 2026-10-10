# E5 设计：双重否定守卫补上 regard 族——「并不是不重视」不再读成降级（2026-10-10）

- 状态：设计-待实现（本片由集成负责人自审自执，波次二批 1；完成后回填 [S5]）
- 服务目标：11.4 质量债收口（E5）；salience 极性语义「贵方向错误清零」
- 路线图归属：§11.4 round-3/4「声明族」架构的最后一块已知单边漂移；
  plan-review §2.1 E5 行
- 前置：`b11f900`（2026-09-28）已把 `_DOUBLE_NEGATION` 的两个组改为由
  `_NEGATION_HEADS` 与 `_IMPORTANCE_ADJECTIVES` 生成；`test_salience_cues.py`
  的派生测试/正对照/固定清单下限栅栏架构已在位
- 不做：其余 cue 族（retention/boundary/priority）的双重否定穷举（见 [S4].2）；
  子句级守卫粒度（整句 abstain 是既有保守行为）；任何词表扩充

## [S1] Problem

**登记项修正（如实记录）**：plan-review E5 行写「`_DOUBLE_NEGATION` 形容词/
否定前缀仍硬写」，转抄自路线图 2026-09-28 round-3/4 增量尾注。对照代码与
git 历史，该硬写**已闭**：`b11f900`「双重否定守卫改由声明族生成，48 个贵方向
错读清零」，现 `_DOUBLE_NEGATION`（salience.py:196-198）两个组均派生自声明表。
E5 行是陈旧登记——但同一 bug 类在**下一层**仍有一个真实实例：

**守卫只覆盖形容词族，不覆盖 regard 动词族**。`_DOUBLE_NEGATION` 的尾部是
`不{_ADJECTIVE_ALTS}`（重要/要紧/关键），而 `_DEEMPHASIS_CUE`（salience.py:169）
的负极性面同时由形容词**和** regard 动词（重视/看重）生成。本轮实测
（`extract_importance_signal`，输出存档于 [S5]）：

| 输入 | 现读数 | 人读 |
|---|---|---|
| 并不是不重视 | EXPLICIT_DEEMPHASIS | 用户在辩护（「我其实重视」） |
| 这事并不是不重视 | EXPLICIT_DEEMPHASIS | 同上 |
| 我并不是不重视这件事 | EXPLICIT_DEEMPHASIS | 同上 |
| 也不是完全不看重 | EXPLICIT_DEEMPHASIS | 同上 |
| 未必不重视 | EXPLICIT_DEEMPHASIS | 至多不确定，绝非降级 |
| 算不上不看重 | EXPLICIT_DEEMPHASIS | 同上 |
| 不得不重视（同根附带） | EXPLICIT_DEEMPHASIS | 「必须重视」，方向反了 |

即：用户为某事实辩护，系统把它记成**显式降级**——`b11f900` 提交信息里
「贵方向错读」的同一类错误（demoting a fact the user had just defended），
只是换了族。形容词族对应形态（未必不重要/算不上不重要/没那么不要紧）现均
正确 abstain，两族又一次单边漂移——这正是 salience.py:40-46 声明族架构注释
描述的存在理由（"Each family is declared once and BOTH polarities are built
from it"），守卫漏掉了 regard 族的这个极性面。

`不得不重视` 无任何测试/数据集钉住现行为（grep 全仓零命中），修复后改为
abstain，无回归面。

## [S2] Design

一行核心改动，零手写词汇、零新正则类：

```python
_DOUBLE_NEGATION = re.compile(
    rf"{_NEGATION_PREFIX}\s*{_alts(_DOUBLE_NEGATION_FILLERS)}?\s*"
    rf"不{_alts(_IMPORTANCE_ADJECTIVES + _REGARD_VERBS)}"
)
```

- 机制不变：守卫仍是 `_importance_matches` 入口的整句 abstain（salience.py:415-416）；
  双重否定 = 什么都不陈述 → abstain（不是 IMPORTANT）。
- **单否定不会误伤**（安全论证）：模式要求 PREFIX +（filler）? + 字面 `不` +
  族词，即两个独立否定词。`并不重视`/`我不再重视`/`我并不特别重视`/`我并不看重`
  只有一个 `不`（head 内的 不 之后无第二个 不）→ 守卫不命中 → DEEMPHASIS
  维持，既有 pin（ANAPHORIC_DEEMPHASIS、POLARITY_PAIRS 负极）不动。
- filler/heads 族不动；`_alts` 长度排序保证 不是>不 的优先序不变。

测试（全部沿用既有架构，防派生收缩）：

1. 派生：`test_every_negation_head_doubles_with_every_regard_verb` ——
   `_NEGATION_HEADS × _REGARD_VERBS`：`reading(f"{head}不{verb}") is None`
   （与形容词版 :280-293 同构；裸 head 不 的组合「不不重视」按同一规则 abstain）。
2. 正对照（另一方向）：`并不{verb}` == DEEMPHASIS（与 :296-308 同构）——
   没有它，一个「见否定就 abstain」的守卫也能全绿。
3. 固定清单下限 pin（M15 教训：派生参数化随源表缩小会删掉自己的用例）：
   `{"重视","看重"} <= set(_REGARD_VERBS)`，且守卫源里两族都在
   （对 `_DOUBLE_NEGATION.pattern` 断言包含 重视/看重 的转义形式，或以
   真实句 pin——采用真实句：并不是不重视这件事 / 也未必不看重 /
   算不上不重视 / 也不是完全不看重 / 不得不重视 → 全部 None）。
4. `HELD_OUT_DOUBLE_NEGATION` 追加两条自然形态（并不是不重视这件事、
   也不是完全不看重），进入既有 abstain 参数化与计数下限。

预注册读数（实现后 [S5] 复核）：上面表格 7 条全部 → None；单否定对照
（我并不重视这件事/我不再重视/我并不看重/我并不特别重视/这事并不重要）
维持 DEEMPHASIS；形容词双否 4 条（未必不重要/算不上不重要/没那么不要紧/
并不是不重要）维持 None；`test_salience_cues.py` 全绿且总数只增不减
（现基线数实测后记录）。零 SQL、零迁移、零协议、零壳改动。

## [S3] Verification（计划）

- 定向：`test_salience_cues.py` 全文件；salience 消费面回归
  （`extract_importance_signal` 的调用方：encoding/抽取链——跑
  `test_memory_salience*.py`、`test_encoding*.py`（如存在，以 glob 实测为准）
  与 C1 quality/contract 评测：salience contract 16/16 在
  `c1-memory-retrieval-quality` 内）。
- 集成：全量 pytest（基线 1809/9/3 + 本片新增）、`eval_all.py`、ruff 全范围、
  `doc_claims.py`、`perf_all.py --quick`；statement 读数预期逐位不变
  （纯词法正则，无 SQL 面）。
- 变异反打（≥3，逐个红→复原）：M1 守卫退回形容词族（`不{_ADJECTIVE_ALTS}`）
  → regard 派生测试与真实句 pin 红；M2 守卫去掉第二个 `不`（单否定即 abstain）
  → `并不{verb}` 正对照与 ANAPHORIC_DEEMPHASIS 红；M3 从派生测试删掉 regard
  参数化（模拟家族收缩）→ 固定清单下限 pin 红。

## [S4] Limitations / not accepted

1. 守卫是整句 abstain：一句里「双重否定 + 后续真实声明」
   （如「并不是不重要，这事很重要」）整句弃权。这是既有保守行为
   （:311-314 的反向 pin 依赖守卫不误伤），本片不改粒度。
2. retention/boundary/priority 族的双重否定形态（「不是不算大事」类）未穷举
   ——守卫历史上只覆盖形容词面，本片补齐与它同构的 regard 族；其余族是否
   存在同类缺口未系统调查，出现真实错读再立项，不预防性扩面。
3. `不得不重视` 修复后是 abstain 而非 IMPORTANT：「不得不」是情态而非
   用户主动声明的重要度，弃权是诚实方向；不做升级。
4. plan-review E5 行的原始表述（硬写）与实际残余（族覆盖缺口）不一致，
   按代码实况收口并在 [S5]/勾销注记中如实记录——登记项描述过期本身
   就是要修的债的一部分。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。实现为 [S2] 的原样一行守卫改动 +
  `_DOUBLE_NEGATION_FILLERS` 追加 `得`（`不得不X` 情态框的需要，见源码注释；
  扩 filler 只会多 abstain，是便宜方向）。测试新增 31 个用例
  （regard 派生 13×1、正对照 2、固定清单 pin 1、held-out 2 + 计数 67→69）。
- 预注册读数复核（全部命中）：[S1] 表格 7 条全部 → None；单否定对照 5 条
  （我并不重视这件事/我不再重视/我并不看重/我并不特别重视/这事并不重要）
  维持 EXPLICIT_DEEMPHASIS；形容词双否 4 条维持 None。
- 变异反打（3 个，全部先红后复原，复原后 `git diff` 核查零 MUTATION 残留）：
  - M1 守卫退回 `不{_ADJECTIVE_ALTS}` → 29 failed（regard 派生测试 +
    固定清单 pin + held-out 双否全数抓住）；
  - M2 守卫去掉第二个 `不`（单否定即 abstain）→ 19 failed（正对照 +
    ANAPHORIC_DEEMPHASIS + polarity pairs 抓住，与 [S3] 预告的失败面一致）；
  - M3 从 `_REGARD_VERBS` 删掉 `看重`（模拟家族收缩）→ 红：除固定 pin 外，
    held-out `我很看重这件事` 同步抓住（比 [S3] 预期更强的抓面——家族收缩
    连正向读数一起塌，不止守卫面）。
- 门（全部实际执行）：`test_salience_cues.py` 275 passed / 9 skipped /
  3 xfailed（基线 244 → 275，只增不减）；消费面
  （test_memory_encoding / test_memory_retrieval / test_episode_shared_history /
  test_evaluation）369 passed；全量 pytest **1840 passed / 9 skipped /
  3 xfailed**（基线 1809 + 31，对上）；`eval_all.py` 13 profiles PASS、
  822 cases 0 failed；ruff 0.16.8 全范围 All checks passed；
  `doc_claims.py` OK；`perf_all.py --quick` OK（8 步，无回归）。
  协议零改动（git status 仅 salience.py/tests/spec 文档），无漂移可检。
  statement 读数未单列：本片纯词法正则、无 SQL 面，stmt_attribution 步绿。
- 过程坑（如实记录）：定向消费面回归第一次跑出 16 failed，全部集中在
  test_episode_shared_history——stash 对照证明干净 HEAD 同样红，根因是
  从 core/ 传 `../tests` 路径丢 `asyncio_mode`（已知 pytest rootdir 陷阱），
  `-c pyproject.toml` 后 369 全绿。非本片回归。
- [S4].4 落实：plan-review E5 行「硬写」表述已在 [S1] 如实修正为
  「族覆盖缺口」，勾销注记按代码实况写。

