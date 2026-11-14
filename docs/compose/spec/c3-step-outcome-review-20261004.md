# C3-b 纵向：一步的成功变成「待确认的观察」（2026-10-04）

- 状态：本地验证（V1 + V2 + 真实浏览器 e2e 8 步）；D4/F1/F2 照旧开放
- 服务目标：G3（共同经历会影响以后，但不越界）；执行计划 C3.2 + C3.3 的最小子集
- 前置：`c3-reflection-audit-20261004.md`（审计，先写后动手）；B4 的一步运行时
- 不做：归纳路径改判、`viewpoints` 补来源列、prompt 注入引用、候选的「驳回」出口

## [S1] Problem

审计记下的三个口子，任何一个单独留着都是装饰：

- **O2** 成功观察者两端都没接线——`set_success_observer` 与 `_observe_success` 全仓 0 调用点。
  一个存在但没人按的按钮不算功能（AGENTS：新能力必须进 IPC/运行时）。
- **O4/O5** `list_provisional()`/`promote()` 没有任何生产出口：协议无命令、壳无入口，
  于是 `provisional=1` 恒为空集，「待确认观点 vs 权威成长」不可被观察。
- **O6** 容量归档不看状态：`invalidated`（含墓碑）的行会被改写成 `archived`，
  而 `restore_archived()` 只要求当前是 `archived`。今天不可达（没有恢复入口），
  本片一加评审面就立刻可达——所以必须**先关后接**。

## [S2] Design

### 一个 announce 点，而不是三个 publish 点

`ActivityStepService` 的三个终态出口原本各自 `await self.publish(snapshot)`。新增
`_announce(snapshot) = publish + observe` 并把三处全部改走它：把「新加一个终态出口却
忘了第二个消费者」变成结构上不可发生，而不是靠下个人记得。

### 观察者只踩必定存在的东西

`cognition/step_outcome.py` 的观察者引用 `project_artifact:<completed_artifact_id>`。
不引用 `project_artifacts.source_evidence_id`：步边界只检查该 id 非空、不检查它是否
是 `evidence_events` 的一行（审计发现 F-4），而反思写入要求引用存在且未遗忘
（`sources.py:validate_refs`）。采信它的后果不是报错而是**静默**——评审面永远空着，
`life-project.e2e.mjs` 正是用 `"evidence:e2e-opening-request"` 这个假 id 把这条撞出来的。
产物行是 INV-05 与修订同事务写进去的，它是这条观察唯一站得住的来源位置；来源链经
artifact 行传递，项目族关闭时由同一条多跳扫描一起关掉（新增用例固定）。

### 幂等由主键保证，不由扫描保证

`ReflectionStore.record_candidate_once(kind, text, evidence, dedupe_key)` 把
`uuid5(namespace, "kind:dedupe_key")` 当 `reflection_id`，配
`INSERT ... ON CONFLICT(reflection_id) DO NOTHING`：重放（丢失响应后 retry 报告同一个
成功）不再产第二条观察。只忽略 id 冲突这一种，别的约束照样抛——不把真缺陷咽进「幂等」。

### 归档只碰活行

`apply_retention()` 的 `archive` 模式：overflow 计数与候选查询都限定
`status = 'active'`。这样 `archived` 只可能是「活着时被容量归档」，
于是 `restore_archived()` 不需要第二道来源校验——不变量「遗忘会连 archived 一起置
invalidated」由用例固定（`lifecycle` 的扫描选择条件是 `status != 'invalidated'`）。
`promote()` 同理：候选的来源被遗忘后行已不是 active，确认自然失败。

### 标记面：两条命令 + 一处壳入口

协议新增 `reflection.candidates` 与 `reflection.promote`（应答类型用**命令名**，
不是事件名：壳的 `send()` 拿 `expect` 对着应答 type 比，回 `reflection.state` 会被判
「应答类型不匹配」——这一条第一次跑 e2e 就是这样静默失败的）。
`shell/src/components/ReflectionReview.vue`：默认一行「有 N 条待确认的观察」，
展开才给正文与确认按钮；候选清空后整块不渲染（安静是正常状态）；确认失败如实说
「确认没有成功，这条观察仍然停在待确认里」。刷新走与近况卡同一条路径：
连接/重连时读权威行，终态广播里出现 `succeeded` 时重读，不从广播正文推断反思。

### 归纳路径的判定（审计 §4 第 4 条要求显式决定）

