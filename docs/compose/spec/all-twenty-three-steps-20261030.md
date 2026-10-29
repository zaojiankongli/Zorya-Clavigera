---
feature: 全档的 23 步一步一步跑完了——10 道门 + 13 条旅程全绿，仓库里仍然没有泄漏目录
status: done；P-381 没跑的 11 条旅程补齐，全部 EXIT=0
updated: 2026-10-30
---

# P-383 全档的二十三步

## 1. 边界

P-381 §4：**没跑 `verify_tree` 的全档**（23 步、实测 1374-1791 s）……
**其余 11 条旅程与 `--perf` 组没跑**。这一片把那 11 条补齐。

## 2. 读数

```
e2e_inner_space          EXIT=0     88.8s  INNER_SPACE_E2E_OK
e2e_memory               EXIT=0      9.2s  SHELL_E2E_OK
e2e_ui                   EXIT=0     12.0s  SHELL_UI_E2E_OK
e2e_life_project         EXIT=0      6.4s  LIFE_PROJECT_E2E_OK
e2e_appearance           EXIT=0     11.3s  APPEARANCE_UI_E2E_OK
e2e_model_failure        EXIT=0      7.9s  MODEL_FAILURE_UI_E2E_OK
e2e_busy                 EXIT=0      8.1s  SHELL_BUSY_E2E_OK
e2e_float                EXIT=0      4.8s  SHELL_FLOAT_E2E_OK
e2e_goal                 EXIT=0      6.3s  GOAL_UI_E2E_OK
e2e_copresence_shared    EXIT=0      4.4s  COPRESENCE_SHARED_E2E_OK
e2e_qq_pairing           EXIT=0      5.0s  SHELL_E2E_OK
```

**11 条全绿，合计 ≈165 s**（`e2e_inner_space` 独占 88.8 s）。

## 3. 全档的 23 步，现在各自都被跑过了

| 步骤 | 在哪跑的 |
|---|---|
| ruff、doc_claims、shell_lint、shell_build、acceptance_smoke、gateway_qq_channel、sealed_boot、vault_conversion_crash_windows | `verify_tree --structure`（8 道门、42.4 s、EXIT=0，P-381）|
| pytest | 全量 pytest（4033 passed / 0 failed / 746.95 s，P-381）|
| eval_all | 单独跑（`EVAL_ALL_OK`、835 cases，P-381）|
| 13 条旅程 | P-381 的 2 条（`e2e_skills`、`e2e_core_skills`）+ 这一片的 11 条 |

**但要说清楚：`verify_tree` 的全档没有被当成一次调用跑过。**
23 步**各自**都跑过了，**「编排器一次串完 23 步」这件事本身没有读数**。

## 4. 泄漏检查——这 11 条正是最可能漏的那种

```
repo root scratch dirs : 0
core/ scratch dirs     : 0
git status             : clean
```

**88.8 s 的 inner_space 与 10 条浏览器旅程之后，仓库里仍然没有一个 `sora-*` / `pytest-of-*`。**
这条链的 10 片改的正是「临时数据落在哪里」，所以这是它最该被量一次的地方。

## 5. 边界

- **`--perf` 组（`perf_all --quick`）仍然没跑**。
- **全档作为一次调用仍然没跑**（见 §3）：23 步是**一条一条**跑的。
- **这 11 条不是顺序执行的**：`verify_tree` 里它们前后相接，前一条留下的进程/端口若影响后一条，
  这一片看不见。
- **本机读数**：无干净机、无签名、无真实模型/语音。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
