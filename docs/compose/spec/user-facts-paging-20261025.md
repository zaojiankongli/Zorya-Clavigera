---
feature: user-facts-paging
status: 已实现并复测（P-172：事实列表说清截断、能打开；两个更重的方案**撤回**并写明）
updated: 2026-10-25
---

# P-172：「她记得的关于你」也要说清自己在截断

## 1. 缺的是什么

P-171 把事实列表做出来了，但它把整份列表直接铺在设置页上：Core 最多推 **200** 条，一屏就是几十行。
这一片沿用 P-157 / P-158 那两条纪律：

- **截断要说**：只显示前 3 条，并写「还有 N 条」；
- **说了要能打开**：「还有 N 条」是按钮 → 显示全部 → 变「收起」；
- **顺序要说**：「最近记下的在前。」（`updated_at` 倒序是 Core 的 SQL 决定的，界面得说）。

## 2. 这一片做了什么

- 面板：`FACT_PAGE = 3`、`factsShown`、`factsRemaining` ✓ 两个按钮 + 顺序说明 ✓；
- store：**不再预切 20 条** ✓（P-171 的 `slice(0, 20)` 去掉，由面板决定显示多少）；
- 遗忘后**重读**（`memory.working`）而不是本地过滤 ✓——列表必须是 Core 里的样子；
  `memory.working` 因此**离开** `NO_UI_BY_PUSH`（15→14），壳引用 127→**128**，故意没有界面 42→**41**。

## 3. 两个**撤回**的方案（这一片最该读的部分）

「还有 N 条」需要**多于 3 条事实**，而记忆旅程的快照里只有 1 条（事实是旅程中途写的，快照只在连接时读
一次）。为了在浏览器里证明这个分支，我试了两条更重的路，**都撤回了**：

1. **在旅程里多写几条事实** → 后面几条「命中数恰为 1」的断言变红（实测 `2 !== 1`）：
   新事实改变了检索结果，旅程的既有断言是**精确计数**的。
2. **进入记忆视图时用 memory.working 重读** → 旅程出现 strict-mode 冲突（两个「查看依据」按钮）。
   **当时我把原因写成「面板的 memory.state 回复匹配被打乱」——这个判断是错的**：send() 按
   reply_to 关联（Core 在 ipc/server.py 给每个应答贴上请求 id），广播抢不走别人的应答。
   真正的原因是**旅程的断言**：一次查询合法地返回两行（旧称呼与新称呼），而它点名了「那个按钮」。
   见 P-173：断言已按行限定，同一个重读仍然因为**另一件事**被关掉（读完到渲染之间没有
   「这次读比上次写更晚」的判据）。

于是这一片**只保留**：刷新发生在**连接时（快照）**与**遗忘之后**；进入视图时的重读**没有做**。
paging 的形状由静态门固定住，浏览器只证明「列表 + 顺序说明」。**这个边界不假装证明过。**

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_user_facts_paging.py ../tests/test_user_facts_surface.py ../tests/test_shell_command_names.py -q
    11 passed          # 一个页大小数字 / 两个按钮 / 顺序说明 / store 不预切 / 忘掉后重读

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py -q
    3 passed           # memory.working 离开 push 桶，账本数字与代码一致

    $ cd core && uv run python scripts/e2e_memory.py
    PASS  she lists what she believes about the person, and forgetting asks twice
    shell e2e passed 14 step(s) / SHELL_E2E_OK

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 5. 边界（这一片**没有**证明的）

- **「还有 N 条」在浏览器里没有跑过**（见 §3，两个方案都撤回）——只有静态门固定住它的形状；
- **列表在视图打开时不会自刷新**：连接时读一次、忘掉后重读一次；她刚学到的事实在你重开 App 前不会出现；
- **顺序没有在界面上验证过**（只说了一句「最近记下的在前」，没有断言首行是最近那条）；
- 移动端没实测；没有真机目视。