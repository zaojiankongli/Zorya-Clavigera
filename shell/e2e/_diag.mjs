// Diagnostic: why is the send button not clickable?
import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { once } from "node:events";
import { mkdtempSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const data = mkdtempSync(path.join(tmpdir(), "sora-diag3-"));
const env = { ...process.env, SORA_MODEL_PROFILE: "offline-v1", SORA_VOICE_PROFILE: "disabled", SORA_PACING: "off" };
delete env.SORA_OPENAI_API_KEY; delete env.SORA_MIMO_API_KEY;
const procs = [];
function launch(exe, args, cwd) { const p = spawn(exe, args, { cwd, env, windowsHide: true, stdio: ["ignore","pipe","pipe"] }); procs.push(p); return p; }
function matchOutput(proc, re) { return new Promise((res, rej) => { let o = ""; const t = setTimeout(() => rej(new Error("timeout")), 30000);
  proc.stdout.on("data", (c) => { o += c.toString(); const m = o.match(re); if (m) { clearTimeout(t); res(m); } });
  proc.on("error", (e) => { clearTimeout(t); rej(e); }); proc.once("exit", (c) => { clearTimeout(t); rej(new Error("exit " + c)); });
  proc.stderr.on("data", () => {}); }); }
try {
  const probe = createServer(); probe.listen(0, "127.0.0.1"); await once(probe, "listening");
  const vitePort = probe.address().port; await new Promise((r) => probe.close(r));
  const core = launch(coreExe(root), coreArgs(["--data-dir",data,"--host","127.0.0.1","--port","0"]), path.join(root, "core"));
  const ready = await matchOutput(core, /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/);
  const [, token, host, portText] = ready; const port = Number(portText);
  const vite = launch(process.execPath, [path.join(shell,"node_modules","vite","bin","vite.js"),"--host","127.0.0.1","--port",String(vitePort),"--strictPort"], shell);
  await matchOutput(vite, /http:\/\/127\.0\.0\.1:\d+\//);
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  await page.exposeFunction("soraTestHealth", async () => (await fetch("http://"+host+":"+port+"/health")).json());
  await page.addInitScript(({ host, port, token, data }) => {
    window.isTauri = true;
    const state = { phase: "ready", ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data }, error: null, restarts: 0 };
    window.__TAURI_INTERNALS__ = { transformCallback: (cb) => cb, invoke: async (cmd) => {
      if (cmd === "core_status" || cmd === "core_restart") return state;
      if (cmd === "core_health") return window.soraTestHealth();
      if (cmd === "toggle_float_window") return true;
      throw new Error("unsupported bridge call: " + cmd); } };
  }, { host, port, token, data });
  await page.goto("http://127.0.0.1:" + vitePort + "/", { waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  await page.locator("button.send-button").waitFor();
  const info = await page.locator("button.send-button").evaluate((el) => ({
    disabled: el.disabled,
    visible: !!(el.offsetWidth || el.offsetHeight),
    rect: el.getBoundingClientRect().toJSON(),
    composerHTML: el.closest(".composer") ? "ok" : "missing",
  }));
  console.log("button info:", JSON.stringify(info));
  const ta = await page.locator("textarea").inputValue();
  console.log("textarea value:", JSON.stringify(ta));
  await page.locator("textarea").fill("我叫阿策，我喜欢咖啡。");
  await new Promise((r) => setTimeout(r, 500));
  const after = await page.locator("button.send-button").evaluate((el) => ({ disabled: el.disabled }));
  console.log("after fill:", JSON.stringify(after));
  await browser.close();
} finally { for (const p of procs) { try { p.kill(); } catch {} } }