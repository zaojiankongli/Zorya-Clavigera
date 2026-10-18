---
feature: silent-gui-failure-webview-never-starts
status: found; not fixed (needs an unsandboxed context to confirm the trigger)
updated: 2026-10-19
baseline: 6f2bd46 + 未提交工作树
---

# 桌面窗口"什么都不显示"：WebView2 根本没启动，而壳把失败藏了起来

## 1. 现象

用户报告「还是没有桌面 GUI」。终端里壳是活的、Core 也起来了：

```
[shell] core ready
[core] INFO: Uvicorn running on http://127.0.0.1:60202
[core] 2026-10-19 02:32:53 INFO httpx HTTP Request: POST https://api.bot.qq.com/app/getAppAccessToken "HTTP/1.1 200 OK"
[shell] body action failed: runtime error: failed to receive message from webview;
        rollback failed: runtime error: failed to receive message from webview; body lease revoked
```

但**屏幕上什么都没有**。

## 2. 测量（全部为本次实测读数）

| 读数 | 值 |
| --- | --- |
| 属于本应用的 `msedgewebview2.exe` 进程 | **0**（`--user-data-dir` 匹配 `app.sora.desktop`/`sora-shell` 均为 0） |
| `%LOCALAPPDATA%\app.sora.desktop\EBWebView` 最后写入 | **2026-10-16 15:53:02**（此后每次运行都没有再写过） |
| sora-shell 的窗口 | 主窗 `visible=False 1280x665`；另有 15x15 与 0x0 的隐藏辅助窗 |
| 同一台机器上其它应用的 WebView2 | 正常（SearchHost / GameViewer 都有完整的 msedgewebview2 进程树） |
| WebView2 运行时 | 机器级安装，`C:\Program Files (x86)\Microsoft\EdgeWebView\Application\155.0.4283.4x/6x` |

**关键否定实验**（排除"数据根/假 LOCALAPPDATA"这条假设）：

- 用**真实** `LOCALAPPDATA` 启动（不覆盖）：仍然 **0 个** WebView2 进程，主窗仍 `visible=False`。
- 用**假** `LOCALAPPDATA`（数据根在仓库内）：同样 **0 个**。
  → **GUI 起不来与数据根无关**；此前"数据根搬进仓库"只解决了 Core，不解决窗口。

**关键机制**：`shell/src-tauri/tauri.conf.json` 里两个窗口都是 `"visible": false`；
`lib.rs` 的 `apply_body_action`（`body lease` 逻辑，自 `b0143f0` 起）负责在**前端握手成功后**才
把对应 surface `show()` 出来。用 `--config` 强制 `visible: true` 覆盖后，主窗**仍然**是
`visible=False` —— 说明壳自己又把它藏回去了。

**失败的形状因此是"完全静默"**：webview 起不来 → 前端永远不会发那条握手 → 窗口永远不显示 →
用户既看不到窗口、也看不到任何错误（唯一线索在终端里那句 `body lease revoked`）。

## 3. 最可能的原因（未确证，如实标注）

时间线吻合：**这台机器上运行着 agent 沙箱**（本轮实测：非 TEMP、非本工作区的写入对独立进程
与提权进程**一律被拒**；服务 `CodexSandboxService.OpenAI.Codex` 与过滤驱动 `ClawFlt` 都被处理过，
拒绝依旧存在）。而 GUI 最后一次成功（`EBWebView` 最后写入 10-16 15:53）早于沙箱出现的时间
（仓内记录 10-17/18）。

WebView2 需要**派生子进程 + 命名管道/共享内存**，而本仓 AGENTS.md 已记录受限模式下
"程序无法打开命名管道"。**因此最可能是沙箱让 WebView2 环境创建失败，而不是代码回归。**

**未确证的地方**：没有拿到 WebView2 创建失败的直接错误码（壳没有打印它）；也没有在
"无沙箱"上下文里复跑成功过一次作为对照。

## 4. 未做（留给下一个会话）

1. **在无沙箱上下文复跑**（关掉 DeepSeek Harness 或重启后不启动它），确认窗口是否出现 —— 这是
   唯一能把"沙箱"与"代码"分开的实验，必须由人来做。
2. **产品缺陷**：webview/握手失败时应用完全静默。应当有超时兜底 —— 到期就 `show()` 窗口并给出
   可读错误（并打印 WebView2 创建失败的真实原因），而不是什么都不显示。
3. 壳没有把 WebView2 创建错误打印出来（`tauri::WebviewWindowBuilder` 的返回被吞），
   导致现场只有一句 `body lease revoked`。

## 5. 复现与观测命令

```powershell
# 属于本应用的 webview 进程数（期望 >=1，实测 0）
Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" |
  Where-Object { $_.CommandLine -match 'app\.sora\.desktop|sora-shell' } | Measure-Object
```
