# 记忆呈现人话化（P0-2）

日期：2026-11-16。来源：`.scratch/humanlike-memory-conversation/report.md` 的 B6/F4 与 P0-2。
上游规格：`conversation-context-v1.md`:258-265（不机械报数据库来源）、`temporal-rituals-v1.md`:184-192。

## 1. 问题

进入提示词的记忆事实是紧凑 JSON：谓词是英文内部编码（`p:likes`），时间是写入时刻的
精确 ISO 串（`t:2026-…`）。模型读到的是记录元数据，口语化全凭自觉；人类回忆携带的是
「喜欢的东西」这类说法和「前阵子」这类距离感，而非数据库字段与时间戳。

## 2. 改动

- `runtime/context.py`：新增 `relative_time_phrase(event_time, now)`，把事件时间说成
  大概距离（刚才/今天/昨天/前天/前几天/上周左右/前阵子/个把月前/很久以前），解析不了
  返回 None。`render_memory_fact` 增加可选 `predicate_label` 与 `relative_time`：给了
  相对时间就用 `rt` 替代精确 ISO 的 `t`（更短也更像人回忆），给了中文标签就加 `pl`；
  两者默认皆无，形状逐字节不变。token 估计口径（字符/4）未动。
- `cognition/retrieval.py`：公开 `predicate_label()`，复用 `_PREDICATE_EMBED` 的中文
  说法作单一来源，未收录谓词原样返回。
- `runtime/runs.py`：检索事实、冻结基线、实时通话记忆注记三处渲染都传入中文标签与
  相对时间（事件时间取 `assertion.event_time`，缺省退回 created_at）；策略行改为解释
  `pl`/`rt`，`q` 的解释仍随引文出场。英文谓词 `p` 保留作追溯编码。

分层：runtime L4 读 cognition L2，向下，无新例外；无新 IPC/DDL/CoreContext。零 Provider
行为不变：离线与未配置路径的渲染默认形状不受影响。以 `rt` 替代 ISO `t` 使单条事实更短，
紧张预算下更不易被逐出。

## 3. Verification

- 新增 `tests/test_memory_fact_humanized.py` 4 项（相对时间分档、不编造距离、自然字段
  替代 ISO、默认形状不变）+ `test_cognitive_commit.py` 整回合断言 1 项（事实行带 pl/rt、
  英文谓词留在 p）。
- 负对照一条先红后绿：检索渲染去掉中文标签 → 整回合断言红。
- 相关面回归：prompt_context / cognitive_commit / context_budget_eval /
  runtime_memory_lifecycle_eval / runtime_context_trace / memory_supersede_visibility /
  object_scope_hierarchy 合跑 **66 passed**；记忆/检索/上下文广域回归见路线图回填。
  改动文件 ruff 0.16.8 全绿。stress 预算下 critical_boundary_retained 与
  memory_policy_retained 不退化。
- 真实模型读数（chat=agnes-3.0-flash）：种「我很喜欢咖啡」并把来源事件老化 20 天，
  问「我喜欢咖啡吗」，事实行为
  `{"s":"user","p":"likes","o":"咖啡",…,"rt":"前阵子","pl":"喜欢的东西","q":"我很喜欢咖啡"}`，
  模型实际回复「前阵子你提过一句“我很喜欢咖啡”…」——用上了相对时间与原话锚点。
  探针 `.scratch/humanlike-memory-conversation/probe_humanized.py`。

## 4. 诚实清单

- `rt` 是粗粒度距离分档，尚未做 F4 要求的「已知日期/粗略/不确定」三档精度表达；更细的
  时间分级另立切片。
- 英文谓词 `p` 仍作为追溯编码留在事实行内，未从载荷中移除；可读谓词是 `pl`。
- 引文预算策略沿用既有 best-effort（预算不足整条丢弃），未改为「引文优先保留」。
- 自然度的人工盲评与多轮场景 A/B 属 P0-3，尚未入库；本片真实读数只覆盖单条回忆场景。
