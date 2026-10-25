// Goals in the shell: her proposals become visible and acceptable (11.5).
//
// Real Core + real WebSocket + the real Vue shell in a real browser; only the
// native Tauri startup bridge is substituted locally (the same substitution the
// other journeys use).
//
// WHY THIS EXISTS
// ---------------
// Core has had goal.propose / goal.accept / goal.explain over IPC for a long
// time; the shell used none of it, so her proposals were invisible and a
// proposal the user cannot see is a proposal that can never be accepted (the
// store refuses criterion-free ones, so the criterion is part of the message).
//
// The journey therefore:
//   1. proposes a goal over a SECOND WebSocket (the user's own client, not the
//      shell's), with a success criterion;
//   2. reloads the app and expects the proposal to be ON SCREEN (this is the
//      half that did not exist before);
//   3. clicks 采纳 and expects it to move into the active list;
//   4. asks 为什么 and expects an explanation with the goal in it.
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
const artifacts = path.join(root, "output", "playwright", "goal");
mkdirSync(artifacts, { recursive: true });
const scratch = path.join(root, "output", "e2e-scratch");
const data = path.join(scratch, `goal-${randomUUID().slice(0, 8)}`);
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
const consoleLines = [];
const report = { steps: [], dataDir: data };

const coreLines = [];
function launch(executable, args, cwd) {
  const proc = spawn(executable, args, { cwd, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  proc.stdout.on("data", (chunk) => { coreLines.push(chunk.toString()); });
  processes.push(proc);
  return proc;
}

function matchOutput(proc, expression) {
  return new Promise((resolve, reject) => {
    let output = "";
    const timeout = setTimeout(() => reject(new Error(`startup timed out waiting for ${expression}`)), 30000);
    proc.stdout.on("data", (chunk) => {
      output += chunk.toString();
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

// One call over a second WebSocket: the user proposing to themselves is not the
// shell's job, so the journey speaks the protocol directly.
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
  process.env.TEMP = scratch;
  process.env.TMP = scratch;
  process.env.TMPDIR = scratch;
  browser = await chromium.launch({ headless: true });
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("console", (message) => consoleLines.push(`${message.type()}: ${message.text()}`));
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
  // The onboarding wizard leaves the settings panel open (it IS the vault panel).
  // It overlays the conversation column, so the goal card behind it cannot be
  // clicked -- elementFromPoint at the button's centre returned the vault's
  // 「数据位置」row. Navigating to the chat view is what a user does next.
  const navRail = page.locator('nav[aria-label="主要导航"]');
  await navRail.getByRole("button", { name: "相伴" }).click();
  await page.locator("button.send-button").waitFor();
  passed("onboarding and authenticated Core");

  // 1) The USER sets a goal of their own -- from an empty state, so this also
  //    proves the entry point is reachable when there is nothing to show yet.
  await page.locator('[data-testid="goal-create-open"]').click();
  await page.locator('[data-testid="goal-create-title"]').fill("把阳台的花都换一遍");
  await page.locator('[data-testid="goal-create-kind"]').selectOption("project");
  await page.locator('[data-testid="goal-create-submit"]').click();
  await page.locator('[data-testid="goal-list"]').waitFor({ timeout: 20000 });
  const ownText = await page.locator('[data-testid="goal-list"]').innerText();
  assert.ok(ownText.includes("把阳台的花都换一遍"), ownText);
  assert.ok(ownText.includes("你的"), ownText);
  passed("the user can set a goal of their own, and it shows as theirs");

  // 2) The owner segment: §3 keeps the three owners apart ("用户目标、她的目标和
  //    共同目标不能混成一个待办列表"). Switching to 她的 must hide the USER's goal.
  await page.locator('[data-testid="goal-owner-companion"]').click();
  await page.locator('[data-testid="goal-empty"]').waitFor({ timeout: 20000 });
  passed("switching to 她的 hides your own goal -- the three owners stay apart");
  await page.locator('[data-testid="goal-owner-all"]').click();
  await page.locator('[data-testid="goal-list"]').waitFor({ timeout: 20000 });
  passed("全部 brings the list back");

  // 3) A proposal, made over the protocol by someone else (the user's own client).
  const proposed = await callCore(host, port, token, "goal.propose", {
    title: "一起把阳台的花都换一遍",
    kind: "project",
    owner: "companion",
    success_criteria: "阳台的花盆全部换完并浇过水",
  });
  assert.notEqual(proposed.type, "error", `goal.propose refused: ${JSON.stringify(proposed.payload)}`);
  passed("Core accepts a proposal with a success criterion");

  // 3) The shell must SHOW it -- and without a reload: Core broadcasts the change
  //    to every window, so the card appears while the user is looking at it.
  const proposals = page.locator('[data-testid="goal-proposals"]');
  try {
    await proposals.waitFor({ timeout: 20000 });
  } catch (cause) {
    const state = await page.evaluate(() => {
      const card = document.querySelector('[data-testid="goal-card"]');
      const error = document.querySelector('[data-testid="goal-error"]');
      return {
        card: card ? { active: card.getAttribute("data-active"), proposals: card.getAttribute("data-proposals") } : null,
        error: error ? error.textContent : null,
      };
    });
    console.log("DIAG " + JSON.stringify(state));
    throw cause;
  }
  const proposalText = await proposals.innerText();
  assert.ok(proposalText.includes("一起把阳台的花都换一遍"), proposalText);
  assert.ok(proposalText.includes("算完成的条件"), proposalText);
  passed("the shell shows her proposal with its success criterion");

  // 4) 采纳 moves it into the active list.
  await page.locator('[data-testid="goal-accept"]').first().click();
  // Wait for the TEXT, not for the container: the list already exists (the user's
  // own goal is in it), so waiting for the container resolved instantly and the
  // assertion then read the list BEFORE the refresh after the accept had landed.
  const adopted = page.locator('[data-testid="goal-list"]', { hasText: "一起把阳台的花都换一遍" });
  await adopted.waitFor({ timeout: 20000 });
  const activeText = await adopted.innerText();
  assert.ok(activeText.includes("一起把阳台的花都换一遍"), activeText);
  // P-140: the criterion survives 采纳. It is the thing 「做完了」 is checked
  // against, and it used to be visible only on the proposal card -- i.e. it
  // disappeared exactly when the person was about to decide the goal was done.
  assert.ok(activeText.includes("算完成的条件"), activeText);
  // P-186: through the hook. The criterion is the thing 做完了 will be checked
  // against, so its presence must not depend on a sentence staying put.
  await adopted.locator('[data-testid="goal-criterion"]').first().waitFor({ timeout: 20000 });
  assert.ok(activeText.includes("阳台的花盆全部换完并浇过水"), activeText);
  passed("采纳 accepts the proposal and it becomes an active goal");

  // P-176 + P-177: a goal created over the protocol must REACH the card (that was the
  // defect: goal.create was the only goal writer that did not broadcast), and a plan
  // must show how far it has come.
  const withPlan = await callCore(host, port, token, "goal.create", {
    title: "给阳台做一份换盆计划",
    kind: "project",
    owner: "user",
    steps: ["量花盆尺寸", "买土", "换盆"],
  });
  assert.notEqual(withPlan.type, "error", "goal.create refused: " + JSON.stringify(withPlan.payload));
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll('[data-testid="goal-list"]')].some((row) =>
        (row.textContent || "").includes("给阳台做一份换盆计划"),
      ),
    { timeout: 20000 },
  );
  passed("a goal created over the protocol reaches the card");
  // P-183: through the HOOK, not the sentence -- the copy is not the contract.
  await page.waitForFunction(
    () => {
      const chip = document.querySelector('[data-testid="goal-progress"]');
      return Boolean(chip && /第 0\/3 步/.test(chip.textContent || ""));
    },
    { timeout: 20000 },
  );
  passed("the card shows 第 0/3 步 for a fresh plan");
  // goal.advance needs the id: an empty payload answers "not found" and the count
  // would silently stay at 0 (measured -- that is what this line used to do).
  const planId = withPlan.payload.goal.goal_id;
  const advanced = await callCore(host, port, token, "goal.advance", { goal_id: planId });
  assert.notEqual(advanced.type, "error", "goal.advance refused: " + JSON.stringify(advanced.payload));
  await page.waitForFunction(() => document.body.innerText.includes("第 1/3 步"), { timeout: 20000 });
  passed("a goal created elsewhere reaches the card, and its step count moves");
  for (let i = 0; i < 2; i += 1) {
    await callCore(host, port, token, "goal.advance", { goal_id: planId });
  }
  for (let i = 0; i < 2; i += 1) {
    await callCore(host, port, token, "goal.advance", { goal_id: planId });
  }
  // P-178: finishing the plan must NOT make the goal vanish. Core writes the terminal
  // status as "done" (kept for older clients) while the card used to read only
  // "completed"; both words are read now, and this waits for THIS goal's text.
  await page.waitForFunction(
    () => {
      const done = document.querySelector('[data-testid="goal-completed"]');
      return Boolean(done && (done.textContent || "").includes("给阳台做一份换盆计划"));
    },
    { timeout: 20000 },
  );
  passed("a finished plan moves to 最近做完 instead of vanishing");

  // 6) A goal can be put aside -- otherwise "目标" is a wish list.
  // The filter is on the TYPE PREFIX too: the proposal's title contains the
  // user's title as a substring ("一起把阳台的花都换一遍" contains "把阳台的花都换一遍"),
  // so a plain title filter would match two rows.
  const ownRow = page.locator(".goal-item", { hasText: "：把阳台的花都换一遍" });
  await ownRow.locator('[data-testid="goal-pause"]').click();
  await page.locator(".goal-item", { hasText: "已放一放" }).waitFor({ timeout: 20000 });
  passed("先放一放 puts the goal aside, and it stays visible with its state");

  // 7) Giving up on a goal asks WHY (P-62).
  //
  // Core refuses an abandoned goal without a reason (§4: a failure and an
  // abandonment both carry one -- "不能为了叙事假装完成"). And the goal must
  // STAY VISIBLE afterwards: a goal that was given up on, with the reason, is a
  // fact about us; a list that swallows it reads as "the app lost it".
  await ownRow.locator('[data-testid="goal-abandon"]').click();
  await page.locator('[data-testid="goal-abandon-reason"]').fill("花期过了，换盆太折腾");
  await page.locator('[data-testid="goal-abandon-submit"]').click();
  await page.locator('[data-testid="goal-abandoned"]').waitFor({ timeout: 20000 });
  const abandonedText = await page.locator('[data-testid="goal-abandoned"]').innerText();
  // P-181: 已放弃 carries the day it was given up, like 最近做完 does.
  if (!/（\d{2}-\d{2}）/.test(abandonedText)) {
    throw new Error('the 已放弃 line has no date: ' + abandonedText);
  }
  assert.ok(
    abandonedText.includes("把阳台的花都换一遍"),
    `the abandoned goal must stay visible: ${abandonedText}`,
  );
  assert.ok(
    abandonedText.includes("花期过了"),
    `the reason must travel with it: ${abandonedText}`,
  );
  passed("giving up on a goal asks why, and the goal stays visible with its reason");

  // 5) 为什么 explains it, with the goal in the answer.
  // The button belongs to a ROW: click the one on the adopted goal, not the
  // first one on screen (the user's own goal is listed above it).
  const adoptedRow = page.locator(".goal-item", { hasText: "一起把阳台的花都换一遍" });
  await adoptedRow.locator('[data-testid="goal-explain-row"]').click();
  const explanation = page.locator('[data-testid="goal-explanation"]');
  await explanation.waitFor({ timeout: 20000 });
  const explanationText = await explanation.innerText();
  assert.ok(explanationText.includes("一起把阳台的花都换一遍"), explanationText);
  passed("为什么 explains the goal she is on");

  // 7) 做完了 must not swallow the goal: it leaves the working list and shows up
  //    as 「最近做完」. (After the explain step, because completing it moves it out
  //    of the working list -- which is the point.)
  const adoptedRow2 = page.locator(".goal-item", { hasText: "：一起把阳台的花都换一遍" });
  await adoptedRow2.locator('[data-testid="goal-complete"]').click();
  // P-178: wait for THIS goal's text, not for the container. The container already
  // existed (an earlier plan in this journey finished), so waitFor resolved before the
  // refresh that carries the goal we just completed had landed.
  await page.waitForFunction(
    () => {
      const done = document.querySelector('[data-testid="goal-completed"]');
      return Boolean(done && (done.textContent || "").includes("一起把阳台的花都换一遍"));
    },
    { timeout: 20000 },
  );
  const doneText = await page.locator('[data-testid="goal-completed"]').innerText();
  // P-199: 做完了 is not just a line -- it opens a record of when and against what.
  await page.getByTestId("goal-done-open").first().click();
  const record = page.getByTestId("goal-done-record");
  await record.waitFor({ timeout: 20000 });
  const recordText = await record.innerText();
  if (!recordText.includes("做完于")) {
    throw new Error("the record must say when it finished: " + recordText);
  }
  if (!recordText.includes("条件")) {
    throw new Error("the record must say what the criterion was: " + recordText);
  }
  // Close it again: the record adds rows that later steps count, and a leak here
  // would make the cap assertion below read the wrong number (it did: 5 vs 3).
  await page.getByTestId("goal-done-open").first().click();
  await page.getByTestId("goal-done-record").waitFor({ state: "detached", timeout: 20000 });
  passed("a finished goal opens a record of when and against what");
  // P-180: 「最近做完」 now carries the day it finished. Without a stamp the line reads
  // as "recent" with nothing to measure it against.
  if (!/（\d{2}-\d{2}）/.test(doneText)) {
    throw new Error("the 最近做完 line has no date: " + doneText);
  }
  assert.ok(doneText.includes("一起把阳台的花都换一遍"), doneText);
  passed("做完了 moves the goal out of the working list and keeps a record of it");


  // P-182: the "+N more" branch of both finished lists, finally in a browser. Each
  // list caps at three; nothing above ever produced four, so that branch was only
  // ever pinned by a static test. Batch-create over the protocol and prove it.
  for (let i = 0; i < 4; i += 1) {
    const extra = await callCore(host, port, token, "goal.create", {
      title: "批量完成 " + (i + 1),
      kind: "project",
      owner: "user",
      steps: ["一步"],
    });
    assert.notEqual(extra.type, "error", "goal.create refused: " + JSON.stringify(extra.payload));
    await callCore(host, port, token, "goal.advance", {
      goal_id: extra.payload.goal.goal_id,
    });
  }
  await page.waitForFunction(
    () => {
      const row = document.querySelector('[data-testid="goal-completed"]');
      return Boolean(row && /等 \d+ 件/.test(row.textContent || ""));
    },
    { timeout: 20000 },
  );
  const completedDated = await page
    .locator('[data-testid="goal-completed"] .goal-done-day')
    .count();
  assert.equal(completedDated, 3, "the completed line must show exactly three goals");
  passed("最近做完 caps at three and says how many more there are");

  for (let i = 0; i < 3; i += 1) {
    const dropped = await callCore(host, port, token, "goal.create", {
      title: "批量放弃 " + (i + 1),
      kind: "project",
      owner: "user",
    });
    assert.notEqual(dropped.type, "error", "goal.create refused: " + JSON.stringify(dropped.payload));
    const closed = await callCore(host, port, token, "goal.status", {
      goal_id: dropped.payload.goal.goal_id,
      status: "abandoned",
      reason: "这一批只是为了证明截断",
    });
    assert.notEqual(closed.type, "error", "goal.status refused: " + JSON.stringify(closed.payload));
  }
  await page.waitForFunction(
    () => {
      const row = document.querySelector('[data-testid="goal-abandoned"]');
      return Boolean(row && /等 \d+ 件/.test(row.textContent || ""));
    },
    { timeout: 20000 },
  );
  const abandonedDated = await page
    .locator('[data-testid="goal-abandoned"] .goal-done-day')
    .count();
  assert.equal(abandonedDated, 3, "the abandoned line must show exactly three goals");
  passed("已放弃 caps at three and says how many more there are");

  assert.deepEqual(errors, []);
  passed("no browser runtime errors");
  await page.screenshot({ path: path.join(artifacts, "goal-card.png"), fullPage: true });
  writeFileSync(path.join(artifacts, "report.json"), JSON.stringify(report, null, 2));
  console.log("GOAL_UI_E2E_OK");
} catch (error) {
  if (page) {
    await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true });
    writeFileSync(path.join(artifacts, "failure.txt"), `${String(error)}
${errors.join("\n")}
${consoleLines.join("\n")}
${coreLines.join("").slice(-3000)}
${await page.locator("body").innerText()}`);
  }
  console.error("GOAL_UI_E2E_FAILED");
  console.error(String(error).slice(0, 3000));
  process.exit(1);
} finally {
  if (browser) await browser.close();
  for (const proc of processes) { proc.kill(); }
}
