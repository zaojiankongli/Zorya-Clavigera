# E10 设计：跨日成长脚本化场景（2026-10-10）

- 状态：设计-待实现（波次二批 4；完成后回填 [S5]）
- 服务目标：11.9 增量尾部「跨日成长场景仍开放」；plan-review §2.1 E10
  行（脚本化场景可先行，真人多日归 H 类不混入）
- 验收锚点（路线图原文）：11.5「脚本场景与跨日实际使用共同验证同一
  事件对记忆、情绪、关系和活动的影响一致」；11.9 验收「多日场景验证
  成长与边界」「容量压力下保留承诺与必要来源」
- 不做：真人多日（H1）；30/90 天墙钟仿真（11.10 发布验收范围，需要
  日历粒度虚拟时钟，另计）；真模型成长轨迹（F1）

## [S1] Problem

跨日一致性目前只有**单点**证据：`test_story_continues_across_days_on_
same_episode`（episode 一条）与 lifecycle eval 的 late-evidence 用例。
「同一事件对记忆/情绪/关系/活动的影响跨日一致」没有可重复跑的
**场景级**驱动器：一条脚本按时间线投喂事件（Day1 建立事实/情绪/
约定/共同活动 → 跨日 → Day2 追问、修正、遗忘、恢复），断言四域
读数随时间线的演化符合产品语义。没有它，跨日回归只能靠每片各自
的定向测试拼图，交互域之间的跨日影响（Day1 的约定影响 Day2 的
主动候选；Day1 的情绪事件在 Day2 重读不再强化）无人看护。

## [S2] Design

**一句核心**：新增 `core/scripts/scenario_cross_day.py`——脚本化场景
驱动器，用 `FakeClock` + 真实 SQLite + 真实各域 store（不是 mock），
按声明的时间线执行步骤并逐断言；退出码即门，`PERF/SCENARIO_OK`。

### 场景时间线（Day1 → Day2 → Day3，产品语义逐条对应）

Day 1（建立）：
1. 用户自述事实（「我叫阿策，我喜欢猫」）→ assertion 入库带证据。
2. 边界声明（「我对噪音敏感，这是重要边界」）→ salience critical。
3. 相处约定（「每天晚上十点后别主动找我」）→ agreement 入库。
4. 共同经历提交（episode：标题+摘要）。
5. 情绪事件（「今天很开心」）→ appraisal 记录。

Day 2（跨日演化——每个断言对应一条产品语义）：
6. 跨日重启语义：新 store 实例同一 DB（进程内模拟重启，数据不丢）。
7. 追问记忆（「我喜欢什么」）→ 检索命中 Day1 事实，confidence 不衰减。
8. 修正（「其实我更喜欢狗」）→ 旧事实 superseded 非 deleted，可追溯。
9. 重读情绪事件 → **不自动强化**（episode 既有语义，场景级复验）。
10. 约定生效：quiet hours 窗口内 initiative 仲裁被 gate（时间线把
    FakeClock 拨到 22:30）。
11. 边界仍在：检索「我对什么敏感」→ critical 边界命中。

Day 3（保留与遗忘）：
12. 遗忘传播：forget Day1 的自述证据 → 相关 assertion 墓碑、
    episode 关闭，Day2 的修正（不同证据）不受牵连。
13. 归档恢复路径可达（archived 反思可 restore——容量语义冒烟）。

### 契约细节

- 驱动器**只组装既有 store**（CognitionStore/JointAttentionStore/
  SharedActivityStore/AppraisalEmotionStore/关系/约定/reflection），
  零产品代码改动；FakeClock 拨针即跨日（时间戳来自 clock，非 sleep）。
- 断言失败输出「步骤号 + 语义名 + 实际读数」，退出 1。
- 场景注册进 perf_all？**不进**（它是正确性场景不是性能测量；单独
  命令 + 文档记录）。但它进 `tests/test_temp_root.py` 的栅栏谓词
  范围（建临时根必须固定 scratch root——脚本入口调
  `pin_scratch_root()`）。

### 测试（预注册）

- 场景脚本自身即测试（13 步断言）；另加一个 pytest 烟测
  `tests/test_scenario_scripts.py`：以 subprocess 跑脚本断言退出 0
  （防「脚本在树上但没人跑」的 ui.e2e 化石病——它能被 pytest 全量
  收编）。
