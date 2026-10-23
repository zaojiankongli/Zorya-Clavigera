---
feature: mood-low-line
status: 已实现并复测（P-130，人格那一列）
updated: 2026-10-23
---

# P-130：她说自己不好受，她过一会儿会回来问一句（emotion.user_low）

## 1. 缺的是什么

标尺里 `mood.low` 挂在 `emotion.user_low` 上 ✓，台词是「你今天话很少。不想说就算了，
我在这儿。」✓——一句**观察**，不是一句**诊断** ✓。这条触发**没有接线** ✗。

不接线的风险很具体：**「你今天话很少」是一句关于对方的事实断言** ✗。只要**有人不开心**
就说它，会对一个聊了一整天的人说「你话很少」✗——**那是读心** ✗。

## 2. 这一片做了什么

**两个事实同时为真才说** ✓：

- **人真的说过** ✓：新读面 `AppraisalEmotionStore.recent_user_affect()` ✓ 读
  `appraisals` 里 `perspective = 'explicit_user'` 的行 ✓——那是从**他的原话**
  记下来的（`record_user_affect_statement_on` ✓），不是模型猜的心情 ✓；
- **这一天真的安静** ✓：`EnergyStore.load_view()` 的 `interaction_load` 是 **low** ✓
  （≤6 条 ✓）。没有这一半，那句「你话很少」就没有证据 ✗。

**两条时间纪律** ✓：陈述至少要**过了 30 分钟** ✓（她的回复已经回应过它 ✓，紧接着再
安慰一句是通知不是察觉 ✓）；只在**最近 6 小时**里找 ✓（昨天晚上的难过不该今天被当成
新的翻出来 ✓）。极性阈值 `pleasantness <= -0.2` ✓：记录器给明确的负面写 -0.7 ✓、
正负混杂写 0.0 ✓——0.0 是含糊，**不是**「他不开心」的理由 ✓。

优先级放在**最前** ✓：一个刚说过自己不好受的人，比纪念日 / 承诺 / 回忆 / 她自己的累
都要紧 ✓。`episode = mood:<appraisal_id>` ✓：同一句只安慰一次 ✓，第二句是新的 episode ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_mood_low_candidate.py -q
6 passed          # 安静+难过会说 / 聊一天不说 / 5 分钟前不算 / 正面陈述不说 / 同一句只一次 / 常量

$ cd core && uv run pytest -c pytest.ini ../tests/test_mood_low_candidate.py \
    ../tests/test_energy_low_candidate.py ../tests/test_recall_candidate.py \
    ../tests/test_initiative_relates_text.py ../tests/test_initiative_four_elements.py \
    ../tests/test_initiative_speaker.py -q
31 passed

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**这次实现踩到、并被测试当场抓住的坑**：`appraisals.created_at` 是 UTC 文本 ✓，
而 `since` 一开始直接用了本地偏移的 `now - 6h` ✓——SQL 里两个 TEXT 按**写下的数字**比，
不按它们指的时刻比 ✓（`energy.py` 的注释里写过同一个坑 ✓）。结果：2 小时前的陈述被
`created_at >= :since` 过滤掉 ✓，候选永远 None ✓，`test_a_quiet_sad_day_brings_her_back_to_it`
当场红 ✓。修法是在读面把边界 `.astimezone(UTC)` 再 isoformat ✓。

**排序纪律**：读面按 `created_at DESC, rowid DESC` 取 ✓——`appraisal_id` 是 uuid ✓，与插入顺序**不单调** ✓；同一个时钟刻度里记下的两句会以任意顺序回来 ✓，而「最新那句」正是这个读面存在的理由 ✓。`tests/test_order_by_tiebreak_sweep.py` 抓到的是**新站点** ✓（不是行号漂移 ✓），修的是**排序本身** ✓，不是加白名单 ✓。

**负对照 A**：删掉「这一天真的安静」这层 ✓ → `test_a_chatty_day_is_not_called_quiet` 红 ✓
（对聊了一天的人说「你话很少」✓）；改回后 6 passed ✓。
**负对照 B**：删掉 30 分钟年龄门槛 ✓ → `test_a_statement_from_five_minutes_ago_is_not_a_recollection`
红 ✓；改回后 6 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **只认显式情绪词** ✓：`_POS`/`_NEG` 两张词表（开心/难过/烦…）✓。**没有说出口的难过
  不会触发** ✗（这一片不做情绪推断 ✓，那是产品决策 ✗）。
- **安静 = 当天消息条数 ≤ 6** ✓（`LOAD_LOW_MAX` ✓）：是**代理指标** ✓，不是真的「他很少
  说话」的测量 ✗。
- **30 分钟 / 6 小时是声明的常数** ✓：没有量过「隔多久问最像人」✗。
- **同一句只问一次** ✓；被忽略也不再提 ✗。
- **`mood.low.close` 只在「亲密」阶段** ✓（语料自己的 stage 窗 ✓），本片没有额外调参 ✓。
- **没有 e2e / 没做真机目视** ✗：这条线是 Core 侧状态判断 ✓，壳只显示语料句 ✓。

## 5. 来源

- 标尺：`docs/persona/initiatives.json` 的 `mood.low` / `mood.low.close` ✓
- 记录器：`core/src/sora/cognition/emotion.py`（`record_user_affect_statement_on` ✓，本片只加读面 ✓）
- 承接：`docs/compose/spec/energy-low-line-20261023.md`（P-129：同一份负荷读数 ✓）、
  `docs/compose/spec/initiative-candidates-20261023.md`（候选源形状 ✓）
- 存根：`core/src/sora/application/initiative_speaker.py`（`_mood_candidate` ✓）、
  `core/src/sora/app.py`（接线 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-130