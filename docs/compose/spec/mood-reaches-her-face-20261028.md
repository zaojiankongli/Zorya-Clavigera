---
feature: 第一次端到端验证「心情变了，脸也变」——三段带情绪词的话把她逗笑
status: done（含真实负对照）；这是 P-317/P-324 那条链第一次被端到端证明
updated: 2026-10-28
---

# P-325 三回合之后，她的脸真的笑了

## 1. 这条边界我连写了三轮

P-317（心情驱动表情）的边界：

> **没有真机目视**：我验证的是 IPC 载荷里的 `emotion` 字段，**没有看那 56px 的头像真的变了脸**。

P-318 复查了 Core 侧（真实情绪库），P-324 收成了一条规则——但**「心情变了 → 壳收到 → 头像变了」
这条链从未被端到端证明过**。三轮都在边界里写着它没验。

## 2. 为什么以前不能验，这次能

我一直以为要在 e2e 里移动心情，需要 Provider 或一个测试专用的设置命令。**两个都错。**

`cognition/emotion.py:386` 的 `record_user_affect_statement_on`：

```python
"""Rule-based appraisal of explicit user affect words only."""
_POS = re.compile(r"(?:开心|高兴|喜欢|太好了|不错|舒服|满意)")
_NEG = re.compile(r"(?:难过|伤心|生气|讨厌|烦|失望|累|疼)")
```

**纯正则，不需要 Provider。** 而 `runs.py` 在两条 owner 写入路径上都会调它
（`:2689` committer 路径、`:2886` fallback），两条都会 `_emit("emotion.updated", …)`。

## 3. 需要三回合，不是一回合（这是读数，不是凑数）

心情是 EMA（`alpha = 0.25`），smile 的阈值是 `valence >= 0.35`：

```
第 1 回合: 0.7 * 0.25                        = 0.175   neutral
第 2 回合: 0.175 + (0.7-0.175)*0.25          = 0.306   neutral
第 3 回合: 0.306 + (0.7-0.306)*0.25          = 0.405   smile   <- 跨过阈值
```

**三条「今天特别开心」是量出来的最小回合数**，不是随便写的 3。

## 4. 观测点：`data-emotion`

`AvatarStage.vue` 的元素本来就有 `:data-ready`（既有测试钩子），加了一个同形的：

```html
<div class="avatar-stage" :data-ready="!loading && !error" :data-emotion="faceShape(state)">
```

**它报的是「渲染器被告知了什么」，不是画布像素。** 这一点写进了注释——像素断言需要真的 Live2D
模型且 GPU 不稳定，这正是同一条旅程里 lip 检查选择「钉住下单源码」而不是「比对帧」的原因。

## 5. 断言

放在 `appearance.e2e.mjs` 末尾（那里 `.avatar-stage[data-ready="true"]` 已经在跑，且多余的聊天
回合不影响后续步骤）：

```js
assert.equal(await stageEmotion(), "neutral", "a fresh mood must not invent a face");
for (let turn = 1; turn <= 3; turn += 1) { ... 发一句带「开心」的话，等回合结束 ... }
await page.waitForFunction(() => stage.getAttribute('data-emotion') === 'smile', ...);
```

第一句断言也重要：**新鲜的心情不能臆造一张脸**（P-317 里那条「无心情不臆造」的端到端版本）。

```
PASS her mood reaches her face: three fond turns turn it into a smile
APPEARANCE_UI_E2E_OK
```

## 6. 负对照：把壳的接线拆掉

P-317 加的那行是 `emotion.updated` → `request("presentation.get")`。把它注掉：

```
page.waitForFunction: Timeout 20000ms exceeded.
APPEARANCE_E2E_FAILED
```

**失败点正好落在我的 `waitForFunction` 上**——说明这条断言测的确实是「Core 的 `emotion.updated`
广播让壳重新取了呈现状态」这条接线，而不是别的东西碰巧为真。

恢复后重新 `PASS` + `APPEARANCE_UI_E2E_OK`。

## 7. 边界

- **只验了 `smile` 一个方向**：三回合把她逗笑。**没有验难过**（要三回合负向词），也没有验
  `surprised` / `thinking`（阈值更高、需要更多回合）。
- **只验了壳的接线，不含渲染**：`data-emotion` 是 `faceShape(state)` 的返回值。
  **画布像素仍然没有被断言过**——cubism 需要真模型、stub 需要像素比对，两者都还没做。
- **没有验「用户固定后心情不再改脸」的端到端版本**：那需要 `presentation.set`，
  而 `soraTestRpc` 的 shim 只在 `inner-space.e2e.mjs` 里内联了（约 25 行），复制的代价大于收益；
  **这条规则只有单元测试**（P-317 的第二支）。
- **`e2e_appearance` 变长了**：多了 3 个离线回合。实测整条旅程仍在 `perf_all` 的期限内。
- **无真机**：headless Chromium，不是 Tauri 窗口。