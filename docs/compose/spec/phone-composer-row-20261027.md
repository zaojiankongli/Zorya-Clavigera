---
feature: 手机宽的输入区：一个溢出改成一条断言，再修到 390px 真能读
status: done
updated: 2026-10-27
---

# P-287 手机宽的输入区

## 1. 起点：P-286 只记了证据，没修

P-286 的切片文档里写着一条**只记录、没修**的缺陷：`inner-space-mobile.png`（390×844）
的输入区操作行横向溢出——分页说明被挤成约两个汉字宽的一列，select 被裁成「对话」，
「新对话」折成两行。

那一片的理由是「先让读数可信，再修界面」。这一片接着修，但**先要做的是让这类缺陷
不能再靠肉眼发现**：P-272 的断言问的是 `document.documentElement.scrollWidth`，
而这个溢出**永远不会让它变红**——`.composer` 自己 `overflow` 裁掉了。十五个切片里
那条检查一直是绿的。

## 2. 断言先红，且要红在真实的数字上

在 `inner-space.e2e.mjs` 的 390px 段里，测量对象从「页面」换成「那一行自己」：

| 量 | 修前（实测） | 修后（实测） |
|---|---|---|
| 分页说明宽 | **29px** | 302px |
| 分页说明高 | **173px**（8 行） | 22px（1 行） |
| select 宽 | **57px** | 152px |
| 操作行高 | **205px** | 94px |
| 页面横向溢出 | 0（一直是 0） | 0 |

断言四条：说明不得窄于 88px、不得折成两行以上、任何控件不得高过 60px、行本身不得
横向溢出。**第一次跑就红**，报出的正是上面那一列数字。

## 3. 换行不是一次改完：三次量出来的教训

第一版只加了 `flex-wrap: wrap` 和「说明独占一行」。红了一次，因为 **composer 变成
182px，而它所在的网格行只有 314px**——说明压到了尾部那行状态文字（`阿策与早空 /
本机保存`）上面。这是**第二个独立缺陷**，之前被第一个遮着。

于是加了「composer 不得与 footer 重叠」的断言，量到精确的重叠：composer 底 **734**，
footer 顶 **724**，**10px**。

试过的三条路，每条都是量完才否定的：

1. **说明独占一行** → 操作行 130px，composer 182px，溢出。
2. **`order: 10` 让说明排在控件后、发送键同排** → 第一行四个控件已经占满 302px
   （44+44+146+44+44 加五个 6px gap），说明仍被挤到第二行，而发送键因为
   `margin-left: auto` 又掉到第三行，composer 涨到 **232px**。
3. **`order: 11` 把发送键也挪到说明后面** → 三个控件抢一行，发送键再掉第三行，
   **232px**。

结论：wrapping flex + `order` **无法指定排布**，它只能表达偏好。改成 grid，显式分配两行：

```
row 1: 刷新 | 对话 select | 新对话 | 语音   （四个必须点得到的）
row 2: 说明（跨满整行）           | 发送     （说明是散文，发送键要角落）
```

## 4. 最后一个数字：为什么还是差 10px

网格生效后 composer 仍是 178–182px。逐个量子元素：`.chat-log` 的 `min-height: 0` 是
真的，但它有 **24px 上内边距 + 8px 下内边距**，所以实际有 32px 的下限；`.omni-row`
是 **86px**（44px 触控按钮 + 折成三行的提示）；composer 182px。要 324px 塞进 314px 的
行，而 composer 是唯一不能收缩的子元素，于是它压了出去。

两处手机尺寸收回来（都不是猜的，是量出来的）：

- `.chat-log { padding: 8px 2px }`：桌面那圈宽松内边距在 390px 没有意义。
- `.composer-input { min-height: 36px }`：56px 是桌面高度。**关键发现**：仓库里早就为
  手机写过一组 `.compact` 覆盖规则（`.compact .composer-input { min-height: 36px }`
  就在第 456 行），但 `.compact` 是**组件 prop，不是媒体查询**——390px 下它根本没有
  生效，手机一直在用桌面的每一个尺寸。这解释了为什么「明明写手机样式了」却没用。

## 5. 视觉复核（这一片真的看了图）

修完重跑旅程并重新读 `inner-space-mobile.png`：控制行在上、说明「显示 5 个对话，
已经是最早的一个。」完整一行、发送键在右下角、`阿策与早空 / 本机保存` 独立一行，
与输入框不再重叠。**768px 与 1100px 未受影响**（旅程里那两段的读数照旧）。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `e2e_inner_space.py`（修前，新断言） | `INNER_SPACE_E2E_FAIL`「the thread caption is squeezed narrower than a line of text」，`captionWidth: 29` |
| `e2e_inner_space.py`（修后） | **`INNER_SPACE_E2E_OK 57 step(s)`**（56 → 57：新增的那条构图检查） |
| `e2e_ui.py` | `SHELL_UI_E2E_OK`，29 step(s) |
| `e2e_appearance.py` | `APPEARANCE_UI_E2E_OK` |
| `e2e_memory.py` | `SHELL_E2E_OK` |
| `scripts/shell_lint.py` | `SHELL_LINT_OK` |
| `scripts/shell_build.py` | `SHELL_BUILD_OK`，22 个 bundle |

## 边界（这一片**没有**做到的）

- **只修了 390px 这一处**：`anna-mobile.png` 里「新对话」折行、`memory-facts.png` 里
  「忘掉」压住正文、自主时段提示一字一行——**同一类缺陷在别的面板还在**，本片没动。
- **没在真机上量**：全部是 headless Chromium 的 390×844，没有 iOS/Android 的浏览器
  chrome、没有安全区、没有不同 DPI。
- **`.compact` 那条发现只记下没清理**：它现在是一组正确的手机尺寸，但触发机制仍然是
  一个 prop；把它改成媒体查询会影响桌面「紧凑」模式，属于另一片。
- **没有动效检查**：只看静态截图，换行过程中的重排没看。
