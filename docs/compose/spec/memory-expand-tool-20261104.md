# 链式召回：memory_expand 工具 — 2026-11-04

Super-agent 借题卡与目标闭环架构 v3.2 都把「Inline & Spill + 链式召回」列为
候选：上下文只内联短引文，完整内容留在窗口外，模型按引用逐跳展开。本片把
这条通道做成模型工具 `memory_expand`。

入口设计的前提：`render_memory_fact`（runtime/context.py）有意不在提示词里
渲染断言 id（每个字节都参与预算竞争，uuid 每条 40 字节不可接受）。因此工具
走双入口，提示词字节成本保持为零：

- `query`（发现）：按查询词取最相关的至多 3 条事实，每条给完整记录；
- `fact_id`（逐跳）：展开指定的一代事实。结果里的 `assertion.id`、
  `superseded_by`、`previous_versions[].id` 就是下一跳的输入，
  修正链不需要提示词携带任何 id。

## 范围

- `core/src/sora/capability/tools.py`
  - 新增 `_memory_expand_tool` + `ToolSpec(name="memory_expand",
    toolset="core", risk="low", requires_approval=False)`，进入 core 工具集。
  - 单次展开有界：出处证据内容每条 ≤400 字符（截断带显式
    `content_truncated` 标记）、出处 ≤6 条、旧版本 ≤8 条，超出部分用
    `sources_hidden` / `previous_versions_hidden` 计数交代；提示层的
    P0-2 工具结果预算照常兜总尺寸，这里不重复一套尺寸计算。
  - `query` 与 `fact_id` 二选一：都给或都不给当场 `ValueError`（exactly
    one 门）。未知 id、已删除、已遗忘、查无结果返回 `found=false`，这四者
    是正常的空读，按成功返回交给模型如实回应。
  - `ToolRuntime` 增可选 `memory` 注入（CognitionStore），与 `skill_store`
    同一纪律：模型只带 id/query，不持有 store。未接线的调用以可读错误
    当场失败（`memory read is not wired`）。
- `core/src/sora/app.py`：装配处传入 `memory=cognition`。
- `tests/test_memory_expand_tool.py`（新增，11 条）：取代链双向读回、
  `assertion:` 前缀归一、未知 id 空读、超长证据截断标记、未接线失败、
  参数门、core 工具集可见性、query 发现 + 逐跳接续、查无结果、参数歧义
  拒绝、真实 run 循环回灌（脚本模型第一轮调用工具，第二轮在 history 里
  读到完整出处与修正链）。
- `tests/test_tool_registry.py` / `tests/test_realmodel_tools.py`：工具面
  计数与顺序同步（visible_names 按字母序返回，memory_expand 排第一）。

## 语义

- 只读：不写任何表，不触发提取，不占任何额度；`risk=low`、无需批准，
  与 `notify` 同级。
- 多值谓词（likes 等多个值并存）没有取代链；取代链只在单值谓词与反义
  矛盾路径形成（store 的既有语义，本片不改写路径）。
- 检索入口复用 `search_active`：只发现 active 事实；历史版本经由修正链
  的 id 逐跳到达。发现与轮内检索同源，模型看到的事实与工具深挖的事实
  不会分叉。
- 离线默认（offline-v1）`supports_tools=False`，工具不出现在 defs 里，
  行为零变化。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_memory_expand_tool.py`
  → 11 passed。
- 工具面合跑：`uv run pytest -q -c pyproject.toml ../tests/test_tool_
  registry.py ../tests/test_realmodel_tools.py ../tests/test_m1_tools.py
  ../tests/test_memory_expand_tool.py ../tests/test_capability_gating.py`
  → 50 passed。
- `uv run pytest -q -c pyproject.toml ../tests/test_architecture_layers.py`
  → 3 passed。
- `uv run ruff check src ../tests` → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4400 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-memory-expand.log`；套件启动于本片代码冻结之后，
  期间无源码改动）。

## 诚实清单（未做项）

- 「上下文内联摘要 + id」的原始 Inline & Spill 形态没有做：给每条事实加
  id 的提示词成本没有先在 stress 预算档下量过，本片先用零成本入口把链路
  打通；是否给上下文加 id，等有真实的「模型想跳但没入跳」读数再立项。
- query 发现走 `search_active` 的词面与既有排序；语义检索（embedding）
  开启时自动受益，关闭时不引入新依赖。
- 每次发现返回至多 3 条、每条出处 ≤400 字符是常量，不可配置；3 条对
  「深挖一个话题」够用，批量导出场景由 `memory.explain` IPC 覆盖。
- 工具结果进对话预算的方式沿用 P0-2 既有路径，本片没有新增预算维度。
