# 交互端与管理端分离的实现约定（2026-11-13）

这份文档是四个并行任务共享的唯一约定。每个任务按它实现，不各自改动接口。

## 1. 目标形态

三个各自独立的部署单元：

- **交互端**：Tauri 打包的桌面壳，只留聊天。
- **管理端**：浏览器打开的独立网页，由 Core 托管，页面重新设计。
- **后端**：Core，提供 API 与 WebSocket。

管理端与 Tauri 壳分开部署。交互端不再渲染任何管理视图。

## 2. 接口约定

### 2.1 Core 提供给管理端

`GET /admin/session`

- 同源、loopback 限定：`request.client.host` 必须是回环地址；带 `Origin` 头的请求只在
  它与本服务自身同源时放行（`companion-architecture-v2.md` §ADR-06a 的「同源、回环来源为条件」）；
  `request.url.hostname` 必须是 `127.0.0.1` 或 `localhost`。
- 成功响应 `{"token": "<ws 鉴权令牌>"}`，带 `Cache-Control: no-store`。
- 失败响应 403 `{"status": "rejected", "error": {"code": "local_bridge_only"}}`。
- **端点不返回 host 与 port**：管理端页面从 `window.location` 自行读取。

`GET /admin` 与 `GET /admin/`

- 返回管理端 HTML（`admin.html`）。
- 产物目录优先级：`SORA_ADMIN_DIST` > 打包态 exe 旁边的 `admin-dist` > 仓库内
  `shell/dist`。冻结成 onedir 之后 `__file__` 落在 `_internal` 里，仓库内那份
  并不存在；少了第二条，安装版点「管理」只会拿到 404。
- 产物不存在时返回 404 `{"status": "rejected", "error": {"code": "admin_not_built"}}`。

`GET /admin/assets/{path}`

- 服务同一目录下的 `assets/` 静态文件，路径必须限制在该目录内。

`GET /themes/{path}`、`GET /live2d/{path}`、`GET /vendor/{path}`

- 管理端页面之外另挂的三个静态目录：主题素材、Live2D 模型、vendored core。目录名限定在
  白名单 `_STATIC_DIRS`，路径同样锁在各自目录内，越界回 `asset_out_of_scope`。

### 2.2 前端 bridge

`shell/src/lib/adminBridge.ts` 导出：

```ts
export interface AdminBridge {
  authed: Ref<boolean>;
  error: Ref<string | null>;
  request(type: string, payload?: Record<string, unknown>): Promise<Record<string, unknown>>;
  onEvent(handler: (type: string, payload: Record<string, unknown>) => void): () => void;
  providerConfigGet(): Promise<Record<string, string>>;
  providerConfigSet(values: Record<string, string>): Promise<string[]>;
  restartCore(): Promise<void>;
  close(): void;
}
export function createAdminBridge(): AdminBridge;
```

- 从 `window.location` 取 `hostname` 与 `port`。
- `fetch("/admin/session")` 取 token；失败时写入 `error`，`authed` 保持 false。
- 连接 `ws://<hostname>:<port>/ws`，首条消息为
  `{"v": 1, "revision": 0, "type": "auth", "payload": {"token": ...}}`。
- `request` 用自增 `id` 与响应的 `reply_to` 配对，30 秒超时后以可见错误拒绝。
- `send` 发出不等响应。

### 2.3 交互端打开管理端

交互端「管理」按钮打开 `http://127.0.0.1:${status.ready.port}/admin`。
`status` 来自 `invoke("core_status")`，其 `ready.port` 是 Core 的 IPC 端口。
用 `window.open(url, "_blank")`；`ready` 为空时按钮禁用并给出说明。

## 3. 写范围归属（互不重叠）

| 任务 | 允许写的文件 |
|---|---|
| A 交互端精简 | `shell/src/App.vue`、`shell/src/components/AppNavigation.vue` |
| B 管理端页面 | `shell/admin.html`、`shell/src/admin.ts`、`shell/src/AdminApp.vue`、`shell/src/admin/**`、`shell/vite.config.ts` |
| C 连接桥与 Core | `shell/src/lib/adminBridge.ts`、`core/src/sora/gateway/admin.py`、`core/src/sora/ipc/server.py`、`tests/test_admin_session.py` |
| D 门禁与文档 | `tests/test_shell_split.py`、`tests/test_shell_testid_inventory.py`、`docs/compose/spec/shell-testid-inventory-20261025.md`、`docs/compose/spec/admin-split-20261113.md`、`docs/spec/companion-architecture-v2.md` |

组件文件 `shell/src/components/*.vue` **一律不得删除**：管理端会复用它们作为内容块，
钩子账本也扫描这些源码文件。

## 4. 必须保留的门禁

- `tests/test_stream_overlay.py`：`App.vue` 里必须有 `data-testid="open-stream-overlay"` 与
  `toggleOverlayWindow`；`StreamOverlay.vue` 里不能有 `ChatPane` / `composer` / `send-button`。
- `tests/test_shell_testid_inventory.py`：扫描 `shell/src` 下所有 `data-testid`。新增钩子要归桶，
  并同步 `docs/compose/spec/shell-testid-inventory-20261025.md` 里的数字。
  **本轮管理端页面不新增 `data-testid`**，用 `data-admin-*` 属性代替。
- `tests/test_core_context_contract.py`：Core 侧新增 `ctx` 属性要登记。
- `tests/test_architecture_layers.py`：Core 分层，`core/src/sora` 只向同层或更低层 import。
- `scripts/shell_lint.py`（ESLint）、`scripts/shell_build.py`（Vite 构建，只断言非空）、
  `vue-tsc --noEmit`、`uv run ruff check src ../tests scripts`。

## 5. 语言与行为规则（AGENTS.md）

- 注释用中文，术语与标识符保留英文原名。
- AGENTS.md 里列出的用词限制全部适用；不要总结或总起，不要用对比句式做无谓说明。
- 不用 try-except 包裹 import；不使用 mock 或替身来绕过验证；编写的代码要 fast-fail。
- 不擅自进入 plan mode；不使用 Git 回滚；不用程序化方式批量改代码。
- Python 文件开头不加 docstring 或 shebang。

## 6. 本轮诚实边界

管理端静态产物由 Core 托管，需要 `pnpm build` 先产出 `shell/dist/admin.html`。
浏览器 e2e 旅程依赖真实 Core 与真实浏览器，本轮只做静态门禁与 Python 测试，
真实窗口验收记在切片文档里。
