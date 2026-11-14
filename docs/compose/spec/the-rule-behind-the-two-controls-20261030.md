---
feature: 「hostile 环境根」的规则不该是「谁 setenv 了 TEMP 就补 TMPDIR」——它只对**交给子进程**的 env 成立
status: done；规则落到「给子进程的 env 必须覆盖 TMPDIR」，人口从文件里扫出来，并用变异测试证明它会红
updated: 2026-10-30
---

# P-386 那条规则应该怎么写才对

## 1. 边界

P-385 §5：**同类风险没有穷尽**——只固定了两条负对照，**没有扫「所有把 ambient root 做成 hostile 的测试」**。

## 2. 先量人口（四处，不是两类）

扫 `tests/` 整棵树（AST）：写 TEMP/TMP 的函数三处 + 一个 env 字典。

| 位置 | 覆盖了什么 | 它需要 TMPDIR 吗 |
|---|---|---|
| `test_run_bounded_passes_an_explicit_dir_…` | TEMP/TMP/TMPDIR | 需要（P-385 补的）|
| `test_the_guard_is_the_only_reason…`（`hostile`）| TEMP/TMP/TMPDIR | 需要（P-385 补的）|
| `test_the_pin_never_redirects_into_the_worktree` | TEMP/TMP/USERPROFILE | **不需要** |
| `test_pin_scratch_root_survives_a_missing_home_directory` | TEMP/TMP/TMPDIR/… | 已完整 |

**第三行才是这条规则的关键。** 它在进程内 `monkeypatch.setattr(tempfile, "tempdir", str(inside))`，
而 `pin_scratch_root` 读的就是 `tempfile.gettempdir()`——**它没有子进程，`tempfile.tempdir` 就是完整的杠杆**，
它在线档里一直是绿的。

**所以「谁 setenv 了 TEMP 就得补 TMPDIR」是错的**：那个写法会冤枉这一条。
如果按那个写法做栅栏，我会把一条正确的测试判红，然后为了让它绿去加一个它不需要的变量。

## 3. 真正的规则：跨不过进程边界的那半边

子进程是一个新进程，**它拿不到父进程 monkeypatch 过的 `tempfile.tempdir`**：

- 它的 ambient root 只由 `TMPDIR` / `TEMP` / `TMP` 决定（CPython 先看 TMPDIR）；
- `run_bounded` 三个都设——**这正是 P-385 那两条负对照在门里失明的原因**。

规则：**一个测试如果把 hostile env 交给子进程，就必须把三个变量都覆盖。**

## 4. 栅栏：人口来自文件，而 `**spread` 必须被解析

```python
def _env_keys(value, local_dicts) -> set[str] | None: ...      # {**os.environ, **hostile, "X": "1"}
def _hostile_child_envs() -> tuple[list[str], list[str]]: ...  # 扫 tests/**/*.py 的 env= 调用
```

**字面量里看不到 hostile 的名字**——它们在 `**hostile` 这个 spread 后面，
所以 `_env_keys` 必须把 spread 还原（`**os.environ` 一律跳过：孩子本来就继承它）。

## 5. 变异测试：先让它红，再让它绿

把 `hostile` 里的 `TMPDIR` 删掉：

```
E   AssertionError: these tests give a child a hostile temp root without TMPDIR:
E   ['test_temp_root.py::test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out']
FAILED ../tests/test_temp_root.py::test_a_child_gets_the_hostile_root_only_if_tmpdir_is_in_it
1 failed
```

放回去 → `1 passed`。`git diff --stat` 证明恢复是逐字一致的（diff 里只有新增的栅栏代码）。

**第一次红的时候 offender 列了两遍**（那条测试有两次 `env=` 调用）——**去重了**：名单是给人读的。

## 6. 门

```
$ uv run pytest ../tests/test_temp_root.py -q            → 24 passed
$ uv run ruff check src ../tests scripts ../scripts      → All checks passed!
```

ruff 抓了两处（`B905 zip() without strict=`、`E501` 长行），都改了。

**另一次「像门里的条件」的模拟，我第一版做错了**，记在这里：

- 只设 `TMPDIR` 一项 → `test_sqlite_can_create_files_in_its_temp_directory` **红了**。
  那不是缺陷：那条测试按 `SQLITE_TMPDIR → TMP → TEMP → TMPDIR` 的顺序取根，
  而真实进程里三个变量是一致的；**我的模拟不成立**。
- 三个一起设成同一个可写的仓库外目录 → **24 passed**（这才是门里的样子）。
- 再把三者设成**我在 profile 里新建的一个空目录** → 崩了：`mkdir …\sora-test-scratch` 报 `WinError 5`。
  这是这台机器早就记过的怪癖（有些目录允许建目录、不允许建文件，CPython 于是回落到 `os.curdir`），
  **不是这一片的东西**。

## 7. 边界

- **规则只覆盖「交给子进程的 env」**：进程内 monkeypatch `tempfile.tempdir` 的测试不在人口里（见 §2 第三行）。
- **`env=` 必须能被静态解析**：`env=some_call()` 会返回 `None` 被跳过——**能不能被看见取决于写法**。
- **没覆盖 `os.environ` 直接写入对孩子的影响**：这一片的判据只看 `env=`。
- **全档没有再跑一遍**：这一片只改测试；P-385 已经给过一次全档绿读数，且 §6 用「三个变量一致」模拟过门里的条件。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
