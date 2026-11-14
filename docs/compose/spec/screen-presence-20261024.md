---
feature: screen-presence
status: 已实现并复测（P-134，presence 那一条线）
updated: 2026-10-24
---

# P-134：屏幕在场——「你盯这个屏幕很久了」终于有信号

## 1. 缺的是什么

标尺里 `work.overlong` 挂在 `presence.continuous_work` 上 ✓（窗口 90–180 分钟 ✓），台词是
「你盯这个屏幕很久了。我不是要催你，就是你眨眼的次数变少了。」✓。审计一直把它记成
**「无信号、未接线」** ✗——引擎不知道「这个人还在不在屏幕前」✗。

## 2. 这一片做了什么

**一个诚实的观测口** ✓，只回答一个事实：**她的窗口连续可见了多久** ✓。

- **新 store** `ScreenPresenceStore`（`core/src/sora/presence/screen.py` ✓）：按窗口（`main` /
  `float` ✓）记「从什么时候开始可见」✓；**隐藏就清零** ✓；**心跳断超过 5 分钟就当不在** ✓
  （关窗/被杀/休眠都走这条 ✓，恢复后重新起算 ✓）；**多窗口取最大** ✓（浮窗常驻时，主窗隐藏
  不该把它清零 ✓）；未声明的窗口名 → 拒绝 ✓。
- **不写入数据库** ✓：在场是**活的信号**，不是关于这个人的记录 ✗。Core 重启就忘掉 ✓，壳的下一拍
  心跳重新建立 ✓。**没有键盘/鼠标监听、没有截图、不判断「你在工作」** ✓。
- **新 IPC** ✓：`presence.report {window, visible}` → `presence.state {window, visible,
  continuous_minutes}` ✓（协议由 `generate_protocol.py` 重新生成 ✓、drift 门通过 ✓）。
- **壳** ✓：`useCompanion(surface)` ✓ 每分钟 + 每次 `visibilitychange` 报一次 ✓（失败 swallow ✓，
  绝不影响回合 ✓）；主窗传 `"main"` ✓、浮窗传 `"float"` ✓。
- **说话侧** ✓：`_continuous_work_candidate` 在 **90 ≤ 分钟 < 180** 时说 `work.overlong` ✓
  （`signal=("minutes", …)` ✓，语料的窗口负责 ✓），一天一次 ✓。

## 3. 为什么 180+ 的 `work.no_break` 故意不接

它的语料承诺**「每十分钟一次，直到你站起来」** ✓。可标尺自己的成本策略是**每 45 分钟一条 +
每日额度** ✓——引擎**做不到**那个节奏 ✗，而且 `pick_initiative` 在当天已有行之后会选
variant[1]（正是那句「我要开始烦你了」）✗，于是她会**说一句自己不会兑现的话** ✗。
这一片选择**记录这个矛盾**（`CONTINUOUS_WORK_MAX_MINUTES` 与候选里的 docstring ✓），
而不是把一条注定违约的线接上 ✓。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_screen_presence.py -q
9 passed          # 心跳累积 / 隐藏清零 / 断拍不算 / 双窗取最大 / 未知窗口拒绝 /
                  # 90 分钟会说 / 30 分钟不说 / 常量 / 壳的窗口名

$ cd core && uv run pytest -c pytest.ini ../tests/test_screen_presence.py \
    ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py -q
15 passed         # 新 ctx 属性已声明且被读；新命令在 HANDLERS 里

$ cd core && uv run pytest -c pytest.ini ../tests/test_protocol_surface.py \
    ../tests/test_ipc.py ../tests/test_ipc_dispatch.py -q
14 passed         # 事件已声明、命令有处理器

$ cd core && uv run python scripts/protocol_drift.py
PROTOCOL_DRIFT_OK   # 生成物与源码逐字节一致

$ cd shell && pnpm lint && pnpm build
exit=0            # 22 bundle；vue-tsc --noEmit 过

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**三组负对照**（全在 store/speaker 的关键判断上，改回后 9 passed）：

| 负对照 | 改动 | 结果 |
|---|---|---|
| A 可见性 | `if not visible:` → `if False:` | 隐藏的窗口仍被算作在场（101 分钟 / 60 分钟）✓ 2 条红 |
| B 断拍 | 去掉 `now - last > STALE_AFTER` | 心跳断 6 分钟后仍算连续 ✓ 1 条红 |
| C 依赖 | speaker 恒 `return None` | 90 分钟也不再提醒 ✓ 1 条红 |

## 5. 边界（这一片**没有**证明的）

- **它测的是窗口，不是人** ✓：窗口开着不等于人在看 ✗——这是刻意的，也是这句话能说出口的唯一边界 ✓。
- **不跨 Core 重启** ✓：重启后从 0 开始 ✓；**没有持久化** ✗（在场不是记录 ✓）。
- **90 分钟是语料的窗口** ✓，**没有量过「多少分钟提醒最像人」** ✗。
- **180+ 不接** ✓（见 §3 ✓）；**没有做「站起来检测」** ✗（那需要真正的人体信号，本项目不做 ✗）。
- **没有 e2e** ✗：`e2e_float` 是即时模式 ✓，等不到 90 分钟 ✓；这一片用 Core 测试 ✓ + 壳的
  静态接线测试 ✓；**没做真机目视** ✗。

## 6. 来源

- 标尺：`docs/persona/initiatives.json` 的 `work.overlong` / `work.no_break` ✓
- 审计：`docs/compose/spec/persona-gap-review-20261022.md` G-02 段附近「`presence.continuous_work`
  无信号、未接线」✓
- 存根：`core/src/sora/presence/screen.py`（store ✓）、`core/src/sora/ipc/handlers/life.py`
  （`presence_report` ✓）、`core/src/sora/application/initiative_speaker.py`
  （`_continuous_work_candidate` ✓）、`shell/src/composables/useCompanion.ts`（心跳 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-134