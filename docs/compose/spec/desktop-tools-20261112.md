# R5b：桌面动作进工具面（2026-11-12）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R5）、
  `docs/compose/spec/desktop-actions-20261112.md`（R5a 的端口与门）、
  `docs/spec/capability-skill-growth-v1.md`（工具可见性由运行时决定）。

## 1. 两个工具

| 工具 | 风险 | 批准 | 参数 |
|---|---|---|---|
| `desktop_act` | high | 必须 | `action_id`、`kind`（focus_window / press_keys / type_text）、`title` / `keys` / `text` |
| `desktop_look` | medium | 必须 | `action_id` |

分成两个而不是一个：看屏幕与动窗口的风险不同，批准界面需要能分开显示。

两个工具的 `check_fn` 都读 `gate.port_available`。没有原生执行器时它们整体隐藏，
模型根本看不到——一组「看得见但永远失败」的工具比没有更糟。

## 2. handler 只做翻译

handler 把参数翻成 `DesktopAction`，再调用同一个门；批准状态由工具运行时经
`runtime["tool_approval"]` 注入，`granted` 与 `not_required` 两种才算放行。批准链在
handler 被调用之前已经问过人了；直接调用 handler 的路径拿不到这个键，动作停在
`needs_approval`。幂等、参数上限、审计一条不少，全部在门里。

未声明的 `kind` 在 `DesktopAction` 构造时就抛 `ValueError`，handler 不做兜底。

## 3. 注册

`app.py` 在工具运行时建好之后注册 `desktop` 工具组与两个 `ToolSpec`，位置在
`mount_tool_domain` 之前，所以能力目录第一次统计就看得见它们（不可见状态）。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_desktop_tools.py` →
  **6 passed**。覆盖：两个工具的 risk 与 requires_approval；没有执行器时
  `visible_names()` 为空；执行器在时两个都出现；`desktop_act` 走门且同 id 第二次
  是 `duplicate`（执行器只被调用一次）；`desktop_look` 用的是 screenshot 种类；
  未声明的 kind 在动作边界抛 `ValueError`。
- 与 `test_m1_tools / test_tool_registry / test_capability_catalog /
  test_capability_gating / test_desktop_actions` 合跑 **70 passed**。
- `uv run ruff check src/sora/capability/desktop_actions.py src/sora/app.py` →
  `All checks passed!`

## 5. 诚实清单

- **原生执行器仍然缺席**：生产路径上两个工具是隐藏的，直到有实现绑上端口。
- **画面感知只到截图请求**：`desktop_look` 返回执行器的结果字典；「看见之后决定
  做什么」的链路，以及截图如何编码与限额，都要和执行器一起定义。
- **批准界面未接**：`requires_approval=True` 依赖既有的工具批准链，本片没有写
  任何界面；模型侧看到的是既有批准流程的行为。
- **没有真实读数**：没有在带原生执行器的构建上跑过任何一次动作。
- **代码审查**：补跑完成（session `d41b74f6`，3 条发现，全部修复，见
  `desktop-actions-20261112.md` §5 第 5–7 条）。
