---
feature: 手机宽的两处布局缺陷：先修断言，再修 CSS
status: done
updated: 2026-10-27
---

# P-288 手机宽：两处「看着没坏」的布局

## 1. 起点：P-287 的边界

P-287 的切片文档最后一行写着：同类缺陷在 `anna-mobile.png`（新对话折行）、
`memory-facts.png`（忘掉压正文）、自主时段提示（一字一行）**还在，本片没动**。

这一片接着做前两个。**但先做的事仍然是把它们变成断言**——因为在做这件事的过程中
发现：`memory-facts.png` 那张图根本没有任何断言在看着它。

## 2. memory 旅程的视口从 251 行起就没回过桌面

`memory.e2e.mjs` 第 251 行为「窄屏遗忘」把视口切到 390×844，**之后再没切回去**。
于是第 377 行那张 `memory-facts.png` 是**手机截图**，而它周围没有任何手机断言。

这不是「少一条检查」，是「少一条检查却看不出来」：一张 390px 的图在桌面尺寸的
旅程里被当作副产品产出，读图的人（这一片之前的我）会以为它是桌面截图。

## 3. 「忘掉压正文」——先量错了两次

第一次实现：比较 `span` 的盒子与 `button` 的盒子是否相交 → **PASS**。
可 6 倍放大看，`宠物：三花` 的「花」明明被按钮盖住了。

于是查为什么：`textScroll: 0`、`textClient: 0`——`scrollWidth` 对**没有被裁剪的
行内元素**是 0，它不反映墨迹宽度。改用 `Range.getClientRects()` 量真正被绘制的文字
边界，得到的读数是 `textRight: 140`、`buttonLeft: 140`——**正好相接，没有重叠**。

**所以那张图上「花」被压掉是 6 倍放大 + 抗锯齿造成的假象**，不是缺陷。这一条记下来，
因为它和「截图看着对」是同一枚硬币的两面：肉眼在两端都会骗人，一端是漏掉真缺陷，
另一端是造出假缺陷。真正可靠的是量出来的数。

## 4. 真正的缺陷：`.user-facts` 一条 CSS 规则都没有

量出来的证据是 `listStyle: "disc"`。`grep user-facts shell/src` 只能找到**标记**，
找不到任何样式规则——它是这个面板里唯一没有样式的列表，于是按浏览器默认渲染：

| 量 | 修前 | 修后 |
|---|---|---|
| `list-style-type` | **disc**（带圆点） | none |
| 文字宽 | 80px | 247px |
| 行高 | 44px（按钮撑的） | 57px |
| 行左边界 | 60px（默认缩进） | 20px |

而同一块面板里往下三个小节的 `.memory-list` 有 `list-style: none`、有
`flex; justify-content: space-between`。**两个列表，一个写了样式，一个没写**。

修法是给 `.user-facts` 补上与兄弟列表一致的契约（无标记、文字占满、按钮保 44px、
长事实换行而不是把按钮挤走），并在旅程里固定 `listStyleType !== "none"` 就红。

## 5. 390px 的输入区：P-287 的修法自己造了两个新缺陷

改完记忆面板后重跑 appearance 旅程，读 `anna-mobile.png` 看到：

1. **发送键悬在第二行右侧**，第一行右端留空——因为 P-287 的 grid 无条件把
   发送键放在第 2 行，而「只有一个对话」时根本没有分页说明那一行。
2. 修掉 1 之后：**「新对话」折成两行**——因为固定 44px 的列宽装不下四个汉字的按钮。
3. 修掉 2 之后：**发送键跑到中间（x=238，行右端 346）**——`minmax(44px, 1fr)`
   那条 spacer 列没撑开，grid 把四个控件按 44px 间距依次排在最左。

三条都是量出来的，最后一条的读数是 `{"right": 238}` vs `{"rowBox":{"right":346}`。

最终规则：

```css
/* 第二行只在分页说明存在时才有 */
@supports selector(:has(*)) {
  .composer-actions:has([data-testid="thread-shown"]) .send-button { grid-row: 2; grid-column: 4; }
  .composer-actions [data-testid="thread-shown"] { grid-row: 2; grid-column: 1 / 4; }
  /* 没有 picker 时：三控件 + 弹性空列 + 44px 发送键，且发送键固定在最后一列 */
  .composer-actions:not(:has([data-testid="chat-thread"])) {
    grid-template-columns: auto auto auto 1fr 44px;
  }
  .composer-actions:not(:has([data-testid="chat-thread"])) .send-button { grid-column: 5; }
}
```

**踩到的坑记一笔**：中途给所有子元素加了 `min-width: 0`，立刻把 P-274 的 44px 触控
下限**改成了 36px**，被既有断言当场抓住（`a phone control is under 44px: 4`）。
压住文字型子元素的宽度可以，压住触控目标不行。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `e2e_memory.py`（加断言后） | **`SHELL_E2E_OK`**；`diag fact rows` → `listStyle:"none"`、文字 247px |
| `e2e_memory.py`（断言加、CSS 未修） | **红**：`the fact list keeps default bullets while the memory list has none`，`listStyle:"disc"` |
| `e2e_appearance.py` | **`APPEARANCE_UI_E2E_OK`**；`diag mobile composer row` 四个控件同 `top:669`，发送键 `right:346`（行右端 346） |
| `e2e_inner_space.py` | **`INNER_SPACE_E2E_OK 57 step(s)`**；`diag touch: {"total":19,"small":0}` |
| `e2e_ui.py` / `e2e_life_project.py` / `e2e_model_failure.py` | `SHELL_UI_E2E_OK` / `LIFE_PROJECT_E2E_OK` / `MODEL_FAILURE_UI_E2E_OK` |
| `scripts/shell_lint.py` | `SHELL_LINT_OK` |
| `scripts/shell_build.py` | `SHELL_BUILD_OK`，22 bundle |
| `pytest -q`（整轮） | 见账本行 |

## 边界（这一片**没有**做到的）

- **自主时段提示一字一行没修**：那是 `AutonomyPanel.vue` 的 `.autonomy-field-inputs`，
  和输入区不是同一处，留给下一片。
- **`memory.e2e.mjs` 的视口没恢复**：这一片只是**就近加了断言**，没有把 251 行之后
  重新切回桌面。真正的修法是旅程分段重置视口，那会改变多处既有读数的语境，属于另一片。
- **只测了 390px 与既有 768/1100/1280**：没有真机、没有安全区、没有不同 DPI。
- **没有动效检查**：换行/重排过程没看。
- **`.user-facts` 的样式是「对齐兄弟列表」**：不是重新设计这一块的信息层级，
  它仍然是「一行一条 + 右侧按钮」。
