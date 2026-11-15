"""Run every performance measurement this pass produced, in one command.

Run: uv run --project core --directory core python scripts/perf_all.py
     uv run --project core --directory core python scripts/perf_all.py --quick

Fourteen rounds of work left ten measurement scripts behind. Running them one at a
time is error-prone and easy to skip, so this drives all of them and prints a
single summary. None of them contacts a Provider; all of them use temporary data
directories.

The shell checks (build, browser e2e, frozen smoke) are here because two of them were
written and then left unrun for dozens of rounds - and both turned out to be broken when
finally executed. Anything that is only checked "later" does not get checked.

Two kinds of result are reported, and the distinction matters:

* checks with a pass/fail condition (query plans, stability, cancellation silence)
  affect the exit code;
* measurements without a threshold (timings, growth) are printed for the record but
  never fail the run, because a wall-clock threshold on a shared desktop is a flaky
  test rather than a guard.

--quick skips the long scenarios (session stability, 400 turns) and is meant for a
pre-commit sanity check.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

from sora.performance import (
    DEFAULT_PERFORMANCE_REGISTRY,
    PerformanceRunResult,
    build_performance_run_report,
)
from sora.subproc import BoundedRun, run_bounded

ROOT = Path(__file__).resolve().parents[1]
from sora.scratch import pin_scratch_root_or_force  # noqa: E402

PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

PERFORMANCE_SPECS = DEFAULT_PERFORMANCE_REGISTRY.specs

#: A member that did no work says so on its own line, and exit 0 alone must NOT be
#: read as a pass. Measured 2026-10-28 (P-321): 22 of the 47 members print their own
#: marker (`SHELL_BUILD_SKIPPED`, `INNER_SPACE_E2E_SKIPPED`, `SEALED_BOOT_VERIFY_SKIPPED:`
#: ...), and this file only recognised `PERF_MEMBER_SKIPPED`. With pnpm taken off PATH,
#: `shell_build.py` printed SHELL_BUILD_SKIPPED and exited 0 -- and the run printed
#: `[  ok  ] shell_build.py  the shell still compiles` plus `PERF_ALL_OK`. The shell had
#: not compiled. The marker shape is therefore "an ALL-CAPS token ending in _SKIPPED at
#: the start of a line", which covers PERF_MEMBER_SKIPPED and every other one.
SKIP_MARKER = re.compile(r"^[A-Z][A-Z0-9_]*_SKIPPED\b")

#: A member that could not run at all says so on its own line and exits 2 (no node,
#: no artifact). Same rule as the skip marker with a different word: "could not
#: measure" must not be recorded as a passing measurement, and it is not a failure
#: of the tree either.
NOT_MEASURED_MARKER = re.compile(r"^[A-Z][A-Z0-9_]*_NOT_MEASURED\b")


def classify(result: BoundedRun) -> tuple[str, str | None]:
    """Pass, skip, or fail -- decided by the member's own output and exit code.

    Two skip shapes are deliberate: a marker ending in _SKIPPED with exit 0
    (nothing to run) and one ending in _NOT_MEASURED with exit 2 (a tool or an
    artifact was missing). Both say nothing about the tree, so neither may read
    as a pass.
    """

    lines = [line.strip() for line in (result.stdout or "").splitlines()]
    not_measured = next((line for line in lines if NOT_MEASURED_MARKER.match(line)), None)
    if not_measured is not None:
        # 退出码 2 才是「没量到」。报了这句话却退出别的码，是自相矛盾：既不能算通过
        # （那正是假绿），也不能算跳过。tests/test_e2e_spawn_lookup.py 把生产者钉在
        # 「记号 + return 2」上，所以这里只会在真出问题时命中。
        if result.returncode == 2:
            return "SKIP", not_measured
        return "FAIL", None
    skipped = next((line for line in lines if SKIP_MARKER.match(line)), None)
    if result.returncode == 0 and skipped is not None:
        return "SKIP", skipped
    if result.returncode == 0 and not result.timed_out:
        return "PASS", None
    return "FAIL", None


def run_script(script: Path, python: Path, cwd: Path, timeout_s: int) -> BoundedRun:
    """Run one catalog script under a hard deadline.

    This call used to have no ``timeout``: a single hanging check stopped the whole
    suite forever, and "still running" is not distinguishable from "passed" by anything
    watching the gate. The tree kill lives in ``sora.subproc`` with every other gate
    entry, so there is one implementation of "stop the work, not just the wrapper".
    """

    return run_bounded([str(python), str(script)], cwd=cwd, timeout_s=timeout_s)


def marker_line(*, known_failures: int, stale: int) -> str:
    """The last line of a run, carrying every caveat the run earned (P-342).

    The marker is what a reader (human or script) sees last, so a caveat printed five
    lines above it is a caveat nobody reads. Known failures established the pattern
    (P-308); stale artifacts had the same problem in the same file -- its own comment
    said "PERF_ALL_OK alone would be read as 'the current code was checked', and for
    these members it was not", while the marker still said it plainly.

    The exit code is a separate question and stays 0 on purpose (P-285): a developer
    without a freshly built frozen artifact must not be reddened, and the aggregate gate
    `verify_tree --perf` is what turns `STALE ARTIFACTS` into a failure.
    """

    caveats: list[str] = []
    if known_failures:
        caveats.append(f"{known_failures} known failure(s)")
    if stale:
        caveats.append(f"{stale} stale-artifact member(s)")
    if not caveats:
        return "PERF_ALL_OK"
    joined = ", ".join(caveats)
    return f"PERF_ALL_OK ({joined}, see above)"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="skip the long scenarios")
    parser.add_argument(
        "--only",
        action="append",
        choices=[spec.id for spec in PERFORMANCE_SPECS],
        help="run only this registered measurement (may be repeated)",
    )
    parser.add_argument(
        "--component",
        action="append",
        choices=DEFAULT_PERFORMANCE_REGISTRY.components,
        help="run only measurements in this registered component (may be repeated)",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="optional machine-readable performance suite report destination",
    )
    args = parser.parse_args()

    try:
        selected_specs = DEFAULT_PERFORMANCE_REGISTRY.select(
            tuple(args.only) if args.only else None,
            component=tuple(args.component) if args.component else None,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not selected_specs:
        parser.error("the selected performance profile contains no measurements")

    pinned_scratch = pin_scratch_root_or_force(ROOT.parent)
    if pinned_scratch is not None:
        print(f"scratch root redirected out of the worktree: {pinned_scratch}", flush=True)

    failures: list[str] = []
    skipped: list[str] = []
    skip_reasons: dict[str, str] = {}
    # Members that passed but flagged their own result as not describing the
    # current source (currently: a frozen build older than core/src/sora).
    stale: list[str] = []
    # P-307: members that ARE expected to fail. They are reported on every run and
    # never allowed to go quiet, but they do not turn the gate red -- otherwise the
    # only two options would be "leave the proof unrun" or "lie about the defect".
    known_failures: list[tuple[str, str]] = []
    run_results: list[PerformanceRunResult] = []
    started_all = time.perf_counter()

    for spec in selected_specs:
        path = ROOT / "scripts" / spec.script
        if not path.exists():
            failures.append(f"{spec.id} (missing)")
            run_results.append(PerformanceRunResult(spec.id, "MISSING"))
            print(f"[MISSING] {spec.script}", flush=True)
            continue
        if args.quick and spec.long_running:
            skipped.append(spec.id)
            skip_reasons[spec.id] = "quick profile"
            run_results.append(
                PerformanceRunResult(spec.id, "SKIP", skip_reason="quick profile")
            )
            print(f"[ SKIP ] {spec.script:<24} {spec.description}", flush=True)
            continue

        started = time.perf_counter()
        result = run_script(path, PY, ROOT, spec.timeout_s)
        # A member may decide it CANNOT check anything (no packaged artifact yet).
        # Exit 0 alone would be recorded as a pass, which is exactly the fake-green
        # shape this file has been fighting: the member says "skipped", the run says
        # "skipped", and a run where every selected step skipped still fails below.
        verdict, skip_line = classify(result)
        if verdict == "SKIP":
            skipped.append(spec.id)
            skip_reasons[spec.id] = skip_line or ""
            run_results.append(
                PerformanceRunResult(spec.id, "SKIP", skip_reason=skip_line or "")
            )
            print(f"[ SKIP ] {spec.script:<24} {spec.description}", flush=True)
            if skip_line:
                print(f"         {skip_line}", flush=True)
            continue
        elapsed = time.perf_counter() - started
        ok = verdict == "PASS"
        # P-354: staleness is known HERE, from the member own output, and it has to
        # reach the report -- not just the stdout marker. A consumer of the JSON saw a
        # clean PASS for a member that measured an older artifact (same gap P-308 closed
        # for known failures, in this same file).
        ok_but_stale = ok and any(
            marker in (result.stdout or "")
            for marker in ("FROZEN_SMOKE_STALE", "PACKAGED_JOURNEY_STALE")
        )
        run_results.append(
            PerformanceRunResult(
                spec.id,
                "PASS" if ok else "FAIL",
                return_code=result.returncode,
                stale=ok_but_stale,
            )
        )
        status = "  ok  " if ok else " FAIL "
        print(f"[{status}] {spec.script:<24} {spec.description}  ({elapsed:.1f}s)", flush=True)
        if not ok:
            # A failing measurement is reported; only asserting checks gate.
            if result.timed_out:
                print(f"         exit=timeout after {spec.timeout_s}s (deadline from the spec)")
            else:
                print(f"         exit={result.returncode}")
            tail = (result.stdout or "").strip().splitlines()[-6:]
            for line in tail:
                print(f"         | {line}")
            if spec.known_failure_is_active(date.today()):
                # Expected to fail. Named, explained, never silent, never red.
                known_failures.append((spec.id, spec.known_failure))
                print(f"         KNOWN FAILURE: {spec.known_failure}")
                print(f"         (contract until {spec.known_failure_until})")
            elif spec.known_failure is not None:
                # P-332: the contract EXPIRED and the member still fails. This is the
                # whole point of the date: a suppression nobody re-examined would
                # otherwise keep a real defect green forever. Named differently so the
                # reader sees "this debt is overdue", not "a new break".
                failures.append(spec.id)
                print(
                    f"         KNOWN FAILURE EXPIRED {spec.known_failure_until}:"
                    f" {spec.known_failure}"
                )
                print("         (still failing past its contract -- fix it or renew the date)")
            elif spec.gates:
                failures.append(spec.id)
            else:
                print("         (measurement, does not gate)")
        else:
            # A passing member's output used to be discarded entirely, so a
            # member could announce something a reader must see and have it
            # swallowed -- measured on frozen_smoke.py, whose
            # "FROZEN_SMOKE_STALE" warning (this artifact does not contain the
            # current source) was invisible through the gate that runs it.
            # Only lines the member prefixes with WARNING are echoed: echoing
            # everything would bury the summary in measurement noise.
            for line in (result.stdout or "").splitlines():
                if line.lstrip().startswith("WARNING"):
                    print(f"         ! {line.strip()}")
            if ok_but_stale:
                stale.append(spec.id)

    total = time.perf_counter() - started_all
    report = build_performance_run_report(
        selected_specs,
        run_results,
        quick=args.quick,
    )
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"JSON {args.json_out.resolve()}", flush=True)
    ran = len(selected_specs) - len(skipped)
    print()
    print(f"ran {ran} step(s) in {total:.1f}s")
    if skipped:
        rendered = ", ".join(
            f"{name} ({skip_reasons.get(name, 'skipped')})" for name in skipped
        )
        print(f"skipped: {rendered}")
    if stale:
        # Not a failure: the member proved a real property of a real artifact.
        # But "PERF_ALL_OK" alone would be read as "the current code was
        # checked", and for these members it was not.
        print(
            f"STALE ARTIFACTS: {', '.join(stale)} -- a member passed against an"
            " artifact older than the source it packages"
        )
    if known_failures:
        # Printed BEFORE the OK marker and echoed on it: a run that says only
        # "PERF_ALL_OK" while a member is knowingly red would be the reassuring
        # half-truth this file exists to prevent.
        rendered = "; ".join(f"{name}: {reason}" for name, reason in known_failures)
        print(f"KNOWN FAILURES ({len(known_failures)}): {rendered}")
    if failures:
        print(f"GATING FAILURES: {', '.join(failures)}")
        print("PERF_ALL_FAILED")
        return 1
    # A run that selected steps but executed none has checked nothing, and
    # printing the same OK marker as a full run is how that reads as a pass.
    # `--quick --component shell` is exactly this shape: every shell spec is
    # long_running, so it prints "ran 0 step(s)" and then OK. The JSON report was
    # always honest about it (skipped/passed counts); only the marker lied.
    if selected_specs and ran == 0:
        print(
            f"every one of the {len(selected_specs)} selected step(s) was skipped"
            " -- nothing was checked"
        )
        print("PERF_ALL_NOTHING_RAN")
        return 1
    # The marker carries every caveat the run earned: see marker_line above for why a
    # caveat printed above the line is a caveat nobody reads.
    print(marker_line(known_failures=len(known_failures), stale=len(stale)))
    if skipped:
        # P-286: the reasons have to be on THIS line. They used to be printed only in
        # the "skipped: ..." summary 26 lines earlier, while this line said just
        # "(partial: 26 step(s) skipped)" -- indistinguishable from 26 steps that were
        # skipped for a bad reason. The gate downstream decided "by design?" by
        # looking for "(quick profile)" in its last line, so with the reasons missing
        # it could never see one. Measured: verify_tree --perf printed
        # "VERIFY_TREE_PARTIAL perf_all_quick" on a run where every skip was the
        # profile's own doing, and 21 of the 26 were gating members.
        by_design = all(skip_reasons.get(name) == "quick profile" for name in skipped)
        reason = "(quick profile)" if by_design else ""
        print(f"(partial: {len(skipped)} step(s) skipped){reason}")
        if not by_design:
            for name in skipped:
                print(f"         skipped for a reason that is not the profile:"
                      f" {name} ({skip_reasons.get(name, 'skipped')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
