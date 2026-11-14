# _split_statements 的语句边界判定 — 2026-11-11

延后项（11-07 triage 留档）收口：SQL 切分器从「裸 `str.split(";")`」升级为
语句边界状态机。

## 缺口

旧切分器对每个 `;` 无差别切分。既有受损形态与暴露面：

- 字符串字面量里的分号（`DEFAULT ';'`）被切成两个非法片段；
- 注释里的分号（`-- a; comment`）同上；
- CREATE TRIGGER 的 BEGIN...END 体——migration 0020 的四条触发器当时
  绕开本函数手工逐条执行，任何未来的触发器迁移都会踩同一个坑。

## 范围

- `core/src/sora/store/db.py`：`_split_statements` 重写为字符级状态机——
  字符串字面量（`'...'` / `"..."`，含 `''` 翻倍转义）、`--` 行注释、
  `/* */` 块注释内的分号不切分；`CREATE [TEMP|TEMPORARY] TRIGGER` 声明后
  进入触发器态，体内分号不切分，`END` 之后的第一个分号结束整条语句。
  触发器体内 CASE...END 的嵌套计数见
  `split-statements-nested-case-20261109.md`。
- `tests/test_split_statements.py`（新增 10 条）：普通切分回归、空片段、
  `DEFAULT ';'` 字面量、`''` 转义、双引号字符串、行/块注释、触发器体、
  触发器后语句恢复切分、TEMPORARY 触发器。

## 兼容性证明（差分探针）

`output/qoder_chat/probe_split_diff.py`：用 recording 包装器收集一次完整
迁移运行（fresh DB + apply_migrations）期间 `_split_statements` 的全部
输入（10 个脚本），逐一比较旧切分器与新切分器的语句序列——
**inputs=10 mismatches=0**。既有迁移脚本的切分点零变化：新切分器只会
少切（字符串/注释/触发器体内的分号），不会多切。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_split_statements.py`
  → 10 passed。
- 差分探针：inputs=10 mismatches=0（`output/qoder_chat/probe_split_diff.py`）。
- 全量读数见 `output/suite-20261111.log`（迁移在 fresh DB 上全量重放，
  切分器错误会在迁移执行处当场炸出）。

## 诚实清单（未做项）

- 探针只覆盖 apply_migrations 的 10 个脚本输入。0020 的四条触发器已
  在 `trigger-0020-single-source-20261109.md` 收回本函数。
