"""Scratch-root pin for the measurement and evaluation entries.

Lives in the package rather than in core/scripts because these entries are used
two ways: run directly, and imported in-process by tests. A sibling module inside
the scripts directory resolves in the first mode and raises ModuleNotFoundError
in the second -- which is how 21 tests broke on the first cut of this fence.

CPython chooses a temp dir by creating a file in each candidate. When every
candidate refuses -- a sandboxed child process on this machine may create
directories inside %TEMP% but not files there -- it falls back to ``os.curdir``,
so every measurement's temporary database lands in the repository, and SQLite's
own spill file for a bulk write fails with SQLITE_CANTOPEN. A directory created
here under the original temp root does accept file creation, and the spawned
scripts inherit the redirect.

This used to live inside ``perf_all.py`` only, which left the other documented
gate entries (``eval_all.py``, ``acceptance_smoke.py``) free to leak: one run of
``eval_all.py`` dropped a 960 KB ``sora-c0-eval-*`` database directory into
``core/``. Every entry that creates scratch data now calls this.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path


def remove_leftover(path: Path) -> None:
    """Retry a scratch directory's removal, then name it instead of hiding it.

    `TemporaryDirectory(..., ignore_cleanup_errors=True)` is required by
    AGENTS.md and is right: on Windows a still-open handle turns a passing run
    into a spurious failure (measured 30% once). But "ignored" is not "removed".

    Two things must both be true for a directory to survive: this process's temp
    root fell back to `os.curdir` (because `pin_scratch_root` found no writable
    base outside the worktree), AND the cleanup failed. That combination is
    exactly what the silent flag hides -- measured 2026-10-18, `sora-eval-*` and
    `sora-memory-quality-*` directories kept reappearing inside `core/`, and each
    prefix has a single writer that used the silent flag.

    Retry with backoff (the handle is usually released a moment after the child
    exits), then report on stderr. Reporting rather than raising, because a
    leftover directory must not turn a passing run into a failure. Same shape as
    `scripts/realmodel_smoke.py::_remove_data_dir`, kept here so both the library
    and the scripts share one implementation instead of three.
    """

    if not path.exists():
        return
    for attempt in range(5):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return
        time.sleep(0.2 * (attempt + 1))
    print(f"SCRATCH_LEFTOVER_DIR {path}", file=sys.stderr)


def scratch_root_is_worktree(repo_root: Path | None = None) -> bool:
    """True when CPython's temp root currently resolves inside the worktree.

    That is the condition the pin exists for: with it true, every `mkdtemp`,
    `TemporaryDirectory` and SQLite spill file lands in the repository.

    Exposed because `pin_scratch_root` cannot always fix it, and a caller that
    cannot tell "already fine" from "could not fix" proceeds blind. Measured
    2026-10-18: in an **ad-hoc shell-launched** `uv run python` child every
    candidate base answered PermissionError for the probe write, the pin returned
    None while this stayed True, and `acceptance_smoke.py` wrote a
    `sora-accept-*` directory into `core/` on every such run.

    Do not read that as "nothing outside the repository is writable". The same
    probe run from the project's own pytest child found `sora-perf-scratch`,
    `sora-test-scratch` AND a brand-new name all WRITABLE, and a sweep of
    `%TEMP%` found 78 writable directories. The narrow token belongs to the
    ad-hoc child, not to the machine. That distinction matters: the first reading
    suggests the pin is useless and should be deleted, which would be wrong.
    """

    repo_root = (repo_root or Path(__file__).resolve().parents[3]).resolve()
    current = Path(tempfile.gettempdir()).resolve()
    return current == repo_root or repo_root in current.parents


def _home_or_none() -> str | None:
    """The home directory, or None when the platform cannot tell us.

    Path.home() raises RuntimeError when neither HOME nor USERPROFILE resolves
    (measured: an agent sandbox without them). This function is a convenience
    -- it redirects scratch data out of the worktree -- so it must degrade to
    "no candidate", never take the caller down with it: the gate entries call
    it before they do anything else.
    """
    try:
        return str(Path.home())
    except RuntimeError:
        return None


def pin_scratch_root(repo_root: Path | None = None) -> Path | None:
    """Redirect the scratch root out of the worktree. None when nothing changed.

    A candidate base is only used if it is **outside** the repository. The first
    version took `os.environ["TEMP"]` at face value, so when TEMP itself pointed
    into the worktree -- which happens on a machine whose %TEMP% refuses file
    creation, and which tests set deliberately to reproduce that -- it built
    `core/sora-perf-scratch/` and called itself a redirect. Measured 2026-10-18:
    the returned path contained the repository. A guard that lands inside the
    thing it guards is worse than no guard, because the leak keeps the name of
    the fix.

    Candidates are tried in order and the first one outside the repo wins:
    TEMP/TMP (when usable), the user's profile directory, home, then the drive
    root.

    **None does NOT mean "already fine".** It is returned both when there was
    nothing to do and when no candidate could be used -- and the previous version
    of this docstring claimed a caller could tell those apart, which was false.
    A caller that must know asks :func:`scratch_root_is_worktree` afterwards: if
    it is still True, the pin gave up and scratch data will land in the worktree.
    The return value is left as-is rather than split, because every existing
    caller treats None as "proceed" and a redirect is a convenience, not a
    precondition.
    """

    repo_root = (repo_root or Path(__file__).resolve().parents[3]).resolve()

    def _inside(path: Path) -> bool:
        resolved = path.resolve()
        return resolved == repo_root or repo_root in resolved.parents

    current = Path(tempfile.gettempdir()).resolve()
    if not _inside(current):
        return None

    candidates = [
        os.environ.get("TEMP"),
        os.environ.get("TMP"),
        os.environ.get("USERPROFILE"),
        _home_or_none(),
        str(Path(tempfile.gettempdir()).anchor),
    ]
    for raw in candidates:
        if not raw:
            continue
        base = Path(raw)
        if _inside(base):
            # The whole point is to leave the worktree; a base inside it is not
            # an improvement over the leak it replaces.
            continue
        root = base / "sora-perf-scratch"
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / "probe"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError:
            # This base cannot hold files (measured: %TEMP% on this machine can
            # create directories but not files in some sandboxed contexts).
            continue
        if _inside(root):
            continue
        os.environ["TEMP"] = str(root)
        os.environ["TMP"] = str(root)
        os.environ["TMPDIR"] = str(root)
        tempfile.tempdir = str(root)
        return root
    return None


def force_scratch_outside(repo_root: Path | None = None) -> Path | None:
    """Create a scratch root OUTSIDE the worktree and install it as the temp root.

    P-201: `pin_scratch_root` cannot always fix this. Its own docstring records the
    case -- a shell-launched child where every candidate base answers PermissionError
    -- and in that case it returns None while `scratch_root_is_worktree` stays True.
    Callers used to print a WARNING and continue, which was worse than it looked: the
    warning goes to stderr, PowerShell turns that into a failed native command, and two
    scripts that had PASSED their own checks (`acceptance_smoke.py`, `e2e_ui_packaged.py`)
    exited 1 anyway. A guard that only complains is a guard that breaks the runner.

    This does not probe. It picks a directory under the user profile, creates it,
    verifies it is outside the repository, and installs it in TMP/TEMP/TMPDIR plus
    `tempfile.tempdir` (children inherit the environment). None means "the profile
    directory is unusable" -- the caller may report that, never ignore it.
    """

    repo_root = (repo_root or Path(__file__).resolve().parents[3]).resolve()
    bases: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        bases.append(Path(local))
    home = _home_or_none()
    if home:
        bases.append(Path(home))
    for base in bases:
        candidate = base / "Sora" / "scratch"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved == repo_root or repo_root in resolved.parents:
            continue
        for name in ("TMP", "TEMP", "TMPDIR"):
            os.environ[name] = str(resolved)
        tempfile.tempdir = str(resolved)
        return resolved
    return None

def pin_scratch_root_or_force(repo_root: Path | None = None) -> Path | None:
    """Pin, fall back to the no-probe root, and speak only if BOTH gave up (P-379).

    `pin_scratch_root` probes every candidate base, so it can give up -- its own docstring
    records a shell-launched child where every candidate answered PermissionError -- and
    its `None` means "nothing changed", which every caller read as "proceed". The child
    then inherits a temp root inside the worktree and nothing anywhere says so. Only three
    of the forty-odd entries ever asked `scratch_root_is_worktree` afterwards.

    `acceptance_smoke.py` had the working sequence written out by hand -- pin, force,
    check -- and this is that sequence, once, for the entries that only need the outcome.
    Unlike that copy it does not force when the pin already worked, so a healthy machine
    keeps the probed root instead of being moved a second time.

    `None` is returned only when the profile directory is unusable too -- and then one
    line is printed, because that is the case the caller must not ignore. It stays quiet
    on a healthy run: P-201 measured that a warning on a run whose own checks had passed
    turned the script into exit 1 under PowerShell, which is how a guard breaks a runner.
    """

    root = pin_scratch_root(repo_root)
    if not scratch_root_is_worktree(repo_root):
        return root
    forced = force_scratch_outside(repo_root)
    if not scratch_root_is_worktree(repo_root):
        return forced
    print(
        "SCRATCH_ROOT_IN_WORKTREE: no temp base outside the repository accepts writes,"
        " not even the profile directory -- this run's temporary files land in the"
        " worktree and are only removed if its cleanup succeeds",
        file=sys.stderr,
    )
    return None
