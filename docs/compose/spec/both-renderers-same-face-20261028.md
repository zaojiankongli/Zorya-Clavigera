---
feature: 真 Live2D 头像根本不吃 emotion——两个渲染器对「她的脸」有两条规则
status: 已修（抽成唯一一份规则 + 真门）；可视化仍未验收
updated: 2026-10-28
---

# P-319 P-317 那个修复，在真 Live2D 上其实是看不见的

## 1. 上一轮留下的那条边界，这次查了

P-318 的边界写着：「**没有覆盖 cubism 渲染器**：只读了 `stubRenderer` 的映射」。

查完发现这不是「没覆盖」，是**一个真缺陷**。

## 2. 读数：两个渲染器对同一份语义状态有两条规则

| 渲染器 | 嘴型的判据 |
|---|---|
| `stubRenderer`（canvas，e2e 默认） | `s.expression === "smile" \|\| s.emotion === "happy"` |
| **`cubismRenderer`（真 Live2D）** | **只有 `this.state?.expression === "smile"`**（`:60`） |

而 **`expression` 在生产里永远是 `"neutral"`**——P-317 已经量过：壳从不调用 `presentation.set`，
`ctx.presentation` 只有初始化一个写入点。

**所以：P-317 让 `emotion` 跟着心情走了，但只有 canvas 那个头像会笑；用户真正看的 Live2D
模型一动不动。** 我上一轮的修复在真实产品里是**看不见的**。

## 3. 修法：一条规则，一份代码

新增 `shell/src/avatar/moodFace.ts`：

```ts
export type FaceShape = "smile" | "frown" | "neutral";

export function faceShape(state: PresentationState | null): FaceShape {
  if (state?.expression === "smile") return "smile";   // 显式通道优先
  if (state?.expression === "frown") return "frown";
  if (state?.emotion === "happy") return "smile";        // 她的真实心情
  if (state?.emotion === "sad") return "frown";
  return "neutral";
}
```

两个渲染器都改成调它：

- `stubRenderer`：`const face = faceShape(s); const smile = face === "smile" ? 1 : 0;` …
- `cubismRenderer`：`if (face === "smile") this.parameter("ParamMouthForm", 0.7, 0.7); else if (face === "frown") this.parameter("ParamMouthForm", -0.7, 0.7);`

**为什么是一个 FaceShape 而不是两个布尔**：脸不可能同时笑和皱眉。旧写法在
`expression` 与 `emotion` 冲突时会同时返回两个 1（先画笑再画皱眉，后者覆盖），
把「谁优先」交给绘制顺序——那是隐式的。现在显式：**`expression` 是显式通道，优先；
`emotion` 是她真实的心情，默认驱动**。

## 4. 校验：真转译 + 真断言 + 负对照

壳里没有 JS 测试框架（`package.json` 只有 eslint/vite/tauri），所以用壳自己的 TypeScript
转译那个真文件，再用 node 跑断言。这做成了**一道门**：`core/scripts/verify_face_shape.py`，
注册为 `perf_all` 的 `shell-face-shape`（`component=shell`，`long_running=False`，1.6 s）。

```
ran 1 step(s) in 1.6s
PERF_ALL_OK
```

断言覆盖 9 种状态 + **1 条负对照**：

```
faceShape({expression:neutral, emotion:happy})     = smile     <- 生产里唯一会发生的形状
faceShape({expression:neutral, emotion:sad})       = frown
faceShape({expression:neutral, emotion:surprised}) = neutral   <- 未映射，如实
faceShape({expression:smile,   emotion:sad})       = smile     <- 显式通道优先
faceShape(null)                                    = neutral
负对照：旧 cubism 规则（只看 expression）在「心情 happy 但 expression neutral」上
        必须与共享规则**分歧**——若哪天不分歧，说明这条门已不再测它当初要测的东西
```

### 4.1 为什么把它做成门，而不是一次性读数

这个不变量**跨两个渲染器**，而且没有任何别的保护：改错一个渲染器只会让它在某类状态下
不笑，而 e2e 用的是 stub（cubism 需要真 Live2D 模型），**e2e 绿不能证明 cubism 绿**。
一道 1.6 s 的门比「我记得检查过」可靠。

## 5. 顺手改正了一处门的前提

`tests/test_performance_catalog.py::test_a_run_that_executes_nothing_does_not_report_ok`
原本用 `--quick --component shell` 制造「选了 9 步、执行 0 步」的场景，**因为它假设 shell
组全是 `long_running`**。我加的这个成员是 1.6 s，`--quick` 就该跑它。

**把它标成 `long_running=True` 能让那条测试照旧通过，但那是关于它开销的谎**。所以改的是测试：
换成 `--quick --component storage`（唯一一个全部 `long_running` 的组），测的仍是同一件事。

## 6. 边界

- **可视化仍未验收**：我断言的是 `faceShape()` 的返回值与两个渲染器的调用点，
  **没有看到那 56px 画布/ Live2D 模型真的变脸**。cubism 需要真模型资源，e2e 不跑它。
- **cubism 只映射了嘴型**（`ParamMouthForm`）：`surprised`/`thinking`/`listening` 在 cubism 上
  **仍然什么都不做**（stub 用眼睛和省略号表达）。这是**已知未覆盖**，不是遗漏声明。
- **`motion` 仍未同步**：`wave`/`nod` 依旧只能由显式 `presentation.set` 驱动。
- **没有真机**：cubism 需要 vendor 的 Live2D 模型与运行时，本机未跑过。
- **门依赖 node + shell/node_modules/typescript**：缺失时打印 `MOOD_FACE_SKIPPED` 并返回 0
  （这是「跳过」不是「通过」，与 `native_selfcheck` 的约定不同——它返回 0）。
  **这一处我承认是弱约定**：跳过应当不报 OK，但改 `perf_all` 的 SKIP 语义超出本片。

## 7. 第一次跑整棵树是红的——两道门各抓到一个真问题

`VERIFY_TREE_FAIL pytest`，两条断言：

```
test_command_surface_inventory: these have a surface AND are classified as no-UI/gap: ['presentation.set']
test_temp_root: entries create scratch inside the worktree: ['verify_face_shape.py']
```

### 7.1 `verify_face_shape.py` 没固定 scratch 根

AGENTS 里写明：新增此类脚本要调 `pin_scratch_root()`，否则 `TemporaryDirectory()` 会落进仓库。
**我漏了。** 已在 `main()` 入口固定上（而不是模块导入时——那样会改掉导入它的测试的 TEMP）。

### 7.2 清单门把「注释里提到命令名」当成了「有界面」

`test_command_surface_inventory._referenced()` 原本是**原始文本子串扫描**。我在 `moodFace.ts` 的
注释里写了 `presentation.set`，于是它宣称壳有 `presentation.set` 的界面——**壳从来没发过这条命令**。

改成只扫**字符串字面量**（`send("x")` / `request("x")` / `reply.type === "x"` 都是字面量，
命令名在壳里只以这种形式存在）。

**改完立刻露出第二条**：`goal.propose` 变成 orphan——它**从来没有被分类过**，一直靠
`GoalCard.vue` 里一句注释拼的同一个名字冒充「有界面」。已如实归类：

> 提议进入 CANDIDATE，人用 `goal.accept` 接受、或用 `goal.create` 自己建；运行时的提议来自
> `life.propose_goal`。**没有人点「提议」**。→ `NO_UI_MODEL_FACING`

清单文档的数字随之 `故意没有界面：40 条` → **41 条**（它本来该是 41，只是过去数漏了一个）。

**这两条都不是我引入的缺陷，是两道门原有的度量弱点被我这两处改动撞出来的。**
