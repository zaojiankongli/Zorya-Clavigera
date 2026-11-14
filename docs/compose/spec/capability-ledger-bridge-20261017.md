---
feature: capability-ledger-bridge
status: implemented; verification recorded in §Verification
updated: 2026-10-17
baseline: 7d22e07 (未提交工作树)
---

# 能力账本接线：让「她会做什么」从文档变成事实

## 1. 这一片修的是什么

`capability-skill-growth-v1` 的设计与实现之间有一段落差：**方案写得比实现多得多**。
本片把其中三条**已经建好、但彼此不通**的现状接上，并顺手闭掉一个会让读数不可信的
日历炸弹。

三处缺口（均由只读源码考查确认，非推测）：

1. **能力账本是个没接线的壳。** `SkillGrowthStore` 有
   `register_capability` / `record_trial` / `claim_can_do` / `competence`，
   但除定义处外**零生产调用方**——全仓 grep 只有测试与自身互相引用。
   唯一接上的是 `capability_enabled(name)`（可见性门）。也就是 spec §7 的
   「语言表达根据 competence」没有任何数据支撑：confidence 永远不动。
2. **两套 store 互不相认。** `c4-skill-growth.md` §1.3 明确「不合并」
   ——理由是技能文件（操作知识）与能力账本（置信度）是两件事，这个判断是对的。
   但结果是：`skill_write` 写下的 SKILL.md **不产生任何 `capabilities` 行**，
   于是她学过的技能对 `claim_can_do` 永远返回 False。
   **她对一个自己刚学会的流程，永远没有资格说「我会」。**
3. **§10 的漂移检测零实现。** spec §10 把「工具 schema 变化」列为必须使技能
   进入 degraded/suspended 的条件，§4 要求每个 expanded_step 固定
   `capability_manifest_hash`。而 `capabilities.version` 是**手写字符串，
   没有任何东西拿它跟真实工具声明比对**——工具参数变了，旧的 competence
   判决原样有效，继续可被声称。

## 2. 设计

### 2.1 保持两套 store 分开，只把**事实**接起来（A-1）

不合并表。加一个命名空间化的派生名与一个幂等的桥：

```python
SKILL_CAPABILITY_PREFIX = "skill:"
def skill_capability_name(skill_id: str) -> str:  # "skill:morning-brief"
```

`SkillGrowthStore.upsert_skill_capability(skill_id, risk, parameters)`：

- **幂等**：文件是技能**存在性**的事实源，因此行按派生名 re-point 而不是重复
  INSERT。重复行不会被 `capability_enabled` 抓到（它数「任一行 enabled」），
  但会污染 `list_capabilities`，并让后续 `set_status_by_name` 看起来改了多个
  不同能力。
- **新技能落 `disabled`**：知道步骤不等于做得到。注册即 `enabled` 会让
  「学会」等于「会做」，正是 spec §2「Knowledge 不代表有权限或实际能力」禁止的。
- `skill_write` 写入后调它；**账本桥失败不静默**：文件已在磁盘上（技能可用），
  只在返回值里如实带 `capability_error`，而不是返回一个掩盖半成事的成功。

`ToolRuntime._run_tool` 把账本按与 `skill_store` **同一条边界**注入运行时
命名空间（`runtime["skills"]`）——模型拿不到它，也不能用参数指定它。

### 2.2 结果 → 试用：显式映射 + 明确拒绝（A-2）

```python
TRIAL_OUTCOME_FOR_ACTIVITY = {
    "artifact_created": "success",
    "no_meaningful_progress": "fail",
}
```

按名查表、**未声明即拒绝**（`UnmappableOutcomeError`），理由与
`activity_kinds.ARTIFACT_KIND_FOR_ACTIVITY` 同一条：**默认值就是当年
「永远写 note」那个 bug 的形状**。

关键取舍：**`blocked` 不得分**。被预算/隐私/授权/抢占挡住是**世界**在拒绝，
不是她失败；spec §7 的 competence 是对**能力**的断言。把外部约束算成失败，
是让伴侣因为不是她的原因而低估自己。同理 §12 那四类尚无消费者的
（knowledge_candidate / question_opened / goal_progress / goal_completed）
一律拒绝，而不是猜。

