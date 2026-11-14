---
feature: store-caps-named
status: 已实现并复测（P-190：store 里的截断必须具名，并写清为什么是这个数）
updated: 2026-10-25
---

# P-190：壳里的截断不许写裸数字

## 1. 缺的是什么

P-189 管的是**模板**里的切片。壳里还有第二层截断——**store**（`useCompanion`）：

- `recentSteps = [step, ...rest].slice(0, 8)`；
- `initiativeCandidates = [...].slice(0, 20)`。

这两处**对每个消费者都不可见**：组件拿到的是一个数组，**没有任何办法看出它是切片**。P-189 的模板门也
看不见它们（它们不在模板里）。

## 2. 这一片做了什么

- 提成**具名常量** `RECENT_STEPS_MAX = 8` / `INITIATIVE_CANDIDATES_MAX = 20`，每个上面写清「为什么是这个数」：
  - 活动卡只需要最新的几步（它的摘要是「她刚做完」+「接下来」），而且列表是**前插**的；
  - 主动提议面是一次提醒而不是收件箱，超过 20 条会把她的声音变成待办堆。
- 新门 `tests/test_store_caps_named.py`：`useCompanion` 里任何 `slice(0, N)` 都**不许是裸数字**；每个具名
  常量必须有注释且注释不是空话（门的自检也固定住「能红」）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_store_caps_named.py -q
    3 passed          # 不许裸数字 / 每个 cap 有理由 / 门能红（自检）

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**负对照**：把 `[step, ...rest].slice(0, RECENT_STEPS_MAX)` 改回 `.slice(0, 8)` → 门当场红
（`assert not ['.slice(0, 8)']`）；还原后 3 passed。

## 4. 边界（这一片**没有**证明的）

- **没有功能变化**：两个 cap 的数值一个字没改，改的只是「它是否可见」；
- **门只管 `useCompanion` 这一个文件**：别的 composable（`useAppearance` 等）如果将来截断，这条门看不见；
- **没有「消费者必须披露」**：store 里的截断现在有了名字，但**组件仍可以不提**它是切片（P-189 只覆盖模板里
  的 `slice`，不覆盖「我拿到的数组本来就被截过」）；
- **`8` 与 `20` 这两个数仍然没有实测依据**（它们是判断，不是量出来的）；
- 移动端与视觉没做；没有真机目视。