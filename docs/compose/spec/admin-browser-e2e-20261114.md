# 真实浏览器验收与四个修复（2026-11-14）

- 状态：真实 Chromium、真实 Tauri 壳、真实 Core 全部跑通；外观 e2e 22 步通过。
- 上游：`docs/compose/spec/admin-split-20261113.md`、
  `docs/compose/spec/admin-shared-config-20261113.md`。

## 1. 做了什么

新增 `shell/e2e/admin.e2e.mjs`：连一个真实运行的桌面端会话，用 Playwright 打开
`http://127.0.0.1:<port>/admin`，全程不替换任何桥接、不启动替身 Core。
覆盖页面挂载、取令牌连 WS、八个分区、概览真实数据、hash 定位、外观分区的主题与
场景切换、姿态重置、Provider 表单读到本机配置、渠道面板可用、浏览器点保存写入磁盘、
保存触发 Core 重启后页面自动恢复、重启后的新 Core 能读到保存的值。

`shell/e2e/appearance.e2e.mjs` 按分离后的界面重新适配：外观按钮改为断言打开
`/admin#appearance`、主窗不再渲染设置面板、移动端导航只有两项、主题选项仍由
storage 事件驱动。情绪到表情的断言改成接受 G8 扩展后的形状集合，实测读到
`grin` 与 `puzzled`。

## 2. 真实浏览器抓出的四个缺陷

### 2.1 页面资源路径

Vite 产出的 `admin.html` 引用根路径 `/assets/...` 与 `/themes/anna/*.svg`。
Core 之前只挂了 `/admin/assets/*`，浏览器打开页面时 JS 与主题装饰全部 404，
页面停在空白。此前用 Python 只请求了 `/admin/assets/<js>`，没有请求页面真正用的路径。
修复：`gateway/admin.py` 增加 `/assets/{path:path}`，以及 `/themes`、`/live2d`、
`/vendor` 三个静态目录路由；目录名限定白名单，路径用 `resolve_asset` 锁在各自目录内。
`tests/test_admin_session.py` 补了根路径与静态目录的正向和越界用例。

### 2.2 Core 重启后端口变化

壳的 `build_command` 固定传 `--port 0`，Core 每次重启都换端口（实测 59748 →
56114 → 57702）。管理端页面由 Core 自己托管，地址就是 Core 的地址，重启后旧 URL
失效；浏览器日志出现 `ERR_CONNECTION_REFUSED`、`获取本地会话失败：Failed to fetch`。
修复：`CoreSupervisor` 记录上次 READY 报告的端口，重启时复用；
`adminBridge.ts` 把单次 900ms 重连改成有限次（12 次）重试。
实测重启后仍是同一个端口，页面 `authed` 自行恢复为 true，无连接错误。
Rust 侧 `cargo check` 与 `cargo test`（69 passed）通过。

### 2.3 天气档位漏掉新情绪

G8 把语义情绪扩到十个，`presentation_from_mood` 会返回 `excited` / `amused` /
`confused` / `embarrassed`，而 `_MOOD_WEATHER` 只有四个旧词，生活卡片的天气读数
静默变空。修复：按愉悦度把十个情绪全部补进天气表，
`tests/test_mood_weather.py` 新增一条词表与天气表逐项相等的断言。

### 2.4 管理端在窄屏下横向破版

把设置面板的 390px 溢出审计迁到管理端后，实测八个分区内容溢出 60–218px，
侧栏固定 248px 占掉大半行宽。修复：`AdminSidebar.vue` 在 700px 以下改成顶部
横条，`AdminApp.vue` 让主内容区可横向滚动。重跑后八个分区的溢出全部为 0，
页面级溢出为 0；注入 600px 的负对照仍能被审计发现。

### 2.5 保存后的自动恢复

