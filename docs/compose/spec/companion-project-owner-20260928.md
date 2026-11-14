# 她独有的项目：owner 语义与同意账本（2026-09-28 晚）

本片实现 `living-companion-design-review-20260928.md` 推荐方向 #2 的**首个数据纵向**：
companion 可以拥有自己的项目（首个形态：用户同意开启的起名/短故事练习），复用
SharedProject 既有的版本、贡献、取舍与 next_step，不另起第二套数据模型。
自主后台执行循环、Provider 计费步骤与 UI 面板改动**不在本片**（离线零 Provider
本就不可执行；UI 待产品决策后续片）。

## [S1] Problem

设计评审指出：若要从共同项目扩展成她独有的项目，必须先明确 owner/参与者与同意
语义，不能把 SharedProject 冒充已具备独立生活的完整数据模型。此前 `SharedProject`
没有 owner 概念：她的「自己的生活」只能停留在 `persona/registry.py` 的声明表，
任何"她做的事"都没有可执行、可恢复、可失效的承载。

## [S2] Design

四个产品决策按评审上报后由用户指示按设计文档内的保守口径先行（全部可推翻，
冒险面默认不存在）：

1. **owner**：`shared_projects.owner` ∈ {`shared`(默认), `companion`}。既有行与
   缺省行为完全不变；`companion` 行的参与者默认 `{"companion": "所有者", "user": "见证人"}`。
2. **同意**：`companion_project_consents` 追加式账本（grant/revoke 事件），
   latest-decision-wins，**按 rowid 结并列**——同 tick 的 grant/revoke 必须按插入序
   收敛，不吃 9-28 早间 `share_decisions` 时间戳加随机 UUID tie-break 的亏。
   无记录即未同意（fail-closed）。
3. **可见性**：不自动展示；`project.get/list` 带出 owner，`project.list` 新增 owner
   过滤参数，UI 后续按需取用。
4. **预算**：不在本片；推进只经由既有用户回合/InitiativeArbiter 路径，离线评测
   零 Provider。

关键闸门形状：

- `create_story(owner="companion")` 的同意检查与 INSERT 在**同一事务**内——不同意
  就不存在；
- `append_contribution / set_status / add_question / add_decision / set_next_step /
  update_question_status` 六条写路径都读出 owner：`companion actor × companion-owned`
  才过账本闸（撤销即停笔）；用户 actor 永不被闸（本主可以管理自己的库）；
  shared 项目的写路径零额外开销（owner 搭既有 SELECT 顺风车）；
- 撤销不删数据：项目与其产物保留为"确实发生过"的记录，可读、可被既有 SP-07
  forget 传播失效，她只是不能再写。

## [S3] Scope / Out of Scope

In: 迁移 0031、typed owner、同意账本、六条写路径闸门、owner 视图与过滤、
IPC `project.companion.consent`（双端协议）、评测 v4（SP-10/11/12）。
Out: 自主执行循环与计费步骤、quiet-hours 主动推进、ProjectPanel/近况 UI、
多 owner、companion 对 shared 项目的 owner 权变更。

## [S4] Files and protocol changes

- `core/src/sora/store/db.py`：`COMPANION_PROJECT_MIGRATION_ID = 0031`；
  `_ensure_column(owner)` + 单语句字面量 `CREATE TABLE companion_project_consents`；
- `core/src/sora/application/shared_project.py`：`ProjectOwner`/`normalize_owner`/
  `SharedProject.owner`（to_dict 带出）；
- `core/src/sora/application/activity.py`：如 [S2]；
- `core/src/sora/protocol/messages.py` + `packages/protocol/src/envelope.ts`：
  `project.companion.consent`（增量枚举，payload 为通用 Record）；
- `core/src/sora/ipc/server.py`：consent 处理器、create 透传 owner、list 过滤；
- `evals/shared_project_lifecycle_v1.json` v3→v4（12 例）、
  `core/src/sora/application/shared_project_eval.py`、
  `core/scripts/eval_shared_project_lifecycle.py`、`core/src/sora/evaluation.py` 注册表；
