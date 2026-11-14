---
feature: admin-split
status: 切片报告（静态门禁、真实 Core HTTP 端点与构建均已验证，浏览器窗口验收未做）
updated: 2026-11-13
---

# 交互端与管理端分离（2026-11-13）

## 1. 三个部署单元

| 单元 | 交付形态 | 入口 |
|---|---|---|
| 交互端 | Tauri 打包的桌面壳，只留聊天 | `shell/index.html` → `shell/src/main.ts` → `shell/src/App.vue` |
| 管理端 | 浏览器打开的独立网页，页面重新设计 | `shell/admin.html` → `shell/src/admin.ts` → `shell/src/AdminApp.vue` |
| 后端 | Core，提供 API 与 WebSocket | `core/src/sora`，loopback 动态端口 |

交互端与管理端分开部署。交互端不再渲染 `detail-scroll` 容器与七个管理视图
（`channels` / `projects` / `copresence` / `initiatives` / `skills` / `memory` / `settings`），
管理端页面由 `shell/vite.config.ts` 的第二个 `rollupOptions.input` 打包。
`shell/src/App.vue` 保留推流层入口 `data-testid="open-stream-overlay"` 与
`toggleOverlayWindow`，保留 `vault-unlock-screen` 及三个解锁钩子
`vault-unlock-screen`、`vault-unlock-password`、`vault-unlock-submit`。
`shell/src/components/*.vue` 全部保留，管理端复用它们作为内容块，钩子账本也扫描它们。

## 2. Core 侧 /admin/session 与静态托管

`core/src/sora/gateway/admin.py` 的 `register_admin_routes` 注册三条路由：

- `GET /admin/session`：同源、loopback 限定。`request.client.host` 必须是回环地址，
  带 `Origin` 头的请求被拒绝，`request.url.hostname` 必须是 `127.0.0.1` 或 `localhost`。
  成功响应 `{"token": "<ws 鉴权令牌>"}`，带 `Cache-Control: no-store`；失败响应 403
  `{"status": "rejected", "error": {"code": "local_bridge_only"}}`。响应体不返回 host 与 port。
- `GET /admin` 与 `GET /admin/`：返回 `admin.html`。产物目录由 `SORA_ADMIN_DIST` 指定，
  缺省取仓库内 `shell/dist`；产物缺失时返回 404
  `{"status": "rejected", "error": {"code": "admin_not_built"}}`。
- `GET /admin/assets/{path}`：服务同一目录下 `assets/` 的静态文件，
  `resolve_asset` 要求解析后的路径仍在 `assets/` 目录内。

## 3. bridge 的取令牌链路

`shell/src/lib/adminBridge.ts` 导出 `createAdminBridge()`：

1. 从 `window.location` 读取 `hostname` 与 `port`，地址不取自端点响应。
2. `fetch("/admin/session")` 取令牌；失败时写入 `error`，`authed` 保持 false。
3. 连接 `ws://<hostname>:<port>/ws`，首条消息为
   `{"v": 1, "revision": 0, "type": "auth", "payload": {"token": ...}}`。
4. `request` 用自增 `id` 与响应的 `reply_to` 配对，30 秒超时后以可见错误拒绝；
   `send` 发出不等响应；`close` 收尾。

`shell/src/admin/useAdminSession.ts` 用 `createAdminBridge()` 组装
`authed`、`error`、`send`、`request`，并在鉴权后读一次 `health.get` 拿 Core 版本。
令牌经同源响应体交付，不进 URL、不进日志，不开公网网关；WS 鉴权沿用 ADR-06 的首条
`auth` 消息。

## 4. 交互端「管理」按钮

`status` 来自 `invoke("core_status")`，`ready.port` 是 Core 的 IPC 端口。
`adminPort` 由 `status.value?.ready?.port` 计算，「管理」按钮带 `data-admin="open-admin"`，
用 `window.open(url, "_blank")` 打开 `http://127.0.0.1:${port}/admin`；
`adminPort` 为空时按钮禁用并给出说明。外观入口打开 `/admin#appearance`，
定位到管理端的外观分区。

## 5. 管理端页面的分区与信息层级

`shell/admin.html` 是不透明底的独立页面，`shell/src/admin.ts` 挂载
`shell/src/AdminApp.vue` 并引入 `theme.css`。页面分三层：左侧 `AdminSidebar`
按五组导航（运行状态 / 连接与服务 / 她的内容 / 播出与呈现 / 维护）列出八个分区 id
`overview` / `channels` / `models` / `memory` / `autonomy` / `broadcast` /
`appearance` / `system`；顶部状态条给出鉴权徽章、Core 版本与重新载入按钮；
`AdminSection` 按当前分区渲染内容块，错误横幅单独占一层。分区 id 清单在
`shell/src/admin/sections.ts` 注册，`ADMIN_DEFAULT_SECTION` 为 `overview`；
`window.location.hash` 决定打开的分区，`hashchange` 事件同步分区状态，
交互端用 `#appearance` 进入外观分区。