`maybe_induct_from_assertions()` **保持**写权威行，不改判候选。理由：它引用的是仍活着
的断言、可再推导，正文也自陈「归纳自断言，非新事实」；改判会让 C5 评测组既有断言失效，
属于范围漂移。留待 A 系列对「频次观察」单独判定。

### 撞出来的两个缺陷（都不是本片的原始目标，但都在必经之路上）

1. `ActivityStepService.__init__` 从未初始化 `_success_observer`。R 系列只加了 setter 与
   `_observe_success`，没有调用者，属性缺失便不可见；本片把 observe 变成必经出口后，
   **每一个不设观察者的服务**在终态时抛 `AttributeError`——全量跑一次就是 56 个失败。
   修法：`__init__` 里显式 `self._success_observer = None`。
2. 三处 `logger.warning("...", candidate=...)` / `logger.info("...", step=..., candidate=...)`
   把结构化字段当关键字参数传给 stdlib，`Logger._log()` 只认
   `exc_info/stack_info/stacklevel/extra`，其余一律 `TypeError`；它们全部位于**失败路径**，
   lint 不报、成功测试看不见。修 3 处之后加了整类栅栏
   `tests/test_logging_api.py`（AST 扫 `core/src/**/*.py`，并带正例对照证明扫描器不空转）。
   同族缺陷还包括本片起点上 ruff F821 抓到的 `_observe_success` 兜底引用未导入的 `logging`。

## [S3] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_reflection_evidence_wiring.py`（新增 13 例：观察者接线/引用形状/重放幂等/失败零产出/坏观察者不拖垮步骤/装配形状固定/归档限定/遗忘连 archived/确认与拒绝确认/产物关闭带动候选关闭/IPC 可达/无 store 时 unavailable） | **13 passed** |
| `tests/test_logging_api.py`（新增栅栏 + 正例对照） | 与 autonomy 合跑 **19 passed** |
| 变异反打（四轮，如实记归属干净程度）：①「观察者 + 归档限定」同时变异 → 4 例红（归属不干净，故重跑③④）；②`record_candidate_once` 改 `provisional=False` → 3 例红；③只删 `_announce` 里的 observe → 恰好 4 例观察者相关红；④只去掉归档的 `status='active'` 限定 → 恰好 1 例红，且 `test_reflection.py`/`test_rekey_and_restore.py` 不变（说明没有既有测试依赖"归档死行"）。四轮均已复原，`grep MUTATION-PROBE core/src` 为空 | 见本行左侧 |
| `shell/e2e/life-project.e2e.mjs`（8 步，第 6 步为新增：真实浏览器里一步完成 → 评审面出现 → 点确认 → 队列消失） | `LIFE_PROJECT_E2E_OK 8 step(s)` |
| `scripts/shell_build.py`（vue-tsc + vite） | `SHELL_BUILD_OK` |
| `scripts/e2e_memory.py`（改了协议与壳，按仓规必须跑） | `SHELL_E2E_OK`，11 步 |
| `SORA_DATA_ROOT=<隔离目录> scripts/acceptance_smoke.py` | `ACCEPT_SMOKE_OK`（六类 Provider 全 disabled 的 health 实读，见原生清单 §1.3） |
| `ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q`（在 core/ 下，无路径参数以保住 `pytest.ini` 的 asyncio 模式） | **1698 passed, 9 skipped, 3 xfailed** in 456.71s，退出码 0（读自日志正文，不是后台通知） |

## [S4] Limitations / not accepted

1. **只有「确认」，没有「驳回」**：不想要的观察会一直留在待确认清单里。需要 reject/dismiss
   与其账本语义，属 C3-c。
2. 观察正文进 prompt 时仍不带引用（`runtime/runs.py:_prompt_reflection` 只注入 text），
   模型能看到确认后的句子但看不到它凭哪条产物；引用是否该进 prompt 需要真模型反馈判断，归 F1。
3. 步边界的来源存在性校验（F-4）没在本片修：一改会牵动 20+ 个用假来源跑步骤的既有测试与
   两处 e2e 的夹具，应作为 B4 授权链的独立一片做。
4. 评审面只挂在主窗聊天列一处；两窗一致性与原生行为属 D4，未验收。
5. 「反思必须带 evidence」这条约束的**写入侧**已有类型化校验，但候选的正文仍是一句人话；
   表现层与存储层词表的对齐（本仓的老问题）留待 UI 化 C3.3 时一并处理。
6. 不把本片说成「C3 完成」：归纳路径判定、驳回出口、真模型下的 usefulness 都还开放。

## [S6] 补：保留策略在真实积压规模下的成本与门（同日第二批）

