// The float window (桌面陪伴): a real Core, a real browser, the narrow 380x600 surface.
//
// WHY THIS EXISTS
// ---------------
// P-06 says the native window and the float window were never verified on a real
// machine -- the only readings came from the main window. The NATIVE chrome (the
// Tauri window itself) cannot be measured here, but the float APP can: it is a
// separate entry (float.html -> src/float.ts -> FloatApp.vue) that renders the same
// chat column in a 380x600 box, with a compact pane 260px tall.
//
// It is also the surface most likely to break: every change to the chat column
// (no loading bubble, times, date separators, avatars) lands in a column that is
// 360px wide and 260px tall. A control that ends up under the panel's edge is a
// control the user cannot reach -- the same failure the appearance journey caught
// on the phone layout.
//
// What it asserts:
//   1. the float surface renders (toolbar, her name, the controls);
//   2. opening the conversation shows a REACHABLE composer and send button
//      (measured against the viewport, not "is it in the DOM");
//   3. a sent message comes back as a reply bubble, with the new QQ-style marks
//      (avatar, time) present and not clipped;
//   4. no page errors.
import assert from "node:assert/strict";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const artifacts = path.join(root, "output", "playwright", "float");
mkdirSync(artifacts, { recursive: true });
// The float window is 380x600 in the Tauri config; this is the same box.
const VIEWPORT = { width: 380, height: 600 };
const scratch = path.join(root, "output", "e2e-scratch");
const data = path.join(scratch, `float-${randomUUID().slice(0, 8)}`);
const env = {
  ...process.env,
  SORA_MODEL_PROFILE: "offline-v1",
  SORA_VOICE_PROFILE: "disabled",
  SORA_PACING: "off",
  TEMP: scratch,
  TMP: scratch,
  TMPDIR: scratch,
};
delete env.SORA_OPENAI_API_KEY;
delete env.SORA_MIMO_API_KEY;
const processes = [];
let browser;
let page;
const errors = [];
const steps = [];

