# 前端运行时常驻切片（Slice B）— 验证记录（2026-10-19）

- 切片：同窗单实例 / 头像常驻（暂停而非重建）/ 面板惰性挂载与惰性加载
- 角色：verifier（独立验证）；实现：lead（task-4）+ panels（task-5）
- 任务：`task-6`（依赖 `task-4`、`task-5`）
- 唯一写入文件：本文件（未修改 `shell/src` 下任何文件）
- 环境：Windows，Node（`D:\nodejs\node.exe`），pnpm，Playwright 1.62.0 + 无头 Chromium，vite 8.3.0，真实 Core（`core/.venv`）

---

## 0. 结论

| # | 验证项 | 结论 |
|---|---|---|
| V1 | `cd shell && pnpm build` | **通过**：退出码 0，`vue-tsc --noEmit` 无报错，1996 modules，758 ms |
| V2 | 首屏 JS/CSS 体积 + HTML 仍无 live2d/cubism | **通过**：首屏合计 164,560 B / 59,662 gzip |
| V3 | `SettingsPanel` 不在零点击首屏请求清单 | **通过**：零点击 12 个请求里 0 个 SettingsPanel（上一片是 14 个含 js+css） |
| V4 | 同窗 WebSocket 数（打开「提议」前后） | **通过**：改前 1 → **2**，改后 1 → **1** |
| V5 | `core_status` 轮询频率 | **通过**：改前 6 s 内 2 → 5，改后 3 → 2（同窗只剩一个实例） |
| V6 | 头像常驻：专心聊天来回 / 进设置再回聊天 | **通过**：canvas 同一元素、`dataset.identity` 保住，模型 7→7、shader 13→13 不重取（改前 7→14、13→26，再回聊天到 21/39） |
| V7 | 暂停/恢复 | **通过**：隐藏期间 frame 31→31（Δ0），恢复后 45→68（Δ23） |
| V8 | `ProviderConfig` 惰性加载 | **通过**：打开设置停在外观 = `provider_config_get` 0 次；切到「模型与声音」才 1 次；来回切换不再增加（改前打开设置就 1 次） |
| V9 | `node e2e/ui.e2e.mjs` | **通过**：12 PASS，`UI_E2E_OK`，退出码 0 |
| V10 | `node e2e/appearance.e2e.mjs` | **通过**：11 PASS，`APPEARANCE_UI_E2E_OK`，退出码 0；新增的 canvas 存活断言确实执行并通过 |

**失败项：无。** 所有结论都是本机实测；未验证项集中在 §9。

---

## 1. 修订绑定

- HEAD（整个验证期间未变）：`6f2bd46c9b9092d787897eb1dc9f5be04800f15f`
- 冻结时与验证结束后的 SHA-256 前 16 位**完全一致**（测量窗口内无其他写入者动这些文件）：

| 文件 | 归属 | SHA-256 前 16 位 |
|---|---|---|
| shell/src/App.vue | lead | `5a5202d23d5eeacc` |
| shell/src/components/PresenceScene.vue | lead | `9b35578976510183` |
| shell/src/components/AvatarStage.vue | lead | `dab7e728e0c96674` |
| shell/src/avatar/cubismRenderer.ts | lead | `848623147b6c597a` |
| shell/e2e/appearance.e2e.mjs | lead | `6f869139ebde1e3d` |
| shell/src/components/InitiativesPanel.vue | panels | `6b8448b9b213114d` |
| shell/src/components/ProviderConfig.vue | panels | `fcb888cdd9f65e67` |
| shell/src/avatar/cubismCore.ts（上一片新增） | lead | `8b597cf4cedd02fe` |

`git status --porcelain -- shell`（验证期间）：

