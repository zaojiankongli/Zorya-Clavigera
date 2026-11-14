# 前端首屏瘦身切片 — 验证记录（2026-10-19）

- 切片：Live2D / 异步面板 / 流式 watch 的按需化与首屏瘦身
- 角色：verifier（独立验证），实现由 lead 完成
- 任务：`task-3`（依赖 `task-2`）
- 唯一写入文件：本文件（未修改 `shell/src` 下任何文件）
- 环境：Windows，Node（仓库外 `D:\nodejs\node.exe`），pnpm，Playwright 1.62.0 + 无头 Chromium，vite 8.3.0

---

## 0. 结论

| # | 验证项 | 结论 |
|---|---|---|
| V1 | `cd shell && pnpm build` | **通过**：退出码 0，`vue-tsc --noEmit` 无报错，1996 modules，904 ms |
| V2 | `dist/index.html` + `dist/float.html` 首屏无 live2d/cubism chunk | **通过**（断言成立；见 §3.1） |
| V2b | 首屏 JS+CSS 字节/gzip（与 HEAD 复现基线对比） | **通过**：首屏 JS+CSS 191,201 → 59,420 B gzip（**−68.9%**） |
| V3a | 默认插画外观首屏不请求 live2d/cubism | **通过**：请求 0 次 |
| V3b | 头像挂载后才请求 live2d chunk | **通过**：`cubismCore → core → cubismRenderer → live2d`，均晚于 main 响应 |
| V3c | `canvas[aria-label="早空 Live2D 形象"]` 的 `dataset.frame` 真在增长 | **通过**：首 1 s 窗口 Δ3；预热后 21–23 fps |
| V3d | console error/warning + pageerror | **部分通过**：pageerror 0、requestfailed 0；console 有 4 条 SwiftShader `GL Driver Message` 警告（环境噪声，见 §4.4） |
| V4 | 点开侧栏「设置」「项目」，异步面板真实渲染 | **通过**：5 个分类按钮 + 外观面板 + 项目面板全部渲染（附截图） |
| V5 | core 404 负对照 | **通过**：主窗照常渲染，只有头像降级为错误文案 + 重试按钮，pageerror 0 |
| V6 | `node e2e/ui.e2e.mjs` | **通过**：11 PASS，`UI_E2E_OK`，退出码 0 |
| V7 | `node e2e/appearance.e2e.mjs` | **通过**：11 PASS，`APPEARANCE_UI_E2E_OK`，退出码 0 |

失败项：**运行时探针的「console error/warning 全列为空」没有 100% 成立**（4 条软渲染 GL 警告，见 §4.4）。其余读数全部为真实测量值，无编造。

---

## 1. 修订绑定（验证绑在哪一份代码上）

工作区在本次验证期间**有其他写入者**：会话开始时 HEAD 是 `fffc4fd`，GO 时已经是 `6f2bd46`（vault 转换链 / 错误文案等主题的提交）。本片只对 lead 冻结的工作树负责。

- HEAD（验证期间未变）：`6f2bd46c9b9092d787897eb1dc9f5be04800f15f`
- 冻结时与验证结束后的 hash **完全一致**（说明测量窗口内这 10 个文件没有再被改动）：

| 文件（工作树） | SHA-256 前 16 位 |
|---|---|
| shell/src/components/AvatarStage.vue | `cf85bd50ead32ffb` |
| shell/src/avatar/cubismCore.ts（新） | `8b597cf4cedd02fe` |
| shell/src/avatar/cubismRenderer.ts | `d0250c9b3c12746c` |
| shell/index.html | `16f9afd7afb4df3e` |
| shell/float.html | `a66243560042cfe0` |
| shell/vite.config.ts | `a279d215c10b2ffe` |
| shell/src/App.vue | `969d61768965b7f4` |
| shell/src/components/ChatPane.vue | `9748d6bd45239d84` |
| shell/src/composables/useCompanion.ts | `d1d4dba7e8874880` |
| shell/src/components/RecentActivityCard.vue | `d4058ac912bed254` |

验证期间 `git status --porcelain -- shell`：

```text
 M shell/float.html
 M shell/index.html
 M shell/src/App.vue
 M shell/src/avatar/cubismRenderer.ts
 M shell/src/components/AvatarStage.vue
 M shell/src/components/ChannelsPanel.vue        <- 非本片（另一写入者）
 M shell/src/components/ChatPane.vue
 M shell/src/components/RecentActivityCard.vue
 M shell/src/composables/useCompanion.ts
 M shell/vite.config.ts
?? shell/src/avatar/cubismCore.ts
?? shell/src/lib/                                <- 非本片（coreErrorText/gatewayErrorText）
```

