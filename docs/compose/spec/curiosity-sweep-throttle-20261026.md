---
feature: curiosity-sweep-throttle
status: 已实现并复测（P-206：sweep 接到心跳，有节制、永不致命）
updated: 2026-10-26
---

# P-206：sweep 真的会被调用，但有节制

## 1. 缺的是什么

P-204 有生产者、P-205 有记忆，**但没有任何东西会调用它**：队列只在测试与浏览器里被填过。
也就是说，这条线在**真实运行的产品里仍然不会自己动**——这正是 P-205 边界里点名的那件事。

## 2. 这一片做了什么

`CuriositySweepRunner`——只管「什么时候」，三条规定：

1. **有节制**：`MIN_INTERVAL_MINUTES = 30` 内不再扫。输入（搁置的目标、错过的仪式）是按**天**变化的，
   30 分钟已经很宽；
2. **永不致命**：sweep 抛异常就记日志跳过。**心跳是让她活着的东西**，一个问题不值得把它弄坏；
3. **先盖时间戳再干活**：坏掉的 sweep **不会每个 tick 重试一次**。

接线：心跳 tick 里在日记任务之后 `await curiosity_sweep.maybe_sweep(now)`（一次读、有节制的写，
不是另一个跑几十秒的后台任务，所以直接 await）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_sweep.py -q
    5 passed          # 第一次扫 / 窗口内不再扫且不打扰生产者 / 窗口过后再扫 / 失败不抛且不逐 tick 重试 / 心跳里确实调了它

    $ cd core && uv run pytest -c pytest.ini ../tests/test_architecture_layers.py ../tests/test_core_context_contract.py ../tests/test_curiosity_sweep.py ../tests/test_curiosity_producer.py ../tests/test_curiosity_reask.py ../tests/test_curiosity_queue.py -q
    30 passed

## 4. 边界（这一片**没有**证明的）

- **没有在真实运行的应用里看到它跑**：门里断言的是「`app.py` 里有这行调用」+ 运行器自身的单测；
  **一条在真机上被产出的问题，本片仍然没有观测过**；
- **`MIN_INTERVAL_MINUTES = 30` 是判断**：没有任何读数说 30 分钟合适；
- **节流状态只在内存里**：进程重启后第一次 tick 必然再扫一次（多扫一次不会重复问，P-205 的记忆在库里）；
- **心跳默认是关的**（`AutonomyPolicy.enabled`）：关着的时候这条线依然不动；本片没有改变那个默认；
- **每次扫仍然是两次读 + 可能的写**：没有测这个开销对 tick 的影响；
- 移动端与视觉没做。