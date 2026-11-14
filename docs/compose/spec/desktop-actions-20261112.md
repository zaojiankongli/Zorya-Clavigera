# R5a：桌面动作端口与批准链（2026-11-12）

- 状态：**实现完成，验证见 §4**。R5 分两片：本片是动作端口、批准链、幂等与审计；
  原生执行器与画面感知（R5b）尚未做。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R5）、
  `docs/spec/companion-architecture-v2.md`（端口不是 Provider）、
  `docs/spec/value-policy-v1.md` §1。

## 1. 分工

桌面动作被拆成两层，各管各的：

| 层 | 位置 | 职责 |
|---|---|---|
| 端口 | `sora/ports/desktop.py` | 声明动作种类与参数上限，定义 `DesktopPort`（`apply` 是异步方法，阻塞操作由实现放进线程）；`DisabledDesktopPort` 是「没有执行器」的实现 |
| 门 | `sora/capability/desktop_actions.py` | 校验、批准、幂等、审计。不碰窗口，不碰屏幕 |

动作种类是封闭集合，在 `ACTION_KINDS` 里声明：`focus_window`、`press_keys`、
`type_text`、`screenshot`。参数上限也在那一处：窗口标题 200 字、按键最多 8 个且
单个不超过 32 字符、输入文字最多 2000 字。一个不设边界的按键序列等于把整台机器
交给模型。

## 2. 门里的四个判定

```
DesktopActionGate.apply(action, approved)
  -> duplicate        同一个 action_id 已经执行过：返回第一次的结果
  -> refused_invalid  参数越界：执行器收不到它
  -> needs_approval   需要批准但没有批准：执行器收不到它
  -> unavailable      没有原生执行器
  -> failed           执行器说没做成
  -> applied          成功
```

**幂等的键由调用方给。** `action_id` 是请求的一部分，重放同一个 id 返回第一次的
结果，并标记 `duplicate: True`。失败的结果也进这一张表：一次失败的重放不该变成
第二次真实的按键。

**审计记录每一次尝试，包括被拒的。** 一条审计带上 action_id、种类、判定、说明与
时刻，保留最近 200 条。用户问「刚才她到底动了什么」的时候，被拒的那几次与成功的
那几次一样重要。

## 3. 运行时接线

`app.py` 在构造工具运行时之前建一个 `DesktopActionGate(DisabledDesktopPort())`，
挂到 `ctx.desktop_gate`；`autonomy.status` 增加 `desktop` 一节，报可用性、
六个计数器、审计条数与最近一条。

`available=False` 表示没有原生执行器。没有执行器时每一次尝试都是 `unavailable`，
而审计照记——这样「接上执行器之后会发生什么」在接之前就能看见。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_desktop_actions.py` →
  **17 passed**。覆盖：`ACTION_KINDS` 与 `DESKTOP_ACTIONS` 一致、每一项都有说明；
  未声明的种类在构造时就被拒；批准过的动作只到执行器一次；没批准的一次都不到
  （假执行器的调用列表为空）；同一个 action_id 第二次返回 `duplicate` 且执行器只
  被调用一次；失败的结果重放也是 `duplicate`；七种越界参数全部 `refused_invalid`
  且执行器零调用；没有执行器时是 `unavailable`；审计按顺序记录每次尝试并带时刻；
  审计条数受上限约束。
- 与 CoreContext 契约门合跑 **20 passed**。
- `uv run ruff check src/sora/ports/desktop.py src/sora/capability/desktop_actions.py
  src/sora/app.py src/sora/ipc/server.py src/sora/ipc/handlers/autonomy.py` →
  `All checks passed!`

## 5. 代码审查

`desktop_actions.py` 走完一轮 `ocr scan`（session `56dc3ae9`）：**2 条**，都核验为真。

1. **`apply` 是异步方法却没有 `await`。** 端口的 `apply` 当时声明成同步，而窗口
   切换与截屏都是阻塞调用；调用方 `await gate.apply(...)` 拿到的是伪异步语义，
   一次截屏就能把整个事件循环冻住。改为端口声明 `async def apply`，真实实现必须
   自己决定把阻塞操作放进线程（`asyncio.to_thread`）；门里那句 `await` 因此是真的。
2. **幂等表没有上限。** 审计是 `deque(maxlen=200)`，而 `_done` 是无限长的 dict：
   一个一直换 `action_id` 的调用方会让它一直长。改成 `OrderedDict`，超过上限丢
   最旧的一条，与审计用同一个上限参数。被挤掉的旧 id 因此可以再执行一次——对桌面
   动作来说这比内存泄漏好接受，测试把这条语义写清楚了。

回归用例：`test_the_idempotency_table_is_bounded_too`（三条之后最旧的 id 可以重放）。
测试文件里的假执行器随之改成 `async def apply`。

端口本身又走了一轮（session `9cde0e26`，**2 条**），都核验为真：

3. **参数上限只写在门里，数据载体不管。** 注释说「上限在这里是硬约束」，而
   `DesktopAction` 自己一条也不校验；绕过门直接调 `port.apply` 的路径拿不到保护。
   把上限规则移到 `ports/desktop.py` 的 `payload_problem(kind, payload)`，并让它成为
   `DesktopAction.payload_problem` 属性——载体自己回答，门只是照读。
   回归用例：`test_the_action_reports_its_own_bounds`。
4. **动作种类有两份真值源。** `ACTION_KINDS`（端口）与 `DESKTOP_ACTIONS`（门）各维护
   一份，漏一条会在 `DESKTOP_ACTIONS[action.kind]` 变成 KeyError。在门模块导入时
   对齐一次，缺 spec 直接 `RuntimeError`，把运行期错误提前到启动期。

`desktop_actions.py` 的门与工具面又走了一轮（session `d41b74f6`，3 条，全部修复）：

5. **模型漏传 `action_id` 或把 `kind` 拼错时，异常冒到工具运行时的兜底分支**，
   审计里什么都不留。改在 handler 里先校验，走 `refuse_invalid()` 记一条
   `refused_invalid`。回归用例：`test_an_undeclared_kind_is_recorded_as_refused`。
6. **两个 handler 硬编码 `approved=True`**，把门里的批准判定短路了。改成从工具运行时
   注入的 `tool_approval` 取值：直接 `dispatch`（或直接调 handler）的调用方拿不到
   这个键，需要批准的动作就停在 `needs_approval`。回归用例：
   `test_a_missing_approval_stops_at_the_gate`。
7. **幂等判定是「查表 → await 执行器 → 记账」，并发同一个 id 会执行两次。**
   加一个 in-flight 集合，命中正在执行的 id 直接返回 `duplicate`。回归用例：
   `test_two_concurrent_calls_of_one_action_id_run_once`。

## 6. 诚实清单

- **没有原生执行器**：窗口操作、按键注入、屏幕抓取都要由原生层实现，本片只定义
  端口与门。生产路径上每一个桌面动作现在都会停在 `unavailable`。
- **没有画面感知**：`screenshot` 只是一次带批准要求的动作请求，还没有「看见画面
  之后决定做什么」的链路。
- **没有接到工具面**：动作还没有注册成模型可调用的工具，调用方目前只有测试与
  审计面。这一步依赖执行器先存在。
- **幂等表只在内存**：进程重启后同一个 action_id 会被当成新请求。对桌面动作来说
  这是可以接受的：重启之后不会有人拿旧 id 重放。
- **批准来自调用方**：`approved` 是参数，本片不接任何批准界面；真正的批准链要
  在接入工具面时才能完整。
