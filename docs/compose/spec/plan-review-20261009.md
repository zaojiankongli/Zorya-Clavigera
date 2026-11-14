---
feature: plan-review-20261009
status: review-of-record
updated: 2026-10-10
authority: session-audit（优先级判定仍归 sora-overall-plan.md §0.3）
baseline: 0868b2b
---

# 计划审查与工程 backlog 汇总（2026-10-09）

应「全面负责开发和计划：先审查计划是否合理、是否需更新，再补全需求/接口/实现文档，
最后多开子 agent 执行」的要求，本轮对
[唯一交付路线图](../../spec/sora-overall-plan.md)做一次全量审查。
审查依据：路线图全文（1816 行，含至 2026-10-09 的增量）、
[handoff §6.80–6.110](handoff-20260922-perf-polish.md)、
今日 [entity 来源传播切片](entity-source-propagation-20261009.md)，
以及本轮在本机实跑的基线验证（见文末 Verification）。

## 1. 总体判定：计划骨架合理，不需要推翻；需要三类更新

1. **元信息过期**：frontmatter `updated: 2026-09-29`，但正文增量已写到
   2026-10-09（care/entity 来源传播、门禁令、壳 cargo 门）。已随本审查改为
   `2026-10-09`。
2. **§0.3 开放项表停在 2026-10-04/05 实况**：perf_all 行仍写 23/23；
   2026-10-06/07 之后注册成员为 **24**（§6.107 shell-cargo-test 接入、
   §6.108 六条门产物计数），本轮源码计数核实（`sora/performance.py`
   `DEFAULT_PERFORMANCE_REGISTRY`，24 个 `PerformanceSpec`）。
   `KNOWN_UNCOVERED_PROPAGATION` 已于 2026-10-09 清零
   （`cognition/sources.py:262`，空 dict 成为被断言的正向不变量）。
   表本身优先级判定不变，已补一段 2026-10-09 刷新说明。
3. **工程债散落在增量正文**：§11.4 约 30 条增量、§11.5/§11.7/§11.8/§11.9
   各自的「仍开放」句里埋着十几项可工程收口的债，没有单一清单。
   第 2 节把它们汇总成快照表（来源均可回指路线图表述），执行时逐项回填。

结构性问题另记一条（不在本轮处理）：路线图是 append-only 生长，
§12 尾部存在乱序追加——文件最后一段（16/36 真实 Provider 读数）其实
**早于** §11.4 正文里 36/36 的 2026-09-26 校准段，顺读会误判最新状态。
建议下一次文档专项做一次「历史增量下沉到切片文档、路线图只留状态摘要」
的整理（需同步跑 `doc_claims.py` 防链接腐烂）；本轮只记录不动正文。

## 2. 未结项汇总快照（2026-10-09；闭项时回填路线图正文并勾销本行）

### 2.1 工程可收口（无需用户/外部条件）

