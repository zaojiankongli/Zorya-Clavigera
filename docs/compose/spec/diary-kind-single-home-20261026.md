---
feature: diary-kind-single-home
status: 已实现并复测（P-212：种类只住在 source_kind 里，source 回归它的本义）
updated: 2026-10-26
---

# P-212：种类只住在一个地方

## 1. 缺的是什么

P-211 加了 `source_kind` 列，但记录页**仍然把 `record` 写进 `source`**——同一个意思存在两处：改一处忘另一处，
读面就会在两个字段上打架。而 `DIARY_SOURCE_RECORD` 这个常量在 P-211 之后**已经没有读者**了。

## 2. 这一片做了什么

- **记录页的 `source` 为空**：`record` 只出现在 `source_kind`；`source` 回归它的本义——**写这一页的 profile**；
- **删掉 `DIARY_SOURCE_RECORD`**（Core 与壳都删）；
- **门 `test_diary_kind_single_home`**：记录页 `source` 为空且 kind 为 record、写页仍带 profile、两侧旧常量都不存在、
  **运行时代码里不许再出现「`source` 与 `record` 比」**（迁移除外，`_apply_*` 函数体要看旧文本回填）；
- 顺带把 P-209 / P-210 的门改成固定**新契约**（读 `source_kind`），而不是删掉它们。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_kind_single_home.py -q
    4 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_*.py ../tests/test_temp_root.py -q
    42 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**扫描门自己抓到一处**：第一版规则把 `db.py` 的迁移体也算成违规——那正是**合法**要看旧文本的地方。
改成「跳过 `_apply_*` 函数体」并写清理由（迁移是唯一例外）。

## 4. 边界（这一片**没有**证明的）

- **老库里的 `source = record` 还在**：本片只改写入侧，没有迁移把历史行的 `source` 清空；
- **没有门固定「记录的 `source` 一定要空」在库层**：只能靠写入侧与门，没有 CHECK；
- **扫描门只认两种写法**（`source = record` / `source == record`）：`casefold()`、`in (...)` 之类绕得过去；
- **`source` 仍然可能同时是 profile 与空串**：读面没有区分「写过但没记 profile」，本片没有补这个语义；
- 移动端与视觉没做。