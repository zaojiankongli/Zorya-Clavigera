---
feature: `force_scratch_outside` 的失败分支从来没有真跑过——两条路径都要有非空洞对照
status: done；两条失败路径各有断言，合成路线的最后一行用真失败驱动
updated: 2026-10-30
---

# P-382 只在桩里跑过的那个分支

## 1. 边界

P-379 §6：**`force_scratch_outside` 的失败分支（profile 目录不可用）仍然只在测试的 stub 里出现过。**

它的 docstring 写着：`None` 意味着「profile 目录不可用——**调用方可以报告它，绝不可以忽略它**」。
而在这之前：上面两条测试在 `result is None` 时**直接 return**（等于不测），
合成路线那两条测试**把三个函数全都桩掉了**。
**那条「决定要不要说话」的 if，一次都没有跟真的失败挨着跑过。**

## 2. 两条失败路径是两段代码

```python
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            resolved = candidate.resolve()
        except OSError:
            continue                      # ① 建不出来
        if resolved == repo_root or repo_root in resolved.parents:
            continue                      # ② 建出来了，但在仓库里
    ...
    return None
```

两条都测了，而且**都带非空洞对照**——只断言「返回 None」是不够的：

```python
        assert force_scratch_outside(ROOT) is None
        assert (inside / "Sora" / "scratch").is_dir(), (
            "the candidate was never built, so this is not measuring the refusal"
        )
```

**② 的对照证明候选目录真的被建出来又被拒绝了**；① 的对照要求 `Sora/` 不许出现在文件旁边。
（② 故意用 `core/dist` 当基地：它在仓库里、被 git 忽略，**清理失败也不会留下受版本控制的东西**。）

## 3. 「最后一行」用真失败驱动

P-379 断言过那句话，但当时三个函数全是桩。这一片只把 pin 让开，**让 `force_scratch_outside` 真失败**：

```python
    assert scratch_mod.pin_scratch_root_or_force(ROOT) is None
    err = capsys.readouterr().err
    assert err.count("SCRATCH_ROOT_IN_WORKTREE") == 1, err
    assert "no temp base outside the repository accepts writes" in err, err
```

**这是坏掉的机器和一次静默泄漏之间剩下的最后一样东西**，所以逐字断言。

## 4. 门

```
$ uv run pytest ../tests/test_scratch_outside.py ../tests/test_temp_root.py ../tests/test_env_mutation_is_restored.py -q
33 passed in 5.09s

$ uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

（第一次跑 ruff 报了 `E501`：测试函数名 104 字符——**改短了**。）

## 5. 边界

- **① 用「一个文件冒充目录」触发 `OSError`，不是用「真的没权限」**：后者在这台机器上取决于进程上下文
  （沙箱子进程里 WinError 5，普通 shell 里能写）。
- **② 用的仍是本机的 mkdir 语义**：候选目录真的被创建过（对照证明了），清理靠 `finally`。
- **`~` 下的 `sora-perf-scratch` / `Sora/scratch`**：这一片没有量它们的生命周期（P-381 记过）。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