**注意**：`useCompanion.ts` 的 `git diff` 同时包含本片的性能改动（`nextSpeakableId` / `syncActiveRun` 倒序 / `messageById`）与**另一写入者**的核心错误文案改动（`describeCoreError`，依赖未跟踪的 `shell/src/lib/coreErrorText.ts`）。本文件只对性能相关 hunk 负责。

### 测量卫生

所有脚本、日志、截图都写在仓库外 `C:\Windows\Temp\sora-verify-20261019\`；仓库内只新增本文件。首次构建时误把日志写进了 `shell/dist-build-log.txt`，已移出仓库（`git status` 里不再出现）。所有 preview / e2e 进程用完即以 `taskkill /PID <pid> /T /F` 杀整棵进程树。

---

## 2. V1 构建（原始输出）

命令：`cd shell && pnpm build`（= `pnpm cubism:build && vue-tsc --noEmit && vite build`）

- `cubism:build`（`tsc -p vendor/cubism/tsconfig.json`）：退出 0，无输出
- `vue-tsc --noEmit`：**无任何类型错误**（有错误则不会走到 vite build）
- `vite build`：退出码 **0**，`✓ 1996 modules transformed`，`✓ built in 904ms`
- PowerShell 在 stderr 上回显了 pnpm 脚本原文（`$ pnpm cubism:build && vue-tsc ...`）并包成 `NativeCommandError`，这是 pwsh 包装外部命令的常见噪声，**不是构建失败**（真实退出码 0）。

```text
dist/float.html                                      1.32 kB │ gzip:  0.68 kB
dist/index.html                                      1.34 kB │ gzip:  0.69 kB
dist/assets/AudioSettings-B0sxhPYu.css               0.11 kB │ gzip:  0.11 kB
dist/assets/ProviderConfig-BetzrIb4.css              0.69 kB │ gzip:  0.30 kB
dist/assets/SettingsPanel-Dujc0oAa.css               1.18 kB │ gzip:  0.49 kB
dist/assets/ChannelsPanel-C32NVxLO.css               1.35 kB │ gzip:  0.49 kB
dist/assets/InitiativesPanel-Cf-tQZQq.css            1.61 kB │ gzip:  0.57 kB
dist/assets/float-7nIwna6p.css                       1.94 kB │ gzip:  0.79 kB
dist/assets/VaultPanel-DyyIWPCX.css                  2.01 kB │ gzip:  0.61 kB
dist/assets/SkillsPanel-BIfQleOj.css                 2.17 kB │ gzip:  0.62 kB
dist/assets/CoPresencePanel-BYElWaPb.css             2.50 kB │ gzip:  0.76 kB
dist/assets/AutonomyPanel-CtCYPoEI.css               2.77 kB │ gzip:  0.72 kB
dist/assets/AppearanceSettings-CGZyBVcM.css          5.30 kB │ gzip:  1.49 kB
dist/assets/ProjectPanel-Dk5x96SI.css                6.97 kB │ gzip:  1.56 kB
dist/assets/theme-DOWUbgMy.css                      10.11 kB │ gzip:  2.65 kB
dist/assets/main-Byd4pCA7.css                       17.88 kB │ gzip:  3.85 kB
dist/assets/play-CvNrAMmG.js                         0.21 kB │ gzip:  0.19 kB
dist/assets/circle-check-PYMww1u8.js                 0.23 kB │ gzip:  0.20 kB
dist/assets/cubismCore-DxIbAhTH.js                   0.31 kB │ gzip:  0.26 kB
dist/assets/shield-check-DuK7gzk6.js                 0.34 kB │ gzip:  0.26 kB
dist/assets/refresh-cw-C-JbBsc-.js                   0.34 kB │ gzip:  0.24 kB
dist/assets/createLucideIcon-BMWlKGpU.js             2.53 kB │ gzip:  1.27 kB
dist/assets/InitiativesPanel-BVmriYqz.js             2.65 kB │ gzip:  1.39 kB
dist/assets/SkillsPanel-D0o2vMkT.js                  4.43 kB │ gzip:  1.93 kB
dist/assets/AppearanceSettings-DLB9DHp0.js           6.28 kB │ gzip:  2.08 kB
dist/assets/AudioSettings-B40p1RGB.js                6.37 kB │ gzip:  2.31 kB
dist/assets/VaultPanel-DFzfIk5H.js                   6.44 kB │ gzip:  2.78 kB
dist/assets/cubismRenderer-DPdnv13s.js               6.49 kB │ gzip:  2.85 kB
dist/assets/ChannelsPanel-xujcy0aV.js                6.59 kB │ gzip:  3.34 kB
dist/assets/AutonomyPanel-D-d1lanx.js                8.27 kB │ gzip:  3.58 kB
dist/assets/CoPresencePanel-C1-aLoch.js              8.28 kB │ gzip:  3.31 kB
dist/assets/ProviderConfig-CG4xgrcJ.js              10.65 kB │ gzip:  4.00 kB
dist/assets/SettingsPanel-Bp7sSnZD.js               12.92 kB │ gzip:  5.08 kB
dist/assets/ProjectPanel-CSCdGlNm.js                15.00 kB │ gzip:  5.65 kB
dist/assets/float-C8yEmP7a.js                       17.51 kB │ gzip:  5.05 kB
dist/assets/main-DrD6auFH.js                        34.57 kB │ gzip: 12.65 kB
dist/assets/theme-DQ-Gfs0f.js                       41.07 kB │ gzip: 16.73 kB
dist/assets/_plugin-vue_export-helper-DBoP2dly.js   57.77 kB │ gzip: 22.75 kB
dist/assets/live2d--g5tzLs0.js                     188.76 kB │ gzip: 37.83 kB

