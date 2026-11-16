/**
 * Focused check for the skills panel (C4/H5, spec §15).
 *
 * Deliberately standalone rather than folded into `ui.e2e.mjs`: that file is
 * another slice's in-flight work and currently fails earlier, on the backup
 * panel. This harness stubs only what this panel needs and asserts its own
 * contract, so a failure here means the panel broke, not the suite.
 *
 * It also encodes three things that cost real debugging time and are easy to
 * get wrong in a shell harness:
 *   - the shell assigns `socket.onmessage` AFTER construction and sends `auth`
 *     from `onopen`, so a stub that only dispatches from `addEventListener` (or
 *     greets from a constructor microtask) never authenticates and every later
 *     `send` rejects with "早空暂时没有连接";
 *   - onboarding must be exactly `"completed"` (onboarding.py:23) or the
 *     backdrop stays up and intercepts every click;
 *   - an array captured by `addInitScript` is a *copy*. Assertions must read
 *     the page-side array, or they silently pass on an empty list.
 *
 * Run from shell/:  node e2e/_skills-panel.e2e.mjs
 */
import { chromium } from "playwright";
import { createServer } from "vite";

const ROWS = [
  // Enabled and claimable: "she can actually do this".
  { capability_id: "c1", name: "skill:tea", version: "1", status: "enabled",
    risk: "medium", confidence: 0.8, can_claim: true },
  // Enabled but never measured: Core's two gates disagree. This is the state
  // the whole panel exists to show, and it must not look like "off".
  { capability_id: "c2", name: "skill:coffee", version: "1", status: "enabled",
    risk: "low", confidence: null, can_claim: false },
  // Practised well then stopped by the user: high confidence, no claim.
  { capability_id: "c3", name: "skill:notes", version: "1", status: "disabled",
    risk: "medium", confidence: 0.95, can_claim: false },
];

// One explanation per row the panel can ask about. The three are deliberately
// *different* reasons: a panel that printed a fixed sentence would pass a
// single-row check and still be useless, which is the bug this covers.
const LIMITS = {
  coffee: {
    skill_id: "coffee", known: true, can_claim: false, reason: "never_measured",
    detail: "步骤学会了，但一次都没试过，所以没有把握可声称。",
    status: "enabled", confidence: null, measured: false, threshold: 0.6,
    capability_id: "c2",
  },
  notes: {
    skill_id: "notes", known: true, can_claim: false, reason: "not_enabled",
    detail: "技能还没被启用，所以她不能声称会做。",
    status: "disabled", confidence: 0.95, measured: true, threshold: 0.6,
    capability_id: "c3",
  },
};

// The counts behind each verdict (skill.competence → `skill.competence.state`).
// `coffee` has never been tried, so every count is 0 and `last_verified_at` is
// null; `notes` has a real record.
//
// `known_limits` is real data now (Core derives it from the same fields the claim
// gate refuses for), so each fixture carries exactly the limits its own state
// implies -- not an empty array standing in for "never checked":
//   coffee: enabled, never measured        -> ["never_measured"]
//   notes : disabled, measured, above gate -> ["not_enabled"]
// `unavailable_fields` is down to two: environment_profile and calibration_error
// still have no column in Core's schema.
const COMPETENCES = {
  coffee: {
    skill_id: "coffee", known: true, capability_id: "c2", status: "enabled",
    version: "1", confidence: null, measured: false, threshold: 0.6,
    trial_count: 0, success_count: 0, failure_count: 0,
    partial_success_count: 0, consecutive_failures: 0,
    last_verified_at: null, requested_environment: null,
    environment_profile: null,
    known_limits: ["never_measured"],
    unavailable_fields: ["environment_profile", "calibration_error"],
  },
  notes: {
    skill_id: "notes", known: true, capability_id: "c3", status: "disabled",
    version: "1", confidence: 0.95, measured: true, threshold: 0.6,
    trial_count: 4, success_count: 3, failure_count: 1,
    partial_success_count: 0, consecutive_failures: 0,
    last_verified_at: "2026-10-17T09:00:00Z", requested_environment: null,
    environment_profile: null,
    known_limits: ["not_enabled"],
    unavailable_fields: ["environment_profile", "calibration_error"],
  },
};

