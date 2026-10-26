---
feature: env-mutation-gate
status: 已实现并复测（P-232：改了进程环境的测试，必须能改回去——变成门）
updated: 2026-10-26
---

# P-232：改了进程环境的测试，必须能改回去

## 1. 缺的是什么

P-231 是一次真实的教训：`test_scratch_outside.py` 调用 `force_scratch_outside()` 把 `TMP`/`TEMP`/`TMPDIR`
与 `tempfile.tempdir` 指到仓库外**且没有恢复**——于是 `test_temp_root.py` 在**全量**里红、**单跑**却绿。
那一次是**靠人发现**的，不是靠门。

## 2. 这一片做了什么

`tests/test_env_mutation_is_restored.py`：

- 扫描 `tests/*.py` 里的三种**会活过测试**的改动：裸写 `os.environ[...] = ...`、裸写 `tempfile.tempdir = ...`、
  调用 `force_scratch_outside(...)`；
- 同一个文件里必须有**恢复证据**（`monkeypatch.` / `finally:` / `_ENV_SNAPSHOT` / 带 `yield` 的 autouse fixture）；
- `monkeypatch.setenv` **不算违规**（pytest 自动还原），所以 30 个用它改环境的文件不会被误伤；
- `conftest.py` 是唯一例外，**写清理由**（围栏在导入时跑一次，进程随后就是测试专用的）；
- 另有两条门：**扫描器自检**（能识别裸赋值、不把 `assert os.environ[...] ==` 当赋值）、以及一条
  **回归守卫**——`test_scratch_outside.py` 必须保留那个 fixture。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_env_mutation_is_restored.py -q
    3 passed

**负对照**：把 `test_scratch_outside.py` 的 autouse fixture 删掉 → 门当场红两条
（`these tests change the process environment with no way back: ['test_scratch_outside.py: ...']` +
「上一次那个犯人必须还在恢复」）；恢复后 3 passed。同一时刻 `test_env_mutation_is_restored.py`、
`test_scratch_outside.py`、`test_temp_root.py` 一起跑 **26 passed**。

## 4. 边界（这一片**没有**证明的）

- **只看文本，不看语义**：一个文件里只要出现 `finally:` 就算「有恢复」，哪怕那个 `finally` 恢复的是别的东西；
- **不覆盖写文件/改 cwd/改 sys.path**：这类同样会污染后续测试，本片没扫；
- **`monkeypatch` 之外的第三方恢复库**（如 `pytest-env`）不会被识别成恢复证据；
- **没有一个测试去真的「跑两次不同顺序」**：门只看静态文本，顺序依赖本身仍靠全量跑发现；
- 移动端与视觉没做。