---
feature: 「过了，但量的是旧产物」现在也进得了机器可读报告；以及打包成员第一次红
status: done；含一个未解释的旅程失败
updated: 2026-10-29
---

# P-354 一个只在 stdout 里存在的事实

## 1. 起点：完整链路第一次被串起来跑

上一轮的边界是「`perf_all` 仍然没有 eval 成员，两条门列表不一致」。**我没有往 `perf_all` 里塞 eval**
（那是把质量轴混进性能轴），而是先问：这些报告**有没有被真正串起来跑过一次**？

```
$ eval_all.py --json-out ../dist/eval-report.json              -> EVAL_ALL_OK
$ perf_all.py --quick --json-out ../dist/perf-suite-quick.json -> PERF_ALL_OK (1 known failure(s),
                                                                  1 stale-artifact member(s))
$ stmt_attribution.py --json-out ../dist/stmt-attribution.json -> STMT_ATTRIBUTION_OK
$ compose_offline_report.py --quality-report … --performance-report … --performance-suite …
OFFLINE_PROFILE_OK quality=17 performance=1 suite=yes regressions=0 gate_failures=0   (exit 0)
```

**链路通。** 而且这次套件里**同时**带着一个 known failure 和一个 stale 成员——正是 P-333 修的那个
消费者能吃的形状。

## 2. 然后去看产物里还剩下什么

`offline-profile.json` 保住了 `known_failures`（含理由）、`expired_known_failures: []`。

**但没有保住 stale。** 翻 `perf-suite-quick.json` 的行字段：

```
['component','description','gates','id','known_failure','known_failure_active',
 'known_failure_expired','known_failure_until','long_running','return_code','script',
 'skip_reason','status']        <- 没有任何 stale 相关字段
```

而 `perf_all` 的 stdout 明明写着 `STALE ARTIFACTS: shell-packaged-journey`，P-342 还把它写进了标记。

**所以：一个读 JSON 的人（composed profile、趋势工具、CI）看到的是干净的 `PASS`，而那个成员量的是
37 小时前的产物。** 这正是 P-308 给 known failure 补的那个洞——**在同一个文件里**。

## 3. 改法

- `PerformanceRunResult` 多一个 `stale: bool`（且**只有 PASS 能是 stale**，构造时就拒绝别的组合）；
- `perf_all` 把 stale 检测**提前到结果构造之前**（原来在 `else` 分支里，结果对象已经建好了）；
- 报告：行级 `"stale"`、套件级 `"stale_artifacts": [ids]`、`summary.stale_artifacts: n`；
- **`schema_version` 2 → 3**：一份报告现在**能说明每个裁决是不是在当前的源码上量的**；读者应当**要求
  这个答案**，而不是从一个可能不存在的字段去推断「没有就是没有」。P-333 把 1 → 2 是同一个理由；
- 消费者 `_validate_performance_suite` 要求 3、要求行级 `stale` 是布尔、拒绝 `FAIL` 带 stale、
  并核对套件级列表与行一致。

## 4. 实测

```
$ perf_all --only frozen-smoke --json-out …
STALE ARTIFACTS: frozen-smoke -- a member passed against an artifact older than the source it packages
PERF_ALL_OK (1 stale-artifact member(s), see above)

--- JSON facts:
schema_version: 3
stale_artifacts: ['frozen-smoke']
summary.stale_artifacts: 1
row: frozen-smoke status: PASS stale: True
```

**标记说的、报告说的、行说的，现在是同一件事。**

新测试三支：报告带 stale（并用真实消费者校验）、缺字段被拒、`FAIL` 不能带 stale。

## 5. 顺手撞到的一件事：打包成员第一次红

为了拿到「陈旧但通过」的读数，我先跑了一次 `--only shell-packaged-journey`（12 条旅程），**它这次失败
了**：

```
ran 1 step(s) in 291.2s
GATING FAILURES: shell-packaged-journey
PERF_ALL_FAILED
```

现场（`output/playwright/busy/failure.txt`）：

```
Error: timeout waiting for the interest to disappear from the card:
  TimeoutError: locator.innerText: Timeout 30000ms exceeded.
  waiting for locator('[data-testid="life-interests"]').first()
```

失败的是 **`busy`** 旅程——P-348 我手工在产物上跑过它是 `BUSY_UI_E2E_OK`。**这和 `inner_space` 的抖动
同族**：长序列里某个 30 秒等待超时。**我没有解释它。** 这一轮没有时间做对照（要多次重跑每条旅程）。

值得记的是：**这个成员确实会抓东西**——它抓到的可能是抖动，也可能是产物上的真实差异。**在弄清之前，
「12 条旅程都跑在产物上、全绿」这句话不能算数**：我上一轮的绿灯是在它通过的那一次。

## 6. 边界

- **`busy` 的失败未解释**：可能是抖动（同 `inner_space`），可能是产物差异。**下一次跑打包成员必须看结果，
  不能默认绿。**
- **`schema_version` 3 让旧报告失效**：`dist/` 里 v2 报告现在被拒。**这是有意的破坏性变更**。
- **`stale` 仍然只覆盖两个 marker**（`FROZEN_SMOKE_STALE` / `PACKAGED_JOURNEY_STALE`）：将来若出现第三种
  「过了但量错东西」的形态，它不会自动进报告。
- **`compose_offline_report` 没有把 `stale_artifacts` 提到 profile 顶层**：它嵌在 `performance.suite` 里，
  **读者要往里翻才能看到**。
- **provider 评测仍然跳过**；**依然没有安装包、签名、干净机、真模型。**