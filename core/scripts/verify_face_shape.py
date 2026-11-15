"""Both avatars must draw the same feeling (P-319).

`stubRenderer` (canvas, the e2e default) and `cubismRenderer` (the real Live2D
model) both draw Core's semantic presentation. Measured 2026-10-28: they
disagreed. stub answered `expression === "smile" || emotion === "happy"`, while
cubism only looked at `expression` -- and since nothing in production ever calls
`presentation.set`, `expression` is always "neutral". So once Core started deriving
`emotion` from her mood (P-317), the canvas avatar smiled and the Live2D model did
not: the fix was invisible in the product people actually run.

The rule now lives in `shell/src/avatar/moodFace.ts` and both renderers call it,
so parity holds by construction. This script keeps it honest: it transpiles the
real file with the same TypeScript the shell build uses and asserts the mapping,
including a negative control that the OLD cubism rule (expression only) disagrees
exactly where the bug was.

Skipped (with a reason) when node/TypeScript are absent: shell_build already needs
both, so a tree that can build the shell can run this.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force
from sora.toolchain import find_node

REPO = Path(__file__).resolve().parents[2]
SHELL = REPO / "shell"
HELPER = SHELL / "src" / "avatar" / "moodFace.ts"
TSC = SHELL / "node_modules" / "typescript" / "bin" / "tsc"

CHECKS = """
import { faceShape } from "./moodFace.js";

const cases = [
  // Production shape: `expression` stays "neutral" and `emotion` moves.
  [{ expression: "neutral", emotion: "happy" }, "smile"],
  [{ expression: "neutral", emotion: "sad" }, "frown"],
  [{ expression: "neutral", emotion: "surprised" }, "surprised"],
  [{ expression: "neutral", emotion: "thinking" }, "thinking"],
  [{ expression: "neutral", emotion: "listening" }, "neutral"],
  [{ expression: "neutral", emotion: "neutral" }, "neutral"],
  // The explicit channel still wins when it is set.
  [{ expression: "smile", emotion: "sad" }, "smile"],
  [{ expression: "frown", emotion: "happy" }, "frown"],
  [{ expression: "wide_eyes", emotion: "neutral" }, "surprised"],
  [{ expression: "blink", emotion: "happy" }, "blink"],
  [{ expression: "neutral", emotion: "neutral" }, "neutral"],
  // Nothing to say.
  [null, "neutral"],
];

let failed = 0;
for (const [state, want] of cases) {
  const got = faceShape(state);
  if (got !== want) {
    failed += 1;
    console.log(`FAIL faceShape(${JSON.stringify(state)}) = ${got} (want ${want})`);
  }
}

// Negative control: the rule cubism used before this fix must NOT agree with the
// shared one on the state the bug lived in. If it ever agrees, this gate has
// stopped measuring the disagreement it was written for.
const oldCubism = (s) => (s?.expression === "smile" ? "smile" : "neutral");
const moodOnly = { expression: "neutral", emotion: "happy" };
if (oldCubism(moodOnly) === faceShape(moodOnly)) {
  failed += 1;
  console.log("FAIL old expression-only rule no longer diverges -- control is dead");
}

console.log(failed === 0 ? "MOOD_FACE_OK" : `MOOD_FACE_FAILED ${failed}`);
process.exit(failed === 0 ? 0 : 1);
"""


def main() -> int:
    # This script builds its scratch inside the worktree unless the fence is pinned
    # first (tests/test_temp_root.py). Pinned here rather than at module import so
    # importing it from a test cannot move that test's TEMP.
    pin_scratch_root_or_force(REPO)
    if not HELPER.is_file():
        print(f"MOOD_FACE_MISSING {HELPER.relative_to(REPO)}")
        return 1
    if not TSC.is_file():
        # P-320: this has to be the member-skip line, not a bare 0. Exit 0 alone
        # is recorded as a PASS, and a gate that could not measure saying "ok" is the
        # exact fake-green shape perf_all exists to prevent (its own comment at
        # perf_all.py:131 says so). PERF_MEMBER_SKIPPED + exit 0 is recorded as SKIP.
        print(
            "PERF_MEMBER_SKIPPED no TypeScript in shell/node_modules "
            "(run `pnpm install` in shell/; shell_build needs it too)"
        )
        return 0
    node = find_node()
    if node is None:
        print("PERF_MEMBER_SKIPPED node is not available")
        return 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out = Path(tmp)
        built = subprocess.run(
            [
                node,
                str(TSC),
                str(HELPER),
                "--outDir",
                str(out),
                "--module",
                "esnext",
                "--target",
                "es2022",
                "--moduleResolution",
                "bundler",
                "--skipLibCheck",
            ],
            capture_output=True,
            text=True,
            cwd=str(SHELL),
            check=False,
        )
        if built.returncode != 0:
            print("MOOD_FACE_TRANSPILE_FAILED")
            print(built.stdout[-2000:])
            print(built.stderr[-2000:])
            return 1
        (out / "check.mjs").write_text(CHECKS, encoding="utf-8")
        ran = subprocess.run(
            [node, str(out / "check.mjs")],
            capture_output=True,
            text=True,
            check=False,
        )
        sys.stdout.write(ran.stdout)
        if ran.returncode != 0:
            sys.stderr.write(ran.stderr[-2000:])
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
