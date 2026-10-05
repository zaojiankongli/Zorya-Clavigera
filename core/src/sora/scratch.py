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
    """Redirect the scratch root out of the worktree. None when nothing changed."""

    repo_root = repo_root or Path(__file__).resolve().parents[3]
    current = Path(tempfile.gettempdir()).resolve()
    if current != repo_root and repo_root not in current.parents:
        return None
    base = Path(
        os.environ.get("TEMP")
        or os.environ.get("TMP")
        or str(Path(tempfile.gettempdir()).anchor)
    )
    root = base / "sora-perf-scratch"
    root.mkdir(parents=True, exist_ok=True)
    probe = root / "probe"
    probe.write_bytes(b"")
    probe.unlink()
    os.environ["TEMP"] = str(root)
    os.environ["TMP"] = str(root)
    os.environ["TMPDIR"] = str(root)
    tempfile.tempdir = str(root)
    return root