```text
 M shell/e2e/appearance.e2e.mjs
 M shell/e2e/ui.e2e.mjs                              <- 另一写入者（错误文案主题）
 M shell/float.html
 M shell/index.html
 M shell/src/App.vue
 M shell/src/avatar/cubismRenderer.ts
 M shell/src/components/AvatarStage.vue
 M shell/src/components/ChannelsPanel.vue           <- 另一写入者
 M shell/src/components/ChatPane.vue                 <- 上一片
 M shell/src/components/InitiativesPanel.vue
 M shell/src/components/PresenceScene.vue
 M shell/src/components/ProviderConfig.vue
 M shell/src/components/RecentActivityCard.vue       <- 上一片
 M shell/src/composables/useCompanion.ts             <- 上一片 + 另一写入者
 M shell/vite.config.ts
?? shell/src/avatar/cubismCore.ts
?? shell/src/lib/                                    <- 另一写入者
```

### 「改前」基线怎么来的

改前读数**不是**抄 lead 的描述：用 `git archive HEAD shell` 把 HEAD（`6f2bd46`）解到仓库外 `%TEMP%\sora-verify-20261019\baseline`，用 NTFS junction 接上 `shell/node_modules`，跑 `tsc -p vendor/cubism/tsconfig.json` + `vite build`（退出 0），再用 `vite preview` 起这份 dist 跑同一套探针。**没有** `git stash`、没有碰共享工作树。

口径说明：HEAD 同时早于 Slice A，但本片对比的三个行为（`InitiativesPanel` 是否自建实例、`PresenceScene` 的 active/visible 拆分、`ProviderConfig` 的加载时机）在 Slice A 里都没被碰过，所以 before→after 的差异归因于 Slice B 是成立的。文件体积部分则会同时反映两片（§3 里分开列）。

### 测量卫生

