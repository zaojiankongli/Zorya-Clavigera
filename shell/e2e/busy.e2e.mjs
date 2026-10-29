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
import { coreArgs, coreExe } from "./coreTarget.mjs";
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
    const proc = spawn(coreExe(REPO), coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]), {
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
  // P-146: the schedule is now editable from the card itself, so the journey uses
  // that entrance rather than a second socket (which the card would never see:
  // life.state is a reply, not a broadcast).
  await page.locator("#shared-things-toggle").evaluate((el) => {
    el.checked = true;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  // P-186: the card stages her day in its own row; assert the hook so a copy
  // edit cannot pass for a regression (or the other way round).
  await page.locator('[data-testid="life-stage"]').waitFor({ timeout: 20000 });
  await page.locator('[data-testid="life-workday-edit"]').click();
  await page.locator('[data-testid="life-workday-start"]').fill("00:00");
  await page.locator('[data-testid="life-workday-end"]').fill("23:59");
  await page.locator('[data-testid="life-workday-save"]').click();
  await waitUntil(
    async () => (await page.locator('[data-testid="life-workday"]').innerText({ timeout: 1000 })).includes("00:00–23:59"),
    15000,
    "the workday to be saved and shown",
  );
  console.log("PASS  the workday is set from the card");

  // P-156: an interest can be recorded from the card. life.interest.add had
  // validation and no caller; the card showed her interests and could never add
  // one.
  await page.locator('[data-testid="life-interest-open"]').click();
  await page.locator('[data-testid="life-interest-label"]').fill("手冲咖啡");
  await page.locator('[data-testid="life-interest-kind"]').selectOption("taste");
  await page.locator('[data-testid="life-interest-add"]').click();
  await waitUntil(
    async () => (await page.locator('[data-testid="life-interests"]').innerText({ timeout: 1000 })).includes("手冲咖啡"),
    15000,
    "the new interest to appear on the card",
  );
  console.log("PASS  an interest can be recorded from the card");

  // P-170: and it can be taken back. The first click only arms the confirm (the
  // two-step shape the exception chips use), the second one deletes.
  await page.locator('[data-testid="life-interest-trim"]').click();
  const removeButton = page.getByTestId(/^life-interest-remove-/).first();
  await removeButton.waitFor({ timeout: 10000 });
  await removeButton.click();
  if (!(await removeButton.innerText({ timeout: 1000 })).includes("确定删")) {
    throw new Error("the first click must arm the confirm, not delete");
  }
  await removeButton.click();
  // The row itself disappears when the last interest goes, so "absent" is success:
  // reading innerText from a vanished row times out and reads as a failure.
  await waitUntil(
    async () => {
      const row = page.locator('[data-testid="life-interests"]');
      if ((await row.count()) === 0) return true;
      // P-355: the comment above says what this line has to do, and it did not do
      // it. `innerText()` with no options waits Playwright's 30 s default, so when
      // the row is detached between `count()` and this call the whole predicate
      // HANGS for 30 s instead of failing fast and being retried -- and the outer
      // 15 s budget never gets a second look. Measured 2026-10-29: reproducible
      // 1/2 runs under concurrent load, 0/9 runs when the machine is idle; the
      // failure text is "locator.innerText: Timeout 30000ms exceeded", which looks
      // like a product defect and is not one.
      return !(await row.first().innerText({ timeout: 1000 })).includes("手冲咖啡");
    },
    15000,
    "the interest to disappear from the card",
  );
  console.log("PASS  an interest can be taken back from the card");

  // 1. She is busy -- through the CARD's own control, the path a person takes.
  //    (Setting it from a second socket answers that socket only: life.state is a
  //    reply, not a broadcast, so the card would keep saying 周末. Driving the
  //    button is both more faithful and covers the chips, which had no e2e.)
  // The section is a CSS-only disclosure (a visually hidden checkbox drives
  // `#shared-things`), so the checkbox itself cannot take a pointer click at this
  // viewport -- the sticky conversation heading covers it. Setting the property is
  // exactly what a label click does to it.
  await page.locator("#shared-things-toggle").evaluate((el) => {
    el.checked = true;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  const busyChip = page.locator('[data-testid="life-exceptions"] button', { hasText: "在忙" });
  await busyChip.waitFor({ timeout: 20000 });
  // Dispatched rather than pointer-clicked: the card lives inside the scrollable
  // 「你们的事」 panel, and at 1280x900 Playwright's minimal scroll leaves the chip
  // under the sticky conversation heading, so hit-testing refuses the click. This
  // step is about the card's own data path (chip -> Core -> card); reachability of
  // the panel is what appearance.e2e measures. The handler still runs.
  await busyChip.scrollIntoViewIfNeeded();
  await busyChip.click({ force: true });
  console.log("PASS  the busy override is set in Core");

  // 1b. The card follows Core, not a local flag: the override was set over the
  // protocol by ANOTHER client, and the push snapshot must reach this window.
  // P-142: it also has to say WHEN the exception ends -- 「在忙」 set without a
  // day never expires, and that is exactly what the suffix says.
  const lifeCard = page.locator('[data-testid="life-card"]');
  await lifeCard.waitFor({ timeout: 20000 });
  // Wait for the reply to land: the chip answers over the socket, so the card
  // updates a beat after the click.
  const phaseText = await waitUntil(async () => {
    const text = await page.locator('[data-testid="life-phase"]').innerText({ timeout: 1000 });
    return text.includes("在忙") ? text : null;
  }, 15000, "the life card to follow the override");
  if (!phaseText.includes("没有结束时间")) {
    throw new Error("the card dropped when the exception ends: " + phaseText);
  }
  console.log("PASS  the life card shows the override and when it ends");

  // 2. A message sent now is PARKED, and she says so in the UI.
  //
  // SORA_PACING=park makes this deterministic: while the busy override runs the
  // coin always parks, so one send is enough (no retry loop, no 0.35^N flake).
  const statusLine = page.locator('[data-testid="conversation-typing"]');
  await composer.fill("在吗");
  await page.locator("button.send-button").click();
  await statusLine.waitFor({ timeout: 20000 });
  const parkedText = await statusLine.innerText({ timeout: 1000 });
  if (!parkedText.includes("等一下")) {
    throw new Error(`the parked message was not explained: ${parkedText}`);
  }
  const lineText = await statusLine.innerText({ timeout: 1000 });
  console.log(`PASS  the parked message is explained with her own words (${lineText})`);

  // 3. Clearing the hold delivers the parked message; the line goes away...
  //
  // A previous "she peeked" turn may still be releasing its controller slot,
  // and flush_deferred skips a conversation with a turn in flight -- the app
  // polls again on a 30 s pump. So give the delivery a real window.
  await sleep(2000);
  const before = await page.locator(".chat-row.assistant").count();
  const clearChip = page.locator('[data-testid="life-exceptions"] button', { hasText: "清除" });
  await clearChip.waitFor({ timeout: 20000 });
  await clearChip.scrollIntoViewIfNeeded();
  await clearChip.click({ force: true });
  await waitUntil(async () => (await page.locator(".chat-row.assistant").count()) > before, 120000, "the deferred reply");
  // 3b. And once the hold lifts, the card stops claiming she is busy.
  await waitUntil(
    async () => !(await page.locator('[data-testid="life-phase"]').innerText({ timeout: 1000 })).includes("在忙"),
    20000,
    "the life card to drop the cleared override",
  );
  console.log("PASS  clearing the override also clears it on the card");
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
