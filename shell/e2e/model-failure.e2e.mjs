// Real Core + WS + browser; native bridge substituted, provider is a local fault server.
// No paid model requests. Verifies error/partial/recovery semantics, not model quality.
import assert from "node:assert/strict";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import { createServer as createHttpServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const artifacts = path.join(root, "output", "playwright", "model-failure");
mkdirSync(artifacts, { recursive: true });
// Reserved but NOT created: Core bootstraps its own data root (a node-pre-
// created directory denies file creation to the Core process on this machine,
// see life-project.e2e.mjs).
// Under the repository, not %TEMP%: the Core child inherits this path and this
// machine's %TEMP% is not writable for it. `output/` is gitignored.
const scratch = path.join(root, "output", "e2e-scratch");
const data = path.join(scratch, `model-failure-${randomUUID().slice(0, 8)}`);
// Discard all inherited provider configuration, including generic fallback keys.
const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
  !key.startsWith("SORA_") && !["OPENAI_API_KEY", "OPENAI_BASE_URL"].includes(key)));
env.TEMP = scratch;
env.TMP = scratch;
env.TMPDIR = scratch;
const syntheticSecret = "sk-local-fault-test-not-a-real-key";
let requestCount = 0;
let rateLimitCount = 0;
let cutCount = 0;
const sockets = new Set();
function lastUserText(body) {
  try {
    const parsed = JSON.parse(Buffer.concat(body).toString("utf8"));
    const messages = Array.isArray(parsed.messages) ? parsed.messages : [];
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === "user") return String(messages[i].content ?? "");
    }
  } catch { /* a body without user text cannot carry a turn */ }
  return "";
}
const gateway = createHttpServer(async (req, res) => {
  if (req.method !== "POST" || req.url !== "/v1/chat/completions") {
    res.writeHead(404); res.end(); return;
  }
  const body = [];
  for await (const chunk of req) body.push(chunk);
  requestCount++;
  // Faults are keyed to the USER TURN, not to request order: Core also calls
  // the model while composing her own opening line at boot (P-117). Counting
  // requests let that boot call consume the 429 and the first turn succeeded.
  const userText = lastUserText(body);
  if (userText.includes("这是合成限流测试")) {
    rateLimitCount++;
    res.writeHead(429, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: { message: `Rejected ${syntheticSecret}` } })); return;
  }
  res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
  if (userText.includes("这是合成中断测试")) {
    cutCount++;
    res.write(`data: ${JSON.stringify({ choices: [{ delta: { content: "这是中断前保存的片段" }, finish_reason: null }] })}\n\n`);
    // Real HTTP midstream termination, not a mocked model or Core message.
    setTimeout(() => res.destroy(), 150); return;
  }
  const piece = userText.includes("限流后再次发送") ? "恢复回复 2"
    : userText.includes("中断后再次发送") ? "恢复回复 4"
      : `改写回复 ${requestCount}`;
  res.end(`data: ${JSON.stringify({ choices: [{ delta: { content: piece }, finish_reason: null }] })}\n\n`
    + `data: ${JSON.stringify({ choices: [{ delta: {}, finish_reason: "stop" }] })}\n\ndata: [DONE]\n\n`);
});
gateway.on("connection", (socket) => { sockets.add(socket); socket.on("close", () => sockets.delete(socket)); });
gateway.listen(0, "127.0.0.1");
await once(gateway, "listening");
Object.assign(env, {
  SORA_DATA_ROOT: data, SORA_MODEL_PROFILE: "openai-compatible-default",
  SORA_OPENAI_API_KEY: syntheticSecret, SORA_OPENAI_MODEL: "local-failure-fixture",
  SORA_OPENAI_BASE_URL: `http://127.0.0.1:${gateway.address().port}/v1`,
  SORA_VOICE_PROFILE: "disabled", SORA_SQLITE_VEC: "0",
  // SORA_PACING=off: no reply holds, no pacing coin (see reply_pacing.py).
  SORA_PACING: "off",
});
const processes = [];
let browser;
let page;
const errors = [];
const report = { steps: [], dataDir: data, provider: "local controlled HTTP fault server", remoteProviderRequests: 0 };
const events = [];

function launch(executable, args, cwd) {
  const proc = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  processes.push(proc);
  return proc;
}

function matchOutput(proc, expression) {
  return new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error(`startup timed out waiting for ${expression}`)), 30000);
    proc.stdout.on("data", (chunk) => {
      // Vite 8 wraps the port digits in ANSI color codes
      // (http://127.0.0.1:\x1b[1m5173\x1b[22m/), which made the URL regex
      // unmatchable and every run "time out" before the browser even opened.
      output += chunk.toString().replace(/\x1b\[[0-9;]*m/g, "");
      const match = output.match(expression);
      if (match) { clearTimeout(timeout); resolve(match); }
    });
    proc.on("error", (error) => { clearTimeout(timeout); reject(error); });
    let stderr = "";
    proc.stderr.on("data", (chunk) => { stderr += chunk.toString(); });
    proc.once("exit", (code) => {
      clearTimeout(timeout);
      reject(new Error(`startup exited: ${code}\n${stderr.slice(-1500)}`));
    });
  });
}