探针脚本、日志、截图全部在仓库外：`C:\Windows\Temp\sora-verify-b\`。仓库内只新增本文件。Core 的数据根**必须**落在仓库下：这台机器上 Core 在 `C:\Windows\Temp` 建数据目录会 `PermissionError: [WinError 5]`（与 `shell/e2e/appearance.e2e.mjs:21-24` 记录的是同一台机器的同一条约束），所以用了 gitignore 的 `output/verify-slice-b/core-*`。所有 preview / Core 进程用完以 `taskkill /PID <pid> /T /F` 杀整棵树。

---

## 2. V1 构建

`cd shell && pnpm build`（= `pnpm cubism:build && vue-tsc --noEmit && vite build`）

- `cubism:build` 退出 0，无输出；`vue-tsc --noEmit` **无类型错误**（有错则不会走到 vite build）
- `vite build` 退出码 **0**，`✓ 1996 modules transformed`，`✓ built in 758ms`
- stderr 里 pwsh 把 pnpm 脚本原文回显并包成 `NativeCommandError`，是包装噪声，不是失败

```text
dist/float.html                                      1.32 kB │ gzip:  0.68 kB
dist/index.html                                      1.34 kB │ gzip:  0.69 kB
dist/assets/AudioSettings-B0sxhPYu.css               0.11 kB │ gzip:  0.11 kB
dist/assets/ProviderConfig-Bl0dR-Qu.css              0.69 kB │ gzip:  0.30 kB
dist/assets/SettingsPanel-Dujc0oAa.css               1.18 kB │ gzip:  0.49 kB
dist/assets/ChannelsPanel-ZCgfgMJF.css               1.35 kB │ gzip:  0.50 kB
dist/assets/InitiativesPanel-NmZFswFm.css            1.61 kB │ gzip:  0.57 kB
dist/assets/float-7nIwna6p.css                       1.94 kB │ gzip:  0.79 kB
dist/assets/VaultPanel-DyyIWPCX.css                  2.01 kB │ gzip:  0.61 kB
dist/assets/SkillsPanel-BIfQleOj.css                 2.17 kB │ gzip:  0.62 kB
dist/assets/CoPresencePanel-BYElWaPb.css             2.50 kB │ gzip:  0.76 kB
dist/assets/AutonomyPanel-CtCYPoEI.css               2.77 kB │ gzip:  0.72 kB
dist/assets/AppearanceSettings-CGZyBVcM.css          5.30 kB │ gzip:  1.49 kB
dist/assets/ProjectPanel-Dk5x96SI.css                6.97 kB │ gzip:  1.56 kB
dist/assets/theme-Da9pAXGQ.css                      10.11 kB │ gzip:  2.65 kB
dist/assets/main-CjpH2hC_.css                       17.88 kB │ gzip:  3.85 kB
dist/assets/play-CvNrAMmG.js                         0.21 kB │ gzip:  0.19 kB
dist/assets/circle-check-PYMww1u8.js                 0.23 kB │ gzip:  0.20 kB
dist/assets/cubismCore-DxIbAhTH.js                   0.31 kB │ gzip:  0.26 kB
dist/assets/shield-check-DuK7gzk6.js                 0.34 kB │ gzip:  0.26 kB
dist/assets/refresh-cw-C-JbBsc-.js                   0.34 kB │ gzip:  0.24 kB
dist/assets/createLucideIcon-BMWlKGpU.js             2.53 kB │ gzip:  1.27 kB
dist/assets/InitiativesPanel-CApfSr9n.js             2.72 kB │ gzip:  1.39 kB
dist/assets/SkillsPanel-D0o2vMkT.js                  4.43 kB │ gzip:  1.93 kB
dist/assets/AppearanceSettings-B3ZpIwIz.js           6.28 kB │ gzip:  2.08 kB
dist/assets/AudioSettings-D0kENRsp.js                6.37 kB │ gzip:  2.32 kB
dist/assets/VaultPanel-CaezYAUf.js                   6.44 kB │ gzip:  2.78 kB
dist/assets/cubismRenderer-CIgQ4j3Q.js               6.99 kB │ gzip:  2.99 kB
dist/assets/ChannelsPanel-BcjcDUiX.js                7.79 kB │ gzip:  3.91 kB
dist/assets/AutonomyPanel-BXHKYHdm.js                8.27 kB │ gzip:  3.58 kB
dist/assets/CoPresencePanel-CMH97jEa.js              8.28 kB │ gzip:  3.31 kB
dist/assets/ProviderConfig-pbFnteEP.js              10.74 kB │ gzip:  4.05 kB
dist/assets/SettingsPanel-CYkxf9Q5.js               12.92 kB │ gzip:  5.08 kB
dist/assets/ProjectPanel-zeuwWJeg.js                15.00 kB │ gzip:  5.65 kB
dist/assets/float-DwPba6J7.js                       17.51 kB │ gzip:  5.05 kB
dist/assets/main-DkPVMUJB.js                        35.07 kB │ gzip: 12.86 kB
dist/assets/theme-CYuEjoYg.js                       41.17 kB │ gzip: 16.77 kB
dist/assets/_plugin-vue_export-helper-DBoP2dly.js   57.77 kB │ gzip: 22.75 kB
dist/assets/live2d--g5tzLs0.js                     188.76 kB │ gzip: 37.83 kB

