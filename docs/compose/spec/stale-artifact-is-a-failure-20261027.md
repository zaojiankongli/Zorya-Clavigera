---
feature: stale-artifact-is-a-failure
status: 已实现并复测（P-285：冻结产物比源码旧，现在会红）
updated: 2026-10-27
---

# P-285：冻结产物比源码旧，现在会红

## 1. 那 26 个跳过是什么

翻 `perf_all --quick` 的 JSON：`statuses: {PASS: 13, SKIP: 26}`，而 26 个的 `skip_reason` 全是 **`quick profile`**——
也就是说它们是**按设计**跳过的长场景，不是「没做的事」。P-284 那条 PARTIAL 规则在这里**误报**了。

## 2. 真正的坏消息

同一次输出里有：

    STALE ARTIFACTS: frozen-staleness -- a member passed against an artifact older than the source it packages
    PERF_ALL_OK

**冻结产物比它打包的源码旧，而工具仍然报 OK。** 这才是该红的那一个。

## 3. 改法（重写了 verify_tree.py）

- 输出里出现 `STALE ARTIFACTS` → **失败**（`perf_all_quick:stale-artifact`）；
- `(quick profile)` 的跳过**不算**「跳过了工作」；其它跳过仍然是 PARTIAL；
- 整个文件重写：之前多轮字符串手术把它改坏了（重复 `return 1`、悬空 `or`）。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/verify_tree.py --fast --perf
    ... 五道静态门全绿（pytest 3951 passed 等）...
    == perf_all_quick
       (partial: 26 step(s) skipped)
    VERIFY_TREE_FAIL perf_all_quick:stale-artifact
    exit=1

另外 `--light`（只跑 ruff）→ `VERIFY_TREE_OK 1 gate(s)`，证明重写后的脚本本身能跑。

## 5. 边界

**冻结产物没有重建**：本片只是让「它旧了」这件事变成红色，**没有修它**；
**没有真机、没有签名、没有真模型、没有视觉审查**。
