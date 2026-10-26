---
feature: capped-reads-audited
status: 已实现并复测（P-227：把「有上限、不说话」从判断变成核实）
updated: 2026-10-26
---

# P-227：把「有上限、不说话」从判断变成核实

## 1. 缺的是什么

P-216 的账本把六条读记成 `CAPPED_UNDISCLOSED`（「有上限、不说话」），而**桶的归属只是人的判断**——
门只核实「它们被点名了」。P-226 当场证明了这不安全：`project.step.execute` 一直被记在这个桶里，
而它**一直带着 `has_more` 与 `watermark`**。

## 2. 这一片做了什么

**逐条读代码核对剩下的三条**（这正是上一轮建议的对照实验）：

- `conversation.list` → `list_conversations(limit=…)`，**没有游标、没有更多标志**；
- `evidence.recent` → `recent_citable_evidence(limit=…)`，作用域是单个对话，**没有游标**；
- `metacog.claims` → `last_claims(limit=…)`，**没有游标**。

**三条都核实为真**——账本在这一项上没有新错误。但「核对过」不能只写在文档里，所以加了门：

- `test_capped_reads_really_disclose_nothing`：凡是记在 `CAPPED_UNDISCLOSED` 的读，其 handler 源文本里
  **不许**出现 `before_seq` / `watermark` / `has_more` / `more` / `_total`——出现了就说明它其实会说话，
  记账就是错的。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_limited_reads_inventory.py -q
    7 passed          # 新增一条：capped 的读真的什么都不说

**负对照**：把 `project.step.execute` 放回 `CAPPED_UNDISCLOSED` → 门当场红（`these are filed as
capped-and-silent but do carry a disclosure: ['project_step: ['watermark', 'has_more']']`）；还原后 7 passed。
也就是说：**P-216 的那个错误，现在会被门拦住。**

## 4. 边界（这一片**没有**证明的）

- **只在「有限上限」的读上生效**：`LIMIT` 写成字面量、或先算后传的读根本不进 `_limited_reads()`；
- **只看关键词**：handler 里出现 `more` 这个词（哪怕在注释里）就会被判为「会说话」，反向也可能漏；
- **`conversation.list` / `evidence.recent` / `metacog.claims` 仍然是沉默的**：本片只核实了它们**没有**披露，
  **没有让它们披露**；这三条要不要补 `has_more`，是产品决定，不是账本能决定的；
- **没有量过这三条的上限会不会被真人碰到**：`conversation.list` 默认 20 个线程、`evidence.recent` 8 条、
  `metacog.claims` 10 条——本片没有任何「用户撞到了」的证据；
- 移动端与视觉没做。