---
feature: curiosity-producer
status: 已实现并复测（P-204：生产者真的会想——从已存在的数据推出问题，不编造）
updated: 2026-10-26
---

# P-204：生产者真的会想

## 1. 缺的是什么

P-203 建了队列、三种状态、三条命令与一个读面，**但生产者是空的**：没有任何东西会往里放一条。
那一轮的边界里写着“这是本片最大的洞，而且是产品性的”。这一片补它。

## 2. 这一片做了什么

`CuriosityProducer.sweep()`——每条问题都是**对一行已经存在的数据**做模板，不猜、不编：

| 来源 | 触发条件 | 问题 |
|---|---|---|
| `derived:goal_paused` | 她自己搁置、且**已搁置 ≥ 2 天**的目标 | 「<标题>」要不要接着做？ |
| `derived:ritual_missed` | 最近一次**错过了**的进行中仪式 | 「<标题>」上次没做，要不要挪个时间？ |

两条规则让它诚实：

1. **不重复**：文本已经在 `open` 队列里的不再加——每隔几分钟跑一次的 sweep 不会堆出同一句话；
2. **没有行就没有问题**：两个来源都没有，sweep 什么都不加。**空队列的意思是「她没什么要问」，不是「生产者没跑」。**

再加一层：**读失败不算问题**（`except` 之后什么都不加）——一次 DB 打嗝不该变成一句她根本没想过的话。

`curiosity.sweep` 是它唯一的门（运行时扫，人不需要按）；归 `NO_UI_MAINTENANCE`。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_producer.py -q
    7 passed          # 久搁置→问题 / 刚搁置不问 / 错过的仪式是「挪时间」不是责备 / 第二次 sweep 不加 / 无数据不加 / 读失败不加 / 命令已派发

    $ cd core && uv run pytest -c pytest.ini ../tests/test_architecture_layers.py ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py ../tests/test_command_surface_inventory.py ../tests/test_curiosity_queue.py -q
    16 passed

## 4. 边界（这一片**没有**证明的）

- **只有两条规则**：她的一天、未完成的约定、被搁置的项目都还没有推导规则；
- **没有「问过就不再问」的长期记忆**：`asked`/`dropped` 的行不会被 sweep 看到，所以同一件事**过一段时间会被再问一次**
  （去重只在 `open` 里生效）；
  *（后续切片已补：`curiosity-reask-20261026.md`——已问过的行按 `REASK_DAYS = 7` 放弃重复，见
  `presence/curiosity_producer.py`）*
- **没有节流**：sweep 什么时候被调用、多久一次，本片没有定；`PAUSE_DAYS = 2` 是判断，不是量出来的；
  *（后续切片已补：`curiosity-sweep-throttle-20261026.md`——`MIN_INTERVAL_MINUTES = 30`，
  见 `presence/curiosity_sweep.py`）*
- **`derived:*` 来源没有 UI 展示**：面板显示问题文本，不显示它从哪来；
  *（后续切片已补：`curiosity-reason-20261027.md`——`curiosity.list` 每条带
  `origin_reason`，`SettingsPanel.vue` 优先显示它，无来源时退回「你提的／她想到的」）*
- **没有在真实运行的应用里看到一条被产出的问题**：旅程与 pytest 都是直接调 store/生产者；
- 移动端与视觉没做。