前三项修完后，`ProviderConfig.save()` 的真实点击链路才完整：写入磁盘 → Core 优雅
退出 → 壳拉起新 Core → 页面自动重连 → 新 Core 读到同一份配置。
重启期间仍有两条 `ERR_CONNECTION_REFUSED`，属于进程空窗期的请求，页面恢复后无错误。

## 3. Verification

```text
uv run python core/scripts/e2e_desktop_windows.py
                                           DESKTOP_WINDOWS_GATE_OK（便携包，7 步）
uv run python core/scripts/e2e_admin.py     ADMIN_E2E_GATE_OK（2026-11-15 本机，真实 Core + 真实
                                           Chromium；21 条读数全绿，含新增的技能、主动提议、项目、
                                           记忆、设置五步，以及「重启后自行重连」与「重启后新 Core
                                           读到保存的配置」。监督进程负责在重启后把 Core 拉起来，
                                           这两步单独跑 node 时永远是红的）
node e2e/desktopWindows.e2e.mjs            7 步全绿（真实 WebView2，含负对照）
uv run python scripts/e2e_appearance.py    APPEARANCE_UI_E2E_OK，22 步
八份 node 行为门                           35 passed，0 skipped
uv run pytest -q                           5042 passed, 9 skipped, EXIT=0
uv run python scripts/shell_lint.py        SHELL_LINT_OK（默认 PATH，不再跳过）
uv run python scripts/shell_build.py       SHELL_BUILD_OK
cargo test                                 69 passed
```

真实 WebView2 的七步读数：

```text
PASS 接管真实主窗 | http://localhost:1420/
PASS 走完真实用户引导
PASS 负对照：真实 WebView 里 window.open 返回 null
PASS 点「管理」开出管理端窗口并鉴权 | http://127.0.0.1:51942/admin
PASS 重复点击后仍只有一扇管理端窗口，且重新鉴权
PASS 点外观直接开在 appearance 分区 | http://127.0.0.1:51942/admin#appearance
PASS 推流层窗口打开 | http://localhost:1420/overlay.html
```

冻结 Core 的管理端（`build_core_exe.ps1` 重新构建）：

```text
有 admin-dist： GET /admin -> 200, text/html, 834 字节
无 admin-dist： GET /admin -> 404, admin_not_built
```

## 4. 全量回归抓出的七个失败

第一次全量 `uv run pytest -q` 的读数是 `7 failed, 5019 passed, 18 skipped`。
逐个查清后都修掉了，没有通过删除断言让它们变绿；复跑读数是
`5026 passed, 18 skipped`，退出码 0：

| 失败 | 原因与修复 |
|---|---|
| `test_command_surface_inventory.py` | 管理端概览页发 `health.get`，它不再属于「故意没有界面」的桶；从桶里移出，同步文档数字 40→39、壳引用 142→143 |
| `test_core_error_is_readable.py` 两条 | 分离时误删了 `status.error` 的渲染与 `.error` 样式；在 `App.vue` 恢复多行错误显示（`white-space: pre-wrap` 与 `overflow-wrap`） |
| `test_motion_lease.py` | 情绪名混进了 `motionMap`，而门要求它的键只来自动作词表；分成 `motionMap`（六个）与 `emotionMotionMap`（八个），装载时合并 |
| `test_shell_technical_error_text.py` | 技术错误的浏览器旅程随设置面板移到了管理端；在 `admin.e2e.mjs` 里用真实请求拦截注入英文拒绝，断言渲染出「Provider 配置读取失败（技术原因：…）」 |
| `test_temp_root.py` | 诊断脚本遗留 `core/tmpr00nughn`；已删除并复跑通过 |
| `test_vision_attachment.py` | 看图读数搬到管理端概览页，从 `health.get` 的 `providers` 逐项渲染；断言迁移到 `AdminOverview.vue` |
| 上一轮已记的天气档位 | `_MOOD_WEATHER` 补全十个情绪，见 §2.3 |

