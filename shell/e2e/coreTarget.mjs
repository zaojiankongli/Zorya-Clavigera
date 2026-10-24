// P-166: ONE place that decides WHICH Core the browser journeys drive.
//
// Before this, nine journeys each hardcoded `core/.venv/Scripts/python.exe`, so the
// packaged binary could only be exercised by whatever happened to be converted by
// hand (memory.e2e.mjs, P-165). A journey that can only run against the source tree
// cannot tell you whether the artifact a person installs still works.
//
// SORA_E2E_CORE_EXE names ONE executable (a path, not a command line): the run-tail
// (--data-dir/--host/--port) is assembled by the caller, so two runs can never share
// a data directory by accident.
import path from "node:path";

let announced = false;

export function coreExe(repoRoot) {
  const packaged = (process.env.SORA_E2E_CORE_EXE || "").trim();
  if (packaged) {
    if (!announced) {
      announced = true;
      console.log("E2E_TARGET packaged=" + packaged);
    }
    return packaged;
  }
  return path.join(repoRoot, "core", ".venv", "Scripts", "python.exe");
}

export function coreArgs(rest) {
  const packaged = (process.env.SORA_E2E_CORE_EXE || "").trim();
  return packaged ? rest : ["-m", "sora", ...rest];
}