✓ built in 904ms
```

与 lead 报告的口径差异：lead 写 main 34.51 / theme 40.87 kB，我实读 main **34,576 B**、theme **41,079 B**（+66 / +209 B，来自 `cubismCore.ts` 的动态 loader 与其注释）；其余 chunk 完全一致。

---

## 3. V2 首屏资源（以 `dist/*.html` 实际引用为准）

### 3.1 断言

对 `dist/index.html` 与 `dist/float.html` 的全部 `<script src>`、`<link rel=modulepreload>`、`<link rel=stylesheet>`：

- `assets/live2d-*.js`：**0 处** ✅
- `assets/cubismRenderer-*.js`：**0 处** ✅
- `assets/cubismCore-*.js`：**0 处** ✅
- `vendor/cubism/live2dcubismcore.min.js`（老版的同步 `<script>`）：**0 处** ✅（上一轮实测它还在，是本轮被删掉的）
- 每个 HTML 的 `<script>` 只剩 1 个 `type="module"` 入口（index / float），没有任何 classic script

`dist/index.html` 实测原文（节选，`<body>` 里只剩注释）：

```html
<script type="module" crossorigin src="/assets/main-DrD6auFH.js"></script>
<link rel="modulepreload" crossorigin href="/assets/_plugin-vue_export-helper-DBoP2dly.js">
<link rel="modulepreload" crossorigin href="/assets/createLucideIcon-BMWlKGpU.js">
<link rel="modulepreload" crossorigin href="/assets/theme-DQ-Gfs0f.js">
<link rel="stylesheet" crossorigin href="/assets/theme-DOWUbgMy.css">
<link rel="stylesheet" crossorigin href="/assets/main-Byd4pCA7.css">
...
<body>
  <div id="app"></div>
  <!-- Live2D Cubism Core is deliberately NOT loaded here. ... -->
</body>
```

### 3.2 字节与 gzip（gzip 用 node `zlib.gzipSync(level:9)` 自己算，不抄 vite 数字）

**改动后（工作树冻结版）— `index.html`**

| 类别 | 文件 | bytes | gzip |
|---|---|---|---|
| script | assets/main-DrD6auFH.js | 34,576 | 12,587 |
| modulepreload | assets/_plugin-vue_export-helper-DBoP2dly.js | 57,771 | 22,473 |
| modulepreload | assets/createLucideIcon-BMWlKGpU.js | 2,537 | 1,269 |
| modulepreload | assets/theme-DQ-Gfs0f.js | 41,079 | 16,634 |
| **JS 小计（4 项）** | | **135,963** | **52,963** |
| stylesheet | assets/theme-DOWUbgMy.css | 10,119 | 2,642 |
| stylesheet | assets/main-Byd4pCA7.css | 17,885 | 3,815 |
| **CSS 小计（2 项）** | | **28,004** | **6,457** |
| **首屏合计（6 请求）** | | **163,967** | **59,420** |

`index.html` 自身 1,347 B / gzip 691 B。

**改动前（从 HEAD `6f2bd46` 独立复现，不是抄 lead 的数字）**

复现方法：`git archive HEAD shell` → 解包到 `%TEMP%\sora-verify-20261019\baseline` → 用 NTFS junction 把 `shell/node_modules` 接进去 → `node node_modules/typescript/bin/tsc -p vendor/cubism/tsconfig.json`（退出 0）→ `node node_modules/vite/bin/vite.js build`（退出 0，`✓ 1992 modules transformed`，1.14 s）。**没有** 用 `git stash` 动共享工作树。

| 类别 | 文件 | bytes | gzip |
|---|---|---|---|
| script | assets/main-Bs2S-G_H.js | 116,842 | 37,262 |
| modulepreload | assets/theme-DM10lYCv.js | 292,052 | 77,321 |
| script | vendor/cubism/live2dcubismcore.min.js | 228,050 | 65,666 |
| **JS 小计（3 项）** | | **636,944** | **180,249** |
| stylesheet | assets/theme-CDOOn7C8.css | 10,119 | 2,643 |
| stylesheet | assets/main-DgzWUrE6.css | 44,590 | 8,309 |
| **CSS 小计（2 项）** | | **54,709** | **10,952** |
| **首屏合计（5 请求）** | | **691,653** | **191,201** |

> lead 给的基线（main 116.84 + theme 293.24）与我实测（116.84 + **292.05**）在同量级；但那份基线**漏掉了当时同样在首屏的 228,050 B cubism core 同步脚本**——它才是老首屏最大的一块。

### 3.3 首屏净变化

| | 改动前 | 改动后 | 变化 |
|---|---|---|---|
| 首屏 JS | 636,944 B / 180,249 gzip | 135,963 B / 52,963 gzip | **−500,981 B（−78.7%）/ −127,286 gzip（−70.6%）** |
| 首屏 CSS | 54,709 B / 10,952 gzip | 28,004 B / 6,457 gzip | −26,705 B（−48.8%）/ −4,495 gzip |
| 首屏合计 | 691,653 B / 191,201 gzip | 163,967 B / 59,420 gzip | **−527,686 B / −131,781 gzip（−68.9%）** |
| 请求数 | 5 | 6 | +1（分包多两个 preload） |

`float.html` 同步收益：首屏 JS 537,526 / 147,961 gzip → 118,903 / 45,404 gzip；CSS 12,062 / 3,431 → 12,062 / 3,430。

### 3.4 需要记录的一个缺口：`SettingsPanel` 仍然在首屏被拉取

App.vue:121 把 `SettingsPanel` 包在一个 `v-show` 的 `<div>` 里（注释解释了：多根组件上直接用 `v-show` 会在运行时告警且不生效，ui.e2e 把该告警当 page error）。`v-show` 不像 `v-if` 那样延迟创建组件，所以 **`defineAsyncComponent(SettingsPanel)` 在首次渲染时就被实例化、chunk 立即下载**。

运行时实测（§3.5 的 `illustration` 场景首屏请求清单）确认：`assets/SettingsPanel-Bp7sSnZD.js`（12,924 B / 5,056 gzip）与 `assets/SettingsPanel-Dujc0oAa.css`（1,187 B / 493 gzip）在**没有任何点击**的情况下被请求。也就是说 11 个异步面板里实际有 10 个是真按需，`SettingsPanel` 仍是首屏成本（约占首屏 JS+CSS 的 8.6%）。

这不是回归（改动前它也整体在 main 里），但「11 个点开才出现的面板」这个说法应收窄为「10 个 + SettingsPanel 因 `v-show` 而仍随首屏挂载」。

### 3.5 完整首屏请求清单（vite preview + Chromium，无任何点击）

默认外观（`portrait=illustration`）：

```text
document            /
script              assets/main-DrD6auFH.js
script              assets/_plugin-vue_export-helper-DBoP2dly.js
script              assets/createLucideIcon-BMWlKGpU.js
script              assets/theme-DQ-Gfs0f.js
stylesheet          assets/theme-DOWUbgMy.css
stylesheet          assets/main-Byd4pCA7.css
script              assets/SettingsPanel-Bp7sSnZD.js        <- 见 §3.4
stylesheet          assets/SettingsPanel-Dujc0oAa.css       <- 见 §3.4
image               themes/anna/iridescent-bow.svg
image               themes/anna/clover-sprig.svg
image               themes/anna/iridescent-ribbon.svg
image               themes/anna/iridescent-character.png   <- 869,376 B（见 §9.1）
image               themes/anna/sakura-parasol.svg
```

**live2d/cubism 相关请求：0 条。**

`portrait=live2d` 时，上述清单之后才追加（全部晚于 main 响应）：

```text
script   assets/cubismCore-DxIbAhTH.js          (317 B / 267 gzip)
script   vendor/cubism/live2dcubismcore.min.js  (228,042 B / 65,665 gzip)
script   assets/cubismRenderer-DPdnv13s.js      (6,498 B / 2,834 gzip)
script   assets/live2d--g5tzLs0.js              (188,761 B / 37,473 gzip)
fetch    live2d/dujiaoshou_4/dujiaoshou_4.model3.json
fetch    live2d/dujiaoshou_4/dujiaoshou_4.moc3                (429,378 B)
fetch    live2d/dujiaoshou_4/dujiaoshou_4.physics3.json
fetch    live2d/dujiaoshou_4/motions/idle.motion3.json
fetch    live2d/dujiaoshou_4/motions/login.motion3.json
fetch    live2d/dujiaoshou_4/motions/touch_head.motion3.json
fetch    live2d/dujiaoshou_4/textures/texture_00.png          (1,169,933 B)
fetch    vendor/cubism/shaders/*.vert|*.frag  ×12             (合计约 12 kB)
```

---

## 4. V3 运行时探针

工具：`vite preview`（临时空闲端口：53297 / 55822 / 53186，`--strictPort`，用完 `taskkill /T /F`）+ Playwright chromium `--enable-unsafe-swiftshader` + `page.addInitScript` 写 `localStorage["sora.appearance.v1"] = {"theme":"anna","scene":"iridescent","portrait":...}`。脚本在仓库外：`C:\Windows\Temp\sora-verify-20261019\probe.mjs`（+ probe2/probe3）。

### 4.1 (a) 首屏不请求 live2d —— 通过

`portrait=illustration`（默认）：整个加载窗口内匹配 `live2d-*.js | cubismRenderer-*.js | cubismCore-*.js | live2dcubismcore.min.js` 的请求 **0 条**，`canvas[aria-label="早空 Live2D 形象"]` 数量 0。

`portrait=live2d` 时的时序（probe1，单次导航的绝对毫秒时间戳，同一台机器时钟）：

| 事件 | 时间戳 |
|---|---|
| main 响应结束 | 1792342910408 |
| canvas 首次出现在 DOM（页面内 MutationObserver） | 1792342910544 |
| core script 请求 | 1792342910544 |
| live2d chunk 请求 | 1792342910566 |

`live2dRequest 晚于 mainResponseEnd = true`；live2d 请求比 canvas 出现晚 22 ms。结合 §3.1 的静态断言（HTML 里没有 `modulepreload` 它），可以确认 live2d 框架**不在首屏关键路径上**。

### 4.2 (b) 头像挂载后才请求 —— 通过（顺序与 lead 报告一致）

实测请求顺序：

```text
assets/cubismCore-DxIbAhTH.js
vendor/cubism/live2dcubismcore.min.js
assets/cubismRenderer-DPdnv13s.js
assets/live2d--g5tzLs0.js
```

即「loader 模块 → core 全局 → 框架 → 框架依赖的 live2d chunk」，与 `AvatarStage.mount()` 里 `await loadCubismCore()` 再 `await import("../avatar/cubismRenderer")` 的写法一致。`initiatorType` 全部是 `script`（动态 import），不是 `link`（preload）。

### 4.3 (c) 真的在渲染 —— 通过

`canvas[aria-label="早空 Live2D 形象"]` 的 `dataset.frame`（`cubismRenderer.ts:231` 每次 draw +1）：

| 采样窗口 | 起点 → 终点 | Δ | 说明 |
|---|---|---|---|
| canvas 出现后第 1 个 1 s | `null` → `3` | **3** | 模型资源仍在下载（1.17 MB 贴图等），刚起步 |
| 跳过 2 s 预热后 1 s | 48 → 71 | 23 | 稳态 |
| 跳过 4 s 后 1 s | 161 → 182 | 21 | 稳态 |
| 跳过 6 s 后 1 s | 314 → 337 | 23 | 稳态 |

- 要求「1 秒内至少增长 2」：**满足**（首个窗口 Δ3）。
- 稳态 **21–23 fps**，与 lead 报告（84 → 117，约 22 fps）一致；但注意 lead 的措辞「1.5 秒内 84 → 117」对应的是 33 帧 / 1.5 s ≈ 22 fps，量级相同。
- `.avatar-stage[data-ready]` 实测 `"true"`，`.avatar-feedback` 计数 0（没走到错误分支）。截图 `B-live2d.png` / `F-live2d-warm.png` 可肉眼确认形象已绘出。

### 4.4 (d) console / pageerror —— 部分通过

| 场景 | console error | console warning | pageerror | requestfailed |
|---|---|---|---|---|
| A 默认插画 | 0 | **0** | 0 | 0 |
| B live2d 头像 | 0 | **4** | 0 | 0 |
| C core 404 负对照 | 2（见 §5，由注入的 404 直接产生） | 0 | **0** | 2（`net::ERR_ABORTED`，同因） |

B 的 4 条警告全文（全部是同一句，第 4 条带 "no longer repeat"）：

```text
[.WebGL-0x29d400bd2a00]GL Driver Message (OpenGL, Performance, GL_CLOSE_PATH_NV, High): GPU stall due to ReadPixels
```

判定：这是 **SwiftShader 软渲染的环境噪声**，不是应用代码发的。旁证：A 场景用了同样的启动参数、同一次构建、同一台机器，console 完全为空（因为插画外观根本不碰 WebGL）；4 条警告全部带 `GL Driver Message` 前缀，且发生在模型绘制期间。因此「console error/warning 全列为空」这一条**严格口径下不成立**，如实记录，不据此判本次改动失败。

### 4.5 lead 关于 `--enable-unsafe-swiftshader` 的说法的偏差

lead 说「无头 Chromium 必须加 `--enable-unsafe-swiftshader`，否则 canvas 会走进『此设备暂时无法启用 WebGL』」。我在本机做了对照：**不加该参数**启动 Chromium 1.62.0 跑 `portrait=live2d`，结果 `dataset.frame = "38"`、`.avatar-feedback` 计数 0、canvas 正常出现，并且同样打出 4 条 GL Driver 警告。也就是说这台机器上无头 Chromium 默认就有可用的 WebGL 实现，该参数**不是必需**（加了也无害，其余所有探针都带它）。如实记录这条偏差，不当失败。

### 4.6 V4 侧栏「设置」「项目」—— 通过

同一次探针（B 场景）内点击：

| 断言 | 实测 |
|---|---|
| 侧栏 `aside.nav-rail nav button` 中匹配「设置」的数量 | 1（不是 0，规避了"静默匹配零元素"那个坑） |
| `.settings-tabs button` 数量 | **5** |
| 分类文案 | 外观与主题 / 模型与声音 / 隐私与保险库 / 她的自主推进 / 数据与工具 |
| `section.appearance-settings` 可见 | true |
| 外观面板标题 | 给日常，添一点虹彩 |
| 匹配「项目」的按钮数量 | 1 |
| `[data-testid="project-panel"]` 可见 | true |
| 项目面板 h1 | 一起做完的事 |
| `[data-testid="project-consent"]` 可见 | true |

期间 console 只增加了 §4.4 的 GL 警告，没有新增 error。截图：`C-settings-appearance.png`（外观面板与 5 个分类按钮完整渲染）、`D-projects.png`（项目面板 consent 行、筛选 tab、空态文案完整渲染）。

---

## 5. V5 负对照：core 脚本 404

注入方式：`page.route("**/vendor/cubism/live2dcubismcore.min.js", route => route.fulfill({status: 404}))`，外观 `portrait=live2d`。