技术错误旅程还顺带抓出一个真实缺陷：页面重载后 `ProviderConfig` 在会话令牌
回来之前就发起读配置，报的是「本地会话尚未就绪」这种误导性错误。修复是
`adminFetch` 等待 `sessionReady` 完成后再发请求，令牌没到时不会立刻报错。

## 5. 独立审查发现与修复

三个互不共享上下文的审查方向（Core 与测试、前端与壳、架构与文档）加我自己逐文件核对，
抓出以下缺陷。每条都给出了位置与证据，改完复跑了对应的门。

### 5.1 桌面端「管理」按钮在真实窗口里打不开（严重）

`App.vue` 的 `openAdmin()` 直接调用 `window.open(..., "_blank")`。Tauri 2 的 WebView
不实现它：wry 0.55.1 的 `src/webview2/mod.rs` 里，只有注册了 `new_window_req_handler`
才会把 WebView2 的 `NewWindowRequested` 交给应用，否则走 `else { args.SetHandled(true) }`
直接拒绝。项目里没有 `on_new_window` 处理器。

它一直没被发现，是因为 `appearance.e2e.mjs` 用桩替换了 `window.open`，只证明了
「按钮调用了 window.open」，没有证明浏览器会打开。

**验证过程**（WebView2 通过 `--remote-debugging-port=9333` 接管，点的是真实按钮）：

| 方式 | 结果 |
|---|---|
| 真实 WebView 里 `window.open("about:blank")` | 返回 `null`，负对照成立 |
| `tauri-plugin-opener` 的 `open_url` | 返回成功，没有启动任何进程 |
| 壳进程里直接调 `ShellExecuteW` | 返回 42（成功值），没有启动任何进程 |
| 壳进程里 `cmd /c start "" <url>` | 退出码 0，没有启动任何进程 |
| 壳进程里 `explorer.exe <url>` | `0xC0000142` |
| 同样的命令从普通 PowerShell | 拉起 Edge，本地标记服务器收到请求 |

所以从壳进程派生系统浏览器在这台机器上三种方式都不成立；地址本身没有问题。

**修复**：改用壳自己开一扇窗口，与推流层同一路径。`shell/src/lib/systemBrowser.ts`
在 Tauri 里 `new WebviewWindow("admin", { url })`，浏览器里仍然 `window.open`。
`App.vue` 只传端口与分区名，地址由 `adminPageUrl` 拼。窗口已存在时先关掉再按当前
端口重开（Core 重启后端口会变）。

这条路径还缺两个权限，都在真实窗口里点出来才发现的：

- `core:webview:allow-create-webview-window`：缺了报
  `webview.create_webview_window not allowed`。**推流层窗口用的是同一条路径，
  之前一样打不开**，这份权限一并修好了它。
- `core:window:allow-close`：缺了重复点「管理」时报
  `window.close not allowed`。

### 5.1b 真实窗口验收

`shell/e2e/desktopWindows.e2e.mjs` 接管真实 WebView2，七步全过：

```text
PASS 接管真实主窗 | http://localhost:1420/
PASS 走完真实用户引导
PASS 负对照：真实 WebView 里 window.open 返回 null
PASS 点「管理」开出管理端窗口并鉴权 | http://127.0.0.1:51300/admin
PASS 重复点击后仍只有一扇管理端窗口，且重新鉴权
PASS 点外观直接开在 appearance 分区 | http://127.0.0.1:51300/admin#appearance
PASS 推流层窗口打开 | http://localhost:1420/overlay.html
```

`DESKTOP_WINDOWS_RESULT` 六项 `ok:true`。管理端窗口自己取到令牌（`[data-admin-authed]`
为 `true`）、八个分区都在、主窗没有错误行。

### 5.1c 打包壳里的窗口

