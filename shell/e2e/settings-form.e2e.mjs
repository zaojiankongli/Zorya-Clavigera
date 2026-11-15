// Settings form E2E: the generated Provider form, driven by a real user.
//
// Why this journey exists
// -----------------------
// B1 replaced a hand-written settings form with a generated one
// (core/src/sora/provider_env.py -> providerEnvSchema.generated.ts). Build and
// lint prove the types line up; they do NOT prove a single field round-trips.
// The slice document listed this as its biggest honest gap:
//
//   "没有一次真实点击。表单从手写改成生成，是本片风险最高的一处。"
//
// The failure this catches is silent by construction: the old form had a ref, a
// line in fill() and a line in save() per field, and a key missing from any of
// the three was not an error -- the field simply was not there, or did not
// persist. A generated form can regress in exactly the same way (a widget that
// never writes into the value record, a switch whose true/false values are
// wrong, a select whose default is not among its options), and none of that
// would fail a typecheck.
//
// What is real here: the real Core, the real WS protocol, the real Vue app in a
// real browser. What is mocked: the Tauri bridge only (a dev-server page has no
// Rust host). The bridge is a RECORDING bridge -- provider_config_set keeps the
// payload and provider_config_get replays it -- because the property under test
// is "what the form sends and what it shows for what it is given", not "does
// DPAPI work" (cargo tests cover that).
//
// 现状（2026-11-16）：这条旅程现在跑不过去，卡在「进入设置页」那一步。
// 管理端不再是主窗里的一个视图，而是自成一扇窗口（App.vue 的 openAdminPage →
// lib/systemBrowser 的 window.open / Tauri 窗口），只有 dev-server 的页面里点那
// 个入口打不开它，于是后面所有设置页步骤都到不了。它仍被 verify_tree 点名
// （e2e_settings_form），所以这是一笔明账，不是静默跳过。
//
// 两处不匹配，缺一不可：
//   1. 入口：管理端是另一扇窗口，主窗里点入口在 dev-server 页面上打不开它；
//   2. 验证：那一页与 Core 同源，读与写走 /admin 的端点（ADR-06a），既不经过壳的
//      桥，本文件的记录桥与故障注入对它就不成立——注入的读取失败不会被读到，表单
//      的保存也不会进 __e2e.configWrites。
// 因此修法不是换一条导航，而是把断言改成读回 Core 真正写入的配置：表单仍由真人
// 点击驱动，验证那一端读数据根下的 config/provider-env.json（密钥是 DPAPI 包着
// 的，只断言非密钥键与形状）；保存会重启 Core，所以启动器要像管理端旅程那样受监督。
// 这一步做完之前，它留在 perf 组（JOURNEYS_PERF_ONLY 写了理由），不进每一轮的树。
//
// Usage: node e2e/settings-form.e2e.mjs

import { spawn } from "node:child_process";
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { once } from "node:events";
import { createHash, randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

// Playwright mkdtemps in the OS temp root, which is not writable on this
// machine (documented caveat; it also breaks two Rust tests). Redirect before
// any launch call.
//
// 落在每次运行的 root 之下：finally 只删 root，把浏览器临时目录放到树外会
// 让它在 dist/ 下按运行次数持续累积。
const RUN_ID = randomUUID().slice(0, 8);
const RUN_ROOT = path.join(REPO, "core", "dist", "settings-form-e2e-" + RUN_ID);
const BROWSER_TMP = path.join(RUN_ROOT, "tmp");
mkdirSync(BROWSER_TMP, { recursive: true });
process.env.TEMP = BROWSER_TMP;
process.env.TMP = BROWSER_TMP;
process.env.TMPDIR = BROWSER_TMP;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function pickFreePort() {
  const probe = createServer();
  probe.listen(0, "127.0.0.1");
  await once(probe, "listening");
  const { port } = probe.address();
  await new Promise((resolve) => probe.close(resolve));
  return port;
}

async function waitForHttp(url, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      // not up yet
    }
    await sleep(150);
  }
  throw new Error("timed out waiting for " + url);
}

