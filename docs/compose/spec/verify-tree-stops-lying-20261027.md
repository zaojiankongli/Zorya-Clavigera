---
feature: verify-tree-stops-lying
status: 已修复并复测（P-286：两处「看着绿」已固定住；视觉审查第一次真的做了）
updated: 2026-10-27
---

# P-286：那条命令也会说假话

`scripts/verify_tree.py` 是「整棵树还绿吗」的唯一答案——所以它自己说错的时候，
没有别的东西在看。这一片抓到它两处说假话，一处让它**误报红**，一处让它**少报没做到的**。

## 1. 误报红：26 个跳过明明是「按设计」，它却判 PARTIAL

一次真实的 `uv run python scripts/verify_tree.py --perf`：

```
== perf_all_quick
   (partial: 26 step(s) skipped)

VERIFY_TREE_PARTIAL perf_all_quick (skipped work is not a pass)
[exit code: 1]
```

翻同一组的 JSON（`dist/perf-suite-quick-p286.json`）：`{PASS: 13, SKIP: 26}`，
**26 个的 `skip_reason` 全是 `quick profile`**——它们是被 `--quick` 按设计跳过的长场景。
P-285 专门为此写的豁免（`quick_skips`）**从来没生效过**。

根因是两处错**互相咬住**：

1. `perf_all.py` 的最后一行只写 `(partial: 26 step(s) skipped)`，**不带原因**；
   26 个 `(quick profile)` 在**上一行往上第 26 行**（`skipped: shell-lint (quick profile), ...`）。
2. `verify_tree.py` 的 `quick_skips()` 只看 `splitlines()[-1]`——那一行里**永远不会有**
   `(quick profile)`。

实测（不是推理）：把真实尾巴喂进去，`quick_skips() == False`。

修法是把**原因搬到它判读的那一行**，而不是把判读改宽：

```python
by_design = all(skip_reasons.get(name) == "quick profile" for name in skipped)
print(f"(partial: {len(skipped)} step(s) skipped){'(quick profile)' if by_design else ''}")
```

这是关键区别：**"跳过" 和 "为什么跳过" 必须在同一行**，否则下游只能靠猜。
不是 `quick profile` 的时候，它逐个打印那些跳过的成员和原因——那时它**应该**变红。

## 2. 少报：绿了，但 21 个门没被跑过

```json
{"selected": 39, "passed": 13, "failed": 0, "skipped": 26, "gating_failures": 0}
```

26 个跳过里，`gates: true` 的有 **21 个**（shell-lint、shell-build、五条旅程、
frozen-smoke、cancel-latency、loop-lag、session-stability……），另外 5 个是纯测量
（turn-baseline、first-token、turn-cost、db-growth、startup）。

所以 `VERIFY_TREE_OK 11 gate(s)`（P-284 那次）说的是**命令**，不是**树**。
现在它自己补一行，而且是**印在结论之前**：

```
unverified: 26 perf step(s) skipped by the quick profile, 21 of them gating -- this run did not exercise them
VERIFY_TREE_OK 11 gate(s)
```

位置是这一片改了两次的地方：第一版印在 `VERIFY_TREE_OK` **之后**，读起来像脚注；
更糟的是它挂在 `if failed or partial: return 1` 之后——**红的那一次一行都没印**。
本片自己那次真跑就是红的（pytest 有一处抖动，见 §5），于是最有用的一个数字
恰好缺席在需要它的时候。

数字从**报告文件**读，而且**只认这次跑出来的那一份**（`st_mtime < 本次开始时间` 就不用）：
上次会话留下的 JSON 会印出一个「曾经为真」的数，那比不印更糟。

## 3. 顺序：一个「失败且产物过期」的门，丢了「过期」两个字

```python
if result.returncode != 0:
    failed.append(name); continue        # ← 从这里出去了
if "STALE ARTIFACTS" in stdout:          # ← 永远到不了
    failed.append(name + ":stale-artifact"); continue
```

非零退出的门在**看到产物过期之前**就进了失败分支。于是「检查发现了缺陷」和
「检查查的是过期的字节」在输出里**长得一样**——而后者会让整份读数作废。

判读现在是 (returncode, stdout) 的纯函数，**过期那一级放最前**，
由 `tests/test_verify_tree_gate.py` 的负对照固定住（旧顺序下那条断言必然红）。

## 4. 首次真的做了视觉审查（历次切片的边界在此收掉一部分）

P-245 之后十几条账本行都写着「没有视觉审查」。这一次**用当前模型直接读了图**：
`output/playwright/` 下 **15 张原始截图**逐张看（anna-desktop / anna-sakura / anna-mobile /
appearance-settings / webview-profile-notice / technical-error-detail / inner-space /
inner-space-mobile / memory-facts / memory-persona / memory-revision / goal-card /
life-project / float / iridescent-character），可疑处再裁到 6–10 倍放大读，并**回到源码核对**。

**发现一个真缺陷（这一片没修，写下证据）**：`inner-space-mobile.png`（390x844）里
**输入区的操作行横向溢出**——分页说明「显示 5 个对话，已经是最早的一个。」被挤成
**约两个汉字宽的一列**，select 被裁成「对话」，「新对话」折成两行；`anna-mobile.png`
同一处也是两行。源码里能对上：`ChatPane.vue` 的 `.composer-actions`（第 435 行）
**没有 `flex-wrap`**，`.chat-thread` 有 `max-width: 150px`（第 404 行），
`@media (max-width: 700px)` 里没有任何一条让这一行换行或收起的规则——
于是「最先被牺牲」的是那句说明。P-274/P-275 的 44px 触控目标把它们**撑得更宽**了，
两片各自都对，加起来溢出。

