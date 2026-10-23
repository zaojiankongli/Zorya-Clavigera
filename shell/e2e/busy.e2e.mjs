// BUSY E2E: real browser + real Core + pacing ON (P-139).
//
// P-131 makes her say 「等一下，我看完这一段。」 when a message arrives while the
// busy override parks it -- but every other journey runs with SORA_PACING=off,
// where nothing is ever parked. So that line had no end-to-end proof at all: a
// shell that stopped rendering it would look exactly like a person who is never
// busy.
//
// This journey turns pacing ON, sets the busy override through the protocol,
// sends a message in the real composer, and checks:
//   1. the parked message is explained in the UI (the status line carries the
//      corpus sentence, not a bubble);
//   2. clearing the override delivers the parked message and the line goes away.
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { once } from "node:events";
import { randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const artifacts = path.join(REPO, "output", "playwright", "busy");
mkdirSync(artifacts, { recursive: true });
const scratch = path.join(REPO, "output", "e2e-scratch");
mkdirSync(scratch, { recursive: true });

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
    } catch (e) { lastErr = e; }
    await sleep(300);
  }
  throw new Error(`timeout waiting for ${label}${lastErr ? `: ${lastErr}` : ""}`);
}

function spawnCore(dataDir) {
  const venvPy = path.join(REPO, "core", ".venv", "Scripts", "python.exe");
  const proc = spawn(venvPy, ["-m", "sora", "--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"], {
    cwd: path.join(REPO, "core"),
    // SORA_PACING=park (P-139): holds are real AND the coin always parks while
    // the busy override runs -- the deterministic profile exists so this journey
    // is not a coin flip. Production only reaches it through this explicit switch.
    env: { ...process.env, SORA_PACING: "park", TEMP: scratch, TMP: scratch, TMPDIR: scratch },
    stdio: ["ignore", "pipe", "pipe"],
  });
  proc.stdout.setEncoding("utf8");
  let buf = "";
  const ondata = (d) => { buf += d; };
  proc.stdout.on("data", ondata);
  return { proc, ondata, ready: (() => buf) };
}

async function callCore(host, port, token, type, payload) {
  const socket = new WebSocket(`ws://${host}:${port}/ws`);
  const frames = [];
  await new Promise((resolve, reject) => {
    socket.onopen = () => resolve();
    socket.onerror = () => reject(new Error("second websocket failed to open"));
  });
  socket.onmessage = (event) => frames.push(JSON.parse(event.data));
  socket.send(JSON.stringify({ type: "auth", payload: { token } }));
  await new Promise((resolve) => { socket.onmessage = (event) => { frames.push(JSON.parse(event.data)); resolve(); }; });
  const id = randomUUID();
  socket.send(JSON.stringify({ v: 1, revision: 0, id, type, payload }));
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    const reply = frames.find((frame) => frame.reply_to === id);
    if (reply) { socket.close(); return reply; }
    await sleep(50);
  }
  socket.close();
  throw new Error(`no reply for ${type}`);
}

let browser = null;
let page = null;
const processes = [];

