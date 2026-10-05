// Appearance integration checks; real offline Core and native bridge substitute.
// Real Core + browser, with the native Tauri startup bridge substituted locally.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const artifacts = path.join(root, "output", "playwright", "appearance");
mkdirSync(artifacts, { recursive: true });
// Reserved but NOT created: Core bootstraps its own data root (a node-pre-
// created directory denies file creation to the Core process on this machine,
// see life-project.e2e.mjs).
const data = path.join(tmpdir(), `sora-appearance-e2e-${randomUUID().slice(0, 8)}`);
const env = { ...process.env, SORA_MODEL_PROFILE: "offline-v1", SORA_VOICE_PROFILE: "disabled" };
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
    proc.once("exit", (code) => { clearTimeout(timeout); reject(new Error(`startup exited: ${code}`)); });
    proc.stderr.on("data", () => {});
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
  const core = launch(path.join(root, "core", ".venv", "Scripts", "python.exe"),
    ["-m", "sora", "--data-dir", data, "--host", "127.0.0.1", "--port", "0"], path.join(root, "core"));
  const ready = await matchOutput(core, /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/);
  const [, token, host, portText] = ready;
  const port = Number(portText);
  const vite = launch(process.execPath, [path.join(shell, "node_modules", "vite", "bin", "vite.js"),
    "--host", "127.0.0.1", "--port", String(vitePort), "--strictPort"], shell);
  await matchOutput(vite, /http:\/\/127\.0\.0\.1:\d+\//);
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  page = await context.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.exposeFunction("soraTestHealth", async () => {
    const response = await fetch(`http://${host}:${port}/health`);
    assert.equal(response.ok, true);
    return response.json();
  });
  await page.addInitScript(({ host, port, token, data }) => {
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


  const nav = page.locator('nav[aria-label="主要导航"]');
  const input = page.locator('textarea.composer-input');
  const checkImages = async () => {
    await page.waitForFunction(() => [...document.images].every(img => img.complete && img.naturalWidth > 0));
  };
  await checkImages();
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'anna');
  assert.equal(await page.locator('.anna-figure').count(), 1);
  await page.screenshot({ path: path.join(artifacts, 'anna-desktop.png') });
  await page.getByRole('button', { name: '聊聊今天发生的小事', exact: true }).click();
  assert.equal(await input.inputValue(), '聊聊今天发生的小事');
  assert.equal(await input.evaluate(el => el === document.activeElement), true);
  assert.equal(await page.locator('.chat-row.user').count(), 0);
  await input.fill('保留这份未发送的草稿');
  await page.getByRole('button', { name: '帮我梳理一下思路', exact: true }).click();
  assert.equal(await input.inputValue(), '保留这份未发送的草稿');
  passed('starters fill and focus, never send or overwrite a draft');
  await page.getByRole('button', { name: '专心聊天', exact: true }).click();
  assert.equal(await page.locator('.presence-area').isVisible(), false);
  await page.getByRole('button', { name: '显示陪伴场景', exact: true }).click();
  await page.getByRole('button', { name: '外观与主题', exact: true }).click();
  await page.getByRole('radio', { name: '樱花小憩场景', exact: true }).check();
  await nav.getByRole('button', { name: '相伴', exact: true }).click();
  assert.match(await page.locator('.anna-figure').getAttribute('src'), /sakura-character/);
  assert.equal(await input.inputValue(), '保留这份未发送的草稿');
  await checkImages();
  await page.screenshot({ path: path.join(artifacts, 'anna-sakura.png') });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('.connection-state[data-state="authed"]').waitFor();
  assert.match(await page.locator('.anna-figure').getAttribute('src'), /sakura-character/);
  passed('focus mode, scene selection and preference persistence');
  await page.getByRole('button', { name: '外观与主题', exact: true }).click();
  await page.getByRole('radio', { name: 'Sora 原有皮肤', exact: true }).check();
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'sora');
  await page.getByRole('radio', { name: '八奈见皮肤', exact: true }).check();
  await page.getByRole('radio', { name: '虹彩日常场景', exact: true }).check();
  await page.getByRole('radio', { name: '主题插画', exact: true }).check();
  await page.screenshot({ path: path.join(artifacts, 'appearance-settings.png'), fullPage: true });
  await page.locator('.settings-tabs').getByRole('button', { name: '模型与声音', exact: true }).click();
  assert.equal(await page.locator('.provider-section').isVisible(), true);
  assert.equal(await page.locator('.appearance-settings').count(), 0);
  await page.locator('.settings-tabs').getByRole('button', { name: '数据与工具', exact: true }).click();
  await page.getByRole('heading', { name: '设置 · 备份与恢复', exact: true }).waitFor();
  passed('theme switch and separated settings keep management features reachable');
  const sibling = await page.context().newPage();
  await sibling.goto('http://127.0.0.1:' + vitePort + '/themes/anna/manifest.json');
  await sibling.evaluate(() => localStorage.setItem('sora.appearance.v1', JSON.stringify({ theme: 'sora', scene: 'sakura', portrait: 'illustration' })));
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'sora');
  await sibling.evaluate(() => localStorage.setItem('sora.appearance.v1', '{broken json'));
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'anna');
  await sibling.close();
  passed('cross-window appearance synchronization and malformed storage fallback');
  await nav.getByRole('button', { name: '相伴', exact: true }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await checkImages();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false);
  const starterBox = await page.locator('.starter-button').first().boundingBox();
  const logBox = await page.locator('.chat-log').boundingBox();
  assert.ok(starterBox && logBox && starterBox.y + starterBox.height <= logBox.y + logBox.height, 'mobile starter must not be clipped by composer');
  const sendBox = await page.locator('button.send-button').boundingBox();
  const navBox = await page.locator('.nav-rail').boundingBox();
  assert.ok(sendBox && navBox && sendBox.y + sendBox.height <= navBox.y, 'mobile send button must be above navigation without scrolling');
  await page.screenshot({ path: path.join(artifacts, 'anna-mobile.png'), fullPage: true });
  await nav.getByRole('button', { name: '更多', exact: true }).click();
  await page.locator('.mobile-more').getByRole('button', { name: '项目', exact: true }).click();
  await page.getByTestId('project-panel').waitFor();
  await nav.getByRole('button', { name: '更多', exact: true }).click();
  await page.locator('.mobile-more').getByRole('button', { name: '设置', exact: true }).click();
  await page.locator('.settings-tabs').getByRole('button', { name: '外观与主题', exact: true }).click();
  await page.getByRole('radio', { name: '八奈见皮肤', exact: true }).waitFor();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false);
  passed('390px layout and mobile secondary navigation');
  await page.emulateMedia({ reducedMotion: 'reduce' });
  assert.equal(await page.locator('.settings-tabs button').first().evaluate(el => getComputedStyle(el).transitionDuration), '0s');
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByRole('radio', { name: '原有 Live2D', exact: true }).check();
  await nav.getByRole('button', { name: '相伴', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.avatar-stage[data-ready="true"]') || document.querySelector('.avatar-feedback button'), { timeout: 60000 });
  assert.equal(await page.locator('.avatar-stage').getAttribute('data-ready'), 'true', await page.locator('.avatar-stage').innerText());
  assert.equal(await page.locator('.anna-figure').count(), 0);
  await page.getByRole('button', { name: '专心聊天', exact: true }).click();
  await page.getByRole('button', { name: '显示陪伴场景', exact: true }).click();
  await page.locator('.avatar-stage[data-ready="true"]').waitFor({ timeout: 60000 });
  await page.screenshot({ path: path.join(artifacts, 'live2d-compatibility.png') });
  passed('existing Live2D renderer mounts and remounts behind themed decorations');
  assert.deepEqual(errors, []);
  passed('reduced motion and no browser runtime errors');
  writeFileSync(path.join(artifacts, 'report.json'), JSON.stringify(report, null, 2));
  console.log('APPEARANCE_UI_E2E_OK');
} catch (error) {
  if (page) {
    await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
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
