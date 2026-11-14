---
feature: no-invented-page-sizes
status: 已实现并复测（P-220：壳不许自己发明页大小）
updated: 2026-10-26
---

# P-220：壳不许自己发明页大小

## 1. 缺的是什么

面板曾经对 `memory.search` 请求 `limit: 12`，而 **Core 自己的默认是 8**——**没有任何地方说得出 12 的来由**。
同一类裸数字在别处也有：`limit: 10`、`limit: 8`、`limit: 50`、`limit: 20`。P-217 的边界里点名了这件事，
这一片收它。

## 2. 这一片做了什么

- **`memory.search` 不再发 `limit`**：Core 的默认（8）说了算；P-217 的 `more` 标志负责告诉面板「这是切片」，
  所以面板不需要自己决定页大小；
- **其余每一处都提成具名常量 + 理由**：
  - `SHELL_LIMITS = { curiosity: 50, threads: 20, diary: 10 }`（每个上面一行说明为什么是这个数）；
  - `PROJECT_LIMITS = { steps: 10, evidence: 8 }`；
- **门 `tests/test_no_invented_page_sizes.py`**：壳里任何 payload **不许**出现 `limit: <裸数字>`；
  另加一条——`SHELL_LIMITS` 的三个键必须有注释（**具名还不够，要有理由**）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_no_invented_page_sizes.py -q
    4 passed          # 无裸 limit / 记忆搜索不再发明 / 具名常量带理由 / 扫描器自检

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_memory.py
    15 步绿（P-217 的披露行不受影响）

**负对照**：把 `ProjectPanel` 的 `limit: PROJECT_LIMITS.steps` 改回 `limit: 10` → 门当场红
（`a bare number in a payload`）；还原后 4 passed。

## 4. 边界（这一片**没有**证明的）

- **具名常量只是「可读」，不是「有依据」**：门核实的是**有注释**，注释写得对不对仍是人的判断；
- **`limit:` 之外的形状不受管**：`{ count: 12 }`、位置参数、或先算后传的数字都绕得过去；
- **`memory.search` 现在依赖 Core 的默认**：如果将来 Core 改了默认，面板的表现会跟着变，而这里没有固定 8；
- **没有量过任何页大小**：50 / 20 / 10 / 8 都是判断，不是读数；
- 移动端与视觉没做。