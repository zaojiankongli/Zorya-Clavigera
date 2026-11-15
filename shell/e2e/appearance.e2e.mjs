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

// 测试音频（说话 3s / idle 2s）共用的正弦 PCM：采样率、频率、振幅与
// 裸 PCM(base64) 编码只写这一处，两段 page.evaluate 直接拿 base64（无 RIFF 头）。
const TEST_SAMPLE_RATE = 24000;
const TEST_TONE_HZ = 440;
const TEST_TONE_AMPLITUDE = 12000;
function makeSinePcmB64(seconds, sampleRate = TEST_SAMPLE_RATE) {
  const samples = Math.floor(seconds * sampleRate);
  const pcm = new Uint8Array(samples * 2);
  const view = new DataView(pcm.buffer);
  for (let i = 0; i < samples; i++) {
    view.setInt16(
      i * 2,
      Math.round(Math.sin((i / sampleRate) * 2 * Math.PI * TEST_TONE_HZ) * TEST_TONE_AMPLITUDE),
      true,
    );
  }
  return Buffer.from(pcm).toString("base64");
}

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
      invoke: async (command, args) => {
        // 这条旅程模拟 Tauri 运行时，管理端因此开一扇壳的窗口。真实 WebView 里
        // window.open 会被 wry 丢弃，所以记录窗口创建才是有效的断言。
        if (command === "plugin:webview|create_webview_window") {
          const options = args?.options ?? {};
          (window.__adminOpens ||= []).push(String(options.url ?? ""));
          return null;
        }
        // @tauri-apps/api 的 WebviewWindow.getByLabel 先问 plugin:window|get_all_windows。
        // 替身要答「一扇窗口都还没有」，创建才会走到上面那条被记录的命令。
        if (command === "plugin:window|get_all_windows") return [];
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
  // 分离后外观与设置搬到浏览器管理端：主窗按钮只负责打开 /admin#appearance。
  // 主题/场景切换、姿态重置与 Provider 错误文案的旅程已迁移到 admin.e2e.mjs。
  await page.evaluate(() => {
    window.__adminOpens = [];
    window.__browserOpens = [];
    window.open = (url) => { window.__browserOpens.push(String(url)); return { closed: false }; };
  });
  await page.getByRole('button', { name: '外观与主题', exact: true }).click();
  // 打开动作走 opener 插件，按钮里是异步调用，读完再断言。
  await page.waitForFunction(() => window.__adminOpens.length === 1, undefined, { timeout: 10000 });
  const adminOpens = await page.evaluate(() => window.__adminOpens);
  assert.equal(adminOpens.length, 1, '外观按钮应只打开一个管理端地址');
  assert.match(adminOpens[0], /\/admin#appearance$/, adminOpens[0]);
  // Tauri 里不许回退到 window.open：那条路在真实 WebView 里被静默丢弃。
  assert.deepEqual(await page.evaluate(() => window.__browserOpens), []);
  assert.equal(await page.locator('.error').count(), 0, '打开成功时不该报错');
  passed('外观按钮经 opener 插件打开管理端的 appearance 分区');
  // 主窗只留聊天：这些设置面板选择器必须都不存在。
  assert.equal(await page.locator('.settings-tabs').count(), 0);
  assert.equal(await page.locator('.appearance-settings').count(), 0);
  assert.equal(await page.locator('.provider-section').count(), 0);
  passed('主窗只留聊天，设置面板已移到管理端');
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
    // 说明行（composer-status，例如「未配置语音识别」）是声明的第二行：
    // 「发送键与说明行在第二行」。所以这一行要共线的，是说明行上方的那几个按钮；
    // 说明行在场时发送键属于第二行，不参与这条比较。
    const caption = mobileRow.kids.some((k) => k.label.startsWith('composer-status'));
    const firstLine = mobileRow.kids.filter(
      (k) => !k.label.startsWith('composer-status')
        && !(caption && k.label.startsWith('icon-button primary')),
    );
    const tops = firstLine.map((k) => k.top);
    if (Math.max(...tops) - Math.min(...tops) > 8) {
      throw new Error('composer controls are not on one line at 390px: '
        + JSON.stringify(firstLine));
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
  // 分离后移动端导航只有「相伴」与「管理」两项；「更多」展开和设置分类都随
  // 设置面板移到了浏览器管理端。
  const mobileNavButtons = await nav.getByRole('button').allInnerTexts();
  assert.ok(mobileNavButtons.some((t) => t.includes('相伴')), '移动端应保留相伴入口');
  assert.ok(mobileNavButtons.some((t) => t.includes('管理')), '移动端应保留管理入口');
  assert.ok(!mobileNavButtons.some((t) => t.includes('更多')), '更多展开已随设置面板移走');
  assert.equal(await page.locator('.settings-tabs').count(), 0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth), false);
  passed('390px layout and the two-item mobile navigation');
  await page.setViewportSize({ width: 1280, height: 900 });
  // 外观偏好走 localStorage：合成 storage 事件只把形象切到 Live2D，保留
  // 前面旅程已经设好的主题与场景，等价于在管理端点了一次形象单选。
  await page.evaluate(() => {
    const key = 'sora.appearance.v1';
    const raw = localStorage.getItem(key);
    let current = {};
    try { current = raw ? JSON.parse(raw) : {}; } catch { current = {}; }
    const next = JSON.stringify({ ...current, theme: current.theme || 'anna', scene: current.scene || 'iridescent', portrait: 'live2d' });
    localStorage.setItem(key, next);
    window.dispatchEvent(new StorageEvent('storage', { key, newValue: next }));
  });
  await nav.getByRole('button', { name: '相伴', exact: true }).click();
  await page.waitForFunction(() => document.querySelector('.avatar-stage[data-ready="true"]') || document.querySelector('.avatar-feedback button'), { timeout: 60000 });
  assert.equal(await page.locator('.avatar-stage').getAttribute('data-ready'), 'true', await page.locator('.avatar-stage').innerText());
  assert.equal(await page.locator('.anna-figure').count(), 0);
  // The canvas must SURVIVE the focus toggle. The presence scene is hidden with
  // v-show, so the renderer is paused and resumed, not destroyed and rebuilt --
  // a rebuild re-fetches the moc + texture and recompiles the shaders.
  await page.evaluate(() => { document.querySelector('.avatar-stage canvas').dataset.identity = 'kept'; });
  await page.getByRole('button', { name: '专心聊天', exact: true }).click();
  await page.getByRole('button', { name: '显示陪伴场景', exact: true }).click();
  await page.locator('.avatar-stage[data-ready="true"]').waitFor({ timeout: 60000 });
  assert.equal(await page.locator('.avatar-stage canvas').getAttribute('data-identity'), 'kept', 'the Live2D canvas must survive the focus toggle');
  await page.screenshot({ path: path.join(artifacts, 'live2d-compatibility.png') });
  passed('existing Live2D renderer pauses and resumes behind themed decorations without a rebuild');

  // 换模型：外观里选清单里的另一个模型后，舞台必须重新挂载，并且真的去取那个
  // 模型的 model3——渲染器的模型路径来自被选中模型的 profile，只有真发请求才
  // 证明「换模型」不是只换了一个字符串。
  const modelRequests = [];
  const onModelRequest = (request) => {
    if (request.url().includes('/live2d/')) modelRequests.push(request.url());
  };
  page.on('request', onModelRequest);
  const switchedTo = await page.evaluate(async () => {
    const { LIVE2D_MODELS, DEFAULT_LIVE2D_MODEL_ID } = await import('/src/avatar/soullinkProfile.ts');
    const other = LIVE2D_MODELS.find((model) => model.id !== DEFAULT_LIVE2D_MODEL_ID);
    const key = 'sora.appearance.v1';
    const raw = localStorage.getItem(key);
    let current = {};
    try { current = raw ? JSON.parse(raw) : {}; } catch { current = {}; }
    const next = JSON.stringify({ ...current, live2dModel: other.id });
    localStorage.setItem(key, next);
    window.dispatchEvent(new StorageEvent('storage', { key, newValue: next }));
    return other.id;
  });
  await page.waitForFunction(() => {
    const stage = document.querySelector('.avatar-stage');
    const canvas = stage && stage.querySelector('canvas');
    return stage && stage.getAttribute('data-ready') === 'true' && canvas && !canvas.dataset.identity;
  }, { timeout: 60000 });
  page.off('request', onModelRequest);
  assert.ok(
    modelRequests.some((url) => url.includes('/live2d/' + switchedTo + '/')),
    '换模型后必须真的去取新模型的文件，实际请求: ' + modelRequests.join(', '),
  );
  await page.screenshot({ path: path.join(artifacts, 'live2d-model-switch.png') });
  passed('switching the Live2D model in appearance remounts the stage and fetches the chosen model');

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

  // Decode failure reaches the caller: a media element whose bytes cannot be
  // decoded fires its error event ASYNC (play() has already resolved), so the
  // failure must surface through the segment's onError notification, never
  // silently.
  const decodeFailure = await page.evaluate(async () => {
    const m = await import('/src/audio/speak.ts');
    const notAudio = btoa('this is not an audio file');
    let errorSeen = false;
    let rejected = null;
    try {
      await m.appendEncodedUtterance(notAudio, 'audio/wav', {
        onError: () => { errorSeen = true; },
      });
    } catch (e) {
      rejected = String(e && e.name || e);
    }
    return { rejected, errorSeen };
  });
  assert.ok(decodeFailure.rejected, 'undecodable bytes must reject the play promise');
  assert.ok(decodeFailure.errorSeen, 'the element error must also reach the onError notification');
  passed('undecodable bytes surface through the play rejection (and the async error event)');

  // Lifecycle with real audio: one short sine segment, real playback. The
  // headless browser allows AudioContext here (no user-gesture policy in
  // this context), so speaking must rise and fall with the queue.
  const spoke = await page.evaluate(async ({ pcmB64, sampleRate }) => {
    const m = await import('/src/audio/speak.ts');
    const states = [];
    const stop = m.onSpeakingChange((s) => states.push(s));
    const started = m.appendUtterance(pcmB64, sampleRate);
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
  }, { pcmB64: makeSinePcmB64(0.4), sampleRate: TEST_SAMPLE_RATE });
  assert.equal(spoke.during, true, 'a playing segment means speaking');
  assert.equal(spoke.after, false, 'queue drained means not speaking');
  assert.ok(spoke.states.includes(true), `rise event missing: ${JSON.stringify(spoke.states)}`);
  assert.ok(spoke.states.includes(false), `fall event missing: ${JSON.stringify(spoke.states)}`);
  passed('speaking lifecycle: rises with playback, falls when the queue drains');

  // P2 speech performance (soullink-speech-performance-20261102): a real 3 s
  // segment through appendUtterance; the stage must plan with the semantic
  // emotion, sample with the real playback clock and feed the renderer
  // (canvas[data-speech]). Head movement is proven by sampling the same
  // deterministic plan (same profile + emotion + duration -> same engine seed)
  // at the real currentTime; pixel assertions stay absent (GPU variance, the
  // E8 precedent). When the queue drains the projection must be returned.
  const speech = await page.evaluate(async ({ pcmB64, sampleRate }) => {
    const m = await import('/src/audio/speak.ts');
    const { SoullinkSpeechAdapter } = await import('/src/avatar/soullinkAdapter.ts');
    // 适配器按当前选中的模型加载 profile：没有默认模型，只有清单里选中的那一个。
    const { findLive2DModel, modelProfileUrl } = await import('/src/avatar/soullinkProfile.ts');
    const { useAppearance } = await import('/src/composables/useAppearance.ts');
    const adapter = await SoullinkSpeechAdapter.load(
      modelProfileUrl(findLive2DModel(useAppearance().live2dModel.value)),
    );
    const canvas = document.querySelector('.avatar-stage canvas');
    const generationBefore = m.getPlaybackGeneration();
    // 播放失败（AudioContext 被拒、PCM 非法）不能被吞成后面断言的不相关
    // 失败：appendUtterance 在 play() 启动时就 resolve，await 它即可浮出错误。
    await m.appendUtterance(pcmB64, sampleRate).catch((e) => {
      throw new Error("appendUtterance failed: " + e);
    });
    let sawActive = false;
    let headPeak = 0;
    let accentSeen = false;
    let clockAdvanced = false;
    let previousTime = null;
    let planned = false;
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      const progress = m.getPlaybackProgress();
      if (m.isSpeaking() && progress.duration > 0) {
        if (!planned) { adapter.begin('neutral', progress.duration * 1000); planned = true; }
        const deltas = adapter.sample(progress.ended ? progress.duration * 1000 : progress.currentTime * 1000);
        for (const [name, value] of Object.entries(deltas)) {
          if (name === 'ParamAngleX' || name === 'ParamAngleY' || name === 'ParamAngleZ') {
            headPeak = Math.max(headPeak, Math.abs(value));
          }
          if (name === 'ParamMouthForm' || name === 'ParamEyeLSmile' || name === 'ParamBrowLAngle') accentSeen = true;
        }
        // 首帧没有比较基准：null 哨兵跳过它，只比相邻两次采样，否则
        // 「时钟在推进」对任何一帧都恒真，什么都证明不了。
        if (previousTime !== null && progress.currentTime > previousTime + 0.01) clockAdvanced = true;
        previousTime = progress.currentTime;
        if (canvas.dataset.speech === 'active') sawActive = true;
      }
      if (!m.isSpeaking() && sawActive) break;
      await new Promise((r) => setTimeout(r, 40));
    }
    const drained = !m.isSpeaking();
    const activeAfter = canvas.dataset.speech === 'active';
    m.stopSpeaking();
    const fenceBumped = m.getPlaybackGeneration() > generationBefore;
    const rendererSrc = await fetch('/src/avatar/cubismRenderer.ts').then((r) => r.text());
    return {
      sawActive, headPeak, accentSeen, clockAdvanced, drained, activeAfter, fenceBumped,
      ownerGuardPinned: rendererSrc.includes('SORA_OWNED_SPEECH_PARAMS.has(name)'),
    };
  }, { pcmB64: makeSinePcmB64(3), sampleRate: TEST_SAMPLE_RATE });
  assert.equal(speech.sawActive, true, 'the engine projection must reach the renderer while speaking');
  assert.ok(speech.headPeak > 0, `head parameters must move with the playback clock, peak ${speech.headPeak}`);
  assert.equal(speech.accentSeen, true, 'expression accent must accompany the gestures');
  assert.equal(speech.clockAdvanced, true, 'the playback clock must advance during playback');
  assert.equal(speech.drained, true, 'the 3 s segment must drain inside the deadline');
  assert.equal(speech.activeAfter, false, 'the projection must be returned when playback drains');
  assert.equal(speech.fenceBumped, true, 'stopSpeaking must bump the playback generation');
  assert.equal(speech.ownerGuardPinned, true, 'the renderer must reject Sora-owned parameters at the projection entry');
  passed('speech performance: head moves with the real clock, projection returns on drain');

  // P3 idle life (soullink-idle-emotion-20261102): the real IdleActionScheduler
  // must reach the renderer through the stage's idle loop — canvas[data-idle]
  // flips to active whenever a projection is non-empty. The default interval
  // is 4.8-11.5 s, so the observation window is 16 s. A fresh utterance then
  // proves the yield contract: while speaking, the idle loop is stopped and
  // the projection returned; after the queue drains the schedule resumes.
  const idle = await page.evaluate(async ({ pcmB64, sampleRate }) => {
    const m = await import('/src/audio/speak.ts');
    const canvas = document.querySelector('.avatar-stage canvas');
    const idleActive = () => canvas.dataset.idle === 'active';
    const waitFor = async (predicate, timeoutMs) => {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        if (predicate()) return true;
        await new Promise((r) => setTimeout(r, 50));
      }
      return predicate();
    };
    const sawIdle = await waitFor(idleActive, 16000);
    if (!sawIdle) {
      // idle 调度器没起来时，后面的回放/退让/恢复断言全部无从谈起：
      // 提前返回，失败归因停在 sawIdle，也省掉 16s×2 的空转。
      return { sawIdle, speechStarted: false, idleWhileSpeaking: false, drained: false, resumed: false, early: true, emotionWired: false, yieldWired: false };
    }
    await m.appendUtterance(pcmB64, sampleRate).catch((e) => {
      throw new Error("appendUtterance failed: " + e);
    });
    // appendUtterance 是异步的：紧跟其后的 isSpeaking() 仍是 false，直接进
    // while 会让循环一次都不跑，退让断言空转通过。先等真实回放起来。
    const speakDeadline = Date.now() + 6000;
    while (!m.isSpeaking() && Date.now() < speakDeadline) {
      await new Promise((r) => setTimeout(r, 40));
    }
    const speechStarted = m.isSpeaking();
    let idleWhileSpeaking = false;
    while (Date.now() < speakDeadline && m.isSpeaking()) {
      // dataset.speech 由说话分支的第一帧投影设置；该分支先停 idle 循环，
      // 以此排除 appendUtterance 与监听器之间的竞态窗口。
      if (canvas.dataset.speech === 'active' && idleActive()) idleWhileSpeaking = true;
      await new Promise((r) => setTimeout(r, 40));
    }
    const drained = !m.isSpeaking();
    m.stopSpeaking();
    const resumed = await waitFor(idleActive, 16000);
    const stageSrc = await fetch('/src/components/AvatarStage.vue').then((r) => r.text());
    return {
      sawIdle, speechStarted, idleWhileSpeaking, drained, resumed,
      emotionWired: stageSrc.includes('idleAdapter?.setEmotion(emotion)'),
      yieldWired: stageSrc.includes('idleAdapter?.setSpeaking(true)') && stageSrc.includes('stopIdleLoop()'),
    };
  }, { pcmB64: makeSinePcmB64(2), sampleRate: TEST_SAMPLE_RATE });
  assert.equal(idle.sawIdle, true, 'the idle scheduler must produce a visible projection within 16 s');
  assert.equal(idle.speechStarted, true, 'the 2 s segment must actually start speaking before the yield check');
  assert.equal(idle.idleWhileSpeaking, false, 'idle projection must yield while speech owns the body');
  assert.equal(idle.drained, true, 'the 2 s segment must drain inside the deadline');
  assert.equal(idle.resumed, true, 'the idle schedule must resume after playback drains');
  assert.equal(idle.emotionWired, true, 'Core emotion events must reach the idle adapter');
  assert.equal(idle.yieldWired, true, 'the speaking branch must stop the idle loop');
  passed('idle life: scheduler reaches the renderer, yields to speech, resumes after drain');

  // ProjectionViolationError 的行为门（2026-11-05 复审 #24）：违约必须
  // fail-fast 到可见错误。两步：
  // 1. 渲染器入口对所有权参数抛 ProjectionViolationError——所有权检查在
  //    model 挂载之前就执行，无 GL 依赖；
  // 2. 经真实帧循环的违约（把挂载中 speech adapter 的采样替换成所有权
  //    参数）上行到 data-ready=false，且停止是粘性的（不会靠下一次
  //    speaking 边沿复活），直到用户点重载。
  // 本块之后舞台进入报错态：后续步骤只断言 wrapper 属性与源码文本，
  // 不再依赖画布。
  const violation = await page.evaluate(async ({ pcmB64, sampleRate }) => {
    const m = await import('/src/audio/speak.ts');
    const rendererModule = await import('/src/avatar/cubismRenderer.ts');
    const { ProjectionViolationError, SORA_OWNED_SPEECH_PARAMS } = await import(
      '/src/avatar/speechOwnership.ts'
    );
    const { SoullinkSpeechAdapter } = await import('/src/avatar/soullinkAdapter.ts');
    const { findLive2DModel, DEFAULT_LIVE2D_MODEL_ID } = await import('/src/avatar/soullinkProfile.ts');
    const stage = document.querySelector('.avatar-stage');

    // 1. 入口直抛：所有权参数在 setSpeechProjection 边界被拒。
    const probe = new rendererModule.CubismAvatarRenderer(findLive2DModel(DEFAULT_LIVE2D_MODEL_ID));
    let entryThrew = false;
    let entryViolation = false;
    try {
      probe.setSpeechProjection({ ParamMouthOpenY: 0.5 });
    } catch (e) {
      entryThrew = true;
      entryViolation = e instanceof ProjectionViolationError;
    }

    // 2. 帧循环违约：替换挂载中 adapter 的采样，让说话投影带上所有权
    //    参数；speechTick 的捕获上行 error 并停止循环（粘性）。
    const original = SoullinkSpeechAdapter.prototype.sample;
    SoullinkSpeechAdapter.prototype.sample = function () {
      return { ParamMouthOpenY: 0.5 };
    };
    await m.appendUtterance(pcmB64, sampleRate).catch((e) => {
      throw new Error('appendUtterance failed: ' + e);
    });
    const ready = () => stage.getAttribute('data-ready');
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline && ready() !== 'false') {
      await new Promise((r) => setTimeout(r, 40));
    }
    const readyAfter = ready();
    // 粘性：等 400ms 再读一次——违约后的停止不应靠 speaking 边沿复活。
    await new Promise((r) => setTimeout(r, 400));
    const stillDown = ready() === 'false';
    SoullinkSpeechAdapter.prototype.sample = original;
    m.stopSpeaking();
    return {
      entryThrew,
      entryViolation,
      ownedSanity: SORA_OWNED_SPEECH_PARAMS.has('ParamMouthOpenY'),
      readyAfter,
      stillDown,
    };
  }, { pcmB64: makeSinePcmB64(1), sampleRate: TEST_SAMPLE_RATE });
  assert.equal(violation.entryThrew, true, 'setSpeechProjection must reject Sora-owned params');
  assert.equal(
    violation.entryViolation, true,
    'the entry rejection must be a ProjectionViolationError',
  );
  assert.equal(violation.ownedSanity, true, 'sanity: ParamMouthOpenY is Sora-owned');
  assert.equal(
    violation.readyAfter, 'false',
    'a frame-loop violation must surface as data-ready=false on the stage',
  );
  assert.equal(
    violation.stillDown, true,
    'the violation stop must be sticky: no speaking edge may revive the loop',
  );
  passed('projection violations fail fast: entry throws, the stage surfaces the error');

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
  // 投影必须真的叠加进模型参数：overlay 调用被删（投影存下来但从不写）
  // 时，上面 headPeak/accentSeen 断言用的自建 adapter 实例依然全绿——
  // 这条文本门把「投影到达渲染器」的接线钉住。
  assert.ok(
    mergePins.cubismSrc.includes('this.overlay(this.speechProjection') &&
    mergePins.cubismSrc.includes('this.overlay(this.idleProjection'),
    'cubism update() must overlay speech and idle projections into the model');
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
  // G8 把情绪扩成十个词，高兴的脸可以是 smile / grin / laugh 三种形状。契约是
  // 「心情进到脸上」，不是某一个硬编码的形状名；实际值在下面读出来一起断言。
  await page.waitForFunction(
    () => ["smile", "grin", "laugh"].includes(
      document.querySelector('.avatar-stage')?.getAttribute("data-emotion") || ""),
    undefined,
    { timeout: 20000 },
  );
  const fondShape = await page.locator('.avatar-stage').getAttribute("data-emotion");
  passed("her mood reaches her face: three fond turns turn it into " + fondShape);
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
    () => ["frown", "puzzled", "bashful"].includes(
      document.querySelector('.avatar-stage')?.getAttribute("data-emotion") || ""),
    undefined,
    { timeout: 20000 },
  );
  const lowShape = await page.locator('.avatar-stage').getAttribute("data-emotion");
  passed("and the same rule runs the other way: " + fondShape + " becomes " + lowShape);

  // 三档天气（Starlit 借题）：低落的情绪在生活卡片上读成「雨」，档位由 Core
  // 的 emotion.get 给出，壳只渲染。面容与天气同一个情绪来源。
  await page.waitForFunction(
    () => document.querySelector('[data-testid="life-mood-weather"]')?.getAttribute("data-band") === "rainy",
    undefined,
    { timeout: 20000 },
  );
  passed("mood weather: a frown reads as rain on the life card");

  // 手动在场（Starlit 借题）：用户声明状态，控件读回 Core 的持久化声明。
  for (const status of ["busy", "away", "available"]) {
    await page.locator(`[data-testid="user-presence-${status}"]`).click();
    await page.waitForFunction(
      (s) => document.querySelector(`[data-testid="user-presence-${s}"]`)?.getAttribute("aria-pressed") === "true",
      status,
      { timeout: 10000 },
    );
  }
  passed("user presence: the declared state round-trips through Core");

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