## 5. 红的门只剩一个数字：`1 failed, 3963 passed`

本片的一次完整 `verify_tree.py --perf` 真的红了，而它只印出这一行：

```
== pytest
   1 failed, 3963 passed, 9 skipped, 2 warnings in 950.43s (0:15:50)
```

**哪一条红的，不在输出里**——它在 `stdout` 里，被这个脚本丢掉了。要查到它得再跑
**16 分钟**（或者去翻 `.pytest_cache`）。一个红了的门如果让人付出 16 分钟才能知道
红在哪，人就会学会不看它——这和「假绿」是同一枚硬币的另一面。

现在失败的 gate 会把诊断行一起印出来（`failure_detail`，最多 6 行，
只认 `FAILED` / `ERROR` / `E   ` / `AssertionError` 开头的行）：

```
== pytest
   1 failed, 3963 passed, 9 skipped, 2 warnings in 950.43s (0:15:50)
   ! FAILED ../tests/test_retrieval_scale.py::test_entity_exact_route_is_fast_on_a_large_table
```

**那一条到底是什么问题（本片查了，没修）**：`test_entity_exact_route_is_fast_on_a_large_table`
拿 `large < small * 2.8` 判「索引没丢」。**单独跑 5 次全过**（2.82s / 3.16s / 2.39s /
2.58s / 2.44s），整棵树的 pytest **跑了两轮都是一样的结果**（第一轮 `3952 passed` 全绿，
第二轮 `1 failed`）——**这是抖动，不是本片引入的回归**：`git status` 里本片没有碰
`core/src/sora` 的任何一行。但「它抖」这件事本身是真缺陷，记在这里，留给下一片
（把阈值改成「A/B 同进程比值 + 先量噪声」，或者干脆只断言查询计划）。

> 这是本仓库自己的规矩：「不要给性能测试写绝对毫秒断言」写得很清楚，而这个测试
> 用的是**两个不同大小的库之间的比值**——它离「绝对毫秒」只隔一层。抖的那一次
> 恰好证明了规矩是对的。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `verify_tree.py --perf`（本片之前） | `VERIFY_TREE_PARTIAL perf_all_quick`，exit 1；同组 `PERF_ALL_OK`，JSON 26 个 SKIP 全 `quick profile` |
| `perf_all.py --quick`（修后） | 末行 `(partial: 26 step(s) skipped)(quick profile)`；`PERF_ALL_OK` |
| `pytest ../tests/test_verify_tree_gate.py` | **16 passed** |
| `scripts/lint_scripts.py` | `LINT_SCRIPTS_OK`（本片第一版测试真被它抓到一处 E501，已改） |
| `pytest -q`（本片之前的整轮） | `3952 passed, 9 skipped, 2 warnings in 1039.61s (0:17:19)` |
| 真实 `verify_tree.py --perf`（修后整轮，**红**） | `VERIFY_TREE_FAIL pytest`——`1 failed, 3963 passed, 9 skipped`（950.43s）；同一次里 `perf_all_quick` 已不再误报：末行 `(partial: 26 step(s) skipped)(quick profile)`，判为通过 |
| `pytest -q`（修后整轮，第二次） | `3967 passed, 9 skipped, 2 warnings in 1066.80s (0:17:46)`——**全绿** |
| 真实 `verify_tree.py --fast --perf`（最终） | `unverified: 26 perf step(s) skipped by the quick profile, 21 of them gating -- this run did not exercise them` + `VERIFY_TREE_OK 6 gate(s)`，exit 0 |

## 边界（这一片**没有**做到的）

- **没有把 21 个门真的跑一遍**：`--quick` 仍然跳过它们，这一片只是让「跳过了」和
  「跳过了多少门」出现在同一屏上；**跑满是要另一次长跑**（那才是 P-287 的候选）。
- **视觉审查只覆盖 `output/playwright/` 的静态截图**：没有动效、没有真机、没有
  不同 DPI；**手机溢出那个缺陷没修**，只在源码里对上了原因。
- **`count_unverified` 不校验报告是不是本次的完整结果**：只比 mtime，人为把旧文件
  的 mtime 往后调就能骗过它（未做，因为那是刻意伪造，不是自然会发生的形状）。
- **三个门（ruff / shell_lint / shell_build）自己的「跳过」没有独立的形状检查**：
  它们要么跑要么红，没有 PARTIAL 分支可测。
- **`unverified` 那一行只覆盖 perf 组**：五道静态门和五条旅程**没有被跳过的分支**，
  所以「这次到底验证了树的多少」仍然只对 perf 组有数字，整体没有。
- **`failure_detail` 只认四种前缀**（`FAILED` / `ERROR` / `E   ` / `AssertionError`）：
  别的形状（比如某条门自己写的 `XXX_FAILED`）不会被摘出来——这次够用，不是通用解析器。
- **那一处抖动没修**：`test_entity_exact_route_is_fast_on_a_large_table` 仍然会偶发红，
  本片只是让红的时候说得清是哪一条。