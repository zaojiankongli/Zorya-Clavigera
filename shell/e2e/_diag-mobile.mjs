// Diagnostic: mobile (390x844) chat-column box measurements — why are the
// starters clipped? Prints the real boxes so a CSS fix targets numbers, not
// guesses. Same setup as appearance.e2e.mjs (offline Core + vite + bridge).
import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { once } from "node:events";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { appendFileSync, mkdirSync } from "node:fs";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const data = path.join(tmpdir(), `sora-diag-mobile-${randomUUID().slice(0, 8)}`);
mkdirSync(path.join(root, "output", "playwright", "appearance"), { recursive: true });
const env = { ...process.env, SORA_MODEL_PROFILE: "offline-v1", SORA_VOICE_PROFILE: "disabled", SORA_PACING: "off" };
delete env.SORA_OPENAI_API_KEY;
delete env.SORA_MIMO_API_KEY;
const procs = [];
function launch(exe, args, cwd) { const p = spawn(exe, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] }); procs.push(p); return p; }
function matchOutput(proc, re, name) { return new Promise((res, rej) => { let o = ""; const t = setTimeout(() => rej(new Error(`timeout ${name}: ${o.slice(-200)}`)), 30000);
  proc.stdout.on("data", (c) => { o += c.toString().replace(/\x1b\[[0-9;]*m/g, ""); appendFileSync(path.join(root, "output", "playwright", "appearance", `diag-${name}.stdout.log`), c); const m = o.match(re); if (m) { clearTimeout(t); res(m); } });
  proc.on("error", (e) => { clearTimeout(t); rej(e); }); proc.once("exit", (c) => { clearTimeout(t); rej(new Error(`exit ${name} ${c}`)); });
  proc.stderr.on("data", (c) => appendFileSync(path.join(root, "output", "playwright", "appearance", "diag-core.stderr.log"), c)); }); }
try {
  const probe = createServer(); probe.listen(0, "127.0.0.1"); await once(probe, "listening");
  const vitePort = probe.address().port; await new Promise((r) => probe.close(r));
  const core = launch(coreExe(root), coreArgs(["--data-dir", data, "--host", "127.0.0.1", "--port", "0"]), path.join(root, "core"));
  const ready = await matchOutput(core, /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/, "core");
  const [, token, host, portText] = ready; const port = Number(portText);
  const vite = launch(process.execPath, [path.join(shell, "node_modules", "vite", "bin", "vite.js"), "--host", "127.0.0.1", "--port", String(vitePort), "--strictPort"], shell);
  await matchOutput(vite, /http:\/\/127\.0\.0\.1:\d+\//, "vite");
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.addInitScript(({ host, port, token, data }) => {
    window.isTauri = true;
    const state = { phase: "ready", ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data }, error: null, restarts: 0 };
    window.__TAURI_INTERNALS__ = { transformCallback: (cb) => cb, invoke: async (cmd) => {
      if (cmd === "core_status" || cmd === "core_restart") return state;
      if (cmd === "core_health") return (await fetch("http://" + host + ":" + port + "/health")).json();
      if (cmd === "toggle_float_window") return true;
      if (cmd === "provider_config_get") return {};
      if (cmd === "provider_config_set") return [];
      if (cmd === "body_status" || cmd.startsWith("body_")) return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
      throw new Error("unsupported bridge call: " + cmd); } };
  }, { host, port, token, data });
  await page.goto(`http://127.0.0.1:${vitePort}/`, { waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  await page.locator("button.send-button").waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  const boxes = await page.evaluate(() => {
    const grab = (sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { sel, y: +r.y.toFixed(1), bottom: +(r.y + r.height).toFixed(1), height: +r.height.toFixed(1) };
    };
    const log = document.querySelector(".chat-log");
    return [
      grab(".companion-view"), grab(".conversation-area"), grab(".conversation-heading"),
      grab(".recent-card"), grab(".reflection-review"), grab(".chat-pane"), grab(".chat-log"),
      grab(".chat-empty"), grab(".chat-starters"), grab(".starter-button"), grab(".composer"),
      { sel: ".chat-log scrollHeight/clientHeight", height: log ? `${log.scrollHeight}/${log.clientHeight}` : "-" },
      { sel: "dvh", height: `${window.innerHeight}` },
    ];
  });
  for (const b of boxes) console.log(JSON.stringify(b));
  await page.screenshot({ path: path.join(root, "output", "playwright", "appearance", "diag-mobile.png"), fullPage: true });
  await browser.close();
  console.log("DIAG_MOBILE_OK");
} finally {
  for (const p of procs) { try { p.kill(); } catch { /* already gone */ } }
}
