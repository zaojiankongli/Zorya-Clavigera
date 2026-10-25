---
feature: primary-hooks-named
status: 已实现并复测（P-183：清点 82 个从未被旅程引用的钩子，把「主要钩子必须被点名」做成门）
updated: 2026-10-25
---

# P-183：主要钩子必须被旅程点名

## 1. 清点（先有读数）

把壳里 **234 个 `data-testid`** 与**全部 e2e 文本**对了一遍：

    shell testids: 234   covered by e2e: 152   never used: 82

82 个里有一大类不是「功能没测」，而是「**测了，但断言写的是用户文案而不是钩子**」——例如世界卡的
两半与空态：旅程读的是整段文字，于是**换一句文案就会红，而换一个 testid 却不会**。AGENTS 明确要求
e2e 用**稳定钩子**。

## 2. 这一片做了什么

1. **把世界卡那一步改成按钩子断言**：`world-interests` / `world-claims` 与它们的空态各自 `waitFor`，
   文案只留一条「两半都在」的粗检查；
2. **把目标进度改成按钩子断言**：`goal-progress` 的等待改成从该元素里读「第 0/3 步」，而不是扫整个
   `document.body.innerText`；
3. **新增门** `tests/test_primary_hooks_named.py`：一份**只增不减**的主要钩子清单（世界卡 4 个、目标 7 个、
   生活卡 4 个、事实列表 3 个、项目 1 个、保险库 1 个），每个都必须在某个旅程里出现；另有一条反向检查
   （壳里必须仍然存在这些钩子），以及一条专门盯世界卡的「空态按钩子断言」的用例。

## 3. 门自己抓到的两件事

- **`goal-progress` 从来没被旅程点名**——它一直在用**文案**断言（P-176 的「第 0/3 步」）。已改成按钩子；
- **`step-cancel-confirm` 无法被旅程点击**：唯一走到那一行的旅程要在这条步骤上**重试**（被取消的步骤不会
  复活），所以那条确认只能是**声明出来的缺口**。它被写进门的注释里，而不是假装已覆盖。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_primary_hooks_named.py -q
    3 passed          # 主要钩子都被点名 / 壳里仍在 / 世界卡按钩子断言

    $ cd core && uv run python scripts/e2e_goal.py
    goal e2e passed 18 step(s) / GOAL_UI_E2E_OK

    $ cd core && uv run python scripts/e2e_ui.py
    shell ui e2e passed 25 step(s) / SHELL_UI_E2E_OK

**负对照**：把壳里的 `world-interests-empty` 改名 → 「壳里仍在」那条当场红；还原后 3 passed。

## 4b. 全量 pytest 抓到的一处「旧门与新做法冲突」

改成按钩子断言之后，P-149 留下的 `test_world_surface.py` **红了**：它断言的是**旅程里出现了那句空态文案**
（「她还没记下关心什么」）。也就是说，**那道旧门把「文案」当成了契约**——于是：

- 换一句文案 → 门红（看起来像覆盖回归，其实只是措辞变了）；
- 改一个 testid → 门**不**红（真正的契约变了却没人知道）。

修法：那道门也改成断言**钩子**（`world-interests-empty` / `world-claims-empty`）。两道门现在说的是同一件事，
而说的是**正确的**那件事。

## 5. 边界（这一片**没有**证明的）

- **82 个里只处理了 5 个**：世界卡 4 个 + 目标 1 个；剩下 77 个没有逐个判定；
- **主要钩子清单是人工判断**：哪些算「主要」没有机械定义，清单覆盖 20 个，壳里有 234 个；
- **`step-cancel-confirm` 是声明出来的缺口**，不是已覆盖；
- **没有加「新增钩子即红」的全量规则**：那需要先给 77 个未引用钩子分类，是下一片的事；
- 移动端与视觉没做；没有真机目视。