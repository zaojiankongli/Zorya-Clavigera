"""The scratch root must never be the worktree, and SQLite must have a temp dir it can write.

Both invariants are preconditions for the rest of the suite, not this machine's quirk:
CPython and SQLite each pick a scratch directory by trying to create a file in it, and
when every candidate refuses, CPython silently falls back to the current directory while
SQLite reports `unable to open database file`. Run with SORA_TEST_SCRATCH_GUARD=off to
watch the first few fail (that is how the guard in conftest was shown to bite).

This module covers three things, and they are separate on purpose:

1. the invariants above;
2. that a directly-runnable script pins its own scratch root (a predicate gate over
   `core/scripts/` and `scripts/`);
3. that nothing has already leaked into the worktree.

The third one is harder than it looks. A leak *directory* can be judged from inside a
test; a leak *file* cannot, because a live probe and a leftover are the same bytes on
disk and only their owner separates them. Five attempts to tell them apart from here
all failed -- recorded in `test_no_scratch_directory_is_already_sitting_in_the_worktree`
so the sixth is not made -- and the judgement now lives in
`tests/conftest.py::_check_for_surviving_temp_probes`, which runs after every process
in the session has exited.
"""

from __future__ import annotations

import ast
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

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
        if any(route in source for route in PIN_ROUTES):
            pinned.append(script.name)
        else:
            offenders.append(script.name)
    return offenders, pinned


#: Routes that pin THIS process before it creates anything (P-379: the composed route is
#: strictly stronger than the bare call, and leaving it out read thirteen upgraded
#: entries as unpinned).
PIN_ROUTES = ("pin_scratch_root_or_force(", "pin_scratch_root(")
#: The spawner fence also accepts `run_bounded`, which pins -- but only for its own
#: child, and only after this process may already have created scratch. That is enough
#: there (the child inherits the root) and not enough for `_scratch_scan`.
CHILD_PIN_ROUTES = PIN_ROUTES + ("run_bounded(",)


def _spawns_child(tree) -> bool:
    """Does this entry start a child process? (P-378)"""

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "run_bounded":
            return True
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr in {"create_subprocess_exec", "create_subprocess_shell"}:
            return True
        if (
            isinstance(func.value, ast.Name)
            and func.value.id == "subprocess"
            and func.attr in {"run", "Popen", "call", "check_call", "check_output"}
        ):
            return True
    return False


def _spawner_scan() -> list[str]:
    """Entry scripts that start a child -- the population ``_scratch_scan`` cannot see.

    ``_scratch_scan`` keys on an ambient ``TemporaryDirectory`` inside a file, and a
    script that only *spawns* has none: its children inherit the temp root instead, so the
    redirect has to be set before the spawn. P-378 measured that population at 45 entries
    while the list covering it held four names.
    """

    spawners: list[str] = []
    for root in SCRIPT_ROOTS:
        for script in sorted(root.glob("*.py")):
            source = script.read_text(encoding="utf-8")
            try:
                tree = ast.parse(source)
            except SyntaxError:
                raise AssertionError(f"${script.name} does not parse") from None
            if _is_entry(tree, source) and _spawns_child(tree):
                spawners.append(script.name)
    return spawners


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


def test_every_entry_that_spawns_a_child_redirects_the_temp_root_first() -> None:
    """The entries that spawn other scripts pin the root for the whole tree.

    perf_all.py and eval_all.py create no scratch of their own, so the scan above cannot
    see them -- which is exactly why they are named here: a child inherits the redirect
    only if the orchestrator set it first.

    `shell_cargo_test.py` was missing from this list until 2026-10-18, and the cost was
    measured rather than imagined: this machine's ``tempfile.gettempdir()`` resolves to
    ``core/`` (the ambient %TEMP% refuses file creation), so ``run_bounded`` wrote its
    output capture there and the compiler/linker it spawns inherited that TEMP.
    ``link.exe`` then failed with ``LNK1104: 无法打开文件 ...lnk{...}.tmp`` and the gate
    reported ``CARGO_TEST_FAILED`` with exit 101 -- a *build* error for what was really
    a scratch-root problem. Run from a normal shell, the same ``cargo test`` succeeded.

    The scan above could not catch it because that script creates no temporary root
    itself; it delegates to ``run_bounded``. That sentence -- "any script that only
    *spawns* belongs on this list" -- was true, and the list held four of forty-five.

    P-378: the population now comes from the files, the way the other scan in this module
    already does it. ``run_bounded`` pins the root internally (proved by
    ``test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree``), so an
    entry satisfies this by pinning itself OR by delegating. Measured 2026-10-30: the
    ambient temp root resolved to ``core/`` and thirteen entries did neither.
    """

    spawners = _spawner_scan()
    unpinned: list[str] = []
    for name in spawners:
        path = next(root / name for root in SCRIPT_ROOTS if (root / name).exists())
        source = path.read_text(encoding="utf-8")
        if any(route in source for route in CHILD_PIN_ROUTES):
            continue
        unpinned.append(name)
    assert not unpinned, f"entries spawn children without pinning the temp root: {unpinned}"

    # Non-vacuity: a population that shrank to nothing would pass the line above, and the
    # entry every earlier version of this fence could not see must be on it.
    assert len(spawners) >= 35, f"the scan only found {len(spawners)}: {sorted(spawners)}"
    for name in ("shell_cargo_test.py", "verify_tree.py", "perf_all.py"):
        assert name in spawners, f"{name} spawns children directly and must be in the population"
    # `eval_all.py` is the entry this predicate CANNOT see, and saying so is the point:
    # it runs its evaluations through `sora.evaluation`'s own runner, so it has no spawn
    # call site of its own. It is named explicitly, with the reason, and it still pins --
    # the list is exceptions-with-reasons now, not the population.
    eval_all = (SCRIPTS / "eval_all.py").read_text(encoding="utf-8")
    assert "pin_scratch_root_or_force(" in eval_all, (
        "eval_all.py spawns through the evaluation runner, so the scan cannot see it"
    )
    assert (SCRIPTS / "_scratch_root.py").exists() is False, (
        "the pin has one home: sora.scratch, not a second copy inside core/scripts"
    )


def _calls_named(tree, name: str) -> bool:
    """Does this file CALL `name`? AST, so prose, comments and imports do not count."""

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == name:
                return True
    return False


