---
feature: diary-write-now
status: 部分完成（P-244：`diary.write` 有界面；**浏览器证据没拿到**，见 §4）
updated: 2026-10-27
---

# P-244：现在写今天这一页

## 1. 缺的是什么

日记**只能由心跳写**：人不想要「等它自己写」，也不想假装这一天没有。而 P-209 的记录页（离线时唯一
能写出的那种页）**从来没有在浏览器里被看过**——它只有单测。

## 2. 这一片做了什么

- **新命令** `diary.write`：写今天这一页，回 `written` / `entry` / `kind`；
- **CoreContext 多一个 `diary_writer`**（与心跳共用同一个 writer，不另起一套）；
- **日记卡片多了按钮**「写今天这一页」，旁边写着「离线时这一页只是记录，不是她写的」；
- **协议重新生成**；命令账本 `壳引用 136→137`、登记命令 `177→178`。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py ../tests/test_command_surface_inventory.py -q
    7 passed

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. **没做成的部分**（诚实记录）

我尝试在 `inner-space` 旅程里证明「离线点一下，出现一页**标着**『这一页只是记录』的记录页」。**三次失败**：

1. 点了 `diary-summary` 想展开卡片，但那一刻卡片**可能已经是展开的**——再点就是**收起**，按钮随之消失；
2. 改成「先数 `diary-detail` 是否存在再决定点不点」并加了 `data-testid="diary-detail"`，**仍然超时**；
3. 未定位到真正原因就**撤掉了那条旅程步骤**——不让一条我解释不了的断言留在旅程里。

于是：**按钮与命令都在，但它的浏览器证据仍然缺**。`diary-write-now` / `diary-detail` 记进 `STATIC_ONLY`，
并在计数里体现（钩子 285→**287**、`STATIC_ONLY` 11→**13**）。

## 5. 边界

- ~~**`diary.write` 没有单测**~~：**P-245 补上了**（`tests/test_diary_write_command.py`，3 passed）；
- **记录页的浏览器证据仍然缺**（P-209/P-210 的边界没变）；
- **按钮只在「今天还没写」时出现**，写了之后的重复点击没有路径（Core 侧本来就会返回未写入）；
- **没有「写指定某一天」**：只能写今天；
- 移动端与视觉没做。