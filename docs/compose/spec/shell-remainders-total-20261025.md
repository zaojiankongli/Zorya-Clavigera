---
feature: shell-remainders-total
status: 已实现并复测（P-188：兴趣的「还有 N 个」也按总数算；并把这条规则固定成门）
updated: 2026-10-25
---

# P-188：余数只能由总数算——并把它固定成门

## 1. 缺的是什么

P-187 修「她今天」时发现那个余数是 `len(截断后的列表) - 3`。这一片把同一条规则**查完**，又抓到一处：

- Core 的 `list_interests` 有 `LIMIT 30`；
- 生活卡的 `moreInterests = len(interests) - 4`。

于是她第 31 个兴趣出现时，卡片会说「还有 27 个」——**而它只收到 30 条**。同一个缺陷，换了一个列表。

## 2. 这一片做了什么

- **Core**：`count_interests()`（真的 `COUNT(*)`）+ `life.status` 里发 `interests_total`；
- **壳**：`moreInterests = interests_total - 4`；
- **门**：`tests/test_shell_remainders_total.py`——壳里任何 `Math.max(0, …length… - N)` 形式的余数，
  **必须在同一个表达式里引用一个 `total` 字段**，否则红。这条规则不认列表、不认名字，只认「你把谁的
  长度减掉了」。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_remainders_total.py -q
    4 passed          # Core 有真 COUNT 且发出来 / 卡片用总数 / 壳里没有「减本地长度」的余数 / 门能红（自检）

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_busy.py
    busy e2e passed 11 step(s) / SHELL_BUSY_E2E_OK

**负对照**：把 `moreInterests` 改回 `len(interests) - 4` → 两条断言同时红（卡片那条 + 通用规则那条）；
还原后 4 passed、旅程 11 步绿。

## 4. 边界（这一片**没有**证明的）

- **门只认 `Math.max(0, … - N)` 这一种写法**：写成 `x.length > 3 ? x.length - 3 : 0` 就绕过去了；
- **`interests_total` 只在 `life.state` 里**：别的读面若也要这个数，得再发一次；
- **31 个兴趣的现场没造过**：Core 单测证明「计数忽略上限」，但没有一条旅程真的摆出 31 条；
- **`significantLines.slice(0, 2)` 是另一类**：它悄悄截断、连「还有 N」都不说——本片没有处理（见下）；
- 移动端与视觉没做；没有真机目视。