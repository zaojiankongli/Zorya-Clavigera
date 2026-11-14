# S-B 设计：validate_refs 事务内成员级合并——3.0 条/轮的最大单点收口（2026-10-09）

- 状态：已实现（[S5] 已回填，2026-10-10；commit `f9c1c0c`）
- 服务目标：AI 回合 SQL 成本收口（性能债，不改任何语义）
- 路线图归属：§11.4「仍未做」多轮重申——「`validate_refs` 跨 owner 合并
  （3.0 条/轮，现为最大单点）」，且明记「刻意排在解释层切片之后」（已收口，轮到本片）
- 前置：66.3 条/轮基线（2026-09-28，handoff §6.89 前后）；commit_many 既有
  同批同 evidence 集合去重（`seen_validated`，commit.py:169-179）；
  已知反例——前置合并校验曾打红
  `test_send_commits_evidence_assertions_and_owners_together` 后回退（路线图 §11.4）
- 不做：schema 变更（无迁移）；跨事务/跨回合缓存；改 owner 语义、CAS/revision、
  trace 内容；改 `validate_refs` 的 SQL 形状（UNION-ALL + EXISTS + 墓碑）

## [S1] Problem

`validate_refs`（sources.py:323-363）每次调用已经是**一条** UNION-ALL 语句
（整批 refs 的存在性 + 墓碑一次查完，:334-348）。「3.0 条/轮」不是单调用内
的浪费，而是**同一轮里三处调用各自发了一条**，且三处验的常常是同一个成员
`evidence:<cycle_ev>`。以 maximal（共同故事）回合形态逐条对账：

1. **主 owner 批提交**：`commit_many`（runs.py:1519-1555）里 memory 的
   `validate_after=[]`（0 条），其余 owner 共享 `cycle_evidence` callable
   （runs.py:1527-1528,1548）——同一 ref 元组被 `seen_validated` 去重后
   **1 条**（commit.py:177-179）。
2. **故事提交**：`commit(owner="episode", evidence=["evidence:<cycle_ev>"])`
   （runs.py:2134-2140）→ commit_many 对该静态 evidence 集合验证 **1 条**。
3. **同一事务内的重复验证**：故事提交的 apply 里
   `create_episode_on`/`continue_episode_on` 对**同一个** `refs` 再验一次
   （runs.py:2061 → episode.py:149/:179）——跨了调用边界，`seen_validated`
   看不见它，**1 条**。continue 返回 None 走 create 的双路径还会再验第三次
   （runs.py:2082-2092），同成员同事务。

三条验的是同一成员、其中 #2/#3 在**同一事务**内。既有的集合级去重
（`seen_validated`，键是有序 tuple，commit.py:170/176-179）够不着 #3 的根因：
去重范围只在一次 commit_many 的 changes 循环里，且按「整个集合」而非「成员」。

**为什么不能把三处都提前合并成一次**：路线图明记的反例——闭包依赖同批先行
apply 的产物（`cycle_evidence` 读的是 memory apply 刚创建的 evidence id，
runs.py:1527-1528；commit.py:43-48 的 `validate_after` 契约就是为此存在）。
把校验前置到 apply 之前，被引用的行还不存在，fail-closed 会拒绝合法提交。
该反例已由 `test_send_commits_evidence_assertions_and_owners_together` 固定。

**跨事务为什么不能缓存**：#1（主提交）与 #2/#3（故事提交）是两个事务；
两者之间同一事件循环里可以插入别的 IPC 任务（例如 forget）。事务 A 里证明
存在的成员，到事务 B 可能已被遗忘。所以合并的合法边界**恰好是一个事务**。

## [S2] Design

### 机制：事务作用域的成员级验证缓存（contextvar，调用方零改签名）

`sources.py` 新增：

```python
_VALIDATED_MEMBERS: ContextVar[frozenset-typed mutable set | None] = ContextVar(
    "sora_validated_members", default=None
)

@contextmanager
def validation_scope() -> Iterator[None]:
    """One commit transaction = one scope. Fresh set on enter, reset on exit."""
```

`validate_refs` 的行为变化（对外契约逐字保留）：

1. `parse_refs` 照旧（fail-closed：未知 kind 立刻 raise，:309-313）。
2. 若当前有活跃 scope：把 parsed 分成 `known`（`(kind, target_id)` 已在集合里）
   与 `unknown`；`unknown` 为空 → **0 条 SQL** 直接返回 parsed；否则只对
   `unknown` 成员构造既有形状的 UNION-ALL 语句。
3. 验证通过（存在且无墓碑）后，把本次 `unknown` 成员并入 scope 集合。
4. 任一成员 missing/tombstoned → `SourceValidationError`，**整批拒绝**
   （all-or-nothing 语义逐字不变，:354-362）；失败时**不**把任何成员写入集合。
5. 无活跃 scope（episode 独立调用、reflection、activity `_check_refs`:873、
   所有测试直调）→ 行为与今天逐字节相同。

