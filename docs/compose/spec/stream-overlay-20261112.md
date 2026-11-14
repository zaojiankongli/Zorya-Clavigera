# R6b：推流叠加层（2026-11-12）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R6）、
  `docs/compose/spec/presentation-vocabulary-20261112.md`（R6a 的词表）。

## 1. 它是什么

一扇单独的窗口，只有她的形象：没有对话、没有按钮、没有背景。直播软件抓这一扇窗，
叠在别的画面上就是推流里的角色层。

```
overlay.html           透明底的空页面，只挂 /src/overlay.ts
src/overlay.ts         入口：createApp(StreamOverlay)
src/StreamOverlay.vue  只渲染 AvatarStage，等连上时给一行提示
src/stream/overlayWindow.ts  窗口怎么开：Tauri 里开独立窗口，浏览器里开弹窗
```

叠图层与主窗共用同一份 `presentation` 状态（两边都从 Core 的 `presentation.state`
事件来），所以表情与口型跟主窗一致。

## 2. 两条窗口路径

| 环境 | 打开方式 |
|---|---|
| Tauri | `WebviewWindow`：透明、无边框、置顶、900×700；已存在就聚焦，不重复开 |
| 浏览器开发 | `window.open("overlay.html", "stream-overlay", ...)` |

判定只看 `window.__TAURI_INTERNALS__` 在不在。两条路径打开的是同一个页面，所以
直播软件抓哪一个都一样。

主窗标题栏一个「推流层」按钮（`data-testid="open-stream-overlay"`）是唯一入口。
打开失败会落进主窗的错误横幅，不静默。

## 3. 为什么不是一个新的 Tauri 窗口声明

`tauri.conf.json` 里预先声明窗口，意味着每次启动都创建它，用户不想推流时也多一扇
窗；运行期创建窗口（`WebviewWindow`）按需求开、按需关，更贴近推流这个动作。
窗口属性（透明、置顶、无边框）在创建时给。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_stream_overlay.py` →
  **6 passed**。覆盖：`overlay.html` 挂的是 `/src/overlay.ts` 且透明底；
  `vite.config.ts` 有 `overlay` 打包入口；`StreamOverlay.vue` 只渲染 `AvatarStage`
  且不含任何对话界面（`ChatPane` / `composer` / `send-button` 一个都不许出现）；
  主窗有按钮且调用 `openOverlayWindow`；opener 两条路径都在；node 行为检查
  认出 `__TAURI_INTERNALS__` 并打印 `STREAM_OVERLAY_OK`。
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`，打包产物从 26 个
  bundle 变成 **29** 个（多出叠图层入口与它的分块）。
- `uv run ruff check ../tests/test_stream_overlay.py` → `All checks passed!`

## 5. 代码审查

`overlayWindow.ts` 走完一轮 `ocr scan`（session `a3f9d06c`，5 条，全部核验为真并修复）：

1. **[高] 创建窗口的 Promise 没有等待上限。** `tauri://created` 与 `tauri://error` 只要
   有一个没送达，Promise 永远挂着，主窗既不显示错误也不开窗。加 8 秒上限。
2. **[中] 浏览器路径不检查 `window.open` 的返回值。** 弹窗被拦截时返回 `null`，
   这里当作成功。改为判空并抛出可读错误。
3. **[中] 连点两次会撞重复标签。** 第二次 `new WebviewWindow` 因标签已存在抛错，
   而窗口其实已经开了。模块级缓存一个创建中的 Promise，复用同一次创建。
4. **[中] 只导出「打开」没有「关闭」。** 无边框且置顶的窗口只能靠退出应用收掉。
   补 `closeOverlayWindow()`，主窗按钮改为开关（`toggleOverlayWindow`）。
5. **[低] `String(event.payload)` 得到 `[object Object]`。** 改为字符串直取、
   其余先 `JSON.stringify`。

回归断言写进 `tests/test_stream_overlay.py`：超时、弹窗判空、创建中的 Promise、
关闭与开关两个导出。

## 6. 诚实清单

- **没有在真实 Tauri 里跑过**：`WebviewWindow` 的透明与置顶只有类型检查与构建，
  没有启动过装了壳的应用；浏览器路径也没有用 Playwright 抓过一次像素。
- **没有推流协议**：叠图层只是「给直播软件抓的窗口」，没有 RTMP/WHIP 推送，也没有
  场景切换与叠加层开关的持久化。
- **没有独立的状态源**：叠图层复用主窗的 `useCompanion`，因此它自己也会建立一条
  到 Core 的连接；两扇窗同时在线时的登录态与重连行为没有专门测过。
- **没有口型改动**：口型沿用 `speak.ts` 的分析器与 `appearance.e2e.mjs` 的 E8 读数。