内容块复用 `shell/src/components/` 下保留的面板：`ChannelsPanel`、
`ProviderConfig`、`AudioSettings`、`VaultPanel`、`AutonomyPanel`、
`AppearanceSettings`、`CoPresencePanel`，以及 `AdminOverview`。
`memory`、`autonomy`、`system` 三个分区另有 `AdminReadonlySummary` 的只读摘要。
页面用 `data-admin-*` 属性，不新增 `data-testid`；`AdminApp.vue` 不含
`ChatPane` / `composer` / `send-button`。

## 6. 结构门禁覆盖的事实

`tests/test_shell_split.py` 全部用 `Path.read_text` 读真实源码，逐项断言：

- `App.vue` 的 `detail-scroll` 容器消失、七个 `view === '<id>'` 渲染条件消失、
  六个管理面板组件名不再出现；
- `App.vue` 的推流层入口、`toggleOverlayWindow`、解锁界面与三个解锁钩子仍在；
- `App.vue` 含 `admin`、`status` 与 `ready.port` 链（允许 `?.` 写法）、
  `/admin` 与 `window.open`；
- `shell/admin.html` 含 `src="/src/admin.ts"`，`shell/src/admin.ts` 引入 `AdminApp`
  与 `theme.css`，`shell/src/AdminApp.vue` 存在且非空；
- `shell/vite.config.ts` 的 `rollupOptions.input` 含 `admin: "admin.html"`；
- `AdminApp.vue` 不含聊天界面、含八个分区 id、含 `location.hash` 读取逻辑；
- `shell/src/lib/adminBridge.ts` 导出 `createAdminBridge`；
- `core/src/sora/gateway/admin.py` 含 `/admin/session` 与 `admin_not_built`；
- `shell/src/components/` 下十二个关键组件文件仍在。

## 7. Verification

在 `core/` 下执行：

| 命令 | 读数 |
|---|---|
| `uv run ruff --version` | `ruff 0.16.8`，退出码 0 |
| `uv run ruff check src ../tests scripts` | `All checks passed!`，退出码 0 |
| `uv run pytest -q -c pyproject.toml ../tests/test_shell_split.py ../tests/test_shell_testid_inventory.py ../tests/test_stream_overlay.py` | 末轮 `24 passed in 9.82s`，退出码 0；产物写入过程中的读数依次为 `9 failed, 15 passed`、`3 failed, 21 passed`、`1 failed, 23 passed` |
| `uv run pytest -q -c pyproject.toml ../tests/test_shell_testid_inventory.py` | `4 passed in 10.41s`，退出码 0 |
| `uv run python scripts/doc_claims.py` | `DOC_CLAIMS_OK`：32 个索引、65 个迁移、62 个脚本、79 个测试文件，退出码 0 |
| `uv run python scripts/shell_lint.py` | `SHELL_LINT_OK`，退出码 0 |
| `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`，`shell/dist/assets` 下 18 个 js bundle，退出码 0 |
| `uv run python scripts/acceptance_smoke.py` | `ACCEPT_SMOKE_OK`，退出码 0 |
| 整合阶段综合 pytest（14 个文件） | `125 passed, 2 warnings in 71.40s`，退出码 0 |
| `pnpm exec vue-tsc --noEmit`（`shell/`） | exit 0，零错误 |
| `pnpm lint`（`shell/`） | exit 0，零警告零错误 |
| `uv run pytest -q -c pyproject.toml ../tests/test_admin_session.py` 等 4 个文件 | `75 passed, 2 warnings in 39.85s`，退出码 0 |

末轮 `24 passed` 的分布：`tests/test_shell_split.py` 11 条、
`tests/test_shell_testid_inventory.py` 4 条、`tests/test_stream_overlay.py` 9 条。
A 的 `shell/src/App.vue`，B 的 `shell/admin.html`、`shell/src/admin.ts`、
`shell/src/AdminApp.vue`、`shell/vite.config.ts`，以及 C 的
`shell/src/lib/adminBridge.ts`、`core/src/sora/gateway/admin.py` 均已写入；
结构门禁里等待兄弟任务产物的九条断言全部转绿，末轮没有等待中的断言。

钩子账本数字未变：`docs/compose/spec/shell-testid-inventory-20261025.md` 里的
「钩子总数 316 条 / 被旅程引用 214 条 / 待覆盖 1 条」与各桶条数仍与
`tests/test_shell_testid_inventory.py` 的扫描结果一致。
交互端移除的模板块里没有 `data-testid`，保留的组件文件让钩子仍在源码里，
旅程引用扫描读的是 e2e 源码文本，因此数字不变。整合阶段把该文档第 25 行表格里
`NO_HARDWARE_OR_PROFILE` 的条数由 13 同步为 14（与第 38 行及桶清单一致），
复跑账本门禁 `15 passed`。