`cargo build --release` 产出的 `sora-shell.exe` 仍然指向 `http://localhost:1420`，
说明前端没有被嵌进去（那是 `pnpm tauri build` 做的事）。用它拼出来的便携包在
开发服务器关掉时是一扇空白窗。真正嵌好前端的壳要用 `pnpm tauri build` 构建。
`core/scripts/e2e_desktop_windows.py` 现在会把这个情形报成
`DESKTOP_WINDOWS_GATE_NOT_MEASURED`（退出码 2），不报通过。

用 `pnpm tauri build` 重建壳、重新打包之后，在便携包里跑同一套验收：

```text
PASS 接管真实主窗 | http://tauri.localhost/
PASS 走完真实用户引导
PASS 负对照：真实 WebView 里 window.open 返回 null
PASS 点「管理」开出管理端窗口并鉴权 | http://127.0.0.1:64538/admin
PASS 重复点击后仍只有一扇管理端窗口，且重新鉴权
PASS 点外观直接开在 appearance 分区 | http://127.0.0.1:64538/admin#appearance
PASS 推流层窗口打开 | http://tauri.localhost/overlay.html
DESKTOP_WINDOWS_GATE_OK
```

主窗地址是 `http://tauri.localhost/`（前端已在二进制里），管理端是**冻结的
Core** 从 `sora-core/admin-dist` 提供的 `http://127.0.0.1:<port>/admin`，
页面自己取令牌、鉴权通过。这条链路上没有任何开发服务器参与。

### 5.1d 冻结产物下的管理端

`core/scripts/build_core_exe.ps1` 重新构建了冻结 Core，把 `shell/dist` 复制到
`core/dist/sora-core/admin-dist` 之后启动：

| 场景 | 读数 |
|---|---|
| 有 `admin-dist`：`GET /admin` | 200，`text/html`，834 字节 |
| 移走 `admin-dist`：`GET /admin` | 404，`admin_not_built` |

负对照证明解析确实用的是 exe 旁边的目录，没有回退到仓库路径。

### 5.2 打包后管理端页面不存在（严重）

`admin_dist_dir()` 默认解析到仓库内的 `shell/dist`。冻结成 onedir 之后
`__file__` 位于 `_internal` 目录里，仓库路径并不存在；`scripts/package_portable.py`
只复制 `core/dist/sora-core`，`tauri.conf.json` 把前端打进二进制，全仓库也没有任何
地方给壳设置 `SORA_ADMIN_DIST`。结果：便携包点「管理」得到 404 `admin_not_built`。

修复：`admin_dist_dir()` 在冻结时优先取 exe 旁边的 `admin-dist`；
`package_portable.py` 复制 `shell/dist` 到 `sora-core/admin-dist`，缺少
`admin.html` 时直接拒绝打包。冻结产物的正反两向读数见 §5.1c，
`tests/test_admin_session.py::test_frozen_core_finds_the_packaged_admin_page`
固定解析这一条。

### 5.3 管理端页面可被别的页面嵌进 iframe（中）

页面在同源下自己拿得到令牌，被嵌进 iframe 就能诱导用户点「保存」或「重启」。
修复：`/admin` 返回 `X-Frame-Options: DENY`、`Content-Security-Policy:
frame-ancestors 'none'`、`Referrer-Policy: no-referrer`、`Cache-Control: no-cache`。
真实响应已核对，`test_admin_page_forbids_framing` 固定这一条。

### 5.4 配置写入的临时文件名固定（中）

`write_config_values` 用 `provider-env.json.tmp` 这个固定名字，而壳的
`write_provider_env` 用 `std::fs::write` 直接写同一份文件。两边同时写会互相覆盖，
`os.replace` 可能拿到对方写了一半的内容。修复：改用 `tempfile.mkstemp` 每次唯一，
写入后 `fsync` 再替换，异常时清理。

### 5.5 测试里有两处断言并没有测标题声称的行为

- `test_restart_needs_a_callback_and_invokes_it` 收集了 `called` 却从未断言，
  「invokes it」永远为真。改成在 `TestClient` 的上下文里等过 `call_later(0.2)` 的延迟，
  断言回调真的被调用。
