---
feature: 把「她的脸是什么样」收进一条规则——stub 里还剩 4 处自己读 emotion
status: done（单一规则覆盖全部心情）；cubism 的范围如实收窄
updated: 2026-10-28
---

# P-324 P-319 只做了一半

## 1. 起点

P-319 把「心情 → 嘴型」收进了 `avatar/moodFace.ts`，让两个渲染器共用。

但那只是**一半**：`stubRenderer` 里还有 **4 处**自己读 `s.emotion`：

```
107: if (s.emotion === "surprised") eyeOpen = 1.3;
125: s.expression === "wide_eyes" || s.emotion === "surprised" ? -6 : 0;
126: const browFrown = s.expression === "frown" || s.emotion === "sad" ? 4 : 0;
177: if (s.emotion === "thinking") { ... 三个点 ... }
```

**所以「她的脸怎么表现心情」这件事仍然写在两个地方。** 一条规则只写一半，比不写更容易让人以为
它已经完整。

## 2. 修法

`FaceShape` 从三种扩到**六种**，覆盖 `expression` 与 `emotion` 的全部取值：

```ts
export type FaceShape =
  | "smile" | "frown" | "surprised" | "blink" | "thinking" | "neutral";

export function faceShape(state): FaceShape {
  switch (state?.expression) {           // 显式通道优先
    case "smile": return "smile";
    case "frown": return "frown";
    case "wide_eyes": return "surprised";
    case "blink": return "blink";
  }
  switch (state?.emotion) {              // 她真实的心情
    case "happy": return "smile";
    case "sad": return "frown";
    case "surprised": return "surprised";
    case "thinking": return "thinking";
    default: return "neutral";
  }
}
```

`stubRenderer.draw()` 顶部算一次 `const face = faceShape(s)`，然后眼睛 / 眉毛 / 嘴 / 三个点**全部
读它**，不再有任何一处直接看 `emotion`（除了 `COLOR[s.emotion]` 那个**肤色**——那是另一个问题，
不是「脸在做什么」）。

## 3. 过程中我自己踩的两个坑

1. **变量重名**：嘴型那段 P-319 已经声明过 `const face`，我在 `draw()` 顶部又声明一次 →
   `TS2451: Cannot redeclare block-scoped variable 'face'`。`shell_build` 抓到，去掉重复声明。
2. **`moodFace.ts` 里留有上次编辑的重复句子**（「nothing in production ever calls / ever sends」）——
   重写时一并清掉。

## 4. 校验

门 `verify_face_shape.py` 的断言从 9 条扩到 **12 条**，覆盖全部六个形状与优先级：

```
{expression:neutral, emotion:happy}      -> smile       <- 生产里唯一会发生的形状
{expression:neutral, emotion:sad}        -> frown
{expression:neutral, emotion:surprised}  -> surprised   <- P-324 新增
{expression:neutral, emotion:thinking}   -> thinking    <- P-324 新增
{expression:neutral, emotion:listening}  -> neutral     <- 未映射，如实
{expression:wide_eyes, emotion:neutral}  -> surprised   <- 显式通道
{expression:blink, emotion:happy}        -> blink       <- 显式通道压过心情
null                                     -> neutral
负对照：旧 cubism 规则（只看 expression）必须与共享规则在「心情 happy 但 expression neutral」上分歧
```

```
MOOD_FACE_OK
SHELL_LINT_OK / SHELL_BUILD_OK
APPEARANCE_UI_E2E_OK        <- stub 是 e2e 真正跑的那个渲染器
```

## 5. cubism 的范围：如实收窄，而不是假装补齐

`faceShape` 现在答六种形状，而 `cubismRenderer` **只画 `smile` 与 `frown`**。

`surprised` / `thinking` **在这个模型上没有已验证的参数**，`blink` 也不是由心情驱动的（它由
`blinkPhase` 自己算）。**给一个我跑不起来的模型编参数，那是猜，不是修。**

所以我把这一条写进 `cubismRenderer` 的注释里：

> NOTE the honest scope: `faceShape` answers six shapes, but only `smile` and `frown` are
> drawn here. `surprised` / `thinking` / `blink` have no verified parameter on this model
> ... inventing parameters for a model I cannot run would be a guess, not a fix.

## 6. 边界

- **仍然没有真机目视**：我验证的是 `faceShape()` 的返回值、`shell_build` 的类型检查、
  以及 `e2e_appearance`（它跑 stub，但不检查心情）。**没有看画布像素真的变了。**
- **cubism 少了三种形状**（上节）：这是**已知未覆盖**，不是遗漏声明。
- **`COLOR[s.emotion]` 仍是独立的一处**：肤色/色调没有进 `faceShape`。它答的是「她是什么颜色」，
  不是「她的脸在做什么」，**我认为不该合并，但没有验证这个划分对渲染是否正确**。
- **`listening` 仍无形状**：它由 `s.listen.active` 的圈驱动，不是脸部形状。
- **e2e 不覆盖心情变化**：没有 IPC 能设置心情（只有 `mood.get`/`emotion.get`），所以
  「心情变了脸也变」这条链**只在单元层被断言过**（P-317 的真实库测试）。
- **无真机**。