/** Start a real Core, resolving once it prints SORA_CORE_READY. */
function spawnCore(dataDir, scratch) {
  const env = {
    ...process.env,
    SORA_DATA_ROOT: dataDir,
    SORA_MODEL_PROFILE: "offline-v1",
    SORA_VOICE_PROFILE: "disabled",
    // Same as ui.e2e: no reply holds, no pacing coin -- this journey sends a
    // turn at whatever wall-clock the runner happens to sit at, and a night
    // run must behave like a day run (presence/reply_pacing.py).
    SORA_PACING: "off",
    TEMP: scratch,
    TMP: scratch,
    TMPDIR: scratch,
  };
  // Zero Provider: this journey must not reach any real service.
  for (const key of [
    "SORA_OPENAI_API_KEY",
    "SORA_MIMO_API_KEY",
    "SORA_QQ_APP_ID",
    "SORA_QQ_APP_SECRET",
    "SORA_QQ_PAIRING",
  ]) {
    delete env[key];
  }

  const child = spawn(
    coreExe(REPO),
    coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]),
    { cwd: path.join(REPO, "core"), env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
  );
  return new Promise((resolve, reject) => {
    let output = "";
    let stderr = "";
    const timer = setTimeout(() => {
      // 超时或早退的分支必须先杀掉子进程再 reject：调用方的 await 在 try
      // 之外，reject 后没人收尸——残留的 Core 会一直占着数据目录与端口。
      child.kill();
      reject(new Error("core did not start: " + output.slice(-2000)));
    }, 90000);
    const onExit = (code) => {
      clearTimeout(timer);
      reject(new Error("core exited early: " + code + "\n" + stderr.slice(-1500)));
    };
    child.once("exit", onExit);
    child.stdout.on("data", (chunk) => {
      output += chunk.toString();
      const match = output.match(
        /SORA_CORE_READY[^\r\n]*token=(\S+)[^\r\n]*host=(\S+)[^\r\n]*port=(\d+)/,
      );
      if (match) {
        clearTimeout(timer);
        // READY 后摘掉 exit 监听：Core 收尾时的正常退出（finally 里的 kill）
        // 不许再触发 reject——Promise 已 resolve，二次 reject 是
        // unhandled rejection，会把一次全绿的运行变成非零退出。
        child.removeListener("exit", onExit);
        resolve({ child, token: match[1], host: match[2], port: Number(match[3]) });
      }
    });
  });
}

