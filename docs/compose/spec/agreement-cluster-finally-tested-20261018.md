# `agreement.add` 终于有测试了 —— 连续四片写「仍无测试」之后

日期：2026-10-18（本目标第 51 回合）
本片性质：关掉一个连续四片挂着的覆盖缺口
状态：3 条线上用例全过；active-only 过滤器双向实测

## 1. 为什么是它

从第 45 片起，每片的「未做」都写着同一句话：

> **`agreement.add` 仍然无测试**（连续第 N 片写明）

连写四次之后这回合决定：要么做，要么把它从清单里删掉并写明为什么不做。
查完发现值得做 —— **不是死代码**：

- `app.py` 里 `activity=` 已接线（生产可达）；
- 表是 `relationship_agreements`，有 memory_revision 触发器；
- 壳的 agreement 卡片消费 `.state` 事件。

## 2. 三条用例，固定的是三个不同的性质

| 用例 | 固定什么 | 为什么别的用例盖不住 |
|---|---|---|
| add → list 回环 | **持久化** | handler 级 stub 测试看不见「写进去的行还在不在」 |
| 空白 text → `agreement_error` | **域错误，不是 crash** | 兄弟命令曾把格式错误报成 internal_error |
| supersede 后旧行**不再出现在** list | **active-only 过滤器** | 没有 negative control 的话，「list 返回所有行」的实现也能通过前两条 |

第三条是关键：**add/list 回环对过滤器的正确性毫无约束。**

## Verification

| 项 | 结果 |
|---|---|
| `tests/test_agreement_ipc.py` | **3 passed**（真 dispatch、真 TestClient、真 store） |
| + ipc_dispatch | 6 passed |
| ruff / doc_claims | 全绿 |
| 全量 pytest | 见下 |

### 可证伪性（GREEN/RED/GREEN，实测）

把 `active_agreements` 里**两处** `WHERE status = 'active'` 都改成恒真 → **转红**。

## 3. 这个控制我写错了两次 —— 同一个错误的两个变体

**第一次**：只删了第一处 `WHERE status = 'active'`。`active_agreements` 里有
**两处**（`for_model` 分支和 IPC 分支），删一处另一处照样过滤，两臂都绿。
**破坏不彻底，读数无意义** —— 和第 41 片 scratch 栅栏的控制（两处 `_inside()`）
一模一样的错误，第二次犯。

**第二次**：意识到要删两处后，我用全局替换删了**所有** `status = 'active'`，
然后断言「文件里一处不剩」。断言当场失败 —— 因为文件里还有**第三处**，
属于 `supersede_agreement`，**不该动**。我的断言写得比意图更宽，
把正确的恢复也当成了失败。

**第三次**：按方法边界（从 def 行到下一个同缩进 def）限定作用域，只动方法内
的两处。先写了个探测脚本把真实方法体打出来再写断言 —— **不再猜 anchor**。

**第三处差点被误伤**这件事本身就是提醒：全局文本替换在「同一字符串在文件里
有多个合法出现」时是危险的，必须先数清楚每一处属于谁。

## 4. 这个测试文件本身的曲折（写法，不是逻辑）

- 第一版想用 `anyio.run` 在同步测试里跑异步 setup —— 绕了三道弯，删除重写；
- 期间用 PowerShell `Set-Content -Encoding UTF8` 改类名，**把 CJK 字符串改成了
  非法语法**（本会话第 N 次栽在这个坑上），只能删掉文件重来；
- `write` 工具要求先读再写，删掉的文件重建后要先落一个占位符。

最终形态用的是 `test_skill_explain.py` 里已验证过的模式：
**pytest-asyncio auto 模式的 async fixture + 每测试独立引擎 + TestClient 走线**。

## 5. 补记（第 52 片）：supersede 的两半都补上了

上一片「未做」里写的是：

> supersede 的第三处 `status='active'` 过滤器没有自己的测试
> —— 本片的 supersede 用例走了它，但没有「supersede 掉不存在的 id 会怎样」的用例。

补上了两条：

| 用例 | 固定什么 |
|---|---|
| 未知 id（不存在 / 空串 / 加后缀）→ `agreement_error`，**且真实 id 仍能成功**（negative control） | store 在 `rowcount == 0` 时 raise，handler 映射成域错误 —— 这让壳里一张过期的卡片不会变成 internal_error |
| 带 `text` 的 supersede → **新建一行替代行**，旧行的 `superseded_by` 指向新行 | 这是 supersede 的另一半：**「被什么取代了」的审计线索**。`agreement.list` 看不见它 —— 旧行恰恰是 list 现在藏起来的那一行 |

第二条是特意直接断言 store 的返回值而不是只看 list：**list 的可见性在 supersede
之后正好缺了被审计的那一半。**

### 可证伪性（GREEN/RED/GREEN，实测）

把 store 里 `if changed.rowcount == 0: raise ValueError(...)` 删掉 ——
也就是「找不到就当无事发生、还报告成功」 —— **转红**；还原 → 转绿。

### 未做（更新）

- ~~supersede 的过滤器没有自己的测试~~ → **已关闭**（本片）。
- 三个版本号站点仍保留裸 int()；`MAX_LIMIT=500` 仍是选的不是测出来的。

---

## 6. 补记（第 53 片）：`normalize_actor` 的闭环

上一片「未做」写明 `source`/`actor` 字段（`normalize_actor`）没有直接用例。
补上了一条，固定三个独立性质（读的是 `shared_project.py:60` 的实现，不是猜的）：

| 性质 | 为什么重要 |
|---|---|
| `{"assistant", "sora"}` → `"companion"` | **她自己的动作不能被记成第三方的** —— 否则「Sora 提出的约定」会变成一个不存在的人说的 |
| casefold | `"User"`/`"USER"` 是同一个 actor，按 actor 过滤的查询不会因大小写漏行 |
| 未知 actor raise | **fail-closed**：错误是一个 error，不是一行 garbage actor 的记录 |

并且**线上**验证了 agreement 路径：`actor: "Sora"` 存进数据库的是 `companion`；
`actor: "donald"` 是 `agreement_error`。

### 一个我预期错的断言（写明）

我以为 `"companion "`（带尾空格）会被拒。**实测被接受** —— strip 发生在检查
**之前**。我的第一版负例表里有它，测试当场红。修正为把这条记成文档
（「strip 在检查之前」），负例表里换成真正会被拒的 tab 变体。
**断言写的是我以为的行为而不是实测行为 —— 这正是本会话反复出现的错误，
这次被测试自己抓了回来。**

### 可证伪性（GREEN/RED/GREEN，实测）

删掉 sora→companion 的别名映射 → **转红**（她的约定要么 raise 要么记错人）；
还原 → 转绿。

### 未做（更新）

- ~~`normalize_actor` 没有直接用例~~ → **已关闭**（本片）。
- 三个版本号站点仍保留裸 int()；`MAX_LIMIT=500` 仍是选的不是测出来的。
- **`normalize_actor` 的 22 个调用点里，只有 agreement 两个被线上覆盖**；
  其余 20 个（question/decision/next_step/disagreement 等）走的是同一函数，
  但没有各自的端到端用例。
