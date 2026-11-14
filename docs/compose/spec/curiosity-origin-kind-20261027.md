---
feature: curiosity-origin-kind
status: 已实现并复测（P-240：「谁的主意」变成数据事实）
updated: 2026-10-27
---

# P-240：「谁的主意」变成数据事实

## 1. 缺的是什么

P-239 让队列说出「你提的／她想到的」，但那条判断靠 **`source == "person"` 这个字符串比较**——把 `person`
写成别的词（或将来换一种写法），界面就会**静默地**说成「她想到的」。这正是 P-211 在日记上修过的病。

## 2. 这一片做了什么

- **列 + CHECK**：`companion_curiosity.origin_kind`（`her` / `person`），第三个值进不了库；
- **迁移 `0062`**：按旧 `source` 的**文本**回填（不是按「列为空」——加列会给默认值，P-211 的教训）；
- **写面**：`CuriosityStore.add(origin_kind=...)` 默认 `her`；`_kind()` 在**写入前**拒非法值（带上下文的报错）；
- **入口**：`curiosity.add` 把来自人的问题记成 `person`（默认值，不是调用方记得填）；
- **读面**：`_curiosity_origin` 优先用列，`source` 只在**旧行**上兜底。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_origin_kind.py -q
    7 passed          # 只有两种 origin / 默认 her / person 会写入数据库 / store 拒第三个值 / CHECK 拒第三个值 / 迁移按旧文本回填 / 读面优先用列

    $ cd core && uv run pytest -c pytest.ini ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py ../tests/test_goal_types.py ../tests/test_curiosity_origin.py ../tests/test_curiosity_origin_kind.py -q
    21 passed          # 建表单源 / ADR 表组 / 迁移位置固定到 0062 / P-239 的 origin 判断 / 本片

    $ cd core && uv run python scripts/doc_claims.py
    DOC_CLAIMS_OK      # 交接文档的迁移数 60 -> 61 同步了

## 4. 边界（这一片**没有**证明的）

- **旧库不会有 CHECK**：`_ensure_column` 加的是裸列（SQLite 不能给已有表加约束），所以**新库有约束、老库只有回填**——
  与 P-211 完全同型的限制；
- **`source` 仍是自由文本**：它继续存 producer 规则 id 或 `person`，两种含义并存；
- **`her` 是默认值**：任何忘了传 `origin_kind` 的新调用方都会得到「她想到的」——默认值选错方向不会报错；
- **没有浏览器证据**：本片只动了数据层与读面，P-239 的旅程断言仍然覆盖显示；
- 移动端与视觉没做。
