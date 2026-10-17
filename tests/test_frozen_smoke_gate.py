"""The freeze gate must tell "no build" apart from "a build that cannot run".

`scripts/frozen_smoke.py` is the only thing that checks the *packaged* Core
starts -- `core/dist/sora-core/sora-core.exe` is what the shell launches when it
is not run from source (`core_process.rs` tries `dist/sora-core/sora-core.exe`
before falling back to `uv run`). Everything else in the suite tests the source
tree, so a freeze that builds but does not run is invisible to all of it.

Two failure shapes it has to keep apart:

- **no exe** -- a machine that has not frozen yet. Must SKIP (exit 0), or every
  developer without a build sees a red gate.
- **exe without ``_internal/``` -- a *partial* build. PyInstaller's onedir layout
  puts the interpreter next to the exe; ``build_core_exe.ps1`` deletes ``dist/``
  before rebuilding, so an interrupted build leaves exactly this. Running it
  produces no stdout, and the gate reported "could not parse READY line: ''" --
  which reads like a Core defect when the truth is "this artifact is not a
  build". It must FAIL, and it must say why.

Found by running the gate for the first time in 14 rounds; a 12 MB orphaned
launcher from two days earlier was sitting in ``dist/``.
"""

from __future__ import annotations

from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "core" / "scripts" / "frozen_smoke.py"
)
BUILD_SCRIPT = (
    Path(__file__).resolve().parents[1] / "core" / "scripts" / "build_core_exe.ps1"
)


def _source() -> str:
    assert SCRIPT.is_file(), f"{SCRIPT} is missing"
    return SCRIPT.read_text(encoding="utf-8")


def test_no_build_skips_rather_than_fails() -> None:
    """A machine that has never frozen is not a failing machine.

    Perf members that report a false failure on a clean checkout get ignored,
    and an ignored gate is worse than no gate.
    """
    src = _source()
    assert "FROZEN_SMOKE_SKIPPED" in src
    # The skip must be keyed on the exe's absence and return success. Read the
    # block up to the next top-level statement rather than splitting on the
    # marker: the `return 0` follows the prints, not the message itself.
    #
    # There are now TWO `if not EXE.exists():` branches -- the `--staleness-only`
    # fast path (which prints FROZEN_ABSENT) and this one -- so splitting on the
    # first occurrence lands in the wrong block. Anchor on the marker that
    # belongs to this branch and read backwards instead.
    marker_at = src.index("FROZEN_SMOKE_SKIPPED")
    head = src[:marker_at]
    block = head[head.rindex("if not EXE.exists():") :] + src[marker_at:]
    block = block.split("\n    if ")[0]
    assert "FROZEN_SMOKE_SKIPPED" in block, "the absent-exe branch must skip"
    assert "return 0" in block, "the exe-absent path must succeed, not fail"


def test_a_partial_build_is_distinguished_from_a_missing_one() -> None:
    """`EXE.exists()` is not "there is a frozen Core here".

    onedir puts the interpreter in `_internal/`. Without that check the gate
    ran the orphaned launcher, read an empty line, and blamed the READY
    protocol -- a diagnosis pointing at Core when the artifact was at fault.
    """
    src = _source()
    assert "_internal" in src, "the onedir layout is not checked"
    assert "INTERNAL" in src, "no handle on the _internal directory"
    # It must be a *failure*: an incomplete artifact cannot be silently ignored,
    # or the gate would pass on a build that provably cannot start.
    partial = src.split("if not INTERNAL.is_dir():")[-1].split("return 1")[0]
    assert "return 1" in src.split("if not INTERNAL.is_dir():")[-1], (
        "a partial build must fail, not skip"
    )
    assert "INCOMPLETE" in partial, "the partial-build message must name the condition"
    assert "partial build" in partial, "the message must not read as a Core defect"


def test_the_partial_check_cannot_replace_the_real_check() -> None:
    """Guard against "fixed the message" being mistaken for "verified the build".

    The point of the member is that the frozen exe *serves*. A gate that only
    inspected directory layout would pass on a build that starts and then
    crashes on the first request -- so the runtime probes must still be there.
    """
    src = _source()
    for probe in ("/health", "hello.ack", "FROZEN_SMOKE_OK"):
        assert probe in src, f"the runtime probe {probe!r} is gone"
    # And the token-leak check, which is the reason the exe is launched at all
    # rather than merely inspected.
    assert "leaked into the frozen process logs" in src


