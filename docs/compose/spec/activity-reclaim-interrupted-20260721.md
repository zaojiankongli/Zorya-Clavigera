---
feature: activity-reclaim-interrupted
status: 已实现并复测（P-80）
updated: 2026-07-21
---

# P-80：崩溃时还在跑的那一步，不该永远卡着

## 1. 缺的是什么

temporal-rituals §5（离线与恢复）第 4 步：「**对真实任务标记 paused，不补造进度**」；
§15 验收：「**关机三天后不会声称完成真实阅读**」。

这一片之前**没有这条路**：

- 一个进程**死在一步中间** → 它的 attempt 永远停在 `running`；
- **重试只接受 `failed` 或 `interrupted`** → 那一步**再也重试不了**（`stale_attempt`：
  「cannot retry from phase running」）；
- **每个 step 最多一个活着的 attempt**（`ux_activity_attempts_live`）→ 那一步**连新的 attempt
  都开不出来**；
- 于是它**永远挂在她「她现在在忙这些」那张卡上**，而**没有任何东西产出过**。

服务自己的注释写着「**A fresh id per Core start: an attempt stamped by a previous process can never
be resumed by this one**」——**不被恢复**是对的 ✓，但**没有人把它收掉** ✗。

## 2. 这一片做了什么

**开机时把上一个进程留下的活 attempt 收成 `interrupted`**——**不是** `succeeded`（被砍断的一步
没有产出 ✓，说它做完了就是**补造进度** ✓）。**自己这个进程**正在跑的 attempt **不动** ✓。
它**占住的预算也放掉** ✓（一笔没人能清的占用会一直压着预算 ✓）。

## 3. 门禁

- `tests/test_activity_reclaim_interrupted.py`：**3 项** ✓（**上一个进程**留下的 `running` → 变
  `interrupted` ✓；**不是 succeeded** ✓；**自己这个进程**的 attempt **不动** ✓）。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 `uv.lock` 一致 ✓）。
- 全量 pytest：**3378 passed, 9 skipped, 2 warnings in 1174.52s (0:19:34)** ✅（exit 0 ✅，在 core/ 下跑 uv run pytest -q，不带路径参数 ✅；总数 3384 → 3387 → 3387 ✅，**没有一项倒退** ✅；这是这一系列里第一次动 **activity 执行那一层** ✅（并发/超时那一块，回归容易藏 ✅），整套现有的 activity 套件**全部原样通过** ✅）。

## 4. 边界（这一片**没有**证明的）

- **只收 attempt** ✓：**step 那一行**没有状态列 ✓（它的状态就住在 attempt 的 phase 里 ✓），
  所以收 attempt **就是**把那一步从「在跑」放回「可以再跑」 ✓。
- **没有做「重算作息」** ✓：§5 第 3 步（「重算虚拟作息、energy 和日历」 ✓）**仍然没有** ✗。
- **没有做时区检测** ✓：§5 第 2 步**仍然没有** ✗。
- **「不补造进度」这一半**只做到了**这一步** ✓：别的路（evidence ✓、artifact ✓）**没有**逐条
  查过 ✓。
- **这一片没有动界面** ✓：那张「她现在在忙这些」的卡**会自己看到变化** ✓（它读的就是 attempt 的
  phase ✓），**没有**专门的断言 ✓。

## 5. 来源

- 规格：docs/spec/temporal-rituals-v1.md §5（离线与恢复）、§15（验收）
- 存根：core/src/sora/application/activity_execution.py（`ActivityStepService` ✓）、
  core/src/sora/store/db.py（`activity_attempts` ✓、`ux_activity_attempts_live` ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-80
