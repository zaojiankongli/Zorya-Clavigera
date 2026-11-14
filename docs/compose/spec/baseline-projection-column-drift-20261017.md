---
feature: baseline-projection-column-drift
status: implemented; verification recorded in §5
updated: 2026-10-17
baseline: 7d22e07
implementation-state: fixed 2026-10-17; full-suite reading in §5
---

# 冻结基线读错列：`revision` 读成了 `salience_basis`

## 1. 这一片修的是什么

未提交工作树里，`0051_assertion_revision`（`assertion-revision-index-20261016.md`）
给 `Assertion` dataclass 追加了尾部字段 `revision`，并把每个构造点补上该列。
四个构造点里三个是对的，第四个读错了列：

```python
SELECT a.id, a.subject, a.predicate, a.object, a.confidence,
       a.status, a.source_evidence_id, a.created_at, a.updated_at,
       sal.level AS importance_level, sal.basis AS salience_basis,   -- index 10
       a.revision                                                     -- index 11
...
    importance_level=int(r[9]),
    revision=int(r[10]),        # ← 读到的是 'explicit_boundary'
```

`int('explicit_boundary')` 抛 `ValueError`。这条读路径是
`critical_baseline_assertions()`，它的三个调用方分别在
`runtime/contributors.py:183`、`runtime/runs.py:1080`、`runtime/runs.py:2035` ——
**每一轮装配 prompt 都会经过**。运行时的 fail-soft 把认知失败吞成 unavailable
事件（设计如此：用户回合不被认知失败拖垮），于是异常没有冒到任何一处日志，
症状在三层之外表现为「基线层整层消失」。

**这不是本片作者写的代码，是本片接手时的既有红**。它在上一片自己的
Verification 表里被记为 `2710 passed / 9 skipped / 3 xfailed / 0 failed`
（`assertion-revision-index-20261016.md` §4 V3），但当前工作树实跑到的是
**9 failed / 2701 passed**。两条读数不可能同时为真，所以本片的第一件事是
把差异固定住，而不是继续往上叠功能。

修后全量为 **2716 passed / 0 failed**：2710（上一片声称的绿）+ 6（本片新增的
用例：`test_critical_baseline` 1 条 + `test_assertion_row_projection` 5 条）
= 2716。上一片 §4 V3 的**数字本身**因此被本片读数为真，它缺的只是
「那条读路径在它的工作树里其实已经坏了」——`0 failed` 与 `9 failed` 的差别，
不是计数口径的差别。

## 2. 为什么 lint 和上一片都看不见

- **lint 看不见**：`sal.basis AS salience_basis` 与 `revision=int(r[10])` 各自都是
  合法 Python，错的是**两列之间的位置关系**。
- **上一片看不见**：它在 `retrieval.py::_COLUMNS` 抓到过同一类问题并修了
  （§4.1 第 3 条），但那处的消费方式是 `Assertion(**values)` —— 按**列名**绑定，
  追加字段天然安全。`critical_baseline_assertions` 是**按下标**逐个构造，
  两边的列表各写各的，没有任何东西强制它们对齐。
- **既有测试只报症状**：`test_critical_baseline.py` 确实红了 6 条，但断言写的是
  `assert "长期记忆基线" in system, "frame line missing"` 和
  `assert len(fact_lines) == 1`——它们描述的是**渲染结果**，距离「哪个下标读错」
  有三层。唯一直接暴露下标的是 `test_cap_eight_latest_first` 的
  `ValueError: invalid literal for int()`，而它藏在 traceback 里，不在 summary 里。

## 3. 修法

只改一处：`store.py::critical_baseline_assertions` 的 `revision=int(r[10])`
→ `int(r[11])`，并给该列加上与 `list_active_assertions` 一致的显式别名
`a.revision AS revision`（让「列名 → 绑定名」在两侧同形，便于 §4 的门判读）。

**没有**改成 `Assertion(**values)` 那种按名绑定：该函数的 SELECT 混着
`sal.basis`（不是 `Assertion` 字段）与 `sal.level AS importance_level`，
改成按名绑定要先重写投影与消费两侧，属于本片范围之外的重构。改为**加门**
（§4）而不是**改风格**，理由见下一节。

## 4. 加的门：投影列名必须与读取关键字对齐

`tests/test_assertion_row_projection.py` 扫 `store.py`，对每个「用手写下标读行」
的函数做三件事：

1. 从该函数里最长的 SQL 字面量解析出 `SELECT` 投影，按**括号深度 0 的逗号**切列
   （所以 `COALESCE(sal.level, 0)` 算一列）；
2. 收集所有 `keyword=int(r[i])` / `keyword=r[i]` 形式的下标读；
3. 断言**第 i 列绑定的名字（别名优先，否则取最后一段标识符）等于 keyword**。

第 3 条是这道门的关键，也是它**第一版写错**的地方：第一版只断言
`i < 列数`（越界检查），我拿真实缺陷做变异（`r[11]` → `r[10]`）时它**照样绿**
——因为 `r[10]` 在 12 列的投影里**没有越界**，只是读错了列。这正是本片要防的
那一个 bug，门却放它过去。改成「按列名比对」后同一个变异转红：

```text
store.py:708: revision=r[10] but column 10 is 'sal.basis AS salience_basis'
              (binds 'salience_basis').
```

**变异反打（本片实做，非推断）**：

| # | 变异 | 目标门 | 结果 |
|---|---|---|---|
| M1 | `critical_baseline_assertions` 的 `r[11]` 还原成 `r[10]`（真实缺陷原样） | 新门 | **红**（上面那条消息） |
| M2 | `list_active_assertions` 的 `importance_level=int(r[9])` → `r[8]` | 新门 | **红**（`r[8] but column 8 is 'a.updated_at'`） |

