"""P-07: a moved WebView2 profile directory must be reported, not silent.

WHY THIS EXISTS
---------------
Measured 2026-10-16/19 (gui-failure and webview-data-dir slices): on this machine the
default WebView2 profile directory is not writable by the shell process, so `run()`
points WebView2 at `<data_root>/webview` -- otherwise no window appears at all. The
trade is deliberate (a window beats reusing the old profile) but it replaces
`localStorage` and the profile cache: the user's local UI state starts over, silently.
P-07 recorded that gap.

The fix keeps the boundary rule used everywhere else: **Rust carries the structured
fact** (kind + paths), **the shell owns the Chinese sentence**, and the notice is
dismissible (the app works -- this is not an error).

These checks pin the wiring; the rendered half is `shell/e2e/appearance.e2e.mjs`
(mock answers `core_status` with the restricted-machine shape, then asserts the
visible text and that it can be dismissed).
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
APP = REPO / "shell" / "src" / "App.vue"
JOURNEY = REPO / "shell" / "e2e" / "appearance.e2e.mjs"
RUST = REPO / "shell" / "src-tauri" / "src" / "core_process.rs"


def test_rust_carries_the_fact_and_no_user_facing_chinese() -> None:
    source = RUST.read_text(encoding="utf-8")
    assert "pub struct WebviewDataDirNotice" in source
    field = source.split("pub struct WebviewDataDirNotice", 1)[1].split("}", 1)[0]
    for needle in ("pub kind: String", "pub fallback: String", "pub default: Option<String>"):
        assert needle in field, f"the notice lost a field the UI maps: {needle}"
    assert not re.search(r"[\u4e00-\u9fff]", field), (
        "Rust must not invent user-facing Chinese; the shell maps kind -> sentence"
    )
    # Optional so older callers (and the e2e bridge mocks that predate it) still parse.
    assert "#[serde(default)]" in source
    assert "pub webview_data_dir: Option<WebviewDataDirNotice>" in source


def test_the_shell_maps_both_kinds_to_chinese_sentences() -> None:
    companion = COMPANION.read_text(encoding="utf-8")
    assert "档案目录已切到数据目录" in companion, "the fallback sentence is gone"
    assert "都不可写" in companion, "the unavailable sentence is gone"
    assert "webview_data_dir" in companion
    # The raw kind must never be the rendered sentence.
    assert 'sentence: notice.kind' not in companion


def test_the_notice_is_dismissible_and_not_an_error_banner() -> None:
    app = APP.read_text(encoding="utf-8")
    assert 'data-testid="webview-data-dir-notice"' in app
    assert "知道了" in app and "webviewNoticeDismissed" in app
    assert 'role="status"' in app.split('data-testid="webview-data-dir-notice"', 1)[0][-200:], (
        "a working app with a moved profile is a status, not an alert"
    )


def test_the_journey_renders_and_dismisses_it() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert "a moved webview profile directory is reported, not silent" in journey
    assert "the webview profile notice is dismissible" in journey
    assert "__webviewNotice" in journey, (
        "the journey must inject the restricted-machine shape through core_status"
    )
