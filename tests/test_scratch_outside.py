"""外部临时根不许落在仓库里（P-201）。

`pin_scratch_root` 在**shell 拉起的子进程**里可能每个候选都 PermissionError
（`sora/scratch.py` 的文档记着这个案例）：它返回 None，`scratch_root_is_worktree` 仍为 True，
于是脚本打印一句 WARNING 就继续往仓库里写临时数据。

WARNING 走 stderr，而 PowerShell 把子进程的 stderr 当成失败的原生命令——于是
**两个自身检查都通过的脚本以 exit 1 结束**（`acceptance_smoke.py`、`e2e_ui_packaged.py`）。
这一片加 `force_scratch_outside()`：
**不探测**，直接在用户目录下建一个仓库外的目录并装进 TMP/TEMP/TMPDIR + `tempfile.tempdir`。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

import sora.scratch as scratch_mod
from sora.scratch import force_scratch_outside

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _restore_scratch_env():
    """P-231: `force_scratch_outside` installs TMP/TEMP/TMPDIR for real.

    It is meant for scripts, where the process ends right after. In a TEST process the
    side effect outlives the test: `test_temp_root` then runs with TMPDIR pointing at the
    profile scratch root, its child pytest picks that up (CPython checks TMPDIR before
    TEMP on Windows), and the fence test goes red -- in full-suite order only.
    """
    saved_env = {name: os.environ.get(name) for name in ("TMP", "TEMP", "TMPDIR")}
    saved_tempdir = tempfile.tempdir
    try:
        yield
    finally:
        for name, value in saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        tempfile.tempdir = saved_tempdir





def test_it_never_returns_a_path_inside_the_repository() -> None:
    result = force_scratch_outside(ROOT)
    if result is None:
        # This machine shell child cannot create anything outside the worktree
        # (measured: WinError 5 for LOCALAPPDATA and %TEMP%). None is the honest
        # answer; the caller keeps the old warning path.
        return
    repo = ROOT.resolve()
    inside = result == repo or repo in result.parents
    assert not inside, "a scratch root inside the worktree is the leak this helper stops"


def test_when_it_succeeds_the_environment_follows_it() -> None:
    result = force_scratch_outside(ROOT)
    if result is None:
        return
    for name in ("TMP", "TEMP", "TMPDIR"):
        assert os.environ.get(name) == str(result), name
    assert Path(tempfile.gettempdir()).resolve() == result


def test_both_entries_call_it_before_warning() -> None:
    for name in ("acceptance_smoke.py", "e2e_ui_packaged.py"):
        source = (ROOT / "core" / "scripts" / name).read_text(encoding="utf-8")
        assert "force_scratch_outside(" in source, name
        call = source.index("force_scratch_outside(ROOT)")
        warn = source.find("scratch_root_is_worktree(ROOT)")
        if warn != -1:
            assert call < warn, f"{name} warns before trying the redirect"

def _stub_routes(monkeypatch, *, pin_works: bool, force_works: bool):
    """Drive the composed pin without touching this machine's real temp root."""

    calls: list[str] = []
    state = {"in_worktree": True}

    def fake_pin(repo_root=None):
        calls.append("pin")
        state["in_worktree"] = not pin_works
        return Path("pinned")

    def fake_force(repo_root=None):
        calls.append("force")
        state["in_worktree"] = not force_works
        return Path("forced")

    monkeypatch.setattr(scratch_mod, "pin_scratch_root", fake_pin)
    monkeypatch.setattr(scratch_mod, "force_scratch_outside", fake_force)
    monkeypatch.setattr(
        scratch_mod, "scratch_root_is_worktree", lambda repo_root=None: state["in_worktree"]
    )
    return calls


def test_a_pin_that_worked_is_not_moved_again(monkeypatch, capsys) -> None:
    """P-379: the composed route stops at the first success, and says nothing."""

    calls = _stub_routes(monkeypatch, pin_works=True, force_works=True)
    assert scratch_mod.pin_scratch_root_or_force(ROOT) == Path("pinned")
    assert calls == ["pin"], "a healthy pin must not be redirected a second time"
    assert capsys.readouterr().err == ""


def test_when_the_probing_pin_gives_up_the_forced_root_is_used(monkeypatch, capsys) -> None:
    """P-379: `pin_scratch_root` returns None when every candidate refuses the probe.

    Its docstring records that case, and None used to be the end of the story: the entry
    proceeded and its children inherited a temp root inside the worktree.
    """

    calls = _stub_routes(monkeypatch, pin_works=False, force_works=True)
    assert scratch_mod.pin_scratch_root_or_force(ROOT) == Path("forced")
    assert calls == ["pin", "force"]
    assert capsys.readouterr().err == "", "a successful fallback is not a warning"


