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
import tempfile
from pathlib import Path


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
    TEMP/TMP (when usable), the drive root, then the user's profile directory.
    Returns None if every candidate is inside the repository, so a caller can
    tell "already fine" from "could not fix".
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
        str(Path.home()),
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
