"""The scratch root must never be the worktree, and SQLite must have a temp dir it can write.

Both invariants are preconditions for the rest of the suite, not this machine's quirk:
CPython and SQLite each pick a scratch directory by trying to create a file in it, and
when every candidate refuses, CPython silently falls back to the current directory while
SQLite reports `unable to open database file`. Run with SORA_TEST_SCRATCH_GUARD=off to
watch these three fail (that is how the guard in conftest was shown to bite).
"""

from __future__ import annotations

import ast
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
# Two script roots exist (AGENTS.md layout lists a top-level scripts/ as well), and
# scripts/eval_memory_quality.py was registered as an evaluation entry while its pin
# was missing -- a fence that scans one directory silently exempts the other.
SCRIPT_ROOTS = (SCRIPTS, REPO_ROOT / "scripts")


def _is_entry(tree, source: str) -> bool:
    """A script someone can run: guarded by ``__name__`` or doing work at module level.

    ``loop_lag.py`` ends in a bare ``asyncio.run(main())`` and is spawned as a
    subprocess by perf_all.py. A predicate that only recognised the guard form would
    have let it stay unpinned forever, and would have looked like a passing gate.
    """

    if '__name__ == "__main__"' in source:
        return True
    return any(
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
        for stmt in tree.body
        if stmt.col_offset == 0
    )


def _scratch_scan() -> tuple[list[str], list[str]]:
    """Split core/scripts into pinned / unpinned by what each file actually does."""

    offenders: list[str] = []
    pinned: list[str] = []
    for root in SCRIPT_ROOTS:
      for script in sorted(root.glob("*.py")):
        source = script.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            raise AssertionError(f"{script.name} does not parse") from None
        if not _is_entry(tree, source):
            continue
        ambient = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"mkdtemp", "TemporaryDirectory"}
            and not any(kw.arg == "dir" for kw in node.keywords)
        ]
        if not ambient:
            continue
        if "pin_scratch_root(" in source:
            pinned.append(script.name)
        else:
            offenders.append(script.name)
    return offenders, pinned


def test_no_directly_runnable_script_builds_scratch_unpinned() -> None:
    """Nothing in core/scripts may create temp data on the ambient root without pinning.

    The population comes from the files, not from a list of entries someone remembered:
    ``eval_all.py`` was the only unpinned gate anyone had noticed, while 24 scripts build
    scratch the same way -- they had simply never been run outside ``perf_all.py``, which
    pins the root before spawning them. ``watchdog_check.py`` is legitimately absent: it
    passes an explicit ``dir``, so the predicate never sees it as ambient.
    """

    offenders, pinned = _scratch_scan()
    assert not offenders, f"entries create scratch inside the worktree: {offenders}"
    # Non-vacuity: the scan must be holding a real population, and the instances that
    # actually leaked are on it.
    assert len(pinned) >= 25, f"the scan only found {len(pinned)}: {pinned}"
    for name in (
        "eval_c0_chinese.py",
        "startup_time.py",
        "loop_lag.py",
        "frozen_smoke.py",
        "eval_memory_quality.py",
    ):
        assert name in pinned, f"{name} is outside the population the fence covers"


def test_the_orchestrating_gates_pin_before_they_spawn() -> None:
    """The entries that spawn other scripts pin the root for the whole tree.

    perf_all.py and eval_all.py create no scratch of their own, so the scan above cannot
    see them -- which is exactly why they are named here: a child inherits the redirect
    only if the orchestrator set it first.
    """

    for name in GATE_ENTRIES:
        source = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "pin_scratch_root(" in source, f"{name} spawns children unpinned"
    assert (SCRIPTS / "_scratch_root.py").exists() is False, (
        "the pin has one home: sora.scratch, not a second copy inside core/scripts"
    )


def test_the_pin_redirects_only_when_the_temp_root_resolves_into_the_worktree(
    monkeypatch,
) -> None:
    """A no-op when the ambient root is fine, a redirect when it is the repository.

    Returning None is what keeps a healthy machine untouched; creating the directory
    and proving it accepts file creation is what keeps a leaking one from writing
    databases into the worktree.
    """

    from sora.scratch import pin_scratch_root

    for name in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, os.environ.get(name, ""))
    monkeypatch.setattr(tempfile, "tempdir", tempfile.gettempdir())

    outside = Path(tempfile.gettempdir()).resolve()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(outside))
    assert pin_scratch_root(REPO_ROOT) is None, (
        "a healthy temp root must not be redirected"
    )

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(REPO_ROOT))
    root = pin_scratch_root(REPO_ROOT)
    assert root is not None, "a temp root inside the worktree must be redirected"
    assert not _inside_worktree(root), f"the redirect stayed in the worktree: {root}"
    assert tempfile.tempdir == str(root), "the helper must retarget tempfile itself"
    for name in ("TEMP", "TMP", "TMPDIR"):
        assert os.environ.get(name) == str(root), f"{name} was not redirected"


# Directory names that mean "a scratch root was created here by a tool".
#
# `pytest-of-*` is pytest's own tmp_path root; `sora-*` is what the pin helper and
# several scripts name theirs. `*-probe*` is the shape that leaked on 2026-10-16:
# two 1 MB probe databases (`assertion-rev-probe-47elqqca`,
# `assertion-rev-probe2-8ewmxo5q`) were left in `core/` by a script that built an
# ambient temp root, and they survived a full day because **nothing looked**.
#
# `*-probe*` and not `*-probe-*`: the first version of this rule used the hyphenated
# form and caught only the first of the two, because the second says `probe2`. A
# leak-detection rule that misses the variant sitting right beside the one it found
# is worth nothing -- the pair is the evidence.
SCRATCH_DIR_PATTERNS = ("pytest-of-*", "sora-*", "*-probe*")

# The scan roots. `core/` is where the leak happened; the repo root is included
# because a script run from `core/` can resolve `..` upward.
SCRATCH_SCAN_ROOTS = (REPO_ROOT, REPO_ROOT / "core")


def test_no_scratch_directory_is_already_sitting_in_the_worktree() -> None:
    """Catch the leak that already happened, not only the code that would cause one.

    `test_no_directly_runnable_script_builds_scratch_unpinned` reads *scripts* and
    prevents future leaks; it cannot see a directory a script already left behind.
    Those are invisible in a different way: they are untracked, so `git status`
    shows them only as `??` among many, and nothing fails. The two 10-16 probe
    databases were exactly this -- found only while sorting files for a commit.

    Delete the directory and fix the script that made it; adding it to
    `.gitignore` hides the symptom and leaves the disk filling up.
    """

    found: list[str] = []
    for root in SCRATCH_SCAN_ROOTS:
        if not root.is_dir():
            continue
        for pattern in SCRATCH_DIR_PATTERNS:
            for path in root.glob(pattern):
                if path.is_dir():
                    found.append(str(path.relative_to(REPO_ROOT)))
    assert not found, (
        "scratch directories are sitting in the worktree (delete them, and pin the"
        f" script that created them): {sorted(set(found))}"
    )

