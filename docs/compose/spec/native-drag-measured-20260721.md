---
feature: native-drag-measured
status: 已实现并真机复测（P-59）
updated: 2026-07-21
---

# P-59：「窗口跟不跟手」——把猜测换成量出来的读数

## 1. 那一格挂了很久，理由却是一个猜测

P-06 的原生层读数里，**唯一**一格没量到的是「窗口跟不跟手」。理由写的是：「Tauri 走 Win32
模态拖动循环，**只跟随物理鼠标**，程序化移光标会被系统忽略」。

那句话是**推断**，不是读数。

## 2. 这一片量了什么

自检（scripts/native_selfcheck.py）现在**读**这一格：

- 拖动前后**窗口自己的矩形**（GetWindowRect）；
- 拖动前后**光标的位置**（GetCursorPos）；
- 拖动的移动改成**注入的鼠标 MOVE 事件**（SendInput + MOUSEEVENTF_MOVE|ABSOLUTE），
  **不是** SetCursorPos——前者才进输入队列，和真鼠标一样；
- 另外**由探针自己**发**平台那条消息**（tao 用的同一条：ReleaseCapture +
  PostMessage(WM_NCLBUTTONDOWN, HTCAPTION)），绕开应用自己的路径，直接问平台。

## 3. 量到的

    DRAG_DIAGNOSTIC window_follows=(114,114)->(114,114) cursor=(982,950)->(247,207) followed=False
    DRAG_DIAGNOSTIC platform_caption_drag=(114,114)->(114,114) (the platform's own message, posted the way tao posts it)

- **光标真的动了** ✓：从 (982,950) 移到 (247,207)——正是拖动柄 +120/+80 ✓；
- **页面真的收到了指针事件** ✓（pointerdown，isTrusted=true ✓）；
- **平台真的接受了拖动请求** ✓（start_dragging 返回 ok ✓）；
- **窗口没有跟** ✗；
- **连平台自己那条消息也一样不跟** ✗。

⇒ 原来的说法要改：**不是「程序化移光标会被系统忽略」**（光标明明动了 ✓），而是
**合成的移动事件驱动不了 Windows 的标题拖动循环**——连平台自己那条消息也一样。

## 4. 这一片改了什么、没改什么

- **改了**：自检把这一格**量出来**并写进日志（两行 DRAG_DIAGNOSTIC），日志里那句 NOTE 也换成
  量出来的话。
- **没改**：这一格是**诊断行，不是检查项** ✓——合成输入量不到它，就不能拿它当门禁；而把它
  写成 FAIL 会是对产品的**假警报**。检查项仍然是 16 项，全过 ✓。
- **没改**：浮窗的拖动**代码**一行没动（这一片是量，不是修）。

## 5. 边界

- 这一格**仍然要人用手拖一次**（真鼠标）✓——现在这个「要人」有了量出来的理由，而不是一句猜测。
- 这一片**没有**证明浮窗拖得动（也**没有**证明它拖不动）：合成输入到不了那个循环里。
- 应用自己的路径**验到了**：拖动请求**到达了平台**（ok ✓）——差的是「循环跟不跟」这一段。
- 探针自己发的那条平台消息**绕开了应用**：它证明的是「平台的循环对合成移动不响应」，**不是**
  「应用的路径错了」。

## 6. 来源

- 路线图：docs/spec/sora-overall-plan.md §11.8 增量
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-59
- 交接：docs/compose/spec/handoff-20260922-perf-polish.md §6.174
