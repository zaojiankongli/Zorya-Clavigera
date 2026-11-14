# _split_statements 的触发器体 CASE...END 嵌套 — 2026-11-09

`split-statements-boundary-20261111.md` 的诚实清单里留着一条：触发器体内
出现 CASE...END 时，CASE 的 END 会被当作触发器体结束，后续体内分号被切成
语句边界。本片补上嵌套计数，让含 CASE 的触发器迁移脚本也能走 `_split_statements`。

## 改动

- `core/src/sora/store/db.py` 的 `_split_statements` 增加 `body_started`
  与 `case_depth` 两个状态。体的 BEGIN 出现后，每个 CASE 把层数加一，END
  先闭 CASE，层数归零后的 END 才结束触发器体。BEGIN 之前的 WHEN 子句里
  的 CASE...END 不参与计数，避免把声明段误判成体。语句边界分号重置全部
  状态。docstring 同步写明 CASE...END 的判定。
- `tests/test_split_statements.py` 增加 6 条：单 CASE 触发器整条成一句、
  嵌套 CASE 层数配平、WHEN 子句 CASE 不干扰体判定、含 CASE 触发器之后的
  语句照常切分、普通语句里的 CASE 分号仍是边界（回归保护）、字面量与
  注释里的 CASE/END 字样不参与层数配平。
- `output/qoder_chat/probe_split_case_diff.py`：差分探针逐字复刻上一片的
  状态机，收集一次完整迁移运行期间 `_split_statements` 的全部输入，逐一
  比较两份语句序列；另给一条含 CASE 的负对照，证明旧版会把触发器切断、
  新版保持整条。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_split_statements.py`
  → **18 passed**（既有 12 条保持绿，新增 6 条）。
- 差分探针 `uv run python ../output/qoder_chat/probe_split_case_diff.py`
  → `inputs=10 mismatches=0`；负对照
  `legacy_statements=3 new_statements=1`；`SPLIT_CASE_DIFF_OK`。
  既有 10 个迁移脚本的切分点零变化。
- 迁移与结构套件合跑（test_split_statements / test_ddl_single_source /
  test_adr_tables / test_tool_reliability）→ **32 passed**。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 全档 `uv run python scripts/verify_tree.py --structure` →
  `VERIFY_TREE_STRUCTURE_OK 9 gate(s)`（ruff / doc_claims / shell_lint /
  shell_build / acceptance_smoke / 两条网关旅程 / sealed_boot / 转换崩溃）。
- 全量 `cd core && uv run pytest -q` → **4546 passed / 10 skipped /
  0 failed**（1155.41s，`output/suite-20261109-case.log`）。

## 诚实清单（未做项）

- 0020 的四条触发器已在 `trigger-0020-single-source-20261109.md` 收回
  `_split_statements`。
- 探针只覆盖 apply_migrations 的 10 个脚本输入。