const server = await createServer({ server: { port: 0 }, logLevel: "silent" });
await server.listen();
const base = server.resolvedUrls.local[0];
const browser = await chromium.launch();
const page = await browser.newPage();

const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
// Read from the page, never from a Node-side array: addInitScript receives a
// copy, so a Node-side `sent` stays empty however many requests go out.
const sent = () => page.evaluate(() => globalThis.__SENT ?? []);

await page.addInitScript(({ rows, limits, competences }) => {
  // 技能面板现在住在管理端那一页（Core 自己托管的 /admin，ADR-06a）。那一页取会话
  // 走 HTTP 的 /admin/session，命令仍走同源的 WebSocket——所以既要替换 WebSocket，
  // 也要给出一个会话应答；缺了后者，页面连「已鉴权」都到不了。
  const realFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : input?.url ?? "";
    if (url.endsWith("/admin/session")) {
      return new Response(JSON.stringify({ token: "t" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    return realFetch(input, init);
  };
  globalThis.isTauri = false;
  globalThis.__TAURI_INTERNALS__ = {
    invoke: async (command) => {
      if (command === "core_status") {
        return { phase: "ready", error: null,
          ready: { host: "127.0.0.1", port: 1, token: "t", version: "0", data_dir: "" } };
      }
      if (command === "core_start") return null;
      throw new Error(`unsupported bridge call: ${command}`);
    },
    transformCallback: (cb) => cb,
  };

  class FakeSocket {
    static OPEN = 1;
    constructor() {
      this.readyState = 1;
      this.listeners = {};
      // Greet on a macrotask, and again on `auth`: the shell assigns `onopen`
      // and `onmessage` synchronously right after construction, so a
      // constructor microtask would race them and the greeting would vanish.
      setTimeout(() => { this.onopen?.(); this.#greet(); }, 0);
    }
    #greet() {
      this.#emit({ type: "hello.ack", payload: {} });
      this.#emit({ type: "onboarding.state", payload: {
        state: "completed", vault_mode: "convenience", vault_exists: true,
        nickname: "小饶", providers: {}, sqlite_vec: null, data_dir: "" } });
      this.#emit({ type: "health.state", payload: {
        status: "ok", db_ok: true, providers: {}, core_version: "0" } });
    }
    // Two channels are load-bearing and must stay separate: `onmessage` carries
    // the unsolicited pushes (hello/onboarding/health), while each in-flight
    // `send` awaits its own reply through `addEventListener("message")`. A stub
    // that no-ops addEventListener resolves the greeting but hangs every
    // promise, which looks exactly like "the panel never got data".
    #emit(msg) {
      const event = { data: JSON.stringify(msg) };
      if (this.onmessage) this.onmessage(event);
      for (const fn of this.listeners.message ?? []) fn(event);
    }
    addEventListener(kind, fn) { (this.listeners[kind] ??= []).push(fn); }
    removeEventListener(kind, fn) {
      this.listeners[kind] = (this.listeners[kind] ?? []).filter((f) => f !== fn);
    }
    send(raw) {
      const req = JSON.parse(raw);
      globalThis.__SENT.push({ type: req.type, payload: req.payload });
      if (req.type === "auth") { this.#greet(); return; }
      // `skill.explain` is the one skill command that answers with a DIFFERENT
      // event (`skill.limit`) and a different payload shape. Answering it with
      // `skill.state` would leave the request unresolved and the panel would
      // just hang on "为什么" -- so the stub mirrors Core's real contract here.
      if (req.type === "skill.explain") {
        const id = req.payload?.skill_id;
        queueMicrotask(() => this.#emit({
          type: "skill.limit", reply_to: req.id, payload: limits[id] ?? {
            skill_id: id, known: false, can_claim: false, reason: "unknown_skill",
            detail: "这个技能没有登记过。", status: null, confidence: null,
            measured: false, threshold: 0.6, capability_id: null,
          } }));
        return;
      }
      // `skill.competence` answers with `skill.competence.state` (the counts
      // behind a verdict), which is a third shape. Without this branch the
      // generic `skill.*` fallback below would answer `skill.state` and the
      // panel would wait forever on a reply that never comes -- the failure
      // looks like "the numbers never appear", not like a mock bug.
      if (req.type === "skill.competence") {
        const id = req.payload?.skill_id;
        queueMicrotask(() => this.#emit({
          type: "skill.competence.state", reply_to: req.id,
          payload: competences[id] ?? {
            skill_id: id, known: false, capability_id: null, status: null,
            version: null, confidence: null, measured: false, threshold: 0.6,
            trial_count: 0, success_count: 0, failure_count: 0,
            partial_success_count: 0, consecutive_failures: 0,
            last_verified_at: null, requested_environment: null,
            environment_profile: null,
            // An unknown skill's limit is that it does not exist -- named, not an
            // empty array (which would mean "no limit applies").
            known_limits: ["unknown_skill"],
            unavailable_fields: ["environment_profile", "calibration_error"],
          } }));
        return;
      }
      // Every other skill command answers with a fresh `skill.state` (Core's
      // contract in ipc/handlers/inner.py), so the panel re-reads rather than
      // patching a local list.
      const isSkill = String(req.type).startsWith("skill.");
      const payload = isSkill ? { capabilities: rows } : {};
      queueMicrotask(() => this.#emit({
        type: isSkill ? "skill.state" : "ack", payload, reply_to: req.id }));
    }
    close() {}
  }
  globalThis.WebSocket = FakeSocket;
  globalThis.__SENT = [];
}, { rows: ROWS, limits: LIMITS, competences: COMPETENCES });