- 变异反打（≥2）：M1 场景里删掉第 9 步重读断言（重读强化回归
  不可见）→ 需要红法：M1' 直接改产品行为（appraisal 重读 +强化）
  场景红——产品行为变异太重，改用**断言删除不导致全绿**的自检：
  脚本末尾自报「assertions=N」，pytest 烟测断言 N ≥ 13（删断言
  场景仍绿但 N 变小 → 烟测红）。M2 时间线不拨钟（Day2 用 Day1 的
  时刻）→ quiet hours gate 断言红（10 号步）。

## [S3] Verification（计划）

- 定向：`uv run python scripts/scenario_cross_day.py` 全 13 步绿；
  `tests/test_scenario_scripts.py` 烟测绿。
- 集成：全量 pytest（+1 烟测）、ruff（scripts 在 lint 范围）、
  doc_claims、`tool_reliability.py`（改了 scripts/）。
- 不跑：eval_all/perf_all（零产品代码改动；场景不是测量）。

## [S4] Limitations / not accepted

1. 进程内模拟重启 ≠ 真实进程重启（OS 级状态、连接池、信号处理不在
   面）；真实跨日重启归 H1 真人多日与 11.10 发布验收。
2. 时间线是 FakeClock 拨针，不模拟睡眠/唤醒事件；30/90 天日历仿真
   与资源增长检查是 11.10 范围。
3. 场景覆盖四域的**代表性**交互，不是穷举；新跨日语义出现时应扩展
   时间线（脚本头部注释写扩展点）。
4. 无真模型：Day2 的「追问」走词法检索断言，不断言模型生成文本。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。零产品代码改动（纯场景脚本 +
  烟测；`pin_scratch_root` 入口固定根，过 `test_temp_root.py` 谓词门）。
- 场景 `core/scripts/scenario_cross_day.py`：14 步全绿
  （SCENARIO_CROSS_DAY_OK），覆盖 Day1 建立（事实/边界/约定/共同
  经历/情绪）→ Day2 演化（重启检索/修正 supersede/重读不强化/
  quiet-hours 门与本地钟一致/边界在场）→ Day3 保留与遗忘
  （forget 牵连同源不伤修正/归档恢复 fail-closed 探针）。
- 与 [S2] 的时间线偏差（如实记录）：quiet-hours 步骤不用 FakeClock
  拨钟——`InitiativeArbiter.decide` 按设计用 `now.astimezone()` 机器
  本地钟，进程内无法可控拨本地钟（Windows TZ 不可靠）；改为**双向
  条件断言**：决策必须与真实本地小时一致（窗内→quiet_hours 拒绝、
  窗外→allowed），两个方向都是一致性检查，与钟矛盾即红。FakeClock
  场景驱动留待 30/90 天仿真（11.10 范围）。
- 烟测 `tests/test_scenario_scripts.py`：subprocess 跑场景断言退出 0 +
  `SCENARIO_CROSS_DAY_OK` + PASS 步数下限 14 + 四条载重读数语义词
  抽查（防「树上没人跑」的 ui.e2e 化石病）。
- 变异反打（如实记录）：M-A quiet-hours 一致断言反转 → 场景步 9 红；
  M-B 删步（floor 抓）与 M-B2 掏空步（条件改 True）——**掏空未被
  抓住**（PASS 行本身携带语义词，抽查对掏空无效；floor 只防删除）。
  这是本门禁的诚实边界：防删不防掏空，已写在烟测注释与本文；防
  掏空需要每步输出真实读数（detail 必填化），收益低于噪音，不做。
  复原后零 MUTATION 残留。
- 场景实现过程中当场修的三处 API 形状（如实记录）：evidence_refs
  要 `kind:id` 形态（`evidence:{id}`）；appraisal perspective 枚举是
  `inferred_user` 不是 `user`；`restore_archived` 在 RetentionStore
  不在 ReflectionStore，且对未归档 id 返回 None（fail-closed 即契约，
  探针用它）。
- 范围收窄（如实记录）：时间线不装 SharedActivity/JointAttention 与
  ReflectionStore 的直接步骤——共同活动的跨日语义由 E9 的 e2e 与
  `test_shared_activity*.py` 覆盖，反思容量由 retention 测试覆盖，
  场景不重复假装覆盖（装配未用变量被 ruff F841 抓出后删除，而非
  硬造步骤）。扩展点写在脚本头部注释。
- 门（实际执行）：场景 14 步；烟测 1 passed（含语义词抽查）；
  `tool_reliability.py` OK；全量 pytest **1853 passed / 9 skipped /
  3 xfailed**（E9 后 1852 + 1 烟测）；ruff 全绿（三处 F841 未用
  装配当场清——它们本来就是这个收窄判断的信号）；doc_claims OK。
