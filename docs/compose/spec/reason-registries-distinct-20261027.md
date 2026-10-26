---
feature: reason-registries-distinct
status: 已实现并复测（P-270：两张「为什么」表是设计，不是欠账）
updated: 2026-10-27
---

# P-270：两张「为什么」表是设计，不是欠账

## 1. 查清的事实

| 表 | 键 | 回答 | 门 |
|---|---|---|---|
| `TRIGGER_REASONS`（`persona/initiatives.py`） | 语料 trigger（`app.first_launch` …） | 她**为什么主动开口** | `test_initiative_reason.py` 双向覆盖 |
| `CURIOSITY_REASONS`（`ipc/handlers/life.py`） | `derived:*` 规则 | 这个问题**为什么被想到** | `test_curiosity_reasons_cover_rules.py` 双向覆盖 |

两者**回答的不是同一个问题**，所以「两套」是设计——P-242 边界里把它写成欠账，是我看错了。
但两边都没有禁止**混用键**，这一片补上那道门。

## 2. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_reason_registries_are_distinct.py ../tests/test_curiosity_reasons_cover_rules.py ../tests/test_initiative_reason.py -q
    11 passed

    $ cd core && uv run ruff check ../tests/test_reason_registries_are_distinct.py
    All checks passed!

三条新门：键空间**不相交**；curiosity 的键必须是 `derived:*`；**没有一条空文案**。

## 3. 边界

**没有合并两表，也不该合并**：键空间不同，合并会让「为什么开口」与「为什么想到」混为一谈；
**只证明「不混用」**，没有证明语义上每条文案都对得上它的规则（那需要人工审阅）；
**没有跑全量 pytest**；移动端与视觉没做。