try {
  const dataDir = path.join(scratch, `busy-${randomUUID().slice(0, 8)}`);
  const core = spawnCore(dataDir);
  processes.push(core.proc);
  await waitUntil(() => (core.ready().includes("SORA_CORE_READY") ? core.ready() : null), 60000, "core READY");
  const buf = core.ready();
  const port = Number(buf.match(/port=(\d+)/)[1]);
  const token = buf.match(/token=(\S+)/)[1];

  const vitePort = await pickFreePort();
  // Spawn node directly, not `pnpm dev` through a shell: on Windows a shell-
  // spawned .cmd outlives kill(), leaves a vite server (and its stdio pipes)
  // behind, and the journey then hangs after printing its OK marker -- which is
  // exactly what the wrapper reports as a 600s deadline failure.
  const vite = spawn(
    process.execPath,
    [path.join(SHELL, "node_modules", "vite", "bin", "vite.js"), "--port", String(vitePort), "--strictPort"],
    { cwd: SHELL, stdio: "pipe" },
  );
  processes.push(vite);
  await waitUntil(async () => {
    try { const r = await fetch(`http://localhost:${vitePort}/`); return r.ok; } catch { return false; }
  }, 60000, "vite");

  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  await page.exposeFunction("soraTestHealth", async () => (await fetch(`http://127.0.0.1:${port}/health`)).json());
  await page.addInitScript(({ port, token, dataDir }) => {
    const status = { phase: "ready", ready: { version: "e2e", protocol_v: 1, token, host: "127.0.0.1", port, data_dir: dataDir }, error: null, restarts: 0 };
    window.isTauri = true;
    window.__TAURI_INTERNALS__ = {
      transformCallback: (cb) => cb,
      invoke: async (cmd) => {
        if (cmd === "core_status" || cmd === "core_restart") return status;
        if (cmd === "core_health") return window.soraTestHealth();
        if (cmd === "toggle_float_window") return true;
        if (cmd === "provider_config_get") return {};
        if (cmd === "provider_config_set") return [];
        if (cmd === "body_status" || cmd.startsWith("body_")) return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
        throw new Error(`e2e mock: unhandled command ${cmd}`);
      },
    };
  }, { port, token, dataDir });

  await page.goto(`http://localhost:${vitePort}/`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.locator("a.brand-mark").waitFor({ timeout: 30000 });
  console.log("PASS  shell renders");

  // Onboarding runs in the same order a person meets it.
  await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 30000 });
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  const composer = page.locator("textarea.composer-input");
  await composer.waitFor({ timeout: 20000 });
  console.log("PASS  onboarding wizard completes");

  // 0. Pin her workday to the whole clock. At 03:00 the derived phase would be
  // "off duty" -- a REAL hold on its own -- so clearing the busy override would
  // leave the parked message undelivered until morning (by design). This journey
  // is about the busy park; the window is pinned the way the Core fixtures pin it.
  const workday = await callCore("127.0.0.1", port, token, "life.workday.set", { start: "00:00", end: "23:59" });
  if (workday.type !== "life.state") throw new Error(`life.workday.set answered ${workday.type}`);

  // 1. She is busy (a real override through Core, not a UI flag).
  const busy = await callCore("127.0.0.1", port, token, "life.override.set", { kind: "busy", note: "见客户" });
  if (busy.type !== "life.state") throw new Error(`life.override.set answered ${busy.type}`);
  console.log("PASS  the busy override is set in Core");

  // 2. A message sent now is PARKED, and she says so in the UI.
  //
  // SORA_PACING=park makes this deterministic: while the busy override runs the
  // coin always parks, so one send is enough (no retry loop, no 0.35^N flake).
  const statusLine = page.locator('[data-testid="conversation-typing"]');
  await composer.fill("在吗");
  await page.locator("button.send-button").click();
  await statusLine.waitFor({ timeout: 20000 });
  const parkedText = await statusLine.innerText();
  if (!parkedText.includes("等一下")) {
    throw new Error(`the parked message was not explained: ${parkedText}`);
  }
  const lineText = await statusLine.innerText();
  console.log(`PASS  the parked message is explained with her own words (${lineText})`);

  // 3. Clearing the hold delivers the parked message; the line goes away...
  //
  // A previous "she peeked" turn may still be releasing its controller slot,
  // and flush_deferred skips a conversation with a turn in flight -- the app
  // polls again on a 30 s pump. So give the delivery a real window.
  await sleep(2000);
  const before = await page.locator(".chat-row.assistant").count();
  const cleared = await callCore("127.0.0.1", port, token, "life.override.clear", {});
  if (cleared.type !== "life.state") throw new Error(`life.override.clear answered ${cleared.type}`);
  await waitUntil(async () => (await page.locator(".chat-row.assistant").count()) > before, 120000, "the deferred reply");
  // ...but only once she starts answering: the line is a status, not a message.
  await statusLine.waitFor({ state: "detached", timeout: 30000 });
  console.log("PASS  the parked message is answered and the wait line disappears");

  if (pageErrors.length) throw new Error(`page errors: ${pageErrors.join(" | ")}`);
  console.log("PASS  no page errors");
  console.log("BUSY_UI_E2E_OK");
  process.exitCode = 0;
} catch (error) {
  console.error("BUSY_UI_E2E_FAILED", error);
  try {
    writeFileSync(path.join(artifacts, "failure.txt"), String(error));
    if (page) {
      const diag = {
        rows: await page.locator(".chat-row").count(),
        assistant: await page.locator(".chat-row.assistant").count(),
        rowsText: await page.locator(".chat-row").allInnerTexts(),
        statusTexts: await page.locator('[data-testid="conversation-typing"]').allInnerTexts(),
        banner: await page.locator(".connection-error, .float-error").allInnerTexts(),
      };
      writeFileSync(path.join(artifacts, "failure.diag.json"), JSON.stringify(diag, null, 2));
      writeFileSync(path.join(artifacts, "failure.html"), await page.content());
      await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
    }
  } catch { /* screenshot is best-effort */ }
  process.exitCode = 1;
} finally {
  if (browser) await browser.close().catch(() => {});
  for (const proc of processes) {
    try { proc.kill(); } catch { /* already gone */ }
  }
}

// The result is already known: do not let a leftover child stdio handle keep
// this process alive past its own report (the wrapper would call that a
// deadline failure even though every step passed).
setTimeout(() => process.exit(process.exitCode ?? 1), 300);
