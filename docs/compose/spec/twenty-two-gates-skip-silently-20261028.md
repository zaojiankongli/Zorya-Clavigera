---
feature: 22 个门自己印「跳过」，而 perf_all 只认一种写法——壳没编译却报 ok
status: 已修（系统性假绿，两道消费者都改）；含真实负对照
updated: 2026-10-28
---

# P-321 壳没编译，`perf_all` 说 `[ ok ]`

## 1. 起点：上一轮那条「弱约定」的邻居

P-320 修了我自己那道门（用了 `PERF_MEMBER_SKIPPED`）。它的边界里写着：

> **没有审计其它成员是否也在造自己的 skip 标记**。**这是一份没做的清单。**

这一轮就做这份清单。`grep SKIPPED core/scripts` → **57 处**。

## 2. 决定性的负对照（不改任何文件）

把 `D:\nodejs` 从 PATH 里拿掉（于是 `pnpm` 找不到），跑 `perf_all --only shell-build`：

```
pnpm visible? False
[  ok  ] shell_build.py           the shell still compiles  (0.2s)

ran 1 step(s) in 0.2s
PERF_ALL_OK
EXIT=0
```

**`shell_build.py` 打印的是 `SHELL_BUILD_SKIPPED`、返回 0。壳一行都没编译，整套门说 OK。**

## 3. 规模

| 事实 | 读数 |
|---|---|
| `core/scripts` 里出现 `*SKIPPED` 的行 | **57** |
| 其中是 `perf_all` **成员**的脚本 | **22 / 47** |
| `perf_all` 认得的标记写法 | **1**（`PERF_MEMBER_SKIPPED`）|
| `eval_*` 是否成员 | **不是**（所以不会把「部分运行的评测」误判成跳过）|

## 4. 而且 `verify_tree` 一样瞎

`verify_tree.classify()` 的 docstring 就写着「**A gate that SKIPPED work did not pass**」，
但它只看 `perf_all` 的汇总行（`partial:` / `step(s) skipped`）。**直接跑的 gate 自己印 skip 标记时，
它看不见。**

合成输入（真实调用 `classify`，非猜测）：

```
shell_build exit0 + SHELL_BUILD_SKIPPED      -> ('pass', 'g')
e2e exit0 + INNER_SPACE_E2E_SKIPPED          -> ('pass', 'g')
sealed boot exit0 + SKIPPED: sqlcipher3      -> ('pass', 'g')
```

## 5. 修法：一个标记形状，两个消费者共用

```python
#: 一行开头的全大写 token，以 _SKIPPED 结尾
SKIP_MARKER = re.compile(r"^[A-Z][A-Z0-9_]*_SKIPPED\b")
```

- `perf_all.py`：`skip_line` 由 `startswith("PERF_MEMBER_SKIPPED")` 改为 `SKIP_MARKER.match(...)`；
  仍要求 `returncode == 0`（打印了 skip 却崩掉的，还是 FAIL）。
- `verify_tree.py::classify`：在「quick profile 跳过」判完之后，再加一条——整段 stdout 里出现
  该标记即 `partial`。**扫全文而不是末尾**：标记印在做出跳过决定的地方。

## 6. 验证

### 6.1 真实负对照（改前后对比，同一条件）

| | 修复前 | 修复后 |
|---|---|---|
| pnpm 缺失 | `[  ok  ]` + `PERF_ALL_OK`，exit **0** | `[ SKIP ]` + `PERF_ALL_NOTHING_RAN`，exit **1** |

```
[ SKIP ] shell_build.py           the shell still compiles
         SHELL_BUILD_SKIPPED
ran 0 step(s) in 0.4s
every one of the 1 selected step(s) was skipped -- nothing was checked
PERF_ALL_NOTHING_RAN
EXIT=1
```

### 6.2 三支 `verify_tree` 测试

- 四种真实跳过行 → `partial`；
- 返回码非 0 时不因标记而变成 partial（**仍是 fail**）；
- **负对照**：`SHELL_BUILD_OK` / `SHELL_LINT_OK` / `PERF_ALL_OK` / `3 skipped` /
  `3978 passed, 9 skipped` **都不匹配**——否则正则过宽会让每道门都变 partial，那是另一种谎。

### 6.3 一支 `perf_all` 测试

直接从真实脚本抄下 10 条打印过的跳过行（含 `SHELL_VISIBILITY_SKIPPED: …`），断言都被认得；
再断言 `_OK` 系列不被认。**负对照实跑**：把标记改回 `^PERF_MEMBER_SKIPPED\b` →

```
FAILED ::test_the_skip_marker_covers_every_member_that_prints_one
```

恢复后 `40 passed`，ruff `All checks passed!`。

## 7. 边界

- **没有逐条确认那 22 个标记都代表「整个成员没干活」**：我读了其中几种（build/lint/cargo/e2e/
  visibility/sealed-boot）都是整跳，但**剩下十几种是按形状推断的**。若有某个脚本在「部分完成」时
  也印这个标记，现在会被记成 SKIP（**少报工作量**，方向保守但不精确）。
- **没有改那 22 个脚本**：让它们统一印 `PERF_MEMBER_SKIPPED` 更彻底，但那是 22 个文件的风险面，
  而消费者侧一次改动能覆盖全部——本片选了后者。
- **`eval_*` 未受影响**：它们不是成员；但 `eval_all.py` 是否有同型问题，**没有查**。
- **没有真机**。