整合阶段另用真实 Core 进程验证了管理端的 HTTP 面（读数取自一次真实启动，
`SORA_DATA_ROOT` 指向新建目录、`SORA_ADMIN_DIST` 指向 `shell/dist`）：

```text
READY port=53911 token_len=43
GET /admin                      -> 200, 标题与 /assets/ 入口都在
GET /admin/session              -> 200, token 与 READY 行一致, 响应体只有 token
                                   Cache-Control: no-store
GET /admin/session (+ Origin)   -> 403 local_bridge_only
GET /admin/assets/<js>          -> 200, 84392 字节
GET /admin/assets/<traversal>   -> 403 asset_out_of_scope
```

`Cache-Control` 由 `resp.headers.get` 读得 `no-store`；响应头名字在 urllib 里是
小写 `cache-control`，用 `dict(headers).get("Cache-Control")` 会读成空值，
这是客户端读法，实现里的响应头确实存在。

## 8. 诚实清单

- 真实浏览器窗口验收未做：整合阶段启动了真实 Core 并验证了 `/admin`、
  `/admin/session`、`/admin/assets/*` 的 HTTP 行为（见 §7），但没有打开真实浏览器
  窗口，没有验证页面取到令牌后建立 WS、渲染八个分区与面板。管理端的
  `adminBridge.ts` 只做了 `vue-tsc` 与 ESLint 静态检查，没有跑通一次真实
  WS 的 request/reply；`tests/test_admin_session.py` 测的是只注册 HTTP 路由的最小 app。
- 管理端 e2e 钩子本轮未补：管理端页面用 `data-admin-*` 属性，没有新增
  `data-testid`；针对 `/admin` 的浏览器旅程脚本没有写。
- `shell/e2e/appearance.e2e.mjs` 约 223–275 行依赖主窗「外观与主题」按钮打开设置
  面板，并按 `.settings-tabs` 与 `.appearance-settings` 断言：223、234 行点击该按钮，
  261、273 行用 `.settings-tabs` 找分类按钮，272 行断言 `.appearance-settings`
  计数为 0。交互端分离后这些真实浏览器旅程会失效。本轮不修改 e2e 脚本；
  e2e 旅程需要在管理端页面稳定后重新核对并改写，本轮只跑静态门禁与 Python 测试。
- 部分面板只做只读摘要：`AdminReadonlySummary` 在 `memory-capacity`、
  `autonomy-initiatives`、`autonomy-projects`、`autonomy-skills`、
  `system-diag`、`system-lineage` 六处只发一条命令并列出应答字段；
  `pending-panel` 指向的 `SettingsPanel`、`InitiativesPanel`、`ProjectPanel`、
  `SkillsPanel` 完整操作面板留了禁用按钮，本轮没有接入。面板里的写入、
  开关与提交操作本轮没有验证，静态门禁也没有覆盖这些行为。
- Provider 配置与 QQ 身份采纳已补齐：分离时 `ProviderConfig.vue` 与 `ChannelsPanel.vue`
  走 `isTauri()` / `invoke`，浏览器里停用。后续按
  `docs/compose/spec/admin-shared-config-20261113.md` 加了 Core 的
  `/admin/provider-config` 与 `/admin/restart` 端点，两个组件增加可选 `backend` prop，
  管理端传入基于 `adminBridge` 的实现，桌面端 `invoke` 路径保留。
  真实 Core 端到端探针已验证配置写入、DPAPI 形状、桌面端读回与重启退出；
  真实浏览器窗口点保存与采纳仍未验收。
- 静态托管依赖 `pnpm build` 产物：Core 从 `shell/dist`（或 `SORA_ADMIN_DIST`
  指定的目录）读取 `admin.html` 与 `assets/`，产物缺失时 `/admin` 返回
  `admin_not_built`。整合阶段跑了 `shell_build.py` 并确认 `shell/dist/admin.html`
  存在，端到端探针通过该页面与 assets 端点。
  冻结产物下的解析原先只看到仓库路径：`admin_dist_dir()` 在 PyInstaller onedir 里
  会解析到不存在的 `shell/dist`，`package_portable.py` 也没有复制管理端产物，
  于是便携包点「管理」得到 404。已改为冻结时优先取 exe 旁边的 `admin-dist`，
  并让打包脚本复制产物、缺少 `admin.html` 时拒绝打包；
  `tests/test_admin_session.py::test_frozen_core_finds_the_packaged_admin_page`
  固定这一条。真实便携包没有构建并点击验证。
- 结构门禁只核实源码里的静态事实；本轮未放宽断言、未改写兄弟任务的文件、
  未使用替身。
