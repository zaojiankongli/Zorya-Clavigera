// Sealed-window probe — a MEASUREMENT, not a gate.
//
// The question (design §3.D, unknown U1): while a key-less boot is WAITING for the
// vault unlock, what does the shell actually render — and can the user still unlock
// it from the UI? S2b is off by default precisely because nobody had measured this;
// turning it on before measuring would trade a known limitation ("the conversion
// never lands") for an unknown "the app looks broken".
//
// This file RECORDS what it sees and prints it as OBS lines; it does not assert a
// good outcome. The verdict is computed by the Python runner from the observations
// plus the state of the files on disk.
//
// Usage: node e2e/sealed-window.probe.mjs <dataDir>
import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { mkdirSync } from "node:fs";
import { createServer } from "node:net";
import { once } from "node:events";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const dataDir = process.argv[2];
if (!dataDir) {
  console.error("usage: node e2e/sealed-window.probe.mjs <dataDir>");
  process.exit(2);
}

async function pickFreePort() {
  const probe = createServer();
  probe.listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise((resolve) => probe.close(resolve));
  return port;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitUntil(fn, timeoutMs, label) {
  const t0 = Date.now();
  let lastErr = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) {
      lastErr = e;
    }
    await sleep(300);
  }
  throw new Error("timeout waiting for " + label + (lastErr ? ": " + lastErr : ""));
}

async function spawnCore(dir) {
  const proc = spawn(
    coreExe(REPO),
    coreArgs(["--data-dir", dir, "--host", "127.0.0.1", "--port", "0"]),
    {
      cwd: path.join(REPO, "core"),
      // The switch under measurement. Everything else matches ui.e2e.mjs.
      env: { ...process.env, SORA_PACING: "off", SORA_SEALED_BOOT: "1" },
      stdio: ["ignore", "pipe", "pipe"],
    }
  );
  proc.stdout.setEncoding("utf8");
  let buf = "";
  const ondata = (d) => {
    buf += d;
  };
  proc.stdout.on("data", ondata);
  try {
    await waitUntil(() => (buf.includes("SORA_CORE_READY") ? buf : null), 60000, "core READY");
  } finally {
    proc.stdout.off("data", ondata);
  }
  return {
    proc,
    port: Number(buf.match(/port=(\d+)/)[1]),
    token: buf.match(/token=(\S+)/)[1],
  };
}

async function waitForHttp(url, timeoutMs) {
  await waitUntil(async () => (await fetch(url)).ok, timeoutMs, url);
}

const observations = {};
const obs = (key, value) => {
  observations[key] = value;
  console.log("OBS  " + key + " = " + JSON.stringify(value));
};

const artifacts = path.join(REPO, "dist", "sealed-window");
mkdirSync(artifacts, { recursive: true });
const scratch = path.join(REPO, "output", "e2e-scratch");
process.env.TEMP = scratch;
process.env.TMP = scratch;
process.env.TMPDIR = scratch;

