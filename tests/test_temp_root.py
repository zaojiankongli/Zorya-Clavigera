"""The scratch root must never be the worktree, and SQLite must have a temp dir it can write.

Both invariants are preconditions for the rest of the suite, not this machine's quirk:
CPython and SQLite each pick a scratch directory by trying to create a file in it, and
when every candidate refuses, CPython silently falls back to the current directory while
SQLite reports `unable to open database file`. Run with SORA_TEST_SCRATCH_GUARD=off to
watch these three fail (that is how the guard in conftest was shown to bite).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _inside_worktree(path: Path) -> bool:
    return path == REPO_ROOT or REPO_ROOT in path.parents


def test_scratch_root_is_not_the_worktree() -> None:
    root = Path(tempfile.gettempdir()).resolve()
    assert not _inside_worktree(root), f"tempfile resolved inside the repository: {root}"


def test_tmp_path_lands_outside_the_repository(tmp_path: Path) -> None:
    resolved = tmp_path.resolve()
    assert not _inside_worktree(resolved), f"tmp_path landed inside the repository: {resolved}"


def test_sqlite_can_create_files_in_its_temp_directory() -> None:
    """The directory SQLite takes its spill files from must accept file creation.

    SQLite resolves that directory from TMP/TEMP on Windows (GetTempPathW) and from
    TMPDIR elsewhere, honouring SQLITE_TMPDIR when set. A directory there that refuses
    file creation is what makes a bulk write fail as `unable to open database file`
    without naming any file - so check the condition directly, where it is visible.
    """
    temp_root = Path(
        os.environ.get("SQLITE_TMPDIR")
        or os.environ.get("TMP")
        or os.environ.get("TEMP")
        or os.environ.get("TMPDIR")
        or tempfile.gettempdir()
    )
    resolved = temp_root.resolve()
    assert not _inside_worktree(resolved), f"SQLite temp dir inside the repository: {resolved}"

    probe = resolved / f"sora-temp-probe-{os.getpid()}"
    try:
        probe.write_bytes(b"x")
    finally:
        if probe.exists():
            probe.unlink()