- `test_write_is_atomic_without_a_bom` 标题说 atomic，只查了 BOM。补上「不留临时文件」。

### 5.6 一批安全边界没有用例

补了：`/admin/restart` 未鉴权 401 且不触发重启、跨源判定先于令牌判定、
非 JSON body 得 400 `invalid_json`、GET 丢掉非白名单键、仅空白字符串删除键、
非白名单键带空值不删除已有条目、`asset_not_found` 404、`/live2d` 与 `/vendor`
各自的穿越用例、401 响应的 `no-store` 与错误码。

### 5.7 node 行为门在没有 node 的 PATH 下被整组跳过（验证漏洞）

`tests/` 里八份测试用 `shutil.which("node")`，找不到就 `pytest.skip`。这台机器的
`node` 不在 PATH 上（只在 `D:\nvm\v26.13.0`），于是字幕判定、情绪手势、推流层打开、
系统浏览器分支四条真实行为检查一直处于 skipped。门禁报告里只有一个 `s`，
看起来是通过。

修复：新增 `tests/node_runtime.py`，依次读 `SORA_NODE`、PATH、`NVM_SYMLINK`、
`NVM_HOME` 下的各版本目录、`%ProgramFiles%\nodejs`。八份测试改用它之后，
这四条从 skipped 变成真正执行并通过（`35 passed`，0 skipped）。

## 6. 诚实清单

- 管理端窗口由壳自己创建（`WebviewWindow`）。在这台机器上，从壳进程派生系统浏览器的
  四条路都不成立，读数见 §5.1。用户仍然可以在自己的浏览器里打开
  `http://127.0.0.1:<port>/admin`，管理端页面本身没有变化。
- 打包态的窗口验收要 `pnpm tauri build` 产出的壳：`cargo build --release` 的产物
  仍指向开发服务器，用它打包出来的是空白窗。`core/scripts/e2e_desktop_windows.py`
  会把这个情形报成「没量到」。
- 外观设置仍存浏览器 localStorage。管理端窗口与主窗是两个 WebView 档案，
  在管理端改主题与场景，主窗不会跟着变。配置共用这条链路验证的是
  `provider-env.json`，不含外观设置。
- 浏览器保存 `ProviderConfig` 会把表单里所有声明键一起写盘（空字符串删除），
  实测一次保存后配置文件里有 10 个键。这是组件既有语义，与 Rust 的
  `provider_config_set` 一致。
- 真实会话用 `SORA_DATA_ROOT` 指向新建目录、venv python 源码启动，
  没有碰 `%LOCALAPPDATA%\Sora` 下的真实配置与数据库。
