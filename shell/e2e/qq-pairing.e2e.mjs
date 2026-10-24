// QQ pairing adoption E2E: real browser, real Core, real shell wiring.
//
// Why this journey exists
// -----------------------
// The pairing window lets a user learn their own openid, then adopt it as the
// owner. `adopt()` writes SORA_QQ_ALLOWED_SENDERS / SORA_QQ_PAIRING through
// `provider_config_set` — but the QQ adapter reads its config exactly once, at
// Core boot (`QqBotConfig.from_env()` in app.py, fed by CoreProcess::start()
// re-reading provider-env.json). So writing the allowlist changes nothing about
// the *running* adapter: it keeps the empty allowlist it booted with and keeps
// rejecting the very person who just adopted themselves.
//
// tests/test_qq_adapter.py::test_the_adopted_openid_then_reaches_core covers the
// allowlist semantics, but it closes the pairing adapter and builds a NEW one by
// hand (`_attach_config`) — i.e. it performs the restart itself. That is why it
// stayed green while the shipped UI told the user "重启 Core 后生效" and left them
// to do it. The untested link was the shell: adopt never asked for a restart.
//
// This journey drives the real button in a real browser against a real Core and
// asserts the restart actually happens. The QQ transport is not involved: the
// regression was in shell wiring, and a live QQ account is not required to
// falsify it.
//
// Usage: node e2e/qq-pairing.e2e.mjs
// Requires: core/.venv (python), pnpm, playwright chromium.

import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { once } from "node:events";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

// Playwright creates its browser-artifact directory with mkdtemp in the OS temp
// root, and on this machine %TEMP% is not writable -- `chromium.launch()` dies
// with `EPERM: mkdtemp ...\Temp\playwright-artifacts-XXXXXX` (the same defect
// makes two Rust tests fail). Point the OS temp at a directory inside the repo's
// own dist area before requiring Playwright's launch path. This must happen at
// module scope, before any launch.
const BROWSER_TMP = path.join(SHELL, "dist", "qq-pairing-e2e", "tmp");
mkdirSync(BROWSER_TMP, { recursive: true });
process.env.TEMP = BROWSER_TMP;
process.env.TMP = BROWSER_TMP;
process.env.TMPDIR = BROWSER_TMP;

// A pairing candidate as Core would report it: an opaque openid string.
const CANDIDATE = "openid-e2e-adopt-7f3a";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function pickFreePort() {
  const probe = createServer();
  probe.listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise((resolve) => probe.close(resolve));
  return port;
}

async function waitForHttp(url, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      // not up yet
    }
    await sleep(150);
  }
  throw new Error(`timed out waiting for ${url}`);
}

/** Start a real Core, resolving once it prints SORA_CORE_READY.
 *
 * Mirrors the pattern the other journeys use (memory/appearance/life-project):
 * the venv python directly, a scrubbed env that pins the zero-Provider
 * contract, and the repo-wide READY regex. The READY line is `key=value`
 * pairs -- not JSON -- and carries `token=`, `host=` and `port=`.
 */
function spawnCore(dataDir, scratch) {
  const env = {
    ...process.env,
    SORA_DATA_ROOT: dataDir,
    SORA_MODEL_PROFILE: "offline-v1",
    SORA_VOICE_PROFILE: "disabled",
    TEMP: scratch,
    TMP: scratch,
    TMPDIR: scratch,
  };
  // Zero Provider: the journey must not reach any real service.
  delete env.SORA_OPENAI_API_KEY;
  delete env.SORA_MIMO_API_KEY;
  delete env.SORA_QQ_APP_ID;
  delete env.SORA_QQ_APP_SECRET;
  delete env.SORA_QQ_PAIRING;

  const child = spawn(
    coreExe(REPO),
    coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]),
    { cwd: path.join(REPO, "core"), env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
  );
  return new Promise((resolve, reject) => {
    let output = "";
    let stderr = "";
    const timer = setTimeout(
      () => reject(new Error(`core did not start: ${output.slice(-2000)}`)),
      90000,
    );
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString();
    });
    child.once("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`core exited early: ${code}\n${stderr.slice(-1500)}`));
    });
    child.stdout.on("data", (chunk) => {
      output += chunk.toString();
      const match = output.match(
        /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/,
      );
      if (match) {
        clearTimeout(timer);
        resolve({ child, token: match[1], host: match[2], port: Number(match[3]) });
      }
    });
  });
}