`record_activity_outcome(capability_id=...)` 由调用方**显式指名能力**：
`activity_kind`（reading/story/memory_curation）与 `skill_id` 是两个正交闭集，
**中间没有线**，在这里发明一个映射等于断言领域里不存在的关系。

### 2.3 漂移即停用（A-3）

迁移 `0052_capability_schema_fingerprint` 给 `capabilities` 加
`parameters_fingerprint TEXT`（`_ensure_column`，沿用 0051 的做法）。

两个纯函数，可脱离数据库测试：

```python
NO_PARAMETERS_FINGERPRINT = "no-declared-parameters"
def fingerprint_parameters(parameters) -> str   # 规范化 JSON 的 sha256；空声明 => 上面那个词
def capability_drift(*, recorded, current) -> bool
```

`capability_drift` 的语义刻意收窄：

- **没有记录过指纹就不算漂移**，且**两种写法都豁免**：`None`（本列存在之前的行）
  与 `NO_PARAMETERS_FINGERPRINT`（声明了「没有参数」的能力）。把后者读成漂移，
  会在**第一次检查时停用每一个学过的技能**——与「读成漂移会停用所有既有能力」
  是同一个错误，只是覆盖面更大。检测从**记录过一次真实 schema** 起生效。
- 指纹相同：无漂移（**键序/缩进变化不是契约变化**，故用 sort_keys 的规范化 JSON）。
- 其余一律漂移，**包括真实 schema 变成缺席**：声明的契约消失了正是 §10
  要停用的情形，不是继续声称旧契约仍成立的借口。

> **为什么是 `"no-declared-parameters"` 这个词，而不是 `""`**（见补片 §补 4）：
> 用 `""` 会在列里**同时**表示「真实哈希恰好为空」与「从没声明过」，
> 而 `skill_write` 走的正是后者。于是「从没声明」落进**撤销**桶而不是
> **从未验证**桶——第一次 `revalidate_schema` 就会把一个从没跟任何东西比对过的
> 技能停用。一个词让两个状态在列里、在 `capability_drift` 里、在 grep 里都可分。

`revalidate_schema(capability_id, parameters)` 检出漂移就把行置 `disabled`
——spec 的 degraded/suspended 用这张表**已有的**状态词汇表达，不发明第二套；
`capability_enabled` 随即 fail-closed，被门控的工具**当轮就消失**：
停用是真的，不是一条备注。两种情况都返回读数，因为沉默会让
「查过且没事」与「从没查过」无法区分。

## 3. 顺带修掉的一个日历炸弹（非本片引入）

全量首跑读数 **1 failed / 2715 passed**，二跑 **2716 passed / 0 failed**——同代码同命令。
追到机制：`runs.py:792` 的停车是**一次掷币**（`_pacing.parks`），seed 含
`now.date()`；产品默认 `ReplyPacing.human()` 的 `peek_busy=0.35` 意味着忙碌时约
1/3 概率她还是回答了。

`test_gateway.py::test_parked_message_is_accepted_deferred_not_interrupted`
依赖 `RunController` 的默认 `ReplyPacing()`（`peek_busy=0`，必停）而**没有显式固定**。
它的兄弟用例 `test_actual_core_startup_and_persistent_gateway_replay` 已因**同一原因**
被修过（`test_gateway.py:674-682` 注释原文 "used to be green at noon and a 409 at 03:00"），
停车这条被漏掉。

修法是显式传 `pacing=ReplyPacing()` 并把理由写进 docstring——**不是因为它红了**
（它当前绿），而是因为它**会在某些日历日红**，那会让本片之后的每个读数都无法区分
「我改坏了」与「今天掷币掷反了」。

