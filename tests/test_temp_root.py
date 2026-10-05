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


def test_every_directly_runnable_scratch_maker_pins_its_temp_root() -> None:
    """Predicate over real source: an entry that relies on the ambient temp root pins it.

    The pin used to live only inside perf_all.py, so `eval_all.py` -- which spawns the C0
    evaluation that builds a real SQLite database -- dropped a 960 KB scratch directory
    into core/ the moment CPython fell back to the current directory. Naming the entries
    from memory would leave the next one unpinned forever (there are 22 scripts in this
    class, not three), so the population is derived from what the files actually do:
    top-level entry, creates a temp root without an explicit ``dir=``, calls no pin.
    """

    import ast

    offenders: list[str] = []
    pinned: list[str] = []
    for script in sorted(SCRIPTS.glob("*.py")):
        source = script.read_text(encoding="utf-8")
        if '__name__ == "__main__"' not in source:
            continue
        try:
            tree = ast.parse(source)
        except SyntaxError:
            raise AssertionError(f"{script.name} does not parse") from None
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

    assert not offenders, f"entries create scratch inside the worktree: {offenders}"
    # Non-vacuity: the scan must be holding a real population. These two were the
    # instances that leaked before the class was closed.
    assert len(pinned) >= 20, f"the scan found only {len(pinned)} scripts: {pinned}"
    for name in ("eval_c0_chinese.py", "startup_time.py", "frozen_smoke.py"):
        assert name in pinned, f"{name} is outside the population the fence covers"


def test_the_orchestrating_gates_pin_before_they_spawn() -> None:
    """The three entries that spawn other scripts pin the root for the whole tree.

    They create no scratch of their own, so the predicate above cannot see them --
    which is exactly why they are named here: a child inherits the redirect only if
    the orchestrator set it first.
    """

    for name in GATE_ENTRIES:
        source = (SCRIPTS / name).read_text(encoding="utf-8")
        assert "pin_scratch_root(" in source, f"{name} spawns children unpinned"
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
