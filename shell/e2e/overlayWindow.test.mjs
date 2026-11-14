// 推流层的窗口判定（R6b）。
// 由 tests/test_stream_overlay.py 派生 node 运行：真实 import overlayWindow.ts。
import assert from "node:assert/strict";

import { OVERLAY_LABEL, OVERLAY_PAGE, overlaySupported } from "../src/stream/overlayWindow.ts";

assert.equal(OVERLAY_LABEL, "stream-overlay");
assert.equal(OVERLAY_PAGE, "overlay.html");
assert.equal(overlaySupported({}), false);
assert.equal(overlaySupported({ __TAURI_INTERNALS__: {} }), true);

console.log("STREAM_OVERLAY_OK");
