---
feature: inner-share-gate-journey
status: 已实现并复测（P-143，回归修复）
updated: 2026-10-24
---

# P-143：P-132 的六小时闸把一条老旅程按红了

## 1. 事故

跑全部壳门（`perf_all --component shell`，15 个成员）时，**14 绿 1 红**：

```text
[ FAIL ] e2e_inner_space.py   her step preempted by the person speaking -> her private space  (109.8s)
         waiting for getByTestId('initiative-candidates').getByText('我有一句想跟你说') to be visible
```

原因不是新缺陷，而是 **P-132 的闸打在了老旅程上** ✗：那条旅程的剧本是「她刚记下一句 → 心跳把它变成
提议 → 你接受 → 她说出口」 ✓，而 P-132 规定**刚记下的心事不算压着**（6 小时）✓。于是提议永远
不会出现 ✓，旅程等到 90 秒超时 ✓。

这不是「测试过时」一句话能带过的 ✓：它说明**这条旅程当时确实被跑过** ✓（否则不会红）✓，
也说明**闸是对的、旅程的剧本需要重新安排** ✓。

## 2. 修法

**把闸的阈值做成可配置的策略参数** ✓（`SORA_INNER_SHARE_MIN_AGE_HOURS` ✓），**默认仍是 6 小时** ✓：

- `sora.config.inner_share_min_age_hours()` ✓：读环境变量 ✓，解析不了 / 未设 → 退回**声明的常数** ✓，
  负数钳到 0 ✓；
- `run_inner_share_producer(..., min_age_hours=None)` ✓：None 时用 `INNER_SHARE_MIN_AGE_HOURS` ✓，
  于是**所有既有调用者行为不变** ✓；
- `app.py` 的 producer 包装把它传进去 ✓（它本来就是「装配处决定策略」的那一层 ✓）；
- 旅程把 `SORA_INNER_SHARE_MIN_AGE_HOURS` 固定成 `0` ✓——理由与 `SORA_PACING=off` 一样 ✓：
  **一条要等六小时才能跑到的接受路径，永远不会在 CI 里跑** ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run python scripts/perf_all.py --component shell
[  ok  ] shell_lint / shell_build / e2e_memory / e2e_busy / e2e_float / e2e_ui /
         e2e_qq_pairing / e2e_skills / shell_cargo_test / e2e_appearance /
         e2e_life_project / e2e_model_failure / e2e_copresence_shared / verify_shell_visibility
[ FAIL ] e2e_inner_space.py   <- 这一片之前

$ cd core && uv run python scripts/e2e_inner_space.py
PASS she offers what she is holding back, and says it when you accept
INNER_SPACE_E2E_OK 31 step(s)      <- 这一片之后

$ cd core && uv run pytest -c pytest.ini ../tests/test_inner_share_age_gate.py -q
6 passed          # 十分钟不提 / 够岁数提 / 旧优先 / **阈值旋钮** / 配置默认与解析
```

**负对照（构造的，两条）**：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 闸默认 | 不传 `min_age_hours`（即产品默认）→ 刚记下的那条 | `report.proposed == 0` ✓（这就是旅程原先撞到的行为 ✓）|
| 旋钮 | 传 `min_age_hours=0` → 同一条 | `report.proposed == 1` ✓（旅程现在走的就是这条 ✓）|

## 4. 边界（这一片**没有**证明的）

- **6 小时仍是声明值** ✓，不是量出来的 ✓：这一片没有研究「多久才像压着」✗；
- **旋钮只由旅程使用** ✓：它不是给用户调的 ✓，也没有进 IPC / 设置页 ✓；`docstring` 与这里都写明
  默认不变 ✓，但**没有一道门禁止生产配置设成 0** ✗（它需要改环境变量，属于运维动作 ✓）；
- **`e2e_inner_space` 现在测的是接受路径** ✓，**不再覆盖**「六小时之前不提」那条 ✓——那条由
  `tests/test_inner_share_age_gate.py` 覆盖 ✓（同一份 `now`、同一条闸 ✓）；
- **没有真机目视** ✗。

## 5. 来源

- 回归：`docs/compose/spec/inner-share-age-gate-20261023.md`（P-132：**闸** ✓）
- 存根：`core/src/sora/config.py`（`inner_share_min_age_hours` ✓）、
  `core/src/sora/application/life_loop.py`（`min_age_hours` 参数 ✓）、`core/src/sora/app.py`（装配 ✓）、
  `shell/e2e/inner-space.e2e.mjs`（`SORA_INNER_SHARE_MIN_AGE_HOURS: "0"` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-143


## 2b. 一处分层修正（这一片自己撞出来的）

第一版把「未设时退回哪个数」写成了 `from sora.application.life_loop import
INNER_SHARE_MIN_AGE_HOURS` ✓——**配置层（L0）向上 import 应用层（L3）** ✗，
`tests/test_architecture_layers.py` 当场红 ✓。修法 ✓：**常数搬到 `sora.config`（L0）** ✓，
应用层向下 import 它 ✓（`INNER_SHARE_MIN_AGE_HOURS = DEFAULT_INNER_SHARE_MIN_AGE_HOURS` ✓，
名字保持不变 ✓，既有 import 者不受影响 ✓）。「同一层的两个数字必须一致」这件事 ✓，
现在由**一个定义**保证 ✓，而不是靠两处手抄 ✓。