**负对照（实测）**：用 `human()` 的 60 天掷币序列为 `PPPPP...PP.PP..P..P...PPP.PPPPPPPPPPP...PP.PP......P.PPPPPPP`
——**37/60 停、23/60 不停**；用固定的默认 `ReplyPacing()` 为 60/60 全停。
即这个测试如果不固定，会在约 38% 的日子上变红。

## 4. 不做

- **不合并两套 store**（§1.3 的判断成立，本片只连事实不并表）。
- **不建 activity_kind → skill 的映射**（领域里没有这条线，见 §2.2）。
- **不把漂移检测接进 `app.py` 的启动路径**：那需要先决定「哪些能力在启动时有
  真实工具声明可比」，属于下一片。本片交付的是**可被调用的检测**与它的语义。
- **不回填指纹**（§2.3 的第一个论证）。

## Verification

改动文件：`core/src/sora/capability/skills.py`、`skill_files.py`、`tools.py`、
`core/src/sora/store/db.py`（迁移 0052）、`tests/test_skill_files.py`、
`tests/test_gateway.py`。

**定向读数**

- `uv run pytest -c pyproject.toml ../tests/test_skill_files.py -q`
  → **23 passed**（原 12 + 本片 11）。
  覆盖：写后能力行存在且 `created=True`；写前 `capability_for_skill` 为 None
  且 `claim_can_do` 为 False（**负对照**）；重写 3 次后账本仍 **1 行**（幂等）；
  学习后仍不可声称，`set_status(enabled)` 后仍不可，**一次 success 才可**，
  连续 fail 后**回落**为不可；`set_status_by_name` 改多行且
  「未注册名字返回 0」；`blocked` 抛 `UnmappableOutcomeError`；
  §12 四个未决类各抛；`fingerprint_parameters` 键序无关、
  真契约变化则变、空 schema 为 `""`；`capability_drift` 五个分支
  （NULL 不算 / 相同 / 不同 / 变缺席 / 空串）；端到端
  「同 schema 仍 enabled → 改 schema 即 disabled 且门 fail-closed」；
  未知 capability 返回 `known=False` 而非健康。

- **可证伪性（负对照，实跑）**：把 A-1 的桥从 `skill_files.py` 整段移除后
  `../tests/test_skill_files.py` → **1 failed**（`KeyError: 'capability'`），
  还原后 23 passed。证明新用例真的在测那条桥，不是跟着实现走。

- **迁移与结构门**：`test_vault_store.py::test_migrations_idempotent`、
  `test_adr_tables.py`、`test_ddl_single_source.py`、`test_adr_packages.py`
  → 全绿。`capabilities` 表组在 ADR §5 的「实际」列是**表级**声明，
  加列不改该列表，故 ADR 无需改动（已核对 `companion-architecture-v2.md:296`）。

- **IPC 可达性（实跑探针）**：`skill.list`（`ipc/handlers/inner.py:69`）读的正是
  `list_capabilities()`，故写前返回 `[]`、写后返回
  `[{'name': 'skill:morning-brief', 'status': 'disabled', ...}]`。
  **无需改 IPC**，新能力已经可达。

**全量**

- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`
  （ruff 0.16.8，与 `uv.lock` 一致，已核对）。
- `uv run pytest -q` → **2728 passed / 9 skipped / 3 xfailed / 0 failed**
  （854.22s）。对照基线 **2716 passed**：+12 = 本片 11 条新用例
  （A-1 四条 + A-2 三条 + A-3 四条）与 `test_gateway` 的一条显式固定，
  对得上。
- 两次全量在迁移注册修好之前分别读作 `1 failed / 2715 passed` 与
  `2716 passed`（同一份代码）——这正是 §3 那个日历炸弹的现场；
  它已在本片固定住。

**本片改动的文件（8 改 1 新增）**

| 文件 | 改动 |
|---|---|
| `core/src/sora/capability/skills.py` | +295：命名空间/幂等桥/结果映射/漂移三函数/`revalidate_schema` |
| `core/src/sora/capability/skill_files.py` | +21：`skill_write` 调桥，失败如实回带 |
| `core/src/sora/capability/tools.py` | +8：把账本按 `skill_store` 同一边界注入运行时 |
| `core/src/sora/store/db.py` | 迁移 `0052` + `MIGRATION_IDS` 注册 |
| `tests/test_skill_files.py` | +268：11 条新用例 |
| `tests/test_gateway.py` | 显式 `pacing=ReplyPacing()` + 理由 |
| `tests/test_goal_types.py` | 位置固定随 0052 前移 |
| `tests/test_assertion_revision.py` | 「是不是队尾」改为位置断言 |
| `docs/compose/spec/capability-ledger-bridge-20261017.md` | 本文 |

**归属说明（重要）**：`test_gateway.py` 与 `store/db.py` 的 diff 里有**大量上一片
未提交的在制品**（例如 `test_gateway.py` 的 +124 行停车用例、`db.py` 的 0051 列），
**不是本片所写**。本片在 `test_gateway.py` 的实际贡献只有三处：
`ReplyPacing` 的 import、停车用例 docstring、以及 `pacing=ReplyPacing()` 一行。
因为整棵工作树是连续切片的在制品（89 个改动文件），`git diff` 无法按片切分。

**中途修掉的一处自伤（记录在案）**

新增迁移时只改了 `apply_migrations` 的元组、**漏了 `MIGRATION_IDS`**，
导致全量 **32 failed**（`SchemaTooNewError`：db 在 0052、本 build 只认到 0051），
连续开库的用例全线失败。`db.py:88-89` 的注释原本就写明
「a new migration is added here and in apply_migrations」——是**双源**，
我漏了一处。补上 `MIGRATION_IDS` 后 `test_migrations_idempotent` 与
`test_upgrade_drill`（2 条）、`test_sqlcipher_encryption` 全部转绿，
确认 32 条失败是**同一个根因**的级联，而非 32 个独立问题。

随后剩 2 条红，都是**位置固定**（「新迁移必须出现在队尾」）：
`test_goal_types.py` 那条的注释本就写明它随每片前移（0051 已经在列），
按既有约定前移到 0052；`test_assertion_revision.py` 那条的实质断言是
「0051 被记录且列默认 0」，`MIGRATION_IDS[-1]` 只是顺带的队尾检查，
改成位置断言（`index >= len - 2`）——**不是放宽**，因为它要证明的是
0051 被追加，而不是「0051 之后再无迁移」。

**本片未做 / 边界**

- 未跑 `perf_all.py` 全量、`eval_all.py`、`cargo test`、e2e、冻结烟测。
- 漂移检测已交付但**未接进 `app.py` 启动路径**（§4）。
- `activity_kind → skill` 的映射**刻意不建**（领域里没有这条线）。
- 未提交：工作树是连续切片在制品，提交策略由用户定。

---

# 补片（2026-10-17 同日晚）：把账本变成**可读的**

## 补 1. 我上一片违反了 AGENTS.md 的一条硬约束

AGENTS.md 完成定义最后一条：「**新能力必须进 IPC/运行时，不能只存在于测试**」。

上一片我加了 5 个方法，**只有 1 个有生产调用方**：

| 方法 | 生产调用方 |
|---|---|
| `upsert_skill_capability` | ✅ `skill_files.py:244`（经 `skill_write`） |
| `revalidate_schema` | ❌ 无 |
| `record_activity_outcome` | ❌ 无 |
| `capability_for_skill` | ❌ 无 |
| `set_status_by_name` | ❌ 无 |

而 `list_capabilities()` 只返回 `status`，**不返回 confidence**。
于是账本的核心区分——「学过」/「试过但不行」/「从没验过」——**任何界面都看不到**：
三种状态在 `skill.list` 里**都是 `status: disabled`**，形状完全一样。

这是**同一个错误的第二次**：上一片我修的是「写了没人读」（`skill_write` 不落账本），
这一片发现还有「读了但没地方读」（账本不进任何 read surface）。

## 补 2. 修法：让读数出现在已有的两条读路径上

`list_capabilities()` 与 `capability_for_skill()` 都改为 **LEFT JOIN
`competence_profiles`**，各多返回两个字段：

```python
"confidence": <float | None>,     # None = 从未测量，不是 0
"can_claim": <bool>,              # = enabled AND confidence >= CLAIM_THRESHOLD
```

`can_claim` 的判据与 `claim_can_do()` **逐字相同**——因为**一个批量视图若与单行
判据漂移，比没有视图更糟**：它会被一眼相信，且在最有意思的那几个 case 上错。

**为什么用 `None` 而不是 `0.0`**：从未测量与测量得很差是两件事
（与 §2.2「blocked 不得分」同一条理由）。

## 补 3. 为什么 `record_activity_outcome` 仍然没有生产调用方（这是刻意的）

本片**没有**硬塞一个调用方，理由是实查出来的：

- `classify()`（`activity_execution.py:1892`）的 docstring 明写
  「it writes nothing and adds no state」——在只读查询里打分是错的。
- `activity_outcome_get`（`ipc/handlers/project.py:384`）也是**读**端点，
  在查询里产生副作用同样错。
- `activity_autonomy` **不消费** outcome（grep 只有一处注释）。
- 实查确认 `activity_kind`（reading/story/memory_curation）与 `skill_id`
  在**完全不相交**的代码路径里：没有共享行、没有外键。

结论：**今天不存在「既知道能力、又知道结果」的生产路径**。
要接上必须先有一条把活动绑到技能的线——那是一个**产品决定**，不是接线问题。
塞一个假调用方只会制造「看起来接好了」的假象，正是上一片 §2.2 拒绝的
「默认值就是当年那个 bug 的形状」。

因此本片的交付是：**让已有数据可读**（补 2），而不是假装它能自动流动。

## 补 Verification

改动：`core/src/sora/capability/skills.py`、`tests/test_skill_files.py`。

- `uv run pytest -c pyproject.toml ../tests/test_skill_files.py -q`
  → **27 passed**（23 → 27，+4）。
- 新增 4 条：
  - `test_list_capabilities_reports_confidence_and_the_claim_verdict`
    —— 四种状态（未测/测过通过/测过失败/无 profile 行）各断言
    `confidence` 与 `can_claim`，含 **`None` ≠ `0`** 与
    「enabled 不等于 can_claim」。
  - `test_list_verdict_agrees_with_claim_can_do_for_every_row`
    —— 逐行断言 `row["can_claim"] == await claim_can_do(id)`；
    并断言 `len(rows) == 4`（**无 JOIN 扇出**）。
  - `test_capability_for_skill_carries_the_same_reading`
    —— `skill_write` 的返回不再只说 `status: disabled`。
  - `test_list_capabilities_is_one_query_regardless_of_row_count`
    —— 12 行下**恰好 1 条 SQL**（挂 `before_cursor_execute` 计数）。
- **可证伪性（负对照，实跑）**：把 `list_capabilities` 的两行新字段删回
  status-only 后重跑 → **2 failed, 25 passed**，失败的正是针对该方法的 2 条。
  还原后 27 passed。
- **有界读数（实跑）**：500 行的 `list_capabilities()` → 1 条 SQL，墙钟 ~17ms。
  按 AGENTS.md 纪律，这里报**语句数**与**查询计划**，不报毫秒：
  `EXPLAIN QUERY PLAN` 显示 `competence_profiles` 走
  `SEARCH ... USING INDEX sqlite_autoindex_competence_profiles_1 (capability_id=?)`，
  即 LEFT JOIN 是**每行一次主键索引探测**，不是嵌套扫描。
  计划里有 `USE TEMP B-TREE FOR ORDER BY`（`created_at` 无索引）；
  能力数量是「她学会的技能数」（现实中几十量级），**刻意不加索引**——
  spec 未要求，加了是投机。
- **IPC 可达性（实跑探针，端到端）**：`skill.list` 现在返回
  - 刚 `skill_write`：`confidence: None, can_claim: False`
  - 一次真实 success 后：`confidence: 0.65, can_claim: True`

  面板从此能区分三种此前**形状完全相同**的状态。
- 全量与 lint 见下方复跑读数。

**全量**

- `uv run pytest -q` → **2749 passed / 9 skipped / 3 xfailed / 0 failed**
  （604.97s，退出码 0）。
- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`
- `uv run python scripts/doc_claims.py` → `DOC_CLAIMS_OK`

