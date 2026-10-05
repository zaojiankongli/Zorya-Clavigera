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


GATE_ENTRIES = ("perf_all.py", "eval_all.py", "acceptance_smoke.py")
SCRIPTS = REPO_ROOT / "core" / "scripts"


def _load_pin_helper():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "sora_scratch_root", str(SCRIPTS / "_scratch_root.py")
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_documented_gate_entries_pin_their_scratch_root() -> None:
    """Every entry a person runs directly must pin its own scratch root (AGENTS.md).

    The pin used to exist only inside perf_all.py, so `eval_all.py` -- which spawns the
    C0 evaluation that builds a real SQLite database -- dropped a 960 KB scratch
    directory into core/ the moment CPython fell back to the current directory. The
    entries listed in AGENTS.md as directly runnable are named here, not inferred from
    which files happen to call the helper, so adding such an entry without a pin breaks.
    """

    for name in GATE_ENTRIES:
        source = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "pin_scratch_root(" in source, f"{name} creates scratch data unpinned"
    helper = (SCRIPTS / "_scratch_root.py").read_text(encoding="utf-8")
    assert helper.count("def pin_scratch_root(") == 1, (
        "the redirect must have one implementation, not one per entry"
    )


def test_the_pin_redirects_only_when_the_temp_root_resolves_into_the_worktree(
    monkeypatch,
) -> None:
    """A no-op when the ambient root is fine, a redirect when it is the repository.

    Returning None is what keeps a healthy machine untouched; creating the directory
    and proving it accepts file creation is what keeps a leaking one from writing
    databases into the worktree.
    """

    module = _load_pin_helper()
    outside = Path(tempfile.gettempdir()).resolve()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(outside))
    assert module.pin_scratch_root(REPO_ROOT) is None, (
        "a healthy temp root must not be redirected"
    )

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(REPO_ROOT))
    root = module.pin_scratch_root(REPO_ROOT)
    assert root is not None, "a temp root inside the worktree must be redirected"
    assert not _inside_worktree(root), f"the redirect stayed in the worktree: {root}"
    assert tempfile.tempdir == str(root), "the helper must retarget tempfile itself"
    for name in ("TEMP", "TMP", "TMPDIR"):
        assert os.environ.get(name) == str(root), f"{name} was not redirected"