| 断言 | 实测 |
|---|---|
| 主窗其余部分仍渲染 | `a.brand-mark` = true，`textarea.composer-input` = true |
| 头像区显示错误文案 | `.avatar-feedback` 存在，文案 `Error: Live2D 运行库加载失败` |
| 重试按钮 | `.avatar-feedback button[aria-label="重新加载形象"]` 计数 = 1 |
| 404 响应 | 2 条（首次 + 用户点重试） |
| 失败不被缓存 | core 请求数：重试前 1 → 重试后 **2** |
| 框架未被硬拉 | 被 block 期间只请求了 `cubismCore-DxIbAhTH.js`，`cubismRenderer/live2d` **没有**被请求（顺序保住了） |
| pageerror | **0** |

截图 `E-core-404.png`：整窗正常（导航、聊天面板、标题都在），只有形象区域是一行错误文案 + 一个刷新按钮。这与历史上「core 缺失 → 整窗 `Live2DCubismCore is not defined` 白屏/崩溃」相比，失败面从"整个窗口"收到了"一块头像"。

小瑕疵（不影响结论）：文案前面带着 `Error: ` 前缀，是 `error.value = String(e)` 把 JS Error 的 `name` 也显示出来了。用户可见，建议后续只显示 `e.message`。仅记录，未修改代码。

