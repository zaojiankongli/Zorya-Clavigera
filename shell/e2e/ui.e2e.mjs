// UI E2E: real browser + real core + mocked Tauri bridge.
// Verifies the actual shell UI journey: onboarding wizard -> chat -> settings
// (diag / backup / lineage / memory). Screenshots land in dist/ui-e2e/.
//
// Usage: node e2e/ui.e2e.mjs
// Requires: core/.venv (python), pnpm dev (vite :1420), playwright chromium.
import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { rmSync, mkdirSync, writeFileSync, appendFileSync } from "node:fs";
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

async function pickFreePort() {
  // The other browser journeys probe a free port; this one hardcoded :1420, so any
  // other vite (a developer's `pnpm dev`, or a leftover from an earlier run) made the
  // gate fail with strictPort for reasons unrelated to the shell.
  const probe = createServer();
  probe.listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise((resolve) => probe.close(resolve));
  return port;
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitUntil(fn, timeoutMs, label) {
  const t0 = Date.now();
  let lastErr = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) {
      lastErr = e;
    }
    await sleep(400);
  }
  throw new Error(`timeout waiting for ${label}${lastErr ? `: ${lastErr}` : ""}`);
}

async function spawnCore(dataDir) {
    const proc = spawn(coreExe(REPO), coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]), {
    cwd: path.join(REPO, "core"),
    // SORA_PACING=off: no reply holds, no pacing coin -- a night run behaves
    // like a day run (see presence/reply_pacing.py).
    //
    // A gateway that is ENABLED but misconfigured, so step 9 renders a REAL error
    // instead of a stubbed one: `gateway.status.error` is then the code
    // "invalid_token". Core boots fine in this state -- a misconfigured gateway
    // starts no listener and refuses nothing at startup (gateway/service.py:132-143).
    env: {
      ...process.env,
      SORA_PACING: "off",
      SORA_GATEWAY_ENABLED: "1",
      SORA_GATEWAY_TOKEN: "short",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  proc.stdout.setEncoding("utf8");
  // one persistent listener accumulating into a buffer: attaching/detaching
  // per poll loses chunks in flowing mode (READY was missed intermittently)
  let buf = "";
  const ondata = (d) => {
    buf += d;
  };
  proc.stdout.on("data", ondata);
  try {
    await waitUntil(() => (buf.includes("SORA_CORE_READY") ? buf : null), 60000, "core READY");
  } finally {
    proc.stdout.off("data", ondata);
  }
  const port = Number(buf.match(/port=(\d+)/)[1]);
  const token = buf.match(/token=(\S+)/)[1];
  return { proc, port, token };
}

// One call over a SECOND WebSocket: the private space is Core's, and the
// journey speaks the protocol directly rather than through the shell's own
// connection (the same shape goal.e2e.mjs uses).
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

async function waitForHttp(url, timeoutMs) {
  return waitUntil(async () => {
    const r = await fetch(url);
    return r.ok ? true : false;
  }, timeoutMs, url);
}

async function main() {
  const artifacts = path.join(REPO, "dist", "ui-e2e");
  mkdirSync(artifacts, { recursive: true });
  // Reserved but NOT created: Core bootstraps its own data root (a node-pre-
  // created directory denies file creation to the Core process on this
  // machine, see life-project.e2e.mjs).
  //
  // Under the repository, not %TEMP%: the Core child inherits this path and
  // this machine's %TEMP% is not writable for it. `output/` is gitignored.
  const scratch = path.join(REPO, "output", "e2e-scratch");
  const dataDir = path.join(scratch, `ui-${randomUUID().slice(0, 8)}`);
  process.env.TEMP = scratch;
  process.env.TMP = scratch;
  process.env.TMPDIR = scratch;

  console.log("spawning core...");
  const core = await spawnCore(dataDir);
  console.log(`core ready on :${core.port}`);
  const report = { steps: [] };
  const step = (name, ok, detail = "") => {
    report.steps.push({ name, ok, detail });
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
    if (!ok) throw new Error(`E2E step failed: ${name} ${detail}`);
  };

  const vitePort = await pickFreePort();
  console.log(`starting vite dev on :${vitePort}...`);
  const vite = spawn("pnpm", ["dev", "--port", String(vitePort), "--strictPort"], {
    cwd: SHELL,
    shell: true,
    stdio: "pipe",
  });
  vite.stderr.setEncoding("utf8");
  let browser = null;
  try {
    await waitForHttp(`http://localhost:${vitePort}/`, 60000);

    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(String(e)));
    page.on("console", (m) => {
      if (m.type() === "error" || m.type() === "warning") pageErrors.push(`console.${m.type()}: ${m.text()}`);
    });
    page.on("requestfailed", (r) => pageErrors.push(`requestfailed: ${r.url()} ${r.failure()?.errorText}`));
    // Health goes through an exposed function, not a page fetch: the page's origin is
    // the vite dev server, so a direct fetch to Core's port is a cross-origin call.
    await page.exposeFunction("soraTestHealth", async () => {
      const response = await fetch(`http://127.0.0.1:${core.port}/health`);
      return await response.json();
    });
    await page.addInitScript(
      ({ port, token, dataDir }) => {
        const status = {
          phase: "ready",
          ready: {
            version: "e2e",
            protocol_v: 1,
            token,
            host: "127.0.0.1",
            port,
            data_dir: dataDir,
          },
          error: null,
          restarts: 0,
        };
        // isTauri() in @tauri-apps/api v2 reads globalThis.isTauri, while invoke() reads
        // window.__TAURI_INTERNALS__. Mocking only the internals leaves isTauri() false,
        // so the shell's refresh() returns without ever connecting -- which is exactly
        // why this journey stalled on the authenticated state (see memory.e2e.mjs).
        window.isTauri = true;
        window.__TAURI_INTERNALS__ = {
          transformCallback: (cb) => cb,
          invoke: async (cmd) => {
            if (cmd === "core_status" || cmd === "core_restart") return status;
            if (cmd === "core_health") return window.soraTestHealth();
            if (cmd === "toggle_float_window") return true;
            if (cmd === "provider_config_get") return {};
            if (cmd === "provider_config_set") return [];
            // The shell polls body_status on mount and every 2 s. Leaving it unsupported
            // throws here, and the app then renders its connection-error banner for the
            // whole run -- so every later step asserts against an error page instead of
            // the feature it names (the failure mode recorded in AGENTS.md).
            if (cmd === "body_status" || cmd.startsWith("body_")) {
              return { primary: "main", epoch: 1, click_through: false, always_on_top: true };
            }
            throw new Error(`e2e mock: unhandled command ${cmd}`);
          },
        };
      },
      { port: core.port, token: core.token, dataDir },
    );

    await page.goto(`http://localhost:${vitePort}/`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.screenshot({ path: path.join(artifacts, "01-loaded.png"), fullPage: true });

    // 1. shell renders and the bridge mock feeds a ready core.
    // The brand mark is the stable hook: the current shell has no "早空 Sora" heading
    // (the brand area is an `a.brand-mark` in AppNavigation.vue), and asserting a
    // heading that no longer exists made this first step -- and so the whole journey --
    // fail on every run. AGENTS.md: selectors use stable hooks, not user-facing copy.
    try {
      await page.locator("a.brand-mark").waitFor({ timeout: 30000 });
      step("shell renders", true);
    } catch (e) {
      const snippet = (await page.content()).slice(0, 1200);
      throw new Error(`shell render failed; pageErrors=${JSON.stringify(pageErrors)}; content=${snippet}`);
    }

    // 2. WS authed -- wait on the element's data-state, not its display text.
    // Same reason memory.e2e.mjs gives: the label is user-facing copy ("已连接") and
    // moved when the UI was rewritten, while data-state is the contract.
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
    step("websocket authed", true);

    // 3. onboarding wizard: vault -> nickname -> capabilities.
    // "隐私保险库" and "称呼（可跳过）" are no longer in the shell at all, so these two
    // waits gated on copy that has been rewritten; the wizard's own controls
    // (便捷模式 / 创建保险库 / 例如：阿策) are what memory.e2e.mjs drives today.
    await page.getByText("便捷模式").first().waitFor({ timeout: 20000 });
    await page.getByText("便捷模式").click();
    await page.getByRole("button", { name: "创建保险库" }).click();
    await page.getByPlaceholder("例如：阿策").waitFor({ timeout: 20000 });
    await page.getByPlaceholder("例如：阿策").fill("阿策");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    // The third wizard screen used to be a "能力透明" list; it is now a facts table
    // (`dl.setup-facts`: 对话服务 / 数据位置 / 渠道), and the post-wizard landing is the
    // composer rather than the old "对话（离线核心）" label. Both are structural hooks,
    // which is what AGENTS.md asks e2e selectors to be.
    await page.locator("dl.setup-facts").waitFor({ timeout: 20000 });
    await page.screenshot({ path: path.join(artifacts, "02-wizard-capabilities.png") });
    await page.getByRole("button", { name: "完成引导" }).click();
    await page.locator("textarea.composer-input").waitFor({ timeout: 20000 });
    step("onboarding wizard completes", true);

    // 3b. Screen presence (P-134/P-137): the shell reports whether its window is
    // visible, and this read proves a heartbeat actually arrived at the real
    // Core. Without it the signal is write-only: a shell that silently stopped
    // reporting would look exactly like a person who never opened the window.
    // P-169: poll instead of one immediate read -- the window reports on auth
    // asynchronously and a loaded machine could be asked too early (the float
    // journey hit exactly that: [] on a 3.5s run, green later in the same suite).
    const presence = {
      payload: { continuous_minutes: 0, windows: [] },
    };
    const deadline = Date.now() + 15000;
    while (Date.now() < deadline) {
      const read = await callCore("127.0.0.1", core.port, core.token, "presence.status", {});
      if (read.type !== "presence.state") {
        throw new Error(`presence.status answered ${read.type}`);
      }
      presence.payload = read.payload;
      if ((read.payload.windows || []).includes("main")) break;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    const seenWindows = presence.payload.windows || [];
    if (!seenWindows.includes("main")) {
      throw new Error(`the main window never reported presence: ${JSON.stringify(seenWindows)}`);
    }
    if (typeof presence.payload.continuous_minutes !== "number") {
      throw new Error(`continuous_minutes is not a number: ${presence.payload.continuous_minutes}`);
    }
    step("the shell reports screen presence to the real Core", true);

    // 4. chat: send -> streamed canned offline reply -> complete.
    // Driven through the same structural hooks memory.e2e.mjs uses: the composer and the
    // send control (an icon button whose accessible name is not stable), and the reply's
    // streaming marker going detached rather than a "streaming" substring in the body,
    // which is copy rather than state.
    // Count the assistant rows BEFORE the send: she may have opened the
    // conversation herself (the persona ruler's 主动消息库 ✓), so the reply is
    // the row that comes after whatever was already there.
    const beforeReply = await page.locator(".chat-row.assistant").count();
    await page.locator("textarea.composer-input").fill("你好");
    await page.locator("button.send-button").click();
    const firstReply = page.locator(".chat-row.assistant").nth(beforeReply);
    await firstReply.waitFor({ timeout: 20000 });
    await firstReply.locator(".chat-st").waitFor({ state: "detached", timeout: 20000 });
    const replyText = await firstReply.innerText();
    if (!replyText.includes("（离线模式）我听到了")) {
      throw new Error(`offline reply did not carry the canned text: ${replyText}`);
    }
    await page.screenshot({ path: path.join(artifacts, "03-chat.png"), fullPage: true });
    step("chat round-trip (offline model)", true);

    // 4a. P-162: the voice-call entrance exists, and with no Omni provider it says
    // so and refuses to open a session. This is the honest negative path -- the
    // active path needs a real provider, which this suite does not have.
    const omniRow = page.locator('[data-testid="omni-row"]');
    await omniRow.waitFor({ timeout: 20000 });
    const omniHint = page.locator('[data-testid="omni-unconfigured"]');
    await omniHint.waitFor({ timeout: 20000 });
    if (!(await omniHint.innerText()).includes("还没有配置语音模型")) {
      throw new Error("the call entrance does not say what is missing");
    }
    if (!(await page.locator('[data-testid="omni-start"]').isDisabled())) {
      throw new Error("the call button is enabled with no voice model configured");
    }
    step("the voice-call entrance refuses honestly with no voice model", true);

    // 4b. QQ-style times: a real chat says WHEN. The stamp is under the bubble and
    // the day separator stands between messages.
    const timeLabel = await page.locator('[data-testid="chat-time"]').first().innerText();
    if (!/^\d{1,2}:\d{2}$/.test(timeLabel.trim())) {
      throw new Error(`the message has no readable time: ${timeLabel}`);
    }
    const dayLabel = await page.locator('[data-testid="chat-day"]').first().innerText();
    if (!dayLabel.trim()) {
      throw new Error("the first message of a day carries no day separator");
    }
    step("messages carry a time and the day separator", true);

    // 4c. QQ-style avatars: a real chat anchors each message on a face. After the
    // name label above every bubble was removed, the side and the colour were the
    // only cues for who spoke.
    const avatar = page.locator(".chat-row.assistant .chat-avatar").first();
    await avatar.waitFor({ timeout: 10000 });
    const avatarText = (await avatar.innerText()).trim();
    if (!avatarText) {
      throw new Error("her side has no avatar mark");
    }
    const userAvatar = page.locator(".chat-row.user .chat-avatar").first();
    await userAvatar.waitFor({ timeout: 10000 });
    step("each message is anchored on an avatar", true);

    // 4c2. A proactive line is visible WITH its reason, and the ruler's four
    // elements survived the protocol (P-114/P-125): the fresh install's boot
    // greeting is the row that opened the conversation.
    const snapshot = await callCore("127.0.0.1", core.port, core.token, "core.snapshot", {});
    const proactive = (snapshot.payload.messages || []).find(
      (m) => typeof m.initiative_reason === "string" && m.initiative_reason.length > 0,
    );
    if (!proactive) {
      throw new Error("the fresh install has no proactive line in its snapshot");
    }
    if (!proactive.initiative_wanted_outcome) {
      throw new Error("the proactive line lost its wanted outcome (P-125)");
    }
    if (!proactive.initiative_expires_at) {
      throw new Error("the proactive line lost its expiry (P-125)");
    }
    const whyLine = page.locator('[data-testid="chat-initiative-reason"]').first();
    await whyLine.waitFor({ timeout: 10000 });
    const whyText = await whyLine.innerText();
    if (!whyText.includes("她先开口")) {
      throw new Error(`the reason line is not rendered: ${whyText}`);
    }
    const whyTitleAttr = await whyLine.getAttribute("title");
    if (!whyTitleAttr || !whyTitleAttr.includes("她想的是")) {
      throw new Error(`the tooltip lost the four elements: ${whyTitleAttr}`);
    }
    // P-127: the expiry is localised for a person. The boot line expires at the
    // end of TODAY, so the tooltip must say 今天 -- an ISO timestamp would mean
    // the shell is still printing Core's machine format.
    if (!whyTitleAttr.includes("今天")) {
      throw new Error(`the expiry was not localised: ${whyTitleAttr}`);
    }
    if (whyTitleAttr.includes("T00:") || whyTitleAttr.includes("T23:")) {
      throw new Error(`the tooltip still prints a raw ISO timestamp: ${whyTitleAttr}`);
    }
    step("a proactive line is visible with its reason and four elements", true);

    // 4e. P-33: her private space answers over the REAL WebSocket, and it
    // answers BOTH halves in one read -- what she holds back and what she
    // chose to let out. The card stays out of the way when she has nothing
    // (quiet is the normal state).
    const innerReply = await callCore("127.0.0.1", core.port, core.token, "inner.list", {});
    if (innerReply.type !== "inner.state") {
      throw new Error(`inner.list answered ${innerReply.type}`);
    }
    if (!Array.isArray(innerReply.payload.thoughts) || !Array.isArray(innerReply.payload.shared)) {
      throw new Error(`inner.list must answer both halves: ${JSON.stringify(innerReply.payload)}`);
    }
    if (await page.locator('[data-testid="inner-card"]').count()) {
      throw new Error("the private-space card must stay hidden while she has nothing to say");
    }
    step("her private space answers over the real websocket, and stays quiet when empty", true);

    // 4f. Her diary (audit G-09): the Core half answers, and the surface says
    // the TRUTH about an empty day -- "not written" is a fact, not a spinner
    // and not an invented page. This data dir has no provider and no recorded
    // day fact, so both commands must answer empty here.
    const diaryToday = await callCore("127.0.0.1", core.port, core.token, "diary.today", {});
    if (diaryToday.type !== "diary.state") {
      throw new Error(`diary.today answered ${diaryToday.type}`);
    }
    if (diaryToday.payload.entry !== null) {
      throw new Error(`an empty data dir must have no diary entry: ${JSON.stringify(diaryToday.payload)}`);
    }
    const diaryRecent = await callCore("127.0.0.1", core.port, core.token, "diary.recent", { limit: 5 });
    if (diaryRecent.type !== "diary.state" || !Array.isArray(diaryRecent.payload.entries)) {
      throw new Error(`diary.recent must answer diary.state with an entries list: ${JSON.stringify(diaryRecent)}`);
    }
    if (diaryRecent.payload.entries.length !== 0) {
      throw new Error("an empty data dir must have no diary pages");
    }
    const diaryCard = page.locator('[data-testid="diary-card"]');
    await diaryCard.waitFor({ timeout: 10000 });
    await page.locator('[data-testid="diary-summary"]').click();
    await page.locator('[data-testid="diary-empty"]').waitFor({ timeout: 10000 });
    const diaryEmpty = await page.locator('[data-testid="diary-empty"]').innerText();
    if (!diaryEmpty.includes("还没写")) {
      throw new Error(`the empty diary must say she has not written yet: ${diaryEmpty}`);
    }
    step("her diary answers empty over the real websocket, and the surface says so", true);

    // 4f-bis. Core's skills half, through the REAL Core. The only browser coverage of the
    // skills panel stubs the bridge (`_skills-panel.e2e.mjs`), so `skill.list` and
    // `skill.explain` had no integration test at all until this block (measured
    // 2026-10-29: zero journeys named a `skills.` command).
    //
    // Two properties, both worth having: an empty data dir answers with an EMPTY list
    // (not an error), and an unknown skill is ANSWERED rather than rejected -- "没有登记过"
    // is the most useful thing to say and is not an input error.
    const skillList = await callCore("127.0.0.1", core.port, core.token, "skill.list", {});
    if (skillList.type !== "skill.state" || !Array.isArray(skillList.payload.capabilities)) {
      throw new Error(`skill.list must answer skill.state with capabilities: ${JSON.stringify(skillList).slice(0, 300)}`);
    }
    const skillExplain = await callCore("127.0.0.1", core.port, core.token, "skill.explain", {
      skill_id: "not-a-real-skill",
    });
    if (!skillExplain.type || String(skillExplain.type) === "error") {
      throw new Error(`an unknown skill must be answered, not refused: ${JSON.stringify(skillExplain).slice(0, 300)}`);
    }
    step("the skills half answers over the real websocket: an empty list and a reply for an unknown skill", true);

    // P-344: pressing 「写今天这一页」 on a day with nothing recorded must ANSWER.
    // Core replies {written:false} and the card used to record that only in a data
    // attribute, so from the person's side the button looked inert -- the exact
    // confusion P-254 named while fixing it for the DOM only.
    await page.locator('[data-testid="diary-write-now"]').click();
    const writeAnswer = page.locator('[data-testid="diary-write-answer"]');
    await writeAnswer.waitFor({ timeout: 30000 });
    const writeText = (await writeAnswer.innerText()).trim();
    if (!writeText.includes("没有值得写")) {
      throw new Error("an empty day must say why the button wrote nothing: " + writeText);
    }
    if ((await page.locator('[data-testid="diary-today"]').count()) !== 0) {
      throw new Error("a page must not be invented for a day with nothing recorded");
    }
    step("pressing 写今天这一页 on an empty day answers in words and invents no page", true);

    // 4g. The person can set how she calls them (audit G-03's last piece). The
    // card writes a REAL name fact through Core -- so the check is Core's own
    // resolver, not the card's local state.
    await page.locator('[data-testid="address-card"]').waitFor({ timeout: 10000 });
    await page.locator('[data-testid="address-input"]').fill("小策");
    await page.locator('[data-testid="address-save"]').click();
    await page.locator('[data-testid="address-saved"]').waitFor({ timeout: 10000 });
    const nameReply = await callCore("127.0.0.1", core.port, core.token, "relationship.call_name.get", {});
    if (nameReply.type !== "relationship.call_name" || nameReply.payload.name !== "小策") {
      throw new Error(`the address setting did not land in Core: ${JSON.stringify(nameReply.payload)}`);
    }
    step("the address setting writes a real name fact over the real websocket", true);

    // 4d. Person-voice: a surface that talks ABOUT her must not talk like a
    // dashboard. The life card used to print a band ("连接 偏高") and the
    // initiatives panel explained Core's own gates to the user. The column the
    // user reads every day must carry none of that vocabulary.
    const columnText = await page.locator(".conversation-area").innerText();
    const systemWords = ["偏高", "偏低", "闸门", "冷却", "每日预算", "Core 的", "最近一步", "待确认的观察"];
    const spoken = systemWords.filter((word) => columnText.includes(word));
    if (spoken.length) {
      throw new Error(`the conversation column still speaks in system words: ${spoken.join(", ")}`);
    }
    step("about-her surfaces speak in her words, not the dashboard's", true);

    // 5. settings: diag.
    // The settings panel is not in the DOM until its view is selected -- the shell swaps
    // views rather than stacking them -- so clicking its controls from the chat view
    // waits on an invisible element forever (the trap memory.e2e.mjs documents for the
    // memory panel).
    await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "设置" }).click();
    // Settings opens on the 外观与主题 tab; the diag / backup / lineage controls live under
    // 数据与工具, so the panel has to be switched before any of them is actionable.
    await page.locator('div[aria-label="设置分类"]').getByRole("button", { name: "数据与工具" }).click();
    await page.getByRole("button", { name: "读取诊断" }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("core 0.1.1") || document.body.innerText.includes("core e2e"),
      { timeout: 15000 },
    );
    // P-145: the presence signal gets its product surface here, and the journey
    // asserts it where a person would look. This is also the only place the read
    // is proven end to end through the UI: the shell heartbeat -> Core store ->
    // diag payload -> this row.
    const presenceRow = page.locator('[data-testid="diag-presence"]');
    await presenceRow.waitFor({ timeout: 15000 });
    const presenceText = (await presenceRow.innerText()).replace(/\s+/g, " ").trim();
    if (!/连续可见 \d+ 分钟/.test(presenceText)) {
      throw new Error(`the presence row is not a reading: ${presenceText}`);
    }
    if (!presenceText.includes("主窗")) {
      throw new Error(`the main window never reported presence: ${presenceText}`);
    }
    step("settings: diag", true);

    // 6. settings: backup create + verify.
    // Row presence is asserted structurally (`.backup-list li code`), not by matching the
    // literal "backup_id" or an id prefix: the panel renders the id's value, so the old
    // regex only ever matched one id format. And the verify line is rendered by Vue, so
    // the boolean reads "true" -- the old "ok=True" was Python casing and could never
    // appear in a browser.
    await page.getByRole("button", { name: "创建备份" }).click();
    const backupRow = page.locator(".backup-list li");
    await backupRow.first().waitFor({ timeout: 20000 });
    if (!(await backupRow.first().locator("code").innerText())) {
      throw new Error("the backup row rendered without an id");
    }
    await page.locator(".backup-list li").first().getByRole("button", { name: "校验" }).click();
    await page.getByText("校验：ok=true").waitFor({ timeout: 15000 });
    step("settings: backup create + verify", true);
    await page.screenshot({ path: path.join(artifacts, "04-settings-backup.png"), fullPage: true });

    // P-293: backup.inspect existed in Core but no shell code ever called it, so a
    // user could create a backup, verify its hash, and still not know what was in it.
    // The button is only useful if the SUMMARY renders: assert numbers, not a class.
    await page.getByTestId("backup-inspect").first().click();
    const inspectBox = page.getByTestId("backup-inspect-result");
    await inspectBox.waitFor({ timeout: 20000 });
    const inspectText = (await inspectBox.innerText()).replace(/\s+/g, " ");
    appendFileSync(path.join(artifacts, "diag-backup-inspect.txt"), inspectText + "\n");
    // A sentence, not a placeholder: it must name the counts and the schema depth.
    const countMatch = inspectText.match(/消息 (\d+) 条/);
    if (!countMatch) {
      throw new Error("the backup summary did not name its message count: " + inspectText);
    }
    if (Number(countMatch[1]) < 1) {
      throw new Error("the inspected backup claims no messages, but it was taken just now: " + inspectText);
    }
    if (!/迁移版本 \d+ 步/.test(inspectText)) {
      throw new Error("the backup summary did not report its schema depth: " + inspectText);
    }
    // The hash verdict must be stated in words, not left to the raw boolean.
    if (!/哈希与清单一致/.test(inspectText) && !/哈希对不上/.test(inspectText)) {
      throw new Error("the backup summary did not say whether the hash matches: " + inspectText);
    }
    // The id must be shown whole. A first version sliced it to 12 characters, which
    // cut the timestamp in half ("20261027T124") and read as a broken identifier
    // while the row above printed the full one -- measured by looking at the render.
    const shownId = (await page.locator(".backup-list li code").first().innerText()).trim();
    if (!shownId || !inspectText.includes(shownId)) {
      throw new Error("the summary does not quote the full backup id (" + shownId + "): " + inspectText);
    }
    // Same word the rest of the shell uses for an episode (ProjectPanel.vue: 片段).
    if (inspectText.includes("片断")) {
      throw new Error("the summary invented a second word for 片段: " + inspectText);
    }
    // P-294: inspect also returns the backup lineage identity. The hash and the
    // content both answered "is it intact / what is in it"; the question left before
    // restoring is "is this MY branch". Core already has the rule
    // (continuity/lineage.py:compare_states); the shell now states the verdict.
    const relationBox = page.getByTestId("backup-relation");
    await relationBox.waitFor({ timeout: 20000 });
    const relationText = (await relationBox.innerText()).replace(/\s+/g, " ");
    appendFileSync(path.join(artifacts, "diag-backup-relation.txt"), relationText + "\n");
    if (!/血缘：/.test(relationText)) {
      throw new Error("the backup summary has no lineage verdict: " + relationText);
    }
    const verdicts = ["就是这条分支", "另一条分支", "别的实例", "同分支、不同 epoch"];
    if (!verdicts.some((v) => relationText.includes(v))) {
      throw new Error("the lineage line states no known verdict: " + relationText);
    }
    // This backup was taken from THIS instance moments ago, so any other verdict
    // would mean the comparison is wrong, not that data moved.
    if (!relationText.includes("就是这条分支")) {
      throw new Error("a backup taken from this very instance is not its own branch: " + relationText);
    }
    step("settings: backup inspect says whose branch it is", true);

    step("settings: backup inspect shows what is inside", true);
    await page.screenshot({ path: path.join(artifacts, "04b-settings-backup-inspect.png"), fullPage: true });

    // 7. settings: lineage identity.
    // The panel renders "lineage <id> · branch <id> · epoch <n> · 状态 <state>"; the old
    // wait looked for the literal "instance_state", which is a TypeScript field name and
    // never appears in the DOM, so this step could not pass on any build.
    await page.getByRole("button", { name: "读取身份" }).click();
    await page.locator("p.mono").filter({ hasText: "lineage" }).first().waitFor({ timeout: 15000 });
    step("settings: lineage identity", true);

    // 7b. settings: the vault panel reports the DATABASE's real encryption state.
    // A privacy vault can be unlocked over a plaintext database (the engine opens
    // before the vault exists), so "已解锁 / 隐私锁定" alone reads as "protected"
    // while the data on disk is not. The panel now renders a 数据库 row driven by
    // `db_encrypted`; this step proves that row reaches the DOM in a real browser.
    //
    // Asserted structurally via data-testid rather than by the Chinese copy, per
    // AGENTS.md: copy moves, testids are the contract. Either the plaintext or the
    // encrypted variant must be present once Core has answered -- the point is
    // that the fact is surfaced at all, not which answer this machine gives.
    await page.locator('div[aria-label="设置分类"]').getByRole("button", { name: "隐私与保险库" }).click();
    await page.locator('[data-testid="vault-panel"]').waitFor({ timeout: 20000 });
    // Wait for Core's vault.status reply to populate the panel (状态 row present).
    await page.locator(".vault-state").first().waitFor({ timeout: 20000 });
    const dbRow = page.locator('[data-testid="vault-db-plaintext"], [data-testid="vault-db-encrypted"]');
    await dbRow.first().waitFor({ timeout: 20000 });
    const dbText = (await dbRow.first().innerText()).replace(/\s+/g, " ").trim();
    if (!dbText) {
      throw new Error("the vault panel rendered a database row with no text");
    }
    // If it says plaintext, the explanatory note must be shown too -- a bare
    // warning without the consequence ("locking the vault does not make this data
    // unreadable") is the half-truth this change exists to remove.
    // `.first()`: the panel legitimately renders more than one note now (the
    // plaintext warning AND the conversion-limitation note), and a strict locator
    // fails on multiple matches.
    if (await page.locator('[data-testid="vault-db-plaintext"]').count()) {
      await page.locator(".vault-db-note").first().waitFor({ timeout: 5000 });
    }
    step("settings: vault panel reports database encryption", true);
    await page.screenshot({ path: path.join(artifacts, "04b-settings-vault.png"), fullPage: true });

    // 7c. settings: the conversion entrance, and its KNOWN LIMITATION.
    //
    // Measured 2026-10-18 with real double boots: a staged conversion cannot run
    // at startup in either vault mode, because the conversion step precedes vault
    // initialisation and no page key exists at that moment. Core now reports
    // `conversion_supported`, and this journey runs WITHOUT SORA_DB_KEY -- so the
    // correct behaviour here is: no button, and a note explaining the limitation.
    // Asserting that is more valuable than clicking a control that cannot work.
    if (await page.locator('[data-testid="vault-db-plaintext"]').count()) {
      if (await page.locator('[data-testid="vault-convert"]').count()) {
        // Supported configuration (an explicit SORA_DB_KEY): exercise the entrance.
        const convert = page.locator('[data-testid="vault-convert"]');
        page.once("dialog", (dialog) => dialog.accept());
        await convert.click();
        await page
          .locator('[data-testid="vault-convert-staged"]')
          .waitFor({ timeout: 20000 });
        step("settings: conversion staged from the vault panel", true);
      } else {
        // Unsupported configuration: the limitation must be stated, not promised.
        await page
          .locator('[data-testid="vault-convert-unsupported"]')
          .waitFor({ timeout: 20000 });
        step("settings: conversion limitation stated instead of a dead button", true);
      }
    } else {
      // The database is already encrypted on this run; the entrance must NOT be
      // offered (it exists only for plaintext), so assert its absence instead.
      const count = await page.locator('[data-testid="vault-convert"]').count();
      if (count !== 0) {
        throw new Error("conversion entrance offered for an already-encrypted database");
      }
      step("settings: conversion entrance correctly absent for encrypted db", true);
    }

    // 8. settings: memory search responds.
    // The old wait accepted any body text containing "遗忘", which the panel renders
    // regardless of the search -- an assertion that cannot fail. A row inside
    // .memory-list only exists once a response has arrived, so wait for that and then
    // check which kind of row it is.
    // The memory search lives in the 记忆 view (SettingsPanel in memory mode), not in the
    // settings tabs -- from the settings view the input is in the DOM but v-show-hidden,
    // so a fill() there waits for visibility forever. Same trap memory.e2e.mjs notes.
    await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "记忆" }).click();
    await page.getByPlaceholder("她记得的关于你的事实…").fill("早空");
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    const hitRow = page.locator(".memory-list li").first();
    await hitRow.waitFor({ timeout: 15000 });
    const rowText = await hitRow.innerText();
    if (!rowText.includes("没有匹配的记忆") && !rowText.includes("查看依据")) {
      throw new Error(`memory search returned an unexpected row: ${rowText}`);
    }
    step("settings: memory search responds", true);

    // P-171: the standing list of what she believes about the person, out of the
    // snapshot. The search box above only answers questions you know how to ask.
    const factsBox = page.locator('[data-testid="user-facts"]');
    await factsBox.waitFor({ timeout: 15000 });
    const factRows = factsBox.locator('li[data-testid^="user-fact-"]');
    const factCount = await factRows.count();
    if (factCount === 0) {
      // An empty list must SAY it is empty rather than look like a loading box.
      await factsBox.locator('[data-testid="user-facts-empty"]').waitFor({ timeout: 5000 });
      step("settings: the facts section says it is empty when it is", true);
    } else {
      const forget = factRows.first().locator('button[data-testid^="user-fact-forget-"]');
      await forget.click();
      if (!(await forget.innerText()).includes("确定忘掉")) {
        throw new Error("the first click must arm the confirm, not forget");
      }
      step("settings: her facts about the person are listed, and forgetting asks twice", true);
    }

    // 8b. P-149: the memory view also shows her model of the world. A fresh data
    // root has none, so the ASSERTION is the honest empty state -- not a row that
    // was fabricated to make the panel look populated.
    const worldCard = page.locator('[data-testid="world-card"]');
    await worldCard.waitFor({ timeout: 20000 });
    // P-183: assert through the HOOKS, not the sentence. AGENTS asks for stable
    // hooks in e2e; the two halves and the empty state all ship their own testid,
    // so a copy edit should not be able to break this step.
    await worldCard.locator('[data-testid="world-interests"]').waitFor({ timeout: 20000 });
    await worldCard.locator('[data-testid="world-claims"]').waitFor({ timeout: 20000 });
    await worldCard
      .locator('[data-testid="world-interests-empty"]')
      .waitFor({ timeout: 20000 });
    await worldCard
      .locator('[data-testid="world-claims-empty"]')
      .waitFor({ timeout: 20000 });
    const worldText = (await worldCard.innerText()).replace(/\s+/g, " ").trim();
    if (!worldText.includes("她在关心的事") || !worldText.includes("她以为的世界")) {
      throw new Error(`the world card is missing a half: ${worldText}`);
    }
    step("settings: the world card shows what she thinks she knows", true);

    // 8c. P-153: her identity has versions, and a person can step back to one.
    //
    // Seed two versions over the protocol (there is no UI that writes one -- drift
    // detection does), then do the revert through the card, because the card is the
    // only caller of identity.revert.
    await callCore("127.0.0.1", core.port, core.token, "identity.drift", {
      stance: "她是一个安静、慢热的陪伴者，喜欢听人把话说完。",
    });
    const drifted = await callCore("127.0.0.1", core.port, core.token, "identity.drift", {
      stance: "她更爱开玩笑，也更愿意主动打断，喜欢热闹。",
    });
    if (drifted.type !== "identity.state") {
      throw new Error("identity.drift answered " + drifted.type);
    }
    const history = page.locator('[data-testid="identity-history"]');
    await history.waitFor({ timeout: 20000 });
    await page.locator('[data-testid="identity-refresh"]').click();
    await page.locator('[data-testid="identity-version"]').first().waitFor({ timeout: 20000 });
    // P-221: the panel says how many versions it is showing, and whether Core
    // said there were more. The old sentence guessed from the list length.
    const shownVersions = page.getByTestId("identity-shown");
    await shownVersions.waitFor({ timeout: 20000 });
    const shownText = await shownVersions.innerText();
    if (!/显示 \d+ 版/.test(shownText)) {
      throw new Error("the identity panel must say how many versions it shows: " + shownText);
    }
    step("the identity history says how many versions it is showing", true);
    const versions = await page.locator('[data-testid="identity-version"]').count();
    if (versions < 2) {
      throw new Error("the history is missing versions: " + versions);
    }

    // P-222: the window has a second, wider page. Push past 20 versions so the
    // show-older button appears, then prove it actually reads more.
    for (let index = 0; index < 20; index += 1) {
      await callCore("127.0.0.1", core.port, core.token, "identity.drift", {
        stance: "第 " + (index + 3) + " 次说法：她今天更喜欢安静。",
      });
    }
    await page.locator('[data-testid="identity-refresh"]').click();
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="identity-version"]').length === 20,
      { timeout: 20000 },
    );
    const showOlder = page.getByTestId("identity-show-older");
    await showOlder.first().waitFor({ timeout: 20000 });
    await showOlder.first().click();
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="identity-version"]').length > 20,
      { timeout: 20000 },
    );
    const widened = await page.locator('[data-testid="identity-version"]').count();
    const widenedText = await page.getByTestId("identity-shown").first().innerText();
    if (!widenedText.includes(String(widened))) {
      throw new Error(
        "the shown line must follow the widened window: " + widenedText,
      );
    }
    step("the identity window can read older versions on request", true);

    // P-223: and back again -- a window that can only ever grow is not a choice.
    await page.getByTestId("identity-show-recent").first().click();
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="identity-version"]').length === 20,
      { timeout: 20000 },
    );
    if ((await page.getByTestId("identity-show-recent").count()) !== 0) {
      throw new Error("the collapse control must disappear once the window is narrow again");
    }
    // P-224: with every version already read, the fact says there is no more -- so the
    // button that offers more must be gone (it used to appear whenever the list looked full).
    await page.getByTestId("identity-show-older").first().click();
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="identity-version"]').length > 20,
      { timeout: 20000 },
    );
    if ((await page.getByTestId("identity-show-older").count()) !== 0) {
      throw new Error("the offer to read more must disappear once nothing is left");
    }
    step("the offer to read more disappears when there is no more", true);
    // P-225: and it SAYS so -- silence used to mean both "no more" and "not read yet".
    const complete = page.getByTestId("identity-complete");
    await complete.first().waitFor({ timeout: 20000 });
    const completeText = await complete.first().innerText();
    if (!completeText.includes("已经是最早的一版了")) {
      throw new Error("the panel must say the history is complete: " + completeText);
    }
    step("the panel says when the history is complete", true);
    await page.getByTestId("identity-show-recent").first().click();
    await page.waitForFunction(
      () => document.querySelectorAll('[data-testid="identity-version"]').length === 20,
      { timeout: 20000 },
    );
    // Revert to the OLDEST listed version (lowest number, last row).
    const oldest = page.locator('[data-testid="identity-version"]').last();
    await oldest.getByTestId("identity-revert").click();
    await oldest.getByTestId("identity-revert-confirm").click();
    const notice = page.locator('[data-testid="identity-notice"]');
    try {
      await notice.waitFor({ timeout: 20000 });
    } catch (cause) {
      const diag = await page.evaluate(() => {
        const card = document.querySelector('[data-testid="identity-history"]');
        const err = document.querySelector('[data-testid="identity-error"]');
        return {
          rows: document.querySelectorAll('[data-testid="identity-version"]').length,
          error: err ? err.textContent : null,
          text: card ? card.textContent : null,
          confirmButtons: document.querySelectorAll('[data-testid="identity-revert-confirm"]').length,
        };
      });
      throw new Error("no revert receipt; diag=" + JSON.stringify(diag));
    }
    const noticeText = await notice.innerText();
    if (!noticeText.includes("旧的版本都还在")) {
      throw new Error("the revert did not say history stays: " + noticeText);
    }
    // Append-only: there is now one MORE version than before.
    await page.waitForFunction(
      (before) => document.querySelectorAll('[data-testid="identity-version"]').length > before,
      versions,
      { timeout: 20000 },
    );
    step("settings: her identity history can be read and stepped back", true);    // P-154: two versions can be compared -- the tokens that appeared and
    // disappeared, and whether a drift was recorded. Deliberately no percentage:
    // a similarity number beside her identity is the score this project refuses.
    await page.locator('[data-testid="identity-refresh"]').click();
    const compareTarget = page.locator('[data-testid="identity-version"]').last();
    await compareTarget.getByTestId("identity-compare").click();
    const compareBox = page.locator('[data-testid="identity-comparison"]');
    await compareBox.waitFor({ timeout: 20000 });
    const compareText = (await compareBox.innerText()).replace(/\s+/g, " ").trim();
    if (!compareText.includes("多了") && !compareText.includes("少了") && !compareText.includes("措辞没有增删")) {
      throw new Error("the comparison says nothing about the wording: " + compareText);
    }
    if (/%/.test(compareText)) {
      throw new Error("the comparison leaked a score: " + compareText);
    }
    step("settings: two identity versions can be compared", true);
    await page.screenshot({ path: path.join(artifacts, "05-settings-full.png"), fullPage: true });

    // 9. channels: a gateway error reaches the user as a Chinese sentence.
    //
    // Measured 2026-10-19: `gateway.status` carries English snake_case CODES
    // (`listener_failed`, `invalid_credentials`, `token_rate_limited`, ... -- 33
    // of them), and this panel rendered them bare. The role=alert line was
    // `{{ error || gateway?.error || adapterError }}`, so a gateway that failed to
    // bind showed the user exactly "listener_failed". Static tests assert the
    // mapping exists; only a render shows what the user actually reads.
    await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "渠道" }).click();
    const gatewayAlert = page.locator(".gateway-status [role='alert']");
    await gatewayAlert.waitFor({ timeout: 20000 });
    const alertText = (await gatewayAlert.innerText()).replace(/\s+/g, " ").trim();
    const sentence = alertText.split("（技术原因")[0].trim();
    if (!/[\u4e00-\u9fff]/.test(sentence)) {
      throw new Error(`the gateway alert's primary sentence is not Chinese: ${alertText}`);
    }
    if (!alertText.includes("invalid_token")) {
      throw new Error(`the gateway alert dropped the diagnosis: ${alertText}`);
    }
    // The status chip is the same defect one line up: `localState` fell through to the
    // raw token, and the first recorded render of this panel showed "misconfigured".
    const chipText = (await page.locator(".gateway-status .status-label").first().innerText())
      .replace(/\s+/g, " ")
      .trim();
    if (!/[\u4e00-\u9fff]/.test(chipText)) {
      throw new Error(`the gateway status chip is not Chinese: ${chipText}`);
    }
    step("channels: gateway error reads as a sentence, code kept as detail", true, `${alertText} / ${chipText}`);
    await page.screenshot({ path: path.join(artifacts, "06-channels-gateway-error.png"), fullPage: true });

    if (pageErrors.length) {
      step("no page errors", false, pageErrors.join(" | "));
    } else {
      step("no page errors", true);
    }

    writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2));
    await browser.close();
    console.log("UI_E2E_OK");
    return 0;
  } finally {
    // Close the browser here rather than only on the success path: a failed step threw
    // past browser.close(), so the process stayed attached to chromium and the run hung
    // until an external timeout killed it (exit 124 with no failure code of its own).
    if (browser) {
      try {
        await browser.close();
      } catch {
        /* ignore */
      }
    }
    // spawn(..., {shell:true}) makes vite.pid the cmd wrapper, so vite.kill() left the
    // real dev server holding :1420 -- and the next run fails on --strictPort. Kill the
    // whole tree instead (this is the port conflict recorded in the handoff).
    try {
      if (process.platform === "win32" && vite.pid) {
        const killer = spawn("taskkill", ["/F", "/T", "/PID", String(vite.pid)], { shell: true });
        await new Promise((resolve) => killer.once("exit", resolve));
      } else {
        vite.kill();
      }
    } catch {
      /* ignore */
    }
    try {
      core.proc.kill();
    } catch {
      /* ignore */
    }
    // the core holds the sqlite file briefly after kill; never let cleanup
    // mask the real test failure (review: EPERM replaced the original error)
    await sleep(1500);
    try {
      rmSync(dataDir, { recursive: true, force: true, maxRetries: 3, retryDelay: 500 });
    } catch (e) {
      console.warn(`cleanup warning: ${e}`);
    }
  }
}

try {
  process.exitCode = await main();
} catch (e) {
  console.error("UI_E2E_FAIL", e);
  process.exitCode = 1;
}