M2 落在**另一个**函数上，用来证明这道门不是只对 M1 那一行过拟合；
两处变异改完都还原，`git diff` 证明零残留。

门自带两条**正/负对照**（防「门永远绿」这一失败方式，仓规 §6.104 同类纪律）：
`test_the_guard_rejects_the_original_bug` 直接喂进原缺陷的投影+读，必须报错；
`test_the_guard_accepts_the_shipped_projection` 喂修好的那一对，必须干净。
另有 `test_binding_names_follow_the_alias_not_the_source_column` 与
`test_projection_splitting_ignores_commas_inside_calls` 固定解析器本身
（别名优先、括号内逗号不算分列）——否则「门绿」可能只是解析器把投影切错了。

**边界（诚实记录）**：这道门只看 `store.py` 里**同时**满足「函数内有下标读」
且「函数内有 SELECT」的函数。改用 `Assertion(**values)` 或
`_assertion_from_row` 的路径不在范围内——那两处本来就按名绑定，追加字段
不会错列。将来若有别的文件出现同样的手写下标，需要把扫描根扩过去，
这是一行 `STORE` 常量的改动，不是重写。

## 5. Verification

| # | 命令（`core/` 下） | 结果 |
|---|---|---|
| V1 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_critical_baseline.py` | **PASS** 10 passed（修前 6 failed / 3 passed） |
| V2 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_assertion_row_projection.py` | **PASS** 5 passed |
| V3 | 变异 M1 / M2（见 §4 表） | **红**，两条都捕获；已还原 |
| V4 | 认知面定向回归（`test_assertion_revision` + `test_critical_baseline` + `test_assertion_row_projection` + `test_embedding_outbox` + `test_candidate_scope` + `test_memory_retrieval` + `test_query_interpretation`） | **PASS** 200 passed in 99.07s |
| V5 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_evaluation.py::test_eval_all_memory_quality_reports_stable_temporal_case_and_metrics` | **PASS** 1 passed in 66.71s（修前该用例在本目录下红：`vector_rerank` 5 个用例只 1 个过） |
| V6 | `uv run ruff check src ../tests scripts ../scripts` | **PASS** All checks passed!（ruff 0.16.8 == `uv.lock`） |
| V6b | `uv run python -W error::SyntaxWarning -c "import ast; ast.parse(open('scripts/perf_baseline.py').read())"` | **PASS** clean（修前报 `invalid escape sequence '\S'`，见 §6）；全仓扫描 TOTAL 0 |
| V6c | `... ../tests/test_temp_root.py ../tests/test_perf_hotpaths.py` | **PASS** 32 passed（含触发该警告的 `ast.parse` 门） |
| V7 | 全量 `uv run python -m pytest -c pyproject.toml -q` | **PASS** 2716 passed / 9 skipped / 3 xfailed / 0 failed（960.08s；2716+9+3 = 2728 = `--collect-only` 的收集数）。修前同一命令为 **9 failed / 2701 passed**：`test_critical_baseline` 6 条、`test_evaluation` 1 条、`test_runtime_memory_lifecycle_eval` 1 条，加 1 条由前一条连带（9 条全部落在同一条读路径上） |

**V5 的因果链**（否则「修一处红了九处又好」会被误读成巧合）：上一片的
`vector_eval.py` 改动把种子行的 `source_revision` 从写死的 `0` 换成了
`assertion.revision`——方向是对的（否则评测会系统性测自己的过期判定），
但**它依赖 `revision` 真的读得对**。`critical_baseline_assertions` 抛异常后
该字段的读取本身是坏的，于是评测量到的不是检索质量，是自己的读取失败：
`retrieval_stages.vector_rerank.cases == 5` 而 `passed == 1`。
本片修好读取后同一用例单独跑绿。

## 6. 顺手清掉的一处（同一次全量跑暴露的警告）

`core/scripts/perf_baseline.py:21` 的 docstring 里写了
`%LOCALAPPDATA%\Sora`，而该 docstring 不是 raw string，于是 `\S` 是
**无效转义序列**。今天它还能用（CPython 把未知转义按字面保留），但在
`-W error::SyntaxWarning` 下它会直接变红，且**已经**在每次全量跑里印一条
`SyntaxWarning: invalid escape sequence '\S'`——`test_temp_root.py` 会
`ast.parse` 这批脚本，所以这条警告是被**门自己**触发的噪声。

修法：只把 docstring 加 `r` 前缀（`r"""`），不碰任何一行代码。
全仓扫描（`src`/`scripts`/`../scripts`/`../tests`/`../shell`，排除
`.venv`/`node_modules`/`dist`）确认**其余为 0**。

## 7. 未验收（本片**不**证明什么）

- **不证明上一片（`0051`）的其余结论**。本片只修它的一个读列缺陷；
  `assertion-revision-index-20261016.md` §5 列出的「不证明真实语义检索质量、
  不证明开放域重要度、不证明真实 provider profile、不关闭 §11.4」**逐条不变**。
- **不证明这条路径在真实模型下的表现**。V1–V5 全部走 scripted/mock 与固定
  fixture；「基线事实是否真的让回复更守边界」属 F1（真模型），本片不声称。
- **不证明其他手写下标点已经全部安全**。§4 的边界说明了扫描范围；
  本片只保证 `store.py` 内同时含下标读与 SELECT 的函数对齐。
- **没有修**「fail-soft 把认知失败吞成 unavailable」这个让缺陷潜伏三层的机制
  本身——它是**有意设计**（用户回合不被认知失败拖垮），本片只把缺陷本身消掉，
  不改变该策略。是否要给这类吞点加一条可观测的计数器是另一个议题，本片不立项。