| # | 项 | 来源 | 归属 |
|---|---|---|---|
| ~~E1~~ | ~~被抢占/超时步骤结果无 checkpoint~~ **已闭（2026-10-10，S-A `93e0f47`，[S5] 已回填）** | §11.5 B4 剩余（2026-10-04 增量） | 11.5 |
| ~~E2~~ | ~~`validate_refs` 跨 owner 合并（3.0 条/轮，AI 回合 SQL 最大单点）~~ **已闭（2026-10-10，S-B `f9c1c0c`：3.0→2.0 条/轮、基线 819→809）** | §11.4「仍未做」多轮重申 | 11.4 性能债 |
| ~~E3~~ | ~~object scope 层级化（同修「她住哪个小区」粗粒度与「她喜欢颜色」打平两类）~~ **已闭（2026-10-10，S-C `f5d9808`）** | §11.4 第二轮增量 | 11.4 质量债 |
| ~~E4~~ | ~~反过拟合自查升级为 `(subject, predicate, object_scope)` 三元组去重~~ **已闭（2026-10-10，随 S-C 落地并当场抓出两处历史近邻）** | §11.4 第二轮增量 | 11.4 测试基建 |
| ~~E5~~ | ~~`_DOUBLE_NEGATION` 形容词/否定前缀仍硬写（声明族 bug 类残余）~~ **已闭（2026-10-10，`4156152`：登记项实为族覆盖缺口——regard 动词族不在守卫内，[S5] 已回填；「硬写」早已由 `b11f900` 闭掉）** | §11.4 round-3/4 收口 | 11.4 质量债 |
| ~~E6~~ | ~~prompt 只注入正文不带引用（证据引用注入）~~ **已闭（2026-10-10：q 引文注入 + 预算感知截断，LIFE-04 预算回归当场抓到并修，[S5] 已回填；真实模型是否善用 q 归 F1）** | §11.9 C3-b 增量（归 F1，但离线可先行） | 11.9/F1 |
| ~~E7~~ | ~~watermark 逐事件续传暂无调用方——接线或明确降级~~ **已闭（2026-10-10 判定降级：无消费者、Core 契约按需保留、防复活 pin；决策与判定理由见 `watermark-downgrade-decision-20261010.md`）** | §11.5 D2-b 增量 | 11.5/D2 |
| ~~E8~~ | ~~口型与 speaking 生命周期（依赖 11.8 渲染器已就位）~~ **已闭（2026-10-10：播放层 AnalyserNode 包络驱动口型 + speaking 生命周期源，渲染器 max 合并两源；零 Core 改动，[S5] 已回填；真 viseme 与真机目视另计）** | §11.7 增量 | 11.7/11.8 |
| ~~E9~~ | ~~Referential Act 高亮、共同阅读进度~~ **已闭（2026-10-10：判定收窄为共同注意对象高亮 + SharedActivity 贡献步进进度（判定理由见切片 [S1]）；store 首次接 IPC/壳面，五命令 + e2e 八步，[S5] 已回填；指涉链解析与真模型阅读位置未立项/F1）** | §11.8/§11.9 增量 | 11.8 |
| ~~E10~~ | ~~跨日成长场景（脚本化场景可先行，真人多日另计）~~ **已闭（2026-10-10：`scenario_cross_day.py` 14 步四域时间线 + pytest 烟测防化石；真人多日归 H1，30/90 天仿真归 11.10，[S5] 已回填）** | §11.9 增量 | 11.9 |
| ~~E11~~ | ~~`observations` 表：无生产读面、无来源传播——接读面（先补来源）或显式退役~~ **已闭（2026-10-10 判定退役：迁移 0040 DROP + Perception 删除 + 防复活双 pin；判定理由见 `observations-retirement-decision-20261010.md`，[S5] 已回填）** | entity 切片 [S4]、handoff §6.110 | 11.1 衍生 |
| ~~E12~~ | ~~perf_all 自动触发（仓库无远端无 CI，只能手动收口）~~ **已闭（2026-10-10：本地 pre-push hook + opt-in 安装器 + 约定行；quick 档阻断 push、显式跳过公告；不假装 CI，[S5] 已回填）** | §0.3 P2 行 | 基建 |
| ~~E13~~ | ~~路线图结构整理~~ **轻量版已闭（2026-10-10：11.5/11.7/11.8/11.9 四节补「状态快照（波次二后）」行，全部进行中节与 11.4 一致；doc_claims 绿。下沉式大整理维持未做——需配全文引用扫描防链接腐烂，单独专项）** | 本文 §1 | 文档基建 |

### 2.2 需用户判定 / 真人 / 外部条件（工程不能代替）

| # | 项 | 卡在哪 |
|---|---|---|
| H1 | D4 原生实测 N1–N9 / A1–A5（含 E3 实际出声） | 只有真人 + 这台机器（§0.3 P0） |
| H2 | F1 真模型预算路径 | 花钱要用户点头（网关本机已配置） |
| H3 | F2 干净机、生产签名、实际更新渠道、真实双机恢复 | 外部条件 |
| H4 | 离线档位是否应约束 embedding | 产品判定（§0.3 P1，别与通道错配混谈） |
| H5 | 真实 ASR 听写/试听九步人工清单（[S7]） | 真人 + 已配置 Provider |
| H6 | 加密备份跨设备恢复、Windows Hello | 第二台设备 / 产品决定 |

