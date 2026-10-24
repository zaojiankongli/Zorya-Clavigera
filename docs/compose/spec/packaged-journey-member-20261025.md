---
feature: packaged-journey-member
status: 已实现并复测（P-167：产物上的旅程进常规门，两个方向都诚实）
updated: 2026-10-25
---

# P-167：产物上的旅程成为常规门的一员

## 1. 缺的是什么

P-166 给了每个旅程一个开关（`SORA_E2E_CORE_EXE`），但**常规门里没人去设它**：产物只在「有人记得」时
被跑过。一个只靠记忆执行的检查，等于没有检查。

## 2. 这一片做了什么

- 新成员 `shell-packaged-journey`（`core/scripts/e2e_ui_packaged.py`）：拿产物路径跑**同一条**设置旅程；
- **两个方向都诚实**：
  - **没有产物** → `PERF_MEMBER_SKIPPED: no packaged Core at …` + 一句「怎么造它」，退出 0；
  - **产物比源码旧** → `WARNING … this journey measures the OLD build` + `PACKAGED_JOURNEY_STALE`，照样跑；
- `perf_all.py` 学会两件事：**认得跳过标记**（记成 SKIP，不是 PASS）、**认得新的陈旧标记**；
- 跳过摘要改成写**原因**：以前一律印成「skipped by --quick」，把「没有产物」说成了「被 --quick 跳过」。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_packaged_journey_member.py ../tests/test_performance_catalog.py -q
    21 passed         # 成员在目录里且 gates=True / 脚本两个标记 / runner 认得 / 摘要不写 --quick

    $ cd core && uv run python scripts/perf_all.py --only shell-packaged-journey
    [  ok  ] e2e_ui_packaged.py  the settings journey runs against the packaged Core, not the source tree  (9.9s)
    ran 1 step(s) / PERF_ALL_OK

    $ cd core && uv run python scripts/perf_all.py --component shell
    ran 16 step(s) in 196.5s / PERF_ALL_OK      # 新增一员，其余 15 员不变

**没有产物时**（把 exe 挪走再跑）：

    [ SKIP ] e2e_ui_packaged.py   the settings journey runs against the packaged Core…
             PERF_MEMBER_SKIPPED: no packaged Core at core\dist\sora-core\sora-core.exe
    ran 0 step(s)
    skipped: shell-packaged-journey (PERF_MEMBER_SKIPPED: no packaged Core at …)
    every one of the 1 selected step(s) was skipped -- nothing was checked
    PERF_ALL_NOTHING_RAN

**负对照**（把 runner 里的标记识别改掉，再挪走 exe）：

    [  ok  ] e2e_ui_packaged.py … (0.1s)
    PERF_ALL_OK

——**什么都没跑，却报绿**。这说明「认得标记」这一行是**承重**的，不是装饰。还原后重新构建产物、重跑：
`[ ok ]` + `PERF_ALL_OK`，且**不再**报陈旧（产物的 mtime 已晚于源码）。

## 4. 边界（这一片**没有**证明的）

- **只有 ui 一条旅程在门里跑产物**：其余八条仍只有源码树那一次 ✗；
- **跳过是「没检查」**：没有产物时这一员不证明任何事，报告说的是 SKIP + 整轮 NOTHING_RAN 只有当
  **所有**选中步骤都跳过时才失败 ✓——部分跳过仍会 `PERF_ALL_OK`（摘要里写着 skipped ✓）；
- **没有签名、没有干净机安装** ✗；
- **产物陈旧时仍然跑**（这是刻意的：陈旧产物也证明真事 ✓），代价是这一员**可能**在源码改动后仍绿而
  报告只说「量的不是当前源码」✓。