---
feature: energy-low-line
status: 已实现并复测（P-129，人格那一列）
updated: 2026-10-23
---

# P-129：她累了一天，会说一句（life.energy_low）

## 1. 缺的是什么

标尺里 `self.sleepy` 挂在 `life.energy_low` 上 ✓，只在 **night / late** 两个时段 ✓——
「我有点困了，先眯一会儿。你要有事就等我醒。」✓。可这条触发**没有接线** ✗。

不接线的理由也成立过：**「我累了」是关于她自己的状态的断言** ✗，**时钟一个人证不明它** ✗。
只按小时说困，和按点发通知没有区别 ✓。

## 2. 这一片做了什么

**让她自己的负荷读数来作证** ✓：`EnergyStore.load_view()`（P- 早就有，投影 `rest` 需要与
当天消息量，不新建表 ✓）里两件事**任一为 `low`** 才说 ✓：

- `social_energy` 是「今天聊掉的」的倒数 ✓：一天说太多，就是没有余力了 ✓；
- `cognitive_load` 是 `rest` 这条需要的同一个 band ✓（`band_of` 是唯一的 band 函数 ✓）：
  忙了一天，从另一边说同一件事 ✓。

**安静的一天不是「用完了」，是安静** ✓：那种日子她不说困 ✓（负对照）✓。

实现：`_energy_candidate(now)` ✓ 读负荷视图 ✓（读失败 = 没有候选，不是崩 ✓）；
`InitiativeSpeaker` 多一个可选 `energy=` ✓（`app.py` 接 `EnergyStore` ✓，测试可为 None ✓）；
派发顺序放在**最后** ✓（一个安稳的白天没有「纪念日 / 承诺 / 回忆 / 她想说的事」
那么要紧 ✓）；**小时判断不在这里** ✓——语料条目的 `time_of_day` 窗口负责 ✓，
被它拒绝就自然落到钟点句 ✓（`_pick` 返回 None 会继续走时间触发 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_energy_low_candidate.py -q
4 passed          # 用完了会说 / 安静的一天不说 / 下午不说 / 一天一次

$ cd core && uv run pytest -c pytest.ini ../tests/test_energy_low_candidate.py \
    ../tests/test_recall_candidate.py ../tests/test_initiative_relates_text.py \
    ../tests/test_initiative_four_elements.py ../tests/test_initiative_speaker.py \
    ../tests/test_initiative_stage_cap.py ../tests/test_agenda_view.py -q
48 passed

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**负对照**：把「负荷说用完了」这一层判定删掉（候选永远成立），
`test_a_quiet_day_is_quiet_not_sleepy` 与 `test_she_says_it_once_a_day` 当场红 ✓
（2 failed / 2 passed，安静的一天也被判成「用完了」✓）；改回后 4 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **band 是投影、不是测量** ✓：`social_energy` 由**当天消息条数**换算 ✓
  （≤6 / 7-20 / >20 ✓），`cognitive_load` 由 `rest` 需要投影 ✓；
  **没有量过「她说困的频率像不像人」** ✗。
- **时段只有在语料窗内才说** ✓；**窗外的「累了」不会说** ✓（也不该说 ✓）。
- **同一天只说一次** ✓（`episode = spent:<local day>` ✓，被忽略也不再提 ✗）。
- **`rest` 需要不存在时** ✓：`cognitive_load` 是 None ✓，只看 `social_energy` ✓，
  **不会因为读不到就报「用完了」** ✓。
- **没有 e2e / 没做真机目视** ✗：这条线是 Core 侧状态判断 ✓，壳只显示语料句 ✓。

## 5. 来源

- 标尺：`docs/persona/initiatives.json` 的 `self.sleepy`（trigger `life.energy_low`）✓
- 承接：`docs/compose/spec/energy-load-20261013.md`（负荷读数 ✓）、
  `docs/compose/spec/initiative-candidates-20261023.md`（候选源形状 ✓）
- 存根：`core/src/sora/application/initiative_speaker.py`（`_energy_candidate` ✓）、
  `core/src/sora/presence/energy.py`（`load_view`，未改 ✓）、`core/src/sora/app.py`（接线 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-129