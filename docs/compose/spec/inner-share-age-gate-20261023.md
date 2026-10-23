---
feature: inner-share-age-gate
status: 已实现并复测（P-132，内在生活那一条线）
updated: 2026-10-23
---

# P-132：「她压了多久」——刚记下的心事不算压着

## 1. 缺的是什么

P-40 让她的私密空间里那句「我先记一下」能被提出来 ✓（理由只有「我有一句想跟你说」✓、
正文仍从那道闸出来 ✓）。路线图 P-40 的「未做」里写得明白：**没有「她压了多久」的时间闸** ✗。

后果很具体：一条**十分钟前**刚记下的心事 ✗，下一拍心跳就来提「我有一句想跟你说」✗——
那不是**压着**，是**倒出来** ✗。

## 2. 这一片做了什么

- **一道闸** ✓：`INNER_SHARE_MIN_AGE_HOURS = 6` ✓（`life_loop.py`，与提案常量放在一起 ✓）。
  比它新的、**读不出年龄的**那条**继续躺在抽屉里** ✓（`recorded is None` 也是跳过 ✓，
  证明不了年龄就不当作「压着」✓），后面的心跳在它够岁数后再考虑 ✓。
- **逐条判，不是整批判** ✓：旧 + 新混在一起时，提**旧的那条** ✓——不是「有旧的就全放行」✗。
- **旧的那条优先的纪律不变** ✓（`reversed(thoughts)` ✓），去重不变 ✓，草稿不提议不变 ✓
  （inner-life §4.2 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_inner_share_age_gate.py -q
4 passed          # 十分钟前的不提 / 够岁数的提 / 旧的+新的一起时提旧的 / 6h 是声明常数

$ cd core && uv run pytest -c pytest.ini ../tests/test_inner_share_age_gate.py \
    ../tests/test_inner_share_proposal.py ../tests/test_her_creative_impulse.py -q
21 passed

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**既有测试的改写（不是删除）**

`tests/test_inner_share_proposal.py` 里三条「有心事就会被提」的测试现在**先把那条心事变老**
（`_age()` 更新 `created_at`）再断言 ✓；`tests/test_private_space_switch.py` 那条「开着就会提」
的**前置条件**同样变老 ✓（它测的是开关，不是年龄 ✓）——行为是有意改变的，断言跟着改 ✓，
没有删任何断言 ✓。

**负对照**：把闸删掉（`if False:`），`test_a_thought_from_ten_minutes_ago_is_not_proposed`
当场红 ✓（`ProducerReport(proposed=1, ...)` ✓）；改回后 4 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **6 小时是声明的常数、不是测出来的** ✓：没有量「隔多久提最像人」✗。
- **被拒的那条仍不会重提** ✓（那是 P-40 记下的**产品决定** ✓，这一片没改 ✗）。
- **只在提案侧** ✓：她自己的想法照旧不进口头提示 ✓（提示要发去云端 ✓，隐私规则在
  `runtime/context.py` ✓）；这一片没有放松任何隐私边界 ✓。
- **没有 e2e / 没做真机目视** ✗：门槛是时间函数 ✓，Core 测试覆盖 ✓。

## 5. 来源

- 路线图：`docs/spec/sora-overall-plan.md` §11.9 P-40 段（**未做**：没有时间闸 ✓）
- 规格：`docs/spec/inner-life-private-self-v1.md` §6（分享的六道检查 ✓）
- 承接：`docs/compose/spec/she-wants-to-say-20260720.md`（P-40：**提议侧** ✓）
- 存根：`core/src/sora/application/life_loop.py`（`INNER_SHARE_MIN_AGE_HOURS` / 闸 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-132