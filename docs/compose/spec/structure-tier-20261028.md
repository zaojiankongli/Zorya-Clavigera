---
feature: 「便宜的那一半」其实是 pytest 撑慢的——给 verify_tree 加一个 97 秒的结构档
status: done；含负对照与纯函数固定住
updated: 2026-10-28
---

# P-330 我上一轮的担心是错的方向

## 1. 上一轮我写下的担心

P-329 的边界：

> **`verify_tree` 跑一轮要 ~20-25 分钟，我又加了 15 秒**……**这条命令的「便宜」正在被一轮
> 一轮地侵蚀**（P-328 +4 s，本片 +15 s）。**下一轮如果还想加门，应当先问「是不是该切分
> `verify_tree` 更快的一档」**，而不是继续堆。

## 2. 先做广度体检，顺手拿到时间数据

这一轮先跑了一次**整晚没跑过的横向回归**：`perf_all --quick` 全组件。

```
ran 19 step(s) in 187.0s
STALE ARTIFACTS: frozen-staleness -- a member passed against an artifact older than the source it packages
KNOWN FAILURES (1): privacy-restore-drill: ...
PERF_ALL_OK (1 known failure(s), see above)
(partial: 28 step(s) skipped)(quick profile)
```

**19 个成员全绿，唯一红色是那个已记录的 KNOWN FAILURE。**（`STALE ARTIFACTS` 是冻结产物比源码老
23 h——本机没重新冻结，属预期，`perf_all` 只是把它标出来。）

然后对照 `verify_tree` 的历史读数：

| 跑次 | pytest | 整轮 | pytest 占比 |
|---|---|---|---|
| 上一轮 | 1374 s | ~1450 s | **~95%** |
| 更早 | 1791 s | ~1870 s | ~96% |

**我加的那四道门总共 ~19 秒。** 「便宜的那一半」不便宜，**不是因为我在堆门，是因为 pytest 就在
那一半里**。我上一轮的担心指错了地方。

## 3. 修法：一个诚实的结构档

```python
elif structure_only:            # --structure
    selected = [gate for gate in GATES if gate[0] != "pytest"]
```

实测：

```
== ruff                    All checks passed!
== doc_claims              DOC_CLAIMS_OK
== shell_lint              SHELL_LINT_OK
== shell_build             SHELL_BUILD_OK
== acceptance_smoke        ACCEPT_SMOKE_OK
== gateway_qq_channel      QQ_CHANNEL_E2E_OK
== sealed_boot             SEALED_BOOT_VERIFY_OK
== vault_conversion_crash_windows  CONVERSION_CRASH_WINDOWS_OK

VERIFY_TREE_STRUCTURE_OK 8 gate(s)
NOT a full green: pytest and the browser journeys were NOT run.
This run checked lint, docs, the shell build, and the boot/gateway/vault paths.

elapsed=97s   EXIT=0
```

**97 秒 vs ~25 分钟：15 倍。** 而它覆盖的正是我这两周动过的东西——lint、文档账本、壳构建、
真实启动、入站渠道、封印启动、转换崩溃窗。

## 4. 关键：它绝对不能打印 `VERIFY_TREE_OK`

一个跳过了 95% 墙钟时间却印 OK 的档，**就是这个仓库整年在防的那种假绿**。

所以标记不同，而且明写一句「不是全绿」。为了让它**不靠某个人记得那个分支**，把判词抽成纯函数：

```python
def verdict_marker(*, count: int, structure_only: bool) -> str:
    if structure_only:
        return f"VERIFY_TREE_STRUCTURE_OK {count} gate(s)"
    return f"VERIFY_TREE_OK {count} gate(s)"
```

这跟本文件既有的设计一致（「判词是 (返回码, stdout) 的纯函数」），于是测试可以**算出**它：

```python
assert full == "VERIFY_TREE_OK 8 gate(s)"
assert partial_tier == "VERIFY_TREE_STRUCTURE_OK 8 gate(s)"
assert "VERIFY_TREE_OK" not in partial_tier
```

**负对照（实跑）**：把结构档的返回值改回 `VERIFY_TREE_OK` →

```
AssertionError: assert 'VERIFY_TREE_OK 8 gate(s)' == 'VERIFY_TREE_..._OK 8 gate(s)'
FAILED ::test_the_structure_tier_can_never_claim_a_full_green
```

恢复后 20 passed，ruff `All checks passed!`。

## 5. 边界

- **结构档不跑 pytest，也不跑浏览器旅程**：单元层与真实浏览器行为完全不在它的射程内。
  **它不能替代整棵树，只能告诉你「结构、启动、渠道、隐私路径还站得住」。**
- **`--fast` 仍然包含 pytest**（它是「GATES 不含旅程」），所以 `--fast` 依旧要 20+ 分钟。
  我没有改它——改它的语义会让已有的调用者误解。
- **`pytest` 的 1374–1791 s 本身没有被改善**：本片只是给了绕过它的办法，没有让它变快。
- **广度体检只跑了 `--quick`**：28 个成员被 profile 跳过（含全部 17 个壳旅程与 400 回合稳定性），
  **那部分这一轮没有测**。
- **无真机**。