---
feature: diary-source-kind
status: 已实现并复测（P-211：「记录」是数据事实，不是两处约定）
updated: 2026-10-26
---

# P-211：把「这一页是记录」变成列

## 1. 缺的是什么

P-209/P-210 用 `source = "record"` 表示记录页——**自由文本里的一个约定**：Core 写它、壳比它，
两边一旦不一致，记录页会**静默地**变回「她写的」。P-210 把字面量提成常量，但常量仍然是**两处约定**。

## 2. 这一片做了什么

- **列**：`diary_entries.source_kind`（`written` / `record`），带 **CHECK**——库里**不可能**有第三个值；
- **迁移 `0061`**：从旧的 `source` **回填**（`source = "record"` → `record`，其余 → `written`）；
- **写面**：`write_once(..., source_kind=...)`，默认 `written`；记录页传 `record`；
- **读面**：`today` / `recent` / `entry_for` 都返回 `source_kind`；壳比较的是它，**不再比较自由文本**。

## 3. 迁移的第一版是错的（门抓到了）

第一版回填写成「`source_kind` 为 NULL 或空」——**加列时旧行已经拿到默认值 `written`**，于是 WHERE 一条都不匹配，
**每个历史记录页都会被静默改写成「她写的」**。测试当场红。改成**按旧的 `source` 文本**回填（`source = record` 且
`source_kind != record`），幂等且不依赖 NULL。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_source_kind.py -q
    6 passed          # 只有两种 kind / 写面默认 written / CHECK 拒第三个值 / 迁移按旧文本回填 / 记录页声明 kind / 卡片读 kind

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_record_polish.py ../tests/test_goal_types.py ../tests/test_diary_source_kind.py -q
    17 passed          # P-210 的门已改成固定「读 kind」，迁移位置固定到 0061

## 5. 边界（这一片**没有**证明的）

- **CHECK 只在新建/迁移后的库上有效**：`_ensure_column` 加的是裸列，**旧库不会获得 CHECK**（SQLite 不能直接给已有表加约束）——
  也就是说：**新库有约束，老库只有回填**；
- **本机没有跑过迁移的真实旧库**：回填只在测试构造的「旧形状」库上验过；
- **`source` 仍然是自由文本**：它继续存 profile id 或 `record`，两种含义并存，本片没有把它分开；
- **壳仍保留 `DIARY_SOURCE_RECORD` 常量**：现在没人读它了，但也没删（删是下一片的事）；
- 移动端与视觉没做。