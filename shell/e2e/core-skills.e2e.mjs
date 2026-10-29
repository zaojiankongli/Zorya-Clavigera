// Core's skills contract, over the real WebSocket, WITHOUT a browser (P-358).
//
// Why this file exists: the only browser coverage of the skills panel stubs the Tauri
// bridge (`_skills-panel.e2e.mjs`), so `skill.list` / `skill.explain` /
// `skill.competence` had unit tests and nothing else. P-357 bolted two of those calls
// onto `ui.e2e.mjs`, which was already the journey that checks everything once -- this
// takes them back out and gives Core's skills half a home of its own.
//
// No browser, no vite, no page: these are protocol contracts, and a page would only add
// ways for the check to fail for a reason that is not the contract.
//
// WHY THERE IS NO "enabled skill" CASE HERE (measured 2026-10-29): the only production
// writer of a capability is the `skill_write` MODEL TOOL (capability/tools.py:438 ->
// skill_files.py:280 -> upsert_skill_capability). No IPC command creates one, and with
// zero Provider no model ever calls that tool, so over the wire the ONLY reachable
// answer is the no-op below. The success branch is covered one layer down, by unit
// tests that drive the tool and then enable it (test_skill_files.py: skill_write
// registers the skill so competence can ever be earned). Writing that case here would
// mean faking a capability through a command that does not exist.
//
// Usage: node e2e/core-skills.e2e.mjs   (needs core/.venv or a packaged Core via
// SORA_E2E_CORE_EXE and coreTarget.mjs)
import { spawn } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import { randomUUID } from "node:crypto";
// (no os.tmpdir: Core cannot write there on this machine -- see main())
import path from "node:path";
import { fileURLToPath } from "node:url";
import { coreArgs, coreExe } from "./coreTarget.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SHELL = path.resolve(HERE, "..");
const REPO = path.resolve(SHELL, "..");

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitUntil(fn, timeoutMs, label) {
  const t0 = Date.now();
  let lastErr = null;
  while (Date.now() - t0 < timeoutMs) {
    try {
      const value = await fn();
      if (value) return value;
    } catch (error) {
      lastErr = error;
    }
    await sleep(200);
  }
  throw new Error(`timeout waiting for ${label}${lastErr ? `: ${lastErr}` : ""}`);
}

async function spawnCore(dataDir) {
  const proc = spawn(
    coreExe(REPO),
    coreArgs(["--data-dir", dataDir, "--host", "127.0.0.1", "--port", "0"]),
    { cwd: path.join(REPO, "core"), env: { ...process.env }, stdio: ["ignore", "pipe", "pipe"] },
  );
  proc.stdout.setEncoding("utf8");
  let buf = "";
  proc.stdout.on("data", (chunk) => {
    buf += chunk;
  });
  // Capture stderr too: without it a missing READY is indistinguishable from a Core that
  // refused to start, and the first two runs of this file could only say "timeout".
  proc.stderr.setEncoding("utf8");
  let err = "";
  proc.stderr.on("data", (chunk) => {
    err += chunk;
  });
  try {
    await waitUntil(() => (buf.includes("SORA_CORE_READY") ? true : null), 60000, "core READY");
  } catch (cause) {
    throw new Error(`${cause}` + " | stdout: " + buf.slice(-600) + " | stderr: " + err.slice(-600));
  }
  return {
    proc,
    port: Number(buf.match(/port=(\d+)/)[1]),
    token: buf.match(/token=(\S+)/)[1],
  };
}

async function callCore(host, port, token, type, payload) {
  const socket = new WebSocket(`ws://${host}:${port}/ws`);
  const frames = [];
  await new Promise((resolve, reject) => {
    socket.onopen = () => resolve();
    socket.onerror = () => reject(new Error("websocket failed to open"));
  });
  socket.onmessage = (event) => frames.push(JSON.parse(event.data));
  socket.send(JSON.stringify({ type: "auth", payload: { token } }));
  await new Promise((resolve) => {
    socket.onmessage = (event) => {
      frames.push(JSON.parse(event.data));
      resolve();
    };
  });
  const id = randomUUID();
  socket.send(JSON.stringify({ v: 1, revision: 0, id, type, payload }));
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    const reply = frames.find((frame) => frame.reply_to === id);
    if (reply) {
      socket.close();
      return reply;
    }
    await sleep(30);
  }
  socket.close();
  throw new Error(`no reply for ${type}`);
}

function check(label, condition, detail) {
  if (!condition) throw new Error(`${label}: ${detail}`);
  console.log(`PASS  ${label}`);
}