**测试增量归属（可核对）**

| 文件 | HEAD | 现在 | 增量 |
|---|---|---|---|
| `tests/test_skill_files.py` | 12 | 27 | **+15** |
| `tests/test_capability_gating.py` | 6 | 11 | **+5** |
| 本目标合计 | | | **+20** |

2716（本目标开始前的全量基线）+ 20 = 2736，而实测是 **2749**；差的 **+13**
来自**工作树里其它切片的在制品**（`test_backup_concurrency.py` +32 行、
`test_soak.py` +15、`test_persona_dialogue_eval.py` +68、
`test_provider_env_file.py` +64 等，**均非本目标所写**）。

**源码归属**：本目标三个回合只改了 6 个文件——
`capability/skills.py`、`capability/tools.py`、`capability/skill_files.py`、
`capability/assembly.py`、`store/db.py`、`app.py`。
工作树里其余 90+ 个文件（`application/`、`cognition/`、`gateway/`、`presence/` …）
是**其它切片**的在制品，`git diff` 无法按片切分。这也是本目标反复提示
「先提交一次以取得干净边界」的原因。

---

# 补片二（2026-10-17）：一个**由我自己引入、又被我自己测试固化**的假撤销

## 补 4. 症状

上一片（本文件 §2.3）我写的 `fingerprint_parameters` 对「没有声明参数」
返回 `""`，而 `capability_drift` 只豁免 `recorded is None`。两者拼起来：

