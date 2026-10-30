---
feature: P-378 那四个「从没跑过」的脚本——三个跑过了，native 那一层拿到 15 PASS / 0 FAIL / 1 SKIP
status: done；两个探针实跑通过，`native_selfcheck` 经打包流程实跑（PARTIAL：1 项未量到）
updated: 2026-10-30
---

# P-387 那四个从没跑过的脚本

## 1. 边界

P-378 §6：

> **没实跑的四个**：`test_flakiness.py`（会连续起 pytest，耗时）、`probe_conversion_rollback_archive.py`、
> `probe_privacy_encrypt_gap.py`（要转换产物）、`native_selfcheck.py`（要打包后的浮窗）。
> **这四个只过了 `py_compile` 与 ruff。**

## 2. 两个探针：都能自己搭台子

```
$ uv run python scripts/probe_conversion_rollback_archive.py
USER_IS_TOLD: yes
CONVERSION_ROLLBACK_ARCHIVE_MEASURED          EXIT=0

$ uv run python scripts/probe_privacy_encrypt_gap.py
after boot1: db=PLAINTEXT
stage_conversion: {'staged': True, 'restart_required': True}
after vault created: db=PLAINTEXT
after unlock: {'unlock_error': None, 'state': 'unlocked'} db=CIPHERTEXT
PROBE_ONE_MISSING_CALL                        EXIT=0
```

两个都自己建 data dir、自己起 Core（P-378 加的那行 pin 就在这些 `main()` 的第一行），
**不需要外部产物**——之前「要转换产物」的猜测是错的。

## 3. `native_selfcheck`：经打包流程真跑了一次

它要一个 **portable 包**（`--package`），而 `scripts/package_portable.py` 就是把
`shell/src-tauri/target/release/sora-shell.exe` 与 `core/dist/sora-core` 摆成安装后的样子、
**并在最后一步调用它**。两个前置产物都在（shell exe 10-22、Core exe 今天 04:58 由 P-384 重建），
所以这一片跑的是**整条打包路径**，不只是那个探针：

```
$ uv run --project core python scripts/package_portable.py
...
CHECK probe.package PASS Sora.exe in ...\dist\sora-portable
CHECK probe.dpi_aware PASS SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)
CHECK float.size PASS outer=570x900 expected=570x900 dpi=144
CHECK float.topmost PASS / float.no_taskbar PASS / float.hit_test PASS
CHECK drag.platform_ok PASS PAGES 2
CHECK clickthrough.bit PASS / float.no_taskbar_clickthrough PASS / clickthrough.effect PASS
SHOT_SAVED ...\native-float-shot.png (float rect only)
SELFCHECK_PARTIAL 1 check(s) skipped
PACKAGE_EXIT=0
```

计数：**15 PASS / 0 FAIL / 1 SKIP**。跳过的是：

```
CHECK drag.input_reaches SKIP  the float could not be brought to the foreground, so a
synthetic click cannot reach its page: the reading was never taken
```

**这是「没量到」，不是「通过」**（AGENTS.md：`native_selfcheck` 退出码 2=没量到 / 3=有跳过，
「没量到」不是「通过」）。探针自己的日志也早写下了原因（2026-07-21 量过）：
注入的鼠标移动确实到达了页面、平台也接受了拖动请求，**但窗口不移动**——限制在合成输入，
**需要一个人用真鼠标拖一次**。所以这一项**只能由人**完成，这一片没有假装它过了。

## 4. 第四个：仍然没跑，以及为什么

`test_flakiness.py` 的设计就是**连续起 N 次 pytest**（`--runs` / `--budget`）。
`--runs 1` 就是一次全量（这台机器 ~750 s），而它的价值是**抖动**——跑一次说明不了抖动，
跑多次又远超一片的时间。**这一片没有跑它，并在边界里写明。**

## 5. 顺手看到的一件事

`dist/` 下有 **43 个 `sora-portable-N`** 加一个 `sora-portable`（全部 git-ignored）。
打包流程每次都会新建一个，**没有谁负责清理**——和 P-384 那个 `sora-run-*` 是同一类问题，
只是这一片没有量它的体积，也没有动它。

## 6. 门

```
$ uv run python scripts/probe_conversion_rollback_archive.py   → CONVERSION_ROLLBACK_ARCHIVE_MEASURED (0)
$ uv run python scripts/probe_privacy_encrypt_gap.py           → PROBE_ONE_MISSING_CALL (0)
$ uv run --project core python scripts/package_portable.py     → PACKAGE_EXIT=0, 15 PASS / 0 FAIL / 1 SKIP
```

## 7. 边界

- **`drag.input_reaches` 仍然没有读数**：需要人用真鼠标把浮窗拖一次；这一片只把它标成 SKIP。
- **`test_flakiness.py` 仍然没跑**（见 §4）。
- **`dist/` 里 43 个 portable 包没有清理**（见 §5），也没有量它们占多少。
- **这次打包用的是「今天的 Core + 10-22 的 shell exe」**：shell 源码这一片没有动，所以没有重建它。
- **agnes 生成仍 503 队列满**；**音频路线仍等你的决定**。
