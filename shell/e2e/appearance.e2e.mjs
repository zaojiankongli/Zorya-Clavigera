// Appearance integration checks; real offline Core and native bridge substitute.
// Real Core + browser, with the native Tauri startup bridge substituted locally.
import assert from "node:assert/strict";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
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
//
// Under the repository rather than %TEMP%: the Core child inherits this path
// and this machine's %TEMP% is not writable for it (PermissionError on mkdir).
// `output/` is the existing artifact home and is gitignored, so this adds no
// tracked path.
const scratch = path.join(root, "output", "e2e-scratch");
const data = path.join(scratch, `appearance-${randomUUID().slice(0, 8)}`);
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
        if (command === "core_status" || command === "core_restart") {
          // P-07: Rust reports the structured fact only when the profile dir moved;
          // the shell maps it to a dismissible notice. The flag lets the journey
          // inject the restricted-machine shape without an unwritable filesystem.
          if (window.__webviewNotice) {
            return { ...state, webview_data_dir: { kind: "fallback", fallback: "D:/Sora/webview", default: "C:/Users/x/AppData/Local/app.sora.desktop" } };
          }
          return state;
        }
        if (command === "core_health") return window.soraTestHealth();
        if (command === "toggle_float_window") return true;
        // Flipped by the technical-error step below: a Tauri command rejects with a
        // plain ENGLISH sentence in production (Rust: "write provider config failed"),
        // and this is the only such boundary a browser journey can inject.
        if (command === "provider_config_get") {
          if (window.__providerConfigFail) throw new Error("read provider env failed: EACCES");
          return {};
        }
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
  // P-07: a moved profile directory must be REPORTED, not silently swallowed. The
  // mock answers core_status with the restricted-machine shape; the shell polls every
  // 2.5s, so the notice appears without a reload.
  await page.evaluate(() => { window.__webviewNotice = true; });
  const webviewNotice = page.locator('[data-testid="webview-data-dir-notice"]');
  await webviewNotice.waitFor({ timeout: 20000 });
  const webviewNoticeText = (await webviewNotice.innerText()).replace(/\s+/g, " ").trim();
  assert.ok(webviewNoticeText.includes("档案目录已切到数据目录"), webviewNoticeText);
  assert.ok(webviewNoticeText.includes("D:/Sora/webview"), "the fallback location must be visible");
  assert.ok(webviewNoticeText.includes("本地界面偏好"), webviewNoticeText);
  await page.screenshot({ path: path.join(artifacts, 'webview-profile-notice.png'), fullPage: true });
  passed("a moved webview profile directory is reported, not silent");
  await webviewNotice.getByRole("button", { name: "知道了" }).click();
  await webviewNotice.waitFor({ state: "detached", timeout: 5000 });
  passed("the webview profile notice is dismissible");
  await page.evaluate(() => { window.__webviewNotice = false; });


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
  // A Tauri rejection must read as a Chinese sentence with the raw cause kept as
  // labelled detail -- never as the whole message (the family measured 2026-10-19:
  // direct invoke rejections bypass the IPC code boundary). The mock throws the same
  // shape production does; the assertion is on the RENDERED text.
  // P-152: her posture can be reset without restarting Core. The appearance tab
  // is already open here; the button is the only caller of presentation.reset, so
  // the click is what proves the wiring (and the panel must still be mounted --
  // a later step asserts it unmounts when the tab changes).
  const resetButton = page.locator('[data-testid="presentation-reset"]');
  await resetButton.waitFor({ timeout: 20000 });
  await resetButton.click();
  const resetNotice = page.locator('[data-testid="presentation-reset-notice"]');
  await resetNotice.waitFor({ timeout: 20000 });
  const resetText = await resetNotice.innerText();
  if (!resetText.includes("默认姿态")) {
    throw new Error("the reset did not report back: " + resetText);
  }
  passed("her posture can be reset without restarting Core");

  await page.evaluate(() => { window.__providerConfigFail = true; });
  await page.locator('.settings-tabs').getByRole('button', { name: '模型与声音', exact: true }).click();
  const providerError = page.locator('.provider-section .error');
  await providerError.waitFor({ timeout: 20000 });
  const providerErrorText = (await providerError.innerText()).replace(/\s+/g, " ").trim();
  assert.ok(providerErrorText.startsWith("Provider 配置读取失败"), providerErrorText);
  assert.ok(providerErrorText.includes("技术原因") && providerErrorText.includes("read provider env failed"), providerErrorText);
  await page.screenshot({ path: path.join(artifacts, 'technical-error-detail.png'), fullPage: true });
  passed("a Tauri rejection renders as a Chinese sentence with labelled technical detail");

  await page.evaluate(() => { window.__providerConfigFail = false; });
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
  // P-288: the send button being ABOVE the nav is not the same as the row being
  // usable. Reading anna-mobile.png after the first version of P-287's fix showed the
  // send key stranded on a second row under a half-empty line, and (once that was
  // fixed) 「新对话」 broken across two lines. Neither moved the page's scrollWidth.
  // Measure the row the same way the inner-space journey does.
  const mobileRow = await page.evaluate(() => {
    const row = document.querySelector('.composer-actions');
    if (!row) return null;
    const box = row.getBoundingClientRect();
    return {
      overflowX: row.scrollWidth - Math.ceil(box.width),
      hasPicker: Boolean(row.querySelector('[data-testid="chat-thread"]')),
      kids: [...row.children].map((el) => {
        const r = el.getBoundingClientRect();
        return {
          label: (el.getAttribute('data-testid') || el.className || el.tagName).slice(0, 20),
          top: Math.round(r.top),
          right: Math.round(r.right),
          w: Math.round(r.width),
          h: Math.round(r.height),
        };
      }),
    };
  });
  appendFileSync(path.join(artifacts, 'diag-mobile-row.json'), JSON.stringify(mobileRow) + '\n');
  passed('diag mobile composer row: ' + JSON.stringify(mobileRow));
  if (!mobileRow) throw new Error('no composer actions row at 390px');
  if (mobileRow.overflowX > 1) {
    throw new Error('the composer row overflows at 390px: ' + JSON.stringify(mobileRow));
  }
  // Without a thread picker there are four controls and they must share ONE line:
  // a wrapped label is the failure the screenshot showed.
  if (!mobileRow.hasPicker) {
    const tops = mobileRow.kids.map((k) => k.top);
    if (Math.max(...tops) - Math.min(...tops) > 8) {
      throw new Error('composer controls are not on one line at 390px: '
        + JSON.stringify(mobileRow.kids));
    }
    const tall = mobileRow.kids.filter((k) => k.h > 60);
    if (tall.length) {
      throw new Error('a composer control wrapped to two lines at 390px: ' + JSON.stringify(tall));
    }
    // And the send key belongs at the RIGHT edge. Measured right after the first
    // version of this rule: all four controls sat at 44px intervals ending at x=238
    // in a 302px row, because the spacer column collapsed and grid packed them left.
    // The eye reads that as "the send button is in the middle", which it was.
    const rowBox = await page.evaluate(() => {
      const r = document.querySelector('.composer-actions').getBoundingClientRect();
      return { left: Math.round(r.left), right: Math.round(r.right) };
    });
    const send = mobileRow.kids.find((k) => k.label.startsWith('icon-button primary'));
    if (!send) throw new Error('no send key in the composer row: ' + JSON.stringify(mobileRow.kids));
    if (rowBox.right - send.right > 12) {
      throw new Error('the send key is not at the row\'s right edge at 390px: '
        + JSON.stringify({ rowBox, send }));
    }
  }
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
  // The canvas must SURVIVE the focus toggle. The presence scene is hidden with
  // v-show, so the renderer is paused and resumed, not destroyed and rebuilt --
  // a rebuild re-fetches the 429 kB moc + 1.17 MB texture and recompiles shaders.
  await page.evaluate(() => { document.querySelector('.avatar-stage canvas').dataset.identity = 'kept'; });
  await page.getByRole('button', { name: '专心聊天', exact: true }).click();
  await page.getByRole('button', { name: '显示陪伴场景', exact: true }).click();
  await page.locator('.avatar-stage[data-ready="true"]').waitFor({ timeout: 60000 });
  assert.equal(await page.locator('.avatar-stage canvas').getAttribute('data-identity'), 'kept', 'the Live2D canvas must survive the focus toggle');
  await page.screenshot({ path: path.join(artifacts, 'live2d-compatibility.png') });
  passed('existing Live2D renderer pauses and resumes behind themed decorations without a rebuild');

  // E8 lip-sync & speaking lifecycle (design: lip-sync-speaking-lifecycle-
  // 20261010). The speak module is importable from the dev server, so drive
  // it directly: a real sine-wave PCM segment through appendUtterance (real
  // AudioContext + AnalyserNode in the page), then the lifecycle assertions.
  // Pixel-level mouth assertions are deliberately absent (GPU variance; the
  // old ui e2e fossil lesson) — the observable contract is the module's own
  // speaking state and the envelope math.
  const lip = await page.evaluate(async () => {
    const m = await import('/src/audio/speak.ts');
    // Envelope sanity: silence stays closed, a loud sine opens, decay closes.
    const silent = new Uint8Array(256).fill(128);
    const loud = new Uint8Array(256);
    for (let i = 0; i < loud.length; i++) loud[i] = 128 + Math.round(Math.sin(i / 3) * 100);
    let level = 0;
    for (let i = 0; i < 8; i++) level = m.computeLipLevel(loud, level);
    const opened = level;
    for (let i = 0; i < 40; i++) level = m.computeLipLevel(silent, level);
    return {
      silence: m.computeLipLevel(silent, 0),
      opened,
      decayed: level,
      speakingBefore: m.isSpeaking(),
    };
  });
  assert.ok(lip.silence === 0, `silence must be closed, got ${lip.silence}`);
  assert.ok(lip.opened > 0.4, `a loud sine must open the mouth, got ${lip.opened}`);
  assert.ok(lip.decayed < 0.01, `sustained silence must close it, got ${lip.decayed}`);
  assert.equal(lip.speakingBefore, false, 'nothing has played: not speaking');
  passed('lip envelope math: silence closed, sine opens, decay closes');

  // Lifecycle with real audio: one short sine segment, real playback. The
  // headless browser allows AudioContext here (no user-gesture policy in
  // this context), so speaking must rise and fall with the queue.
  const spoke = await page.evaluate(async () => {
    const m = await import('/src/audio/speak.ts');
    // 0.4 s of 440 Hz at 24 kHz, 16-bit mono, base64.
    const samples = Math.floor(0.4 * 24000);
    const pcm = new Uint8Array(samples * 2);
    const view = new DataView(pcm.buffer);
    for (let i = 0; i < samples; i++) {
      view.setInt16(i * 2, Math.round(Math.sin((i / 24000) * 2 * Math.PI * 440) * 12000), true);
    }
    let binary = '';
    for (let i = 0; i < pcm.length; i++) binary += String.fromCharCode(pcm[i]);
    const states = [];
    const stop = m.onSpeakingChange((s) => states.push(s));
    const started = m.appendUtterance(btoa(binary), 24000);
    // Give playback a moment to start before asserting the rise. 150 ms used
    // to be plenty for a 400 ms segment; on a loaded machine the audio thread
    // can take longer, and a fixed sleep here is a flaky assertion wearing a
    // constant's clothes. Poll for the rise, with the same deadline the drain
    // below already uses.
    const riseDeadline = Date.now() + 5000;
    while (!m.isSpeaking() && Date.now() < riseDeadline) {
      await new Promise((r) => setTimeout(r, 25));
    }
    const during = m.isSpeaking();
    // appendUtterance resolves when play() begins, not when playback ends;
    // wait for the actual fall (segment is 0.4 s).
    const deadline = Date.now() + 5000;
    while (m.isSpeaking() && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 100));
    }
    const after = m.isSpeaking();
    stop();
    return { during, after, states };
  });
  assert.equal(spoke.during, true, 'a playing segment means speaking');
  assert.equal(spoke.after, false, 'queue drained means not speaking');
  assert.ok(spoke.states.includes(true), `rise event missing: ${JSON.stringify(spoke.states)}`);
  assert.ok(spoke.states.includes(false), `fall event missing: ${JSON.stringify(spoke.states)}`);
  passed('speaking lifecycle: rises with playback, falls when the queue drains');

  // E8 merge rule pin (weak, text-level): the renderer must merge the
  // semantic lip level with the playback level via max, so neither source
  // can silence the other. A pixel-level assertion needs the real model and
  // is GPU-unstable (the ui e2e fossil lesson), so the served source is
  // pinned instead — see design [S2].4 for why this weaker gate was chosen.
  const mergePins = await page.evaluate(async () => {
    const [cubismSrc, stubSrc] = await Promise.all([
      fetch('/src/avatar/cubismRenderer.ts').then((r) => r.text()),
      fetch('/src/avatar/stubRenderer.ts').then((r) => r.text()),
    ]);
    return { cubismSrc, stubSrc };
  });
  assert.ok(mergePins.cubismSrc.includes('Math.max(semanticActive, this.lip)'),
    'cubism update() must keep the max merge of semantic and playback lip');
  assert.ok(mergePins.stubSrc.includes('Math.max(this.lipLevel, semantic)'),
    'stub draw() must keep the max merge of playback and semantic lip');
  passed('lip merge rule pinned: playback and semantic levels combine with max');


  // P-325: her mood reaches her face. Core and the shell both had this rule
  // (P-317 derives `emotion` from `mood`; P-324 makes `faceShape` the one answer),
  // and both were only unit-tested -- nothing ever checked that a real mood change
  // got as far as the avatar. The affect detector is rule-based
  // (cognition/emotion.py `_POS`), so short turns containing 「开心」 move
  // `mood.valence` without any Provider.
  //
  // `data-emotion` reports what the renderer is TOLD, not the canvas: a pixel
  // assertion needs the real Live2D model and is GPU-unstable, which is why the
  // lip checks above pin served source instead of frames.
  const stageEmotion = () => page.locator(".avatar-stage").getAttribute("data-emotion");
  assert.equal(await stageEmotion(), "neutral", "a fresh mood must not invent a face");
  // valence is an EMA (alpha = 0.25) and the smile band starts at 0.35, so one
  // turn is not enough: 0.175 -> 0.306 -> 0.405. Three is the measurement, not a
  // round number.
  for (let turn = 1; turn <= 3; turn += 1) {
    const before = await page.locator(".chat-row.assistant").count();
    await input.fill(`今天特别开心，第 ${turn} 次说`);
    await page.locator("button.send-button").click();
    const reply = page.locator(".chat-row.assistant").nth(before);
    await reply.waitFor({ timeout: 30000 });
    await reply.locator(".chat-st").waitFor({ state: "detached", timeout: 30000 });
  }
  await page.waitForFunction(
    () => document.querySelector('.avatar-stage')?.getAttribute("data-emotion") === "smile",
    undefined,
    { timeout: 20000 },
  );
  passed("her mood reaches her face: three fond turns turn it into a smile");
  // P-326: the other direction. Mood is one number, so a smile must be able to
  // become a frown -- otherwise the rule could be "only positive news moves her
  // face" and every assertion above would still pass.
  //
  // The arithmetic is the measurement: from 0.405, each bad turn drives valence
  // toward -0.7 with the same EMA (v -> 0.75v - 0.175), and the frown band starts
  // at -0.35:
  //   0.129, -0.078, -0.234, -0.350 (on the boundary), -0.4375
  // Four lands exactly ON -0.35, which is not reliably inside the band, so the
  // assertion uses five.
  for (let turn = 1; turn <= 5; turn += 1) {
    const before = await page.locator(".chat-row.assistant").count();
    await input.fill(`今天有点难过，第 ${turn} 次说`);
    await page.locator("button.send-button").click();
    const reply = page.locator(".chat-row.assistant").nth(before);
    await reply.waitFor({ timeout: 30000 });
    await reply.locator(".chat-st").waitFor({ state: "detached", timeout: 30000 });
  }
  await page.waitForFunction(
    () => document.querySelector('.avatar-stage')?.getAttribute("data-emotion") === "frown",
    undefined,
    { timeout: 20000 },
  );
  passed("and the same rule runs the other way: a smile becomes a frown");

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
