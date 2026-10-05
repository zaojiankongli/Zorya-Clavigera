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


def _scratch_scan() -> tuple[list[str], list[str]]:
    """Split core/scripts into pinned / unpinned by what each file actually does."""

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
    return offenders, pinned


# Scripts that still build scratch on the ambient temp root. Each is a leak the moment
# CPython falls back to the current directory (AGENTS.md lists first_token.py,
# turn_cost.py, cancel_latency.py, perf_baseline.py, startup_time.py, db_growth.py and
# eval_c0_chinese.py as directly runnable), so the list is debt, not a design.
# Pinning one means deleting its name here in the same commit.
UNPINNED_DEBT = frozenset(
    {
        "cancel_latency.py",
        "db_growth.py",
        "eval_c0_chinese.py",
        "eval_embedding_chinese.py",
        "eval_open_embedding_retrieval.py",
        "eval_open_memory_quality.py",
        "eval_persona_dialogue.py",
        "eval_runtime_memory_lifecycle.py",
        "eval_shared_project_lifecycle.py",
        "explain_hotpaths.py",
        "first_token.py",
        "freeze_smoke.py",
        "frozen_smoke.py",
        "perf_baseline.py",
        "perf_hotpath_ab.py",
        "probe_sqlite_encryption.py",
        "profile_hotpaths.py",
        "prompt_assembly.py",
        "session_stability.py",
        "startup_time.py",
        "stmt_attribution.py",
        "turn_cost.py",
    }
)


def test_the_unpinned_scratch_makers_are_exactly_the_recorded_debt() -> None:
    """Nothing new leaks quietly, and every closed instance has to be accounted for.

    The population comes from the files, not from a list of entries someone remembered:
    ``eval_all.py`` used to be the only unpinned gate anyone had noticed, while 22
    scripts build scratch the same way -- they had simply never been run outside
    ``perf_all.py``, which pins the root before spawning them. A 23rd entry turns this
    red, and pinning one turns it red until the debt list shrinks, so the register can
    only move in one direction.
    """

    offenders, pinned = _scratch_scan()
    assert set(offenders) == set(UNPINNED_DEBT), (
        f"newly unpinned: {sorted(set(offenders) - set(UNPINNED_DEBT))}; "
        f"pinned but still listed: {sorted(set(UNPINNED_DEBT) - set(offenders))}"
    )
    # Non-vacuity: the scan must see a real population on both sides.
    assert len(offenders) >= 20, f"the scan found only {len(offenders)} offenders"
    assert "acceptance_smoke.py" in pinned, f"pinned side is empty-ish: {pinned}"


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