---

## 6. V6/V7 e2e（真实 Core + 真实 WS + 真实浏览器）

两条都是 `cd shell && node e2e/*.mjs`，退出码均为 **0**。

`node e2e/ui.e2e.mjs` —— **11 PASS**，末行标记 **`UI_E2E_OK`**：

```text
PASS  shell renders
PASS  websocket authed
PASS  onboarding wizard completes
PASS  chat round-trip (offline model)
PASS  settings: diag
PASS  settings: backup create + verify
PASS  settings: lineage identity
PASS  settings: vault panel reports database encryption
PASS  settings: conversion staged from the vault panel
PASS  settings: memory search responds
PASS  no page errors
UI_E2E_OK
```

`node e2e/appearance.e2e.mjs` —— **11 PASS**，末行标记 **`APPEARANCE_UI_E2E_OK`**：

```text
PASS onboarding and authenticated Core
PASS starters fill and focus, never send or overwrite a draft
PASS focus mode, scene selection and preference persistence
PASS theme switch and separated settings keep management features reachable
PASS cross-window appearance synchronization and malformed storage fallback
PASS 390px layout and mobile secondary navigation
PASS existing Live2D renderer mounts and remounts behind themed decorations
PASS lip envelope math: silence closed, sine opens, decay closes
PASS speaking lifecycle: rises with playback, falls when the queue drains
PASS lip merge rule pinned: playback and semantic levels combine with max
PASS reduced motion and no browser runtime errors
APPEARANCE_UI_E2E_OK
```

