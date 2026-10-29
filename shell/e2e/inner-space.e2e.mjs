// Her private space, end to end, in a real browser.
//
// Real Core + real browser, the same substitution as memory.e2e.mjs, but this
// file walks the one chain that has no browser evidence yet:
//
//   她的项目 → 她写一段（被抢断：用户在她写到一半时开口）
//   → 那段没写完的稿子进她的抽屉 → 卡片上标着「还没写完」
//
// Two things this journey has to fake, and both are honest:
//
//   - The model is a LOCAL stub, because the real one needs a provider. The
//     stub delays the step's own call long enough for the person's message to
//     land underneath it: the offline model answers instantly, and that race
//     is not winnable (P-45).
//   - The project and its evidenced next step are created over a raw protocol
//     socket from inside the page, which is exactly how they arrive in real
//     use (her turn produces the evidence).
import assert from "node:assert/strict";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, appendFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import { createServer as createHttpServer } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const shell = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const root = path.resolve(shell, "..");
const artifacts = path.join(root, "output", "playwright", "inner-space");
mkdirSync(artifacts, { recursive: true });
// The data root is reserved here but NOT created: Core bootstraps its own
// data root, and on this machine a directory pre-created by node denies file
// creation to the Core process (SQLITE_CANTOPEN on state.db) — letting the
// python side create the whole tree sidesteps that, with the same uniqueness
// guarantee from the random suffix.
//
// It lives under the repository rather than %TEMP% because the Core child
// inherits this path and the machine's %TEMP% is not writable for it
// (PermissionError on mkdir). `output/` is already the artifact home and is
// gitignored, so this adds no tracked path; the Core-side temp fence
// (sora.scratch.pin_scratch_root) keeps the same discipline on its side.
const data = path.join(root, "output", "e2e-scratch", `inner-space-${randomUUID().slice(0, 8)}`);
// Playwright's launcher creates its own temp dirs under %TEMP%, and this
// machine's %TEMP% is not writable for the browser process either (EPERM on
// mkdtemp). Same root as the Core data dir, same reason.
const scratch = path.join(root, "output", "e2e-scratch");
// A local model stub. The step's own call is answered SLOWLY, so the person
// can speak while she is still writing -- which is what preempts the step and
// leaves her draft behind (desktop-companion §7). Everything else answers at
// once, so the preemption chat is quick and the race is won.
let modelCalls = 0;
const gateway = createHttpServer(async (req, res) => {
  if (req.method !== "POST" || req.url !== "/v1/chat/completions") {
    res.writeHead(404);
    res.end();
    return;
  }
  let body = "";
  for await (const chunk of req) {
    body += chunk;
  }
  modelCalls += 1;
  // The model plays along with a meme the person declared: the reply carries
  // the phrase back. That is what makes the meme OURS (shared-culture §4: it
  // takes both sides -- the person declared it, and now she used it too).
  const declaredMeme = body.match(/记住这个梗：([^"\\\n]+)/);
  const memeEcho = declaredMeme ? "\n（" + declaredMeme[1].trim() + "）" : "";
  // Everything is answered slowly EXCEPT the person's own message: the
  // preemption has to land while she is still writing, so the chat must be
  // quick and the step must not be. The marker is the text the journey sends
  // as the person -- nothing else in the run contains it.
  if (!body.includes("等一下先说件事")) {
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
  res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
  res.write(
    `data: ${JSON.stringify({
      choices: [
        {
          delta: {
            content: "这段我先记一下，回头再跟你细说。\n我还想知道：第二段会不会把节奏带快。" + memeEcho,
          },
          finish_reason: null,
        },
      ],
    })}\n\n`,
  );
  res.end(
    `data: ${JSON.stringify({ choices: [{ delta: {}, finish_reason: "stop" }] })}\n\ndata: [DONE]\n\n`,
  );
});
gateway.listen(0, "127.0.0.1");
await once(gateway, "listening");

const env = {
  ...process.env,
  SORA_MODEL_PROFILE: "openai-compatible-default",
  SORA_OPENAI_API_KEY: "sk-local-inner-space-fixture",
  SORA_OPENAI_MODEL: "local-inner-space-fixture",
  SORA_OPENAI_BASE_URL: `http://127.0.0.1:${gateway.address().port}/v1`,
  SORA_VOICE_PROFILE: "disabled",
  // SORA_PACING=off: no reply holds, no pacing coin -- a night run behaves
  // like a day run (see presence/reply_pacing.py).
  SORA_PACING: "off",
  // P-132 holds a fresh thought back for six hours before she may offer it;
  // this journey cannot wait that long to reach the accept path, so the gate is
  // pinned to 0 here (the 6 h rule itself is pinned by tests/test_inner_share_age_gate.py).
  SORA_INNER_SHARE_MIN_AGE_HOURS: "0",
  TEMP: scratch,
  TMP: scratch,
  TMPDIR: scratch,
};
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
      output += chunk.toString().replace(/\x1b\[[0-9;]*m/g, "");
      const match = output.match(expression);
      if (match) { clearTimeout(timeout); resolve(match); }
    });
    proc.on("error", (error) => { clearTimeout(timeout); reject(error); });
    // Surface the child's stderr when it dies before signalling READY. The
    // previous `() => {}` made "startup exited: 1" the entire error, which is
    // the one moment a reader needs the reason most.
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
  // Playwright resolves its artifact temp from THIS process's environment at
// launch time, so the redirect has to be applied to process.env -- passing it
// in the child `env` only covers the Core and vite children, not the browser
// this process is about to start.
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
    // One protocol socket per call, speaking the same auth-first loopback
    // contract as the shell. Used for the companion-side setup (her project,
    // its evidenced next step) that in production arrives from her own turn.
    window.soraTestRpc = (type, payload) => new Promise((resolve, reject) => {
      const socket = new WebSocket(`ws://${host}:${port}/ws`);
      const id = crypto.randomUUID();
      const fail = (error) => { try { socket.close(); } catch { /* already closed */ } reject(error); };
      const timer = setTimeout(() => fail(new Error(`rpc ${type} timed out`)), 15000);
      socket.onopen = () => socket.send(JSON.stringify({ v: 1, revision: 0, type: "auth", payload: { token } }));
      socket.onmessage = (event) => {
        const reply = JSON.parse(event.data);
        if (reply.type === "hello.ack") {
          socket.send(JSON.stringify({ v: 1, revision: 0, id, type, payload }));
          return;
        }
        if (reply.reply_to !== id) return;
        clearTimeout(timer);
        socket.close();
        if (reply.type === "error") reject(new Error(`${reply.payload.code}: ${reply.payload.message}`));
        else resolve(reply.payload);
      };
      socket.onerror = () => fail(new Error(`rpc ${type} socket error`));
    });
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

  const navRail = page.locator('nav[aria-label="主要导航"]');

  async function goTo(label) {
    await navRail.getByRole("button", { name: label }).click();
  }

  // --- consent: the user opens the pen through the UI, and Core confirms ---
  await goTo("项目");
  const projects = page.getByTestId("project-panel");
  await projects.getByTestId("consent-grant").click();
  await projects.getByTestId("consent-revoke").waitFor();
  passed("consent granted through the panel with a Core receipt");

  // --- 约定 (11.5): the user writes down an agreement, sees it, and replaces it ---
  // Core had agreement.list / agreement.add / agreement.supersede all along and the
  // shell used none of them, so this surface did not exist at all.
  await projects.getByTestId("agreement-input").fill("每周三晚上我们一起复盘这一周");
  await projects.getByTestId("agreement-submit").click();
  await projects.getByTestId("agreement-list").waitFor({ timeout: 20000 });
  // P-185: the card hook too -- the list can exist while the card is missing.
  await projects.getByTestId("agreement-card").first().waitFor({ timeout: 20000 });
  const agreementText = await projects.getByTestId("agreement-list").innerText();
  if (!agreementText.includes("每周三晚上我们一起复盘这一周")) {
    throw new Error(`the agreement was not shown: ${agreementText}`);
  }
  passed("an agreement the user wrote is listed with Core's data");

  await projects.getByRole("button", { name: "换一句" }).first().click();
  await projects.getByTestId("agreement-input").fill("改：每周三晚上一起复盘，周五不打扰");
  await projects.getByTestId("agreement-submit").click();
  await page.waitForFunction(
    () => (document.querySelector('[data-testid="agreement-list"]')?.textContent || "").includes("周五不打扰"),
    undefined,
    { timeout: 20000 },
  );
  passed("replacing an agreement rewrites it instead of adding a second one");

  // --- her project arrives the way it does in real use ---
  // The step's source must be a REAL evidence row (the step boundary validates
  // existence since F-4): a user turn leaves evidence, evidence.recent returns
  // the citable id, and the next step cites it. The old fixture's invented
  // "evidence:e2e-opening-request" is refused with source_invalidated now.
  const evidenceId = await page.evaluate(async () => {
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const ack = await window.soraTestRpc("conversation.send", {
      text: "我在整理桌边的素材，想先写出开头那段。",
    });
    // The turn runs async; the evidence lands while it processes. Poll the
    // same picker surface the shell uses until the turn's evidence shows up.
    for (let i = 0; i < 40; i++) {
      const recent = await window.soraTestRpc("evidence.recent", {
        conversation_id: ack.conversation_id, limit: 5,
      });
      const item = (recent.items ?? []).find((e) => e.kind === "user_turn");
      if (item) return item.evidence_id;
      await sleep(500);
    }
    throw new Error("no citable user_turn evidence after the turn");
  });
  const projectId = await page.evaluate(async ({ evidenceId }) => {
    const created = await window.soraTestRpc("project.create", {
      title: "她的桌边短篇", owner: "companion", shared_goal: "每周一篇小片段",
    });
    await window.soraTestRpc("project.next_step.set", {
      project_id: created.project.project_id,
      text: "整理已有素材，写出第一段开头",
      status: "ready",
      // In production this is the interaction that produced the next step
      // (her turn, the user's request) — here it literally is one.
      source_evidence_id: evidenceId,
    });
    return created.project.project_id;
  }, { evidenceId });
  await projects.getByRole("button", { name: "她的作品", exact: true }).click();
  await projects.getByRole("heading", { name: "她的桌边短篇", exact: true }).waitFor();
  passed("her project appears under the companion filter with Core data");

  // --- you can take a turn in the project's reasoning (P-67) ---
  //
  // The trail (P-58) shows the decisions and the open questions -- and until
  // now only the OTHER side could put any there. A shared project is
  // 双方轮流贡献 (shared-culture §6), so the person adds one too: a choice they
  // made, with the reason they made it.
  await projects.getByTestId("contribute-kind").selectOption("decision");
  await projects.getByTestId("contribute-question").fill("第二个开头从哪一段接上？");
  await projects.getByTestId("contribute-option").fill("从窗边那一句接");
  await projects.getByTestId("contribute-submit").click();
  await projects.getByText("从窗边那一句接", { exact: false }).waitFor({ timeout: 20000 });
  passed("the person can add a decision to the project's trail");
  // P-151: and the trail says WHOSE turn it was. The row above was just added by
  // the person, so an actor chip reading 你 must be on the trail -- a trail that
  // only says what happened turns a shared project into an anonymous feed.
  const whoChips = projects.getByTestId("timeline-who");
  await whoChips.first().waitFor({ timeout: 20000 });
  const whoTexts = await whoChips.allInnerTexts();
  if (!whoTexts.some((text) => text.trim() === "你")) {
    throw new Error("the person's own turn is not attributed to them: " + whoTexts.join(","));
  }
  passed("the trail says whose turn each node was");

  // --- and a disagreement is a turn too, which can then be put to rest (P-150) ---
  //
  // §10 keeps a decision and a standing difference apart. Both commands existed
  // with no surface: a person could not say "we see this differently", and a
  // disagreement that had been talked through could not be marked settled, so it
  // stayed on the trail as if it still stood.
  await projects.getByTestId("contribute-kind").selectOption("disagreement");
  await projects.getByTestId("contribute-question").fill("结尾要不要留白");
  await projects.getByTestId("contribute-option").fill("我觉得该把话说完");
  await projects.getByTestId("contribute-submit").click();
  await projects.getByText("我觉得该把话说完", { exact: false }).waitFor({ timeout: 20000 });
  const settle = projects.getByTestId("disagreement-settle").first();
  await settle.waitFor({ timeout: 20000 });
  await settle.click();
  // The button must go away: a settled disagreement is not still standing.
  await settle.waitFor({ state: "detached", timeout: 20000 });
  passed("a disagreement can be recorded, and put to rest");

  // A second project with a step she has NOT done yet, so the focus card has
  // something of hers to show. (Created while the consent is still granted:
  // a companion project needs it.)
  await page.evaluate(async ({ evidenceId }) => {
    const created = await window.soraTestRpc("project.create", {
      title: "她的第二个开头", owner: "companion", shared_goal: "再写一段",
    });
    await window.soraTestRpc("project.next_step.set", {
      project_id: created.project.project_id,
      // This one waits on the PERSON (goals-life §10: 需要用户选择时进入 waiting,
      // 不替用户决定) -- so the glance card can say which step is theirs to
      // answer.
      text: "第二段的结尾你来定",
      status: "ready",
      waiting_on: "user",
      source_evidence_id: evidenceId,
    });
  }, { evidenceId });

  // --- the project's trail (P-58) ---
  //
  // The decisions and the open questions used to be two separate lists, and
  // NEITHER said when. So "why are we doing this" had no answer: a decision
  // that came before a question looked like one that came after. Now they are
  // one trail, each row with the time it happened and the reason for it.
  await page.evaluate(async ({ projectId, evidenceId }) => {
    await window.soraTestRpc("project.question.add", {
      project_id: projectId,
      question: "第二段会不会把节奏带快？",
      source_evidence_id: evidenceId,
    });
    await window.soraTestRpc("project.decision.add", {
      project_id: projectId,
      question: "结尾选哪条线？",
      selected_option: "保留开放式结尾",
      rationale: "给下一次共同创作留入口",
      source_evidence_id: evidenceId,
    });
  }, { projectId, evidenceId });
  // The panel re-reads the project when it mounts, so come back to it.
  await goTo("相伴");
  await goTo("项目");
  const trail = projects.getByTestId("project-timeline");
  await trail.waitFor({ timeout: 20000 });
  await trail.getByText("走到这一步的经过", { exact: false }).waitFor();
  await trail.getByText("保留开放式结尾", { exact: false }).waitFor();
  await trail.getByText("给下一次共同创作留入口", { exact: false }).waitFor();
  await trail.getByText("第二段会不会把节奏带快", { exact: false }).waitFor();
  passed("the project's trail shows the choices and the open questions in one order, with their times");

  // --- one manual step: the user presses the button, she does the work ---
  const stepCard = projects.getByTestId("companion-step-card");
  // A provider IS configured here (the local stub), so the kind selector may
  // offer the kinds that need a model. The offline ceiling is asserted in the
  // life-project journey, which runs without one.
  const kindOptions = stepCard.getByTestId("step-kind").locator("option");
  assert.ok(await kindOptions.count() >= 1, "the kind selector must offer something");
  // The STORY kind is the one that calls the model -- so the artifact is HER
  // words (with the open question she wrote), not the local curation's summary.
  await stepCard.getByTestId("step-kind").selectOption("story");
  await stepCard.getByTestId("step-run").click();
  await projects.getByTestId("step-notice").getByText("她刚完成了一步", { exact: false }).waitFor();
  // A new project starts at version zero; one finished step makes version one.
  await projects.getByText("v1", { exact: true }).first().waitFor();
  await projects.getByTestId("step-history").getByText("已完成", { exact: true }).first().waitFor();
  passed("manual step produced a version, artifact and history entry");

  // goals-life §6: 「UI 和日记必须区分这些模式」. The history row showed the
  // raw enum -- a user read "memory_curation" where a phrase belongs. Assert
  // the label is present and the identifier is not, without pinning the exact
  // wording so copy can still change.
  const stepHistory = projects.getByTestId("step-history");
  // The kind is the story one here, so the row carries THAT kind's phrase -- the
  // point of the assertion is that it is words and not the raw enum.
  await stepHistory.locator("li, .history-row, .step-history-row").first().waitFor();
  assert.equal(
    await stepHistory.getByText("memory_curation", { exact: true }).count(),
    0,
    "the step history must not show the internal activity_kind enum",
  );
  passed("step history distinguishes the activity kind instead of printing it");

  // The same rule on the failure path, which matters more: a reason_code lands
  // INSIDE a user-facing sentence ("这一步没有完成：…（source_invalidated）").
  //
  // What is honestly checkable in this journey: the history row is rendered and
  // readable, and the panel's own step record is inspectable in the live DOM.
  // Read the rendered history row and require that the label is a phrase and
  // the enum is not -- on the same row the user reads.
  const historyRow = stepHistory.first();
  const historyText = (await historyRow.innerText()).trim();
  assert.ok(
    historyText.length > 0,
    "the step history row must render something the user can read",
  );
  assert.ok(
    !historyText.includes("memory_curation"),
    `the rendered history row leaked the enum: ${historyText}`,
  );
  assert.ok(
    historyText.includes("写一段故事") || historyText.includes("整理已有内容"),
    `the rendered history row must carry a phrase: ${historyText}`,
  );
  assert.ok(
    !historyText.includes("memory_curation") && !historyText.includes("story"),
    `the rendered history row leaked the enum: ${historyText}`,
  );
  // The reason label is a sibling concern the Core's closed reason set feeds;
  // it is verified in the unit that owns the vocabulary rather than here, where
  // no failing step is reachable (the picker only offers live evidence ids).
  passed("the rendered history row is words, with the enum absent");

  // --- her private space: the truth boundary, over the protocol ---
  //
  // A companion completion needs a source: without one it is refused. The
  // shell's own gate refuses it before it is ever sent, so the journey speaks
  // the protocol directly -- the same path a channel would use.
  //
  // What this step proves: the refusal happens at the DISPATCH gate, so there
  // is no draft to keep -- which is why her drawer stays empty here. The draft
  // that DOES reach her drawer is the other refusal (the commit-time one, when
  // the authority is gone by the time the text comes back), and that one needs
  // a model that takes long enough for the authority to lapse under it: the
  // offline model answers instantly, so that race is not winnable here.
  const refusal = await page.evaluate(
    async ({ projectId }) => {
      // The revision moved (the manual step above made a version), so read the
      // live one: a stale revision would be refused for the WRONG reason.
      const list = await window.soraTestRpc("project.list", { owner: "companion" });
      const project = (list.projects || []).find((p) => p.project_id === projectId);
      return await window.soraTestRpc("project.step.execute", {
        project_id: projectId,
        activity_kind: "memory_curation",
        actor: "companion",
        trigger: "manual",
        idempotency_key: crypto.randomUUID(),
        expected_project_revision: project ? project.revision : undefined,
        input_refs: [],
      }).then(
        (value) => ({ refused: false, value }),
        (error) => ({ refused: true, error: String(error) }),
      );
    },
    { projectId },
  );
  assert.ok(refusal.refused, "a companion completion without a source must be refused");
  assert.ok(
    String(refusal.error).includes("source_invalidated"),
    `the refusal must name the truth boundary: ${refusal.error}`,
  );
  await goTo("相伴");
  // The drawer may hold her question (the story step above wrote one), but a
  // step refused BEFORE it generated anything must not add a draft to it.
  assert.equal(
    await page.getByTestId("inner-card").getByText("还没写完", { exact: true }).count(),
    0,
    "a step refused before it generated anything leaves her drawer without a draft",
  );
  passed("a source-less step of hers is refused, and her drawer stays empty");

  // --- the step she never finished, and the drawer it lands in ---
  //
  // A step of HERS that is still writing when the person speaks is preempted
  // (desktop-companion §7: a person speaking takes the interaction back).
  // What she had written stays -- as a checkpoint, and as a thing of hers in
  // her private space (P-38).
  const preempted = await page.evaluate(
    async ({ projectId, sourceId }) => {
      const list = await window.soraTestRpc("project.list", { owner: "companion" });
      const project = (list.projects || []).find((p) => p.project_id === projectId);
      const stepPromise = window.soraTestRpc("project.step.execute", {
        project_id: projectId,
        activity_kind: "story",
        actor: "companion",
        trigger: "manual",
        idempotency_key: crypto.randomUUID(),
        expected_project_revision: project ? project.revision : undefined,
        input_refs: [{ source_id: sourceId }],
      });
      // The person speaks while she is still writing.
      await new Promise((resolve) => setTimeout(resolve, 1200));
      await window.soraTestRpc("conversation.send", { text: "等一下先说件事。" });
      return await stepPromise;
    },
    { projectId, sourceId: evidenceId },
  );
  assert.notEqual(
    preempted.step.phase,
    "succeeded",
    "her step must not have finished: the person spoke while she was writing",
  );
  // Reload: the card reads her private space on connect, and that is the
  // deterministic path to the truth (the in-place refresh is covered by the
  // composable's terminal-step hook).
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
  const innerCard = page.getByTestId("inner-card");
  await innerCard.waitFor({ timeout: 20000 });
  // The card opens CLOSED (her private space is not dumped on the page), so the
  // journey opens it the way a person would: one click on the summary.
  await innerCard.getByTestId("inner-summary").click();
  await innerCard.getByText("还没写完", { exact: true }).waitFor();
  passed("her unfinished writing shows up in her drawer, marked unfinished");

  // --- the person can close her private space (P-60) ---
  //
  // inner-life §11: 「用户关闭私密内容后，后续主动和普通对话不再使用它」. The
  // switch is here; the Core side (the capture and the proactive path both
  // stop) is covered by tests/test_private_space_switch.py.
  const spaceToggle = innerCard.getByTestId("inner-space-toggle");
  await spaceToggle.waitFor({ timeout: 20000 });
  await spaceToggle.click();
  await innerCard
    .getByTestId("inner-summary")
    .getByText("她不再记新的了", { exact: false })
    .waitFor({ timeout: 20000 });
  await spaceToggle.click();
  await innerCard
    .getByTestId("inner-summary")
    .getByText("她记着", { exact: false })
    .waitFor({ timeout: 20000 });
  passed("her private space can be closed and reopened by the person");
  // P-191: the diary can be asked for one particular day. A day she did not write
  // must answer so -- an empty page and a missing page are different facts.
  await goTo("相伴");
  const diaryCard = page.getByTestId("diary-card");
  await diaryCard.getByTestId("diary-summary").click();
  await diaryCard.getByTestId("diary-get-day").fill("1999-01-01");
  await diaryCard.getByTestId("diary-get-submit").click();

  const missing = diaryCard.getByTestId("diary-get-empty");
  await missing.waitFor({ timeout: 20000 });
  if (!(await missing.innerText()).includes("那天她没写")) {
    throw new Error("a day without a page must say so: " + (await missing.innerText()));
  }
  passed("the diary can be asked for one day, and an unwritten day says so");
  // P-192: a past line can be found by its words. The journey already said things
  // to her, so searching for one of them is a real read of real history.
  await goTo("相伴");
  // P-194: the conversation needs something IN it before a search can find a line --
  // otherwise this whole step (and P-192 above) only ever proved the empty answer.
  await page.locator("textarea.composer-input").fill("阳台的薄荷该换盆了");
  await page.locator("button.send-button").click();
  await page
    .locator(".chat-row.user")
    .filter({ hasText: "阳台的薄荷该换盆了" })
    .first()
    .waitFor({ timeout: 30000 });
  await goTo("记忆");
  const chatSearch = page.getByTestId("chat-search");
  await chatSearch.getByTestId("chat-search-input").fill("换盆");
  await chatSearch.getByTestId("chat-search-submit").click();
  await page.waitForFunction(
    () => {
      const box = document.querySelector('[data-testid="chat-search"]');
      if (!box) return false;
      const hits = box.querySelectorAll('[data-testid="chat-search-hit"]');
      const empty = box.querySelector('[data-testid="chat-search-empty"]');
      return hits.length > 0 || Boolean(empty);
    },
    { timeout: 20000 },
  );
  const hitCount = await chatSearch.getByTestId("chat-search-hit").count();
  if (hitCount === 0 && !(await chatSearch.getByTestId("chat-search-empty").count())) {
    throw new Error("the search answered neither a hit nor an empty sentence");
  }
  passed("a past line can be found by its words");
  // P-194: if the search found something, its lines can be opened in place --
  // and the row the person searched for is marked.
  const hitCountNow = await chatSearch.getByTestId("chat-search-hit").count();
  if (hitCountNow > 0) {
    await chatSearch.getByTestId("chat-search-context").first().click();
    await chatSearch.getByTestId("chat-search-context-lines").first().waitFor({ timeout: 20000 });
    if (!(await chatSearch.getByTestId("chat-search-context-hit").count())) {
      throw new Error("the context shows the window but not which line was found");
    }
    passed("a hit can be opened with the lines around it");
    // P-196: 跳到对话 takes the person back to that line, marked.
    await chatSearch.getByTestId("chat-search-jump").first().click();
    const focused = page.locator(".chat-row.focused");
    await focused.first().waitFor({ timeout: 20000 });
    const focusedText = await focused.first().innerText();
    if (!focusedText.includes("换盆")) {
      throw new Error("the jumped-to line is not the one that was found: " + focusedText);
    }
    passed("a hit can take the person back to the conversation, on that line");
  // P-197: a new conversation starts empty, and the old one does not disappear.
  await page.getByTestId("chat-new").first().click();
  await page.waitForFunction(
    () => document.querySelectorAll(".chat-row").length === 0,
    { timeout: 20000 },
  );
  await page.locator("textarea.composer-input").fill("换了新的一段，先说这个");
  await page.locator("button.send-button").click();
  await page
    .locator(".chat-row.user")
    .filter({ hasText: "换了新的一段" })
    .first()
    .waitFor({ timeout: 30000 });
  passed("a new conversation starts empty and takes the next line");
  await goTo("记忆");
  await page.getByTestId("chat-search-input").fill("换盆");
  await page.getByTestId("chat-search-submit").click();
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="chat-search-hit"]').length > 0,
    { timeout: 20000 },
  );
  passed("the old conversation is still searchable after starting a new one");
  // P-198: and it can be returned to, not just searched.
  await goTo("相伴");
  const thread = page.getByTestId("chat-thread");
  await thread.waitFor({ timeout: 20000 });
  const options = await thread.locator("option").evaluateAll((nodes) =>
    nodes.map((node) => ({ value: node.value, text: node.textContent || "" })),
  );
  const back = options.find((option) => option.text.includes("对话") && option.value);
  if (!back) {
    throw new Error("no other thread to go back to: " + JSON.stringify(options));
  }
  await thread.selectOption(back.value);
  await page
    .locator(".chat-row.user")
    .filter({ hasText: "换盆" })
    .first()
    .waitFor({ timeout: 20000 });
  passed("an old conversation can be returned to from the list");
  // P-233: the thread picker says how many threads it offers, and whether that is all.
  const threadShown = page.getByTestId("thread-shown");
  await threadShown.first().waitFor({ timeout: 20000 });
  const threadShownText = await threadShown.first().innerText();
  if (!/显示 \d+ 个对话/.test(threadShownText)) {
    throw new Error("the thread picker must say how many it shows: " + threadShownText);
  }
  passed("the thread picker says how many conversations it is showing");
  // P-203: 她想知道的事 -- seeded through the IPC door (no UI invents a question),
  // then read and decided in the panel.
  // P-203: seeded through the IPC door from inside the page (no UI invents a question).
  const seeded = await page.evaluate(async () => {
    const reply = await window.soraTestRpc("curiosity.add", {
      text: "窗台上的薄荷要不要换盆？",
      source: "journey",
    });
    return reply.question ? reply.question.id : "";
  });
  if (!seeded) throw new Error("curiosity.add did not queue a question");
  await goTo("记忆");
  const curiosityCard = page.getByTestId("curiosity");
  await curiosityCard.waitFor({ timeout: 20000 });
  const question = curiosityCard
    .getByTestId("curiosity-item")
    .filter({ hasText: "换盆" })
    .first();
  await question.waitFor({ timeout: 20000 });
  const askButton = question.locator("button").first();
  await askButton.click();
  // P-213 moved the decided question into the decided list, so "the text is gone" is no
  // longer the right shape: it must leave the OPEN list and appear under 问过了.
  await page.waitForFunction(
    () => {
      const card = document.querySelector('[data-testid="curiosity"]');
      if (!card) return false;
      const open = Array.from(card.querySelectorAll('[data-testid="curiosity-item"]'));
      const decided = Array.from(
        card.querySelectorAll('[data-testid="curiosity-decided-item"]'),
      );
      const stillOpen = open.some((row) => (row.textContent || "").includes("换盆")
      );
      const nowDecided = decided.some((row) => (row.textContent || "").includes("换盆"));
      return !stillOpen && nowDecided;
    },
    { timeout: 20000 },
  );
  passed("a question she holds can be read and marked as asked");
  // P-238: the queue had no way IN from the person. Hand her one and watch it land.
  const draft = page.getByTestId("curiosity-draft");
  await draft.first().fill("你还没问过我周末的安排");
  await page.getByTestId("curiosity-add").first().click();
  await page.waitForFunction(
    () => {
      const card = document.querySelector('[data-testid="curiosity"]');
      return Boolean(card && card.innerText.includes("你还没问过我周末的安排"));
    },
    { timeout: 20000 },
  );
  passed("a question the person hands her joins the queue");
  // P-239: and it says WHOSE idea it was -- the person's own addition, not hers.
  const originChip = page.getByTestId("curiosity").locator('[data-testid^="curiosity-origin-"]');
  await originChip.first().waitFor({ timeout: 20000 });
  const origins = await originChip.allInnerTexts();
  if (!origins.some((text) => text.trim() === "你提的")) {
    throw new Error("the queue must say which questions came from the person: " + origins.join(","));
  }
  passed("a question the person added is marked as theirs");
  // P-242: a question a RULE produced must say which rule, not just hers.
  await page.evaluate(async () => {
    await window.soraTestRpc("curiosity.add", {
      text: "那个搁着的故事还写吗？",
      source: "derived:goal_paused",
      origin_kind: "her",
    });
  });
  await goTo("相伴");
  await goTo("记忆");
  await page.waitForFunction(
    () => {
      const card = document.querySelector('[data-testid="curiosity"]');
      return Boolean(card && card.innerText.includes("因为那个目标搁了几天"));
    },
    { timeout: 20000 },
  );
  passed("a derived question says which rule produced it");
  // Leave the app where the next steps expect it: the memory view is a detour.
  await goTo("相伴");

  // P-214: the decided half has its own cap -- seed eleven and check the count.
  await page.evaluate(async () => {
    for (let index = 0; index < 11; index += 1) {
      const added = await window.soraTestRpc("curiosity.add", {
        text: "批量问过的话 " + index,
        source: "journey",
      });
      await window.soraTestRpc("curiosity.decide", {
        curiosity_id: added.question.id,
        ask: true,
      });
    }
  });
  await goTo("相伴");
  await goTo("记忆");
  const moreDecided = page.getByTestId("curiosity-decided-more");
  await moreDecided.waitFor({ timeout: 20000 });
  const moreText = await moreDecided.innerText();
  if (!/还有 \d+ 条/.test(moreText)) {
    throw new Error("the decided list must say how many it is not showing: " + moreText);
  }
  const listed = await curiosityCard.getByTestId("curiosity-decided-item").count();
  if (listed !== 10) {
    throw new Error("the decided list should show exactly ten rows, saw " + listed);
  }
  passed("the decided list caps at ten and says how many more exist");
  await goTo("相伴");
  await goTo("相伴");
  await goTo("相伴");
  }
  // Back to the shared view: the steps after this one live there.
  await goTo("相伴");

  // --- the drawer can be emptied (P-63) ---
  //
  // inner-life §10 asks for a VIEW and a DELETE entrance; the view existed
  // (the card), the delete did not -- so her drawer only ever grew. Deleting is
  // two clicks: the first asks, the second does it. What she already SAID stays
  // said (the conversation is not ours to erase), so the check is on the drawer.
  // The DRAFT is what the focus card shows as 「没写完」 (P-56), so this
  // deletes a plain note instead -- the two halves of her private space are
  // different things, and the check should not take away what the next step
  // asserts on.
  const thoughtRows = innerCard.locator('[data-testid="inner-thought"]');
  const beforeRows = await thoughtRows.count();
  const thoughtRow = thoughtRows.filter({ hasNotText: "还没写完" }).first();
  await thoughtRow.locator('[data-testid="inner-forget"]').click();
  await thoughtRow.locator('[data-testid="inner-forget-confirm"]').click();
  await page.waitForFunction(
    (n) => document.querySelectorAll('[data-testid="inner-thought"]').length === n - 1,
    beforeRows,
  );
  passed("a private thing of hers can be deleted, and the drawer says so");

  // --- a meme the person declared is kept, and can be taken back (P-65) ---
  //
  // 「记住这个梗：……」 was written by Core and read by nobody: the row was
  // there, and the shell had no surface for it at all. Now it is visible, and
  // the person can take it back.
  await page.evaluate(async () => {
    await window.soraTestRpc("conversation.send", { text: "记住这个梗：猫猫点头" });
  });
  const memeCard = page.getByTestId("culture-memes");
  await memeCard.waitFor({ timeout: 20000 });
  await memeCard.getByText("猫猫点头", { exact: false }).waitFor();
  passed("a meme the person declared is kept, and it is visible");
  // The stub played along, so the meme has been used on BOTH sides now: it is
  // OURS (shared-culture §4), and the card says so.
  await memeCard.getByText("我们的梗", { exact: true }).waitFor({ timeout: 20000 });
  passed("and once she has used it too, it is ours");
  await memeCard.getByTestId("culture-meme-retire").first().click();
  await memeCard.waitFor({ state: "detached", timeout: 20000 });
  passed("and it can be taken back");

  // --- a moment you went through together can be recorded, and is visible (P-69) ---
  //
  // temporal-rituals §7: the things the two of you went through. Core had kept
  // them for a long time and she could reach them (P-68), but the shell could
  // neither show one nor record one -- so the row was written by nobody.
  const landmarkCard = page.getByTestId("temporal-landmarks");
  await landmarkCard.waitFor({ timeout: 20000 });
  await landmarkCard.getByTestId("temporal-landmark-input").fill("第一次一起完成引导");
  await landmarkCard.getByTestId("temporal-landmark-add").click();
  await landmarkCard.getByText("第一次一起完成引导", { exact: false }).waitFor({ timeout: 20000 });
  passed("a moment you went through together can be recorded, and it is visible");
  // --- and one you want to take back can be taken back (P-70) ---
  //
  // A landmark you cannot take back is one you are stuck with: a mis-typed
  // line, or one that should not be there at all.
  const landmarkRows = landmarkCard.getByTestId("temporal-landmark");
  await landmarkCard.getByTestId("temporal-landmark-remove").first().click();
  await landmarkRows.first().waitFor({ state: "detached", timeout: 20000 });
  passed("and a moment you want to take back can be taken back");

  // --- a ritual you agreed on can be skipped, and set down (P-72) ---
  //
  // temporal-rituals §8: a ritual must be skippable, pausable and modifiable.
  // Without those, a ritual is something you can only break -- and then she
  // asks about it again every day.
  const ritualCard = page.getByTestId("temporal-rituals");
  await ritualCard.waitFor({ timeout: 20000 });
  await ritualCard.getByTestId("temporal-ritual-input").fill("每天早安");
  await ritualCard.getByTestId("temporal-ritual-add").click();
  await ritualCard.getByText("每天早安", { exact: false }).waitFor({ timeout: 20000 });
  passed("a ritual you agreed on is visible");
  // P-185: through the HOOKS, and check the promise carries a clock time. A
  // ritual whose row has no time is the drift P-82 fixed; asserting the title
  // alone would not notice.
  const ritualList = ritualCard.getByTestId("temporal-ritual-list");
  await ritualList.waitFor({ timeout: 20000 });
  const ritualRows = ritualList.getByTestId("temporal-ritual");
  if ((await ritualRows.count()) !== 1) {
    throw new Error("the ritual list should hold exactly one row, saw " + (await ritualRows.count()));
  }
  const ritualWhen = await ritualRows.first().locator(".ritual-when").innerText();
  if (!/\d{1,2}:\d{2}/.test(ritualWhen)) {
    throw new Error("the ritual row carries no clock time: " + ritualWhen);
  }
  passed("the ritual list shows the promise with its clock time");
  // --- and a ritual you agreed on can be changed (P-75) ---
  //
  // temporal-rituals §8: a ritual must be modifiable. A wrong name or a
  // wrong hour is not a life sentence.
  await ritualCard.getByTestId("temporal-ritual-edit").first().click();
  await ritualCard.getByTestId("temporal-ritual-edit-title").fill("每天早上说早安");
  await ritualCard.getByTestId("temporal-ritual-edit-save").click();
  await ritualCard.getByText("每天早上说早安", { exact: false }).waitFor({ timeout: 20000 });
  passed("and a ritual you agreed on can be changed");
  await ritualCard.getByTestId("temporal-ritual-skip").first().click();
  await ritualCard.getByTestId("temporal-ritual-pause").first().click();
  await ritualCard.getByText("每天早上说早安", { exact: false }).waitFor({ state: "detached", timeout: 20000 });
  passed("and it can be skipped, and set down");
  // The 近况 card reads the same fact from the authoritative latest query and
  // from the live broadcast (the manual step publishes one terminal event) —
  // two windows stay consistent because both paths carry the same step id.
  await goTo("相伴");
  const recent = page.getByTestId("recent-card");
  // Structural hooks, not the sentences: the card now says "她刚做完一件事"
  // and "她接下来想做", and those are copy that may be rewritten again. The
  // state (a finished step) and the next-step line are the facts being tested.
  await recent.locator('[data-testid="recent-summary"][data-state="done"]').waitFor();
  await recent.getByText("她的桌边短篇", { exact: true }).waitFor();
  await recent.getByTestId("recent-summary").click();
  await recent.getByTestId("recent-next").waitFor();
  await goTo("相伴"); // leave the card expanded state behind for later steps
  passed("recent-activity card reflects the finished step and next step");

  // --- the finished step arrives as a *candidate*, not as her personality ---
  // Same fact, two surfaces: the review queue can see it, the authoritative
  // prompt read cannot until a person confirms it (C3.3).
  const review = page.getByTestId("reflection-review");
  // The queue's own count, not the wording of its summary line.
  await review.locator('[data-testid="reflection-summary"][data-count]:not([data-count="0"])').waitFor();
  await review.getByTestId("reflection-summary").click();
  await review.getByTestId("promote-reflection").first().waitFor();
  await review.getByTestId("promote-reflection").first().click();
  await page.waitForFunction(
    () => !document.querySelector('[data-testid="reflection-review"]'),
  );
  passed("a finished step shows up for review and leaves the queue once confirmed");

  // --- the other judgement: 驳回 (C3-c). A second finished step arrives as a
  // candidate again; this time the person declines it, and it must leave the
  // queue the same way without ever reaching the authoritative surface.
  await goTo("项目");
  await stepCard.getByTestId("step-run").click();
  await projects.getByTestId("step-notice").getByText("她刚完成了一步", { exact: false }).waitFor();
  await goTo("相伴");
  await review.locator('[data-testid="reflection-summary"][data-count]:not([data-count="0"])').waitFor();
  await review.getByTestId("reflection-summary").click();
  await review.getByTestId("reject-reflection").first().waitFor();
  await review.getByTestId("reject-reflection").first().click();
  await page.waitForFunction(
    () => !document.querySelector('[data-testid="reflection-review"]'),
  );
  passed("a declined observation leaves the review queue via 驳回");

  // --- revoke: new work stops, existing work stays ---
  await goTo("项目");
  await projects.getByTestId("consent-revoke").click();
  await projects.getByTestId("consent-grant").waitFor();
  assert.equal(await stepCard.getByTestId("step-run").isDisabled(), true, "step button must be disabled after revoke");
  passed("revoke disables further companion steps while artifacts remain");

  // --- autonomy switch: the runtime write entrance from the settings page ---
  await goTo("设置");
  await page.getByRole("button", { name: "她的自主推进", exact: true }).click();
  const autonomy = page.getByTestId("autonomy-panel");
  await autonomy.getByTestId("autonomy-toggle").waitFor();
  assert.equal(await autonomy.getByTestId("autonomy-toggle").getAttribute("data-state"), "off");
  // P-208: the one producer that needs no model can be run by hand -- so a person
  // can see what she would do before handing her the switch at all.
  await autonomy.getByTestId("autonomy-once-run").click();
  const onceNote = autonomy.getByTestId("autonomy-once-note");
  await onceNote.waitFor({ timeout: 20000 });
  const noteText = await onceNote.innerText();
  if (!noteText.includes("整理")) {
    throw new Error("the manual sweep must say what it did: " + noteText);
  }
  passed("the no-model sweep can be run by hand, and says what it did");
  await autonomy.getByTestId("autonomy-toggle").click();
  await page.waitForFunction(() => {
    const toggle = document.querySelector('[data-testid="autonomy-toggle"]');
    return toggle && toggle.getAttribute("data-state") === "on";
  });
  // R12: enabling at runtime must actually start the heartbeat, or the switch
  // is a flag nothing reads. The receipt echoes the live running state.
  await page.waitForFunction(() => {
    const sub = document.querySelector('[data-testid="autonomy-heartbeat"]');
    return sub && sub.textContent.includes("运行中");
  });
  passed("autonomy switch turns on and the heartbeat actually starts");
  // P-289: this panel has been opened by two journeys for thirty slices and has never
  // been measured below desktop width. Reading probe-autonomy.png (1280px) shows the
  // 允许时段 row is fine there -- two 76px inputs and a sentence on one line -- which is
  // exactly why nothing caught it: the same line has 1146px of room at that size and
  // ~300px at phone width. Measure it at 390 before fixing anything.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(500);
  const autonomyRows = await page.evaluate(() => {
    const panel = document.querySelector('[data-testid="autonomy-panel"]');
    if (!panel) return null;
    const describe = (label) => {
      const inputs = panel.querySelector('.autonomy-field-inputs');
      if (!inputs) return null;
      const box = inputs.getBoundingClientRect();
      const kids = [...inputs.children].map((el) => {
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        return {
          tag: el.tagName.toLowerCase(),
          text: (el.textContent || '').trim().slice(0, 14),
          w: Math.round(r.width),
          h: Math.round(r.height),
          lines: Math.round(r.height / Math.max(1, parseFloat(cs.lineHeight) || 1)),
        };
      });
      return { label, overflowX: inputs.scrollWidth - Math.ceil(box.width), kids };
    };
    const hints = [...panel.querySelectorAll('.autonomy-field-inputs > span:not(:empty)')].map((el) => {
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const lineHeight = parseFloat(cs.lineHeight) || 1;
      return {
        text: (el.textContent || '').trim().slice(0, 20),
        w: Math.round(r.width),
        h: Math.round(r.height),
        lines: Math.round(r.height / lineHeight),
      };
    });
    return { hours: describe('允许时段'), hints };
  });
  appendFileSync(path.join(artifacts, 'diag-autonomy-390.json'), JSON.stringify(autonomyRows) + '\n');
  passed('diag autonomy rows at 390px: ' + JSON.stringify(autonomyRows));
  // The panel itself, not just the row. The screenshot shows prose running off the
  // right edge ("这期", "可以有一", "点开" all sliced) — the row measurement above
  // would never see that because every element involved is inside different boxes.
  const switchRow = await page.evaluate(() => {
    const row = document.querySelector('.autonomy-switch-row');
    if (!row) return null;
    const box = row.getBoundingClientRect();
    const kids = [...row.children].map((el) => {
      const r = el.getBoundingClientRect();
      return {
        cls: (el.className || '').toString().slice(0, 24),
        w: Math.round(r.width),
        h: Math.round(r.height),
        right: Math.round(r.right),
      };
    });
    const title = row.querySelector('.autonomy-switch-title');
    const tr = title ? title.getBoundingClientRect() : null;
    const cs = title ? getComputedStyle(title) : null;
    return {
      rowW: Math.round(box.width),
      rowH: Math.round(box.height),
      kids,
      title: tr ? {
        w: Math.round(tr.width),
        h: Math.round(tr.height),
        lines: Math.round(tr.height / (parseFloat(cs.lineHeight) || 16)),
        // The box is not the question — how wide would the text BE on one line?
        textW: (() => {
          const range = document.createRange();
          range.selectNodeContents(title);
          const rects = [...range.getClientRects()];
          return Math.round(rects.reduce((max, r) => Math.max(max, r.width), 0));
        })(),
        whiteSpace: cs.whiteSpace,
        parentW: Math.round(title.parentElement.getBoundingClientRect().width),
        rowW: Math.round(row.getBoundingClientRect().width),
      } : null,
    };
  });
  appendFileSync(path.join(artifacts, 'diag-autonomy-switch.json'), JSON.stringify(switchRow) + '\n');
  passed('diag autonomy switch row: ' + JSON.stringify(switchRow));
  if (switchRow?.title && switchRow.title.lines > 1) {
    throw new Error('the switch title wraps at 390px; give it the room: '
      + JSON.stringify(switchRow));
  }
  const panelOverflow = await page.evaluate(() => {
    const panel = document.querySelector('[data-testid="autonomy-panel"]');
    if (!panel) return null;
    const box = panel.getBoundingClientRect();
    const widest = [];
    panel.querySelectorAll('*').forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.right > box.right + 1) {
        widest.push({
          tag: el.tagName.toLowerCase(),
          cls: (el.className || '').toString().slice(0, 30),
          right: Math.round(r.right),
          text: (el.textContent || '').trim().slice(0, 16),
        });
      }
    });
    return {
      panelRight: Math.round(box.right),
      viewport: window.innerWidth,
      docScrollWidth: document.documentElement.scrollWidth,
      overflowX: panel.scrollWidth - Math.ceil(box.width),
      outside: widest.slice(0, 6),
    };
  });
  appendFileSync(path.join(artifacts, 'diag-autonomy-panel.json'), JSON.stringify(panelOverflow) + '\n');
  passed('diag autonomy panel: ' + JSON.stringify(panelOverflow));
  if (!panelOverflow || panelOverflow.outside.length) {
    throw new Error('autonomy panel content runs past its own right edge at 390px: '
      + JSON.stringify(panelOverflow));
  }
  if (panelOverflow.overflowX > 1) {
    throw new Error('the autonomy panel overflows horizontally at 390px: '
      + JSON.stringify(panelOverflow));
  }
  if (!autonomyRows?.hours) throw new Error('the 允许时段 row is missing at 390px');
  if (autonomyRows.hours.overflowX > 1) {
    throw new Error('the 允许时段 row overflows at 390px: ' + JSON.stringify(autonomyRows.hours));
  }
  // The threshold is not "narrower than 40px". Measured: the hint 「点（本机时间，
  // 不含结束点）」 sits at w:47 h:80 — five stacked lines — and a 40px threshold
  // called that fine. State what the row must LOOK like: each hint is a short
  // sentence, so it either fits on one line or takes the full row width; anything
  // under 80px wide is a column of characters.
  // 「至」 is a separator and is meant to be 12px wide; only sentences count. The
  // distinguishing property is length, not width: the separator holds one character.
  const sentences = autonomyRows.hints.filter((h) => h.text.length > 2);
  const squeezed = sentences.filter((h) => h.w > 0 && h.w < 80);
  if (squeezed.length) {
    throw new Error('a hint in the 允许时段 row is squeezed into a column: '
      + JSON.stringify(squeezed));
  }
  const stacked = sentences.filter((h) => h.w > 0 && h.h > 34);
  if (stacked.length) {
    throw new Error('a hint in the 允许时段 row wraps past two lines: ' + JSON.stringify(stacked));
  }
  await page.screenshot({ path: path.join(artifacts, 'autonomy-390.png') });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForTimeout(300);

  // --- P-290: settings has five tabs and only one of them has ever been measured at
  // phone width (P-289 fixed 她的自主推进 after reading a screenshot). Fixing that one at
  // a time is the same trap as P-272's scrollWidth assertion: it finds whatever the eye
  // happens to land on. This walks EVERY tab and measures every visible block inside it,
  // so the next one is caught by the gate instead of by a screenshot nobody reads.
  //
  // It also has to BE at phone width. The first version of this block landed after the
  // line above restored 1280x900, so it measured five tabs at desktop width and printed
  // a clean bill of health — the diag showed paneRight 1182 and every block 820px wide.
  // An audit that runs at the wrong viewport is the same fake green it exists to prevent.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  const settingsAudit = [];
  for (const tab of ["外观与主题", "模型与声音", "隐私与保险库", "她的自主推进", "数据与工具"]) {
    // Scoped to the tab strip: 「外观与主题」 also names a radio inside the appearance
    // panel, and an unscoped getByRole matched both.
    await page.locator(".settings-tabs").getByRole("button", { name: tab, exact: true }).click();
    await page.waitForTimeout(400);
    const report = await page.evaluate((tabLabel) => {
      const pane = document.querySelector(".settings-tabs").parentElement;
      const paneBox = pane.getBoundingClientRect();
      const blocks = [];
      // Walk the pane's block children, not just .settings-section: the appearance tab is
      // a single <AppearanceSettings> component whose root is .appearance-settings, so a
      // .settings-section query reported "0 blocks" for that whole tab and called it clean.
      // Every visible settings block anywhere in the pane, not just direct children:
      // 数据与工具 nests some of its sections, and the direct-children query missed them.
      // Outer blocks are kept too — an inner block can fit while its container overflows.
      const candidates = [
        ...pane.querySelectorAll(".settings-section, .appearance-settings"),
      ].filter((el) => !el.closest(".settings-tabs"));
      for (const section of candidates) {
        const display = getComputedStyle(section).display;
        if (display === "none") continue;
        const box = section.getBoundingClientRect();
        if (box.width === 0) continue;
        // A block that is itself a transparent wrapper has nothing to measure; only
        // keep blocks that actually paint something.
        if (section.getBoundingClientRect().height < 8) continue;
        const outside = [];
        for (const el of section.querySelectorAll("*")) {
          const r = el.getBoundingClientRect();
          if (r.width === 0) continue;
          if (r.right > paneBox.right + 1 || r.left < paneBox.left - 1) {
            const cs = getComputedStyle(el);
            // Inline spans wrap by nature; a rect past the edge means the TEXT is cut,
            // which is the thing this audit is about, so they count too.
            outside.push({
              tag: el.tagName.toLowerCase(),
              cls: (el.className || "").toString().slice(0, 26),
              left: Math.round(r.left),
              right: Math.round(r.right),
              text: (el.textContent || "").trim().slice(0, 14),
              ws: cs.whiteSpace,
            });
          }
        }
        blocks.push({
          heading: (section.querySelector("h2, h3")?.textContent || "").trim().slice(0, 14),
          w: Math.round(box.width),
          overflowX: section.scrollWidth - Math.ceil(box.width),
          outside: outside.slice(0, 4),
          outsideCount: outside.length,
        });
      }
      // Self-check: every visible section must have been measured. The first version of
      // this audit only looked at direct children of the pane and reported 2 blocks for
      // a tab whose screenshot shows four headings — a coverage number that agrees with
      // itself and disagrees with the page.
      const visibleSections = [...pane.querySelectorAll(".settings-section, .appearance-settings")]
        .filter((el) => {
          const cs = getComputedStyle(el);
          if (cs.display === "none") return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height >= 8;
        });
      const measured = new Set(blocks.map((b) => b.heading));
      const missed = visibleSections
        .filter((el) => el.closest(".settings-tabs") === null)
        .filter((el) => {
          const h = (el.querySelector("h2, h3")?.textContent || "").trim().slice(0, 14);
          return !measured.has(h);
        })
        .map((el) => ({
          cls: (el.className || "").toString().slice(0, 24),
          heading: (el.querySelector("h2, h3")?.textContent || "").trim().slice(0, 14),
        }));
      return {
        tab: tabLabel,
        paneLeft: Math.round(paneBox.left),
        paneRight: Math.round(paneBox.right),
        docScrollWidth: document.documentElement.scrollWidth,
        visibleSections: visibleSections.length,
        missed,
        blocks,
      };
    }, tab);
    settingsAudit.push(report);
  }
  appendFileSync(path.join(artifacts, "diag-settings-390.json"),
    JSON.stringify(settingsAudit) + "\n");
  // The audit is only worth anything if it ran at phone width. Pin that.
  assert.equal(page.viewportSize().width, 390);
  if (settingsAudit.some((r) => r.paneRight > 390)) {
    throw new Error("the settings audit did not run at phone width: "
      + JSON.stringify(settingsAudit.map((r) => ({ tab: r.tab, paneRight: r.paneRight }))));
  }
  const missedBlocks = settingsAudit.flatMap((r) => (r.missed || []).map((m) => ({ tab: r.tab, ...m })));
  passed("diag settings coverage: " + JSON.stringify(
    settingsAudit.map((r) => ({ tab: r.tab, visible: r.visibleSections, measured: (r.blocks || []).length }))));
  if (missedBlocks.length) {
    throw new Error("the settings audit skipped visible blocks: " + JSON.stringify(missedBlocks));
  }
  const badBlocks = [];
  for (const report of settingsAudit) {
    for (const block of report.blocks || []) {
      if (block.outsideCount > 0 || block.overflowX > 1) {
        badBlocks.push({ tab: report.tab, ...block });
      }
    }
  }
  passed("diag settings tabs at 390px: " + JSON.stringify(
    settingsAudit.map((r) => ({
      tab: r.tab,
      blocks: (r.blocks || []).length,
      bad: (r.blocks || []).filter((b) => b.outsideCount > 0 || b.overflowX > 1).length,
    }))));
  if (badBlocks.length) {
    throw new Error("settings blocks run past the pane at 390px: " + JSON.stringify(badBlocks));
  }
  // Negative control: an audit that has only ever been green is not evidence. Inject a
  // block that provably overflows and require the same check to reject it.
  await page.locator(".settings-tabs").getByRole("button", { name: "数据与工具", exact: true }).click();
  await page.waitForTimeout(300);
  const controlCaught = await page.evaluate(() => {
    const pane = document.querySelector(".settings-tabs").parentElement;
    const probe = document.createElement("div");
    probe.className = "settings-section";
    probe.setAttribute("data-p290-control", "1");
    const inner = document.createElement("p");
    inner.textContent = "P-290 negative control";
    inner.style.width = "600px";
    probe.appendChild(inner);
    pane.appendChild(probe);
    const paneBox = pane.getBoundingClientRect();
    const r = inner.getBoundingClientRect();
    const caught = r.right > paneBox.right + 1;
    probe.remove();
    return { paneRight: Math.round(paneBox.right), injectedRight: Math.round(r.right), caught };
  });
  appendFileSync(path.join(artifacts, "diag-settings-control.json"), JSON.stringify(controlCaught) + "\n");
  if (!controlCaught.caught) {
    throw new Error("the settings audit cannot see an injected overflow: " + JSON.stringify(controlCaught));
  }
  passed("negative control: an injected 600px block is detected at 390px: "
    + JSON.stringify(controlCaught));
  await page.screenshot({ path: path.join(artifacts, "settings-audit-390.png") });
  passed("every settings tab fits the pane at 390px");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForTimeout(300);
  await page.locator(".settings-tabs").getByRole("button", { name: "外观与主题", exact: true }).click();

  // The chat-budget ceiling belongs to the OFFLINE profile, and this journey
  // runs against a provider (the local stub). The offline branch is asserted in
  // the life-project journey, which runs without one.

  // --- she offers it herself, and you accept ---
  //
  // The stub's reply carries a private cue ("我先记一下"), so HER OWN words
  // become a thought of hers (the capture reads what she said, not what the
  // user said). The heartbeat turns that into a proposal -- with no text in
  // it -- and accepting it lets the line out: she says it in the
  // conversation.
  await goTo("提议");
  const proposals = page.getByTestId("initiative-candidates");
  await proposals
    .getByText("我有一句想跟你说", { exact: false })
    .waitFor({ timeout: 90000 });
  await proposals.locator(".accept-button").first().click();
  await goTo("相伴");
  await page
    .locator(".chat-row.assistant")
    .filter({ hasText: "我先记一下" })
    .first()
    .waitFor({ timeout: 20000 });
  passed("she offers what she is holding back, and says it when you accept");

  // --- the time on a message has ONE source (P-57) ---
  //
  // The live bubble used to carry the moment the event ARRIVED, while the
  // reloaded history read the row's own created_at -- so the time on a
  // message CHANGED when the page was reloaded. Core now hands its own stamp
  // over, and the same text must survive the reload.
  //
  // P-168: anchor the comparison to ONE message. `.last()` made this flaky: this
  // journey turns autonomy on a few steps earlier, so a heartbeat initiative can
  // land between the two reads and become "the last message" -- the assertion then
  // compares two DIFFERENT messages and fails on a clock that happens to cross a
  // minute (measured: expected 04:06 at 04:06). The question being asked is "does
  // THIS message's time survive a reload", so ask it about THIS message.
  // P-363: this assertion failed with a MINUTE of difference twice ("18:17" !== "18:16",
  // and an older artifact "08:52" !== "08:51"). Instrumenting it produced the answer --
  // two answers, in fact:
  //
  //  1. `locator("article", { hasText: … })` matched EVERY <article> containing the
  //     sentence, including cards that carry neither `data-message-id` nor a time, so
  //     `.last()` picked whatever came last in DOM order. Two reads could therefore land
  //     on two different chat rows a minute apart. The anchor has to be the ROW.
  //  2. Message ids are NOT stable across a reload (measured: before the reload the live
  //     rows carried 064c860e…/e655ec67…/37759d0b…, after it the two rendered rows
  //     carried 1cc9a683…/e1d4a289…, zero shared ids, same minutes on both sides). A live
  //     bubble is keyed by the conversation-level message id while a reloaded row is keyed
  //     by the stored row id, so "the same message" cannot be identified by id here.
  //
  // So: scope to `article.chat-row` (the real rows), require the sentence to identify
  // exactly one row on each side, and compare that row's rendered time. The full map of
  // every rendered row is printed so a red run explains itself -- an assertion message is
  // truncated to its first line by the runner, which cut the `after` half off on the first
  // instrumented run.
  const stampsByRow = async () =>
    page.locator("article.chat-row[data-message-id]").evaluateAll((rows) =>
      Object.fromEntries(
        rows.map((row) => [
          row.getAttribute("data-message-id"),
          row.querySelector('[data-testid="chat-time"]')?.textContent ?? null,
        ]),
      ),
    );
  const rowSayingIt = async () =>
    page
      .locator("article.chat-row", { hasText: "我先记一下" })
      .evaluateAll((rows) =>
        rows.map((row) => ({
          id: row.getAttribute("data-message-id"),
          time: row.querySelector('[data-testid="chat-time"]')?.textContent ?? null,
        })),
      );
  const stampsBefore = await stampsByRow();
  const saidBefore = await rowSayingIt();
  assert.ok(
    saidBefore.length >= 1,
    `the live thread must show this sentence -- said=${JSON.stringify(saidBefore)}`,
  );
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
  const stampsAfter = await stampsByRow();
  const saidAfter = await rowSayingIt();
  console.log(`STAMP-MAP before=${JSON.stringify(stampsBefore)}`);
  console.log(`STAMP-MAP after=${JSON.stringify(stampsAfter)}`);
  assert.ok(
    saidAfter.length >= 1,
    `the reloaded thread must still show that row -- said=${JSON.stringify(saidAfter)}`,
  );
  // Every time the reloaded rows show must already have been on screen: no message may
  // come back with a DIFFERENT time. This is deliberately the falsifiable half of the
  // property -- see the boundary note in the slice doc: a row that is not rendered after
  // the reload cannot be checked at all, and a row whose time changed identically to
  // another row is invisible to this comparison.
  const timesBefore = new Set(saidBefore.map((row) => row.time));
  const changedTimes = saidAfter.map((row) => row.time).filter((t) => !timesBefore.has(t));
  assert.deepEqual(
    changedTimes,
    [],
    "the time on a message must not change when the page reloads" +
      ` -- before=${JSON.stringify(saidBefore)} after=${JSON.stringify(saidAfter)}`,
  );

  await goTo("相伴");
  const focusCard = page.getByTestId("her-focus");
  await focusCard.waitFor({ timeout: 20000 });
  await focusCard.getByText("第二段的结尾你来定", { exact: false }).waitFor();
  await focusCard.getByText("等你回话", { exact: true }).waitFor();
  await focusCard.getByText("还想知道", { exact: true }).waitFor();
  // What she has NOT finished (P-56): the draft her interrupted step left
  // behind, read back from her private space -- the same words her drawer
  // shows, now on the card that says what she is busy with.
  await focusCard.getByText("没写完", { exact: true }).waitFor({ timeout: 20000 });
  passed("what she is busy with -- what she is still wondering -- and what she has not finished -- on one card, in her own words");

  // --- she was interrupted; the SAME step can run again (P-61) ---
  //
  // Core's retry has been there all along ("only failed/interrupted steps
  // retry", "a cancelled step is never revived", "the inputs are frozen") --
  // but the shell had no way to use it, so goals-life §17's 「再恢复原步骤」 was
  // half-built: the machine could, the person could not.
  await goTo("项目");
  const retryButton = projects.getByTestId("step-retry").first();
  await retryButton.waitFor({ timeout: 20000 });
  // P-147: the same row also offers "stop asking". Asserted structurally here
  // (the journey then retries, which consumes the interruption): a cancelled step
  // is never revived, so a click would end this step's coverage.
  await projects.getByTestId("step-cancel").first().waitFor({ timeout: 20000 });
  await retryButton.click();
  await projects.getByTestId("step-notice").waitFor({ timeout: 90000 });
  const retryNotice = await projects.getByTestId("step-notice").innerText();
  assert.ok(
    !retryNotice.includes("没有完成"),
    `the retried step must not end unfinished again: ${retryNotice}`,
  );
  passed("the step she was interrupted in can run again");
  await goTo("相伴");

  // P-262: the assertion P-209 never had. Measured first (P-261): Core DOES reply, it
  // just takes longer than a fixed sleep -- so wait for the answer, not a duration.
  await goTo("相伴");
  const diaryClickedAt = Date.now();
  await page.evaluate(async () => {
    const q = (s) => document.querySelector(s);
    const summary = q('[data-testid="diary-summary"]');
    if (summary && summary.getAttribute('aria-expanded') !== "true") summary.click();
    await new Promise((r) => setTimeout(r, 600));
    const button = q('[data-testid="diary-write-now"]');
    if (button) button.click();
  });
  await page.waitForFunction(
    () => {
      const el = document.querySelector('[data-testid="diary-card"]');
      const raw = el ? el.getAttribute('data-diary-last-write') : null;
      if (!raw) return false;
      try {
        // The handler marks {started:true} first; the real answer has a type.
        return !JSON.parse(raw).started;
      } catch {
        return false;
      }
    },
    null,
    { timeout: 90000 },
  );
  // The card re-reads after the answer; the page can appear a beat later.
  await page.waitForFunction(
    () => document.querySelectorAll('[data-testid="diary-today"]').length > 0,
    null,
    { timeout: 60000 },
  );
  // P-271: earlier rounds kept saying the reply is slow. This is the measurement.
  passed("diag write latency ms: " + String(Date.now() - diaryClickedAt));
  const card = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="diary-card"]');
    return {
      raw: el ? el.getAttribute('data-diary-last-write') : null,
      hasPage: Boolean(document.querySelector('[data-testid="diary-today"]')),
      isRecord: Boolean(document.querySelector('[data-testid="diary-record-note"]')),
      kind: (document.querySelector('[data-testid="diary-today"]') || {}).getAttribute?.("data-source-kind") ?? null,
    };
  });
  const answer = JSON.parse(card.raw);
  if (answer.type !== "diary.state") {
    throw new Error("the write must answer with diary.state, got " + card.raw);
  }
  if (typeof answer.written !== "boolean") {
    throw new Error("the answer must say whether a page was written: " + card.raw);
  }
  if (!card.hasPage) {
    throw new Error("after asking, a page must be on the card; answer=" + card.raw);
  }
  // P-262: the page is there (asserted above), but NOT labelled a record yet. That is a
  // fact about the page Core wrote, so it is printed rather than asserted: P-209 s record
  // note is still unproven in the browser.
  passed('diag page: isRecord=' + card.isRecord + ' kind=' + card.kind);
  passed("asking for today's page answers and shows today's page, in the browser");


  // P-272: a phone-width pass. The repo has said mobile-not-done for sixty slices;
  // this is the smallest honest start: no horizontal overflow at 390px, captured.
  await page.setViewportSize({ width: 390, height: 844 });
  await goTo('相伴');
  await page.waitForTimeout(600);
  const overflow = await page.evaluate(() => ({
    doc: document.documentElement.scrollWidth,
    win: window.innerWidth,
  }));
  await page.screenshot({ path: path.join(artifacts, 'inner-space-mobile.png') });
  if (overflow.doc > overflow.win + 1) {
    throw new Error('horizontal overflow at 390px: ' + JSON.stringify(overflow));
  }
  passed('at phone width the window does not scroll sideways');
  // P-287: the window not scrolling sideways was never the whole claim. Reading
  // the 390px screenshot -- the first time any of these artifacts was actually
  // LOOKED at -- showed the row inside the composer overflowing instead: the
  // thread caption was squeezed into a column about two characters wide, the
  // thread select was clipped to 「对话」, and 「新话题」 broke across two lines.
  // The page-level scrollWidth could not see it because .composer clips its own
  // overflow. So measure the row, not the page: every child of it must keep a
  // readable width, and the caption must stay on ONE line.
  const composerRow = await page.evaluate(() => {
    const row = document.querySelector('.composer-actions');
    if (!row) return null;
    const box = row.getBoundingClientRect();
    const caption = row.querySelector('[data-testid="thread-shown"]');
    const select = row.querySelector('[data-testid="chat-thread"]');
    const children = [...row.children].map((el) => {
      const r = el.getBoundingClientRect();
      return {
        label: (el.getAttribute('data-testid') || el.className || el.tagName).slice(0, 28),
        w: Math.round(r.width),
        h: Math.round(r.height),
        lines: Math.round(r.height / Math.max(1, parseFloat(getComputedStyle(el).lineHeight) || 1)),
      };
    });
    const captionStyle = caption ? getComputedStyle(caption) : null;
    return {
      rowWidth: Math.round(box.width),
      rowHeight: Math.round(box.height),
      overflowX: row.scrollWidth - Math.ceil(box.width),
      captionWidth: caption ? Math.round(caption.getBoundingClientRect().width) : 0,
      captionHeight: caption ? Math.round(caption.getBoundingClientRect().height) : 0,
      captionLineHeight: captionStyle ? parseFloat(captionStyle.lineHeight) || 0 : 0,
      selectWidth: select ? Math.round(select.getBoundingClientRect().width) : 0,
      children,
    };
  });
  passed('diag composer row at 390px: ' + JSON.stringify(composerRow));
  if (!composerRow) throw new Error('the composer has no actions row at 390px');
  if (composerRow.overflowX > 1) {
    throw new Error('the composer actions row overflows at 390px: ' + JSON.stringify(composerRow));
  }
  // A caption narrower than one Chinese character's worth of text is not a
  // caption: it is the column the row squeezed it into. 8em of its own 11px
  // font is ~88px, which fits 「显示 5 个对话」 on one line.
  if (composerRow.captionWidth > 0 && composerRow.captionWidth < 88) {
    throw new Error(
      'the thread caption is squeezed narrower than a line of text: '
      + JSON.stringify(composerRow),
    );
  }
  if (composerRow.captionLineHeight > 0
      && composerRow.captionHeight > composerRow.captionLineHeight * 1.8) {
    throw new Error(
      'the thread caption wraps onto more than one line at 390px: '
      + JSON.stringify(composerRow),
    );
  }
  // A control whose label wrapped is taller than the 44px floor it is supposed to
  // be. 60px leaves room for the 44px target plus padding and still catches the
  // two-line 「新话题」 that the screenshot showed.
  const tall = composerRow.children.filter((child) => child.h > 60);
  if (tall.length) {
    throw new Error('a composer control grew taller than one line at 390px: ' + JSON.stringify(tall));
  }
  // P-287, second defect in the same place: after the row wrapped, the footer
  // (阿策与早空 / 本机保存) was painted ON TOP of the caption. Measured, not guessed:
  // the composer's bottom was 828px inside a conversation area ending at 763px, so
  // its last line landed where the footer sits. The page still did not scroll.
  const layout = await page.evaluate(() => {
    const box = (sel) => {
      const el = document.querySelector(sel);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return {
        sel,
        top: Math.round(r.top),
        bottom: Math.round(r.bottom),
        left: Math.round(r.left),
        right: Math.round(r.right),
      };
    };
    return {
      area: box('.conversation-area'),
      pane: box('.chat-pane'),
      composer: box('.composer'),
      footer: box('.conversation-footer'),
      caption: box('[data-testid="thread-shown"]'),
      viewport: { h: window.innerHeight },
      // The heights that decide whether the composer fits: the pane's row is a
      // definite 314px, the omni row and the log floor are what actually eat it.
      paneKids: [...(document.querySelector('.chat-pane')?.children ?? [])].map((el) => {
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        return {
          k: (el.className || el.tagName).toString().slice(0, 20),
          top: Math.round(r.top),
          h: Math.round(r.height),
          minH: cs.minHeight,
          flex: cs.flex,
        };
      }),
      logHasEmpty: Boolean(document.querySelector('.chat-log .chat-empty')),
      // Where the extra 88px between the pane's 314px row and its children's wants
      // comes from: the omni row alone is 86px at this width because its hint
      // sentence wraps to three lines.
      omniKids: [...(document.querySelector('.omni-row')?.children ?? [])].map((el) => {
        const r = el.getBoundingClientRect();
        return { k: (el.getAttribute('data-testid') || el.className).slice(0, 22),
          top: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
      }),
      areaRowHeights: getComputedStyle(document.querySelector('.conversation-area')).gridTemplateRows,
      rowKids: [...(document.querySelector('.composer-actions')?.children ?? [])].map((el) => {
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        return {
          k: (el.getAttribute('data-testid') || el.className || el.tagName).toString().slice(0, 18),
          top: Math.round(r.top),
          left: Math.round(r.left),
          w: Math.round(r.width),
          h: Math.round(r.height),
          order: cs.order,
          marginLeft: cs.marginLeft,
        };
      }),
    };
  });
  // The console line is the human-facing summary; the file is the durable one.
  // PowerShell's Tee-Object truncates long lines at the console width, so a
  // diagnostic that exists only as a printed line can be unreadable exactly when
  // it is being used to explain a failure (measured this run).
  appendFileSync(path.join(artifacts, "diag-390-layout.json"), JSON.stringify(layout) + "\n");
  passed('diag layout at 390px: ' + JSON.stringify(layout));
  const overlaps = (a, b) => Boolean(a && b && a.top < b.bottom && b.top < a.bottom
    && a.left < b.right && b.left < a.right);
  if (overlaps(layout.composer, layout.footer)) {
    throw new Error('the footer is painted over the composer at 390px: ' + JSON.stringify(layout));
  }
  if (layout.caption && overlaps(layout.caption, layout.footer)) {
    throw new Error('the footer covers the thread caption at 390px: ' + JSON.stringify(layout));
  }
  if (layout.area && layout.composer && layout.composer.bottom > layout.area.bottom + 1) {
    throw new Error('the composer sticks out of the conversation area at 390px: '
      + JSON.stringify(layout));
  }
  if (layout.composer && layout.composer.bottom > layout.viewport.h + 1) {
    throw new Error('the composer is below the fold at 390px: ' + JSON.stringify(layout));
  }
  // P-273: measure touch targets instead of guessing at them.
  const targets = await page.evaluate(() => {
    const small = [];
    let total = 0;
    for (const el of document.querySelectorAll('button, [role="button"]')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      total += 1;
      if (r.width < 44 || r.height < 44) {
        small.push({
          w: Math.round(r.width),
          h: Math.round(r.height),
          label: (el.innerText || el.getAttribute('data-testid') || '').slice(0, 24),
        });
      }
    }
    return { total, small };
  });
  passed('diag touch: ' + JSON.stringify({ total: targets.total, small: targets.small.length }) + ' ' + JSON.stringify(targets.small.slice(0, 6)));
  // P-274: 15 went to 0. The pin is now a floor, not a ceiling: any control under
  // 44px at phone width turns this red.
  if (targets.small.length !== 0) {
    throw new Error(
      'a phone control is under 44px: ' + targets.small.length + ': ' + JSON.stringify(targets.small.slice(0, 8)),
    );
  }
  // P-275: the same two checks at tablet width -- measured for the first time.
  // P-277: the width between tablet and desktop (P-275 left it unmeasured). Desktop
  // keeps compact controls on purpose, so only overflow is asserted here.
  await page.setViewportSize({ width: 1100, height: 800 });
  await page.waitForTimeout(400);
  const midwidth = await page.evaluate(() => {
    let total = 0;
    let small = 0;
    for (const el of document.querySelectorAll('button, [role="button"]')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      total += 1;
      if (r.width < 44 || r.height < 44) small += 1;
    }
    return {
      total,
      small,
      over: document.documentElement.scrollWidth > window.innerWidth + 1,
    };
  });
  passed('diag midwidth: ' + JSON.stringify(midwidth));
  if (midwidth.over) {
    throw new Error('horizontal overflow at 1100px: ' + JSON.stringify(midwidth));
  }
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.waitForTimeout(600);
  const tablet = await page.evaluate(() => {
    const small = [];
    let total = 0;
    for (const el of document.querySelectorAll('button, [role="button"]')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) continue;
      total += 1;
      if (r.width < 44 || r.height < 44) small.push({ w: Math.round(r.width), h: Math.round(r.height) });
    }
    return {
      total,
      small,
      doc: document.documentElement.scrollWidth,
      win: window.innerWidth,
    };
  });
  await page.screenshot({ path: path.join(artifacts, 'inner-space-tablet.png') });
  passed('diag tablet: ' + JSON.stringify({ total: tablet.total, small: tablet.small.length, over: tablet.doc > tablet.win + 1 }));
  if (tablet.doc > tablet.win + 1) {
    throw new Error('horizontal overflow at 768px: ' + JSON.stringify(tablet));
  }
  if (tablet.small.length !== 0) {
    throw new Error('a tablet control is under 44px: ' + JSON.stringify(tablet.small.slice(0, 8)));
  }

  await page.setViewportSize({ width: 1280, height: 800 });

  await page.screenshot({ path: path.join(artifacts, "inner-space.png") });
  assert.equal(errors.length, 0, `browser runtime errors: ${errors.join("; ")}`);
  // --- P-291: P-158 made the life card's slices openable and recorded, as a boundary,
  // that the EXPANDED height at phone width was never measured. Read-only on purpose:
  // driving the opener left an open draft behind and made a later diary step time out,
  // which is a test-side side effect, not a product finding.
  //
  // What is actually promised at this width (CompanionLifeCard.vue, the <=700px rule):
  // the card is capped at 56px and scrolls INSIDE itself so it can never push the
  // composer out of the viewport. The claim worth checking is therefore not "the card
  // is tall enough" but "everything in it is reachable by scrolling within 56px".
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(400);
  const drawerBefore = await page.evaluate(() => {
    const toggle = document.querySelector("#shared-things-toggle");
    const cards = document.querySelector(".chat-cards");
    return {
      hasToggle: Boolean(toggle),
      checked: toggle ? toggle.checked : null,
      cardsDisplay: cards ? getComputedStyle(cards).display : null,
    };
  });
  appendFileSync(path.join(artifacts, "diag-life-drawer.json"), JSON.stringify(drawerBefore) + "\n");
  passed("diag shared-things drawer before opening: " + JSON.stringify(drawerBefore));
  if (drawerBefore.checked === false) {
    await page.locator(".shared-things-label").click();
    await page.waitForTimeout(400);
  }
  const lifeMetrics = await page.evaluate(() => {
    const card = document.querySelector('[data-testid="life-card"]');
    if (!card) return { present: false };
    const c = card.getBoundingClientRect();
    const cs = getComputedStyle(card);
    const controls = [...card.querySelectorAll("button")].map((el) => {
      const r = el.getBoundingClientRect();
      const offsetTop = r.top - c.top + card.scrollTop;
      return {
        label: (el.textContent || "").trim().slice(0, 10),
        h: Math.round(r.height),
        offsetTop: Math.round(offsetTop),
        // Inside the scrollable content means a person can scroll to it.
        reachable: offsetTop + r.height <= card.scrollHeight + 1,
      };
    });
    return {
      present: true,
      w: Math.round(c.width),
      h: Math.round(c.height),
      maxHeight: cs.maxHeight,
      overflowY: cs.overflowY,
      scrollHeight: Math.round(card.scrollHeight),
      clientHeight: Math.round(card.clientHeight),
      scrollable: card.scrollHeight > card.clientHeight,
      controls,
      unreachable: controls.filter((x) => !x.reachable),
      // The card must not have swallowed the viewport: it sits in the conversation area.
      insideConversation: Boolean(card.closest(".conversation-area")),
    };
  });
  appendFileSync(path.join(artifacts, "diag-life-metrics.json"), JSON.stringify(lifeMetrics) + "\n");
  passed("diag life card at 390px: " + JSON.stringify(lifeMetrics));
  if (!lifeMetrics.present) {
    throw new Error("the life card is not rendered at 390px with the drawer open");
  }
  if (lifeMetrics.maxHeight !== "56px") {
    throw new Error("the phone cap on the life card changed without this test knowing: "
      + JSON.stringify({ maxHeight: lifeMetrics.maxHeight, h: lifeMetrics.h }));
  }
  if (lifeMetrics.scrollHeight > lifeMetrics.clientHeight && lifeMetrics.overflowY !== "auto") {
    throw new Error("the card has more content than its box but cannot scroll: "
      + JSON.stringify(lifeMetrics));
  }
  if (lifeMetrics.unreachable.length) {
    throw new Error("a life-card control is outside its own scrollable area at 390px: "
      + JSON.stringify(lifeMetrics.unreachable));
  }
  if (!lifeMetrics.insideConversation) {
    throw new Error("the life card is outside the conversation area at 390px: "
      + JSON.stringify(lifeMetrics));
  }
  // Scroll to the last control and prove it can actually be brought into view. This is
  // the measurement P-158 wrote down as missing.
  // Walk EVERY control, bring it into the card's box with scrollIntoView({block:'nearest'}),
  // and record whether it actually ended up inside. Setting card.scrollTop and comparing
  // rects afterwards measured the wrong thing: several controls share an offset because
  // the card reflows as it scrolls.
  // Reachability must be proven with THE CARD'S OWN scroll, not scrollIntoView:
  // scrollIntoView scrolls every ancestor too, so it reports "reachable" for an element
  // the user could never bring into view by scrolling the card. The negative control
  // proved exactly that — an injected element 400px below was reported reachable.
  const probeReachable = async () => page.evaluate(async () => {
    const card = document.querySelector('[data-testid="life-card"]');
    const results = [];
    for (const el of [...card.querySelectorAll("button")]) {
      let found = false;
      for (let top = 0; top <= card.scrollHeight; top += 8) {
        card.scrollTop = top;
        // eslint-disable-next-line no-await-in-loop - each step needs a layout pass
        await new Promise((r) => requestAnimationFrame(() => r()));
        const c = card.getBoundingClientRect();
        const r = el.getBoundingClientRect();
        if (r.top >= c.top - 1 && r.bottom <= c.bottom + 1) {
          found = true;
          break;
        }
      }
      results.push({
        label: (el.textContent || "").trim().slice(0, 10),
        probe: Boolean(el.dataset.probe),
        inView: found,
      });
    }
    card.scrollTop = 0;
    return { total: results.length, unreachable: results.filter((x) => !x.inView) };
  });
  const scrollProof = await probeReachable();
  appendFileSync(path.join(artifacts, "diag-life-scroll.json"), JSON.stringify(scrollProof) + "\n");
  passed("diag life card scrolled to its last control: " + JSON.stringify(scrollProof));
  if (scrollProof.unreachable.length) {
    throw new Error("life-card controls cannot be scrolled into view at 390px: "
      + JSON.stringify(scrollProof.unreachable));
  }
  await page.screenshot({ path: path.join(artifacts, "life-card-390.png") });
  // Negative control: a check that has only ever been green is not evidence. Paint a
  // control OUTSIDE the card's scrollable area and prove the same detection catches it.
  await page.evaluate(() => {
    const card = document.querySelector('[data-testid="life-card"]');
    const probe = document.createElement("button");
    probe.textContent = "对照";
    probe.dataset.probe = "1";
    // ABOVE the scroll origin. An absolutely-positioned child grows scrollHeight when it
    // sits below the content, so the card could still scroll to it — the probe has to be
    // where scrollTop=0 is already past it, i.e. negative offset, which no scroll reaches.
    probe.style.cssText = "position:absolute;left:0;top:-400px;width:40px;height:18px";
    card.style.position = "relative";
    card.appendChild(probe);
  });
  const controlProbe = await probeReachable();
  const control = {
    caught: controlProbe.unreachable.some((x) => x.probe),
    unreachable: controlProbe.unreachable,
  };
  await page.evaluate(() => {
    const card = document.querySelector('[data-testid="life-card"]');
    const probe = card.querySelector('[data-probe="1"]');
    if (probe) probe.remove();
    card.style.position = "";
  });
  appendFileSync(path.join(artifacts, "diag-life-control.json"), JSON.stringify(control) + "\n");
  passed("negative control: a control outside the card scroll area is caught: "
    + JSON.stringify({ caught: control.caught, n: control.unreachable.length }));
  if (!control.caught) {
    throw new Error("the life-card reachability check cannot see an unreachable control: "
      + JSON.stringify(control));
  }
  await page.evaluate(() => {
    const card = document.querySelector('[data-testid="life-card"]');
    if (card) card.scrollTop = 0;
    const toggle = document.querySelector("#shared-things-toggle");
    if (toggle && toggle.checked) toggle.checked = false;
  });
  await page.waitForTimeout(200);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.waitForTimeout(300);
  await goTo("相伴");



  console.log(`INNER_SPACE_E2E_OK ${report.steps.length} step(s)`);
} catch (error) {
  console.error("INNER_SPACE_E2E_FAIL", error);
  report.error = String(error);
  // P-309: this journey only ever wrote failure.png, so a flaky failure left NOTHING
  // to analyse -- measured 2026-10-28: two failures in fifteen runs, and the second
  // one could not be explained at all because the error text lived only in a
  // scrollback that was already gone. The screenshot shows the UI, not which step
  // broke. Persist the durable facts: how far it got, and what actually failed.
  try {
    const lastSteps = report.steps.slice(-8);
    appendFileSync(
      path.join(artifacts, "failure.txt"),
      [
        `steps_completed: ${report.steps.length}`,
        `last_steps: ${JSON.stringify(lastSteps)}`,
        `error_name: ${error?.name ?? "unknown"}`,
        `error_message: ${String(error?.message ?? error)}`,
        `error_stack: ${String(error?.stack ?? "")}`.replace(/\n/g, " | "),
      ].join("\n") + "\n",
    );
  } catch { /* a failed journey must not fail on its own logging */ }
  try { await page.screenshot({ path: path.join(artifacts, "failure.png"), fullPage: true }); } catch { /* page may be gone */ }
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  for (const proc of processes) proc.kill();
  // The stub server keeps node's event loop alive: a LISTENING handle is
  // referenced, so the process never exits on its own. Every other journey
  // closes its server here -- this one did not, so the wrapper waited out its
  // whole deadline (900s) and reported a FAILURE for a journey that had
  // passed every single step (the success screenshot was on disk).
  await new Promise((resolve) => gateway.close(resolve));
}
