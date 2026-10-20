// Drive the running app's float window from inside its own webview.
//
// The Tauri commands (toggle_float_window, body_set_click_through) are exposed to
// the webview, so the WebView2 DevTools protocol is enough -- no mouse, no
// wizard, no synthetic clicks.
//
// Usage:
//   node scripts/native_float_drive.mjs show          # bring the float up
//   node scripts/native_float_drive.mjs click-through  # turn click-through on
//   node scripts/native_float_drive.mjs handle         # print the drag handle position
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..");
const require = createRequire(import.meta.url);
const { chromium } = require(path.join(REPO, "shell", "node_modules", "playwright"));

const action = process.argv[2] || "show";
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

let done = false;
for (const page of pages) {
  try {
    const has = await page.evaluate(() => typeof window.__TAURI_INTERNALS__ !== "undefined");
    if (!has) continue;
    if (action === "start-drag") {
      // The window API is an IPC command under the hood, so it can be called
      // without a pointer event. The answer says whether the platform accepts
      // the drag at all.
      for (const candidate of pages) {
        try {
          const has = await candidate.evaluate(
            () => !!document.querySelector(".drag-handle"),
          );
          if (!has) continue;
          const result = await candidate.evaluate(async () => {
            try {
              await window.__TAURI_INTERNALS__.invoke("plugin:window|start_dragging");
              return { ok: true };
            } catch (e) {
              return { ok: false, error: String(e) };
            }
          });
          console.log("START_DRAG " + JSON.stringify(result));
          done = true;
          break;
        } catch (e) {
          console.log("PAGE_ERROR", String(e).slice(0, 120));
        }
      }
    } else if (action === "watch-drag" || action === "drag-events") {
      // The float page is the one that owns the drag handle. The recorder tells
      // the two halves apart: did the synthetic mouse event reach the PAGE at
      // all, or did it die before that?
      for (const candidate of pages) {
        try {
          const has = await candidate.evaluate(
            () => typeof document.querySelector(".drag-handle") !== "undefined" && !!document.querySelector(".drag-handle"),
          );
          if (!has) continue;
          if (action === "watch-drag") {
            await candidate.evaluate(() => {
              window.__dragEvents = [];
              document.addEventListener(
                "pointerdown",
                (e) => window.__dragEvents.push({ x: e.clientX, y: e.clientY, trusted: e.isTrusted }),
                true,
              );
            });
            console.log("WATCHED");
          } else {
            const events = await candidate.evaluate(() => window.__dragEvents || []);
            console.log("DRAG_EVENTS " + JSON.stringify(events));
          }
          done = true;
          break;
        } catch (e) {
          console.log("PAGE_ERROR", String(e).slice(0, 120));
        }
      }
    } else if (action === "handle") {
      // The drag handle lives in the FLOAT page, and the first page with the
      // Tauri internals is the MAIN one -- so this action looks through every
      // page and does not stop at the first.
      for (const candidate of pages) {
        try {
          const info = await candidate.evaluate(() => {
            const el = document.querySelector(".drag-handle");
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return { x: r.x, y: r.y, w: r.width, h: r.height, dpr: window.devicePixelRatio };
          });
          if (info) {
            console.log("HANDLE " + JSON.stringify(info));
            done = true;
            break;
          }
        } catch (e) {
          console.log("PAGE_ERROR", String(e).slice(0, 120));
        }
      }
    } else {
      const command = action === "click-through" ? "body_set_click_through" : "toggle_float_window";
      const args = action === "click-through" ? { enabled: true } : {};
      const result = await page.evaluate(
        async ([cmd, payload]) => {
          try {
            const value = await window.__TAURI_INTERNALS__.invoke(cmd, payload);
            return { ok: true, value };
          } catch (e) {
            return { ok: false, error: String(e) };
          }
        },
        [command, args],
      );
      console.log("RESULT " + JSON.stringify(result));
      done = result.ok;
    }
    break;
  } catch (e) {
    console.log("PAGE_ERROR", String(e).slice(0, 160));
  }
}
await browser.close().catch(() => {});
console.log(done ? "DRIVE_OK" : "DRIVE_FAILED");
process.exit(done ? 0 : 3);