环境齐备，**没有跳过任何一条**：`core/.venv/Scripts/python.exe` 存在，Core 启动并 `SORA_CORE_READY`；chromium 在 `%LOCALAPPDATA%\ms-playwright\chromium-1234`。

值得单独指出：`existing Live2D renderer mounts and remounts behind themed decorations` 这条正好覆盖了本轮改成动态 import 的 `AvatarStage`（挂载 + 重挂载），所以 dynamic import 路径不是只靠我的探针。

（stderr 里有 Node 的 `DEP0190` 弃用警告——来自 e2e 自己 `spawn(pnpm, ..., {shell:true})` 的写法，与本次改动无关。）

---

## 7. 「排序约束去哪了」：为什么删掉 core 的 `<script>` 仍然安全

### 7.1 历史记录说的是什么

`docs/compose/spec/handoff-20260922-perf-polish.md:1782` 记录：memory e2e 第一次跑起来时「整个应用崩在 `Live2DCubismCore is not defined`」，根因是 `index.html` 与 `float.html` 都**从来没加载过** `live2dcubismcore.min.js`，修法是补上 `<script>` 标签；`:2746` 把这次修复记进了交接清单。

那份记录**没有错**。它编码的是一条真实约束：

> Cubism Core 是一个挂在 window 上的全局脚本；vendored 框架（`vendor/cubism/dist/*`）在**模块求值期**就读 `Live2DCubismCore.*`，所以 core 必须在框架模块被 import 求值之前就已经在页面上。