- 重启期间的两条 `ERR_CONNECTION_REFUSED` 没有消除，页面恢复后控制台无残留错误。
- 三个历史旅程驱动的是分离后搬到管理端的视图（项目、记忆、提议、设置），需要
  改到 Core 自己托管的管理端页面：`inner-space.e2e.mjs`（`goTo("项目")`、
  `goTo("记忆")`）、`memory.e2e.mjs`（记忆、项目、提议）、
  `life-project.e2e.mjs`（项目、设置）。迁移的形状是：主窗仍走 Vite 开发服务器
  （它要 Tauri 桥的替身），另开一页连 `http://<host>:<port>/admin`，项目与设置的
  步骤改在那一页点。`life-project.e2e.mjs` 已按这个形状改完，2026-11-15 真跑全过：
  `LIFE_PROJECT_E2E_OK`，17 步。中途暴露的是一处顺序问题——候选由步骤成功后的
  观察者在广播**之后**写入（`_announce`: `publish` → `_observe_success`），而壳收到
  广播才读一次 `reflection.candidates`，那一次读会早于候选写进数据库，复查面板于是 30 秒
  没有候选。现在观察者先写、广播后发（`tests/test_activity_step_checkpoint.py` 的
  CP-12 用负对照钉住：换回旧顺序那道门会红）。
  `memory.e2e.mjs` 同样改完并真跑全过：`MEMORY_UI_E2E_OK`（记忆搜索与来源查看、
  事实清单分页与两段式遗忘、项目与提议在管理端那一页、注入样式标签被剥掉、
  390px 下的事实行布局诊断）。它顺带暴露了管理端的一处陈旧读取：常驻的窗只在加载时
  读一次记忆，主窗当初为此专门加了「进入视图时重读」（P-172）。现在打开分区与再点
  当前分区都会重读（事实、好奇心、待批准），`tests/test_user_facts_surface.py` 钉住。
  `inner-space.e2e.mjs`（1761 行，最大的一条）也按同一形状改完了，2026-11-15 真跑
  全过：`INNER_SPACE_E2E_OK`，64 步。主窗仍走 Vite，管理端那一页承担项目、记忆、
  提议与设置。迁移过程里被逼出来的修复：`AutonomyPanel` 的预算网格在窄屏按
  可用宽度换列（三列下限 90px 加标签会顶出面板）、管理端再点当前分区会重挂项目面板
  并重读提议、bridge 增加推定事件的入口（心跳的 `initiative.surface` 不是任何一次
  请求的应答，不订阅就永远停在加载时的那份）、检索的上下文按命中自带的对话取，
  拿不到 jumpToMessage 的界面不再渲染「跳到对话」。主窗 390px 的「页脚压在输入框上」
  也一并修好：语音行的长句在窄屏换成短句（三行折成一行的代价是 38px），输入框与
  语音行之间的间隔在窄屏收一半——两者合起来，输入框底边正好对齐对话区底边（724），
  页脚回到它下面。
- 曾被列进上面这份清单、但本次核对没有驱动那些视图的两个旅程，2026-11-15 复跑：
  `goal.e2e.mjs` → `GOAL_UI_E2E_OK`（12 步），`model-failure.e2e.mjs` →
  `MODEL_FAILURE_UI_E2E_OK`（7 步）。
- `vault-privacy.e2e.mjs` 原先停在自己的 `http://localhost:<port>/` 就绪探测上。
  根因在使用 pnpm 的方式而不在地址：那条旅程用 `spawn("pnpm", ..., { shell: true })`
  起 Vite，而本机的 pnpm 只以 corepack 形式存在，裸名 spawn 找不到。改成直接用 node
  起 Vite、地址统一写 `127.0.0.1` 之后（`busy.e2e.mjs` 早就是这个形状），它跑通了
  **16 步**（`VAULT_PRIVACY_E2E_OK`）；保险库面板的步骤同其他旅程一样改到管理端那一页
  （解锁幕布仍留在主窗）。同一形状的 `ui.e2e.mjs` 与 `sealed-window.probe.mjs` 也一起
  改了。`ui.e2e.mjs` 也迁完了：第 5 步之后驱动的都是设置面板，那一段整体指向管理端
  页面（`page` 从主窗切到 `/admin`），真跑 `UI_E2E_OK`，32 步。`sealed-window.probe.mjs`
  同理：保险库面板读管理端那一页，解锁幕布与聊天往返仍读主窗；改完复跑，探针从
  `VERDICT: NOT-USABLE` 变成 `VERDICT: USABLE`（`unlocked_from_the_ui = true`、
  `vault_db_row_after_unlock_core = 数据库 已加密`、`chat_round_trip_after_unlock = true`、
  `page_errors = []`，磁盘上 `PLAINTEXT -> ENCRYPTED`）。
