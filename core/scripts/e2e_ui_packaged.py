"""Run one browser journey against the PACKAGED Core (P-167).

P-166 gave every journey one switch (`SORA_E2E_CORE_EXE`), but nothing in the
regular gate ever set it: the packaged binary was exercised only when somebody
remembered to run it by hand. This member does that on every perf run, and it is
honest about the two ways it cannot:

- **no artifact** -> `PERF_MEMBER_SKIPPED: ...` and exit 0. perf_all.py records that
  as a SKIP (not a pass), so "the gate ran" never silently means "the artifact was
  checked";
- **artifact older than the source** -> `WARNING ...` + `PACKAGED_JOURNEY_STALE`, then
  run anyway: a stale artifact still proves something real, but the report must say
  the current source was not what it measured (same rule as frozen_staleness).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sora.scratch import (  # noqa: E402
    force_scratch_outside,
    pin_scratch_root,
    scratch_root_is_worktree,
)

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "core" / "dist" / "sora-core" / "sora-core.exe"
SOURCE = ROOT / "core" / "src" / "sora"
# P-168: two journeys, not one. The settings journey proves the packaged Core can
# serve the settings contract; the memory journey proves the packaged Core can carry
# a conversation, write memory, forget it and re-learn it. One journey would let a
# whole half of the app go unchecked while the member still said "ok".
JOURNEYS = (
    ("ui", ROOT / "core" / "scripts" / "e2e_ui.py"),
    ("memory", ROOT / "core" / "scripts" / "e2e_memory.py"),
    # P-345: the appearance journey is the only one that proves mood reaches her face.
    # Every mood fix since P-337 was verified on the SOURCE tree only, so the packaged
    # product -- the thing a person actually installs -- was never shown to wear her
    # mood. `appearance.e2e.mjs` imports `coreTarget.mjs`, so it honours the switch;
    # without that it would have run against the source tree and this entry would be a
    # silent no-op.
    ("appearance", ROOT / "core" / "scripts" / "e2e_appearance.py"),
    # P-346: the remaining two, so every browser journey the tree runs is also run
    # against the artifact a person installs. Both were checked to import
    # `coreTarget.mjs` (inner-space:19, life-project:13) -- the switch is only real for
    # a journey that launches Core through that helper, and a journey that does not
    # would run against the source tree while this member still said ok.
    ("inner_space", ROOT / "core" / "scripts" / "e2e_inner_space.py"),
    ("life_project", ROOT / "core" / "scripts" / "e2e_life_project.py"),
    # P-347: the last one. It is `long_running` in the perf catalog, so it only runs in
    # a FULL `perf_all` -- the packaged artifact had no version of it at all, and the
    # recovery surface it covers (what the shell shows when the model fails) is exactly
    # the kind of thing that rots unnoticed: its own docstring records a heading the
    # shell had stopped rendering for weeks while `ui.e2e.mjs` stayed green.
    ("model_failure", ROOT / "core" / "scripts" / "e2e_model_failure.py"),
    # P-348: two more that exercise CORE behaviour rather than shell layout, measured to
    # pass against the artifact by hand before being wired in here:
    #   busy         -> the deferred/busy path (what P-315/P-331 fixed)
    #   qq_pairing   -> the gateway claim/pairing/restart path
    # A packaged Core that behaved differently on these would be a defect the source-tree
    # gates could never show -- which is the whole reason this member exists.
    ("busy", ROOT / "core" / "scripts" / "e2e_busy.py"),
    ("qq_pairing", ROOT / "core" / "scripts" / "e2e_qq_pairing.py"),
    # P-351: the rest of the journeys that LAUNCH Core. The rule is mechanical now: a
    # journey is packagable iff it imports `coreTarget.mjs`, and every such journey must
    # be here or carry a stated exclusion (tests/test_packaged_journey_member.py).
    # `_skills-panel.e2e.mjs` is deliberately NOT here: it stubs the bridge and never
    # starts Core, so pointing it at the artifact would prove nothing -- and a "-OK" from
    # it with a bogus SORA_E2E_CORE_EXE is how that was measured.
    ("goal", ROOT / "core" / "scripts" / "e2e_goal.py"),
    ("float", ROOT / "core" / "scripts" / "e2e_float.py"),
    ("copresence_shared", ROOT / "core" / "scripts" / "e2e_copresence_shared.py"),
    ("vault_privacy", ROOT / "core" / "scripts" / "e2e_vault_privacy.py"),
    ("core_skills", ROOT / "core" / "scripts" / "e2e_core_skills.py"),
    # B1: settings-form.e2e.mjs imports coreTarget.mjs, so the mechanical rule in
    # tests/test_packaged_journey_member.py requires it here. It is also the right
    # classification on the merits: the form talks to the shipped product, and a
    # packaged Core whose config surface behaved differently is exactly the kind of
    # defect the source-tree gates could never show.
    ("settings_form", ROOT / "core" / "scripts" / "e2e_settings_form.py"),
)


def _newest_source_mtime() -> float:
    newest = 0.0
    for path in SOURCE.rglob("*.py"):
        newest = max(newest, path.stat().st_mtime)
    return newest


def _scratch_outside_repo() -> str | None:
    """P-200: a writable temp root that is NOT inside the worktree.

    `pin_scratch_root` cannot always fix this from a shell-launched child (the
    documented PermissionError case): the probe fails, the pin returns None, and the
    run then warns and spills temporary data into the repository. Rather than warn,
    create a directory the parent KNOWS is outside the repo and hand it to the
    children as TMP/TEMP/TMPDIR -- the pin then has nothing left to do.
    """

    repo = str(ROOT.resolve())
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Sora" / "e2e-tmp"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    if str(base.resolve()).startswith(repo):
        return None
    return str(base.resolve())


def main() -> int:
    pin_scratch_root(ROOT)
    # P-201: the shared helper first (it needs no probe); the local one stays as the
    # fallback for machines whose profile directory refuses creation.
    forked = str(force_scratch_outside(ROOT) or "") or _scratch_outside_repo()
    if forked:
        os.environ["TMP"] = forked
        os.environ["TEMP"] = forked
        os.environ["TMPDIR"] = forked
        # tempfile caches the value on first use; reset it so the pin above cannot
        # leave the stale in-repo root behind.
        tempfile.tempdir = forked
    if scratch_root_is_worktree(ROOT):
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository",
            file=sys.stderr,
        )
    if not EXE.exists():
        print(f"PERF_MEMBER_SKIPPED: no packaged Core at {EXE.relative_to(ROOT)}")
        print("build it with: powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1")
        return 0
    age_hours = (time.time() - EXE.stat().st_mtime) / 3600
    if EXE.stat().st_mtime < _newest_source_mtime():
        print(
            f"WARNING packaged Core is older than core/src/sora ({age_hours:.1f}h) --"
            " this journey measures the OLD build",
        )
    env = dict(os.environ)
    env["SORA_E2E_CORE_EXE"] = str(EXE)
    stale = EXE.stat().st_mtime < _newest_source_mtime()
    failures: list[str] = []
    skipped: list[str] = []
    # A wrapper says on its own line when it could not measure: an ALL-CAPS token
    # ending in _SKIPPED (nothing to run) or _NOT_MEASURED (a tool or artifact was
    # missing, exit 2). Neither may be counted as a journey that passed, and
    # "not measured" is not a failure of the product either.
    unmeasured = re.compile(r"^[A-Z][A-Z0-9_]*_(?:SKIPPED|NOT_MEASURED)\b")
    for name, script in JOURNEYS:
        started = time.perf_counter()
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(ROOT / "core"),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=900,
        )
        elapsed = time.perf_counter() - started
        target = [
            line
            for line in (result.stdout or "").splitlines()
            if line.strip().startswith("E2E_TARGET")
        ]
        for line in target:
            print(line.strip())
        mark = next(
            (
                line.strip()
                for line in (result.stdout or "").splitlines()
                if unmeasured.match(line.strip())
            ),
            None,
        )
        if mark is not None:
            if result.returncode == 2:
                print(f"PACKAGED_JOURNEY_SKIPPED {name}: {mark} after {elapsed:.1f}s")
                skipped.append(name)
                continue
            # 报了「没量到」却退出别的码：既不能算通过（那正是假绿），也不能算跳过。
            print(
                f"PACKAGED_JOURNEY_FAILED {name}: {mark} with exit"
                f" {result.returncode} after {elapsed:.1f}s"
            )
            failures.append(name)
            continue
        if result.returncode != 0:
            print(f"PACKAGED_JOURNEY_FAILED {name} after {elapsed:.1f}s")
            for line in (result.stdout or "").strip().splitlines()[-8:]:
                print(f"| {line}")
            stderr_lines = (result.stderr or "").strip().splitlines()
            if stderr_lines:
                print(f"| {stderr_lines[-1]}")
            failures.append(name)
            continue
        print(f"PACKAGED_JOURNEY_OK {name} in {elapsed:.1f}s")
    if failures:
        print(f"PACKAGED_JOURNEY_FAILED: {', '.join(failures)}")
        return 1
    if skipped:
        print(f"PACKAGED_JOURNEY_SKIPPED: {', '.join(skipped)}")
    if len(skipped) == len(JOURNEYS):
        # Every journey wanted to run and none of them measured anything: that is
        # neither a pass nor a plain skip, and exit 0 would let a run with no
        # packaged Core (or no node) read as "the artifact was checked".
        print("PACKAGED_JOURNEY_NOTHING_MEASURED")
        return 1
    if stale:
        print("PACKAGED_JOURNEY_STALE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())