✓ built in 758ms
```

---

## 3. V2 首屏（静态 + 零点击实测）

### 3.1 HTML 引用（以 `dist/*.html` 实际 tag 为准，gzip 用 node `zlib.gzipSync` level 9 自算）

`index.html`：

| 类别 | 文件 | bytes | gzip |
|---|---|---|---|
| script | assets/main-DkPVMUJB.js | 35,071 | 12,790 |
| modulepreload | assets/_plugin-vue_export-helper-DBoP2dly.js | 57,771 | 22,473 |
| modulepreload | assets/createLucideIcon-BMWlKGpU.js | 2,537 | 1,269 |
| modulepreload | assets/theme-CYuEjoYg.js | 41,177 | 16,672 |
| **JS 小计** | | **136,556** | **53,204** |
| stylesheet | assets/theme-Da9pAXGQ.css | 10,119 | 2,642 |
| stylesheet | assets/main-CjpH2hC_.css | 17,885 | 3,816 |
| **CSS 小计** | | **28,004** | **6,458** |
| **首屏合计（6 请求）** | | **164,560** | **59,662** |

`float.html`：JS 119,001 / 45,441 gzip，CSS 12,062 / 3,430。

断言：两个 HTML 的 `<script src>` / `<link rel=modulepreload>` / `<link rel=stylesheet>` 中，`live2d-*.js`、`cubismRenderer-*.js`、`cubismCore-*.js`、`vendor/cubism/live2dcubismcore.min.js` **均为 0 处**（与上一片一致）；且 `SettingsPanel` **不再出现在 HTML 里**（它本来也没在 HTML 里，见下）。

与上一片（Slice A）对比：首屏 JS 135,963 → **136,556 B**（+593 B / +241 gzip），来自 `App.vue` 的 `systemMounted` 逻辑、`PresenceScene/AvatarStage` 的 `visible` prop 与 `cubismRenderer` 的 `setVisible`/复用改动。相对 HEAD 基线（首屏合计 691,653 B / 191,201 gzip）仍是 **−527,093 B / −131,539 gzip（−68.8%）**。

### 3.2 零点击首屏请求清单（vite preview + Chromium，默认插画外观，无任何点击）

```text
document            /
script              assets/main-DkPVMUJB.js
script              assets/_plugin-vue_export-helper-DBoP2dly.js
script              assets/createLucideIcon-BMWlKGpU.js
script              assets/theme-CYuEjoYg.js
stylesheet          assets/theme-Da9pAXGQ.css
stylesheet          assets/main-CjpH2hC_.css
image               themes/anna/iridescent-bow.svg
image               themes/anna/clover-sprig.svg
image               themes/anna/iridescent-ribbon.svg
image               themes/anna/iridescent-character.png
image               themes/anna/sakura-parasol.svg
```

**SettingsPanel 请求数 = 0**（上一片同口径的清单里有 `assets/SettingsPanel-Bp7sSnZD.js` 12,924 B + `SettingsPanel-Dujc0oAa.css` 1,187 B = 首屏多付 14,111 B / 5,549 gzip）。这次零点击请求 12 条，比上一片的 14 条少 2 条，正是面板的 js + css。

机制：`App.vue` 把外层的 `v-show` 换成 `<div v-if="systemMounted" v-show="systemShown">`，`systemMounted` 由 `watch(systemShown, …, { immediate: true })` 在**第一次需要显示时**置真。因此「数据与工具」/「记忆」的 `SettingsPanel` 既不在启动时挂载，又保留了「切走再切回不丢状态」的那一半设计意图。

`portrait=live2d` 时零点击清单不变，仅在头像挂载后追加 `cubismCore-DxIbAhTH.js`(317 B) → `live2dcubismcore.min.js`(66,067 gzip) → `cubismRenderer-CIgQ4j3Q.js`(2,983 gzip) → `live2d--g5tzLs0.js`(37,817 gzip)，以及模型资源（`moc3` 429,078 B、`texture_00.png` 1,169,633 B、3 个 motion、12 个 shader fetch）。

---

## 4. V3/V4 同窗 WebSocket 与 `core_status`

设置：真实 Core（`core/.venv`，`--port 0`）+ Tauri 桥 mock（`window.isTauri = true` + `window.__TAURI_INTERNALS__` 记录每次 `invoke` 的命令名）+ 完成 onboarding + `vite preview`；用 `page.on("websocket")` 统计 URL 含 `/ws` 的连接。

| 指标 | 改前（HEAD 复现） | 改后（冻结版） |
|---|---|---|
| 打开「提议」前 `/ws` 连接数 | 1 | 1 |
| 打开「提议」后 `/ws` 连接数 | **2** | **1** |
| 打开「提议」前 6 s 内 `core_status` 次数 | 2 | 3 |
| 打开「提议」后 6 s 内 `core_status` 次数 | **5** | **2** |
| 连接 URL | `ws://127.0.0.1:54304/ws` ×2 | `ws://127.0.0.1:54304/ws` ×1 |

改前的第二条连接来自 `InitiativesPanel` 自己调用 `useCompanion()`（同一窗口第二个 composable 实例，自带 2.5 s 的 `refresh()` 轮询，见 `useCompanion.ts:846`）。改后 `App.vue` 持有唯一实例，把 7 个 prop 传给面板；面板不再 import `useCompanion`（只保留 `initiativeKindLabel` 与两个类型）。

6 s 窗口的噪声说明：两个 6 s 窗口的计数都不是精确的 2–3 倍关系（2.5 s 轮询对采样窗口的相位很敏感），但「改前打开面板后翻倍到 5、改后仍是 2」这条对比是稳定的；硬证据是 WebSocket 条数 2 → 1。

**float 窗另算**：本轮没有测浮窗的运行时连接数（见 §9）。

---

## 5. V5 头像常驻（核心读数）

同一套探针（真实 Core + `portrait=live2d`），给 canvas 打 `dataset.identity="probe"` 并保存真实元素引用 `window.__c`，然后在 (a) 专心聊天→显示陪伴场景、(b) 进设置→回相伴 之后比对。

| 指标 | 改前 | 改后 |
|---|---|---|
| 切回后 canvas 是同一元素（`window.__c === querySelector`） | **false** | **true** |
| 切回后 `dataset.identity` | `null`（元素被重建） | `"probe"` |
| 模型资源请求数（moc3 + model3 + physics + 3 motions + texture） | 7 → **14** | 7 → **7** |
| shader 请求数 | 13 → **26** | 13 → **13** |
| 进设置期间 canvas 是否还在 | **不在**（`querySelector` 返回 null） | 在，且 `identity="probe"` |
| 设置→回相伴之后 | 模型 **21**、shader **39**（又重建一次） | 模型 7、shader 13（全程未变） |

改前每次「专心聊天」来回或进出设置，`PresenceScene` 都用 `v-if` 把 `AvatarStage` 整个销毁重建，于是重新拉 `dujiaoshou_4.moc3` 429,078 B + `texture_00.png` 1,169,633 B，重新编译 13 个 shader。改后 `active`（身体表面 = 是否挂载）与 `visible`（场景是否在屏 = 是否跑渲染循环）拆开，`AvatarStage` 常驻，只调用 `setVisible()`。

---

## 6. V6 暂停/恢复

| 采样 | 改前 | 改后 |
|---|---|---|
| 隐藏（专心聊天）期间 1 s 的 `dataset.frame` | canvas 已从 DOM 移除，`null → null` | **31 → 31（Δ0）** |
| 恢复显示后 1 s 的 `dataset.frame` | 17 → 39（新 canvas 重新起帧） | **45 → 68（Δ23）** |
| console error/warning | 4 条（SwiftShader GL Driver Message） | **0 条** |
| pageerror | 0 | 0 |
| requestfailed | 0 | 0 |

隐藏期间帧计数不增长 = 渲染循环真的停了（不是「画了但不显示」）；恢复后 ~23 fps ≈ 上一片测到的稳态 21–23 fps。

注意：console 的 GL 警告条数**不是**稳定属性——同一台机器、同一软渲染参数下，上一片在 live2d 场景测到过 4 条，本次改后测到 0 条，改前测到 4 条。因此本片不把「警告从 4 降到 0」当成修复结论，只如实记录两组读数。

---

## 7. V7 ProviderConfig 惰性加载

用记录 invoke 的 Tauri 桥 mock 观察 `provider_config_get` 的**累计次数**（`window.__invokes`）：

| 步骤 | 改前 | 改后 |
|---|---|---|
| 打开侧栏「设置」（默认停在「外观与主题」标签） | **1**（`invokesTail` 里紧跟在 `body_status/core_status` 之后出现） | **0** |
| 切到「模型与声音」 | 1 | **1** |
| 切回「外观与主题」再切「模型与声音」 | 1 | **1**（没有第二次） |

改前 `ProviderConfig` 是 `onMounted(load)`，而它所在的「模型与声音」区块用 `v-show` 隐藏——`v-show` 不阻止组件创建，所以只要用户点开设置（哪怕停在外观标签），就会 `invoke("provider_config_get")` 并解密每个密钥。改后 `watch(() => props.visible, …)` 在**第一次真正可见**时加载且只加载一次（`loaded` 标志），既不提前 invoke，也不会在标签来回切换时冲掉未保存的草稿。

---

## 8. V8/V9 e2e（真实 Core + 真实 WS + 真实浏览器）

| 命令 | 结果 |
|---|---|
| `node e2e/ui.e2e.mjs` | **12 PASS**，末行 `UI_E2E_OK`，退出码 0 |
| `node e2e/appearance.e2e.mjs` | **11 PASS**，末行 `APPEARANCE_UI_E2E_OK`，退出码 0 |

`ui.e2e.mjs` 比上一片多一条 PASS（`channels: gateway error reads as a sentence, code kept as detail …`），来自**另一写入者**的错误文案主题；退出码 0。

`appearance.e2e.mjs` 的第 7 条正是本轮新增断言，标签已从 `…mounts and remounts…` 改为：

```text
PASS existing Live2D renderer pauses and resumes behind themed decorations without a rebuild
```

**它确实跑到了、没有被跳过**：该步的代码顺序是「打 `dataset.identity='kept'` → 点专心聊天 → 点显示陪伴场景 → 等 `data-ready=true` → `assert.equal(canvas.dataset.identity, 'kept')` → `passed(...)`」，`passed()` 只在断言通过之后才会打印这行 PASS；断言失败会抛错并以非 0 退出（本次退出码 0）。同一文件里的 `APPEARANCE_UI_E2E_OK` 也在全部 11 步之后才打印。

---

## 9. 未验证项与明确缺口

1. **「同一条回复不再被 voice.speak 合成两遍」没有直接验证**。Zero-Provider 约束下没有可用的 TTS Provider，无法在真机上观察一次回复被合成几次。可测的代理是「同窗只剩一个 composable 实例」：WebSocket 1 条、`core_status` 轮询不翻倍（§4），而 `spoken` 集合与朗读 watch 都随实例走，所以在结构上同窗只有一个朗读 watch、一个 `spoken` 集合。**这是代理证据，不是对合成次数的直接观测。**
2. **没有跑 Tauri 真机窗口 / 打包产物**：所有运行时读数都是 `vite preview`（或 e2e 的 `vite dev`）+ 无头 Chromium + Tauri 桥 mock。mock 的 `core_status` 返回固定值，因此不覆盖真实的 Core 重启 / 进程监督路径。
3. **没有测浮窗（float.html）的运行时**：`float.html` 只做了静态体积解析；浮窗自己的 `useCompanion` 实例、它连不连第二条 WS、共享外观同步之外的行为都没有实测。
4. **没有做视觉回归**：只有 1440×900 的截图（`B-after_frozen-initiatives.png` 等），没有跟新基线做像素对比，也没有重新检查 1080p/移动端。暂停/恢复期间画面是否有肉眼可见的「冻结帧」没有评。
5. **`setVisible` 的边界没有专项测试**：例如「先 mount 后 visible=false」与「visible=false 时 mount」两种顺序都覆盖到了（探针走的是前者的变体：先在可见态挂载再隐藏；代码里有 `instance.setVisible(props.visible)` 在 `mount()` 之前），但没有单测钉住 `setVisible(true/false)` 对 rAF 的幂等性（连续两次 true 是否会启两个循环）。
6. **canvas 隐藏时 WebGL 上下文长期存活的内存代价没有测**：本片用「不销毁」换「不重取」，代价（显存/纹理常驻）没有量化。
7. **`cubismRenderer` 的矩阵/IDENTITY 复用与 viewport 复用没有独立读数**：只做了代码阅读，没有为它们单独做 before/after 的分配计数或 GC 测量；它们混在本片的构建体积变化里。
8. **没有跑 core 侧的 pytest / ruff / perf_all**（不属于本片范围）。
9. **`SettingsPanel` 的「首次显示才挂载」改变了时序**：本次只验证了「启动时不再请求」与 e2e 里设置页可用；没有验证「记忆页与数据与工具页之间往返时诊断/备份状态是否真的保留」（这是 `v-show` 保留状态那一半的设计意图）。
10. **gzip 口径**：本文件所有 gzip 都是 node `zlib.gzipSync` level 9 自算；与 vite 自报数字（如 theme 16.77 kB vs 16,672 B）有细微口径差，比较一律在同一方法内进行。
11. **Core 数据根落在仓库 `output/`**：这是这台机器上 Core 无法在 `%TEMP%` 建库的既有约束（同 `appearance.e2e.mjs` 注释），不是本片引入的；`output/` 已被 gitignore，验证结束未清理（如需清理可删 `output/verify-slice-b/`）。

---

## 10. 其他观察

1. **首屏请求数仍是 6（静态）+ 5 张图片**：本片没有再动静态首屏，收益在「不再多拉 SettingsPanel 的 js+css」与运行时常驻，不在字节数（首屏比上一片反而 +593 B）。
2. **`data-frame` 的语义变了**：`cubismRenderer.ts` 现在用实例计数器再写回 DOM 属性（原来每帧读回 DOM 属性 +1）。上一片的读数与本次可直接比较（都是「每帧 +1」），但「读回 DOM」这种实现细节已不存在。
3. **`InitiativesPanel` 变成纯视图后，跨窗不再共享提议状态**：面板注释里写明「接受只在点击的那个窗口立刻反映」（浮窗是自己的实例）。这是设计取舍，本轮没有跨窗验证。
4. **面板 chunk 大小有变化**：`InitiativesPanel` 2.65 → 2.72 kB、`ProviderConfig` 10.65 → 10.74 kB、`cubismRenderer` 6.49 → 6.99 kB、`ChannelsPanel` 6.59 → 7.79 kB（后者属另一写入者的错误文案主题）。

---

## 11. 原始读数落盘位置（仓库外）

- 构建：`C:\Windows\Temp\sora-verify-b\build.log`
- 主探针（改前/改后双目标）：`probeB.mjs` + `probeB-run3.json`（`run1/run2` 是两次失败的中途记录：run1 = Core 无法在 %TEMP% 建库，run2 = onboarding 背板拦截点击）
- WS / 轮询频率探针：`probeC.mjs` + `probeC-run1.json`
- 零点击请求清单探针：`C:\Windows\Temp\sora-verify-20261019\probe3.mjs` + `sora-verify-b\probeD-run1.json`
- e2e：`ui-e2e.log`（12 PASS + `UI_E2E_OK`）、`appearance-e2e.log`（11 PASS + `APPEARANCE_UI_E2E_OK`）
- 截图：`B-after_frozen-settings.png`、`B-after_frozen-initiatives.png`、`B-before_HEAD-settings.png`、`B-before_HEAD-initiatives.png`
- 修订绑定：`revision-bind.json`

## Verification

- V1 构建：`cd shell && pnpm build` → 退出 0，`vue-tsc --noEmit` 无报错（2026-10-19，HEAD `6f2bd46`，§2）
- V2 首屏：`dist/index.html` 164,560 B / 59,662 gzip，`dist/float.html` 119,001 / 45,441 gzip；两个 HTML 中 `live2d-*` / `cubismRenderer-*` / `cubismCore-*` / `live2dcubismcore.min.js` 均 0 处（§3.1）
- V3 `SettingsPanel` 零点击请求 0（改前同口径为 2 条 js+css；§3.2）
- V4 同窗 WebSocket：打开「提议」前后 1→1（改前 1→2）；`core_status` 6 s 内 3→2（改前 2→5）（§4）
- V5 头像常驻：canvas 同一元素 + `dataset.identity` 保住；来回专注/设置后模型 7→7、shader 13→13（改前 7→14、13→26，再回聊天 21/39）（§5）
- V6 暂停/恢复：隐藏 31→31（Δ0），恢复 45→68（Δ23），console error/warning 0、pageerror 0（§6）
- V7 ProviderConfig：停在外观标签时 `provider_config_get`=0，切到「模型与声音」才 =1，来回切换仍 =1（改前打开设置即 =1）（§7）
- V8/V9 e2e：`UI_E2E_OK`（12 PASS，退出 0）、`APPEARANCE_UI_E2E_OK`（11 PASS，退出 0），新增的 canvas 存活断言确实执行并通过（§8）
- 未通过项：无；未验证项见 §9
