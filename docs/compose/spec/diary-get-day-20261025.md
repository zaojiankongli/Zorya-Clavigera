---
feature: diary-get-day
status: 已实现并复测（P-191：日记可以按天读——新 IPC 命令 + 卡片上的日期选择 + 真浏览器证明）
updated: 2026-10-25
---

# P-191：日记可以按天看

## 1. 缺的是什么

日记卡一直只有两块：**今天** 与 **以前写的**（最近若干篇）。想**再读某一天**的人没有办法问——
只能等那篇还留在 recent 列表里。这不是显示问题，是**少了一条读能力**。

## 2. 这一片做了什么

- **Core**：`DiaryStore.entry_for(day)`——按 `YYYY-MM-DD` 读一天；**未知日期回 `None`**（「那天她没写」是一个
  事实，不是一张空白页）；日期格式**在 store 里校验**（`_DAY_RE`），非法格式 → `ValueError` → `diary_error`；
- **IPC**：新命令 `diary.get {day}` → `diary.state {entry}`；协议已重生成；
- **壳**：日记卡上一个日期选择 + 「看那天」，答出来要么是那一篇、要么是「那天她没写。」；
- **账本**：登记命令 169→**170**、壳引用 128→**129**，`USER_FACING_GAP` 保持空。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_diary_get_day.py -q
    5 passed          # 按天读 / 未知日回 None / 非法日期被拒 / 命令已声明且已派发 / 卡片有入口

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py ../tests/test_shell_command_names.py -q
    6 passed          # 新命令有归宿、名字对、账本数字与代码一致

    $ cd core && uv run python scripts/protocol_drift.py
    PROTOCOL_DRIFT_OK

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS the diary can be asked for one day, and an unwritten day says so
    INNER_SPACE_E2E_OK 35 step(s)      (34 -> 35)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 3b. 全量 pytest 抓到的三件事（都是这一片自己引出来的）

1. **新错误码没有中文句子**：`diary_error` 是这一片新增的错误码，壳的 `coreErrorText` 里没有它 ——
   `test_core_error_text_covers_codes` 当场红；补上「日记操作失败」。
2. **新钩子没有归宿**：`diary-get-entry` / `diary-get-error` 没被旅程引用 —— P-184 那本账第二次拦住我；
   按性质分别进 `STATIC_ONLY`（有内容的那一天只在 pytest 里验过）与 `FAULT_ONLY`（要 Core 回错误才渲染）。
3. **账本数字过期**：钩子总数 236→242、被引用 161→165，文档必须跟着走。

**这三条都是门在正确工作**：新增一条命令会牵动协议、错误文案、钩子账本与命令账本 —— 漏掉任何一处，
全量就会红。

## 4. 边界（这一片**没有**证明的）

- **只证明了「没写的那天」**：旅程问的是一个**空日期**（1999-01-01），答的是「那天她没写。」；
  **有内容的那一天**只在 pytest 里验过（真的读回了那篇），**没在浏览器里看过**；
- **没有「翻页」**：只能挑一天，不能前后翻；
- **日期是本地日键**：与写日记时用的本地日期一致，但用户选的是**本地日期控件**——两者在跨时区旅行时
  可能对不上（本片没有处理）；
- **`diary.get` 不返回旧版本**：一天只有一篇，重写不会保留历史（这是原有的 schema 事实）；
- 移动端与视觉没做；没有真机目视。