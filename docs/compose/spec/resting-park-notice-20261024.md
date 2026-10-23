---
feature: resting-park-notice
status: 已实现并复测（P-144，夜间那一条线）
updated: 2026-10-24
---

# P-144：她不在的时候，也要说一句「她不在」

## 1. 缺的是什么

P-131 让**忙时停车**有一句话可说 ✓，但它的判断只覆盖 `HOLD_BUSY` ✓，理由写在代码里：
「resting / off duty 是她完全不在，说『等一下，我看完这一段』会是谎」✓——这个判断是对的 ✓，
**但结论（什么都不说）是错的** ✗：

- 夜里发一条消息 → 没有回复、没有解释 ✓，而且这个沉默**持续到第二天上班** ✗；
- 这正是 P-131 自己命名的那个形状——「发了消息没反应」✗，只是它更长 ✗。

## 2. 这一片做了什么

**休息时停车也有一句，但那句是「应用的」，不是她的** ✓：

- 核心侧：`reason == HOLD_RESTING` 时发 `conversation.typing {reason: "resting", text: …}` ✓，
  文案「她这个点不在，09:00 之后回你。」 ✓——**时刻来自 hold 本身** ✓（`hold_until` = 下一个上班时点 ✓，
  `companion_life` 算的 ✓，不是猜的 ✓）；拿不到时刻就说「回头再回你」✓；
- 壳侧：`p.reason === "busy" || p.reason === "resting"` 都进 away 行 ✓（原先只认 busy ✗，
  换了 reason 会被静默丢掉 ✗）；仍然是「下一条回复到来就清掉」✓，不假装有 run ✓。

**为什么不复用她的语料** ✓：语料里她的句子是「我有点困了」/「等一下，我看完这一段」✓，
在 03:00 都是**替她编一个状态** ✗。这里要说的事实只有「她不在 + 什么时候回来」✓，
那是应用的句子 ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_busy_notice.py -q
3 passed          # 忙时说她那句 / 休息时说应用那句（含 09:00、reason=resting、无 run）/ 壳按 reason 分流

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把 resting 分支改成永不成立 ✓ → `test_an_off_duty_park_says_when_she_is_back` 当场红 ✓
（`len(notices) == 1` 得到 `[]` ✓）；改回后 3 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有 e2e** ✗：这条要看时钟（03:00 + 09:00–18:00 的作息）✓，旅程拿不到可控时钟 ✓；
  这一片靠 Core 测试 ✓ + 壳的静态接线测试 ✓；
- **文案是我写的** ✓，不是量出来的 ✓（“她这个点不在”是否最不冒犯 ✗，没有做过真人对照 ✗）；
- **只覆盖「不在」这一种** ✓：`dawdle`（她只是慢一拍）仍然不说 ✓（那是 P-131 的既有判断 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 承接：`docs/compose/spec/busy-notice-20261023.md`（P-131：**忙时那句** ✓，边界写着「只有 busy」✓）
- 存根：`core/src/sora/runtime/runs.py`（`HOLD_RESTING` 分支 ✓）、
  `shell/src/composables/useCompanion.ts`（reason 分流 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-144
