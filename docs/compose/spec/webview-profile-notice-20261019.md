---
feature: webview-profile-notice
status: 已实现并真渲染（appearance e2e 14 步，含渲染与关闭；ui 12 步、vault 16+6 步全过）
updated: 2026-10-19
baseline: HEAD 20e7129 + 本片改动
---

# P-07：WebView2 档案目录被切换时，用户现在会被告知

## 1. 问题

本机实测（gui-failure / webview-data-dir 切片）：壳进程默认的 WebView2 档案目录不可写，
`run()` 会把 `WEBVIEW2_USER_DATA_FOLDER` 指到 `<data_root>/webview`——否则**窗口根本起不来**。
取舍是刻意的（能起来 > 沿用旧档案），但它同时换掉了 `localStorage` 与缓存：
用户的本地界面偏好会从新档案开始，而此前**没有任何告知**（P-07）。

## 2. 改法（沿用项目已有的边界规则）

**Rust 只携带结构化事实，中文句子归 shell**（与 coreErrorText 同一条规则）：

- `core_process.rs` 新增 `WebviewDataDirNotice { kind, fallback, default }`，
  `CoreStatus` 增加 `#[serde(default)] pub webview_data_dir: Option<...>`
  ——旧调用方/既有 e2e 桥 mock 不带该字段也能解析（有单测）；
- `lib.rs` 的 `apply_webview_data_dir_override` 在 `UseFallback` / `Unavailable` 分支
  把决定存进进程级一槽（`WEBVIEW_DATA_DIR_NOTICE`）；`core_status` / `core_restart`
  回包时附上。**没有新增 invoke 命令**，所以既有 e2e 的桥 mock 全部不用改；
- shell `useCompanion`：`CoreStatus` 加字段，`webviewNotice` computed 把
  `fallback` / `unavailable` 映射成两句中文 + 路径 detail；
- `App.vue`：`data-testid="webview-data-dir-notice"`，`role="status"`（不是 alert——
  应用是能用的），可「知道了」关闭（本会话内不再出现）。

文案：
- fallback：「桌面窗口的档案目录已切到数据目录：默认位置不可写，本地界面偏好（主题缓存等）
  会从新档案开始。（<fallback 路径>）」
- unavailable：「默认档案目录与回退目录都不可写，桌面窗口可能无法显示。（<fallback 路径>）」

## 3. 真渲染

`appearance.e2e.mjs` 的桥 mock 在 `window.__webviewNotice` 为真时让 `core_status`
返回受限机器形状；旅程在 onboarding 完成后注入并等待（shell 2.5s 轮询，无需刷新）：

```text
PASS  a moved webview profile directory is reported, not silent
      （文本含「档案目录已切到数据目录」、D:/Sora/webview、「本地界面偏好」）
PASS  the webview profile notice is dismissible
...
APPEARANCE_UI_E2E_OK（14 步，原 12 + 2）
```

截图：`dist/appearance-e2e/webview-profile-notice.png`。

## 4. 测试

- Rust（`core_process` tests，+2）：缺字段的旧 `CoreStatus` JSON 仍可反序列化
  （`webview_data_dir = None`）；notice 序列化为结构化数据且**不含中文**。
  `cargo test`：**55 passed**（原 53）。
- Python `tests/test_webview_profile_notice.py`（4 项）：Rust 结构字段齐全且无中文、
  shell 两句中文映射、通知是可关闭的 status 而不是 alert、旅程两步骤仍在。
- e2e：appearance **14 步**、ui **12 步**、vault **16+6 步** 全过。

## 5. 诚实边界

- 只在**注入的 mock 形状**下真渲染；本机没有第二台「默认可写」的机器，无法在真实的
  「切换发生」现场截图（受限环境是唯一实测环境，与 webview-data-dir 切片同一限制）。
- 「默认可写 → 不切换 → 不显示通知」这条分支只有单测（plan 的 `KeepDefault`）与
  `core_status.webview_data_dir = None` 的 Rust 单测覆盖，没有真机端到端。
- 文案只说明「会从新档案开始」，**不承诺**迁移旧 localStorage（没做）。
- 没有给 unavailable 形状做真渲染（同一 mock 分支可扩展，但本机无法构造）。

## 6. Verification

```powershell
cd shell/src-tauri; cargo test          # 55 passed
cd ../..; cd shell; pnpm build          # vue-tsc + vite, exit 0
cd ../core
uv run python scripts/e2e_appearance.py # 14 PASS, APPEARANCE_UI_E2E_OK
uv run python scripts/e2e_ui.py         # 12 PASS
uv run python scripts/e2e_vault_privacy.py
uv run pytest -q -c pytest.ini ../tests/test_webview_profile_notice.py   # 4 passed
```
