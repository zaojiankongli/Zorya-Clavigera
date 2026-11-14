// 打开管理端的两条路径（R6c）。
// 由 tests/test_shell_split.py 派生 node 运行：真实 import systemBrowser.ts。
import assert from "node:assert/strict";

import {
  ADMIN_WINDOW_LABEL,
  adminPageUrl,
  openAdminPage,
  runsInTauri,
} from "../src/lib/systemBrowser.ts";

assert.equal(runsInTauri({}), false);
assert.equal(runsInTauri({ __TAURI_INTERNALS__: {} }), true);
assert.equal(adminPageUrl(1234), "http://127.0.0.1:1234/admin");
assert.equal(adminPageUrl(1234, "appearance"), "http://127.0.0.1:1234/admin#appearance");

// Tauri：开壳自己的窗口，window.open 一次都不许调用。
{
  const windows = [];
  const tabs = [];
  await openAdminPage(1234, "appearance", {
    globals: { __TAURI_INTERNALS__: {} },
    openWindow: (url, label) => {
      windows.push([url, label]);
      return Promise.resolve();
    },
    openTab: (url) => {
      tabs.push(url);
      return null;
    },
  });
  assert.deepEqual(windows, [["http://127.0.0.1:1234/admin#appearance", ADMIN_WINDOW_LABEL]]);
  assert.deepEqual(tabs, [], "Tauri 里不可以用 window.open");
}

// 浏览器：开新标签页，壳窗口不被创建。
{
  const windows = [];
  const tabs = [];
  await openAdminPage(1234, undefined, {
    globals: {},
    openWindow: (url, label) => {
      windows.push([url, label]);
      return Promise.resolve();
    },
    openTab: (url) => {
      tabs.push(url);
      return { closed: false };
    },
  });
  assert.deepEqual(tabs, ["http://127.0.0.1:1234/admin"]);
  assert.deepEqual(windows, []);
}

// 弹窗被拦截：必须抛错，让调用方把原因说出来。
{
  await assert.rejects(
    () =>
      openAdminPage(1234, undefined, {
        globals: {},
        openWindow: () => Promise.resolve(),
        openTab: () => null,
      }),
    /允许本站弹出窗口/,
  );
}

console.log("SYSTEM_BROWSER_OK");
