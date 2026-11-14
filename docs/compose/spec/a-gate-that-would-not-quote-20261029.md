---
feature: 门从不说自己花了多久；`--light` 用全绿的字说只跑了 lint
status: done；含两次自我纠错
updated: 2026-10-29
---

# P-370 一个不会报价的门，和一个借来的绿

## 1. 起点：我一直在凭记忆说树的价钱

过去十几片我写过「整棵树 ~25 分钟」「这一片让树多 ~29 s」——**全是记忆**。上一片更糟：我把六个秒数
**加起来**，就写了「代价：整棵树多 ~29 s」。

```
$ grep -n 'elapsed|perf_counter|total' core/scripts/verify_tree.py
(no hits)
```

**决定「这个改动付不付得起」的门，自己不说它花了多久。**

## 2. 让它报价

```
tree time: 1395.9s for 23 step(s); slowest: pytest 966.4s, eval_all 164.9s,
   e2e_inner_space 95.7s, e2e_copresence_shared 17.4s, vault_conversion_crash_windows 16.1s
```

（**这是 2026-10-29 一次真实运行的读数**：23 步 1395.9 s ≈ 23.3 分钟。）另外**每个失败的门的失败日志头里多一行 `gate_seconds:`**——红的时候，
「它花了多久」和「它为什么红」一样是现场的一部分。

### 第一次跑，它把自己算成了负数

```
tree time: 357.9s for 23 step(s); slowest: eval_all -1792466955.4s, e2e_inner_space -1792466993.1s, …
```

**`started_at = time.time()`（墙钟）减去 `perf_counter()`（单调钟）** ——我把两个时钟混用了。

修法：`started_at` 保留墙钟（`count_unverified` 要拿它比 mtime），**另开一个 `gate_started =
time.perf_counter()`** 只用于计时。

**一个正在给自己装秒表的门，第一次跑出了一个负的秒数。**

## 3. 顺手撞到：`--light` 借了全绿的词

修完后用 `--light` 冒烟，输出是：

```
$ uv run python scripts/verify_tree.py --light
   All checks passed!
VERIFY_TREE_OK 1 gate(s)
```

**它只跑了 ruff，却打出了和全树一样的 `VERIFY_TREE_OK`。** `--structure` 早就有自己的标记和免责句
（P-330/P-353），**`--light` 一直没被处理**——**最后一条「不检查树却能打出树是绿的」的路。**

现在：

```
tree time: 0.1s for 1 step(s); slowest: ruff 0.1s
VERIFY_TREE_LINT_OK 1 gate(s)
NOT a green: this tier runs ruff ONLY -- pytest, the shell build, the boot/gateway/vault gates
and every journey were NOT run.
```

`verdict_marker` 从 `structure_only: bool` 改成 `tier: str`（`light` / `structure` / `full`），
**三档三个标记**，并有三条断言固定「谁都不许借全绿的字」。

## 4. 上一轮那六条旅程的稳定性（补测）

```
$ for i in 1..3; for s in busy float goal copresence_shared skills qq_pairing; run
--- pass 1 done / pass 2 done / pass 3 done      # 18 次运行，0 次失败
```

**18/18 通过。** 搬进树的六条**没有抖动**（至少 3 遍内）。

## 5. 边界

- **`tree time` 是一次运行的读数**：它随机器负载大幅浮动（本次 pytest 1180–1195 s 之间波动过），
  **不是基准，只是现场**。
- **`--light` 仍然存在**：它现在诚实，但**仍然只跑 lint**；`VERIFY_TREE_LINT_OK` 里的 `OK` 只修饰
  「lint 通过」这件事。
- **`--fast`（只跑 GATES、不跑旅程）仍然打全绿标记**：**我没有改它**——它跑的是 15 道门，不是 lint；
  **但它同样不跑 13 条旅程**，这一点**仍然是「全绿」这个词的边界**。
- **失败的门的 `gate_seconds` 只在写日志时记录**：跑成功的门不写磁盘，**所以历史耗时无法回看**。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。