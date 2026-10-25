---
feature: curiosity-queue
status: 已实现并复测（P-203：她想知道的事——表 + 迁移 0060 + 三条命令 + 读面 + 真浏览器证明）
updated: 2026-10-26
---

# P-203：她想知道的事

## 1. 缺的是什么

产品规格 §2 从第一天就写着「她想知道的事」这张队列，**而从来没有地方存过一条**。这一片把它落成真实的：
一张表、三种状态、三条命令、一个读面。

## 2. 这一片做了什么

- **表** `companion_curiosity`（id / text / source / status / created_at / decided_at）。DDL **只写一次**：
  迁移 `0060_curiosity` 与 `CuriosityStore.ensure_schema` 共用 `ensure_curiosity_tables`（P-019 的单源规矩）；
- **三种状态**：`open` / `asked` / `dropped`——只有 `open` 会被列出来；**已经决定过的行不能再次决定**，
  第二次返回 None（`not_found`），因为「假装状态变了」比「说没有」更坏；
- **IPC**：`curiosity.list`（**总数来自 store，不数切片**）、`curiosity.add`（空问题被拒）、`curiosity.decide`；
- **壳**：记忆视图里「她想知道的事」一块，每条两个动作（**问过了** / **先不问**），空态是一句话；
- **生产者**：她自己的步进路径。这一片**不编造**任何问题——旅程是**从页面的 IPC 口**塞进去的。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_queue.py -q
    6 passed          # 队列/空问题被拒/决定后离开列表且不能再次决定/总数不是切片/命令已声明/不存在的行报错

    $ cd core && uv run pytest -c pytest.ini ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py ../tests/test_architecture_layers.py ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py -q
    13 passed

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS a question she holds can be read and marked as asked
    INNER_SPACE_E2E_OK 42 step(s)      (41 -> 42)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 这一片被门拦下的四处（都是新表必然牵动的）

1. **`ctx.curiosity` 没在 `CoreContext` 里声明** → `test_core_context_contract` 当场红（它扫 `self.X =` 赋值）；
2. **新表不在 ADR 的表组里** → `test_adr_tables` 红；补进「她一天」那一组；
3. **三条新命令没有归宿** → 命令账本红：`list`/`decide` 由面板引用，**`add` 进 `NO_UI_MODEL_FACING`**
   （生产者是她的步进路径，人没有理由直接点）；
4. **三个新钩子没有归宿** → 钩子账本红：`curiosity-empty`/`-more` 进 `EMPTY_STATE`、`curiosity-error` 进 `FAULT_ONLY`。

再加两处数字：**迁移计划 58→59**（交接文档的声明）、**命令账本 173→176 / 壳引用 132→134 / 无界面 41→42**、
**钩子 258→263 / 被引用 177→179**。

## 5. 边界（这一片**没有**证明的）

- **没有生产者在跑**：真正「她会想问什么」的那条路径仍未实现；今天只有 IPC 门与人的决定。
  **这是本片最大的洞，而且是产品性的，不是测试性的**；
- **`asked` / `dropped` 之后没有历史读面**：只有 `open` 能被看到，决定过的行既不显示也不参与任何统计；
- **没有去重**：同一句话可以被排进去两次；
- **`curiosity.add` 没有 UI**：它被归到「模型面」，所以人点不到——这是设计，不是遗漏；
- **旅程只证明「读 + 标为问过」**：`dropped` 分支只有 pytest 证据；
- 移动端与视觉没做；没有真机目视。