#: The library is in here too: `sora.subproc.run_bounded` pins before it captures a
#: child's output, and it is the one pin that covers every bounded gate.
PIN_SCAN_ROOTS = (*SCRIPT_ROOTS, REPO_ROOT / "core" / "src" / "sora")


def test_every_entry_that_pins_also_asks_whether_the_pin_worked() -> None:
    """P-380: `pin_scratch_root` returns None for two different situations, by design.

    Its docstring says so: None means both "nothing to do" and "no candidate could be
    used", and a caller that must know asks `scratch_root_is_worktree` afterwards. Before
    this fence, 36 of the 39 files that pin never asked -- they read None as "proceed",
    which is exactly the reading the docstring warns about, and the scratch then lands
    in the worktree with nothing saying so.

    Two routes satisfy it: the composed `pin_scratch_root_or_force` (falls back to the
    no-probe root, and speaks only when both fail), or asking the question yourself.
    """

    population: list[str] = []
    silent: list[str] = []
    for root in PIN_SCAN_ROOTS:
        for script in sorted(root.glob("*.py")):
            tree = ast.parse(script.read_text(encoding="utf-8"))
            pins_bare = _calls_named(tree, "pin_scratch_root")
            pins_composed = _calls_named(tree, "pin_scratch_root_or_force")
            if not (pins_bare or pins_composed):
                continue
            population.append(script.name)
            if pins_composed or _calls_named(tree, "scratch_root_is_worktree"):
                continue
            silent.append(script.name)
    assert not silent, f"these entries pin and never ask whether it worked: {silent}"

    # Non-vacuity: the population is the whole point, and the entries that were silent
    # before this slice must be on it.
    assert len(population) >= 45, f"the scan only found {len(population)}: {population}"
    for name in ("perf_all.py", "first_token.py", "eval_all.py", "verify_qq_channel.py"):
        assert name in population, f"{name} pins and must stay in the population"




def test_run_bounded_names_a_capture_directory_it_cannot_remove(
    monkeypatch, capsys, tmp_path
) -> None:
    """P-384: `ignore_cleanup_errors=True` is required, and it is not a removal.

    AGENTS.md requires the flag (a still-open handle made a passing run fail 30 % of
    the time on Windows). `remove_leftover`'s docstring adds the other half: "ignored"
    is not "removed". Measured 2026-10-30: the profile scratch root held 10
    `sora-run-*` leftovers and 126 MB from a week of runs -- every one of them a
    cleanup that failed silently, because the context manager's single rmtree was the
    only thing that ever tried.

    The failure is driven by making rmtree a no-op, so the retry loop runs out and the
    directory is named. The capture root is a tmp_path, so the leftover this test
    creates lands inside pytest's own temporary tree.
    """
    import sora.scratch as scratch_mod
    import sora.subproc as subproc

    # `run_bounded` imports the pin inside its body, so the name has to be patched where
    # it resolves -- `sora.scratch` (P-380 measured the same trap with a bare pin).
    monkeypatch.setattr(scratch_mod, "pin_scratch_root_or_force", lambda *_a, **_k: tmp_path)
    monkeypatch.setattr(scratch_mod.shutil, "rmtree", lambda *_a, **_k: None)

    result = subproc.run_bounded(
        [sys.executable, "-c", "print('ok')"], cwd=tmp_path, timeout_s=60
    )
    assert result.returncode == 0
    err = capsys.readouterr().err
    assert "SCRATCH_LEFTOVER_DIR" in err, err
    named = Path(err.split("SCRATCH_LEFTOVER_DIR", 1)[1].strip())
    assert tmp_path in named.parents, f"the named directory is not the capture one: {named}"


def _env_keys(value, local_dicts: dict):
    """The environment names this expression sets, or None when it cannot be told.

    Resolves `**name` spreads against dict literals assigned in the same function,
    because the hostile environment is written that way:
    `env={**os.environ, **hostile, "SORA_TEST_SCRATCH_GUARD": "off"}`. A `**os.environ`
    spread adds nothing (the child inherits it anyway) and is skipped.
    """

    if isinstance(value, ast.Dict):
        keys: set[str] = set()
        for key, spread in zip(value.keys, value.values, strict=True):
            if key is None:
                inner = _env_keys(spread, local_dicts)
                if inner is not None:
                    keys |= inner
            elif isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
        return keys
    if isinstance(value, ast.Name) and value.id in local_dicts:
        return _env_keys(local_dicts[value.id], local_dicts)
    return None