### 7.2 现在的机制

本轮没有取消这条约束，而是把「谁来满足它」从 HTML 搬到了模块里：

- `shell/src/avatar/cubismCore.ts`（新）是**唯一**负责注入 `/vendor/cubism/live2dcubismcore.min.js` 并 await `onload` 的地方；失败时 `pending = null`，所以失败结果不会被缓存成后续重试的答案。
- `AvatarStage.mount()`：`await import("../avatar/cubismCore") → await core.loadCubismCore() → await import("../avatar/cubismRenderer")`。**先 core 后框架**，顺序与历史约束一致。
- `cubismRenderer.mount()` 里也调用一次 `loadCubismCore()`（幂等），让该模块对任何调用者自洽。

因此删掉两个 HTML 里的 `<script>` 是安全的：那次历史修复要的「core 先于框架」并没有丢，只是从"每个页面无条件付 228 kB"变成"真要挂 Live2D 时才付"。

### 7.3 实测证据

1. **顺序**（§4.2）：`cubismCore chunk → live2dcubismcore.min.js → cubismRenderer chunk → live2d chunk`；live2d 请求比 main 响应结束晚 158 ms，比 canvas 出现晚 22 ms。core 的 `onload` 一定先于框架 chunk 的请求，因为框架 import 在 `await loadCubismCore()` 之后。
2. **失败面**（§5，负对照）：core 404 时主窗照常渲染、`pageerror` 为 0、框架 chunk 根本没有被请求，只有头像区显示 `Error: Live2D 运行库加载失败` + 重试按钮；点重试会**再发一次** core 请求（1 → 2），证明失败没有被缓存。
   这正是「core 失败只损失头像、不再拖垮整窗」的直接证据。

与历史记录的关系：`:1782` / `:2746` 描述的是**当时代码**的正确做法，现在机制变了，那两处读起来会像"已经过时的修复"。本文件指出这一关系，**不修改** handoff 那份历史记录（历史审计留痕不应被追改）。

---

## 8. 未验证项与明确缺口

以下都**没有**被本次验证覆盖，不得当成已验证：

1. **没有跑 Tauri 真机窗口**：没有 `pnpm tauri dev`、没有打包产物（PyInstaller onedir / NSIS）下的窗口验证。所有运行时读数来自 `vite preview` + 无头 Chromium，走的是 web 路径；`body_status` 驱动的真窗口、浮窗（float window）的真实行为未验。
2. **没有做 1080p / 移动端视觉对比**：只有 1440×900 桌面截图（外加 appearance e2e 自带的 390px 断言），没有与新基线做像素/视觉回归对比。
3. **watch key 的语义没有单元测试**：`ChatPane` 的 `logKey`（尾条 + 长度）与 `useCompanion` 的 `nextSpeakableId` 都没有专项测试。代码里明说了「非尾条消息变化且长度不变」这一情形**故意不响应**（日志底部不会动，所以不重固定滚动），但没有测试固定这个语义。
4. **ChatPane 滚动跟随只做了行为等价性阅读 + e2e 覆盖**：`ui.e2e` / `appearance.e2e` 都没有断言"流式输出时是否保持固定在底部"，也没有构造 50 条消息的滚轮场景。省下的那笔"每个 token 拼全表字符串"的成本**没有任何计时**，只是结构上不做了（属于静态论证，不是测量）。
5. **TTS key 改动同样只有阅读 + e2e 覆盖**：`appearance.e2e` 的 lip/speaking 步骤验证的是口型与队列，不验证"同一条消息不会被重复朗读"。`spoken` 集合的语义没有专项测试。
6. **`syncActiveRun` / `messageById` 的倒序扫描只有等价性论证**：论据是「id 唯一（`conversation.ack` 拒绝重复）+ `status === "streaming"` 的互斥性」，没有测试。若将来出现重复 id 或同时两条 streaming，这两个倒序查找的语义可能与正向查找不同（正向取第一条，倒序取最后一条）。
7. **`RecentActivityCard` 的「满 8 条后不再刷新」修复没有测试**：没有 e2e 步骤造出 >8 条 step，也没有单测断言 `steps[0]` 变化会触发 `loadProject`。
8. **没有量 Float 窗口的运行时**：`float.html` 只做了静态解析与体积对比，没有在浏览器里真正加载浮窗入口。
9. **没有跑 core 侧门禁**：本次没跑 `pytest` / `ruff` / `perf_all.py` / `shell_build.py`（不属于本片范围）。
10. **gzip 口径**：本文件所有 gzip 是 node `zlib.gzipSync` level 9 自算；vite 自报的数字（如 theme 16.73 kB vs 我的 16,634 B）口径略有差别，比较时以同一方法为准（before/after 都用我的方法）。
11. **负对照是注入的**：core 404 由 `page.route` 注入，不是真的磁盘文件缺失 / 网络故障；真实世界的 CDN/磁盘失败模式未验。