`commit.py::commit_many` 的变化：整个 `async with self._engine.begin()` 块包进
`validation_scope()`（一个批次 = 一个事务 = 一个 scope；`finally` 语义由
contextmanager 保证退出即弃，**绝不跨批次存活**）。`seen_validated` 集合级
去重删除——成员级缓存严格覆盖它（同集合 ⇒ 全成员 known ⇒ 0 SQL），
留两套机制是给漂移留地方。resolve 顺序不动：`validate_after` 仍按 apply 顺序
解析（commit.py:158-168 的教训注释保留，改为描述成员缓存）。

### 为什么这在单一写锁下是安全的（与既有假设同级，不更强）

commit.py:164-168 已经写明现行假设：「this transaction holds SQLite's single
writer lock, so refs proven to exist earlier in the batch cannot have changed
since」。成员缓存把同一假设从「集合级」细化到「成员级」，不引入新假设：

- 事务持有写锁期间，forget/tombstone 路径（lifecycle.py，独立事务）写不进来；
- 批内 apply 回调只写 owner 行（evidence/assertion/appraisal/episode/项目族），
  **没有任何 apply 写 memory_tombstones 或删被引用行**——这一条从「读代码可知」
  升格为「测试固定」：新增 AST/grep 栅栏（先例 `tests/test_logging_api.py`），
  扫描 commit 事务内可达的写路径不得出现 `memory_tombstones` INSERT/DELETE
  与被引用表的 DELETE。栅栏带正例对照（往扫描范围里注入一个违规样本必须被
  检出），防止扫描器空转。

### 预期读数（预注册，实现后以实测为准）

maximal 回合形态：#1 主提交 1 条不变；#2 故事提交静态 evidence 1 条不变
（新事务、新 scope，成员必须重验——这正是跨事务不缓存的证明点）；
#3 episode apply 内重复验证 0 条（同事务同成员）。
**validate_refs 3.0 → 2.0 条/轮，全轮 66.3 → 65.3**；其余 owner 桶逐位不变。
plain 回合形态（无故事提交）：只有 #1，读数不变——本片对普通聊天回合零影响。
「不得上升」条款适用于所有其他桶；若实测偏离预注册值，按解释层切片先例
做单旋钮反证归因并在 [S5] 修订条款，不许静默改数。

### 接口契约汇总

- `sora.cognition.sources.validation_scope()`：新增，公开给 commit.py 与测试。
- `validate_refs(conn, refs)`：签名不变；语义增量 =「有活跃 scope 时按成员去重」。
- `CognitiveCommitter.commit_many`：签名不变；内部包裹 scope、删 `seen_validated`。
- 调用方（episode.py:149/:179、reflection.py:53、activity_execution.py:873、
  commit.py:178）**零改动**。
- SQL 形状：仍是既有 UNION-ALL/EXISTS 模板，分支数随 unknown 成员数缩减；
  空 unknown 不发语句。无新索引、无新表、无迁移。

## [S3] Verification（计划）

新增 `tests/test_validate_refs_scope.py`：

| # | 用例 | 固定什么 |
|---|---|---|
| T1 | scope 内同成员二次验证 → 语句计数 0（用 SQLAlchemy event 计数器数 execute） | 成员缓存生效 |
| T2 | 两个顺序 scope → 第二个 scope 对同成员重新发语句 | **跨事务不缓存**（隔离） |
| T3 | 成员在批前已墓碑 → 首验拒绝；scope 内 never caches 失败成员（失败后修复行再验仍走 SQL） | fail-closed + 失败不入缓存 |
| T4 | 混合批（1 known + 1 missing）→ 整批 SourceValidationError | all-or-nothing 逐字保留 |
| T5 | 无 scope 直调（episode/reflection/_check_refs 形状）→ 语句计数与今日相同 | 外部调用方零变化 |
| T6 | 顺序依赖回归：`test_send_commits_evidence_assertions_and_owners_together` 原样通过（不加不改） | apply 顺序反例 |
| T7 | 写路径栅栏：commit 可达写面无 memory_tombstones 写入（AST/grep 扫描 + 注入违规样本的正例对照） | 安全假设升格为测试 |

既有门：`test_cognitive_commit.py`（13 条）、`test_forget_propagation.py`（12 条）、
episode/reflection/activity_step 全家、全量 pytest、`eval_all.py` 零回归、
ruff 全范围。测量门：`stmt_attribution.py --turns 10` 前后对照（预注册
validate_refs 3.0→2.0、全轮 66.3→65.3、其余桶逐位不变）；`explain_hotpaths.py`
HOTPATH_PLAN_OK（无新查询形状）；`doc_claims.py`。50k 规模：不适用
（非保留/清理路径；缓存是事务内内存集合，有界于批内 distinct 成员数）。

