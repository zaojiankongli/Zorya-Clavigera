// Ask the running app to show its float window, from inside its own webview.
//
// The Tauri command `toggle_float_window` is exposed to the webview, so the
// DevTools protocol over the WebView2 debug port is enough -- no mouse, no
// wizard, no synthetic clicks.
//
// Usage: node scripts/native_float_toggle.mjs
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..");
const require = createRequire(import.meta.url);
const { chromium } = require(path.join(REPO, "shell", "node_modules", "playwright"));

const port = process.env.SORA_CDP_PORT || "9222";
let browser;
try {
  browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
} catch (e) {
  console.log("CDP_CONNECT_FAILED", String(e).slice(0, 200));
  process.exit(2);
}
const pages = browser.contexts().flatMap((c) => c.pages());
console.log("PAGES", pages.length);
let toggled = false;
for (const page of pages) {
  try {
    const has = await page.evaluate(() => typeof window.__TAURI_INTERNALS__ !== "undefined");
    if (!has) continue;
    const result = await page.evaluate(async () => {
      try {
        const value = await window.__TAURI_INTERNALS__.invoke("toggle_float_window");
        return { ok: true, value };
      } catch (e) {
        return { ok: false, error: String(e) };
      }
    });
    console.log("TOGGLE", JSON.stringify(result));
    toggled = true;
    break;
  } catch (e) {
    console.log("PAGE_ERROR", String(e).slice(0, 160));
  }
}
await browser.close().catch(() => {});
console.log(toggled ? "FLOAT_TOGGLED" : "FLOAT_NOT_TOGGLED");
process.exit(toggled ? 0 : 3);
