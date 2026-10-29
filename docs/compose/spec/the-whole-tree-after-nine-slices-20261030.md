---
feature: 九片之后的整棵树——4033 passed / 0 failed，仓库里没有一个 sora-*/pytest-of-* 泄漏目录
status: done；全量 pytest + verify_tree --structure + eval_all + 2 条旅程，全部实跑读数
updated: 2026-10-30
---

# P-381 九片之后的整棵树

## 1. 为什么要这一片

P-372…P-380 改了**库**（`sora/scratch.py`、`sora/subproc.py`）、**48 个脚本**、**4 个测试文件**，
而**每一片都只跑了自己那几个测试文件**。改到库的那一类改动，影响面不在被改的文件里。

## 2. 实跑读数

```
$ uv run pytest -q            # core/
4033 passed, 9 skipped, 2 warnings in 746.95s (0:12:26)
PYTEST_EXIT=0
```

```
$ uv run python scripts/verify_tree.py --structure
tree time: 42.4s for 8 step(s); slowest: vault_conversion_crash_windows 14.0s, shell_lint 11.4s,
shell_build 8.8s, sealed_boot 3.4s, gateway_qq_channel 2.5s
VERIFY_TREE_STRUCTURE_OK 8 gate(s)
NOT a full green: 2 gate(s) (pytest, eval_all) and the 13 journeys were NOT run; lint, docs, the
shell build and the boot/gateway/vault paths were checked.
```

**第三行是 P-374 的产物**：`--structure` 第一次在真实运行里说出它**没跑什么**。
它走的是 P-377 换上的 `run_bounded`——**8 道门全部带期限跑完** ✓。

```
$ uv run python scripts/eval_all.py
SUMMARY {"total": 17, "passed": 13, "failed": 0, "skipped": 4, "cases_passed": 835, "cases_failed": 0}
EVAL_ALL_OK
$ uv run python scripts/e2e_skills.py        → SKILLS_PANEL_E2E_OK
$ uv run python scripts/e2e_core_skills.py   → CORE_SKILLS_E2E_OK
```

后两条是 P-380 改写过的旅程；`eval_all.py` 是同一个提交里改写过的**编排器**。

## 3. 这条链真正要量的是「有没有漏进仓库」

```
repo root scratch dirs : (none)
core/ scratch dirs     : (none)
~/sora-perf-scratch    : True / 9 个条目
git status             : clean
```

**4033 个测试 + 8 道门 + 17 项评测 + 2 条旅程之后，仓库里没有一个 `sora-*` 或 `pytest-of-*`。**
这台机器的 `tempfile.gettempdir()` 本来就指向 `core/`（P-378 量的）——
**这是栅栏在起作用的读数**，不是「这台机器本来就没问题」。

## 4. 边界

- **没跑 `verify_tree` 的全档**（23 步、实测 1374-1791 s）：跑了全量 pytest、`--structure` 的 8 道门、
  `eval_all`、2 条旅程，**其余 11 条旅程与 `--perf` 组没跑**。
- **这是本机读数**：无干净机、无签名、无真实模型/语音（`eval_all` 的 4 个 provider 用例按设计跳过）。
- **`~/sora-perf-scratch` 里那 9 个条目没有被清理**：pin 把根搬出去，清理是调用方的事；
  这一片没有量它们的生命周期。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