```text
skill_write 存指纹          -> ''            （parameters=None）
capability_drift(recorded='') -> True         （空串不在豁免名单里）
=> 第一次 revalidate_schema 就把该技能停用
```

实跑复现（一个刚学会、从没跟任何 schema 比对过的技能）：

```text
fingerprint stored by skill_write: ''
revalidate with a REAL schema: drifted=True status=disabled
```

**一个从没被验证过的东西，被「验证」判定为发生了漂移并撤销。**
这与我在 §2.3 写下「大规模撤销伪装成安全检查」要防的，是**同一个错误**，
只是我当时只想到 `None` 那条路径，没想到**写路径根本产生不了 `None`**。

## 补 5. 我的测试不但没抓到它，还把它固化了

`test_fingerprint_is_canonical_and_stable` 断言
`fingerprint_parameters(None) == ""`；
`test_drift_never_suspends_a_capability_that_was_never_verified` 断言
`capability_drift(recorded="", current=None) is False`——
**把 bug 的确切行为写成了期望值**。加上这两条测试当时是绿的，
缺陷就有了「已被覆盖」的外观。

这是本目标第二次同形状的教训（第一次见「能力账本接线」§3 的日历炸弹）：
**一条绿测试只证明「代码与这条断言一致」，不证明「断言描述的是想要的行为」。**
对于我自己新写的语义，我需要问的是「这个期望值对不对」，
而不只是「代码有没有满足它」。

## 补 6. 修法

引入一个**词**代替空串，让「从没声明」在两个方向上都可辨认：

```python
NO_PARAMETERS_FINGERPRINT = "no-declared-parameters"

def fingerprint_parameters(parameters) -> str:
    return NO_PARAMETERS_FINGERPRINT if not parameters else sha256(canonical_json)

def capability_drift(*, recorded, current) -> bool:
    if recorded is None or recorded == NO_PARAMETERS_FINGERPRINT:
        return False                                  # 从未验证 => 无可漂移
    return recorded != (current or NO_PARAMETERS_FINGERPRINT)
```

## 补 Verification（补片二）

改动：`core/src/sora/capability/skills.py`、`tests/test_skill_files.py`。

