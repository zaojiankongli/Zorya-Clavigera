# 两个小项收口：diary 反射素材单次取数 + 时间序后继的回归固定 — 2026-11-08

## 一、diary `_material` 返回想法行（延后项 #4 收口）

同一次写日记里 `list_active` 被查了两遍（`_material` 一次、`_write_record`
一次）：既有可避免的重复取数，也有两次读数之间恰好写入新想法时「摘要与
素材/锚点引用不同行」的不一致窗口。

- `_material` 返回 `(text, plan, reflections)` 三元组；
  `_write_record` 与 maybe_write 的散文路径复用同一份读数，
  `_reflections_today` 每次写日记只执行一次。
- 验证：diary 三套件（reflection / record_gate / diary）27 passed；
  ruff All checks passed。

## 二、P0-3 时间序后继补查的回归固定

2026-11-06 的修复（runs.py 的 `successor_displays` 按 id 经 `explain`
补查）当时没有测试固定目标场景——时间序查询（earliest/latest）只带回
被推翻的那条事实，active 后继按构造不在槽内，没有补查时 `sup` 就是
死代码。

新增 runs 级集成测试
`test_time_ordered_query_names_the_successor_when_it_is_not_in_the_slot`：

- 种子 lives_in 上海→北京 取代链；经 RunController 发送「以前落脚在哪」
  （时间序解释只回上海一条，北京不在槽内）；
- 断言系统提示里携带 `user:lives_in=北京`——该串只能来自 explain 的
  按 id 补查（回包里没有其它路径会引入北京），没有补查时断言必红。

验证：supersede 套件 7 passed（含新测试）；无补查时该断言失败
（北京不存在于任何其它上下文来源，是结构性红而非阈值红）。

## 诚实清单（未做项）

- runs 级测试经真实检索解释路径驱动，覆盖的是「时间序解释 + 后继补查」
  的组合；不含 embedding 检索形态（未配置，零 Provider 默认）。