const results = [];
const check = (name, ok, detail = "") => {
  results.push({ name, ok });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || !detail ? "" : `  — ${detail}`}`);
};

try {
  await page.goto(base + "admin.html", { waitUntil: "load" });
  await page.locator("[data-admin-app]").waitFor({ timeout: 20000 });
  await page.locator('[data-admin-authed="true"]').waitFor({ timeout: 20000 });

  // Open through the real navigation, not a direct mount.
  await page.locator('[data-admin-nav-item="autonomy"]').click();
  await page.waitForSelector(".skills-card", { timeout: 10000 });
  check("nav entry opens the skills panel", true);

  const before = await sent();
  check("panel sends skill.list on open",
    before.some((s) => s.type === "skill.list"),
    JSON.stringify(before.map((s) => s.type)));

  const rows = page.locator(".skills-row");
  const count = await rows.count();
  check("renders one row per skill", count === 3, `got ${count}`);

  const text = await page.locator(".skills-card").innerText();

  // `skill:` is a ledger key, not something to show a person.
  check("strips the skill: prefix",
    text.includes("tea") && !text.includes("skill:tea"));

  // The two Core gates are shown as two separate words.
  check("enabled + claimable reads as ready", text.includes("可以帮上忙"));
  check("enabled but unmeasured reads as untried", text.includes("还没试过"));
  check("disabled reads as stopped", text.includes("已停用"));

  // A million-dollar distinction: null means "never measured", NOT 0.
  // Assert per-row rather than on the card's whole text: "80%" contains the
  // substring "0%", so a card-wide `!includes("0%")` fails for the wrong reason.
  const unmeasured = await rows.nth(1).innerText();
  check("null confidence is not rendered as a score",
    unmeasured.includes("未测过") && !/\d+%/.test(unmeasured), unmeasured.replace(/\n/g, " | "));

  // 0.95 must not round up to 100.
  check("confidence renders as a percentage",
    text.includes("80%") && text.includes("95%"));

  await rows.nth(2).getByRole("button", { name: "启用" }).click();
  await page.waitForTimeout(150);
  const on = (await sent()).findLast((s) => s.type === "skill.enable");
  check("enable sends skill.enable with the bare id",
    on?.payload?.skill_id === "notes", JSON.stringify(on?.payload));

  await rows.nth(0).getByRole("button", { name: "停用" }).click();
  await page.waitForTimeout(150);
  const off = (await sent()).findLast((s) => s.type === "skill.disable");
  check("disable sends skill.disable with the bare id",
    off?.payload?.skill_id === "tea", JSON.stringify(off?.payload));

  // Delete is two-step. `skill.delete` removes the SKILL.md, the capability row,
  // every trial and the competence profile -- there is no undo -- so one click
  // must not be enough. This asserts the negative first: the first click must
  // NOT send anything.
  await rows.nth(1).getByRole("button", { name: "删除" }).click();
  await page.waitForTimeout(150);
  const premature = (await sent()).findLast((s) => s.type === "skill.delete");
  check("the first click does not delete", premature === undefined,
    premature ? JSON.stringify(premature.payload) : "");

  // The button is replaced by a confirm/cancel pair, and the row explains what
  // is lost. The warning is the part a user reads before confirming.
  const warning = rows.nth(1).locator(".skills-delete-warning");
  check("the confirm step says the practice record goes too",
    (await warning.count()) === 1);
  const warningText = await warning.innerText();
  check("the warning names the lost evidence",
    warningText.includes("把握") && warningText.includes("撤销"), warningText);

  // Cancel must return the row to its normal state and still send nothing.
  await rows.nth(1).getByRole("button", { name: "取消" }).click();
  await page.waitForTimeout(150);
  check("cancel sends nothing",
    (await sent()).findLast((s) => s.type === "skill.delete") === undefined);
  check("cancel restores the 删除 button",
    (await rows.nth(1).getByRole("button", { name: "删除" }).count()) === 1);

  // Now the real confirmation.
  await rows.nth(1).getByRole("button", { name: "删除" }).click();
  await page.waitForTimeout(100);
  await rows.nth(1).getByRole("button", { name: "确认删除？" }).click();
  await page.waitForTimeout(200);
  const del = (await sent()).findLast((s) => s.type === "skill.delete");
  check("confirming sends skill.delete with the bare id",
    del?.payload?.skill_id === "coffee", JSON.stringify(del?.payload));

  // "Why can't she?" -- the §12 explanation, end to end.
  //
  // Only un-claimable rows offer it: asking why she *can* do something is not a
  // question. `tea` is claimable, so it must have no button.
  const whyButtons = await page.getByRole("button", { name: "为什么" }).count();
  check("only un-claimable rows offer 为什么", whyButtons === 2, `got ${whyButtons}`);
  const teaRow = await rows.nth(0).innerText();
  check("a claimable row offers no 为什么", !teaRow.includes("为什么"));

  await rows.nth(1).getByRole("button", { name: "为什么" }).click();
  await page.waitForSelector(".skills-why", { timeout: 5000 });
  const asked = (await sent()).findLast((s) => s.type === "skill.explain");
  check("为什么 sends skill.explain with the bare id",
    asked?.payload?.skill_id === "coffee", JSON.stringify(asked?.payload));

  const why = await rows.nth(1).locator(".skills-why").innerText();
  check("shows Core's own sentence, not a locally invented one",
    why.includes("一次都没试过"), why);
  check("the explanation carries its reason for styling",
    await rows.nth(1).locator(".skills-why").getAttribute("data-reason") === "never_measured");

  // The load-bearing check: a *second* row must get its own answer. A panel
  // that hardcoded one sentence would pass everything above and still be
  // exactly the bug -- "why" that cannot distinguish "never tried" from
  // "you switched it off".
  await rows.nth(2).getByRole("button", { name: "为什么" }).click();
  await page.waitForTimeout(150);
  const why2 = await rows.nth(2).locator(".skills-why").innerText();
  check("a different row gets a different reason",
    why2.includes("还没被启用") && !why2.includes("一次都没试过"), why2);

  // "记录" -- the counts behind the verdict (§12 get_competence), end to end.
  //
  // This is the check that makes the mock's `skill.competence` branch load-
  // bearing: without that branch the generic `skill.*` fallback answers
  // `skill.state`, no `.skills-record` ever appears, and the wait below times
  // out. So a green run here proves the panel really calls Core and renders
  // what comes back.
  // 限定在技能卡里数：管理端那一页还有别的面板，页面级的「记录」不只这三个。
  const recordButtons = await page.locator(".skills-card").getByRole("button", { name: "记录" }).count();
  check("every row offers 记录", recordButtons === 3, `got ${recordButtons}`);

  await rows.nth(1).getByRole("button", { name: "记录" }).click();
  await page.waitForSelector(".skills-record", { timeout: 5000 });
  const askedRecord = (await sent()).findLast((s) => s.type === "skill.competence");
  check("记录 sends skill.competence with the bare id",
    askedRecord?.payload?.skill_id === "coffee", JSON.stringify(askedRecord?.payload));

  const record = rows.nth(1).locator(".skills-record");
  check("the record reports the real trial count",
    await record.getAttribute("data-trials") === "0");
  check("an unmeasured skill is marked unmeasured, not zero",
    await record.getAttribute("data-measured") === "false");
  const recordText = await record.innerText();
  check("zero trials reads as 'never tried', not as a score",
    recordText.includes("一次都没试过"), recordText);
  check("the record says it was never verified",
    recordText.includes("还没验证过"), recordText);

  // The unmeasurable fields must be *named*. Core cannot represent
  // calibration_error or known_limits, and silently omitting them would read as
  // "checked, nothing to report".
  check("the unmeasurable fields are named, not hidden",
    recordText.includes("校准") === false && recordText.includes("测不了"), recordText);
  check("calibration_error is reported as unavailable, never as 0",
    recordText.includes("calibration_error"), recordText);
  // The still-unrepresentable fields must be *named*. Core cannot represent
  // calibration_error or environment_profile, and silently omitting them would
  // read as "checked, nothing to report".
  check("the unmeasurable fields are named, not hidden",
    recordText.includes("校准") === false && recordText.includes("测不了"), recordText);
  check("calibration_error is reported as unavailable, never as 0",
    recordText.includes("calibration_error"), recordText);
  // known_limits is NOT unavailable any more: it is derived data, and it must
  // not be lumped in with the fields that have no source.
  check("known_limits is no longer reported as unavailable",
    recordText.includes("known_limits") === false, recordText);
  check("the applied limits are shown for this row",
    await record.getAttribute("data-limits") === "1"
      && recordText.includes("never_measured"), recordText);

  // A second row must get its own numbers: a panel that hardcoded one record
  // would pass everything above.
  await rows.nth(2).getByRole("button", { name: "记录" }).click();
  await page.waitForTimeout(200);
  const record2 = rows.nth(2).locator(".skills-record");
  check("a different row gets its own trial count",
    await record2.getAttribute("data-trials") === "4");
  const record2Text = await record2.innerText();
  check("a measured skill shows its successes and failures",
    record2Text.includes("试过 4 次") && record2Text.includes("成 3") && record2Text.includes("败 1"),
    record2Text);
  check("a measured skill reports when it was verified",
    record2Text.includes("上次验证"), record2Text);
  check("a different row gets its own limit, not the first row's",
    await record2.getAttribute("data-limits") === "1"
      && record2Text.includes("not_enabled")
      && !record2Text.includes("never_measured"), record2Text);

  check("no uncaught page errors", errors.length === 0, errors.join("; "));
} catch (e) {
  check("harness ran to completion", false, String(e?.message ?? e));
}

await page.screenshot({ path: "dist/skills-panel.png", fullPage: true }).catch(() => {});
await browser.close();
await server.close();

const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed}/${results.length} checks passed`);
console.log("screenshot: shell/dist/skills-panel.png");
// The marker the perf gate greps for; printed only when every check passed.
if (!failed) console.log("SKILLS_PANEL_E2E_OK");
process.exit(failed ? 1 : 0);