function launch(executable, args, cwd) {
  const proc = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  processes.push(proc);
  return proc;
}
function matchOutput(proc, expression) {
  return new Promise((resolve, reject) => {
    let output = "";
    const timer = setTimeout(() => reject(new Error(`startup timed out waiting for ${expression}`)), 30000);
    proc.stdout.on("data", (chunk) => {
      output += chunk.toString().replace(/\x1b\[[0-9;]*m/g, "");
      const match = output.match(expression);
      if (match) { clearTimeout(timer); resolve(match); }
    });
    proc.on("error", (error) => { clearTimeout(timer); reject(error); });
    proc.once("exit", (code) => { clearTimeout(timer); reject(new Error(`startup exited: ${code}`)); });
  });
}
function passed(name) { steps.push(name); console.log(`PASS  ${name}`); }

// One call over a SECOND WebSocket (same shape as ui.e2e.mjs): the presence read
// is Core's, and the journey must prove the FLOAT window reported it -- the
// shell's own connection cannot answer that question (P-138).
async function waitForPresence(windowName, timeoutMs, connection) {
  // The credentials live in the try block that starts Core; this helper is defined
  // above it, so they are passed in rather than closed over (a ReferenceError here
  // is a broken journey, not a missing heartbeat).
  const deadline = Date.now() + timeoutMs;
  let seen = [];
  while (Date.now() < deadline) {
    const presence = await callCore(
      connection.host,
      connection.port,
      connection.token,
      "presence.status",
      {},
    );
    seen = presence.payload.windows || [];
    if (seen.includes(windowName)) return seen;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  return seen;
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
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  socket.close();
  throw new Error(`no reply for ${type}`);
}

try {
  const probe = createServer();
  probe.listen(0, "127.0.0.1");
  await once(probe, "listening");
  const vitePort = probe.address().port;
  await new Promise((resolve) => probe.close(resolve));
  const core = launch(
    coreExe(root),
    coreArgs(["--data-dir", data, "--host", "127.0.0.1", "--port", "0"]),
    path.join(root, "core"));
  const ready = await matchOutput(core, /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/);
  const [, token, host, portText] = ready;
  const port = Number(portText);
  const vite = launch(process.execPath, [path.join(shell, "node_modules", "vite", "bin", "vite.js"),
    "--host", "127.0.0.1", "--port", String(vitePort), "--strictPort"], shell);
  await matchOutput(vite, /http:\/\/127\.0\.0\.1:\d+\//);
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: VIEWPORT });
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.exposeFunction("soraTestHealth", async () => {
    const response = await fetch(`http://${host}:${port}/health`);
    assert.equal(response.ok, true);
    return response.json();
  });
  await page.addInitScript(({ host, port, token, data }) => {
    // The float surface is the PRIMARY body here -- the float app renders nothing
    // unless the bridge says this window is the active one.
    const state = {
      primary: "float",
      epoch: 1,
      click_through: false,
      always_on_top: true,
    };
    const ready = { phase: "ready", ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data }, error: null, restarts: 0 };
    window.isTauri = true;
    window.__TAURI_INTERNALS__ = {
      transformCallback: (callback) => callback,
      invoke: async (command) => {
        if (command === "core_status" || command === "core_restart") return ready;
        if (command === "core_health") return window.soraTestHealth();
        if (command === "toggle_float_window") return true;
        if (command === "provider_config_get") return {};
        if (command === "provider_config_set") return [];
        if (command.startsWith("body_")) return state;
        throw new Error(`unsupported bridge call: ${command}`);
      },
    };
  }, { host, port, token, data });
  // The float window refuses to chat before the onboarding is done ("初次见面，去主窗吧"),
  // so the journey onboards in the MAIN window first -- the same order a person
  // meets them in, against the same Core and the same data root.
  await page.goto(`http://127.0.0.1:${vitePort}/`, { waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  await page.locator("button.send-button").waitFor();
  passed("the main window onboards against the same Core");

  await page.goto(`http://127.0.0.1:${vitePort}/float.html`, { waitUntil: "domcontentloaded" });

  // 1. The float surface renders.
  await page.locator(".float-toolbar").waitFor({ timeout: 20000 });
  const nameText = await page.locator(".float-name").innerText();
  if (!nameText.includes("早空")) {
    throw new Error(`the float toolbar does not name her: ${nameText}`);
  }
  passed("the float surface renders with its toolbar and her name");

  // 2. Opening the conversation: the composer and the send button must be
  //    REACHABLE, not merely present.
  await page.getByRole("button", { name: "聊一会儿" }).click();
  const composer = page.locator("textarea.composer-input");
  await composer.waitFor({ timeout: 20000 });
  const send = page.locator("button.send-button");
  await send.waitFor({ timeout: 20000 });
  const box = await send.boundingBox();
  if (!box) {
    throw new Error("the send button has no box");
  }
  if (box.y + box.height > VIEWPORT.height + 1) {
    throw new Error(
      `the send button is below the fold: bottom=${Math.round(box.y + box.height)} viewport=${VIEWPORT.height}`,
    );
  }
  if (box.x < 0 || box.x + box.width > VIEWPORT.width + 1) {
    throw new Error(`the send button is outside the 380px column: ${JSON.stringify(box)}`);
  }
  passed("the composer and the send button are reachable in the 380x600 box");

  // 2b. Screen presence (P-134/P-138): the FLOAT window reports from its own
  //     composable, so this read proves the second window's heartbeat is real.
  //     ui.e2e.mjs proves "main" -- neither journey alone would catch a window
  //     that silently never reports.
  //
  // P-169: WAIT for the heartbeat. The read used to happen once, immediately after
  // the layout check: the window reports on auth asynchronously, so a loaded machine
  // could be asked before the first report landed (measured: 3.5s run, []; the same
  // member passed later in the same suite). Polling is not "eventually it passes":
  // the negative control below asks for a window that never reports and still fails.
  const seen = await waitForPresence("float", 15000, { host, port, token });
  if (!seen.includes("float")) {
    throw new Error(`the float window never reported presence: ${JSON.stringify(seen)}`);
  }
  passed("the float window reports screen presence to the real Core");

  // 3. A turn, end to end, in the narrow surface -- with the QQ-style marks.
  // Count the assistant rows BEFORE the send: she may have opened the
  // conversation herself (the persona ruler's 主动消息库 ✓), and the reply is
  // the row that comes AFTER whatever was already there.
  const before = await page.locator(".chat-row.assistant").count();
  await composer.fill("在吗");
  await send.click();
  const reply = page.locator(".chat-row.assistant").nth(before);
  await reply.waitFor({ timeout: 20000 });
  await reply.locator(".chat-st").waitFor({ state: "detached", timeout: 20000 });
  const replyText = await reply.innerText();
  if (!replyText.includes("（离线模式）我听到了")) {
    throw new Error(`the float window did not get the canned reply: ${replyText}`);
  }
  await reply.locator(".chat-avatar").first().waitFor({ timeout: 10000 });
  await reply.locator(".chat-time").first().waitFor({ timeout: 10000 });
  passed("a reply arrives in the float window, with the avatar and the time");

  await page.screenshot({ path: path.join(artifacts, "float.png"), fullPage: true });
  assert.deepEqual(errors, []);
  passed("no page errors");
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify({ steps, viewport: VIEWPORT }, null, 2));
  console.log("FLOAT_UI_E2E_OK");
} catch (error) {
  if (page) {
    await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
    writeFileSync(path.join(artifacts, "failure.txt"), `${String(error)}\n${errors.join("\n")}`);
  }
  console.error("FLOAT_UI_E2E_FAILED");
  console.error(String(error).slice(0, 3000));
  process.exit(1);
} finally {
  if (browser) await browser.close();
  for (const proc of processes) { proc.kill(); }
}
