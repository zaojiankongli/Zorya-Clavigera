# 语音所有权：当前可见窗口朗读 — 2026-11-03

主窗与浮窗各自持有一个 `useCompanion` 实例、各自的 WebSocket 与消息状态；
两边都会收到同一条 `conversation.message` 广播。自动朗读的 watcher 原先没有
窗口所有权门，同一句话会被合成两次并在两个 webview 各播放一次。桌面陪伴
模式下主窗隐藏，固定由主窗朗读又会让唯一可见的浮窗保持沉默。

## 范围

- `shell/src/composables/useCompanion.ts`：新增 `options.isVoiceOwner`
  （默认 `() => surface === "main"`，覆盖浏览器预览与单窗调用）。自动朗读
  watcher 在合成之前执行 `if (!isVoiceOwner()) return;`。手动语音输入
  （`startTalk`）不受此门（用户自己发起，不属于自动朗读）。
- `shell/src/App.vue` / `shell/src/FloatApp.vue`：把各自 `useBodySurface`
  的 `active`（原生 body primary 等于自身 surface）作为所有权传入。
- `tests/test_speech_ownership_window.py`（4 条）：门在合成与 `spoken.add`
  之前；默认所有权归主窗；两个窗口各自上报原生可见性；手动输入路径不含此门。

## 语义

- 所有权来源是 Rust 侧的原生 `body primary`：`body_switch` 同时只让一个
  窗口可见，`body_status` 与 `body-surface` 事件把它广播给两个 webview。
- 同一时刻最多一个窗口朗读；两个窗口都隐藏时 primary 为 `hidden`，没有
  声音，也不会为看不见的界面消耗 TTS。
- 浏览器预览没有原生窗口状态，`useBodySurface` 让每个 surface 的
  `primary` 等于自身；e2e 每条旅程只打开一个窗口，行为与桌面一致。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_speech_ownership_window.py`
  → 4 passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_float.py && uv run python scripts/e2e_ui.py`
  → float 6 步、ui 32 步全 PASS。
- 全量套件：`cd core && uv run pytest -q` → 4305 passed / 10 skipped。
  唯一与这片相关的红是 `test_screen_presence.py` 按字面量断言
  `useCompanion("main")`；本片给调用加了所有权参数后该断言失效，已按实际形状
  （`useCompanion("main"`）更新。另有三条计时类红（`test_memory_retrieval`
  一条、`test_tool_reliability` 两条 watchdog）单跑均通过，属并发负载下的抖动。

## 诚实清单（未做项）

- 朗读归属没有可听断言；验证在源码门与旅程回归层。
- 原生窗口切换本身由 Rust 的 `cargo test` 与桌面使用覆盖，浏览器 e2e 不经过
  Tauri 的 `body_switch`。
