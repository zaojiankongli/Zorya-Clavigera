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
    head = src.split("if not EXE.exists():")[1]
    block = head.split("\n    if ")[0]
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