async function main() {
  // Two things this file learned the hard way (both already written down in ui.e2e.mjs):
  //  1. the path must NOT exist yet -- Core bootstraps its own data root, and a
  //     pre-created directory denies file creation to the Core process;
  //  2. it must live UNDER THE REPOSITORY, not %TEMP% -- this machine's %TEMP% is not
  //     writable for the Core child, which showed up as a bare "timeout waiting for core
  //     READY" until stderr was captured (PermissionError [WinError 5]).
  const scratch = path.join(REPO, "output", "e2e-scratch");
  mkdirSync(scratch, { recursive: true });
  const dataDir = path.join(scratch, `skills-${randomUUID().slice(0, 8)}`);
  process.env.TEMP = scratch;
  process.env.TMP = scratch;
  process.env.TMPDIR = scratch;
  const { proc, port, token } = await spawnCore(dataDir);
  try {
    const call = (type, payload) => callCore("127.0.0.1", port, token, type, payload || {});

    // 1. The list is answered, and an empty data root is an EMPTY list, not an error.
    const list = await call("skill.list", {});
    check(
      "skill.list answers skill.state with a capabilities array",
      list.type === "skill.state" && Array.isArray(list.payload?.capabilities),
      JSON.stringify(list).slice(0, 300),
    );

    // 2. An unknown skill is ANSWERED: "没有登记过" is the most useful reply and is not
    //    an input error (the handler's own docstring says so).
    const unknown = await call("skill.explain", { skill_id: "tea" });
    check(
      "skill.explain answers an unknown skill with skill.limit/unknown_skill",
      unknown.type === "skill.limit" &&
        unknown.payload?.reason === "unknown_skill" &&
        unknown.payload?.can_claim === false,
      JSON.stringify(unknown).slice(0, 300),
    );

    // 3. A malformed id IS an input error, and it must not look like an answer.
    const malformed = await call("skill.explain", { skill_id: "../escape" });
    check(
      "skill.explain rejects a malformed id as an error",
      malformed.type === "error",
      JSON.stringify(malformed).slice(0, 300),
    );

    // 4. A missing id is an error too.
    const missing = await call("skill.explain", {});
    check("skill.explain rejects a missing id", missing.type === "error", JSON.stringify(missing).slice(0, 300));

    // 5. The evidence read answers for an unknown skill as well (it is read-only and
    //    "never measured" is a fact, not an error).
    const competence = await call("skill.competence", { skill_id: "tea" });
    check(
      "skill.competence answers skill.competence.state for an unknown skill",
      competence.type === "skill.competence.state",
      JSON.stringify(competence).slice(0, 300),
    );

    // 6. The WRITE half, for the one case that needs no seeded skill: enabling something
    //    never registered is a NO-OP, and the reply has to say so. The handler states the
    //    rule itself -- "a no-op must stay visible: enabling something never registered is
    //    not a success, and saying ok would make a dead control invisible" -- so `applied`
    //    is the field that keeps a dead toggle from looking alive.
    const enableUnknown = await call("skill.enable", { skill_id: "tea" });
    check(
      "skill.enable on an unknown skill is a visible no-op (applied=false, cannot claim)",
      enableUnknown.type === "skill.state" &&
        enableUnknown.payload?.applied === false &&
        enableUnknown.payload?.can_claim === false &&
        enableUnknown.payload?.needs_practice === true,
      JSON.stringify(enableUnknown).slice(0, 400),
    );

    // 7. And disabling it is the same no-op -- not an error, and not a success.
    const disableUnknown = await call("skill.disable", { skill_id: "tea" });
    check(
      "skill.disable on an unknown skill is a visible no-op too",
      disableUnknown.type === "skill.state" &&
        disableUnknown.payload?.applied === false &&
        disableUnknown.payload?.can_claim === false,
      JSON.stringify(disableUnknown).slice(0, 400),
    );

    // 8. Neither write invented a capability: the list is still empty. A no-op that
    //    leaves a row behind would be the same lie in the database instead of the reply.
    const afterWrites = await call("skill.list", {});
    const before = Array.isArray(list.payload?.capabilities) ? list.payload.capabilities.length : -1;
    const now = Array.isArray(afterWrites.payload?.capabilities) ? afterWrites.payload.capabilities.length : -2;
    check(
      "the no-op writes created no capability (the list did not grow)",
      before === now && before >= 0,
      `before=${before} now=${now}`,
    );

    console.log("CORE_SKILLS_E2E_OK");
  } finally {
    proc.kill();
    // A locked scratch directory is NOT a contract failure: the first run of this file
    // printed CORE_SKILLS_E2E_OK and still exited 1 because Windows held a handle on the
    // data root. Retry, then warn -- never fail the run over cleanup.
    await sleep(300);
    try {
      rmSync(dataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
    } catch (error) {
      console.error(`warning: could not remove ${dataDir}: ${error}`);
    }
  }
}

main().catch((error) => {
  console.error("core skills e2e failed:", error);
  process.exitCode = 1;
});
