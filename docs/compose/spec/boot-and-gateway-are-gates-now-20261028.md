---
feature: 把「真实启动」与「入站渠道」搬进便宜的那一半门——我自己写下的缺口
status: done（门数 10 → 12）；同时记下 verify_tree 自身没有超时这件事
updated: 2026-10-28
---

# P-328 下次改 app.py，门会替我记得

## 1. 起点是我自己写下的那句话

P-327 的边界：

> **`verify_tree` 仍然不含 vault/gateway/acceptance**——那是刻意的分工（verify_tree 是廉价的
> 一半，`perf_all` 是全量）。这一轮是**手动补跑**，不是把它们并进门里；**下次改 `app.py` 我不会
> 自动想起这件事——这就是缺口本身。**

**「我不会自动想起」是可以修的。** 靠记性不是工程，靠门才是。

## 2. 挑什么进门：只要是便宜且独立的

| 候选 | 耗时 | 进？ |
|---|---|---|
| `acceptance_smoke.py` | **2 s** | **进** |
| `verify_qq_channel.py` | **2 s** | **进** |
| `perf_all --quick --component vault` | 162 s | 不进（留在 `perf_all`） |
| `shell-vault-privacy-e2e` | 27 s | 不进（同上） |

两个都实测过（各 2 s），并各自打印终态标记（`ACCEPT_SMOKE_OK` / `QQ_CHANNEL_E2E_OK`）、退出 0。

## 3. 为什么偏偏是这两个

**`acceptance_smoke` 是唯一一个「真的把 app 建起来并跟它说话」的门。** 它覆盖：

```
READY / HEALTH / AUTH / BAD_AUTH / STDIO_ISOLATION
```

**那正是 `app.py` 装配出来的东西。** P-315 改的 `app.py`（gateway store 晚绑定）当时在这份
门清单里**一个启动门都没有**——10 道门全是静态检查、单元测试和浏览器旅程。

**`verify_qq_channel` 驱动一条入站消息穿过真实 gateway 路由直到回话。** P-315 也改了
`gateway/store.py`。它补上了「gateway 面」的便宜一半；而 162 s 的 vault 矩阵仍然留在 `perf_all`
——一个 160 秒的组件属于全量门，不属于「一条命令问整棵树还绿吗」。

## 4. 结果

```
GATES  = ruff, pytest, doc_claims, shell_lint, shell_build,
         acceptance_smoke, gateway_qq_channel          <- 新增两个
JOURNEYS = e2e_inner_space, e2e_memory, e2e_ui, e2e_life_project, e2e_appearance
```

**`VERIFY_TREE_OK 12 gate(s)`**（原来是 10）。代价约 4 s，相对一条 25 分钟的整树运行是噪声。

## 5. 顺带发现：`verify_tree` 自己跑 gate 时没有超时

```python
result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
```

**没有 `timeout=`。** AGENTS 里那条「门自己不能有『永不返回』这个失败方式」是针对 `perf_all`
的成员写的；`verify_tree` 自己的调度器**没有这条保护**——一个卡住的 gate 会让整条命令永远停着，
而「还在跑」和「已经过了」从外面看是同一个样子。

**这一条我没有改**，理由写在这里而不是默默修掉：

- 加超时就是给每条 gate 定一个「多久算卡住」。本机的 `pytest` 已经要 1496–1791 s，
  **任何紧的上限都会在慢机器上误杀**；松的上限（比如 1 小时）挡不住「卡住」这个形状。
- 这不是本片的目标，而且动它会让 `classify()` 多一条分支（超时该判 fail 还是 partial？），
  那是需要单独量的一件事。

**所以把它记成一条已知边界**：`verify_tree` 的失败方式里有「永远不返回」，本片没有改善它。

## 6. 边界

- **只加了两个门**：vault / staged-conversion / privacy-restore 仍然只在 `perf_all` 里；
  **如果下次改的是那几条路径，门仍然不会替我记得。**
- **门的清单没有测试固定**：`LIGHT = [GATES[0]]` 只取 ruff，没有测试断言 `GATES` 的长度或内容，
  所以我加两个门不需要改任何测试——**这既是好事（好加）也是坏事（好被无意识地删掉）**。
- **`verify_tree` 调度器仍无超时**（§5）。
- **无真机**：`acceptance_smoke` 与 `verify_qq_channel` 都是本机子进程与 loopback。