## 3. 本轮执行决策

按「先补文档、再并行执行、串行合入」的仓规（涉及共享 schema/运行时由单一
集成负责人合入），选 E1、E2、E3 为第一波。选择理由：三项都是路线图里
**预登记过完成判据**的债（不是新发明），全部纯 Core 可离线验证，
且写集天然不相交：

| 切片 | 主要写集 | 迁移 | 冲突面 |
|---|---|---|---|
| S-A step checkpoint（E1） | `application/activity_execution.py`、`activity_budget.py`、`store/db.py`、`tests/test_activity_step*` | 0039（新增） | 唯一动 db.py 迁移的切片 |
| S-B validate_refs 合并（E2） | `cognition/sources.py`、`cognition/commit.py`、`runtime/runs.py` 提交路径、`tests/test_cognitive_commit.py` | 无 | 唯一动 runs.py 的切片 |
| S-C object scope 层级化（E3，顺带评估 E4） | `cognition/object_scope.py`、`interpretation.py`、`retrieval.py` 资格门、`evals/`、`tests/test_query_interpretation.py` | 无 | 与 S-B 同在 cognition 包但不同文件 |

流程：每片先出实现文档（沿用切片格式 [S1]–[S4]，含需求、接口契约、
验证计划），由本负责人评审后再动代码；实现由三个子 agent 并行，
合入顺序 S-A → S-B → S-C，每次合入跑最窄有意义门，全部合入后跑
全量 pytest + `eval_all.py` + ruff + `doc_claims.py` + `perf_all.py`
（完整或 --quick 视时长），读数回填各自 [S5] 与路线图对应节。

E5–E12 排第二波（E6 引用注入、E8 口型生命周期为次优先候选）；
H 类项目保持等待用户/外部条件，不以任何 mock 冒充。

**波次一收口（2026-10-10）**：S-A/S-B/S-C 全部实现、过门、按序合入
（`93e0f47` → `f9c1c0c` → `f5d9808`），E1–E4 勾销。集成长尾两项如实记录：
① S-A 落迁移时漏改 handoff 迁移计数，`doc_claims.py` 在集成轮抓到，
`3257a50` 补上（37→38）；② 执行方式偏离本文「三个子 agent 并行」的
预案——实现级子 agent 连续四次早退无产出，改为集成负责人串行实现
（S-A→S-B→S-C），子 agent 仅用于小型有界探查。写集不相交的设计照旧
成立（S-B 实际零改 runs.py，比预案更窄）。集成门读数见三份 [S5] 与
路线图 2026-10-10 增量。

**波次二开工顺序（2026-10-10 刷新，替代 §3 原「次优先候选」一句话）**：
按「纯 Core 窄门先行、动壳批次集中、判定项不混工程」排序：

| 批 | 项 | 理由与门 |
|---|---|---|
| 1 | E5（`_DOUBLE_NEGATION` 声明族残余）+ E7（watermark 接线或显式降级） | 纯 Core、零壳改动、写集不相交可并行；E5 与 11.4 round-3/4 同 bug 类（`test_salience_cues` 172 条守卫已在位，变异纪律照 S-C 标准）；E7 是决策型小片（接线 vs 降级二选一，不留「暂无调用方」悬置） |
| 2 | E6（证据引用注入） | 离线可先行、归 F1 前置；写集在 runtime prompt 装配 + 引用渲染面；波次一的 render_memory_fact g 字段先例证明「说明随字段走」能守住预算门（LIFE-04 教训） |
| 3 | E8（口型/speaking 生命周期）→ E9（Referential Act 高亮、共同阅读进度） | 都动壳，集中一批跑全壳门（shell_build + e2e 五旅程 + cargo test）；E9 依赖 E8 的渲染器生命周期语义，顺序不可换 |
| 4 | E10（跨日成长场景） | 脚本化场景先行；真人多日部分归 H 类，不混入 |
| 判定前置 | E11（observations 接读面或退役） | 先产品判定（与 H4 同类不混谈）：接读面必须先补来源传播，退役则显式删表迁移——两个方向都是工程可执行，但方向选择不是 |
| 基建 | E12（perf_all 自动触发）+ E13（路线图结构整理） | 无远端无 CI 的现实下做本地半自动（git hook / 计划任务约定），不假装 CI；E13 下沉式整理单独专项，跑 doc_claims + 全文引用扫描防链接腐烂 |

