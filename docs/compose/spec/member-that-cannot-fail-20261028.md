---
feature: 我改了一个门，然后发现它「永远不会失败」是被测试固定的设计决定——已回退
status: 已回退（无代码变更）；发现与理由如实记录
updated: 2026-10-28
---

# P-323 我找到了一个洞，然后发现那个洞是被人刻意锁上的

## 1. 上一轮留下的反方向边界

P-322 的边界写着：

> **只验了「标记 → 整轮跳过」这个方向**：我没有验「有没有成员**没有**印标记却其实跳过了」。

**反方向更危险**：印了标记没被认出来，输出里还看得见；**完全不说**的跳过，输出里只有 `[  ok  ]`。

## 2. 怎么找的（含一次检测器自身的错）

AST 扫 `perf_all` 成员脚本的 `main()`：找「早退 0」的分支，检查分支里有没有打印跳过标记。

第一版检测器有错：**f-string 不是 `ast.Constant`**，所以 `print(f"PERF_MEMBER_SKIPPED: …")` 被
判成「没有标记」。25 个结果里一堆假阳性（`if returncode == 0 and "..._OK"` 是成功路径）。
改成遍历 `JoinedStr` 字面量片段并排除成功路径后，收敛到 **7 处**。

## 3. 七处逐条判

| 位置 | 判 |
|---|---|
| `frozen_smoke.py:105/106/110` | 只在 `--staleness-only` 分支，`perf_all` 不走它 |
| `frozen_staleness.py:42/46` | **看起来是真缺陷** → 见 §4，**其实是被固定的决定** |
| `startup_time.py:117` | 见 §6 |
| `watchdog_check.py:129` | 成功路径 |

## 4. 我改了什么，以及为什么必须回退

`frozen_staleness.py` 四种结果全部 `return 0`：

```python
if not exe.exists():      print("FROZEN_ABSENT");     return 0
if not internal.is_dir(): print("FROZEN_INCOMPLETE"); return 0
stale = _report_staleness()
print("FROZEN_STALE" if stale else "FROZEN_CURRENT"); return 0
```

而它注册为 `gates=True`。**一个不可能失败的门。** 我按兄弟 `frozen_smoke.py` 的约定
（absent→SKIP 标记、incomplete→return 1）改了它，并用真实的目录移走做了负对照——
`[  ok  ]` + `PERF_ALL_OK` exit 0 变成 `[ SKIP ]` + `PERF_ALL_NOTHING_RAN` exit 1。

**然后整棵树红了**，`test_frozen_smoke_gate.py` 拦住我：

> it exits 0 in every case -- absent, incomplete, stale, current -- because a non-zero
> exit would redden every developer who has not re-frozen and **they would learn to
> ignore the member**.

而且它固定了四个标记名（`FROZEN_CURRENT` / `FROZEN_STALE` / `FROZEN_ABSENT` /
`FROZEN_INCOMPLETE`）与 `"return 0" in src and "return 1" not in src`。**我三处都违反了。**

**已回退**：`git checkout -- core/scripts/frozen_staleness.py tests/test_performance_catalog.py`，
`test_frozen_smoke_gate.py` + `test_performance_catalog.py` **31 passed**。

## 5. 这条设计决定是对的，而且它已经有配套机制

「陈旧」那一条**不需要成员自己失败**——跑现有成员时输出：

```
[  ok  ] frozen_staleness.py  the packaged Core contains the current source (or says it does not)
         ! WARNING frozen exe is older than core/src/sora by 23.4h ...
STALE ARTIFACTS: frozen-staleness -- a member passed against an artifact older than the source it packages
```

`perf_all` 自己比产物与源码的时间戳，打 `STALE ARTIFACTS:`；**`verify_tree` 把这个短语当失败**
（P-285 的设计）。**失败信号在包装层，不在成员里**——这样开发者本地的「没重新冻结」不会让
每一道门都变红，而真正要严格的一方（`verify_tree --perf`）仍然会红。

## 6. 剩下的真问题（我没有权限单方面改）

**产物完全不存在时，没有任何信号。** 成员打 `FROZEN_ABSENT` 然后 `[  ok  ]`，`perf_all` 不会
打 `STALE ARTIFACTS`（没有产物可比时间戳），于是「这一轮没有检查冻结产物」这件事在结论行上
**看不见**。

这与 `stale` 不同：`stale` 有信号，`absent` 没有。**但要让 absent 有信号，就得让成员不绿、
或者让 `verify_tree` 把某个标记当 partial——两者都会被那条固定的设计判为「教人忽略门」。**

所以这一条我**留成一个需要决定的问题**，而不是自己拍：

> 冻结产物不存在时，`perf_all` 的结论行该不该说「这一项没检查」？
> 如果该说，用什么方式（新的计数行？`skipped` 列表？），才既可见又不至于让本地开发天天红？

## 7. 这一片真正的产出

1. **一个可复用的检测器**（反方向：早退 0 且无标记），7 处逐条判过；
2. **一个真实读数**：`frozen-staleness` 是 `gates=True` 却不可能失败的成员；
3. **一次自我纠正**：我改完、负对照做完、准备提交时被仓库自己的测试拦下——**那条测试是对的**。

**教训**：本会话我一直在修「假绿」，这次差点制造一个「真红」——为了让人看见一个空洞，
去让一个刻意不失败的门失败，代价是开发者学会忽略它。**被测试固定的反面意见，先读再改。**

## 8. 边界

- **无代码变更**：`core/scripts/` 与 `tests/` 全部回退到上一提交状态，只有文档新增。
- **检测器仍可能漏**：早退写成 `sys.exit(0)`、`return rc`（变量）、或包在 `try` 里的，没有覆盖。
- **只扫了 `perf_all` 成员的 `main()`**：`eval_all` 的子评测、`verify_tree` 直接跑的 gate、
  非 `main()` 函数里的早退，**都没扫**。
- **`absent` 的可观察性未改**：我把它留成待决定的问题（§6）。
- **无真机**；产物目录的移走/恢复在 gitignore 的 `core/dist` 上做过，已复验恢复（`Test-Path` True）。