---
feature: native-float-measured
status: 已实现并真机复测（P-35）
updated: 2026-07-20
---

# P-06 的原生那一半：第一次有真机读数（2026-07-20）

## 1. 为什么这一片做这个

P-06（浮窗）从打包那天起就分两半：**应用层**（浮窗这个界面）在 P-26 有真读数，
**原生层**（无边框、置顶、点击穿透、拖动）一直挂着「需要真机」。

而这台机器**就是**真机：Windows 11 + 打包后的 exe + 用户的真实桌面。所以「需要真机」
不是外部条件，是一个**没人去量**的借口。这一片去量了，并且**量出一个真缺陷**。

## 2. 怎么量的（可复现）

新脚本：

- scripts/native_float_probe.ps1 —— 启动打包后的 Sora.exe（**自己的数据根**，不碰
  用户的 %LOCALAPPDATA%\Sora），用 Win32 枚举**它自己的**顶层窗口，读每个窗口的
  WS_STYLE / WS_EXSTYLE / 尺寸 / 可见性；然后**只截浮窗自己那块矩形**（不截整屏）。
- scripts/native_float_toggle.mjs —— 让浮窗**从应用自己的网页里**出来：WebView2 的
  DevTools 协议（WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS）→ 在页面里调 Tauri 命令
  toggle_float_window。不用鼠标、不用向导、不用合成点击。

「像无边框」不是读数；**读数是扩展样式那一位**。

## 3. 量到的（修之前）

| 窗口 | 尺寸 | EXSTYLE | 读到的 |
| --- | --- | --- | --- |
| 浮窗（标题「早空」） | 380×600 | 0x00040118 | TOPMOST ✓、**APPWINDOW（占任务栏位置）** ✗、无 TOOLWINDOW |
| 主窗（标题「早空 Sora」） | 1115×797 | 0x00040110 | APPWINDOW ✓（主窗本来就该在任务栏） |

像素侧：顶部**没有标题栏**（第一行是应用自己的内容），右边空处**透出桌面** → 配置里的
decorations:false 与 transparent:true **生效**了。

状态机侧：toggle_float_window 之后主窗隐藏、浮窗可见 ✓（body surface 的切换在真机上
成立）。

**结论：alwaysOnTop / decorations / transparent 三项生效；skipTaskbar 没生效**——
桌面伴侣在任务栏上留了一个按钮，而 tauri.conf.json 明确写了 skipTaskbar: true。
**配置与平台不一致，而且此前没有任何读数发现它。**

## 4. 修法（并且把「读回来核对」写成纪律）

第一次修法是调 Tauri 的 set_skip_taskbar(true)。**读回时发现它一点用都没有**：扩展样式
仍是 0x40118。Tauri 没有 skip-taskbar 的 getter（与鼠标穿透一样），所以唯一诚实的核对
就是**直接读扩展样式**——读出来才发现「我们要求过」不等于「它发生了」。

于是改成**自己动那两位**（Windows 认 WS_EX_TOOLWINDOW、不认 WS_EX_APPWINDOW），并继续
读回核对。

第二处真相：浮窗**显示之后**，平台会按默认把那两位算回来（显示前 ex=0x198，显示后
ex=0x40118）。所以「不进任务栏」必须在**显示之后**和**置顶之后**各按一次——浮窗的两个
原生特征（常驻置顶、不占任务栏）必须**一起**成立。这两处都如实记进日志，不悄悄咽掉；
但它们**不让 show 失败**：窗口已经可见了，任务栏上多一个按钮是外观问题，不是「窗口没
出来」。

## 5. 修之后的真机读数

    浮窗（启动时隐藏）：EXSTYLE 0x00000198  TOPMOST + TOOLWINDOW(no taskbar) ✓
    浮窗（显示之后）：  EXSTYLE 0x00000198  TOPMOST + TOOLWINDOW(no taskbar) ✓
    主窗：              EXSTYLE 0x00040110  APPWINDOW(in taskbar) ✓（它本来就该在）

**P-06 原生层：置顶 ✓、不进任务栏 ✓、尺寸 380×600 ✓、无标题栏 ✓（像素）、透明 ✓（像素）、
body 切换 ✓。**

## 6. 门禁

- cargo test **57 passed**（+2 项源码形状断言：setup 必须调它、helper 必须读回扩展样式）。
- 真机复测：scripts/native_float_probe.ps1（上面的读数就是它出的）。

## 7. 边界（这次**没有**证明的）

- **拖动**没有量：拖动是窗口层的交互，扩展样式读数量不到。
- **点击穿透**只在「浮窗为主且开启该模式」时才是 WS_EX_TRANSPARENT；这次读到的是**未开启**
  的状态（符合代码里的模式规则），**没有**实测开启后的那一档。
- 这次量的是**这台机器**（Windows 11、单一显示器、当前 DPI）；**干净机、其他缩放、多屏
  都没测**。
- 画面只做了**像素级**检查（有没有标题栏、是否透出桌面），**没有做艺术验收**——浮窗长
  什么样仍然是产品/你的判断，不是机器的读数。
- 截图只截浮窗自己的矩形，**不截整屏**。

## 8. 来源

- 路线图：docs/spec/sora-overall-plan.md §11.8 增量（2026-07-20）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-35
- 交接：docs/compose/spec/handoff-20260922-perf-polish.md §6.230