触发是仓规自己：改到保留策略要跑性能与计划证据、数据量开到 ≥50k。上一批提交时这条没跑，
本批补上——结果在 50k 行（33,333 活 / 16,667 已遗忘，上限 100）下量到两处真实问题。

| 读数（语句条数与查询计划，不引用毫秒） | 改前 | 改后 |
| --- | --- | --- |
| `apply_retention()` 一次跑掉的 SQL 条数 | **33,147**（归档分支逐行 UPDATE） | **77** |
| `COUNT(*) WHERE status='active'` | `SCAN reflections` | `SCAN reflections USING COVERING INDEX idx_reflections_active_created` |
| 归档候选查询 | `SCAN reflections` + `USE TEMP B-TREE FOR ORDER BY` | `... USING INDEX idx_reflections_active_created`（无 temp b-tree） |
| 位置不变式 | — | 活行正好 100；16,667 条 invalidated 状态未动 |

改动：迁移 `0036_reflection_archive_index`（部分索引，只索引 `status='active'`，
因为容量归档永远只看活行，死行进索引只是让索引跟着积压长）；归档分支改成
「先取目标 id 集合，再按 500 行一块写」，成本从 O(溢出行数) 降到 O(溢出行数/500)。

两个必须写下来的教训：

1. **我差点把自己的探针错误当成产品缺陷。** 第一版把归档改成集合式
   `UPDATE ... WHERE id IN (SELECT ... WHERE status='active' LIMIT n)`，看到"还剩 200 条活行、
   归档数比溢出少 100"，就写成是同语句内读写同表的求值漂移。真相是探针里
   `UPDATE retention_policies SET max_rows=100` 在策略行还不存在时**匹配 0 行**，
   生效的是默认 200。新用例先把门读回来 `assert max_rows == 100`，再断言位置。
2. **解释性检查要挑能得到真读数的地方。** `explain_hotpaths.py` 用的是空库，
   `COUNT(*) WHERE status='active'` 在空库上无论有没有索引都会选扫描，所以那条断言放在
   它这里是噪声——已从热路径脚本移除，改在 33k 真实积压的用例里断言计划；
   候选查询那条留在脚本里（空库上就能证明索引被选中）。

工具链漂移（与本切片无关但影响门禁可信度，如实记）：本机 `uv run ruff` 落到了 PATH 上的
ruff **0.12.4**（`AppData\Local\Programs\Python\Python311\Scripts\ruff`），而 venv 里根本没有
ruff 可执行文件、`uv.lock` 固定的是 **0.16.8**。0.12.4 仍会跑已在 0.16 移除的 UP038，于是
在 40 个我没碰过的历史文件上报错——那不是回归，是版本错配。本批以
`uvx ruff@0.16.8 check src ../tests scripts ../scripts` 作为门禁读数（**All checks passed**），
并修掉我自己上一批提交里的 1 处 E501（`tests/test_logging_api.py:74`）。
**根因与修法（同日晚些时候查明，纠正本节先前写法）**：venv 里其实装着 ruff 包，
只是缺 `Scripts/ruff.exe`，`uv run` 找不到便回落 PATH。补 shim 就够
（`uv pip install --reinstall "ruff==0.16.8"`），修完 `uv run ruff --version` = 0.16.8 且
`uv run ruff check src ../tests scripts ../scripts` All checks passed。
先前写的「需要一次 `uv sync` 才能恢复锁版」是错的：sync 反而会剪掉不在锁里的按需安装
（pyinstaller、sqlcipher3、setuptools、pywin32-ctypes），实测已按原版本装回，
并把这两条写进 AGENTS 的「环境注意」。

### S6 Verification

| 检查 | 结果 |
| --- | --- |
| `tests/test_perf_hotpaths.py::test_capacity_archival_costs_statements_per_chunk_not_per_row`（新增：≤200 条语句预算 + 位置 + 计划断言） | 与 reflection/rekey/logging 合跑 **48 passed** |
| `scripts/explain_hotpaths.py` | `HOTPATH_PLAN_OK`（新增 `retention.reflection_archive_candidates` 一条） |
| `scripts/doc_claims.py`（迁移计数 35） | `DOC_CLAIMS_OK` |
| `uvx ruff@0.16.8 check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q`（跑期间只改文档，不动源码） | **1699 passed, 9 skipped, 3 xfailed** in 468.38s，PYTEST_EXIT=0 |
| 变异反打：把分块步长改坏 → `count` 断言立刻红（16,491,750 ≠ 33,233）；已复原并核对无残留标记 | 见本行左侧 |

