---
feature: progress-index-gate
status: 已实现并复测（P-202：账本 200+ 行的查表索引，由脚本生成、门双向核对）
updated: 2026-10-26
---

# P-202：给 200+ 条进度账做一张查表

## 1. 缺的是什么

`progress-consolidation-20261019.md` 现在有 **205 条** `P-n` 行，每条都是完整叙述——**读得懂，但查不动**：
想找「某条规矩是哪一片定的」「某一域的门在哪」，只能在 205 行里滚动。

## 2. 这一片做了什么

- **`core/scripts/build_progress_index.py`**：从账本投影出索引，**不手写任何摘要**——每条抽出「括号里的域」
  「摘要前 90 字」「行里提到的门文件名」「日期」；
- **`docs/compose/spec/progress-index-20261026.md`**：按 `P-0..49 / 50..99 / …` 分组的查表；开头写明
  **它由脚本生成**；
- **门 `tests/test_progress_index_current.py`**：双向核对（账本多一条 → 红；索引多一条 → 红），
  并要求 `--check` 能过（索引没跟上账本 → 红）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_progress_index_current.py -q
    4 passed

    $ cd core && uv run python scripts/build_progress_index.py --check
    PROGRESS_INDEX_CURRENT 205 rows

**负对照**：往账本里插一条 `P-999`（不重生成索引）→ 两条断言当场红（`slices in the ledger but not in the
index` + `the index is stale`）；移除后 4 passed。

## 4. 边界（这一片**没有**证明的）

- **摘要可能截断在句子中间**（取前 90 字），读起来像半句话——索引是**指针**，不是叙述；
- **「门文件名」只来自行文里出现的 `test_*.py` / `scripts/*.py`**：一条规矩的门如果没在那一行被点名，
  索引里就是 `—`（**不是「没有门」**）；
- **没有按域分组的语义索引**：跨域检索仍靠关键词搜索；
- **门只保证「与账本同步」**，不保证摘要如实（它只是截断）；
- 移动端与视觉没做。