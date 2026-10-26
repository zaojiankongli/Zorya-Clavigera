---
feature: curiosity-reason-coverage
status: 已实现并复测（P-243：每条规则都要有一句人话）
updated: 2026-10-27
---

# P-243：每条规则都要有一句人话

## 1. 缺的是什么

P-242 让界面说出「她为什么想到这个」，但那张文案表 `CURIOSITY_REASONS` 是**手写的**：
新增一条 `derived:*` 规则却忘了加文案，界面会**静默退回**「她想到的」——人看到的是「她自己想到的」，
而实际上是某条规则推出来的。**这是界面上最简单的一种谎言：不是说了假话，而是漏了真话。**

## 2. 这一片做了什么

`tests/test_curiosity_reasons_cover_rules.py`——**双向**核对：

- producer 里出现的每个 `derived:*`，文案表里**必须有**一句（否则界面退回「她想到的」）；
- 文案表里也**不许**留已经没有规则再用的条目（那句永远不会出现，却让人以为还有那条规则）；
- **canary**：当前两条规则是 `derived:goal_paused` / `derived:ritual_missed`——producer 长出第三条，这条会红，
  逼人回来更新；
- **扫描器自检**：能从 `out.append((…, "derived:goal_paused"))` 里认出规则。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_reasons_cover_rules.py -q
    4 passed

**负对照**：在 producer 里加一条 `derived:never_worded`（故意的无文案规则）→ 门**当场红两条**
（「这些规则能触发但面板没有句子」+ canary）；移除后 4 passed，与 producer/origin 三个文件一起 16 passed。

## 4. 边界（这一片**没有**证明的）

- **只看字面量**：规则若写成 `f"derived:{kind}"` 或从别处传进来，扫描器认不出（当前两条都是字面量）；
- **不检查文案质量**：一句话对不上规则语义也过；
- **与 `persona/initiatives` 的 `TRIGGER_REASONS` 仍是两套**：那边是「主动开口」的原因语料，本片没把两边统一；
- **canary 会随规则增长而红**：这是**设计**，但意味着每次新增规则都要动两个文件（文案表 + 本门）；
- 移动端与视觉没做。