console.log("spawning core (sealed)...");
const core = await spawnCore(dataDir);
console.log("core ready on :" + core.port);
const vitePort = await pickFreePort();
// 直接用 node 起 vite（与 busy.e2e.mjs 同一形状）：这台机器上 pnpm 只以 corepack
// 形式存在，裸名 spawn 找不到；地址写 127.0.0.1，因为 Windows 的 localhost 会先解析
// 到 ::1，而这里监听 IPv4。
const vite = spawn(
  process.execPath,
  [
    path.join(SHELL, "node_modules", "vite", "bin", "vite.js"),
    "--host",
    "127.0.0.1",
    "--port",
    String(vitePort),
    "--strictPort",
  ],
  { cwd: SHELL, stdio: "pipe" },
);
let browser = null;
// 分离之后保险库面板在管理端那一页（Core 自己托管的 /admin）：解锁幕布仍在主窗，
// 所以两页都开着——page 是主窗，panelPage 是管理端。
let panelPage = null;
try {
  await waitForHttp("http://127.0.0.1:" + vitePort + "/", 60000);
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  page.on("console", (m) => {
    if (m.type() === "error") pageErrors.push("console.error: " + m.text());
  });
  await page.exposeFunction("soraTestHealth", async () => {
    const response = await fetch("http://127.0.0.1:" + core.port + "/health");
    return await response.json();
  });
  await page.addInitScript(
    ({ port, token, dir }) => {
      window.isTauri = true;
      window.__TAURI_INTERNALS__ = {
        transformCallback: (cb) => cb,
        invoke: async (cmd) => {
          if (cmd === "core_status" || cmd === "core_restart") {
            return {
              phase: "ready",
              ready: { version: "probe", protocol_v: 1, token, host: "127.0.0.1", port, data_dir: dir },
              error: null,
              restarts: 0,
            };
          }
          if (cmd === "core_health") return window.soraTestHealth();
          if (cmd === "toggle_float_window") return true;
          if (cmd === "provider_config_get") return {};
          if (cmd === "provider_config_set") return [];
          if (cmd === "body_status" || cmd.startsWith("body_")) {
            return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
          }
          throw new Error("probe mock: unhandled command " + cmd);
        },
      };
    },
    { port: core.port, token: core.token, dir: dataDir }
  );

  await page.goto("http://127.0.0.1:" + vitePort + "/", { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.screenshot({ path: path.join(artifacts, "01-landing.png"), fullPage: true });

  // 1. Does the shell render at all?
  let renders = true;
  try {
    await page.locator("a.brand-mark").waitFor({ timeout: 30000 });
  } catch {
    renders = false;
  }
  obs("shell_renders", renders);
  obs("landing_text", (await page.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 400));

  panelPage = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await panelPage.goto("http://127.0.0.1:" + core.port + "/admin", {
    waitUntil: "domcontentloaded",
    timeout: 60000,
  });
  await panelPage.locator("[data-admin-app]").waitFor({ timeout: 30000 });
  await panelPage.locator('[data-admin-authed="true"]').waitFor({ timeout: 60000 });

  // 2. The app-level banner: is the sealed window rendered as "Core is broken"?
  const bannerCount = await page.locator(".connection-error").count();
  obs("app_banner_present", bannerCount > 0);
  obs("app_banner_text", bannerCount ? (await page.locator(".connection-error").innerText()).trim() : "");

  // 2b. W1/W2: the EXCLUSIVE unlock screen (data-testid="vault-unlock-screen").
  //
  // Measured 2026-10-19 (U1), before this screen existed: the sealed window reached the
  // user as the app-level banner above, and the landing page said nothing about the vault.
  // Both observations below are machine readings of the fix, and both are anchored on
  // data-testid -- never on the screen's wording, which is meant to be rewritable.
  const unlockScreen = page.locator('[data-testid="vault-unlock-screen"]');
  const screenPresent = (await unlockScreen.count()) > 0;
  obs("unlock_screen_present", screenPresent);
  // W1: the screen and the banner describe the SAME window. Rendering both is the defect,
  // so this is a single observation rather than two independent counts.
  obs("unlock_screen_blocks_banner", screenPresent && bannerCount === 0);
  await page.screenshot({ path: path.join(artifacts, "01b-unlock-screen.png"), fullPage: true });

  // 2d. W4: the conversion sentence must be read while the vault is STILL sealed.
  //
  // After the unlock the conversion has landed, so the database row says "已加密" and the
  // whole conversion block is gone -- the one moment this sentence exists is before it.
  // The screen covers the viewport, so the navigation is driven by dispatching the DOM
  // event rather than clicking through the overlay: this is a READ of what the sealed
  // window renders behind the screen, not a simulated journey (the journey is 2b/2c).
  let stagedNeedsUnlock = null;
  let stagedText = "";
  if (screenPresent) {
    try {
      await panelPage.locator('[data-admin-nav-item="memory"]').click();
      await panelPage.locator('[data-testid="vault-panel"]').waitFor({ timeout: 20000 });
      await panelPage.locator(".vault-state").first().waitFor({ timeout: 20000 });
      obs("vault_state_before_unlock", (await panelPage.locator(".vault-state").first().innerText()).trim());
      const staged = panelPage.locator('[data-testid="vault-convert-staged"]');
      if (await staged.count()) {
        // The attribute is the stable hook; the text is evidence, not the assertion.
        stagedNeedsUnlock = (await staged.first().getAttribute("data-needs-unlock")) === "true";
        stagedText = (await staged.first().innerText()).replace(/\s+/g, " ").trim();
      }
      // Unmount the panel before the unlock. Measured on the first run of this change:
      // leaving it mounted made the POST-unlock panel readings stale, because
      // navigate("settings") keeps settingsTab === "privacy" and Vue reuses the mounted
      // component, whose status was the pre-unlock one. The unlock reply can never update
      // it -- VaultPanel has its own copy, fed by vault.status on mount. Switching to a
      // sibling tab is what makes step 3 a real post-unlock read.
      await panelPage.locator('[data-admin-nav-item="overview"]').click();
      await panelPage.locator('[data-testid="vault-panel"]').waitFor({ state: "detached", timeout: 10000 });
    } catch (e) {
      obs("vault_state_before_unlock", "unreadable: " + String(e).slice(0, 160));
    }
  }
  obs("staged_conversion_needs_unlock", stagedNeedsUnlock);
  obs("staged_conversion_text", stagedText);

  let unlockedFromScreen = false;
  if (screenPresent) {
    await page.locator('[data-testid="vault-unlock-password"]').fill(process.env.PROBE_PASSWORD || "");
    await page.locator('[data-testid="vault-unlock-submit"]').click();
    try {
      await unlockScreen.waitFor({ state: "detached", timeout: 60000 });
      unlockedFromScreen = true;
    } catch {
      /* recorded below */
    }
    obs("unlock_screen_dismissed", unlockedFromScreen);
    // 2c. W2: the banner must be gone the moment the screen is, WITHOUT waiting for the
    //     next successful command. Measured before the fix: banner_after_unlock still
    //     carried the sealed-window sentence, and only banner_after_chat was "".
    obs("banner_after_screen_unlock", (await page.locator(".connection-error").count())
      ? (await page.locator(".connection-error").innerText()).trim()
      : "");
    await page.screenshot({ path: path.join(artifacts, "01c-after-screen-unlock.png"), fullPage: true });
  }

  // 3. Can the user reach the vault panel (the place the vault is managed)?
  let panel = false;
  try {
    await panelPage.locator('[data-admin-nav-item="memory"]').click();
    await panelPage.locator('[data-testid="vault-panel"]').waitFor({ timeout: 20000 });
    panel = true;
  } catch {
    /* recorded below */
  }
  obs("vault_panel_reachable", panel);
  await panelPage.screenshot({ path: path.join(artifacts, "02-settings-vault.png"), fullPage: true });

  if (panel) {
    const stateRow = panelPage.locator(".vault-state").first();
    await stateRow.waitFor({ timeout: 20000 });
    obs("vault_state", (await stateRow.innerText()).trim());
    obs("vault_state_attr", await stateRow.getAttribute("data-state"));
    const unlock = panelPage.locator('[data-testid="vault-unlock"]');
    const panelUnlockPresent = (await unlock.count()) > 0;
    // An unlock control must exist SOMEWHERE: either the exclusive screen (read in 2b) or
    // the panel's own entry. The panel entry is legitimately absent when the screen already
    // unlocked the vault -- that is the fixed behaviour, not a missing control.
    obs("unlock_control_present", panelUnlockPresent || unlockedFromScreen);
    obs("panel_text", (await panelPage.locator('[data-testid="vault-panel"]').innerText()).replace(/\s+/g, " ").slice(0, 400));

    // Both routes stay measured in this one file: the screen route runs when Core reports
    // startup_blocked (the sealed window), and the panel route is what a Core that does not
    // report it still offers. The panel click is skipped when the screen already did it.
    if (panelUnlockPresent || unlockedFromScreen) {
      let unlocked = unlockedFromScreen;
      if (panelUnlockPresent && !unlockedFromScreen) {
        await panelPage.locator('input[type="password"]').first().fill(process.env.PROBE_PASSWORD || "");
        await unlock.click();
        try {
          await panelPage.locator('.vault-state[data-state="unlocked"]').waitFor({ timeout: 60000 });
          unlocked = true;
        } catch {
          /* recorded */
        }
      }
      obs("unlocked_from_the_ui", unlocked);
      await panelPage.screenshot({ path: path.join(artifacts, "03-after-unlock.png"), fullPage: true });
      obs("banner_after_unlock", (await page.locator(".connection-error").count())
        ? (await page.locator(".connection-error").innerText()).trim()
        : "");
      obs("vault_panel_after_unlock", (await panelPage.locator('[data-testid="vault-panel"]').innerText())
        .replace(/\s+/g, " ").slice(0, 300));
      const dbRowAfter = panelPage.locator('[data-testid="vault-db-plaintext"], [data-testid="vault-db-encrypted"]');
      obs("vault_db_row_after_unlock", (await dbRowAfter.count())
        ? (await dbRowAfter.first().innerText()).replace(/\s+/g, " ").trim()
        : "");

      // W3: the row read above can be Core's answer from INSIDE vault.unlock, which is
      // built while the completion may still be running. Re-mount the panel (switch the
      // settings tab away and back) so this row comes from a NEW vault.status -- the
      // post-completion answer. Kept as its own observation so the two readings can be
      // compared; merging them would hide exactly the staleness W3 is about.
      await panelPage.locator('[data-admin-nav-item="overview"]').click();
      await panelPage.locator('[data-admin-nav-item="memory"]').click();
      await panelPage.locator('[data-testid="vault-panel"]').waitFor({ timeout: 20000 });
      await panelPage.locator(".vault-state").first().waitFor({ timeout: 20000 });
      const dbRowFresh = panelPage.locator('[data-testid="vault-db-plaintext"], [data-testid="vault-db-encrypted"]');
      obs("vault_db_row_after_unlock_core", (await dbRowFresh.count())
        ? (await dbRowFresh.first().innerText()).replace(/\s+/g, " ").trim()
        : "");

      // 4. Is the ASSEMBLED runtime actually serving the UI now? The composer only
      //    exists once the conversation view has a store behind it.
      let chat = false;
      try {
        await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "相伴" }).click();
        await page.locator("textarea.composer-input").waitFor({ timeout: 30000 });
        chat = true;
      } catch {
        /* recorded */
      }
      obs("chat_composer_after_unlock", chat);
      await page.screenshot({ path: path.join(artifacts, "04-chat-after-unlock.png"), fullPage: true });

      // 5. A real round-trip: the offline model answers a fixed sentence. This is
      //    what separates "the composer is back" from "the user can actually use it".
      if (chat) {
        await page.locator("textarea.composer-input").fill("你好");
        await page.locator("button.send-button").click();
        let replied = false;
        try {
          await waitUntil(
            async () => (await page.locator("body").innerText()).includes("（离线模式）我听到了"),
            30000,
            "offline reply"
          );
          replied = true;
        } catch {
          /* recorded */
        }
        obs("chat_round_trip_after_unlock", replied);
        obs("banner_after_chat", (await page.locator(".connection-error").count())
          ? (await page.locator(".connection-error").innerText()).trim()
          : "");
        await page.screenshot({ path: path.join(artifacts, "05-chat-reply.png"), fullPage: true });
      }
    }
  }

  obs("page_errors", pageErrors.slice(0, 6));
} finally {
  if (browser) {
    try {
      await browser.close();
    } catch {
      /* ignore */
    }
  }
  try {
    if (process.platform === "win32" && vite.pid) {
      const killer = spawn("taskkill", ["/F", "/T", "/PID", String(vite.pid)], { shell: true });
      await new Promise((resolve) => killer.once("exit", resolve));
    } else {
      vite.kill();
    }
  } catch {
    /* ignore */
  }
  try {
    core.proc.kill();
  } catch {
    /* ignore */
  }
  await sleep(1200);
}

console.log("SEALED_WINDOW_PROBE_JSON " + JSON.stringify(observations));
console.log("SEALED_WINDOW_PROBE_OK");