def test_a_stale_build_is_reported_without_failing() -> None:
    """Stale must be *said*, and must not be a failure.

    Nothing else can notice a stale freeze: `build_core_exe.ps1` is manual, no
    CI builds it, and the pre-push hook runs `perf_all --quick`, which skips
    every long_running member including this one. So if this gate is silent
    about staleness, a two-day-old artifact passes as "the packaged Core works".

    It must not FAIL, though: the artifact is gitignored and the shell falls
    back to source when it is absent, so reddening here would punish every
    developer who has not re-frozen -- and an ignored gate is worse than none.
    """
    src = _source()
    assert "FROZEN_SMOKE_STALE" in src, "a stale build is not announced"
    # The staleness function must be scoped to the packaged code.
    assert 'core" / "src" / "sora"' in src or "core/src/sora" in src, (
        "staleness must compare against the packaged source, not the whole tree"
    )
    # And it must not change the exit code: a stale run still verified a build.
    stale_branch = src.split("def _report_staleness")[1].split("def main")[0]
    assert "return True" in stale_branch and "return False" in stale_branch
    assert "exit" not in stale_branch, "staleness must not set an exit code itself"


def test_staleness_compares_against_packaged_code_only() -> None:
    """Counting the test tree or the shell would report stale on every run.

    Those change constantly and are not in the artifact, so a check that
    included them would cry wolf until everyone learned to ignore it -- the
    same way a gate that reports a false failure gets switched off.
    """
    src = _source()
    scope = src.split("def _newest_source_mtime")[1].split("def _report_staleness")[0]
    assert "rglob" in scope, "no source scan"
    assert "src" in scope and "sora" in scope
    for excluded in ('"../tests"', '"tests"', '"shell"'):
        assert excluded not in scope, f"staleness must not scan {excluded}"


def _build_source() -> str:
    assert BUILD_SCRIPT.is_file(), f"{BUILD_SCRIPT} is missing"
    return BUILD_SCRIPT.read_text(encoding="utf-8")


def test_a_failed_build_does_not_destroy_the_working_one() -> None:
    """The build must not delete the good artifact before it has a new one.

    Until 2026-10-17 `build_core_exe.ps1` removed `dist/sora-core` on its first
    line and only then ran PyInstaller. A build that failed -- or that died in
    COLLECT, the last step -- therefore left the machine with no runnable
    artifact, or with an exe and no `_internal/` beside it. That partial shape
    is what round 14 found: a 12 MB launcher that prints nothing, which the gate
    reported as "could not parse READY line: ''" -- a Core-looking diagnosis for
    an artifact problem.

    A working build is a real asset; the replacement must be verified first.
    """
    src = _build_source()
    assert "dist-staging" in src, "the build no longer stages"
    assert "Test-FrozenBuild" in src, "there is no usability check to gate the swap"
    # The swap must be the only place `$dist` is deleted, and it must come after
    # the staging tree was proven usable.
    deletes = [
        line
        for line in src.splitlines()
        if "Remove-Item" in line and "$dist" in line
    ]
    assert len(deletes) == 1, f"expected exactly one removal of $dist, got {deletes}"
    guard_at = src.index("Test-FrozenBuild $staging")
    assert guard_at < src.index(deletes[0]), (
        "the old build is removed before staging is known to be usable"
    )


def test_a_failed_build_leaves_no_staging_litter() -> None:
    """Every failure path must remove the staging ROOT, not just its child.

    Measured (2026-10-17): a build that failed in Analysis left an empty
    `dist-staging/` beside `dist/`, because cleanup targeted `$staging`
    (`dist-staging/sora-core`) which that failure never created. An empty
    staging root next to a working `dist/` reads as "a build directory that
    failed to fill" -- the impression this whole rewrite exists to avoid, and
    the reason a reader would go looking for a build problem that is not there.

    Both failure paths are covered: PyInstaller's non-zero exit, and the
    "reported success but the tree is unusable" branch. A test that only checked
    one of them would pass while the other still leaked.
    """
    src = _build_source()
    # Every `exit` inside the build must be preceded by a staging-root removal.
    # Counting is the point: a new failure path added later without cleanup
    # changes the counts and fails here.
    exits = [ln for ln in src.splitlines() if ln.strip().startswith("exit ")]
    cleanups = [ln for ln in src.splitlines() if "Remove-Item" in ln and "$stagingRoot" in ln]
    assert exits, "the build has no exit paths; this test would be vacuous"
    assert len(cleanups) >= len(exits), (
        f"{len(exits)} exit path(s) but only {len(cleanups)} staging-root"
        f" cleanup(s); a failure path can leave litter: exits={exits}"
    )
    # And the cleanup must target the ROOT: removing `$staging` alone is the bug.
    for line in cleanups:
        assert "$stagingRoot" in line, line
    assert not any(
        "Remove-Item" in ln and "$staging " in ln for ln in src.splitlines()
    ), "a failure path still removes only the `sora-core` child, not the root"


