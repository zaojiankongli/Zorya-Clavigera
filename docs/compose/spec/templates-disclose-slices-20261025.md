---
feature: templates-disclose-slices
status: 已实现并复测（P-189：「她此刻」不再悄悄只显两条；模板里任何切片渲染都要披露）
updated: 2026-10-25
---

# P-189：模板里任何切片渲染都要说自己切了

## 1. 缺的是什么

P-157 / P-158 处理「说了自己在截断」的列表；P-187 / P-188 处理「余数按什么算」。这一片补第三类：
**悄悄截断、连数都不说**。

最明显的一处是生活卡的「她此刻」行（`life-needs`）：`significantLines.slice(0, 2)`——有六条时只显示两条，
**读者以为那就是全部**。这是同一条纪律最安静的违反方式：**它连一句假话都没说，只是不说**。

## 2. 这一片做了什么

- 那一行改成「只显两条 + 还有 N 条 + 收起」，阈值与被切的数组**同源**（`NEED_LINES_SHOWN`）；
- 新增门 `tests/test_templates_disclose_slices.py`：**模板里任何 `v-for` 的 `slice(0, N)` 都必须有披露**——
  要么同区块里有「还有/等 N」，要么是 `showAllX ? … : ….slice(…)` 这种能展开的写法；
- 白名单只两条，且都写清理由：移动端导航菜单（本来就全渲染）、`ProjectPanel` 的 `slice().reverse()`
  （**只换序，不截断**）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_templates_disclose_slices.py ../tests/test_truncated_lists_disclose.py -q
    7 passed          # 切片的列表都披露 / 已有两处披露仍然成立 / 门的自检

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_busy.py
    busy e2e passed 11 step(s) / SHELL_BUSY_E2E_OK

**负对照**：把那两个按钮删掉、`v-for` 改回裸的 `slice(0, 2)` → 门当场红（两条断言）；还原后 4 passed、
旅程 11 步绿。

## 3b. 账本门抓到了这一片新增的两个钩子

全量 pytest 先报了两条红，都在 test_shell_testid_inventory：life-needs-more / life-needs-less
是**新钩子**，既没被旅程引用、也没落桶——P-184 那本账当场拦住了我。

处理方式不是把它们塞进 ASSERTED_ELSEWHERE（那个桶的意思是「旅程看过」），而是新增一个桶
**STATIC_ONLY**：只有静态门覆盖，因为那个分支需要「她此刻超过两条」的数据形状，而旅程的数据根凑不出来。
**把「静态门」和「旅程看过」分开写，是这一片顺带修好的一个措辞滑坡。**

## 4. 边界（这一片**没有**证明的）

- **「还有 N 条」在浏览器里没跑过**：旅程的数据根里 `significantLines` 不到 3 条，那个分支只有静态门；
- **门的判定是「同区块里出现过某个字符串」**：一段代码如果写了按钮但没接上，门也会放行；
- **`RecentActivityCard` 的 8 条上限**是另一处：它由 store 截断（`slice(0, 8)`），卡上也不声明——本片
  **没有处理**（它不渲染切片，所以这条门看不见它）；
- 移动端与视觉没做；没有真机目视。