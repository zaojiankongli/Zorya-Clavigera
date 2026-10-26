---
feature: curiosity-origin-required
status: 已实现并复测（P-241：`origin_kind` 没有默认值，忘不掉）
updated: 2026-10-27
---

# P-241：`origin_kind` 没有默认值，忘不掉

## 1. 缺的是什么

P-240 给了列与 CHECK，但参数**有默认值 `her`**——任何忘了传的新调用方都会得到「她想到的」。
而「她想到的」正是**默认值绝不能去的那个方向**：把人的问题记成她的，比反过来更糟。

## 2. 这一片做了什么

- `CuriosityStore.add(*, text_, origin_kind, source="")`：**关键字参数、无默认值**——忘传就是 `TypeError`，
  在**构造期**而不是在使用中暴露；
- 两个生产调用点各自**显式**说出答案：`curiosity_add` → `person`、producer sweep → `her`；
- **门** `test_the_origin_cannot_be_forgotten`：用 `inspect.signature` 断言该参数**没有默认值**——
  有人以后加回默认值，门会红。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_origin_kind.py -q
    8 passed

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_producer.py ../tests/test_curiosity_sweep.py ../tests/test_curiosity_sweep_surface.py ../tests/test_curiosity_origin_kind.py ../tests/test_curiosity_origin.py -q
    25 passed

**负对照**：把默认值 `her` 加回签名 → 门当场红（`a default here means a caller can silently answer the wrong question`）；
还原后 8 passed。

## 4. 边界（这一片**没有**证明的）

- **只守住了这个函数**：其它写库路径（迁移、测试里直接 INSERT）不经过它；
- **测试里被批量改了 9 处调用**：都是机械补 `origin_kind="her"`，没有逐条核对语义（它们原本就是「她想到的」）；
- **`source` 仍是自由文本**（P-240 的边界没变）；
- **没有浏览器证据**：纯数据层。