变异反打（≥3，逐个红→复原）：M1 scope 退出不清空（模块级集合常驻）→ T2 红；
M2 失败成员也入缓存 → T3 红；M3 缓存命中跳过墓碑检查（只记存在性）→ T3 变体红；
M4 删掉 T7 栅栏扫描的正例对照 → 栅栏自证失效可被 M4 检出（扫描器空转守卫）。

## [S4] Limitations / not accepted

1. 收益边界是事务：跨事务（主提交 ↔ 故事提交）必须重验，2.0 是该设计的
   诚实下限。若未来把故事提交并进主批（架构级变更，本片明确不做），才可能到 1.0。
2. 「量完决定不改」出口保留（先例 handoff §6.88 get_episode_conn）：若实测
   3.0 的构成与 [S1] 对账不符（例如 fixture 形态变化），先修读数再谈合并；
   本片所有预注册数字以 `stmt_attribution.py` 实测为准。
3. 栅栏 T7 覆盖的是静态可达写面；若未来有新的 apply 在事务内做删除类写入，
   栅栏会红——这是特性不是限制，但意味着加 owner 时多一道门。
4. contextvar 依赖「一个事务内不并发跑多个批」——commit_many 是顺序 await，
   现状成立；若未来引入事务内并发 apply（gather），scope 语义需要重审（记录）。

## [S5] Verification（实际执行结果）

2026-10-10 实测（机器：本开发机；数字为当轮命令输出）。实现 commit `f9c1c0c`。

- **预注册数字修订（按 [S4].2 的「以实测为准」规则）**：本文引用的 66.3 条/轮
  是历史 handoff 的旧基线。实现前实测（S-A 之后，`dist/stmt-attribution-sa.json`）
  为 **819 total / 81.9 per-turn**、`validate_refs` 桶 30 total / 3.0 per-turn，
  目标重锚定为 819→809。
- **实测（`dist/stmt-attribution-sb.json`，--turns 10，与 sa.json 程序化逐桶 diff）**：
  基线 **809 / 80.9**；`validate_refs` **30→20（3.0→2.0 条/轮）**，是**唯一**
  变化的 caller（组件面只有 C1 316→306）；场景面只有 co_writing 变化：首轮
  **60→59**、稳态 **57→56**（稳态 validate_refs 3.0→2.0）；plain_preference
  56/52、explicit_importance 58/52、reminder 40/38 与 matched_one_fact 全部
  逐位不变。STMT_ATTRIBUTION_OK、HOTPATH_PLAN_OK。
- **实现（与设计一致）**：`sources.py` 增 `validation_scope()`（ContextVar 成员
  集合，成员级过滤、失败不写缓存、scope 退出必弃）；`commit_many` 整批一个
  scope，删除 set 级 `seen_validated`；episode/reflection/activity/runs 调用方
  **零改动**（commit 时 `git status` 只含 sources/commit/新测试三个文件）。
- **集成期真缺陷（抓到并修正，记录教训）**：`validation_scope` 初稿是同步
  `@contextlib.contextmanager`，却放在 `async with engine.begin() as conn,
  validation_scope():` 的逗号位——`async with` 要求每个位置都是异步 CM，
  `TypeError` 被 `runs.py` 的 fail-soft `except Exception` 吞掉，表象是
  「project 建了、episode 没了」的 21 个测试失败而不是崩溃。用临时 re-raise
  定位（两处 debug 编辑均已还原，`git diff runs.py` 为空后才提交），改成
  `@contextlib.asynccontextmanager` 修复。**教训：fail-soft catch-all 会把
  构造期 TypeError 伪装成数据形状错误，定位要先把吞点打通。**
- **测试**：新 `tests/test_validate_refs_scope.py` 8 条（VR-01 重复 0 SQL、
  VR-02 成员级部分重叠、VR-03 失败批不缓存、VR-03b 墓碑成员永不入缓存、
  VR-04 无 scope 行为逐条同旧版、VR-05 缓存随 scope 死、VR-06 commit_many
  两 owner + 回调重验共 1 条 SQL、T7 墓碑写面栅栏带正/负例对照）；
  四文件定向套件 **49 passed**（含 cognitive commit / forget propagation /
  episode shared history 回归）。
- **变异反打**：M1（scope 退出不清空，模块级常驻集合→VR-05 红）、M2（判定前
  入缓存→VR-03/VR-03b 红）、M3（SQL 只查存在不查墓碑→VR-03b DID NOT RAISE 红）、
  M4（栅栏扫描正则空转→正例对照红）全部 CAUGHT；`git grep MUTATION` 无残留。
- **门（集成轮复测）**：全量 pytest **1809 passed / 9 skipped / 3 xfailed**
  （终测）；
  `eval_all.py` EVAL_ALL_OK（791 cases 0 failed）；ruff 0.16.8 全范围绿；
  `perf_all.py --quick` PERF_ALL_OK。S-C 落地后 `dist/stmt-attribution-sc.json`
  与本片 sb.json **逐字节一致**（两片合计的零新增 SQL 承诺实证）。
