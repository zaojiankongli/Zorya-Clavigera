// Privacy-vault UI journey: does the panel TELL THE TRUTH about conversion?
//
// WHY THIS EXISTS
// ---------------
// Two separate claims were reasoned about but never rendered:
//   1. with a staged conversion on a PRIVACY vault, the panel shows the deferred
//      notice ("已记录，但上次启动时无法完成…") -- asserted since round 73 and carried
//      unverified for two rounds;
//   2. the conversion entrance is WITHHELD for a privacy vault, because it is sealed
//      at startup so a staged request can never land.
// Both depend on a v-if/v-else-if chain, and reading a chain is not the same as
// rendering it. This journey boots a REAL Core over a real privacy vault and asserts
// what actually appears.
//
// The vault and the marker are created by Python before Core starts, so the journey
// does not depend on the onboarding wizard (a privacy vault means onboarding is
// already complete).
//
// Usage: node e2e/vault-privacy.e2e.mjs
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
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

const PASSWORD = "correct horse battery staple";

async function pickFreePort() {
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

// Kill the whole tree, not just the launcher: `pnpm dev` starts vite as a CHILD, and
// `proc.kill()` on Windows leaves that grandchild holding the port. Measured: the
// first version of this journey printed every PASS and then never exited, because the
// surviving vite kept the event loop alive -- the "gate that never returns" failure
// mode AGENTS.md warns about.
function killTree(proc) {
  if (!proc || proc.pid === undefined) return;
  try {
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/pid", String(proc.pid), "/T", "/F"], { stdio: "ignore" });
    } else {
      proc.kill("SIGKILL");
    }
  } catch {
    /* best effort: a cleanup failure must not mask the journey result */
  }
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
    env: { ...process.env, SORA_PACING: "off" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  proc.stdout.setEncoding("utf8");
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
  return { proc, port, token, output: buf };
}

// Creates a plaintext database, a PRIVACY vault, and a staged conversion marker --
// exactly the legacy state in which a privacy install has a queued conversion.
function prepareState(dataDir) {
  const venvPy = path.join(REPO, "core", ".venv", "Scripts", "python.exe");
  const script = `
import json, pathlib, sys
sys.path.insert(0, r"${path.join(REPO, "core", "src")}")
from sora.application.onboarding import OnboardingService
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import stage_conversion
import asyncio

paths = resolve_paths(data_dir=pathlib.Path(r"${dataDir}"), cache_dir=pathlib.Path(r"${dataDir}") / "cache")
paths.root.mkdir(parents=True, exist_ok=True)
paths.backups.mkdir(parents=True, exist_ok=True)

async def build():
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    # A privacy vault alone does NOT finish onboarding: the wizard's backdrop stayed
    # up and swallowed every click (measured -- the first version of this journey
    # assumed vault existence was enough). Drive the real service through the same
    # steps the wizard does, so the prepared state matches what the UI expects.
    vault = Vault(paths.vault_path)
    onboarding = OnboardingService(engine=engine, paths=paths, vault=vault)
    await onboarding.ensure_schema()
    await onboarding.set_vault(mode="privacy", password=${JSON.stringify(PASSWORD)})
    await onboarding.set_nickname(nickname="e2e")
    await onboarding.ack_capabilities()
    await onboarding.complete()
    await dispose_engine(engine)

asyncio.run(build())
# set_vault already created the vault file (it is the wizard's own step), so there is
# nothing to create here -- calling create_privacy again raises VaultAlreadyExistsError.
stage_conversion(paths, confirm_plaintext_expiry=True)
print("PREPARED", paths.db_path.exists(), paths.vault_path.exists())
# Report the real paths so the journey does not have to guess where Core keeps the
# outcome file: "backups" is a SIBLING of the data dir, not a child of it. (No
# backticks in here -- this whole block is a JS template literal, and a stray one
# would terminate it. Measured: it did, with "Unexpected identifier".)
print("PATHS " + json.dumps({
    "backups": str(paths.backups),
    "db": str(paths.db_path),
}))
`;
  return new Promise((resolve, reject) => {
    const p = spawn(venvPy, ["-c", script], { cwd: path.join(REPO, "core"), stdio: ["ignore", "pipe", "pipe"] });
    let out = "";
    p.stdout.on("data", (d) => (out += d));
    p.stderr.on("data", (d) => (out += d));
    p.on("exit", (code) => (code === 0 && out.includes("PREPARED") ? resolve(out) : reject(new Error(out))));
  });
}

async function waitForHttp(url, timeoutMs) {
  return waitUntil(async () => {
    const r = await fetch(url);
    return r.ok ? true : false;
  }, timeoutMs, url);
}

async function main() {
  const artifacts = path.join(REPO, "dist", "vault-privacy-e2e");
  mkdirSync(artifacts, { recursive: true });
  const scratch = path.join(REPO, "output", "e2e-scratch");
  mkdirSync(scratch, { recursive: true });
  const dataDir = path.join(scratch, `priv-${randomUUID().slice(0, 8)}`);
  process.env.TEMP = scratch;
  process.env.TMP = scratch;
  process.env.TMPDIR = scratch;

  console.log("preparing privacy vault + staged conversion...");
  const prepOutput = await prepareState(dataDir);
  const pathsLine = prepOutput.split("\n").find((l) => l.includes("PATHS "));
  const paths = JSON.parse(pathsLine.slice(pathsLine.indexOf("PATHS ") + "PATHS ".length));
  // sora.store.backup.CONVERSION_OUTCOME_FILE -- kept in step with the source constant.
  const outcomeFile = path.join(paths.backups, "last-conversion-outcome.json");

  console.log("spawning core...");
  const core = await spawnCore(dataDir);
  console.log(`core ready on :${core.port}`);

  const step = (name, ok, detail = "") => {
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
    if (!ok) throw new Error(`E2E step failed: ${name} ${detail}`);
  };

  const vitePort = await pickFreePort();
  const vite = spawn("pnpm", ["dev", "--port", String(vitePort), "--strictPort"], {
    cwd: SHELL,
    shell: true,
    stdio: "pipe",
  });
  let browser = null;
  try {
    await waitForHttp(`http://localhost:${vitePort}/`, 60000);
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const pageErrors = [];
    page.on("pageerror", (e) => pageErrors.push(String(e)));

    await page.exposeFunction("soraTestHealth", async () => {
      const response = await fetch(`http://127.0.0.1:${core.port}/health`);
      return await response.json();
    });
    await page.addInitScript(
      ({ port, token, dataDir }) => {
        const status = {
          phase: "ready",
          ready: { version: "e2e", protocol_v: 1, token, host: "127.0.0.1", port, data_dir: dataDir },
          error: null,
          restarts: 0,
        };
        window.isTauri = true;
        window.__TAURI_INTERNALS__ = {
          transformCallback: (cb) => cb,
          invoke: async (cmd) => {
            if (cmd === "core_status" || cmd === "core_restart") return status;
            if (cmd === "core_health") return window.soraTestHealth();
            if (cmd === "toggle_float_window") return true;
            if (cmd === "provider_config_get") return {};
            if (cmd === "provider_config_set") return [];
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
    await page.locator("a.brand-mark").waitFor({ timeout: 30000 });
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
    step("shell renders and authed over a privacy vault", true);

    // Onboarding is complete (the vault exists), so settings is reachable directly.
    // The vault panel lives under 隐私与保险库, NOT 数据与工具: an earlier version of
    // this journey took the category from the diag/backup step and then could not find
    // the panel at all. `vault-panel` is the stable anchor ui.e2e.mjs also uses.
    await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "设置" }).click();
    await page.locator('div[aria-label="设置分类"]').getByRole("button", { name: "隐私与保险库" }).click();
    await page.locator('[data-testid="vault-panel"]').waitFor({ timeout: 25000 });
    // Wait for Core's vault.status reply to populate the panel.
    await page.locator(".vault-state").first().waitFor({ timeout: 20000 });
    await sleep(1000);
    await page.screenshot({ path: path.join(artifacts, "privacy-vault-panel.png"), fullPage: true });

    const deferred = await page.locator('[data-testid="vault-convert-deferred"]').count();
    const unsupported = await page.locator('[data-testid="vault-convert-unsupported"]').count();
    const realButton = await page.locator('[data-testid="vault-convert"]').count();
    const failed = await page.locator('[data-testid="vault-convert-failed"]').count();
    const staged = await page.locator('[data-testid="vault-convert-staged"]').count();
    console.log(
      `panel state: deferred=${deferred} unsupported=${unsupported} button=${realButton} ` +
        `failed=${failed} staged=${staged}`,
    );

    // The claim carried unverified since round 73: the deferred notice RENDERS.
    step("privacy + staged conversion shows the deferred notice", deferred === 1, `deferred=${deferred}`);
    // Found BY looking at this journey's screenshot (2026-10-18): the same event was
    // reported twice, once as a failure ("上次转换未能完成… 重试将再次安排在下次启动时
    // 进行") and once as a deferral. A deferral means nothing was attempted, so calling
    // it a failure is the contradiction this asserts against.
    step("a deferral is not ALSO reported as a failure", failed === 0, `failed=${failed}`);
    // And it must not offer an action that cannot land.
    step("no conversion button is offered for a privacy vault", realButton === 0, `button=${realButton}`);
    // It must not claim the request is simply queued for next start.
    step("the panel does not show the plain 'staged for next start' line", staged === 0, `staged=${staged}`);

    const text = await page.locator('[data-testid="vault-convert-deferred"]').innerText();
    step(
      "the notice names the privacy vault and avoids the wrong remedy",
      text.includes("隐私") && !text.includes("请先解锁"),
      text.replace(/\s+/g, " ").slice(0, 96),
    );

    // PHASE B: a REAL failure outcome, rendered.
    //
    // Found by rendering the deferral: the notice used to interpolate Core's raw
    // English error into the middle of a Chinese sentence, giving
    // "上次转换未能完成: conversion failed: [Errno 21] Is a directory…。重试将再次安排…"
    // The payload here is written in Core's exact shape (see backup.py's
    // _record_conversion_outcome); Core's own writer is covered by the Python tests.
    // The render is what this phase verifies.
    writeFileSync(
      outcomeFile,
      JSON.stringify(
        {
          at: new Date().toISOString(),
          converted: false,
          deferred: false,
          error: "conversion failed: [Errno 21] Is a directory: 'state.db.enc-candidate'",
        },
        null,
        2,
      ),
    );
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
    await page.locator('nav[aria-label="主要导航"]').getByRole("button", { name: "设置" }).click();
    await page.locator('div[aria-label="设置分类"]').getByRole("button", { name: "隐私与保险库" }).click();
    await page.locator('[data-testid="vault-panel"]').waitFor({ timeout: 25000 });
    await page.locator('[data-testid="vault-convert-failed"]').waitFor({ timeout: 20000 });
    await page.screenshot({ path: path.join(artifacts, "privacy-vault-failed.png"), fullPage: true });

    const failedText = (await page.locator('[data-testid="vault-convert-failed"]').innerText()).replace(/\s+/g, " ");
    const reasonText = (await page.locator('[data-testid="vault-convert-failed-reason"]').innerText()).replace(/\s+/g, " ");
    step("a real failure renders its own notice", failedText.includes("上次转换未能完成"), failedText.slice(0, 72));
    // The error text and the sentence must not be entangled: a Chinese reader cannot
    // parse an English exception mid-sentence.
    step(
      "the primary sentence carries no raw English error text",
      !/conversion failed|Errno|Is a directory/.test(failedText),
      failedText.slice(0, 110),
    );
    // But the diagnostic value must survive: it is kept, clearly labelled.
    step(
      "the raw reason is kept on its own labelled line",
      reasonText.includes("技术原因") && reasonText.includes("conversion failed"),
      reasonText.slice(0, 110),
    );
    // A failure replaces the deferral; both must not show for one event.
    const deferredAfter = await page.locator('[data-testid="vault-convert-deferred"]').count();
    step("the deferral notice is gone once a real failure is recorded", deferredAfter === 0, `deferred=${deferredAfter}`);

    step("no uncaught page errors", pageErrors.length === 0, JSON.stringify(pageErrors.slice(0, 2)));
    // Same shape as ui.e2e.mjs's UI_E2E_OK: one stable machine marker the runner can
    // require, so "passed" is not inferred from the absence of an error.
    console.log("VAULT_PRIVACY_E2E_OK");
    return 0;
  } finally {
    if (browser) await browser.close().catch(() => {});
    killTree(vite);
    killTree(core.proc);
    // Remove this run's data root. The other journeys leave theirs behind, which is
    // how output/e2e-scratch accumulated hundreds of directories; a new journey has no
    // reason to add to that.
    await sleep(500);
    try {
      rmSync(dataDir, { recursive: true, force: true });
    } catch {
      /* a locked file on Windows is not worth failing the journey for */
    }
  }
}

// Exit explicitly. Even with the tree killed, a lingering handle can keep node's event
// loop alive, and a gate that reports PASS and then hangs is worse than one that fails.
main()
  .then((code) => process.exit(code ?? 0))
  .catch((e) => {
    console.error("VAULT_PRIVACY_E2E_FAILED");
    console.error(String(e).slice(0, 3000));
    process.exit(1);
  });