async function main() {
  const runId = randomUUID().slice(0, 8);
  const root = path.join(REPO, "core", "dist", `qq-pairing-e2e-${runId}`);
  const dataDir = path.join(root, "data");
  const artifacts = path.join(SHELL, "dist", "qq-pairing-e2e");
  rmSync(root, { recursive: true, force: true });
  mkdirSync(dataDir, { recursive: true });
  mkdirSync(artifacts, { recursive: true });

  const steps = [];
  const step = (name, ok, detail = "") => {
    steps.push({ name, ok, detail });
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
    if (!ok) throw new Error(`E2E step failed: ${name} ${detail}`);
  };

  console.log("spawning core...");
  const core = await spawnCore(dataDir, root);
  console.log(`core ready on :${core.port}`);

  const vitePort = await pickFreePort();
  console.log(`starting vite dev on :${vitePort}...`);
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
    { cwd: SHELL, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
  );

  let browser = null;
  try {
    await waitForHttp(`http://localhost:${vitePort}/`, 90000);
    // Playwright creates its own temp dir for browser artifacts. This machine's
    // %TEMP% is not writable (documented environment caveat; it also breaks two
    // Rust tests), and `chromium.launch()` calls mkdtemp directly -- so point
    // Playwright at a directory we know we can write, inside the run's own root.
    const browserTmp = path.join(root, "playwright");
    mkdirSync(browserTmp, { recursive: true });
    browser = await chromium.launch({ headless: true, downloadsPath: browserTmp });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(String(e)));

    await page.exposeFunction("soraTestHealth", async () => {
      const response = await fetch(`http://${core.host}:${core.port}/health`);
      assert.equal(response.ok, true);
      return response.json();
    });

    await page.addInitScript(
      ({ host, port, token, data, candidate }) => {
        const coreState = {
          phase: "ready",
          ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data },
          error: null,
          restarts: 0,
        };
        window.__e2e = { calls: [], configWrites: [], restarts: 0 };
        window.isTauri = true;
        window.__TAURI_INTERNALS__ = {
          transformCallback: (callback) => callback,
          invoke: async (command, args) => {
            window.__e2e.calls.push(command);
            if (command === "core_status") return coreState;
            if (command === "core_restart") {
              // Recorded, then answered exactly like the real host: the Rust
              // command stops and starts the supervisor and returns its status.
              window.__e2e.restarts += 1;
              coreState.restarts += 1;
              return coreState;
            }
            if (command === "core_health") return window.soraTestHealth();
            if (command === "toggle_float_window") return true;
            if (command === "provider_config_get") return {};
            if (command === "provider_config_set") {
              window.__e2e.configWrites.push(args?.config ?? {});
              return [];
            }
            if (command === "body_status" || command.startsWith("body_")) {
              return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
            }
            throw new Error(`unsupported bridge call: ${command}`);
          },
        };

        // The shell opens `new WebSocket("ws://host:port/ws")` and speaks the real
        // ADR-06 protocol. This wrapper passes every frame through to the real
        // Core EXCEPT the `gateway.state` reply, which is rewritten to the
        // pairing-window payload under test. Everything else (hello.ack,
        // onboarding, snapshot) stays genuine, so the shell reaches its real
        // authenticated state and renders its real markup.
        //
        // Both delivery paths must be rewritten. `useCompanion.send()` resolves
        // its promise through `addEventListener("message", ...)`, while the
        // broadcast path uses the `onmessage` property -- patching only the
        // property let `gateway.status` resolve with the REAL (empty) payload,
        // so the panel rendered "未绑定身份" and the pairing section stayed
        // hidden. That is a silent no-op, not a failure, so it is worth being
        // explicit about here.
        const RealWebSocket = window.WebSocket;
        const rewrite = (data) => {
          let payload = null;
          try {
            payload = JSON.parse(data);
          } catch {
            return data;
          }
          if (!payload || payload.type !== "gateway.state") return data;
          window.__e2e.sawGatewayState = (window.__e2e.sawGatewayState ?? 0) + 1;
          return JSON.stringify({
            ...payload,
            payload: {
              enabled: false,
              state: "disabled",
              platforms: [],
              binding_count: 0,
              endpoint: null,
              inflight: 0,
              error: null,
              native_adapters: ["qq"],
              adapters: {
                qq: {
                  state: "connected",
                  connected: true,
                  error: null,
                  accepted_messages: 0,
                  sent_messages: 0,
                  configured: true,
                  authorized_senders: 0,
                  pairing: true,
                  pairing_candidates: [candidate],
                },
              },
            },
          });
        };
        window.WebSocket = function (url, protocols) {
          const socket = protocols ? new RealWebSocket(url, protocols) : new RealWebSocket(url);
          let propertyHandler = null;
          socket.addEventListener("message", (event) => {
            const data = rewrite(event.data);
            if (propertyHandler) propertyHandler({ ...event, data });
          });
          Object.defineProperty(socket, "onmessage", {
            get: () => propertyHandler,
            set: (handler) => {
              propertyHandler = handler;
            },
            configurable: true,
          });
          const realAdd = socket.addEventListener.bind(socket);
          socket.addEventListener = (type, listener, options) => {
            if (type !== "message") return realAdd(type, listener, options);
            return realAdd(
              type,
              (event) => listener({ ...event, data: rewrite(event.data) }),
              options,
            );
          };
          return socket;
        };
        window.WebSocket.prototype = RealWebSocket.prototype;
        window.WebSocket.OPEN = RealWebSocket.OPEN;
        window.WebSocket.CONNECTING = RealWebSocket.CONNECTING;
      },
      { host: core.host, port: core.port, token: core.token, data: dataDir, candidate: CANDIDATE },
    );

    await page.goto(`http://localhost:${vitePort}/`, { waitUntil: "domcontentloaded" });
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 60000 });
    await page.getByText("便捷模式").click();
    await page.getByRole("button", { name: "创建保险库" }).click();
    await page.getByPlaceholder("例如：阿策").fill("阿策");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await page.getByRole("button", { name: "完成引导" }).click();
    await page.locator("button.send-button").waitFor({ timeout: 30000 });
    step("onboarding and authenticated Core", true);

    // Reach the channels view through the nav, then let the panel's own
    // `gateway.status` request produce the stubbed pairing payload.
    const nav = page.locator('nav[aria-label="主要导航"]');
    const channelsButton = nav
      .getByRole("button")
      .filter({ hasText: /连接|渠道/ })
      .first();
    await channelsButton.click();
    const panel = page.locator('[data-testid="qq-pairing"]');
    if (!(await panel.count())) {
      const diag = await page.evaluate(() => ({
        sawState: window.__e2e.sawGatewayState ?? 0,
        calls: window.__e2e.calls,
        bodyText: document.body.innerText.slice(0, 1200),
      }));
      console.log("DIAG", JSON.stringify(diag, null, 2));
    }
    await panel.waitFor({ timeout: 15000 });
    step("pairing window renders with an adoptable candidate", true);
    await page.screenshot({ path: path.join(artifacts, "01-pairing.png"), fullPage: true });

    const candidateShown = await page.locator(".pairing-candidate code").first().innerText();
    assert.equal(candidateShown.trim(), CANDIDATE, "the candidate openid is not what Core sent");

    const before = await page.evaluate(() => window.__e2e.restarts);
    await page.locator(".adopt-button").first().click();
    // THE regression: adopt must ask for a restart, because the allowlist is
    // only read when the adapter is built at Core boot.
    await page.waitForFunction(
      (n) => window.__e2e.restarts > n,
      before,
      { timeout: 20000 },
    );
    step("adopt triggers a Core restart so the new allowlist is read", true);

    const writes = await page.evaluate(() => window.__e2e.configWrites);
    assert.ok(writes.length >= 1, "adopt wrote no provider config at all");
    assert.equal(
      writes[0].SORA_QQ_ALLOWED_SENDERS,
      JSON.stringify([CANDIDATE]),
      "adopt must write the candidate as the allowlist",
    );
    assert.equal(
      writes[0].SORA_QQ_PAIRING,
      "",
      "adopt must close the pairing window in the same write",
    );
    step("adopt writes the allowlist and closes the window atomically", true);

    const notice = await page.locator('[data-testid="qq-pairing-notice"]').innerText();
    assert.ok(
      !/重启 Core 后生效/.test(notice),
      `the "restart it yourself" copy is back, so adopt is a dead end again: ${notice}`,
    );
    assert.ok(
      /已重启|生效/.test(notice),
      `adoption notice must describe what actually happened; got: ${notice}`,
    );
    step("adoption notice describes the applied state, not a pending one", true);

    assert.equal(
      await page.evaluate(() => window.__e2e.calls.filter((c) => c === "provider_config_set").length),
      1,
      "adopt must write the config exactly once",
    );
    step("adopt issues exactly one config write", true);
    step("no page errors", pageErrors.length === 0, pageErrors.join(" | "));

    writeFileSync(
      path.join(artifacts, "report.json"),
      JSON.stringify({ steps, restarts: await page.evaluate(() => window.__e2e.restarts) }, null, 2),
    );
    console.log(`\nQQ_PAIRING_E2E_OK ${steps.length} step(s), restarts=1`);
  } finally {
    if (browser) await browser.close().catch(() => {});
    vite.kill();
    core.child.kill();
    await sleep(500);
    rmSync(root, { recursive: true, force: true });
  }
}

main().catch((error) => {
  console.error(`QQ_PAIRING_E2E_FAILED: ${error?.message ?? error}`);
  process.exit(1);
});