def test_staging_keeps_the_pyinstaller_name_because_the_exe_name_is_load_bearing() -> None:
    """`--name` drives both the output directory AND the executable name.

    Building the staging tree as `sora-core-staging` produces
    `sora-core-staging/sora-core-staging.exe`. That looks like a complete build
    -- it has `_internal/` -- and would swap into place and pass a mere
    directory check, while `core_process.rs` goes on looking for exactly
    `dist/sora-core/sora-core.exe` and falls back to `uv run`. That is how a
    very expensive mistake stays invisible: the app still starts, just from
    source, so nothing looks wrong.

    Only the *location* may differ, via `--distpath`.
    """
    src = _build_source()
    assert '"--name", "sora-core",' in src, (
        "the staging build must keep --name sora-core so the exe keeps its name"
    )
    assert '"--name", "sora-core-staging"' not in src, (
        "naming the build after the staging dir renames the executable too"
    )
    assert '"--distpath"' in src, "no separate output location for staging"
    # And the check that decides "usable" must require this exact exe name.
    check = src.split("function Test-FrozenBuild")[1].split("\n}")[0]
    assert "sora-core.exe" in check and "_internal" in check, (
        "usability must require both the interpreter tree and the exe name"
    )


def test_the_staging_root_is_ignored_by_git() -> None:
    """A failed build leaves a half-built tree where `dist/` does not cover it.

    `.gitignore` has `dist/`, which matches that exact name -- not
    `dist-staging/`. Without a rule the partial tree is untracked-but-visible,
    one `git add -A` away from being committed as if it were source.
    """
    ignore = Path(__file__).resolve().parents[1] / ".gitignore"
    text = ignore.read_text(encoding="utf-8")
    assert "dist-staging/" in text, "the staging root is not ignored"


def test_the_cheap_staleness_member_runs_in_the_quick_gate() -> None:
    """A stale freeze must be visible to automation, not only to a reader.

    `frozen-smoke` starts the packaged Core, so it is `long_running` and
    `perf_all --quick` skips it. That is exactly how a freeze 14 rounds old went
    unnoticed. `frozen-staleness` is the cheap half: one directory walk, no
    build, no process start, so it fits in the fast gate.

    Both properties are pinned here rather than in prose:
      * it is a catalog member with `long_running=False` (so `--quick` runs it);
      * it exits 0 in every case -- absent, incomplete, stale, current -- because
        a non-zero exit would redden every developer who has not re-frozen and
        they would learn to ignore the member.
    """
    from sora.performance import PERFORMANCE_SPECS

    matches = [s for s in PERFORMANCE_SPECS if s.id == "frozen-staleness"]
    assert len(matches) == 1, f"expected one frozen-staleness member, got {matches}"
    spec = matches[0]
    assert spec.script == "frozen_staleness.py"
    assert spec.long_running is False, (
        "a long_running member is skipped by --quick, which defeats the purpose"
    )
    assert spec.gates is True

    script = Path(__file__).resolve().parents[1] / "core" / "scripts" / spec.script
    src = script.read_text(encoding="utf-8")
    # Every outcome must be a printed marker plus a zero exit.
    for marker in ("FROZEN_CURRENT", "FROZEN_STALE", "FROZEN_ABSENT",
                   "FROZEN_INCOMPLETE"):
        assert marker in src, f"{marker} is not emitted"
    assert "return 0" in src and "return 1" not in src, (
        "this member must never fail the gate: staleness is a local condition and"
        " a red member would be ignored"
    )