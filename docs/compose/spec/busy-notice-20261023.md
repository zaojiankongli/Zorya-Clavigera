---
feature: busy-notice
status: 已实现并复测（P-131，人格那一列）
updated: 2026-10-23
---

# P-131：她正在忙，而你正好来找她（chat.user_interrupt）

## 1. 缺的是什么

标尺里 `self.busy` 挂在 `chat.user_interrupt` 上 ✓，台词是「等一下，我看完这一段。」✓
——这句的意思不是「别烦我」，是「我在，我忙完就回」✓。

引擎里**「她忙」这件事早就有** ✓：`reply_hold` 的 busy 会把消息**停**下来（deferred reply ✓），
消息不丢 ✓、之后一起答 ✓。可**用户那边看到的是一句话发出去、没有回音** ✗——这正是 P-17
记过的「发了消息没反应」形状 ✗。

## 2. 这一片做了什么

- **停下的同时说一句** ✓：busy 停车时额外发一条 `conversation.typing` ✓，带 `reason="busy"` ✓；
  文字**取自语料** ✓（`slow_reply_notice()` ✓，和慢首字那条提示**同一个来源** ✓，不另写一句 ✓）。
- **只说给 busy** ✓：resting / off-duty 停车是「她根本不在」✓，「等一下，我看完这一段」在那种
  时候是假话 ✗；pacing 抽签的 dawdle 停车（没有 hold）也不说 ✓——那只是缓一拍，不是在忙 ✓。
- **壳：状态行不再只属于 run** ✓。原来那行灰字只在 `responding`（有 run）时渲染 ✓，
  而停车**没有 run** ✗——于是新加 `awayLine` ✓：`conversation.typing` 里 `reason === "busy"`
  的行进 `awayLine` ✓，渲染判据改成 `responding || awayLine` ✓；`conversation.delta` 与
  `conversation.run_state` 都会清掉它 ✓（她开始回答时，那句「等一下」就该消失 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_busy_notice.py -q
3 passed          # busy 停车会说 / off-duty 停车不说 / 壳在没有 run 时也渲染

$ cd core && uv run pytest -c pytest.ini ../tests/test_busy_notice.py \
    ../tests/test_deferred_reply.py ../tests/test_reply_hold.py \
    ../tests/test_reply_pacing.py ../tests/test_slow_reply_notice.py -q
39 passed

$ cd shell && pnpm lint && pnpm build
exit=0                       # 22 bundle；vue-tsc --noEmit 也过

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**负对照 A**（不说）：把 busy 判断改成 `if False:` → `test_a_busy_park_says_wait_a_moment` 红 ✓；
改回后 3 passed ✓。
**负对照 B**（到处说）：改成 `if True:` → `test_an_off_duty_park_says_nothing` 红 ✓
（她不在时也说「等一下，我看完这一段」✓）；改回后 3 passed ✓。
**负对照 C**（壳的判据）：把渲染改回 `responding` → 壳接线测试红 ✓；改回后 3 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **只覆盖 busy** ✓：resting / off-duty 停车仍是安静的 ✓（那种时候没有语料句 ✓，
  这一片不替她编 ✓）。
- **不是消息行** ✓：一句状态行 ✓，不进历史 ✓、不进证据 ✓、不新增数据库行 ✓。
- **浮窗不显示这行** ✓：状态行只挂在主窗的对话标题里 ✓（浮窗的 ChatPane 没有这个元素 ✓），
  **没有补** ✗。
- **`until` 没有展示** ✓（`reply_hold` 有预期结束时间 ✓，这一片只用语料句 ✓）；
  **没有做「等她回来」的倒计时** ✗。
- **没有 e2e** ✗：要触发得有 busy override 的植入步骤 ✓，这一片用 Core 测试 + 壳的静态接线测试 ✓；
  **没做真机目视** ✗。

## 5. 来源

- 标尺：`docs/persona/initiatives.json` 的 `self.busy`（trigger `chat.user_interrupt`）✓
- 承接：`docs/compose/spec/deferred-reply-20261015.md`（停车 ✓）、
  `docs/compose/spec/slow-reply-notice-20261022.md`（P-109：同一句、同一个出口 ✓）
- 存根：`core/src/sora/runtime/runs.py`（停车分支的 `conversation.typing` ✓）、
  `shell/src/composables/useCompanion.ts`（`awayLine` ✓）、`shell/src/App.vue`（渲染判据 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-131