function passed(name) {
  report.steps.push(name);
  console.log(`PASS ${name}`);
}

try {
  const portProbe = createServer();
  portProbe.listen(0, "127.0.0.1");
  await once(portProbe, "listening");
  const vitePort = portProbe.address().port;
  await new Promise((resolve) => portProbe.close(resolve));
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
  // Playwright resolves its artifact temp from THIS process's environment, so
  // the redirect must be on process.env, not only in the child `env` above.
  process.env.TEMP = scratch;
  process.env.TMP = scratch;
  process.env.TMPDIR = scratch;
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("websocket", (socket) => socket.on("framereceived", ({ payload }) => {
    const event = JSON.parse(String(payload));
    if (event.type.startsWith("conversation.")) events.push(event);
  }));
  await page.exposeFunction("soraTestHealth", async () => {
    const response = await fetch(`http://${host}:${port}/health`);
    assert.equal(response.ok, true);
    return response.json();
  });
  await page.addInitScript(({ host, port, token, data }) => {
    // Exercise compatibility with older Core error events without message_id.
    // The Core and WS stay real; only terminal metadata is stripped in the browser.
    const NativeWebSocket = window.WebSocket;
    window.soraLegacyTerminals = 0;
    window.WebSocket = class extends NativeWebSocket {
      constructor(...args) {
        super(...args);
        this.addEventListener("message", (event) => {
          const reply = JSON.parse(event.data);
          if (reply.type !== "conversation.run_state" || reply.payload.status !== "error"
            || !reply.payload.message_id) return;
          event.stopImmediatePropagation();
          delete reply.payload.message_id;
          window.soraLegacyTerminals++;
          this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(reply) }));
        });
      }
    };
    const state = { phase: "ready", ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data },
      error: null, restarts: 0 };
    // @tauri-apps/api v2's isTauri() reads globalThis.isTauri, while invoke() reads
    // window.__TAURI_INTERNALS__. Mocking only __TAURI_INTERNALS__ leaves isTauri()
    // false, so the shell's refresh() returns immediately and never connects - which
    // is what made this test hang waiting for an authenticated state.
    window.isTauri = true;
    window.__TAURI_INTERNALS__ = {
      transformCallback: (callback) => callback,
      invoke: async (command) => {
        if (command === "core_status" || command === "core_restart") return state;
        if (command === "core_health") return window.soraTestHealth();
        if (command === "toggle_float_window") return true;
        if (command === "provider_config_get") return {};
        if (command === "provider_config_set") return [];
        // The shell polls body_status on mount and every 2 s. Leaving it unsupported
        // made the app render its connection-error banner for the whole run, so the
        // "no browser runtime errors" step was asserting on a page that was itself in
        // an error state. Returning the main-surface state exercises the real path.
        if (command === "body_status") return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
        if (command.startsWith("body_")) return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
        throw new Error(`unsupported bridge call: ${command}`);
      },
    };
  }, { host, port, token, data });
  await page.goto(`http://127.0.0.1:${vitePort}/`, { waitUntil: "domcontentloaded" });
  // Wait on the connection element's data-state, not on its display text. The text is
  // user-facing copy ("已连接") and changed when the UI was rewritten; the data-state
  // attribute is the stable hook. Waiting on the old literal made this test fail for
  // an unknown number of rounds without anyone noticing, because it was never run.
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  // The wizard is removed from the DOM asynchronously; wait for the composer to be
  // visible before driving it. Without this the next click raced the dismissal.
  await page.locator("button.send-button").waitFor();
  passed("onboarding and authenticated Core");

  async function send(text, expectedStatus, expectedText = "") {
    const previous = await page.locator(".chat-row.assistant").count();
    await page.locator("textarea.composer-input").fill(text);
    await page.locator("button.send-button").click();
    const row = page.locator(".chat-row.assistant").nth(previous);
    await row.waitFor();
    if (expectedStatus === "error") {
      // A failed run now SAYS why (P-17): the reason sentence replaces the old
      // vague「未完成」label, and the row itself appears only when the run ended
      // (QQ-style: no placeholder bubble while it was still running).
      await row.locator('[data-testid="chat-run-error"]').waitFor();
    } else {
      await row.locator(".chat-st").waitFor({ state: "detached" });
    }
    if (expectedText) assert.equal(await row.locator(".chat-body").innerText(), expectedText);
    await page.locator("textarea.composer-input").fill("下一轮草稿");
    assert.equal(await page.locator("button.send-button").isEnabled(), true);
    await page.locator("textarea.composer-input").fill("");
    assert.equal((await page.locator("body").innerText()).includes(syntheticSecret), false);
  }
  await send("这是合成限流测试，请简短回应。", "error");
  // The failed reply has no body at all (an empty bubble is exactly the
  // "loading bubble" the user asked to remove) and carries the reason instead.
  // Scoped to the failed turn: she may have opened the conversation herself
  // (the persona ruler's 主动消息库 ✓), and HER row carries a body.
  // P-175: anchor to the FAILED ROW, not the last assistant row. The old shape was a
  // position assumption: her own opening message is also an assistant row, and a
  // message landing after the failed turn would make this read HER body.
  const failedRow = page.locator(
    '.chat-row.assistant:has([data-testid="chat-run-error"])',
  );
  assert.equal(await failedRow.locator(".chat-body").count(), 0);
  // P-366: this used to assert only that SOME text appeared, and that is how the shell
  // spent months telling a rate-limited user to "check API Key, model name and quota" —
  // the one thing that was not wrong. HTTP 429 is the provider being busy, so the
  // sentence must say so, and must not send anyone to the key.
  const rateLimitLine = (await failedRow.locator('[data-testid="chat-run-error"]').innerText()).trim();
  assert.match(rateLimitLine, /忙|稍后|排队|过载/, `HTTP 429 must be explained as busy: ${rateLimitLine}`);
  assert.doesNotMatch(rateLimitLine, /API Key|密钥/, `HTTP 429 must not blame the key: ${rateLimitLine}`);
  assert.equal(events.some(e => e.type === "conversation.run_state" && e.payload.status === "error"), true);
  passed("HTTP 429 is an error, no gateway body leaks, composer unlocks");
  await page.screenshot({ path: path.join(artifacts, "rate-limit.png"), fullPage: true });
  await send("限流后再次发送的合成消息。", "complete", "恢复回复 2");
  passed("next turn succeeds after provider failure");
  await send("这是合成中断测试，请简短回应。", "error", "这是中断前保存的片段");
  passed("midstream disconnect preserves partial text but never marks it complete");
  await send("中断后再次发送的合成消息。", "complete", "恢复回复 4");
  passed("next turn succeeds after partial stream failure");
  assert.equal(await page.evaluate(() => window.soraLegacyTerminals), 2);
  const terminals = events.filter(e => e.type === "conversation.run_state" && e.payload.status === "error");
  assert.equal(terminals.length, 2);
  assert.equal(terminals.every(e => typeof e.payload.message_id === "string"), true);
  passed("Core sends message_id; legacy terminal without it also releases the composer");
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  // She may have opened the conversation herself (the persona ruler's 主动消息库 ✓),
  // so the count is relative: her own rows plus the ones these turns made.
  await page.waitForFunction(() => document.querySelectorAll(".chat-row.assistant").length >= 4);
  // The failed turn has NO body: an empty bubble is the "loading bubble" the user
  // asked to remove (QQ-style, 2026-10-19). Its reason line below replaces it.
  // The bodies are the turns this journey made: hers (the greeting) may come
  // first, so they are read from the end backwards.
  const bodies = await page.locator(".chat-row.assistant .chat-body").allInnerTexts();
  assert.deepEqual(bodies.slice(-3),
    ["恢复回复 2", "这是中断前保存的片段", "恢复回复 4"]);
  const failureLines = await page.locator(".chat-row.assistant [data-testid=\"chat-run-error\"]").allInnerTexts();
  assert.equal(failureLines.length, 2, "each failed turn states its reason");
  assert.ok(failureLines.every((line) => line.trim().length > 0));
  // P-366: neither of these two failures is an auth failure, so neither sentence may
  // point at the key — and the rate-limited one must still read as "busy" AFTER a reload,
  // i.e. the stored reason round-trips through Core and back into the same sentence.
  assert.equal(
    failureLines.every((line) => !/API Key|密钥/.test(line)),
    true,
    `no failure here is an auth failure, so none may blame the key: ${JSON.stringify(failureLines)}`,
  );
  assert.match(failureLines[0], /忙|稍后|排队|过载/, `the reloaded rate-limit sentence must still say busy: ${failureLines[0]}`);
  assert.equal(rateLimitCount, 1, "the rate-limit fault must hit the user turn once");
  assert.equal(cutCount, 1, "the midstream cut must hit the user turn once");
  assert.equal(JSON.stringify(events).includes(syntheticSecret), false);
  assert.deepEqual(errors, []);
  passed("reload preserves error/complete states and does not retry requests");
  await page.screenshot({ path: path.join(artifacts, "recovered.png"), fullPage: true });
  report.requestCount = requestCount;
  report.passed = true;
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2));
  console.log("MODEL_FAILURE_UI_E2E_OK");
} catch (error) {
  if (page) {
    await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
    writeFileSync(path.join(artifacts, "failure.txt"), `${String(error)}\n${errors.join("\n")}\n${await page.locator("body").innerText()}`);
  }
  throw error;
} finally {
  if (browser) await browser.close();
  for (const proc of processes.reverse()) {
    if (proc.exitCode === null) {
      const stopped = once(proc, "exit"); proc.kill(); await stopped;
    }
  }
  for (const socket of sockets) socket.destroy();
  await new Promise(resolve => gateway.close(resolve));
}