def test_only_a_total_failure_speaks(monkeypatch, capsys) -> None:
    """P-379: one line, once, and only when both routes failed.

    P-201 is why it is one line and not a warning on every run: stderr from a native
    command is a failure to PowerShell, and that turned two passing scripts into exit 1.
    """

    calls = _stub_routes(monkeypatch, pin_works=False, force_works=False)
    assert scratch_mod.pin_scratch_root_or_force(ROOT) is None
    assert calls == ["pin", "force"]
    err = capsys.readouterr().err
    assert err.count("SCRATCH_ROOT_IN_WORKTREE") == 1, err


def test_the_spawner_fence_accepts_the_composed_route() -> None:
    """The two fences must agree about what "pinned" means (P-379).

    The spawner fence in tests/test_temp_root.py accepts a source that pins. The composed
    call is written pin_scratch_root_or_force(, which does NOT contain the substring
    pin_scratch_root( -- so introducing it without teaching the fence read thirteen
    entries as unpinned, which is what happened when this slice first ran.
    """

    source = (ROOT / "tests" / "test_temp_root.py").read_text(encoding="utf-8")
    assert "pin_scratch_root_or_force(" in source, (
        "the spawner fence does not accept the composed pin route"
    )

def test_force_gives_up_when_the_profile_directory_cannot_be_used(monkeypatch, tmp_path) -> None:
    """P-382: the None branch of `force_scratch_outside` had only ever run in a stub.

    Its docstring says None means "the profile directory is unusable -- the caller may
    report that, never ignore it". No test drove that path: the two tests above return
    early when it happens, and the composed route's own tests stub the function out.

    Two ways of being unusable are exercised, because they are different code paths --
    a base that already sits inside the repository (`continue` on the inside-check) and
    a base that cannot hold a directory at all (`continue` on OSError).
    """

    import shutil

    # (a) the base is inside the worktree: the candidate is built, then refused.
    # `core/dist` is inside the repository and ignored by git, so a failed cleanup here
    # cannot leave a tracked artefact behind.
    inside = ROOT / "core" / "dist"
    inside.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LOCALAPPDATA", str(inside))
    monkeypatch.setenv("USERPROFILE", str(inside))
    monkeypatch.setenv("HOME", str(inside))
    try:
        assert force_scratch_outside(ROOT) is None, (
            "a base inside the worktree must never be used as the redirect"
        )
        assert (inside / "Sora" / "scratch").is_dir(), (
            "the candidate was never built, so this is not measuring the refusal"
        )
    finally:
        shutil.rmtree(inside / "Sora", ignore_errors=True)

    # (b) the base cannot hold a directory: mkdir raises OSError and the candidate is
    # skipped. A file standing in for the directory is deterministic, where "the
    # profile is not writable" depends on the machine.
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(blocker))
    monkeypatch.setenv("USERPROFILE", str(blocker))
    monkeypatch.setenv("HOME", str(blocker))
    assert force_scratch_outside(ROOT) is None
    assert not (tmp_path / "Sora").exists(), (
        "a candidate was created next to a base that cannot hold one"
    )


def test_the_composed_route_speaks_when_force_really_fails(monkeypatch, capsys, tmp_path) -> None:
    """P-382: the one line, driven against a force that really failed.

    P-379 asserts the same line with all three functions stubbed, so the branch that
    decides to speak had never run next to a failure it did not choose. Only the pin is
    stubbed away here (that half is P-379's subject); `force_scratch_outside` fails for
    real and the message is the last thing between a broken machine and a silent leak,
    so it is asserted word for word.
    """

    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(blocker))
    monkeypatch.setenv("USERPROFILE", str(blocker))
    monkeypatch.setenv("HOME", str(blocker))
    monkeypatch.setattr(scratch_mod, "pin_scratch_root", lambda *_a, **_k: None)
    monkeypatch.setattr(scratch_mod, "scratch_root_is_worktree", lambda *_a, **_k: True)

    assert scratch_mod.pin_scratch_root_or_force(ROOT) is None
    err = capsys.readouterr().err
    assert err.count("SCRATCH_ROOT_IN_WORKTREE") == 1, err
    assert "no temp base outside the repository accepts writes" in err, err