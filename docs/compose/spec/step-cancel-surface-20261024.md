---
feature: step-cancel-surface
status: 已实现并复测（P-147，共同项目那一条线）
updated: 2026-10-24
---

# P-147：被打断的一步，也要有一句「不用做了」

## 1. 缺的是什么

重试入口（P-61）回答「再试一次」✓，但没有另一个选项 ✗：`project.step.cancel` 一直在协议里 ✓、
Core 里带规则 ✓（「**被取消的一步永不复活**」✓，取消**不是删除** ✓——已经提交的产物留着 ✓），
**壳里没有调用者** ✗。于是那条被中断/失败的记录只会在眼前挂着 ✓，人既不能让它重做 ✓，
也不能说「这件事先放下」✗。

## 2. 这一片做了什么

**一个两步入口** ✓（取消不复活 ✓，所以不是开关 ✗）：

- `step-cancel`「不用做了」→ 变成 `step-cancel-confirm`「确认不用做了？」→ 才发命令 ✓；
- 命令名 `project.step.cancel` ✓（`test_shell_command_names` 再校验一层 ✓）；
- 成功后的句子**说明产物还在** ✓（「这一步先不做了。已经做完的产物会留着。」✓）——
  取消不是删除 ✓，这是 Core docstring 里的话 ✓，也该是界面上的一句话 ✓；
- 失败（例如这一步其实已经成功了 ✓）照原样显示 Core 的句子 ✓，不重试、不静默 ✗。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_step_cancel_surface.py ../tests/test_shell_command_names.py -q
6 passed          # 两个 testid + 声明的命令 / 两步结构 + 「产物还在」 / 旅程同时看到两个入口

$ cd core && uv run python scripts/e2e_inner_space.py
PASS  the step she was interrupted in can run again   # 该行同时断言了 step-cancel 存在
INNER_SPACE_E2E_OK 31 step(s)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把命令名改成 `project.step.cancel_now` ✓ → 两条红 ✓（面板那条 + `test_shell_command_names` ✓）；
改回后 6 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有点过确认按钮** ✗：旅程里那一步随后被**重试**消费掉 ✓（取消不复活 ✓，点了就断了后续覆盖 ✓）；
  按钮结构的 e2e 断言 ✓ + Core 侧 `cancel` 的规则测试 ✓ 是这一片的证据 ✓；
- **只有「中断 / 失败」的行有入口** ✓（`canRetry` 同一个判断 ✓）：已经成功的行不该有「不用做了」✓，
  被取消的行也不该有 ✓——但这一片**没有**为「已取消的行不再出现按钮」写测试 ✗；
- **没有真机目视** ✗。

## 5. 来源

- 命令与规则：`core/src/sora/application/activity_execution.py`（`cancel` ✓：幂等 ✓、成功不回滚 ✓、
  「被取消的一步永不复活」✓）
- 存根：`shell/src/components/ProjectPanel.vue`（两步取消 ✓）、`shell/e2e/inner-space.e2e.mjs`（结构断言 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-147