- 顺带把同一类写法收干净：所有 `core/scripts/e2e_*.py` 包装脚本原先都用裸名 `node`
  起旅程。这台机器上 node 不在 PATH，它们会以 traceback 退出，三种结束标记一个都不打，
  按标记解析的调用方会误判。现在统一经 `sora.toolchain.find_node()` 解析，找不到就打
  `..._NOT_MEASURED` 并退 2（`verify_face_shape.py` 按它自己的成员约定打
  `PERF_MEMBER_SKIPPED`）。`tests/test_e2e_spawn_lookup.py` 钉住这一条，Python 侧的
  `["node", ...]` 与 shell/e2e 的 `spawn("pnpm"|"node"|"npx")` 都拦，两个方向都做了
  负对照（改回裸名 → 变红）。实测不带任何 PATH 附加：`e2e_busy.py` →
  `SHELL_BUSY_E2E_OK`（11 步）、`probe_sealed_window.py` → `SEALED_WINDOW_PROBE_OK`
  / `VERDICT: USABLE`、`verify_face_shape.py` → `MOOD_FACE_OK`。
- 读这些标记的三处也跟着改了，否则「没量到」会被记错：`perf_all.py` 认得
  `*_NOT_MEASURED` 加退出码 2（记 SKIP，不是通过，也不是失败），分类逻辑收进
  `classify()`；`verify_tree.py` 把同一形状记成 `partial:<name>:not-measured`
  （门没做事，但不是产品失败）；`e2e_ui_packaged.py` 把 `*_SKIPPED` / `*_NOT_MEASURED`
  单列成 `PACKAGED_JOURNEY_SKIPPED`，并且当所有旅程都没量到时以
  `PACKAGED_JOURNEY_NOTHING_MEASURED` 退 1——包在一个都没有检查过的产物上不能以 0 收场。
  `tests/test_e2e_spawn_lookup.py` 还钉了生产者一侧：21 处「没量到」的记号都必须是整行的
  全大写记号、且紧跟退出码 2，读法读不出来或退出码不对都变红。
- 主动提议的裁定只在 `shell/src/lib/initiativeVerdict.ts` 一处解析：`allowed` 必须是
  布尔、`reason` 必须是非空字符串，形状不对就抛——读不到就抛，绝不替 Core 编一条
  「不允许」（那会让面板把一次请求失败显示成「暂不出现（时机还没到）」）。主窗的
  `useCompanion` 与管理端的 `useAdminInitiatives` 共用这一份，读法因此只有一条；
  面板的 `data-state` 把「没有判定」（`unknown`）与「判定为不许」（`held`）分开。
  门禁 `tests/test_initiative_verdict_not_fabricated.py` 钉住这三件。每次重读先清空上一轮
  的判定：中途读不到时浮窗与面板都不会拿一个旧判定去推一条已经不该说的提议。
- 分类完整性：`tests/test_packaged_journey_member.py` 里那条机械规则（「旅程是否
  import `coreTarget.mjs`」）此前对不 import 的旅程是静默豁免——`admin.e2e.mjs` 与
  `desktopWindows.e2e.mjs` 都属于这一类。现在多一张「外驱」表，写明它们的 Core 由谁
  提供：前者由 `core/scripts/e2e_admin.py` 的监督进程起一个受管的 Core 并托管已构建的
  管理端页面，后者要一个真 WebView2 窗口由 `e2e_desktop_windows.py` 用 CDP 驱动。
  每一份 `*.e2e.mjs` 必须属于三类之一（走 `coreTarget.mjs`、前端替身、外驱），归不进
  就变红；负对照做过（把 `admin.e2e.mjs` 从那句表里删掉，新门如实变红）。
  登记状况：`e2e_admin.py` 已进性能目录（成员 `shell-admin-e2e`，`gates=True`、
  `long_running=True`、期限 900s）并进 `verify_tree.JOURNEYS`——两次实测 8.0 s 与
  8.3 s（21 条读数，含一次保存配置触发的 Core 重启与页面重连），与 busy 同一量级，
  因此每次树验收都跑；`e2e_desktop_windows.py` 仍只在手册里（要真窗口与便携包）。
  管理端面板那一批断言此前只在 opt-in 的性能组里，是这次分离最容易悄悄坏掉的一面。
  项目 `AGENTS.md` 里「每个脚本都写了运行方式」的说法改成了实际被钉住的那句：
  `verify_tree.py` 点名的脚本每份都写了运行方式，由 `tests/test_script_run_lines.py` 检查。
