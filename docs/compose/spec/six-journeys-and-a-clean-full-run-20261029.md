---
feature: 六条旅程都在产物上跑；以及一次「没有 STALE」的完整档
status: done
updated: 2026-10-29
---

# P-347 最后一条旅程，和一次干净的完整档

## 1. 上一轮的边界

> **五条不等于全部检查**：`e2e_model_failure`（模型失败旅程）**仍然不在打包成员里**。

它在 `perf_all` 里注册为 `shell-model-failure-e2e`（`gates=True, long_running=True`）——**只在完整档跑**，
而 `verify_tree` 的门上没有它。所以产物上根本没有它的版本。

**它为什么值得放上去**：它覆盖的是「模型失败时壳显示什么」，也就是**恢复面**。它自己的 docstring
记着一个同类事故：

> `ui.e2e.mjs` ended up asserting on a heading the shell had stopped rendering weeks earlier, **green
> the whole time because it was never in a gate**.

## 2. 加进去，再证明它尊重开关

```python
("model_failure", ROOT / "core" / "scripts" / "e2e_model_failure.py"),
```

**负对照（实跑）**：`SORA_E2E_CORE_EXE` 指向不存在的路径 →

```
model-failure e2e failed with exit 1
MODEL_FAILURE_E2E_FAILED        EXIT=1
```

## 3. 实测

```
$ perf_all --only shell-packaged-journey
[  ok  ] e2e_ui_packaged.py  every browser journey runs against the packaged Core, not the
                             source tree  (154.0s)
PERF_ALL_OK
```

| 条数 | 耗时 |
|---|---|
| 2（`ui`+`memory`） | 25.9s |
| 3（+`appearance`） | 37.3s |
| 5（+`inner_space`+`life_project`） | 144.6s |
| **6（+`model_failure`）** | **154.0s** |

## 4. 顺手把 P-346 欠下的测量做了：完整档

P-346 的边界写着「完整档 `perf_all` 因此从 827s 涨到约 950s（**下一次完整跑才能量准，本轮没有重跑**）」。
这一轮跑了：

```
ran 47 step(s) in 982.7s
KNOWN FAILURES (1): privacy-restore-drill: ...
PERF_ALL_OK (1 known failure(s), see above)
```

**两件事值得记：**

1. **估的 950s，实测 982.7s**——差 3.4%，比我预期的准（因为主要增量就是打包成员从 25.9s 到 154.0s，
   +128s；827+128=955，实际 982.7，另有机器抖动）。
2. **这一轮没有 `STALE ARTIFACTS` 行。** 上一轮完整档（P-342，827.3s）带着三个陈旧成员；重建产物之后
   （P-343）第一次完整档**全部量的是当前构建**。这是本会话第一次。

## 5. 边界

- **六条 ≠ 全部**：`shell-*` 组里还有别的成员（cargo test、壳构建、`e2e_qq_pairing`、`e2e_busy`、
  `e2e_copresence_shared` 等），**它们仍然只在源码树上跑**。本片只把「浏览器旅程」这一类搬全，
  **没有逐个判断其余成员是否该上产物**。
- **打包成员现在 154s**：它是 `perf_all` 里第 4 贵的成员（排在 `first_token` 41.5s、`cancel_latency`
  35.7s、`startup_time` 37.0s 之前的最贵者；`session_stability` 65.4s 也比它短）。它**不进
  `verify_tree`**，所以日常门未受影响。
- **完整档 982.7s**：比 `--quick`（约 190s）贵 5 倍。**它仍然不在任何常规门里。**
- **仍然是零 Provider**：`model_failure` 旅程用的是壳里的失败模拟，不是真的模型故障。
- **依然没有安装包、没有签名、没有干净机**。