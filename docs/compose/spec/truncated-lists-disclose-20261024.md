---
feature: truncated-lists-disclose
status: 已实现并复测（P-157，诚实读数那一条线）
updated: 2026-10-24
---

# P-157：被截断的列表要说明自己是被截断的

## 1. 缺的是什么

「她的兴趣」显示 4 个 ✓、「她今天」显示 3 条 ✓、身份历史只读 20 版 ✓——这些**截断本身不是问题** ✓
（卡片有尺寸上限 ✓、读有上限 ✓），问题是**截断后什么也不说** ✗：一张停在第 4 个兴趣的卡片，读起来
就是「她只有 4 个兴趣」✗；一份停在 20 版的历史，读起来就是「她只变过 20 次」✗。

这和 P-136（读数要读，不要猜 ✓）、P-145（没量到 ≠ 0 ✓）、P-149（空的就说空 ✓）是同一条纪律 ✓：
**界面不许把「我看到的部分」说成「全部」** ✓。

## 2. 这一片做了什么

- 生活卡：兴趣超过 4 个、「她今天」超过 3 条时，各多一句「还有 N 个 / 还有 N 条」✓
  （`data-testid="life-interests-more"` / `"life-today-more"` ✓）；
- 身份历史：窗口满（`IDENTITY_WINDOW = 20` ✓）时说「只显示了最近 20 版；更早的版本没有列出来。」✓
  （`data-testid="identity-window-full"` ✓）；
- **阈值与切片用同一个数字** ✓：`slice(0, 4)` ↔ `- 4` ✓、`slice(0, 3)` ↔ `- 3` ✓、`limit: IDENTITY_WINDOW` ✓
  ——测试固定住这一致性 ✓，免得以后改了显示条数却把「还有 N」留在旧数字上 ✗。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_truncated_lists_disclose.py -q
3 passed          # 生活卡两句 / 阈值与切片同源 / 身份窗口满时的那句

$ cd shell && pnpm lint && pnpm build
exit=0

$ cd core && uv run python scripts/perf_all.py --component shell
15 个成员全绿 / PERF_ALL_OK      # 本轮先跑的整壳回归
```

**负对照**：删掉「还有 {{ moreInterests }} 个」那一行 ✓ → `test_the_life_card_says_when_it_is_showing_a_slice`
当场红 ✓；还原后 3 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **只补了「说」，没补「看全部」** ✗：兴趣与「她今天」都没有「展开看全部」的入口 ✓——这一片只让
  界面不再撒谎 ✓，没有让人真的看到第 5 个兴趣 ✗（那是下一个能力 ✓）；
- **20 版的窗口是 Core 的 `limit`** ✓：更早的版本**读得到** ✓（Core 支持更大的 limit ✓），只是界面没提供 ✓；
- **e2e 没有覆盖这两句** ✗：它们只在数据超过阈值时出现 ✓，而旅程里的数据量都小于阈值 ✓；
- **没有真机目视** ✗。

## 5. 来源

- 纪律：AGENTS.md「读数必须诚实」✓ / 本会话 P-136、P-145、P-149 的同一族 ✓
- 存根：`shell/src/components/CompanionLifeCard.vue`（两句 ✓）、`shell/src/components/SettingsPanel.vue`
  （`IDENTITY_WINDOW` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-157