**波次二收口（2026-10-10）**：E5–E13 全部闭项，九个提交
（`4156152` → `8f41143`）。要点：E5 修正登记项实为族覆盖缺口（regard
动词族补进守卫）；E7/E11 两个降级/退役判定（watermark 无消费者、
observations 无账死表），判定理由各入决策文档；E6 当场抓回 LIFE-04
预算回归并改预算感知截断；E8/E9 补壳面（口型生命周期、共同活动
IPC+UI）；E10 场景驱动器 + 防化石烟测；E12 本地 pre-push 门（不假装
CI）；E13 轻量快照整理。集成长尾如实记录：① pytest rootdir 陷阱在
定向回归复现一次（`-c pyproject.toml` 修）；② E11 批量替换曾弄坏
import 尾逗号（3 收集错误当场修）；③ E12 裸 bash 在 pytest subprocess
解析到 WSL 启动器（测试固定 Git Bash 路径）。全量 pytest 最终轮
**1879 passed / 10 skipped / 3 xfailed**（波次一基线 1809 + 70，含 E12
hook 测试与 1 个 Git-Bash 路径 skip），eval_all 827 cases 0 failed，
perf_all 完整档 25 步 OK、quick 档收尾复跑 OK。H 类（D4/F1/F2/H5）一项未动，不以 mock
冒充。

每片沿用波次一流程：实现文档（[S1]–[S4] + 预注册数字/变异）→ 评审 →
最窄有意义门合入 → 波次末统一集成门（全量 pytest + eval_all + ruff +
doc_claims + perf_all + protocol 漂移）→ [S5] 回填。数字纪律：文档只写
当轮命令输出，历史数字标注「当时」。

三份实现文档（本轮由子 agent 并行起草，评审后为准）：

- [step-checkpoint-design-20261009.md](step-checkpoint-design-20261009.md)
- [validate-refs-merge-design-20261009.md](validate-refs-merge-design-20261009.md)
- [object-scope-hierarchy-design-20261009.md](object-scope-hierarchy-design-20261009.md)

## 4. 对既有硬约束的复核（无违反）

本轮审查核对了 AGENTS.md 硬约束与路线图的一致性：SQLite 单机事实库、
零 Provider、ADR-06 token 不进 URL/日志、ADR-09 数据目录、Vault 双模式、
语义 Presentation、记忆/情绪状态归属、Reflection 带 evidence——
最近增量（care/entity 传播、门禁令、cargo 门）均在约束内工作，
未发现需要修订约束的事实。计划审查结论：**合理，按第 2/3 节更新后继续执行**。

## Verification（本审查自己跑的）

- 环境：本开发机（Windows），HEAD `0868b2b`，工作树干净（`git status` 核实）。
- `uv run ruff --version` = **0.16.8**（与 uv.lock 锁定一致，排除旧 ruff 假读数）；
  `ruff check src ../tests scripts ../scripts` **All checks passed**。
- 全量 `uv run pytest -q`：**1771 passed, 9 skipped, 3 xfailed**（300.0s），
  与今日 entity 切片 [S5] 宣称逐位一致（收/跑一致）。
- `DEFAULT_PERFORMANCE_REGISTRY` 源码计数 **24** 个 `PerformanceSpec`
  （这是注册数，不是执行读数；本轮**未**跑 perf_all / eval_all / shell build，
  最近完整读数为 handoff §6.102 的 23/23（2026-10-06）与今日
  `eval_all.py` EVAL_ALL_OK 790 cases）。
- 本文档为纯审查记录，未改任何生产代码；路线图仅改 frontmatter 日期与
  §0.3 一段刷新说明（独立提交，`doc_claims.py` 随执行波次跑）。
