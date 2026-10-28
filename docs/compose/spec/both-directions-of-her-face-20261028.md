---
feature: 同一条规则的反方向——笑过之后也能皱眉（含各自独立的负对照）
status: done；补齐 P-325 留下的方向边界
updated: 2026-10-28
---

# P-326 只验「变开心」是不够的

## 1. 上一轮我自己写的边界

P-325 的边界：

> **只验了 `smile` 一个方向**：三回合把她逗笑。**没有验难过**（要三回合负向词）……

**如果只验正向，一条「只有好消息才动她的脸」的实现也能让那些断言全绿。**

## 2. 算术（这次不是估计，是必须算）

心情是一个 EMA 数（`alpha = 0.25`），frown 的阈值是 `valence <= -0.35`。从 smile 时的
`+0.405` 开始，每一句难过的话把 valence 往 `-0.7` 拉：

```
第 1 句: 0.75*0.405 - 0.175 = +0.129
第 2 句: 0.75*0.129 - 0.175 = -0.078
第 3 句: 0.75*-0.078 - 0.175 = -0.234
第 4 句: 0.75*-0.234 - 0.175 = -0.350   <- 正好在边界上
第 5 句: 0.75*-0.350 - 0.175 = -0.438   <- 稳定落在 sad 带
```

**第四句恰好压在 -0.35 上**，浮点与 `<=` 的实现细节会让它时红时绿。所以用 **5 句**。
这不是保守，是算出来的。

## 3. 断言

```js
for (let turn = 1; turn <= 5; turn += 1) { ... 发一句「今天有点难过」，等回合结束 ... }
await page.waitForFunction(
  () => stage.getAttribute("data-emotion") === "frown", ...);
passed("and the same rule runs the other way: a smile becomes a frown");
```

```
PASS her mood reaches her face: three fond turns turn it into a smile
PASS and the same rule runs the other way: a smile becomes a frown
APPEARANCE_UI_E2E_OK
```

## 4. 负对照：把 `sad → frown` 去掉

把 `faceShape` 里的 `case "sad": return "frown"` 改成 `return "neutral"`：

```
PASS her mood reaches her face: three fond turns turn it into a smile
page.waitForFunction: Timeout 20000ms exceeded.
APPEARANCE_E2E_FAILED
```

**这正是我想要的结果**：正向断言仍然通过，**只有新加的反向断言变红**。说明两条断言各自
独立测量自己的方向，不是互相顶替。

恢复后 `SHELL_LINT_OK` / `SHELL_BUILD_OK` / `MOOD_FACE_OK`。

（这道纯函数门 `verify_face_shape.py` 里的 `{neutral,sad} -> frown` 断言也会抓同一个破坏——
**两处冗余是有意的**：单元层抓映射，端到端层抓「映射真的到了脸上」。）

## 5. 边界

- **`surprised` / `thinking` 仍未端到端验证**：两者阈值更高（`arousal >= 0.7` / 无 valence 条件），
  而且 **cubism 根本不画它们**（P-324 的已知范围），所以在真 Live2D 上即使验了也看不到。
- **画布像素仍未被断言**：`data-emotion` 是 `faceShape(state)` 的返回值。**这一条从 P-325 起就
  没变，我也没有在这片里改善它。**
- **`e2e_appearance` 又长了 5 个离线回合**（现在共 8 个回合）。整条旅程仍在上限内，但**它正在
  变成一条慢旅程**——如果以后再加情绪方向，应当考虑拆成独立 journey 而不是继续堆。
- **仍然没有验「用户固定后心情不再改脸」**：`presentation.set` 在生产里没有入口（`AppearanceSettings`
  的注释说得很清楚：「reset is a **recovery**, not a style」），所以那条规则对用户不可达，
  端到端验它等于验一条没有用户会走的路。
- **无真机**：headless Chromium。