- `tests/test_companion_project.py`（新增 6 条）。

## [S5] Evaluation dataset and gates

`sora-shared-project-lifecycle-v1` v4 新增三场景：

- **SP-10 companion_consent_gate**：默认拒绝创建→grant 后可建→owner 写入数据库→
  owner 过滤把共同/她独有的项目分开（过滤检查配了双项目，不做空真断言）；
- **SP-11 companion_revoke_stops_writes**：撤销后她的写被拒、用户写不受影响、
  项目仍可读；
- **SP-12 companion_restart_resume**：她完成的产物带 evidence 与 actor、
  重启后 next_step 与 owner 都恢复。

## [S6] Performance evidence

项目写路径非热路径；owner 列搭既有 state_revision SELECT 顺风车，shared 项目
零新增往返；companion-owned 写在她本人写时多一次账本单行读（`rowid DESC LIMIT 1`）。
未新增索引（账本以 rowid 取最新，量级为用户决策次数）。无热路径/保留策略改动，
不触发 perf_all 全量义务；`perf_all --quick` 的既有门禁语义未变。

## [S7] Verification（本片实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_companion_project.py` | **6 passed**（同意门/撤销/重启/forget 传播/同 tick 插入序/IPC 往返） |
| `uv run pytest -c pytest.ini ../tests/test_shared_project_lifecycle.py ../tests/test_ipc.py ../tests/test_evaluation_catalog.py ../tests/test_evaluation.py ../tests/test_schema_upgrade.py ../tests/test_backup_listing.py` | 85 passed |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **12/12 PASS**（首跑 SP-10 抓出我的过滤检查空真缺陷——只建一个项目却断言总数 2；改为双项目后转绿，缺陷写进 [S8]） |
| `uv run python scripts/eval_all.py --only c3-shared-project-lifecycle` | `EVAL_ALL_OK`（12/12） |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（协议枚举增量后 vue-tsc/vite/tauri 全过） |
| `uv run python scripts/e2e_memory.py` | 11 步全绿 `SHELL_E2E_OK`（真实 Core/WS/浏览器） |
| `uv run python scripts/doc_claims.py` | `DOC_CLAIMS_OK`（handoff 补「30 个迁移」计数节） |
| 全量 `uv run pytest -q` | **1480 passed / 9 skipped / 3 xfailed / 0 failed**（含上述同树修复） |

**全量与同树修复补记**：全量首跑 6 failed——2 条 `test_shared_project_lifecycle_eval.py`
数据集版本固定（本片 v3→v4 引入，按 v4/12 例更新）；3 条 `test_open_retrieval_provider.py`
与 1 条 `test_episode_shared_history.py` 原型批测试属**工作区既有未提交谓语工作**的
过时假设（possession/team 原型使 embedding 输入达 37 > 32 批大小；预算夹具算出 0 条
查询被解析器拒绝），已按多批现实修绿且测试意图不变（划分不变式/预算 2/夹具
`max(1,…)` 下限/重试仍只打每批的非有限头部）。归属证据：干净 HEAD 上
open-retrieval 5/5 通过（`git stash -u` 对照后完整恢复）。工作区另载有上个会话
未提交的谓语/运行时改动，本片未动其内容。

变异抽查：同意门检查在首跑即以失败形态出现（检查自身缺陷，不是产品缺陷），
修正后全绿；`test_companion_project.py` 的六条断言覆盖 fail-closed 方向
（无记录拒绝、revoke 拒绝、非法 action 拒绝）。

## [S8] Limitations / not accepted

- 同意动作目前只有 Core/IPC 层；**UI 开关未做**（等产物可见性/入口的产品决策），
  浏览器 e2e 只证明协议可用，不证明开关体验已验收。
- 自主推进（她不依赖用户回合自己走一步）未实现——那是预算与 InitiativeArbiter
  的后续片；本片不声称"她有自主工作"。
- `companion actor` 在 shared 项目上的既有规则（完成需证据）未变，本片未重测
  （test_shared_project_lifecycle 覆盖）。
- 干净机、签名、真模型、原生双窗仍未验收；本片不改这些边界。
