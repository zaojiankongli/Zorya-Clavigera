---
feature: trigger-dispositions
status: 已实现并复测（P-135，人格那一列的结构门）
updated: 2026-10-24
---

# P-135：每条标尺触发器都要有一个归宿

## 1. 缺的是什么

人格审计发现过一类**不会自己报错**的问题 ✓：标尺声明了 **15 个触发器** ✓，引擎里 **5 个根本
没有路径** ✗——没有任何东西拿语料对照说话侧 ✓，所以缺的那几条只是「没人说」，不是「红了」✗。

把缺的逐条补上（P-116…P-134 ✓）之后，还缺一件**防回退**的东西 ✓：下一次有人往语料里加一条
触发器，或者改掉某个 producer 的 trigger 字符串，**没有任何门会响** ✗。

## 2. 这一片做了什么

一张**归宿表** ✓（`core/src/sora/persona/dispositions.py` ✓，不 import 任何东西 ✓）：

| 归宿 | 含义 | 现有条目 |
|---|---|---|
| `WIRED_TRIGGERS` | 说话侧真的能说出来 | 13 条（纪念日 / 开机 / 回来 / 钟点 / 安静 / 冷落 / 承诺 / 回忆 / 念头 / 心情低 / 累 / 屏幕在场 …）|
| `NOTICE_ONLY_TRIGGERS` | 语料句被用，但不是被挑出来说的 | `chat.user_interrupt`（`slow_reply_notice()` 那句 ✓，慢首字 P-109 与忙时停车 P-131 在说 ✓）|
| `INTENTIONALLY_UNWIRED` | 故意不接，**必须带理由** | `life.activity`（语料的阅读/听歌/发呆在引擎里没有来源 ✓，说了就是编 ✓）|

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_trigger_dispositions.py -q
5 passed          # 恰好一个归宿 / 无孤儿 / 说接线的真在说话侧 / 说不接的不在说话侧 /
                  # notice-only 的句子读得到 / 180+ 那个 band 没被冒认

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**三条负对照**（改回后 5 passed ✓）：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 忘记归类 | 从 `WIRED_TRIGGERS` 删掉 `presence.return` | `triggers with no disposition: ['presence.return']` ✓ |
| 冒认接线 | 把 `life.activity` 加进 `WIRED_TRIGGERS` | 两条红 ✓：既重复声明、源码里又搜不到 ✓ |
| 声明过期 | 把已接的 `presence.return` 放进 `INTENTIONALLY_UNWIRED` | 两条红 ✓：重复声明 + 说话侧确实有它 ✓ |

## 4. 边界（这一片**没有**证明的）

- **只证明「字符串在说话侧出现」** ✓：一个 trigger 出现在源码里，不等于它**一定**能触发 ✓
  （例如被一个恒 False 的分支挡住 ✓）——这一片不做执行级证明 ✗；
- **语料内容是否像人仍然归人看** ✓（这一片只管「有没有人会说」✓）；
- **`life.activity` 仍是故意不接** ✓：要接它得先有「她自己的活动」模型 ✓（产品决定 ✗）；
- **没有 e2e / 没做真机目视** ✗（这一片是静态结构门 ✓）。

## 5. 来源

- 审计：`docs/compose/spec/persona-gap-review-20261022.md` §2（**15 个触发器、5 个没路径** ✓）
- 标尺：`docs/persona/initiatives.json` ✓
- 存根：`core/src/sora/persona/dispositions.py`（归宿表 ✓）、
  `core/src/sora/application/initiative_speaker.py`（producer ✓）、
  `core/src/sora/runtime/runs.py`（notice ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-135