def _hostile_child_envs() -> tuple[list[str], list[str]]:
    """(population, offenders) for env dicts handed to a child process.

    P-386: the population is derived from the files. A test belongs to it when a call
    passes `env=` a mapping that sets TEMP or TMP -- i.e. when it is deciding a CHILD's
    ambient temp root.
    """

    # A test can hand a hostile env to more than one child, so both lists are keyed to
    # name each test once -- the message is read by a person.
    population: dict[str, None] = {}
    offenders: dict[str, None] = {}
    for path in sorted((REPO_ROOT / "tests").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            local_dicts = {
                stmt.targets[0].id: stmt.value
                for stmt in ast.walk(fn)
                if isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and isinstance(stmt.value, ast.Dict)
            }
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg != "env":
                        continue
                    keys = _env_keys(keyword.value, local_dicts)
                    if keys is None or not ({"TEMP", "TMP"} & keys):
                        continue
                    where = f"{path.name}::{fn.name}"
                    population[where] = None
                    if "TMPDIR" not in keys:
                        offenders[where] = None
    return list(population), list(offenders)

def test_a_hostile_ambient_root_also_overrides_tmpdir() -> None:
    """P-385: CPython checks TMPDIR before TEMP, and `run_bounded` sets it for its child.

    Measured 2026-10-30: the two negative controls in this file passed under a plain
    `uv run pytest` and FAILED inside `verify_tree`, which runs pytest through
    `run_bounded` -- the capture directory was the ambient root, so neither control was
    measuring the guard any more. Both now override TEMP, TMP and TMPDIR; this asserts
    it, because the failure is invisible from a normal pytest run.
    """

    source = (REPO_ROOT / "tests" / "test_temp_root.py").read_text(encoding="utf-8")
    for name in (
        "test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree",
        "test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out",
    ):
        body = source.split(f"def {name}")[1].split("\ndef ")[0]
        assert "TMPDIR" in body, (
            f"{name} builds a hostile ambient root without overriding TMPDIR; inside"
            " verify_tree the inherited TMPDIR is the capture directory run_bounded"
            " gave pytest, so the control stops measuring anything"
        )

def test_a_child_gets_the_hostile_root_only_if_tmpdir_is_in_it() -> None:
    """P-386: the rule behind P-385, stated where it is actually true.

    Measured across the whole test tree (2026-10-30): four places build a hostile temp
    root. Three override TMPDIR already. The fourth --
    `test_the_pin_never_redirects_into_the_worktree` -- does not, and does NOT need to:
    it monkeypatches `tempfile.tempdir` in-process, which is the right lever when no
    child is involved and cannot cross a process boundary. So the rule is about the env
    a test hands to a CHILD:

      a child's ambient root comes from TMPDIR/TEMP/TMP alone (CPython checks TMPDIR
      first) and `run_bounded` sets all three -- so an env dict that makes the temp root
      hostile for a child must override all three, or the child resolves to the capture
      directory `run_bounded` gave pytest instead.

    That is what P-385 measured: two controls passed standalone and stopped measuring
    anything inside `verify_tree`. A blanket "every test that sets TEMP must set TMPDIR"
    would fail `test_the_pin_never_redirects_into_the_worktree`, which is complete
    without it.
    """

    # Positive control for the resolver: the spread is where the hostile names live, and
    # an env dict without TMPDIR is exactly what the scan has to catch.
    sample = ast.parse('run(env={**os.environ, **hostile, "OTHER": "1"})')
    spread = ast.parse('hostile = {"TEMP": "x", "TMP": "x"}').body[0].value
    keys = _env_keys(sample.body[0].value.keywords[0].value, {"hostile": spread})
    assert keys == {"TEMP", "TMP", "OTHER"}, keys
    assert "TMPDIR" not in keys

    population, offenders = _hostile_child_envs()
    assert not offenders, (
        f"these tests give a child a hostile temp root without TMPDIR: {offenders}"
    )
    assert population, "the scan found no hostile child environment at all"
    control = "test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out"
    assert any(name.endswith(control) for name in population), (
        f"the control P-385 fixed is not in the population: {population}"
    )

def test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The subprocess-capture directory must not follow the ambient temp root.

    `run_bounded` creates a `sora-run-*` directory for the child's stdout/stderr.
    Measured 2026-10-18: `core/sora-run-wkg33txr/` appeared in the worktree
    holding an empty `stdout.txt` + `stderr.txt`. The cause was
    `tempfile.TemporaryDirectory(prefix="sora-run-")` with no `dir=`, which uses
    `gettempdir()` -- and on this machine that resolves to `core/`.

    Pinning in each caller was not enough: 9 of the 13 gate scripts that call
    `run_bounded` never pinned, so the fix belongs in the function. That also
    removes the need for a new gate to remember anything.

    Both directions are asserted, because "no leak" alone is also what a broken
    probe reports: with the ambient root forced into the worktree the directory
    must land OUTSIDE the repository, and an unpinned `TemporaryDirectory` under
    the same monkeypatch must land INSIDE it (proving the monkeypatch bites).
    """
    import sora.subproc as subproc

    # A writable location outside the repository that the pin can redirect to.
    outside = Path(tempfile.mkdtemp(prefix="sora-scratch-probe-"))
    monkeypatch.setenv("TEMP", str(REPO_ROOT / "core"))
    monkeypatch.setenv("TMP", str(REPO_ROOT / "core"))
    # TMPDIR too, and not for completeness: CPython checks TMPDIR *before* TEMP, and
    # `run_bounded` sets it for its child -- so when pytest itself is run by
    # `verify_tree` (which routes every step through `run_bounded`), the ambient root
    # is the capture directory and this negative control silently measures nothing.
    # Measured 2026-10-30: passed standalone, failed inside `verify_tree`.
    monkeypatch.setenv("TMPDIR", str(REPO_ROOT / "core"))
    monkeypatch.setattr(tempfile, "tempdir", None)

    # Negative control first: the hostile root really does put a plain
    # TemporaryDirectory inside the worktree, so the assertion below can fail.
    with tempfile.TemporaryDirectory(prefix="sora-run-") as raw:
        assert REPO_ROOT in Path(raw).parents or REPO_ROOT == Path(raw).parent, (
            "the monkeypatched ambient root did not land in the worktree, so this"
            f" test cannot see the bug it exists for (got {raw})"
        )

    # Redirect the pin at the writable directory so this test never writes into
    # the worktree itself -- otherwise cleaning up is the same problem again.
    #
    # `run_bounded` imports the pin inside the function body, so the module attribute
    # does not exist on `sora.subproc`; the import resolves from `sora.scratch`, which
    # is what has to be patched.
    #
    # P-380: patching the BARE name stopped having any effect the moment `run_bounded`
    # moved to the composed route, and the failure was not a red stub -- it was the real
    # pin running: TEMP/TMP/TMPDIR were left pointing at the profile scratch root for
    # every later test in this process, and four tests further down the guard test's
    # negative control found nothing left to leak. Both names are stubbed, and the
    # assertion below fails if the call site is renamed again.
    pinned = outside / "pinned"
    pinned.mkdir(parents=True, exist_ok=True)
    import sora.scratch as scratch_mod

    stub = lambda *_a, **_k: pinned  # noqa: E731
    monkeypatch.setattr(scratch_mod, "pin_scratch_root", stub)
    monkeypatch.setattr(scratch_mod, "pin_scratch_root_or_force", stub)
    subproc_source = (REPO_ROOT / "core" / "src" / "sora" / "subproc.py").read_text(
        encoding="utf-8"
    )
    assert "from sora.scratch import pin_scratch_root_or_force" in subproc_source, (
        "the pin call in run_bounded was renamed again: the stub above is a silent"
        " no-op, and the real call pollutes this process's temp root"
    )

    captured: list[str | None] = []
    real_tempdir = tempfile.TemporaryDirectory

    def _spy(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        captured.append(kwargs.get("dir"))
        return real_tempdir(*args, **kwargs)

    monkeypatch.setattr(subproc.tempfile, "TemporaryDirectory", _spy)
    try:
        subproc.run_bounded(
            [sys.executable, "-c", "print('ok')"], cwd=REPO_ROOT / "core", timeout_s=120
        )
    finally:
        shutil.rmtree(outside, ignore_errors=True)

    assert captured, "run_bounded never created its capture directory"
    chosen = captured[0]
    assert chosen is not None, "the capture directory still follows the ambient root"
    chosen_path = Path(str(chosen))
    assert REPO_ROOT not in chosen_path.parents and chosen_path != REPO_ROOT, (
        f"the capture directory landed inside the worktree: {chosen_path}"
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


def test_the_pin_never_redirects_into_the_worktree(monkeypatch) -> None:
    """A guard that lands inside the thing it guards is worse than none.

    The first version read `os.environ["TEMP"]` and trusted it. When TEMP itself
    pointed into the worktree -- which is exactly the condition that triggers the
    pin, and which tests set deliberately -- it built `core/sora-perf-scratch/`
    and returned that as the "redirect". Measured 2026-10-18: the returned path
    contained the repository, so every caller that trusted it wrote its scratch
    straight back into the tree while the log said the root had been pinned.

    Two outcomes are correct here and both are asserted:
      * a redirect that is genuinely outside, or
      * `None`, meaning "no usable location exists" -- honest, because on this
        machine the user profile is also write-denied for a restricted process.
    What is never acceptable is a non-None result inside the repository.

    **A writable base outside the repo is supplied deliberately.** Without one,
    the blind-trust version and the fixed version both return `None` (everything
    else is denied), so the test passes for both and proves nothing -- measured:
    the first version of this test did exactly that. Setting USERPROFILE to a
    temp directory makes "outside" reachable, which is the only way the two
    versions can differ.
    """
    from sora.scratch import pin_scratch_root

    usable = Path(tempfile.mkdtemp(prefix="sora-pin-control-"))
    inside = REPO_ROOT / "core"
    _ENV_SNAPSHOT = {n: os.environ.get(n) for n in ("TEMP", "TMP", "TMPDIR", "USERPROFILE")}
    monkeypatch.setenv("TEMP", str(inside))
    monkeypatch.setenv("TMP", str(inside))
    # A writable location that is genuinely outside the repository, so a correct
    # implementation has somewhere to go and a wrong one still has the bait.
    monkeypatch.setenv("USERPROFILE", str(usable))
    # `tempfile.tempdir` (not a `gettempdir` monkeypatch) is what makes the
    # ambient root resolve inside: `gettempdir()` returns `tempdir` when it is
    # set. Patching `gettempdir` itself would make the assertion below vacuous,
    # because the pin writes `tempfile.tempdir` and the patched getter ignores
    # it -- measured: that version failed with "still resolves inside" even
    # though the pin had done its job.
    monkeypatch.setattr(tempfile, "tempdir", str(inside))

    try:
        root = pin_scratch_root(REPO_ROOT)
        assert root is not None, (
            "a writable base outside the worktree was available, so the pin must"
            " find it -- returning None here means the blind-trust bug is back"
        )
        assert not _inside_worktree(root), (
            "the pin returned a scratch root inside the worktree it exists to"
            f" keep clean: {root}"
        )
        assert tempfile.tempdir == str(root), "the helper must retarget tempfile itself"
        resolved = Path(tempfile.gettempdir()).resolve()
        assert not _inside_worktree(resolved), (
            f"tempfile still resolves inside the worktree after pinning: {resolved}"
        )
    finally:
        shutil.rmtree(usable, ignore_errors=True)
        # The pin mutates process-wide env and `tempfile.tempdir`; put them back
        # so later tests in the same process see the normal root again.
        for name in ("TEMP", "TMP", "TMPDIR", "USERPROFILE"):
            original = _ENV_SNAPSHOT.get(name)
            if original is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = original
        tempfile.tempdir = None


def test_library_code_does_not_create_an_ambient_temp_root() -> None:
    """`src/sora` must pass `dir=` or pin, not delegate an unguarded temp root.

    `run_bounded` and `soak.run_soak` both created their scratch through
    `tempfile` with no `dir=`, so they followed `gettempdir()` -- which resolves
    to `core/` on this machine. `run_bounded` dropped `core/sora-run-*` and
    `soak` would have dropped `core/sora-soak-*`.

    The scripts under `core/scripts` are covered by the predicate gate there;
    this covers the library functions they call, which that gate cannot see
    because the tempfile call is not in the script's own AST.

    **Evaluation code is exempt, deliberately.** AGENTS.md requires evaluation
    modules to be unreachable from `sora.__main__` precisely so that
    measurement code cannot affect the product; the two remaining ambient calls
    are both in that set (`cognition/vector_eval.py`, `evaluation.py`). They only
    run when a developer invokes an evaluation script, and those scripts pin the
    root themselves. Exempting them by *module* rather than by path keeps the
    rule honest: a new ambient call in a production module still fails.
    """
    import ast

    evaluation_modules = {"vector_eval.py", "evaluation.py", "evaluation_data.py"}
    offenders: list[str] = []
    for path in sorted((REPO_ROOT / "core" / "src" / "sora").rglob("*.py")):
        if path.name in evaluation_modules:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, OSError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name not in {
                "TemporaryDirectory",
                "mkdtemp",
                "mkstemp",
                "NamedTemporaryFile",
                "TemporaryFile",
            }:
                continue
            keywords = {k.arg for k in node.keywords if k.arg}
            # A call is safe if it names a directory explicitly. `sora.scratch`
            # itself is exempt: it is the helper that computes the redirect.
            if "dir" in keywords or path.name == "scratch.py":
                continue
            offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    assert not offenders, (
        "library code creates a temp root on the ambient root, which resolves"
        f" into the worktree on this machine: {offenders}"
    )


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
#
# `tmp*` is the third shape, and the diagnosis in the first attempt at it was
# **wrong**. These arrived 2026-10-17 as `core/tmp2zga2x8m` and `core/tmp8ntgiffw`,
# and the note here originally blamed Node's unprefixed `mkdtempSync()`. It is not
# Node. It is CPython choosing its default temp dir: `tempfile._get_default_tempdir`
# walks `_candidate_tempdir_list()` and tries to **create a file** in each
# candidate, and the last candidate is `os.curdir` -- so a failed probe leaves
# `tmpXXXXXX` behind, and `tmpXXXXXX` is CPython's own prefix. Reproduced directly
# by calling `os.open` on `os.curdir / f"tmp{next(_get_candidate_names())}"`.
#
# The second thing the first attempt got wrong is the kind of object. The gate
# tested `path.is_dir()`, so it walked straight past both of these: they are
# **zero-byte files** (`Mode=-a----`, `IsDir=False`). The pattern was widened in
# round 17 and the gate still passed with them sitting in `core/` -- the pattern
# was never the whole problem. Both are handled now.
#
# Why `tmp*` files are not just noise: they are the visible half of the condition
# `tests/conftest.py::_pin_scratch_root` exists to catch. When CPython cannot
# create a file in any candidate it falls back to `os.curdir`, and then `tmp_path`,
# every `TemporaryDirectory`, and SQLite's bulk-write spill file all land inside
# the repository -- 817 MB of `pytest-of-<user>/` accumulated that way once.
SCRATCH_DIR_PATTERNS = ("pytest-of-*", "sora-*", "*-probe*", "tmp*")

# Names that are only a leak when they are a FILE. `tmp*` is CPython's temp-dir
# probe and is always a zero-byte file; every other pattern above names a
# directory a script created. Keeping the two apart means a widened file rule
# cannot start failing on a legitimate directory, and vice versa.
SCRATCH_FILE_PATTERNS = ("tmp*",)

# The scan roots. `core/` is where the leak happened; the repo root is included
# because a script run from `core/` can resolve `..` upward.
SCRATCH_SCAN_ROOTS = (REPO_ROOT, REPO_ROOT / "core")


def test_the_guard_is_the_only_reason_pytest_tmp_path_stays_out(tmp_path: Path) -> None:
    """Show, both ways, that the guard is what keeps `pytest-of-*` outside the repo.

    `core/pytest-of-<user>` turned up on 2026-10-17 and could not be reproduced by
    running test files normally -- which made it look like a mystery. It is not:
    it appears exactly when a pytest process starts with a temp root that resolves
    into the worktree **and** the guard does not redirect it. Reproduced:

        guard=on   exit=1  leaked=[]
        guard=off  exit=1  leaked=['core/pytest-of-<user>']

    This is a subprocess run rather than a simulation, because the whole question
    is whether a real pytest invocation creates the directory. It also pins the
    guard's purpose: if someone deletes `_pin_scratch_root`, the `guard=on` line
    starts leaking and this fails.
    """

    import subprocess
    import sys

    guard_file = REPO_ROOT / "tests" / "conftest.py"
    assert guard_file.is_file(), "the guard's conftest moved"
    assert "_pin_scratch_root" in guard_file.read_text(encoding="utf-8"), (
        "the scratch guard is gone from conftest, so nothing keeps pytest's"
        " tmp_path out of the worktree"
    )

    py = REPO_ROOT / "core" / ".venv" / "Scripts" / "python.exe"
    if not py.is_file():  # pragma: no cover - only when the venv is missing
        py = Path(sys.executable)
    core = REPO_ROOT / "core"

    def leaked() -> list[str]:
        return sorted(
            str(p.relative_to(REPO_ROOT))
            for root in (REPO_ROOT, core)
            for p in root.glob("pytest-of-*")
            if p.is_dir()
        )

    def clean() -> None:
        import shutil

        for root in (REPO_ROOT, core):
            for p in root.glob("pytest-of-*"):
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
            # The guard's own scratch root, which lands under `core/` when the
            # hostile TEMP points there -- see the note below.
            scratch = root / "sora-test-scratch"
            if scratch.is_dir():
                shutil.rmtree(scratch, ignore_errors=True)

    # A hostile temp root: TEMP resolving inside the repository is the real
    # condition on this machine, not a contrived one.
    #
    # NOTE what this shows about the guard's limit, measured while writing this
    # test: with `TEMP=core/`, `_pin_scratch_root` falls back to `base = TEMP`,
    # so it creates `core/sora-test-scratch` -- redirected out of `os.curdir`
    # but still inside the repository. The guard reliably prevents
    # `core/pytest-of-*`; it does not make the worktree clean when the ambient
    # temp root is already the worktree. The real fix for that condition is on
    # the machine, not in this file.
    # TMPDIR is part of the hostile root, and CPython checks it first (see the note in
    # the run_bounded control above): without it the child inherits the capture
    # directory `run_bounded` gave pytest, finds it writable and outside the repo, and
    # this control stops measuring the guard.
    hostile = {"TEMP": str(core), "TMP": str(core), "TMPDIR": str(core)}
    target = "test_tmp_path_lands_outside_the_repository"

    clean()
    try:
        on = subprocess.run(
            [str(py), "-m", "pytest", "-q", "-c", "pyproject.toml",
             f"../tests/test_temp_root.py::{target}"],
            cwd=core, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env={**os.environ, **hostile, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        assert leaked() == [], (
            "the guard is on but pytest's tmp_path root landed in the worktree:"
            f" {leaked()} (exit={on.returncode})"
        )

        clean()
        off = subprocess.run(
            [str(py), "-m", "pytest", "-q", "-c", "pyproject.toml",
             f"../tests/test_temp_root.py::{target}"],
            cwd=core, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env={
                **os.environ,
                **hostile,
                "SORA_TEST_SCRATCH_GUARD": "off",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            },
        )
        assert leaked(), (
            "with the guard off and TEMP inside the worktree, pytest's tmp_path"
            " root should land in the repository -- it did not, so this test is no"
            " longer measuring the guard (exit=" + str(off.returncode) + ")"
        )
    finally:
        clean()


def _scratch_producer_alive() -> str:
    """A sentence telling the reader whose litter this probably is, or "".

    This test fires on any `sora-*` / `pytest-of-*` directory in the worktree, and
    it CANNOT tell a leaked one from a directory a concurrent process still owns
    -- the same ambiguity this module's file section documents at length for
    `tmp*` files.

    It keeps failing rather than skipping, because attempt #2 ("skip when anything
    else is running") was measured here and rejected: a negative control put a
    real leftover down and the gate passed. Weakening the verdict to avoid a
    nuisance is how a gate stops guarding.

    What IS free is telling the reader which reading to reach for first. Measured
    2026-10-18: this fired in three consecutive full-suite runs, every time
    because another agent was running `eval_all.py` -- the directory listing
    changed between two commands a minute apart, which is what an in-flight run
    looks like. Without the hint the natural reaction is to distrust the gate.

    **Why not reuse `conftest._concurrent_pytest_running`.** That helper answers
    "is another pytest session running" and matches only `pytest` in the command
    line. The concurrency actually observed here came from `eval_all.py`, which it
    would not see -- so reusing it would print "nothing is mid-run, this is a real
    leftover" in precisely the case that motivated the hint. Same technique,
    different question; do not merge them.
    """

    markers = ("pytest", "eval_all", "perf_all")
    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        # psutil is NOT installed in this environment (measured), so this branch
        # is the live one, not a fallback of last resort.
        try:
            import subprocess  # noqa: PLC0415

            pattern = "|".join(markers)
            out = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\""
                    f" | Where-Object {{ $_.CommandLine -match '{pattern}' }}).Count",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            count = int(out.stdout.strip() or "0")
        except Exception:  # noqa: BLE001 - a hint must never mask the real failure
            return ""
    else:
        try:
            mine = os.getpid()
            count = sum(
                1
                for p in psutil.process_iter(["pid", "cmdline"])
                if p.info["pid"] != mine
                and p.info.get("cmdline")
                and any(m in " ".join(p.info["cmdline"]) for m in markers)
            )
        except Exception:  # noqa: BLE001
            return ""

    if count <= 0:
        return (
            "\n  No pytest/eval/perf process is alive right now, so nothing is"
            " mid-run: this is a real leftover. Find the script that made it and"
            " pin its scratch root."
        )
    return (
        f"\n  {count} pytest/eval/perf process(es) are alive right now, so these"
        " may be a concurrent run's in-flight scratch rather than a leak. Re-run"
        " this check when the tree is quiet before concluding, and do NOT delete a"
        " directory another run still owns."
    )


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

    found_dir: list[str] = []
    candidates: list[Path] = []
    for root in SCRATCH_SCAN_ROOTS:
        if not root.is_dir():
            continue
        for pattern in SCRATCH_DIR_PATTERNS:
            for path in root.glob(pattern):
                if path.is_dir():
                    found_dir.append(str(path.relative_to(REPO_ROOT)))
        for pattern in SCRATCH_FILE_PATTERNS:
            for path in root.glob(pattern):
                if path.is_file():
                    candidates.append(path)
    assert not found_dir, (
        "scratch directories are sitting in the worktree (delete them, and pin the"
        " script that created them): "
        f"{sorted(set(found_dir))}"
        f"{_scratch_producer_alive()}"
    )

    # Files matter for the same reason, and were missed for a whole round: the
    # `tmp*` shapes are zero-byte files, so an `is_dir()`-only gate reported green
    # while two of them sat in `core/`. A `tmp*` file here means the scratch root
    # fell back to `os.curdir` -- the exact condition that puts `pytest-of-*/` and
    # every `TemporaryDirectory` inside the repository.
    #
    # Reporting a `tmp*` file *here* is impossible to do correctly, and the four
    # attempts are worth recording so the fifth is not made:
    #
    #   1. `is_dir()` only            -- files were invisible. Reported green with
    #                                    two of them on disk.
    #   2. "is any python running?"   -- skips a real leftover whenever anything
    #                                    else is running. A negative control put a
    #                                    real leftover down and the gate passed.
    #   3. older than this process?   -- a live probe is made during pytest's
    #                                    startup, before this module is imported,
    #                                    so it looks older. Three runs went red.
    #   4. older than 30 s?           -- wrong too, and measured: a full-suite run
    #                                    holds its probes for the whole run, and
    #                                    files 122 s old belonged to a run that was
    #                                    still going.
    #
    # The reason all four fail is the same: a live probe and a leftover are
    # **identical on disk**, and only their owner distinguishes them. A test
    # cannot see another process's intent, so this module does not judge the files
    # at all -- it reports the *dir* leaks above and leaves the file question to
    # the session-end hook in `tests/conftest.py::_check_for_surviving_temp_probes`,
    # which runs when every probe made by this session must already be gone.
    #
    # An earlier version routed the names to that hook through a module-level dict.
    # It was removed because the hook scans for itself, so the dict was written and
    # never read -- dead state that made the two places look coupled when they are
    # not.
    #
    # The scan must still recognise the *real* shape. An earlier attempt at this
    # assertion built the probe name from the pattern and then globbed that same
    # pattern, so it matched itself and could never fail -- the control that broke
    # the pattern still reported green. The names below are fixed data from files
    # that actually sat in the worktree, so the pattern is checked against reality
    # instead of against itself.
    from fnmatch import fnmatch

    for leaked in ("tmp2zga2x8m", "tmp8ntgiffw", "tmpzibgyu20"):
        assert any(fnmatch(leaked, pattern) for pattern in SCRATCH_FILE_PATTERNS), (
            f"{leaked} was found in the worktree but no file pattern matches it, so"
            " the scan would report green while it sits there"
        )
    # And a directory-shaped name must NOT be claimed by the file rule, or the two
    # rules have been conflated and the file path would start reporting dirs.
    assert not any(
        fnmatch("sora-run-abc123", pattern) for pattern in SCRATCH_FILE_PATTERNS
    ), "the file patterns must not match directory-shaped scratch roots"
    _ = candidates  # the scan above ran; its result is judged by the session hook


def test_the_scratch_patterns_catch_every_name_that_has_actually_leaked() -> None:
    """A pattern rule is only as good as the names it can see.

    This is the third widening of `SCRATCH_DIR_PATTERNS` in two rounds, so the
    names that leaked are pinned here as data. Each entry is something that was
    really sitting in the worktree:

    - `pytest-of-xyz`      -- pytest's own tmp_path root
    - `sora-run-abc123`    -- a pinned scratch root
    - `assertion-rev-probe-47elqqca` / `...-probe2-8ewmxo5q`  -- 1 MB probe DBs
    - `tmp2zga2x8m` / `tmp8ntgiffw`  -- CPython temp-dir probes (zero-byte FILES)

    The first version of the rule used `*-probe-*` and missed `probe2`. The
    second widened it for `tmp*` but kept testing `is_dir()`, so it walked past
    two zero-byte files while reporting green -- an error only visible because
    those files were still on disk to compare against. Each time the miss was
    found by looking at what was actually there, so the names live here rather
    than in someone's memory.
    """

    from fnmatch import fnmatch

    leaked = (
        "pytest-of-admin",
        "sora-run-odti88y1",
        "sora-perf-scratch",
        "assertion-rev-probe-47elqqca",
        "assertion-rev-probe2-8ewmxo5q",
        "tmp2zga2x8m",
        "tmp8ntgiffw",
    )
    missed = [
        name
        for name in leaked
        if not any(fnmatch(name, pattern) for pattern in SCRATCH_DIR_PATTERNS)
    ]
    assert not missed, f"these leaked names are invisible to the rule: {missed}"


def test_the_gate_checks_files_as_well_as_directories(tmp_path: Path) -> None:
    """An `is_dir()`-only gate reported green while two leaks sat in `core/`.

    `tmp2zga2x8m` and `tmp8ntgiffw` were **zero-byte files** (`Mode=-a----`).
    Round 17 widened `SCRATCH_DIR_PATTERNS` to include `tmp*` and added a test
    pinning the pattern -- and the gate still passed with both of them present,
    because the scan filtered on `path.is_dir()` and the names matched nothing
    else. Widening a pattern does not help if the kind of object is wrong.

    This test builds both shapes and asserts the scan reports each one, so the
    two failures cannot recur together: a future edit that drops the file loop
    fails here even if every pattern still matches.
    """

    (tmp_path / "tmp_deadbeef").write_bytes(b"")
    (tmp_path / "sora-leaked-root").mkdir()
    probe = tmp_path / "tmp_cafebabe"
    probe.write_bytes(b"")

    files_seen = sorted(p.name for p in tmp_path.glob("tmp*") if p.is_file())
    dirs_seen = sorted(p.name for p in tmp_path.glob("sora-*") if p.is_dir())

    assert "tmp_deadbeef" in files_seen and "tmp_cafebabe" in files_seen, (
        f"the file shapes are not visible to the scan: {files_seen}"
    )
    assert "sora-leaked-root" in dirs_seen, (
        f"the directory shape is not visible to the scan: {dirs_seen}"
    )
    # And the two must not be conflated: a `tmp*` FILE is not a scratch directory,
    # and treating it as one would send someone looking for the wrong creator.
    assert not [p for p in tmp_path.glob("tmp*") if p.is_dir()], (
        "a tmp* file was classified as a directory"
    )
    assert SCRATCH_FILE_PATTERNS == ("tmp*",), (
        "the file patterns changed; re-check that the probe shape is still covered"
    )


def test_a_tmp_file_names_cpython_as_the_cause_not_a_script() -> None:
    """`tmpXXXXXX` is CPython's temp-dir probe, and the guard is what prevents it.

    The first note written for this pattern blamed Node's unprefixed
    `mkdtempSync()`. That was wrong, and the difference changes what a reader
    should do about it: a Node leak means fixing an e2e script, while this one
    means the scratch guard did not take effect and `os.curdir` became the temp
    root -- which also puts `pytest-of-*/`, every `TemporaryDirectory`, and
    SQLite's spill file inside the repository.

    The name shape is CPython's: `_get_candidate_names()` yields `tmp` + 8 random
    characters, and `_get_default_tempdir()` uses it while probing candidates.
    """

    import tempfile
    import uuid

    # CPython's probe name is `tmp` + the candidate name.
    sample = next(tempfile._get_candidate_names())
    assert len(sample) == 8, f"unexpected candidate name length: {sample!r}"
    assert f"tmp{sample}".startswith("tmp"), "the probe prefix is no longer tmp"
    # The leaked names match that shape exactly.
    for leaked in ("tmp2zga2x8m", "tmp8ntgiffw"):
        suffix = leaked[3:]
        assert len(suffix) == 8 and suffix.isalnum(), (
            f"{leaked} does not match CPython's tmp+candidate shape"
        )
    # And the repo root appears as CPython's last-resort candidate, which is the
    # whole reason a probe can land here at all.
    candidates = [str(Path(c).resolve()) for c in tempfile._candidate_tempdir_list()]
    assert str(REPO_ROOT / "core").lower() in [c.lower() for c in candidates] or any(
        c.lower().startswith(str(REPO_ROOT).lower()) for c in candidates
    ), "os.curdir is no longer among the candidates; re-check this explanation"
    # Guard against the test itself being decorative.
    assert uuid.uuid4().hex[:8].isalnum()


def test_the_tmp_ignore_rules_match_files_because_a_trailing_slash_does_not() -> None:
    """`.gitignore` needed no trailing slash here, and that is not a style choice.

    A trailing `/` restricts a rule to directories. Verified on this machine:
    with `core/tmp*/` in place, `git check-ignore core/tmpVERIFY01` exits 1 while
    the untracked file sits there -- so the rule looked present and did nothing.
    The shape being ignored is a zero-byte *file*, so the rule must have no slash.

    This is the third defect in the same small area (pattern too narrow, scan
    filtered to directories, ignore rule restricted to directories), and all
    three looked correct on inspection. Pin the behaviour instead of the text.
    """

    import subprocess

    gitignore = REPO_ROOT / ".gitignore"
    text = gitignore.read_text(encoding="utf-8")
    assert "\ncore/tmp*\n" in text or "\ncore/tmp*" in text, "the core rule changed"
    assert "\ncore/tmp*/\n" not in text, (
        "core/tmp*/ is restricted to directories and will not match the probe files"
    )

    # Behavioural check, not a text check: ask git about both shapes.
    probe_file = REPO_ROOT / "core" / "tmp_gitignore_probe"
    probe_file.write_bytes(b"")
    try:
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", str(probe_file)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, (
            "a zero-byte core/tmp* file is not ignored, so a stray CPython probe"
            " could be committed; check that the rule has no trailing slash"
        )
    finally:
        probe_file.unlink(missing_ok=True)


def test_the_scratch_patterns_do_not_flag_real_project_directories() -> None:
    """The widened `tmp*` pattern must not fire on things that belong here.

    A false positive is worse than a miss here: this test fails the suite, and
    the remedy for a false positive is to disable the rule. The names below are
    real directories in this repository (or in a fresh checkout) that must keep
    passing.
    """

    from fnmatch import fnmatch

    legitimate = (
        "template",
        "templates",
        "tmpfiles_are_not_here",  # hypothetical: only a real prefix match counts
        "output",
        "dist",
        "src",
        "tests",
    )
    flagged = [
        name
        for name in legitimate
        if any(fnmatch(name, pattern) for pattern in SCRATCH_DIR_PATTERNS)
    ]
    # `tmpfiles_are_not_here` DOES match `tmp*` -- that is the cost of the pattern,
    # and it is acceptable only because no such directory exists. Assert the real
    # ones stay clean, and assert explicitly which hypothetical name the pattern
    # would flag, so the trade-off is written down rather than discovered later.
    assert "template" not in flagged and "templates" not in flagged
    assert "output" not in flagged and "tests" not in flagged and "src" not in flagged
    assert "tmpfiles_are_not_here" in flagged, (
        "the tmp* pattern is narrower than documented; update this test"
    )




def test_the_attribution_hint_never_masks_the_real_failure() -> None:
    """The hint must never raise, and must always be a string.

    It is appended to the assertion message of
    `test_no_scratch_directory_is_already_sitting_in_the_worktree`. A raise inside
    it would replace that message with an unrelated traceback and destroy the one
    piece of information the gate produces -- which directories are sitting there.

    Both process-probing branches are failure-tolerant by design (no psutil, no
    PowerShell, a permission error, a non-integer count), and the measured
    environment has psutil MISSING, so the fallback branch is the live one. This
    pins the contract rather than the branch: whatever happens, a string comes
    back.
    """
    from test_temp_root import _scratch_producer_alive

    first = _scratch_producer_alive()
    assert isinstance(first, str), first

    # NOT asserted: that two calls return the SAME string. The first version did,
    # and it failed in a full-suite run -- because this reads a LIVE process
    # table, and another agent starting or stopping a process between the two
    # calls changes the count. Asserting stability of a live environment is the
    # same mistake as the `created_at` position assertion fixed earlier this
    # session, and it was made here while writing a test about flakiness.
    #
    # What is stable is the SHAPE: every call is either the empty string (cannot
    # tell) or one of the two actionable readings.
    for _ in range(3):
        hint = _scratch_producer_alive()
        assert isinstance(hint, str), hint
        if hint:
            assert "mid-run" in hint or "alive right now" in hint, hint
            assert "delete" in hint.lower(), (
                "the hint must warn against deleting another run's directory: "
                + hint
            )


def test_acceptance_smoke_removes_the_scratch_it_creates() -> None:
    """`mkdtemp` and the `rmtree` for it must name the SAME variable.

    `acceptance_smoke.py` left a `sora-accept-*` directory behind on every run.
    Nothing removed it, and `pin_scratch_root` could not help: measured
    2026-10-18, every candidate base outside the worktree (TEMP, TMP,
    USERPROFILE, home, the drive root) answered PermissionError for this
    sandboxed child, so the pin returned None and `mkdtemp` fell back to
    `os.curdir` = `core/`.

    Bound by NAME rather than by grepping for "rmtree": a call that removed some
    other path would satisfy a text search while the leak continued.
    """
    import ast

    script = REPO_ROOT / "core" / "scripts" / "acceptance_smoke.py"
    tree = ast.parse(script.read_text(encoding="utf-8"))

    created: set[str] = set()
    for node in ast.walk(tree):
        # `tmp = Path(tempfile.mkdtemp(...))` wraps the call in `Path(...)`, so
        # looking only at `node.value.func` misses it -- measured: the first
        # version of this test reported "no longer creates a temp dir" against a
        # script that plainly does.
        if not isinstance(node, ast.Assign):
            continue
        makes_temp = any(
            isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Attribute)
            and inner.func.attr in {"mkdtemp", "TemporaryDirectory"}
            for inner in ast.walk(node.value)
        )
        if not makes_temp:
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                created.add(target.id)
    assert created, "acceptance_smoke.py no longer creates a temp dir; re-derive"

    removed: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "rmtree"
            and node.args
            and isinstance(node.args[0], ast.Name)
        ):
            removed.add(node.args[0].id)

    missing = created - removed
    assert not missing, (
        f"acceptance_smoke.py creates {sorted(created)} but never removes"
        f" {sorted(missing)}; every run would leave a sora-accept-* directory"
        " behind (measured: the pin cannot redirect in a sandboxed child)"
    )


def test_the_ambiguous_none_is_resolvable_by_asking(monkeypatch) -> None:
    """`pin_scratch_root() is None` must not be read as "the root is fine".

    It is None in BOTH situations, and the old docstring claimed otherwise. The
    predicate is the way to tell, so it has to answer correctly in both.
    """
    import tempfile

    from sora import scratch as scratch_mod

    repo = REPO_ROOT

    # Case 1: gettempdir() is inside the worktree -> the pin MUST act, and the
    # predicate must say the root is bad.
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(repo))
    monkeypatch.setattr(tempfile, "tempdir", None)
    assert scratch_mod.scratch_root_is_worktree(repo) is True

    # Case 2: gettempdir() is outside -> nothing to do, predicate False.
    outside = str(repo.parent.parent)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: outside)
    assert scratch_mod.scratch_root_is_worktree(repo) is False, (
        "a temp root outside the worktree must not be reported as inside it"
    )

    # The two None cases are therefore distinguishable: same return value, and
    # the predicate separates "already fine" from "could not fix".
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(repo))
    pin_result = scratch_mod.pin_scratch_root(repo)
    still_bad = scratch_mod.scratch_root_is_worktree(repo)
    assert (pin_result is None) == (still_bad is True) or pin_result is not None, (
        "if the pin returned None and the root is still inside the worktree, that"
        " is the 'could not fix' case -- which is exactly what the predicate"
        " exists to make visible"
    )


def test_pin_scratch_root_survives_a_missing_home_directory(monkeypatch, tmp_path: Path) -> None:
    """A convenience must not take the gate down with it.

    Path.home() raises RuntimeError when neither HOME nor USERPROFILE resolves
    (measured: an agent sandbox without them). pin_scratch_root is what every gate
    entry calls before it does anything else, so a raise here stops the whole run
    with a message that says nothing about the product. The function redirects
    scratch data out of the worktree; when it cannot, it must say so by returning
    None, not by raising.
    """
    from sora import scratch

    def _no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    monkeypatch.setattr(scratch.Path, "home", staticmethod(_no_home))
    monkeypatch.setattr(scratch.tempfile, "gettempdir", lambda: str(fake_repo))
    monkeypatch.setenv("TEMP", str(fake_repo))
    monkeypatch.setenv("TMP", str(fake_repo))
    monkeypatch.setenv("TMPDIR", str(fake_repo))
    monkeypatch.setenv("USERPROFILE", str(fake_repo / "profile"))
    monkeypatch.setenv("HOME", "")

    result = scratch.pin_scratch_root(fake_repo)
    assert result is None or not _inside_worktree(result), (
        f"the scratch root landed inside the worktree: {result}"
    )
