# 0020 的四条触发器收回统一切分器 — 2026-11-09

此前 _apply_0020_memory_continuity 的四条 CREATE TRIGGER 各用一次
conn.execute 手工执行，绕开 _split_statements。原因是当初的切分器是裸
str.split(";")，会把触发器 BEGIN...END 体内的分号当成语句边界。状态机在
split-statements-boundary-20261111.md 与 split-statements-nested-case-20261109.md
两片里补上了字符串、注释、BEGIN...END 体、CASE...END 嵌套的判定。本片把
这四条触发器收回同一条执行路径。

## 改动

- core/src/sora/store/db.py 新增 _MEMORY_REVISION_TRIGGER_TARGETS 与
  _memory_revision_trigger_script()：四条 CREATE TRIGGER 按表名与主键列
  拼成一个脚本。_apply_0020_memory_continuity 把两个手工循环换成一次
  for statement in _split_statements(_memory_revision_trigger_script())，
  与 0020 其余 DDL 共用切分器。
- tests/test_split_statements.py 增 1 条：脚本切出四条可执行 DDL，每条
  以对应表名起头、以 END 收尾、体内只留 UPDATE 那一处分号。既有 18 条
  保持绿。
- output/qoder_chat/probe_0020_trigger_diff.py：差分探针调用生产函数
  _memory_revision_trigger_script() 的真实输出，逐一比较 _split_statements
  切出的语句与迁移里逐条手工执行的 DDL 模板（去掉首尾空白）；负对照用裸
  str.split(";") 证明门真的生效。

## Verification（真实跑过的命令与读数）

- 差分探针 uv run python ../output/qoder_chat/probe_0020_trigger_diff.py
  → legacy_statements=4 new_statements=4 mismatches=0；
  naive_split_statements=8；TRIGGER_0020_DIFF_OK。四条语句逐字一致，
  裸切分会把四个触发器体切成八块。
- 迁移与连续性回归合跑（test_memory_continuity / test_migration_backfill_edges
  / test_cognitive_commit / test_split_statements / test_ddl_single_source）
  → 64 passed。0020 在 fresh DB 与回滚重放的旧库形状上都建出四个触发器，
  memory_revision 围栏行为不变。
- uv run pytest -q -c pyproject.toml ../tests/test_split_statements.py
  → 19 passed。
- uv run ruff check src ../tests scripts ../scripts → All checks passed。
- uv run python scripts/doc_claims.py → DOC_CLAIMS_OK。
- uv run python scripts/verify_tree.py --structure → VERIFY_TREE_STRUCTURE_OK
  9 gate(s)（ruff / doc_claims / shell_lint / shell_build / acceptance_smoke /
  两条网关旅程 / sealed_boot / 转换崩溃）。
- 全量 `cd core && uv run pytest -q` → **4548 passed / 10 skipped /
  0 failed**（1421.37s，`output/suite-20261109-triggers.log`）。

## 诚实清单（未做项）

- 探针只覆盖 0020 的四条触发器脚本；apply_migrations 的其余脚本沿用
  split-statements-boundary-20261111.md 的十脚本差分读数。
- 0020 之外的迁移脚本里若还有手工逐条 CREATE TRIGGER，未逐一片排查。
