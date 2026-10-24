---
feature: truncated-lists-open
status: 已实现并复测（P-158，诚实读数那一条线）
updated: 2026-10-24
---

# P-158：截断的列表要能打开

## 1. 缺的是什么

P-157 让被截断的列表**说**自己是截断的 ✓（「还有 N 个」「只显示了最近 20 版」✓），但那是**死路** ✗：
一句「还有 3 个」而没有打开它的办法 ✓，只比不吭声好一点 ✓。**说得出**与**看得到**是两件事 ✓。

## 2. 这一片做了什么

- 生活卡的「还有 N 个」（兴趣 ✓）/「还有 N 条」（她今天 ✓）变成**按钮** ✓：点开显示全部 ✓，
  按钮变成「收起」✓；展开就是**不切片** ✓（不是再算一个更大的数字 ✓）；
- 身份历史窗口满了可以「看更早的版本」✓：把 `limit` 从 20 抬到 100 ✓（**一次放宽，不是分页** ✓——
  人读自己的历史是一口气读完 ✓）；
- 显示条数的数字**仍然只有一处定义** ✓（`IDENTITY_WINDOW` / `IDENTITY_WINDOW_WIDE` ✓，切片与文案同源 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_truncated_lists_open.py ../tests/test_truncated_lists_disclose.py -q
6 passed          # 两个「还有 N」是按钮 / 展开 = 不切片 / 历史能放宽 / 句子引用当前窗口

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把读窗口改回固定的 `IDENTITY_WINDOW` ✓（等于「放宽」按钮失效 ✓）→
`test_the_identity_history_can_widen_its_window` 当场红 ✓；还原后 6 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **展开的移动端高度没有实测** ✗：卡在 390px 下有 56px 上限 + `overflow-y: auto` ✓，理论上是卡内滚动 ✓，
  但**没有量** ✗；
- **100 版之后仍是死路** ✓：`IDENTITY_WINDOW_WIDE = 100` 满了还会说「只显示了最近 100 版」✓，
  而**没有第三档** ✗——一个够用的上限 ✓，不是无限 ✓；
- **「她今天」的展开没有 e2e** ✗：旅程里的「她今天」不到 4 条 ✓；兴趣的展开同样没有 ✓；
- **没有真机目视** ✗。

## 5. 来源

- 承接：`docs/compose/spec/truncated-lists-disclose-20261024.md`（P-157：**说** ✓）
- 存根：`shell/src/components/CompanionLifeCard.vue`（两个展开 ✓）、
  `shell/src/components/SettingsPanel.vue`（`IDENTITY_WINDOW_WIDE` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-158