---

## 9. 其他观察（不属于本片结论）

1. **插画外观的首屏图片是最大的一块**：`themes/anna/iridescent-character.png` = **869,376 B**，单张比首屏 JS+CSS 合计（163,967 B）还大 5 倍。默认插画外观下它才是首屏传输的大头；本片只瘦了 JS/CSS。后续切片可考虑图片压缩/格式（未验证其是否可压）。
2. **Live2D 模型自身的体积没变**：选定 Live2D 后要拉 `texture_00.png` 1,169,933 B + `dujiaoshou_4.moc3` 429,378 B + 3 个 motion + 12 个 shader fetch，约 1.7 MB，全部发生在挂载之后。按需化没有、也不可能缩小模型本身。
3. **首屏请求数从 5 变 6**：分包多了两个 `modulepreload`。本地 `tauri://`/`file` 场景开销可忽略，但这是本次"字节换请求"的取舍。
4. **工作区并发写入**：本会话内 HEAD 从 `fffc4fd` 前进到 `6f2bd46`，且 `useCompanion.ts` 的 diff 混合了另一主题（core 错误文案）的改动。任何在别的会话里引用"本片 diff"的地方，都应重新确认 hash，而不是按文件粒度相信 `git diff`。

---

## 10. 原始读数写出位置（仓库外）

- 构建：`C:\Windows\Temp\sora-verify-20261019\build.log`、`baseline-build.log`
- 探针：`probe.mjs` / `probe2.mjs` / `probe3.mjs` 与 `probe-run1.json` / `probe2-run1.json` / `probe3-run1.json`
- e2e：`ui-e2e.log`（11 PASS + `UI_E2E_OK`）、`appearance-e2e.log`（11 PASS + `APPEARANCE_UI_E2E_OK`）
- 截图：`A-illustration.png`、`B-live2d.png`、`C-settings-appearance.png`、`D-projects.png`、`E-core-404.png`、`F-live2d-warm.png`、`G-live2d-noGL.png`
- 修订绑定：`revision-bind.json`

## Verification

- V1 构建：`cd shell && pnpm build` → 退出 0，`vue-tsc --noEmit` 无报错（2026-10-19，HEAD `6f2bd46`，本文 §2）
- V2 首屏静态断言：`dist/index.html` 与 `dist/float.html` 的 script/modulepreload/stylesheet 中 `live2d-*.js` / `cubismRenderer-*.js` / `cubismCore-*.js` / `live2dcubismcore.min.js` 均为 0 处；首屏 JS+CSS 从 191,201 B gzip（独立复现的 HEAD 基线）降到 59,420 B gzip（本文 §3）
- V3 运行时：默认插画首屏 live2d/cubism 请求 0；live2d 外观下按 `cubismCore → core → cubismRenderer → live2d` 顺序按需加载且晚于 main 响应；`dataset.frame` 首个 1 s 窗口 Δ3、稳态 21–23 fps（本文 §4）
- V4 异步面板：侧栏「设置」渲染 5 个分类按钮 + 外观面板，「项目」渲染项目面板，期间无 pageerror（本文 §4.6）
- V5 负对照：core 404 时主窗照常渲染、头像降级为错误文案 + 重试按钮、pageerror 0、失败不被缓存（本文 §5）
- V6/V7 e2e：`UI_E2E_OK`（11 PASS，退出 0）、`APPEARANCE_UI_E2E_OK`（11 PASS，退出 0）（本文 §6）
- 未通过 / 未验证项见本文 §8；唯一不成立的口径是"console warning 全空"（4 条 SwiftShader GL 警告，§4.4）
