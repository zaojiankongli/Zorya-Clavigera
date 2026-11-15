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
import { coreArgs, coreExe } from "./coreTarget.mjs";
import { mkdirSync, rmSync } from "node:fs";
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

// When set, the journey runs the LEGACY boot path (SORA_SEALED_BOOT=0): the app starts
// on a plaintext database, the staged conversion has no key, and Core records a deferred
// outcome. That is the only shape in which the panel's deferred notice renders, and it
// lost its behavioural watchdog when S4 rewrote the sealed journey (see red-suite doc).
const LEGACY_DEFERRED = process.env.PRIVACY_DEFERRED_LEGACY === "1";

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

// Kill the whole tree, not just the launcher. vite is now a direct child (no pnpm in
// between), but Core spawns children of its own, and `proc.kill()` on Windows would
// leave those holding their ports. Measured on the pnpm-based version: the journey
// printed every PASS and then never exited, because a surviving grandchild kept the
// event loop alive -- the "gate that never returns" failure mode AGENTS.md warns about.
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
  const proc = spawn(coreExe(REPO), coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]), {
    cwd: path.join(REPO, "core"),
    env: {
      ...process.env,
      SORA_PACING: "off",
      ...(LEGACY_DEFERRED ? { SORA_SEALED_BOOT: "0" } : {}),
    },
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
import pathlib, sys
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
# NOTE: no backticks anywhere in this block -- the whole thing is a JS template
# literal, and a stray one terminates it. Measured: it did, with "Unexpected
# identifier". (The old PATHS payload that reported the outcome file's directory was
# DROPPED 2026-10-19: the rewritten journey no longer writes that file, so parsing
# it only to never read it was dead code -- and its absence is no loss, because the
# sealed path consumes the staged conversion instead of faking a failure.)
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
  await prepareState(dataDir);

  console.log("spawning core...");
  const core = await spawnCore(dataDir);
  console.log(`core ready on :${core.port}`);

  const step = (name, ok, detail = "") => {
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
    if (!ok) throw new Error(`E2E step failed: ${name} ${detail}`);
  };
  let panel = null;
  // 分离之后保险库面板在管理端那一页（Core 自己托管的 /admin）：主窗只留聊天与
  // 解锁幕布本身。管理端页面不需要桥，直接读 Core 的会话端点。
  let adminPage = null;
  const dbRow = (target) => target.locator('[data-testid="vault-db-plaintext"], [data-testid="vault-db-encrypted"]');

  // The shell tab switch that makes the panel re-read Core. Measured 2026-10-19: setting
  // settingsTab to the value that is ALREADY current re-renders but does not RE-MOUNT
  // VaultPanel, so the panel keeps its old status and the post-unlock render never happens.
  // A sibling tab in between is what forces the remount. (page is a parameter rather than a
  // closure over the journey's const: that const is declared inside the try block, so a
  // helper defined out here cannot see it -- measured, as "ReferenceError: page is not
  // defined" after every step up to the first panel call had already passed.)
  async function openVaultPanel() {
    // 面板只有管理端那一页有；点开分区会让它重新读一次 vault.status。
    await adminPage.locator('[data-admin-nav-item="memory"]').click();
    await adminPage.locator('[data-testid="vault-panel"]').waitFor({ timeout: 25000 });
    await adminPage.locator(".vault-state").first().waitFor({ timeout: 20000 });
    return adminPage.locator('[data-testid="vault-panel"]');
  }

  const vitePort = await pickFreePort();
  // 直接用 node 起 vite，不经 pnpm：这台机器上 pnpm 只以 corepack 形式存在，
  // 裸名 spawn 在某次运行里就是「就绪探测 60 秒后超时」的全部原因。地址写
  // 地址写 127.0.0.1：Windows 上 localhost 会先解析到 ::1，而这里
  // 监听的是 IPv4。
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
    { cwd: SHELL, stdio: "pipe" },
  );
  let browser = null;
  try {
    await waitForHttp(`http://127.0.0.1:${vitePort}/`, 60000);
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

    await page.goto(`http://127.0.0.1:${vitePort}/`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator("a.brand-mark").waitFor({ timeout: 30000 });
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
    step("shell renders and authed over a privacy vault", true);

    adminPage = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    adminPage.on("pageerror", (e) => pageErrors.push("[admin] " + String(e)));
    await adminPage.goto(`http://127.0.0.1:${core.port}/admin`, {
      waitUntil: "domcontentloaded",
      timeout: 60000,
    });
    await adminPage.locator("[data-admin-app]").waitFor({ timeout: 30000 });
    await adminPage.locator('[data-admin-authed="true"]').waitFor({ timeout: 60000 });

    if (LEGACY_DEFERRED) {
      // WHY THIS MODE EXISTS (coverage restored 2026-10-19).
      //
      // S4 rewrote the sealed path so a privacy vault's staged conversion is consumed in
      // the SAME start after the unlock. That made the old `deferred === 1` render (a
      // still-sealed vault showing the deferred notice) unreachable, and the rewrite only
      // asserted "failed=0 deferred=0" -- so the deferred NOTICE lost its behavioural
      // watchdog. This branch covers it again by running the product with
      // `SORA_SEALED_BOOT=0`: boot proceeds on a plaintext database, the staged
      // conversion has no key, Core records a deferred outcome, and the panel must render
      // exactly one deferred notice and zero failure notices.
      step(
        "the legacy path starts without the unlock screen",
        (await page.locator('[data-testid="vault-unlock-screen"]').count()) === 0,
      );
      panel = await openVaultPanel();
      await sleep(500);
      await adminPage.screenshot({
        path: path.join(artifacts, "privacy-vault-legacy-deferred.png"),
        fullPage: true,
      });
      const deferredNotice = adminPage.locator('[data-testid="vault-convert-deferred"]');
      await deferredNotice.first().waitFor({ timeout: 20000 });
      const deferredCount = await deferredNotice.count();
      const failedCount = await adminPage.locator('[data-testid="vault-convert-failed"]').count();
      step("the legacy start renders the deferred notice", deferredCount === 1, `deferred=${deferredCount}`);
      step(
        "a legacy deferral is not ALSO reported as a failure",
        failedCount === 0 && deferredCount === 1,
        `failed=${failedCount} deferred=${deferredCount}`,
      );
      const dbOnDeferred = (await dbRow(panel).first().innerText()).replace(/\s+/g, " ").trim();
      step(
        "the database stays plaintext while the request defers",
        dbOnDeferred.includes("未加密"),
        dbOnDeferred,
      );
      step("no uncaught page errors", pageErrors.length === 0, JSON.stringify(pageErrors.slice(0, 2)));
      console.log("VAULT_PRIVACY_LEGACY_E2E_OK");
      return 0;
    }

    // PHASE A (rebuilt 2026-10-19, S4). The journey used to begin by navigating the nav
    // directly, which the new default sealed path now blocks: SORA_SEALED_BOOT is ON unless
    // explicitly disabled, so a privacy install that has not been unlocked yet renders the
    // EXCLUSIVE unlock screen (W1), and it intercepts every click (measured: the nav click
    // timed out with "vault-unlock-screen intercepts pointer events").
    //
    // The screen is therefore the first thing asserted here, and W4 is read from the panel
    // BEHIND it -- which is not a workaround but the only moment W4 exists: the staged
    // sentence describes the NEXT start, and once this start unlocks, the conversion has
    // already landed, so the entire conversion block disappears (the panel shows that block
    // only while the database is plaintext).
    const unlockScreen = page.locator('[data-testid="vault-unlock-screen"]');
    // The screen appears when vault.status comes back (一次 hello.ack 之后的
    // 往返), not synchronously with the first render: a fresh packaged Core's
    // first start is one beat slower than the source tree, and an immediate
    // count reads the moment the main view had already rendered. Wait for the
    // screen -- a timeout leaves the page frozen in its real state.
    await unlockScreen.waitFor({ timeout: 20000 });
    step("the sealed window opens on the exclusive unlock screen", (await unlockScreen.count()) === 1);
    // W1: the screen and the app-level banner describe the same window; showing both was the
    // defect, so this asserts the ABSENCE of the banner while the screen is up.
    step("the unlock screen replaces the app-level error banner", (await page.locator(".connection-error").count()) === 0);
    await page.screenshot({ path: path.join(artifacts, "privacy-vault-unlock-screen.png"), fullPage: true });

    // W4, read while the vault is still sealed. The overlay covers the navigation, so the
    // panels are opened with a dispatched click: this is a READ of what the sealed window
    // renders behind the screen, not a simulated journey (the journey is the unlock below).
    await adminPage.locator('[data-admin-nav-item="memory"]').click();
    await adminPage.locator('[data-testid="vault-panel"]').waitFor({ timeout: 25000 });
    await adminPage.locator(".vault-state").first().waitFor({ timeout: 20000 });
    const sealedStaged = adminPage.locator('[data-testid="vault-convert-staged"]');
    await sealedStaged.waitFor({ timeout: 20000 });
    const stagedText = (await sealedStaged.innerText()).replace(/\s+/g, " ").trim();
    step(
      "a privacy vault’s staged conversion says the unlock comes first",
      stagedText.includes("先请你解锁保险库"),
      stagedText.slice(0, 90),
    );
    step("the staged line carries the stable needs-unlock hook", (await sealedStaged.getAttribute("data-needs-unlock")) === "true");
    // Negative control: the OLD unconditional promise must not be used for THIS row. The
    // panel still renders that sentence for a convenience vault, so this is scoped to the
    // element, not to the source.
    step(
      "the plain 'next start’ promise is not used for a privacy vault",
      !stagedText.includes("将在下次启动时把数据库转为加密文件"),
      stagedText.slice(0, 90),
    );
    step(
      "no rollback notice before any conversion has run",
      (await adminPage.locator('[data-testid="vault-conversion-rollback-notice"]').count()) === 0,
    );
    // Unmount the panel before unlocking. Measured on this journey’s first rewritten run
    // (and reproduced in the probe): a mounted panel does NOT re-read `vault.status` on its
    // own, so leaving it up would make the post-unlock readings below show the pre-unlock
    // status -- the very staleness W2/W3 are about, reintroduced by the test.
    await adminPage.locator('[data-admin-nav-item="overview"]').click();
    await adminPage.locator('[data-testid="vault-panel"]').waitFor({ state: "detached", timeout: 10000 });

    await page.locator('[data-testid="vault-unlock-password"]').fill(PASSWORD);
    await page.locator('[data-testid="vault-unlock-submit"]').click();
    await unlockScreen.waitFor({ state: "detached", timeout: 60000 });
    // W2: no stale banner survives the unlock. Measured before S4: the sealed-window sentence
    // was still on screen here and only vanished on the next successful command.
    step("no stale banner survives the unlock", (await page.locator(".connection-error").count()) === 0);

    // The vault panel lives under 隐私与保险库, NOT 数据与工具: an earlier version of this
    // journey took the category from the diag/backup step and then could not find the panel
    // at all. `vault-panel` is the stable anchor ui.e2e.mjs also uses.
    panel = await openVaultPanel();
    await sleep(1000);
    await adminPage.screenshot({ path: path.join(artifacts, "privacy-vault-panel.png"), fullPage: true });

    // W3: the panel’s database row must be TRUE after the unlock. Core fixed the source (the
    // unlock reply used to be built before the completion ran); this asserts the render, which
    // is what the user actually reads.
    const dbAfter = (await dbRow(panel).first().innerText()).replace(/\s+/g, " ").trim();
    step("the panel reports the database as encrypted after the unlock", dbAfter.includes("已加密"), dbAfter);

    // P-02 decision (2026-10-19): the plaintext rollback copy is deleted right after the
    // swap, so after a successful conversion the notice must be ABSENT -- "the copy is
    // gone" is now the property, not "the user is warned about it". The old assertion
    // (notice visible) is exactly what this step used to measure; it would now pass a
    // regression where the archive came back. A leftover that still renders it (crash
    // between swap and delete, or a failed delete) is covered by
    // tests/test_conversion_rollback_notice.py, which plants an archive on purpose.
    step(
      "a successful conversion leaves no plaintext rollback notice",
      (await adminPage.locator('[data-testid="vault-conversion-rollback-notice"]').count()) === 0,
    );

    // PHASE B: the session stays unlocked, and the whole notice set collapses.
    //
    // A deferral is not ALSO reported as a failure. `converted === false` is equally true
    // for "the conversion broke" and for "nothing was attempted because there was no key
    // yet", so the panel once rendered BOTH notices for ONE event -- found by LOOKING at
    // this journey's screenshot on 2026-10-18, not by reasoning about the code.
    //
    // THIS STEP IS THE ONE S4 DROPPED, and the loss was caught by a static guard rather
    // than by a red journey: tests/test_conversion_entrance_ui.py::test_the_journey_that_
    // found_it_still_asserts_it pins (a) the `vault-convert-failed` testid appearing in
    // this file and (b) the wording of this step name. Both counts are asserted, not just
    // the failure count: after the unlock the conversion has LANDED (converted === true,
    // no deferral), so the correct reading here is that NEITHER notice is on screen. The
    // phase that used to render the deferred notice (deferred === 1, on a still-sealed
    // vault) is no longer reachable -- the staged conversion is consumed in this same
    // start -- and that coverage loss is written down in the slice doc, not papered over.
    const failedNotices = await adminPage.locator('[data-testid="vault-convert-failed"]').count();
    const deferredNotices = await adminPage.locator('[data-testid="vault-convert-deferred"]').count();
    step(
      "a deferral is not ALSO reported as a failure",
      failedNotices === 0 && deferredNotices === 0,
      `failed=${failedNotices} deferred=${deferredNotices}`,
    );
    //
    // WHY THE OLD PHASE B WAS DELETED RATHER THAN FIXED. It reloaded the page, wrote only the
    // conversion-OUTCOME file, and then clicked 下次启动时加密数据库 so that an "已记录" line
    // would appear. The sealed path has since made that click unreachable in this state: the
    // conversion this journey stages is consumed on THIS start, so the database is already
    // encrypted and the panel does not render the conversion block at all. Keeping the old
    // assertions would have documented a limitation the product no longer has -- the stale
    // claim this slice exists to remove. What replaces it is the assertion the new state
    // actually supports, plus the reload behaviour (a page reload is not a re-seal).
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator('.connection-state[data-state="authed"]').waitFor({ timeout: 20000 });
    // The page key lives for the session, so a reload must NOT bring the screen back; a screen
    // over a working app would be the same defect pointing the other way.
    step("the unlock screen does not come back over a working session", (await page.locator('[data-testid="vault-unlock-screen"]').count()) === 0);
    // 面板在管理端那一页：主窗 reload 不会重挂它，读到的是重载之前那份 DOM。要让
    // 这一步量到「重载之后数据库仍然加密」，就得连那一页一起重新加载再读。
    await adminPage.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await adminPage.locator('[data-admin-authed="true"]').waitFor({ timeout: 60000 });
    panel = await openVaultPanel();
    await sleep(500);
    await adminPage.screenshot({ path: path.join(artifacts, "privacy-vault-after-reload.png"), fullPage: true });
    const reloadedPanel = (await panel.innerText()).replace(/\s+/g, " ");
    step("the database stays encrypted after a reload", reloadedPanel.includes("已加密"), reloadedPanel.slice(0, 120));
    step(
      "the conversion block is gone once the database is encrypted",
      (await adminPage.locator('[data-testid="vault-convert"]').count()) === 0 &&
        (await adminPage.locator('[data-testid="vault-convert-staged"]').count()) === 0 &&
        (await adminPage.locator('[data-testid="vault-convert-unsupported"]').count()) === 0,
    );
    step("still no stale banner after the reload", (await page.locator(".connection-error").count()) === 0);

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