async function main() {
  const root = RUN_ROOT;
  const dataDir = path.join(root, "data");
  rmSync(root, { recursive: true, force: true });
  mkdirSync(dataDir, { recursive: true });

  // Plant two content packs before Core boots. One verifies; one has a digest
  // that no file has. The second is the interesting case: a pack that is
  // dropped in, silently ignored, and never explained is exactly what the
  // refusal report exists to prevent.
  const packsRoot = path.join(dataDir, "packs");
  mkdirSync(path.join(packsRoot, "e2e-good"), { recursive: true });
  const goodBody = Buffer.from("you are calm\n", "utf8");
  writeFileSync(path.join(packsRoot, "e2e-good", "prompt.md"), goodBody);
  writeFileSync(
    path.join(packsRoot, "e2e-good", "manifest.json"),
    JSON.stringify({
      id: "e2e-good",
      kind: "persona",
      api_version: "1",
      name: "E2E Good Pack",
      author: "e2e",
      platform: "windows",
      entry: "prompt.md",
      capabilities: ["chat"],
      permissions: [],
      resources: [
        {
          path: "prompt.md",
          sha256: createHash("sha256").update(goodBody).digest("hex"),
          bytes: goodBody.length,
        },
      ],
    }),
  );
  mkdirSync(path.join(packsRoot, "e2e-bad"), { recursive: true });
  writeFileSync(path.join(packsRoot, "e2e-bad", "prompt.md"), "tampered\n");
  writeFileSync(
    path.join(packsRoot, "e2e-bad", "manifest.json"),
    JSON.stringify({
      id: "e2e-bad",
      kind: "persona",
      api_version: "1",
      name: "E2E Bad Pack",
      author: "e2e",
      platform: "windows",
      entry: "prompt.md",
      capabilities: [],
      permissions: [],
      resources: [
        {
          path: "prompt.md",
          sha256: "0".repeat(64),
          bytes: 9,
        },
      ],
    }),
  );

  const steps = [];
  const step = (name, ok, detail = "") => {
    steps.push({ name, ok, detail });
    console.log((ok ? "PASS" : "FAIL") + "  " + name + (detail ? " — " + detail : ""));
    if (!ok) throw new Error("E2E step failed: " + name + " " + detail);
  };

  console.log("spawning core...");
  const core = await spawnCore(dataDir, root);
  console.log("core ready on :" + core.port);

  const vitePort = await pickFreePort();
  console.log("starting vite dev on :" + vitePort + "...");
  const vite = spawn(
    process.execPath,
    [
      path.join(SHELL, "node_modules", "vite", "bin", "vite.js"),
      "--host",
      "127.0.0.1",
      "--port",
      String(vitePort),
      "--strictPort",
    ],
    { cwd: SHELL, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
  );

  let browser = null;
  try {
    await waitForHttp("http://localhost:" + vitePort + "/", 90000);
    const browserTmp = path.join(root, "playwright");
    mkdirSync(browserTmp, { recursive: true });
    browser = await chromium.launch({ headless: true, downloadsPath: browserTmp });
    const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(String(e)));

    await page.exposeFunction("soraTestHealth", async () => {
      const response = await fetch("http://" + core.host + ":" + core.port + "/health");
      assert.equal(response.ok, true);
      return response.json();
    });

    // The recording bridge. "stored" is what a previous save wrote, so a
    // load-after-save replays the user's own values -- exactly the round trip
    // the settings page depends on.
    await page.addInitScript(
      ({ host, port, token, data }) => {
        const coreState = {
          phase: "ready",
          ready: { version: "e2e", protocol_v: 1, host, port, token, data_dir: data },
          error: null,
          restarts: 0,
        };
        const stored = {};
        window.__e2e = { calls: [], configWrites: [], restarts: 0, stored, failGet: false };
        window.isTauri = true;
        window.__TAURI_INTERNALS__ = {
          transformCallback: (callback) => callback,
          invoke: async (command, args) => {
            window.__e2e.calls.push(command);
            if (command === "core_status") return coreState;
            if (command === "core_restart") {
              window.__e2e.restarts += 1;
              coreState.restarts += 1;
              return coreState;
            }
            if (command === "core_health") return window.soraTestHealth();
            if (command === "toggle_float_window") return true;
            if (command === "provider_config_get") {
              if (window.__e2e.failGet) throw new Error("e2e: provider config read unavailable");
              return { ...stored };
            }
            if (command === "provider_config_set") {
              const payload = args?.config ?? {};
              window.__e2e.configWrites.push(payload);
              // Mirror the Rust merge semantics: "" deletes, non-empty writes.
              for (const [key, value] of Object.entries(payload)) {
                if (value === "") delete stored[key];
                else stored[key] = value;
              }
              return [];
            }
            if (command === "body_status" || command.startsWith("body_")) {
              return {
                primary: "main",
                epoch: 1,
                click_through: false,
                always_on_top: true,
              };
            }
            throw new Error("unsupported bridge call: " + command);
          },
        };
      },
      { host: core.host, port: core.port, token: core.token, data: dataDir },
    );

    await page.goto("http://127.0.0.1:" + vitePort + "/", { waitUntil: "domcontentloaded" });

    // Reach the settings page and open the models tab, using the same stable
    // hooks the other journeys use.
    // 'authed', not 'online': the shell authenticates over ADR-06 (auth first
    // frame) and only then reports the authed state -- memory/appearance e2e
    // wait on the same selector.
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 45000 });
    // Dismiss the first-run wizard the same way memory/appearance e2e do: a
    // fresh data root always starts in onboarding, and its backdrop intercepts
    // every pointer event until the vault is created and the guide finished.
    await page.getByText("便捷模式").click();
    await page.getByRole("button", { name: "创建保险库" }).click();
    await page.getByPlaceholder("例如：阿策").fill("阿策");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await page.getByRole("button", { name: "完成引导" }).click();
    await page.waitForSelector("textarea.composer-input", { timeout: 20000 });

    // The diagnostic section later needs one REAL finished turn. Send it HERE,
    // while the conversation is fresh and quiet: sending after the settings
    // round-trips races an initiative focus switch that can swap the
    // conversation out from under the row a wait would watch. The offline
    // reply is deterministic; its completion feeds the turn-observation window.
    const rowsBefore = await page.locator(".chat-row.assistant").count();
    await page.locator("textarea.composer-input").fill("测试一下前缀");
    await page.locator("button.send-button").click();
    const replyRow = page.locator(".chat-row.assistant").nth(rowsBefore);
    await replyRow.waitFor({ timeout: 45000 });
    await replyRow.locator(".chat-st").waitFor({ state: "detached", timeout: 45000 });

    // A hand-edited switch spelling, planted before the form's first load:
    // Core reads "on" as on, so the checkbox must show on and the next save
    // must canonicalize the value to "1".
    await page.evaluate(() => { window.__e2e.stored.SORA_QQ_SANDBOX = "on"; });

    await page.getByRole("button", { name: "设置" }).first().click();

    // --- 0. a failed first read disables saving ---------------------------
    // values is only populated by a successful load. Saving the empty form
    // would write "" for every declared key, and the merge layer reads "" as
    // delete -- one click would wipe hand-edited config and secrets. The save
    // button stays disabled until a read succeeds, and a later tab reveal
    // retries the failed read.
    await page.evaluate(() => { window.__e2e.failGet = true; });
    await page.getByRole("button", { name: "模型与声音" }).first().click();
    await page.waitForFunction(
      () => document.body.innerText.includes("Provider 配置读取失败"),
      { timeout: 20000 },
    );
    const saveButton = page.getByRole("button", { name: /保存并重启/ }).first();
    step("a failed config read disables the save button", await saveButton.isDisabled());
    await page.evaluate(() => { window.__e2e.failGet = false; });
    await page.getByRole("button", { name: "数据与工具" }).first().click();
    await page.getByRole("button", { name: "模型与声音" }).first().click();
    await page.waitForFunction(() => {
      const save = [...document.querySelectorAll("button")]
        .find((b) => /保存并重启/.test(b.textContent || ""));
      return Boolean(save) && !save.disabled;
    }, { timeout: 20000 });
    // waitForFunction 已经证明条件成立；把观测到的结果传进来，step 本身才不会
    // 恒为通过——将来那个等待条件被删掉时，这一行也要跟着红。
    const settleState = await page.evaluate(() => {
      const save = [...document.querySelectorAll("button")]
        .find((b) => /保存并重启/.test(b.textContent || ""));
      return { present: Boolean(save), enabled: Boolean(save) && !save.disabled };
    });
    step(
      "a later reveal retries the read and re-enables saving",
      settleState.present && settleState.enabled,
      JSON.stringify(settleState),
    );

    // --- 1. the generated form renders its declared fields ---------------
    await page.waitForSelector("input[aria-label='网关地址'], select[aria-label='对话档位']", {
      timeout: 20000,
    });
    // 离线档位下「网关地址」按 visibleWhen 隐藏，所以这里断言的是表单本身
    // 渲染出来了（档位选择器 + 至少一行字段），而不是某个网关专属字段。
    const rendered = await page.evaluate(() => ({
      profile: Boolean(document.querySelector("select[aria-label='对话档位']")),
      rows: document.querySelectorAll(".provider-block .field").length,
    }));
    step(
      "settings page renders the generated provider form",
      rendered.profile && rendered.rows > 0,
      JSON.stringify(rendered),
    );

    // The visible-row count is derived from the same generated schema the form
    // imports: a hardcoded number breaks on every field addition, and a loose
    // bound would pass on the round where conditional display is lost and all
    // rows show at once. Fresh install: the controlling selects sit at their
    // declared defaults (offline / disabled).
    const schema = await page.evaluate(async () => {
      const m = await import("/src/composables/providerEnvSchema.generated.ts");
      return {
        keys: [...m.PROVIDER_ENV_KEYS],
        fields: m.PROVIDER_ENV_GROUPS.flatMap((g) => g.fields),
      };
    });
    const defaults = Object.fromEntries(schema.fields.map((f) => [f.key, f.defaultValue]));
    const expectedVisible = schema.fields.filter(
      (f) => !f.visibleWhen || f.visibleWhen.values.includes(defaults[f.visibleWhen.key] ?? ""),
    ).length;
    const fieldCount = await page.locator(".provider-block .field").count();
    step(
      "the form renders exactly the declared, currently-visible fields",
      fieldCount === expectedVisible,
      fieldCount + " field rows (" + schema.fields.length + " declared, offline profile defaults)",
    );
    step(
      "a hand-edited truthy switch spelling renders as on",
      await page.locator("input[type='checkbox'][aria-label='QQ 沙箱']").first().isChecked(),
      'stored SORA_QQ_SANDBOX="on"',
    );

    // --- 2. typing a text field reaches the save payload -----------------
    // The gateway keys are conditional on the profile, so choose the profile
    // first -- that is exactly how a person reaches them.
    await page.locator("select[aria-label='对话档位']").first().selectOption("openai-compatible-default");
    await page.waitForSelector("input[aria-label='网关地址']", { timeout: 10000 });
    const timeoutType = await page
      .locator("input[aria-label='单次读取超时（秒）']").first().getAttribute("type");
    step("a number field renders as a number input", timeoutType === "number", String(timeoutType));
    const gateway = page.locator("input[aria-label='网关地址']").first();
    await gateway.fill("https://gateway.e2e.example/v1");
    await page.getByRole("button", { name: /保存并重启/ }).first().click();

    await page.waitForFunction(() => window.__e2e.configWrites.length > 0, undefined, {
      timeout: 20000,
    });
    const firstWrite = await page.evaluate(() => window.__e2e.configWrites[0]);
    step(
      "a typed text field reaches provider_config_set",
      firstWrite.SORA_OPENAI_BASE_URL === "https://gateway.e2e.example/v1",
      JSON.stringify(firstWrite.SORA_OPENAI_BASE_URL),
    );

    // --- 3. the payload covers exactly the declared surface ----------------
    // save() writes exactly the declared keys: a loose count would pass with
    // keys silently missing, which is the failure shape B1 exists to prevent.
    const writeKeys = Object.keys(firstWrite).sort();
    const declaredKeys = [...schema.keys].sort();
    step(
      "the payload carries exactly the declared surface",
      JSON.stringify(writeKeys) === JSON.stringify(declaredKeys),
      writeKeys.length + " keys written, " + declaredKeys.length + " declared",
    );
    step(
      "the normalized switch writes the canonical truthy value",
      firstWrite.SORA_QQ_SANDBOX === "1",
      JSON.stringify(firstWrite.SORA_QQ_SANDBOX),
    );

    // --- 4. a select keeps the option it was given -----------------------
    const profile = page.locator("select[aria-label='对话档位']").first();
    await profile.selectOption("openai-compatible-default");
    await page.getByRole("button", { name: /保存并重启/ }).first().click();
    await page.waitForFunction(() => window.__e2e.configWrites.length > 1, undefined, {
      timeout: 20000,
    });
    const secondWrite = await page.evaluate(() => window.__e2e.configWrites[1]);
    step(
      "a select writes the chosen option value",
      secondWrite.SORA_MODEL_PROFILE === "openai-compatible-default",
      secondWrite.SORA_MODEL_PROFILE,
    );

    // --- 5. a switch round-trips through save and load -------------------
    // SORA_QQ_PAIRING is the one declared switch with real semantics, and its
    // true/false values ("1" / "0") are a convention the generator cannot check.
    // Toggling it is the only way to prove the convention holds.
    const pairingSel = "input[type='checkbox'][aria-label='配对窗口']";
    await page.locator(pairingSel).first().check();
    await page.getByRole("button", { name: /保存并重启/ }).first().click();
    await page.waitForFunction(() => window.__e2e.configWrites.length > 2, undefined, {
      timeout: 20000,
    });
    const thirdWrite = await page.evaluate(() => window.__e2e.configWrites[2]);
    step(
      "an on switch writes the truthy value",
      thirdWrite.SORA_QQ_PAIRING === "1",
      JSON.stringify(thirdWrite.SORA_QQ_PAIRING),
    );

    // The component reloads after saving, so the switch must come back on.
    // provider_config_set 在 restart/load 之前就被记录，「等写入出现」读到的
    // 是用户手勾的状态——等保存完成的提示（load() 之后才置位）出现，再断言
    // 「重载真的把磁盘值回填了」。
    await page.getByText("已保存并重启 Core，新配置已生效。").first().waitFor({ timeout: 30000 });
    const stillChecked = await page.locator(pairingSel).first().isChecked();
    step("an on switch is still on after the reload that follows save", stillChecked);

    // Turning it off writes an explicit "0". An empty string would be read by the
    // merge layer as "delete the key", and a missing key falls back to the field's
    // own default — which for a default-on switch means the switch turns itself
    // back on after the next load.
    await page.locator(pairingSel).first().uncheck();
    await page.getByRole("button", { name: /保存并重启/ }).first().click();
    await page.waitForFunction(() => window.__e2e.configWrites.length > 3, undefined, {
      timeout: 20000,
    });
    const fourthWrite = await page.evaluate(() => window.__e2e.configWrites[3]);
    step(
      "an off switch writes the explicit false value",
      fourthWrite.SORA_QQ_PAIRING === "0",
      JSON.stringify(fourthWrite.SORA_QQ_PAIRING),
    );
    const storedAfterOff = await page.evaluate(() => window.__e2e.stored);
    step(
      "the off switch keeps its key on disk with the false value",
      storedAfterOff.SORA_QQ_PAIRING === "0",
      JSON.stringify(storedAfterOff.SORA_QQ_PAIRING),
    );
    // 关掉之后重载一次：默认开的开关只有在磁盘上有显式假值时才会保持关着。
    const stillOff = await page.locator(pairingSel).first().isChecked();
    step("an off switch stays off after the reload that follows save", !stillOff);

    // --- 6. a secret field is masked until "show plaintext" --------------
    const secretSel = "input[aria-label='API Key']";
    const secretType = await page.locator(secretSel).first().getAttribute("type");
    step("a secret field renders as a password input", secretType === "password", String(secretType));
    await page.getByLabel("显示密钥明文").check();
    const secretShown = await page.locator(secretSel).first().getAttribute("type");
    step(
      "ticking 'show plaintext' reveals secret fields",
      secretShown === "text",
      String(secretShown),
    );

    // --- 7. conditional display actually hides and reveals ----------------
    // The generated form can hide a row until the profile select names it. The
    // pre-B1 form did this with v-if; the generated one lost it for a round,
    // which showed a person 44 rows at once -- including gateway keys that the
    // offline profile never reads.
    const gatewayRow = page.locator("input[aria-label='网关地址']");
    await profile.selectOption("offline-v1");
    step(
      "gateway keys are hidden under the offline profile",
      (await gatewayRow.count()) === 0,
      "rows: " + (await page.locator(".provider-block .field").count()),
    );

    await profile.selectOption("openai-compatible-default");
    await page.waitForSelector("input[aria-label='网关地址']", { timeout: 10000 });
    step("gateway keys appear when the gateway profile is chosen", true);

    // Omni keys belong to the OTHER profile: they must not appear alongside.
    step(
      "the other profile's keys stay hidden",
      (await page.locator("input[aria-label='Omni 地址']").count()) === 0,
    );

    // --- 8. hiding is presentation only: the value survives a round trip ---
    // Type a key, switch the profile away so the row disappears, switch back,
    // and the value must still be there. If save() had started filtering by
    // visibility, changing profile would silently delete the settings of the
    // profile you just left.
    const secret = page.locator("input[aria-label='API Key']").first();
    await secret.fill("sk-e2e-kept-value");
    await profile.selectOption("offline-v1");
    await profile.selectOption("openai-compatible-default");
    const kept = await page.locator("input[aria-label='API Key']").first().inputValue();
    step("a value typed before hiding is still there after revealing", kept === "sk-e2e-kept-value", kept);

    // And the save payload still carries hidden fields' values (the same rule,
    // from the other side): switch away, save, and the key must be in the write.
    await profile.selectOption("offline-v1");
    const writesBefore = await page.evaluate(() => window.__e2e.configWrites.length);
    await page.getByRole("button", { name: /保存并重启/ }).first().click();
    await page.waitForFunction(
      (n) => window.__e2e.configWrites.length > n,
      writesBefore,
      { timeout: 20000 },
    );
    const hiddenWrite = await page.evaluate(
      (n) => window.__e2e.configWrites[n],
      writesBefore,
    );
    step(
      "a hidden field still sends its value on save",
      hiddenWrite.SORA_OPENAI_API_KEY === "sk-e2e-kept-value",
      JSON.stringify(hiddenWrite.SORA_OPENAI_API_KEY),
    );

    // --- 9. the diagnostic readings -------------------------------------
    // These lived in ui.e2e.mjs until the journey budget said that file may not
    // keep growing. They belong here: this journey already drives the Settings
    // panel against a real Core, and a reading is a settings concern, not part
    // of "the shell works at all".
    // The prefix-stability row needs at least one REAL turn in the window, so
    // send one first: the offline model answers locally, no provider touched.
    // The composer lives in the chat view; settings hides it.
    await page
      .locator('nav[aria-label="主要导航"]')
      .getByRole("button", { name: "相伴" })
      .click();
    await page.locator("textarea.composer-input").waitFor({ state: "visible", timeout: 20000 });
    await page
      .locator('nav[aria-label="主要导航"]')
      .getByRole("button", { name: "设置" })
      .click();
    await page
      .getByRole("button", { name: "数据与工具" })
      .first()
      .click();
    await page.getByRole("button", { name: "读取诊断" }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("core e2e") || document.body.innerText.includes("core 0.1"),
      { timeout: 20000 },
    );

    const presenceRow = page.locator('[data-testid="diag-presence"]');
    await presenceRow.waitFor({ timeout: 20000 });
    const presenceText = (await presenceRow.innerText()).replace(/\s+/g, " ").trim();
    if (!/连续可见 \d+ 分钟/.test(presenceText)) {
      throw new Error(`the presence row is not a reading: ${presenceText}`);
    }
    step("diag: presence is a reading, not a blank", true);

    // B3: "Core never sent the field" (还没读到) and "the window is genuinely
    // empty" (0 个回合) are different facts. A row collapsing them would hide a
    // dead observation bus behind a plausible Chinese sentence.
    const turnsRow = page.locator('[data-testid="diag-turns"]');
    await turnsRow.waitFor({ timeout: 20000 });
    const turnsText = (await turnsRow.innerText()).replace(/\s+/g, " ").trim();
    if (!/个回合|窗口内 0 个回合/.test(turnsText)) {
      throw new Error(`the turns row is not a reading: ${turnsText}`);
    }
    if (turnsText.includes("还没读到")) {
      throw new Error(`diag.get never reported turns: ${turnsText}`);
    }
    // The summary row counts turns; the list is where their CONTENT is. Only
    // asserting the row would pass on a payload the page never rendered.
    const turnItems = page.locator('[data-testid="diag-turn-list"] li');
    if ((await turnItems.count()) > 0) {
      const firstTurn = (await turnItems.first().innerText()).replace(/\s+/g, " ").trim();
      if (!/阶段/.test(firstTurn)) {
        throw new Error(`a turn line is not a reading: ${firstTurn}`);
      }
    }
    // P0-1 runtime evidence: the prefix digest. This journey's turn is the
    // FIRST of its conversation, so the honest reading is "cannot compare yet"
    // -- asserting "前缀一致" here would demand a second turn and make the
    // journey flaky for no attribution gain. What must NOT happen is a raw
    // digest or "前缀变了" on a first turn.
    const prefixRow = page.locator('[data-testid="diag-prefix"]');
    // turn_end publishes only when the run finishes; the row renders then.
    await prefixRow.waitFor({ timeout: 45000 });
    const prefixText = (await prefixRow.innerText()).replace(/\s+/g, " ").trim();
    if (!prefixText.includes("还不能比较")) {
      throw new Error(`the prefix row is not an honest first-turn reading: ${prefixText}`);
    }
    if (/[0-9a-f]{16}/.test(prefixText)) {
      throw new Error(`the prefix row shows a raw digest: ${prefixText}`);
    }
    step("diag: the prefix row reports stability, not a digest", true);
    step(
      "diag: the turn window reports a reading rather than 还没读到",
      true,
      turnsText.slice(0, 80),
    );

    // B4: the packs planted before boot. The good one must be listed; the bad
    // one must be REFUSED WITH A REASON. Asserting only the good pack would
    // pass on a loader that never reports failures.
    const packsRow = page.locator('[data-testid="diag-packs"]');
    await packsRow.waitFor({ timeout: 20000 });
    const packsText = (await packsRow.innerText()).replace(/\s+/g, " ").trim();
    // e2e-good 通过校验但没有 blocks.json：转换失败，必须报「不可用」。
    if (!/已装入 1 个/.test(packsText) || !/拒收 1 个/.test(packsText) || !/不可用 1 个/.test(packsText)) {
      throw new Error(`the packs row does not match what was planted: ${packsText}`);
    }
    const refusedItems = page.locator('[data-testid="diag-packs-refused"] li');
    if ((await refusedItems.count()) !== 1) {
      throw new Error("the refused pack is not listed");
    }
    const refusedText = (await refusedItems.first().innerText()).replace(/\s+/g, " ").trim();
    if (!refusedText.includes("e2e-bad")) {
      throw new Error(`the refused list does not name the pack: ${refusedText}`);
    }
    // The reason must be WORDS, not the raw code. A page printing
    // "resource_digest_mismatch" is honest and useless.
    if (!refusedText.includes("哈希不符")) {
      throw new Error(`the refusal reason was not translated: ${refusedText}`);
    }
    if (refusedText.includes("resource_digest_mismatch")) {
      throw new Error(`the raw code leaked into the page: ${refusedText}`);
    }
    step("diag: a refused pack is named with a reason in words", true);

    // 校验通过但转换失败的包：installed 里有它，人格注册表里没有它，
    // 页面必须把第二件事说出来并命名原因。
    const unusableItems = page.locator('[data-testid="diag-packs-unusable"] li');
    if ((await unusableItems.count()) !== 1) {
      throw new Error("the verified-but-unconvertible pack is not listed");
    }
    const unusableText = (await unusableItems.first().innerText()).replace(/\s+/g, " ").trim();
    if (!unusableText.includes("e2e-good") || !unusableText.includes("blocks.json")) {
      throw new Error(`the unusable list does not name the pack and reason: ${unusableText}`);
    }
    step("diag: a verified but unconvertible pack is reported as unusable", true);

    // Back to the models tab for the remaining form steps.
    await page.getByRole("button", { name: "模型与声音" }).first().click();
    await page.waitForSelector("input[aria-label='网关地址'], select[aria-label='对话档位']", {
      timeout: 20000,
    });

    // --- 10. no page errors ----------------------------------------------
    step(
      "the run produced no page errors",
      pageErrors.length === 0,
      pageErrors.join(" | ").slice(0, 300),
    );

    console.log("\n" + steps.length + " steps");
    console.log("SHELL_E2E_OK");
  } finally {
    if (browser) await browser.close().catch(() => {});
    vite.kill();
    core.child.kill();
    await sleep(300);
    // 每次运行的数据目录（vault、packs）与 Playwright 临时目录都要收掉，
    // 否则按运行次数在 dist/ 下累积。Windows 上子进程句柄可能还没释放，
    // 清理失败不掩盖真正的失败原因。
    try {
      rmSync(root, { recursive: true, force: true });
    } catch { /* best effort */ }
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