- `SkillsPanel` 已接入管理端：
  `AdminApp` 的 autonomy 分区直接渲染它，数据层是 `admin/useAdminSkills.ts`，走同一条
  bridge（不另开 WS）；浏览器旅程断言列表或空态渲染、待接占位不再出现。
  `InitiativesPanel` 同样已接入（`admin/useAdminInitiatives.ts`，旅程断言开口模式从 Core
  读回）。`ProjectPanel` 也接进来了：`admin/useAdminProjects.ts` 提供约定、对话模型状态，
  以及「证据来源会话」选择器——管理端没有聊天上下文，跑步骤要显式挑一段会话作证据
  来源。`SettingsPanel` 的记忆半块也接进来了（`admin/useAdminMemory.ts`：用户事实与
  好奇心全走请求）。设置半块（工具批准、身份历史、诊断）也接上了：待批准清单改由
  Core 的新命令 `tool.approvals` 读出（回包沿用 `tool.result`，与 `tool.manifest` 同一
  形状）——审批归工具运行时管，与某一条连接无关，所以问清单比补事件通道更直接；
  「最近工具结果 / 最近打开的链接」是连接内的观察，管理端挂载时如实不显示
  （`show-tool-observations=false`）。
- `desktopWindows.e2e.mjs` 会真的开出三扇窗口并写一份本地数据根，跑完不自动关窗；
  门禁脚本会结束它启动的那个进程，之前手工开的窗口要自己关。
- `shell_lint.py` 与 `shell_build.py` 原先用 `shutil.which("pnpm")` 找 pnpm，
  找不到就打印「pnpm not found on PATH」并**静默跳过**。这台机器的 pnpm 只存在于
  corepack 目录里，所以这两个门在补 PATH 之前一直是跳过状态（跟 node 那八份门
  是同一类问题）。现在定位收在 `sora/toolchain.py`：`SORA_PNPM` > PATH > corepack，
  并且 `pnpm_environment()` 把 node 目录与一份 `pnpm.cmd` 转发脚本放进子进程 PATH，
  因为 `pnpm build` 的脚本里又调用 `pnpm cubism:build` 与 `node`。
  默认 PATH（不额外加任何东西）下实测：

  ```text
  uv run python scripts/shell_lint.py  -> SHELL_LINT_OK
  uv run python scripts/shell_build.py -> shell built; 18 js bundles; SHELL_BUILD_OK
  ```

  负对照：把 PATH 缩到只有 System32、并清掉 NVM_HOME/NVM_SYMLINK 之后，
  `find_node()` 与 `find_pnpm()` 都返回 None，两道门打印新的说明并跳过。
- `acceptance_smoke.py` 等 Core 的 READY 用的是没有超时的 `readline()`，于是这道门
  有「永不返回」这种失败方式。实测：`pin_scratch_root` 把临时根钉到
  `%LOCALAPPDATA%\Sora\scratch` 之后，Python 在该目录下建不出目录（同一个目录用
  PowerShell 建是瞬时的），Core 起不来也不报 READY，烟测就一直挂着——没有读数、
  没有错误、也没有超时。已改成有期限的读取（120 秒），超时后打印 Core 的 stderr
  尾部再判定失败；把那个门禁自建的空目录删掉之后烟测恢复通过：

  ```text
  READY host=127.0.0.1 port=49308 token=[redacted]
  HEALTH {"status":"ok",...,"db_ok":true}
  AUTH hello.ack / HEALTH_TYPE health.state / BAD_AUTH error unauthorized
  STDIO_ISOLATION_OK
  ACCEPT_SMOKE_OK
  ```