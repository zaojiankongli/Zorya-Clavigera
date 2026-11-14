---
feature: project-disagreements
status: implemented
updated: 2026-10-14
implementation-baseline: 142cd72
implementation-state: verified-full-suite
---

# §10 disagreements：分歧与决策分家，「不替用户决定」有了承载

归宿[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §10](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§10 共同项目字段块九项里，decisions（`project_decisions`，0026 完整
CREATE 先例）与 unresolved_questions（`project_questions`，0007 建表 +
0026 补列）都有表承载，唯独 **disagreements 零实现**——而 §10 规格
line 224 明确要求「需要用户选择时进入 waiting，不替用户决定」：
用户表态之前，双方立场应当被记下来；表态之后，立场收敛成决策。
没有分歧表，这条 waiting 纪律没有任何可核对的承载物。

上一切片（§13 owner 红线）探察顺带确认：`set_goal_status` 不装
owner 门——唯一生产调用方是 IPC `goal.status`（用户的手），装门会
挡住用户管理自己的目标；缺的原语是操作者身份，不是一刀切的门。
记录为不做。

## 2. 契约

- **分歧 ≠ 决策**：disagreement 是仍站着的立场（谁、持什么观点），
  decision 是已做出的选择。settle 之后立场收敛，但**分歧行保留可见**
  （status='settled'）——立场是项目历史的一部分；这与 questions 读面
  只显示 open 刻意不同。
- **DISAGREEMENT_STATUSES = {"open", "settled", "invalidated"}`** 闭集，
  无 proposed 半死态；born open only（没有「提议中的分歧」这种东西）。
- **`add_disagreement(project_id, *, topic, position, actor="companion",
  source_evidence_id=None)`**：topic/position 双必填（空 → ValueError）；
  默认 actor=companion（她维护项目台账，分歧多半是她先发现的）；
  项目不存在/非 active/未同意 → 拒；revision bump；返回 dict。
- **`settle_disagreement(project_id, disagreement_id, *, actor="user",
  source_evidence_id=None) -> bool`**：单条带 `AND status = 'open'`
  守卫的 UPDATE；missing/inactive/非 open → False（不抛）。
  **单层守卫够用的理由**：IPC handler 把 False 先转成 project_error、
  再展示 state——没有会被吞掉的 entry 异常（§13 教训的镜像，那里
  accept 返回 get_goal 不查 rowcount，UPDATE 空转被误读成成功）。
- 读面：get_project 带 disagreements（status != 'invalidated'，
  ORDER BY created_at DESC，LIMIT 与 questions 同款）。
- 协议：`project.disagree.add` / `project.disagree.settle`（command），
  无新 event。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 迁移 0049 | `db.py::_apply_0049_project_disagreements`（CREATE TABLE + 索引 idx_project_disagreements_project(project_id,status,created_at)） |
| 闭集/数据类 | `shared_project.py::DISAGREEMENT_STATUSES`、`Disagreement` frozen dataclass + SharedProject.disagreements + to_dict |
| 写路径 | `activity.py::add_disagreement` / `settle_disagreement` |
| 读面 | `activity.py::get_project`（disagreements SELECT + 装配） |
| 协议 | `messages.py::PROJECT_DISAGREE_ADD/SETTLE` + generate_protocol 重生成 |
| IPC | `handlers/project.py::project_disagree_add/settle`（False → project_error） |
| 测试 | `tests/test_project_disagreements.py`（12） |

## 4. 不做

- **不做争议解决建议**：settle 只记录「分歧已收敛」，不记录她建议
  了什么（建议是模型层的事，台账只记结果）。
- **不做 invalidated 的正门**：invalidated 只能直改数据库（测试里
  这么造），没有 IPC 路径——「这条分歧作废了」的真实触发条件尚未
  在产品里出现，先不发明。
- **不动 set_goal_status 的 owner 语义**（见 §1）。
- **壳侧无分歧 UI**；shell 不消费 project.disagree.*（既有事实）。

## 5. 验证计划（预注册）

1. `tests/test_project_disagreements.py`：状态闭集==三态；记录+读面
   （topic/position/actor/status open）；topic/position 双必填不留行
   （直查 COUNT）；invalid actor 拒；missing project 拒；多分歧共存
   （集合断言不赌并列顺序——FakeClock 并列教训）；settle 保留行可见
   且 status settled；二次 settle/missing/missing project 皆 False；
   invalidated 离开读面（直 UPDATE 造）；fresh 迁移有表+索引；
   WS 全链（create→add→state→settle→二次 settle error）；结构 pin：
   settle 源码含 `AND status = 'open'`。
2. 负对照两层：A 废 add 必填检查 → 必填测试红；B 删 settle UPDATE
   守卫 → 二次 settle 测试转红。
3. 门：定向 → ruff 全范围 → doc_claims（迁移 48）→ 全量 argless。

## 6. 实现记录

### 6.1 三处判断

1. **分歧与决策分家而不是给 decisions 加个 status**：决策是不可变
   的既成事实（0026 起 typed immutable），分歧是会收敛的活立场；
   硬塞进一张表会让「决策不可变」的纪律出现一条反例。
2. **settle 后保留行**：立场是项目历史——「我们曾经在这个点上
   分歧过」本身就是共同项目叙事的一部分；invalidated 才是删除线。
3. **add 默认 actor=companion**：台账维护者是她；用户直接表态的
   场景将来若出现，再把 actor 提为必填（现在发明是猜测）。

### 6.2 负对照读数（两层各承重）

- A（`if False and (not topic or not position)` 于 add_disagreement）→
  **1 红**：test_topic_and_position_are_both_required DID NOT RAISE。
- B（settle UPDATE 删 `AND status = 'open'`）→ **2 红**：二次 settle
  返回 True 而非 False + WS 断言失败。**结构 pin 被 docstring 骗过**：
  docstring 里也写着同一子串，删掉 SQL 行后 source 检查仍为真——行为
  测试抓住了它（§explain 教训的镜像：上次 docstring 撞 pin 禁词，
  这次 docstring 帮 SQL 打掩护）。
- 恢复后 `git grep NEG-CONTROL` 零残留，12 全绿。

### 6.3 Verification（定向）

- `tests/test_project_disagreements.py` **12 passed**；
- 相邻回归 61 passed：shared_project_lifecycle / ipc / ipc_dispatch /
  goal_types（位置 pin 第五次移动 0045→…→0049）/ perf_hotpaths；
- ruff 全范围 `All checks passed!`；
- generate_protocol 已跑；
- doc_claims：迁移 **48** + DOC_CLAIMS_OK（handoff §6.120 声明处）。

### 6.4 教训

- **get_project 返回的是 dict 不是 SharedProject 对象**：初版测试
  `project.to_dict()["disagreements"]` 4 处全红——公开契约早已调过
  to_dict。摸读面返回形状先看签名再写断言。
- **结构 pin 的子串必须选 docstring 不会复述的形态**：B 负对照里
  pin 被 docstring 的同名子串骗过，是行为测试兜的底。
- **新增表必须同步 ADR §5 表组**（AGENTS「ADR 与表」条款）：
  `project_disagreements` 建表后没登记进
  `companion-architecture-v2.md` line 293 的 shared_projects 行
  「实际」列，`test_adr_tables.py` 双向核对当场红——已补登记
  （表名 + 用途列「分歧」）。迁移三处登记之外的第四处，凡是
  CREATE TABLE 都躲不掉。

### 6.5 末道门

- 首轮全量：**2388 passed / 1 failed / 10 skipped / 3 xfailed**——
  唯一失败 test_adr_tables（ADR §5 未登记新表，见 §6.4），当场
  修复并单测验证绿；纯文档改动，零源码。
- 重跑全量（回填用）：**2389 passed / 10 skipped / 3 xfailed**
  （上一切片 2377 + 新增 12，对账吻合，1072.39s）。
