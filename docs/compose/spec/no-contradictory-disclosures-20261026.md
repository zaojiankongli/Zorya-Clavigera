---
feature: no-contradictory-disclosures
status: 已实现并复测（P-219：新的诚实说法落地时，旧的猜测说法必须同时消失）
updated: 2026-10-26
---

# P-219：不许留下两句会打架的说明

## 1. 缺的是什么（P-218 自己造出来的）

P-218 给版本历史加了一句**基于事实**的「还有更早的没列出」，但**没有删掉旧的**那句基于猜测的
「只显示了最近 20 版」。于是**恰好 20 版**时，面板会同时说「还有更早的」和「没有更早的」——
**两句话互相矛盾，比只有一句不准更糟**。

## 2. 这一片做了什么

- 删掉旧的段落与喂给它的 `identityWindowFull` 计算（`length >= identityLimit` 的猜测）；
- 两处引用旧 testid 的门改固定**新契约**（`identity-shown`），而不是删掉它们：
  - `test_truncated_lists_disclose.py` 里「版本历史说自己是个窗口」改成断言新行；
  - 钩子账本里 `identity-window-full` 的条目一并移除（钩子已经不存在）；
- 新门 `tests/test_no_contradictory_disclosures.py`：面板里**不许**再有 `identityWindowFull`、
  不许再有「只显示了最近」，且必须保留事实行（含 `<span v-if="identityMore">` 那一半）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_no_contradictory_disclosures.py ../tests/test_truncated_lists_disclose.py ../tests/test_totals_are_disclosed.py -q
    8 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 钩子 273 / 被引用 186 / STATIC_ONLY 7 / ASSERTED 45

## 4. 边界（这一片**没有**证明的）

- **门只固定这一处**：`identityWindowFull` 这个名字与「只显示了最近」这句话；别处若再出现同类矛盾，
  门不会知道；
- **没有在浏览器里看过**：旅程不检查身份历史那一行，本片只有静态门；
- **删掉的句子没有替代品以外的保护**：如果将来有人重新引入 `length >= limit` 的披露，只要不叫这两个名字，
  门就放行；
- **`identityMore` 仍然是「取到第 limit+1 条」**：语义边界同 P-218，本片未改变；
- 移动端与视觉没做。