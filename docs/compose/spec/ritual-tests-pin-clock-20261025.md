---
feature: ritual-tests-pin-clock
status: 已实现并复测（P-179：一条夏令时测试在日历边界上红了一次——不是产品缺陷，是它没固定「现在」）
updated: 2026-10-25
---

# P-179：会挑「下一次」的测试必须固定「现在」

## 1. 现象

全量 pytest 在 **2026-10-25 08:00 之后**红了一条：

    test_the_daily_hour_survives_a_daylight_saving_change
    assert datetime.date(2026, 10, 26) == date(2026, 10, 25)

它前一天还是绿的，代码没改过。

## 2. 真因：测试读了**真的**「现在」

这个测试用 `TemporalRitualStore(engine, local_clock=zone)` —— 只固定了**时区**，没有固定**时刻**，于是 store
内部的 `SystemClock` 给出真实时间。而 store 有一条正确的规则：**下一次不能排在过去**。

那一天的情形成了：换时区后当地 09:00 换成 UTC 是 **00:00（次日）**；测试跑在 08:03 当地 = 00:03 UTC，
也就是**刚刚越过**那一刻 → store 合理地排到 10-26。**产品是对的，测试在测日历边界。**

## 3. 修法

两处 `TemporalRitualStore(...)` 都加上 `clock=FakeClock(...)`，把「现在」固定在**第一次发生之前**；断言本身
一个字没改（当地九点、UTC 上差 23 小时）。

## 4. 门：会挑「下一次」的测试必须固定时刻

`tests/test_ritual_tests_pin_clock.py`：

- 在**调用 `ritual_overview(`** 的测试文件里（= 真的在问「下一次是什么时候」的那些），`TemporalRitualStore(`
  必须显式传 `clock=`；
- **`local_clock=` 不算**（只固定时区不固定时刻）——这一条是门的自检，第一版扫描器正是把它当成了 `clock=`；
- 范围刻意窄：`test_temporal.py` 也提 `scheduled_for`，但那只是 `schedule_occurrence` 的**输入**，它的断言
  本来就在讲「真的现在」。

## 5. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_ritual_tests_pin_clock.py ../tests/test_temporal_local_hour.py -q
    6 passed          # 三个仪式测试仍断言 DST / 换时区 / 不落过去；门能红（自检）

**负对照**：把夏令时那个测试的 `clock=` 去掉 → `test_ritual_tests_pin_their_clock` 当场红；还原后 6 passed。

## 6. 边界（这一片**没有**证明的）

- **只覆盖 `test_temporal*.py` 且调 `ritual_overview(` 的构造**：别的域里同样「读了真的现在」的测试没有扫；
- **没有修产品**：store「下一次不排过去」是对的，这一片一个字都没改它；
- **这条测试仍依赖「第一次发生」是硬编码日期**：它在 2026 年之后跑依然会红——本片只固定了「现在」，没有让
  日期本身可配置；
- 没有真机，没有跨时区实测。