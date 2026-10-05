// UI E2E: real browser + real core + mocked Tauri bridge.
// Verifies the actual shell UI journey: onboarding wizard -> chat -> settings
// (diag / backup / lineage / memory). Screenshots land in dist/ui-e2e/.
//
// Usage: node e2e/ui.e2e.mjs
// Requires: core/.venv (python), pnpm dev (vite :1420), playwright chromium.
import { spawn } from "node:child_process";
import { rmSync, mkdirSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const VITE_PORT = 1420;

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
  const venvPy = path.join(REPO, "core", ".venv", "Scripts", "python.exe");
  const proc = spawn(venvPy, ["-m", "sora", "--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"], {
    cwd: path.join(REPO, "core"),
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
  const dataDir = path.join(tmpdir(), `sora-ui-e2e-${randomUUID().slice(0, 8)}`);

  console.log("spawning core...");
  const core = await spawnCore(dataDir);
  console.log(`core ready on :${core.port}`);
  const report = { steps: [] };
  const step = (name, ok, detail = "") => {
    report.steps.push({ name, ok, detail });
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
    if (!ok) throw new Error(`E2E step failed: ${name} ${detail}`);
  };

  console.log("starting vite dev...");
  const vite = spawn("pnpm", ["dev", "--port", String(VITE_PORT), "--strictPort"], {
    cwd: SHELL,
    shell: true,
    stdio: "pipe",
  });
  vite.stderr.setEncoding("utf8");
  try {
    await waitForHttp(`http://localhost:${VITE_PORT}/`, 60000);

    const browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(String(e)));
    page.on("console", (m) => {
      if (m.type() === "error" || m.type() === "warning") pageErrors.push(`console.${m.type()}: ${m.text()}`);
    });
    page.on("requestfailed", (r) => pageErrors.push(`requestfailed: ${r.url()} ${r.failure()?.errorText}`));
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
        window.__TAURI_INTERNALS__ = {
          transformCallback: (cb) => cb,
          invoke: async (cmd) => {
            if (cmd === "core_status" || cmd === "core_restart") return status;
            if (cmd === "core_health") {
              const r = await fetch(`http://127.0.0.1:${port}/health`);
              return await r.json();
            }
            if (cmd === "toggle_float_window") return true;
            throw new Error(`e2e mock: unhandled command ${cmd}`);
          },
        };
      },
      { port: core.port, token: core.token, dataDir },
    );

    await page.goto(`http://localhost:${VITE_PORT}/`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.screenshot({ path: path.join(artifacts, "01-loaded.png"), fullPage: true });

    // 1. shell renders and the bridge mock feeds a ready core
    try {
      await page.getByRole("heading", { name: "早空 Sora" }).waitFor({ timeout: 30000 });
      step("shell renders", true);
    } catch (e) {
      const snippet = (await page.content()).slice(0, 1200);
      throw new Error(`shell render failed; pageErrors=${JSON.stringify(pageErrors)}; content=${snippet}`);
    }

    // 2. WS authed (协议连接 shows authed)
    await page.getByText("authed").first().waitFor({ timeout: 20000 });
    step("websocket authed", true);

    // 3. onboarding wizard: vault -> nickname -> capabilities
    await page.getByText("隐私保险库").first().waitFor({ timeout: 20000 });
    await page.getByText("便捷模式").click();
    await page.getByRole("button", { name: "创建保险库" }).click();
    await page.getByText("称呼（可跳过）").first().waitFor({ timeout: 20000 });
    await page.getByPlaceholder("例如：阿策").fill("阿策");
    await page.getByRole("button", { name: "保存", exact: true }).click();
    await page.getByText("能力透明").first().waitFor({ timeout: 20000 });
    await page.screenshot({ path: path.join(artifacts, "02-wizard-capabilities.png") });
    await page.getByRole("button", { name: "完成引导" }).click();
    await page.getByText("对话（离线核心）").waitFor({ timeout: 20000 });
    step("onboarding wizard completes", true);

    // 4. chat: send -> streamed canned offline reply -> complete
    await page.getByPlaceholder("说点什么…（离线模式不会联网）").fill("你好");
    await page.getByRole("button", { name: "发送" }).click();
    await page.waitForFunction(
      () =>
        document.body.innerText.includes("（离线模式）我听到了") &&
        !document.body.innerText.includes("streaming"),
      { timeout: 20000 },
    );
    await page.screenshot({ path: path.join(artifacts, "03-chat.png"), fullPage: true });
    step("chat round-trip (offline model)", true);

    // 5. settings: diag
    await page.getByRole("button", { name: "读取诊断" }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("core 0.1.1") || document.body.innerText.includes("core e2e"),
      { timeout: 15000 },
    );
    step("settings: diag", true);

    // 6. settings: backup create + verify
    await page.getByRole("button", { name: "创建备份" }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("创建备份") && /backup_id|state-/.test(document.body.innerText),
      { timeout: 20000 },
    );
    const verifyBtns = page.getByRole("button", { name: "校验" });
    await verifyBtns.first().waitFor({ timeout: 20000 });
    await verifyBtns.first().click();
    await page.waitForFunction(() => document.body.innerText.includes("校验：ok=True"), { timeout: 15000 });
    step("settings: backup create + verify", true);
    await page.screenshot({ path: path.join(artifacts, "04-settings-backup.png"), fullPage: true });

    // 7. settings: lineage identity
    await page.getByRole("button", { name: "读取身份" }).click();
    await page.waitForFunction(() => document.body.innerText.includes("instance_state"), { timeout: 15000 });
    step("settings: lineage identity", true);

    // 8. settings: memory search responds
    await page.getByPlaceholder("她记得的关于你的事实…").fill("早空");
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    await page.waitForFunction(
      () => document.body.innerText.includes("没有匹配的记忆") || document.body.innerText.includes("遗忘"),
      { timeout: 15000 },
    );
    step("settings: memory search responds", true);
    await page.screenshot({ path: path.join(artifacts, "05-settings-full.png"), fullPage: true });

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
    vite.kill();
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