- **语义全表（实跑，8 个 case）**：

  | recorded | current | drifted | 含义 |
  |---|---|---|---|
  | `None` | 真实 schema | False | 迁移前的行 |
  | `None` | `None` | False | 迁移前的行，仍无声明 |
  | **词** | 真实 schema | **False** | ← **修的就是这行**（原为 True） |
  | **词** | `None` | **False** | |
  | 真实哈希 | 同一个 | False | 无变化 |
  | 真实哈希 | 另一个 | True | 真变化 |
  | 真实哈希 | `None` | True | 契约消失 |
  | 真实哈希 | 词 | True | 契约变成缺席 |

- **端到端（实跑）**：`skill_write` 之后指纹为
  `'no-declared-parameters'`；`revalidate_schema` 给一个真实 schema →
  `drifted=False status=enabled`；随后写入真实 schema 再改 →
  `drifted=True status=disabled`。**假撤销没了，真漂移仍然抓到**
  （一个「永远不报漂移」的所谓修法会通过前半、失败后半，故两半都断言）。
- **新增/改写 3 条用例**（`test_skill_files.py` 27 → 29）：
  - `test_a_learned_skill_is_not_suspended_by_its_first_schema_check`
    —— 断言存的就是那个词、且**不等于 `""`**。
  - `test_learned_skill_survives_a_schema_check_but_real_drift_still_suspends`
    —— 端到端两半。
  - `test_fingerprint_is_canonical_and_stable` 与
    `test_drift_never_suspends_a_capability_that_was_never_verified`
    —— 改写为正确语义（原先固化了 bug）。
- `uv run pytest -c pyproject.toml ../tests/test_skill_files.py
  ../tests/test_capability_gating.py -q` → **40 passed**
- `uv run ruff check src/sora/capability src/sora/store/db.py src/sora/app.py
  ../tests/test_skill_files.py ../tests/test_capability_gating.py` →
  `All checks passed!`
- **可证伪性（负对照，实跑）**：把 `skills.py` 三处改回上一片的语义
  （空声明返回 `""`、只豁免 `None`、`current or ""`）后重跑
  `test_skill_files.py` → **4 failed, 25 passed**，失败的正是覆盖本缺陷的
  4 条。还原后 29 passed，且四处锚点（常量定义、`return NO_PARAMETERS_FINGERPRINT`、
  两个豁免条件）逐一核回。
- **全量（实跑两轮）**：
  - `uv run pytest -q`（树稳定后）→ **2752 passed / 9 skipped / 3 xfailed /
    0 failed**，退出码 0（637.69s）。
  - 另一轮同条件读数 `1 failed / 2751 passed`，唯一失败是
    `test_qq_adapter.py::test_r9_...`（别人的文件、单跑绿）；
    对该条 `--deselect` 后 **2752 passed / 0 failed**。
    该文件随后被其它切片修好，全量转绿——**确认与本片无关**。

**一条必须写明的现状：本回合期间有别的代理在并发改同一棵树**

本回合中途我观察到全仓 lint 门一度是红的：`ruff check src ../tests scripts
../scripts` 报 E501，全在 `tests/test_qq_adapter.py`（该文件**未被 HEAD 跟踪**，
`git status` 显示 `??`，属**别的切片**的在制品）。随后该文件被**它不是我的写入者**
更新（mtime `04:05:38` → `04:19:56`），重跑后 `All checks passed!`。

同一文件里 `test_r9_a_replay_after_core_restart_does_not_duplicate_the_bubble`
在全量中失败、**单跑通过、整文件跑也通过**——是**跨文件顺序/隔离**问题，
不是本片引起。把该条 `--deselect` 后全量 **2752 passed / 0 failed**。

**教训（本目标第三次同形状）**：本目标期间工作树**同时**被其它切片写入，
所以「全量读数」是一个**会移动的目标**。任何一次红色读数都必须先问
「这是我改的吗、这个文件在变吗」，再去改代码——否则会去修别人的在制品。
本片**没有动 `test_qq_adapter.py`**（超出本片写入范围）。

