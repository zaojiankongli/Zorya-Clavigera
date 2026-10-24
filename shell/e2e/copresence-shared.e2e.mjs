// E9: joint-attention highlight + shared activity progress, end to end.
// Real Core + real browser (the same substitution as life-project.e2e.mjs).
// The journey: 共处页 → 指一个共同注意对象（高亮条出现）→ 开始共同事项
// → 用户记一步（进度 1）→ 暂停（waiting_on 如实显示）→ 继续。
// Negative pin: with no jointly_attending session the highlight bar must NOT
// render (a bar without a session would be a fabricated shared attention).
import assert from "node:assert/strict";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, appendFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const artifacts = path.join(root, "output", "playwright", "copresence-shared");
mkdirSync(artifacts, { recursive: true });
// Under the repository, not %TEMP%: the Core child inherits this path and this
// machine's %TEMP% is not writable for it. `output/` is gitignored.
const scratch = path.join(root, "output", "e2e-scratch");
const data = path.join(scratch, `copresence-shared-${randomUUID().slice(0, 8)}`);
const env = {
  ...process.env,
  SORA_MODEL_PROFILE: "offline-v1",
  SORA_VOICE_PROFILE: "disabled",
  // SORA_PACING=off: no reply holds, no pacing coin -- a night run behaves
  // like a day run (see presence/reply_pacing.py).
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
const report = { steps: [], dataDir: data };

function launch(executable, args, cwd) {
  const proc = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  processes.push(proc);
  return proc;
}

function teeStderr(proc, name) {
  const file = path.join(artifacts, `${name}.stderr.log`);
  proc.stderr.on("data", (chunk) => appendFileSync(file, chunk));
}

function matchOutput(proc, expression) {
  return new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error(`startup timed out waiting for ${expression}`)), 30000);
    proc.stdout.on("data", (chunk) => {
      output += chunk.toString().replace(/\x1B\[[0-9;]*m/g, "");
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
  teeStderr(core, "core");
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
  await page.exposeFunction("soraTestHealth", async () => {
    const response = await fetch(`http://${host}:${port}/health`);
    assert.equal(response.ok, true);
    return response.json();
  });
  await page.addInitScript(({ host, port, token, data }) => {
    const state = { phase: "ready", ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data },
      error: null, restarts: 0 };
    window.isTauri = true;
    window.__TAURI_INTERNALS__ = {
      transformCallback: (callback) => callback,
      invoke: async (command) => {
        if (command === "core_status" || command === "core_restart") return state;
        if (command === "core_health") return window.soraTestHealth();
        if (command === "toggle_float_window") return true;
        if (command === "provider_config_get") return {};
        if (command === "provider_config_set") return [];
        if (command === "body_status") return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
        if (command.startsWith("body_")) return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
        throw new Error(`unsupported bridge call: ${command}`);
      },
    };
  }, { host, port, token, data });
  await page.goto(`http://127.0.0.1:${vitePort}/`, { waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  await page.getByText("便捷模式").click();
  await page.getByRole("button", { name: "创建保险库" }).click();
  await page.getByPlaceholder("例如：阿策").fill("阿策");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await page.getByRole("button", { name: "完成引导" }).click();
  await page.locator("button.send-button").waitFor();
  passed("onboarding and authenticated Core");

  const nav = page.locator('nav[aria-label="主要导航"]');
  await nav.getByRole("button", { name: "共处", exact: true }).click();
  await page.locator('[data-testid="copresence-panel"]').waitFor();

  // Negative pin first: no jointly_attending session → no highlight bar.
  assert.equal(await page.locator('[data-testid="joint-highlight"]').count(), 0,
    "no session, no highlight bar (fabricated shared attention)");
  passed("no joint session renders no highlight bar");

  // Propose + ack joint attention through the real UI.
  await page.locator('[data-testid="joint-ref-input"]').fill("《夜航船》第 3 段");
  await page.locator('[data-testid="joint-propose"]').click();
  await page.locator('[data-testid="joint-highlight"]').waitFor();
  const highlight = await page.locator('[data-testid="joint-highlight"]').innerText();
  assert.ok(highlight.includes("《夜航船》第 3 段"), `highlight must name the target: ${highlight}`);
  passed("joint attention highlight names the shared target");

  // Start a shared activity on top of that session.
  await page.locator('[data-testid="shared-start"]').click();
  await page.locator('[data-testid="shared-step-input"]').waitFor();
  assert.equal(await page.locator('[data-shared-count]').innerText(), "共同进度 0");
  const companion = await page.locator('[data-shared-step-companion]').innerText();
  assert.ok(companion.includes("需要模型"), `offline companion side must wait honestly: ${companion}`);
  passed("shared activity starts at zero with honest companion waiting");

  // One real user contribution step.
  await page.locator('[data-testid="shared-step-input"]').fill("我读完了这段，讲的是夜航里的分工");
  await page.locator('[data-testid="shared-contribute"]').click();
  await page.waitForFunction(() => document.querySelector("[data-shared-count]")?.textContent?.includes("1"));
  const userStep = await page.locator('[data-shared-step-user]').innerText();
  assert.ok(userStep.includes("夜航里的分工"), `user step must be recorded: ${userStep}`);
  passed("user contribution advances the shared progress");

  // Pause keeps the handoff point; waiting_on shows.
  await page.locator('[data-testid="shared-pause"]').click();
  await page.waitForFunction(() => document.querySelector('[data-shared-status]')?.getAttribute("data-shared-status") === "paused");
  assert.ok(await page.locator('[data-shared-waiting]').count() >= 1, "waiting_on must be visible while paused");
  passed("pause records waiting_on instead of pretending");

  // Resume clears waiting_on and re-enables contribution.
  await page.locator('[data-testid="shared-resume"]').click();
  await page.waitForFunction(() => document.querySelector('[data-shared-status]')?.getAttribute("data-shared-status") === "active");
  await page.waitForFunction(() => document.querySelector('[data-shared-waiting]') === null);
  await page.locator('[data-testid="shared-step-input"]').fill("继续下一段");
  assert.equal(await page.locator('[data-testid="shared-contribute"]').isDisabled(), false);
  passed("resume re-enables contribution and clears waiting_on");

  assert.deepEqual(errors, []);
  passed("no browser runtime errors");
  const { writeFileSync } = await import("node:fs");
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2));
  console.log("COPRESENCE_SHARED_E2E_OK");
} catch (error) {
  if (page) {
    await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
    const { writeFileSync } = await import("node:fs");
    writeFileSync(path.join(artifacts, "failure.txt"),
      `${String(error)}\n${errors.join("\n")}\n${await page.locator("body").innerText()}`);
  }
  throw error;
} finally {
  if (browser) await browser.close();
  for (const proc of processes.reverse()) {
    if (proc.exitCode === null) {
      const stopped = once(proc, "exit");
      proc.kill();
      await stopped;
    }
  }
}
