"""打包产物上的旅程是常规门里的一员，而不是「记得就跑」（P-167）。

P-166 给了每个旅程一个开关（`SORA_E2E_CORE_EXE`），但**常规门里没人去设它**：产物只在有人记得时
被跑过一次。这一片把它变成成员 `shell-packaged-journey`，并且**两个方向都诚实**：

- **没有产物** → 打印 `PERF_MEMBER_SKIPPED: …` 并退出 0；`perf_all.py` 把它记成 **SKIP**
  （不是 PASS），选中的步骤全被跳过时整轮报 `PERF_ALL_NOTHING_RAN` 并**失败**；
- **产物比源码旧** → 警告 + `PACKAGED_JOURNEY_STALE`，照样跑（陈旧产物也证明真事，但报告必须说
  「量的不是当前源码」，与 `frozen_staleness` 同一规则）。

本文件钉住：

- 成员在目录里、在 shell 组件里、`gates=True`、有硬期限；
- 脚本本身产出两个标记，并且**没有产物时不假装通过**；
- `perf_all.py` 认得这个标记（否则「跳过」会被读成「通过」）；
- 跳过摘要写**原因**，不再把「没有产物」说成「被 --quick 跳过」。
"""

from __future__ import annotations

from pathlib import Path

from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "e2e_ui_packaged.py"
RUNNER = ROOT / "core" / "scripts" / "perf_all.py"


def test_the_packaged_journey_is_a_gating_member() -> None:
    spec = next(
        s for s in DEFAULT_PERFORMANCE_REGISTRY.specs if s.id == "shell-packaged-journey"
    )
    assert spec.script == "e2e_ui_packaged.py"
    assert spec.component == "shell"
    assert spec.gates is True, "a journey that cannot fail is decoration"
    assert spec.timeout_s > 0, "every member carries a hard deadline"


def test_the_member_is_honest_when_there_is_no_artifact() -> None:
    src = SCRIPT.read_text(encoding="utf-8")
    assert "PERF_MEMBER_SKIPPED" in src
    assert "PACKAGED_JOURNEY_STALE" in src
    assert "PACKAGED_JOURNEY_OK" in src
    assert "build_core_exe.ps1" in src, (
        "a skip must say how to produce the artifact it wanted"
    )


def test_the_runner_treats_the_marker_as_a_skip() -> None:
    src = RUNNER.read_text(encoding="utf-8")
    assert "PERF_MEMBER_SKIPPED" in src
    assert "PACKAGED_JOURNEY_STALE" in src
    assert 'skip_reasons[spec.id] = skip_line' in src, (
        "the summary must quote WHY it skipped"
    )
    assert "skipped by --quick: " not in src, (
        "a member skip is not a --quick skip"
    )

#: Journeys that never start Core (they stub the bridge), so "run it against the
#: packaged Core" is not a meaningful sentence for them. Stated here so adding one to
#: JOURNEYS fails instead of quietly producing an -OK that proves nothing.
FRONT_END_ONLY: dict[str, str] = {
    "_skills-panel.e2e.mjs": (
        "vite + a stubbed bridge (ready.port = 1, unsupported calls throw); it never"
        " launches Core, and measured 2026-10-29 it still printed SKILLS_PANEL_E2E_OK"
        " with SORA_E2E_CORE_EXE pointing at a path that does not exist"
    ),
}


#: Core 由外驱提供的旅程：打包成员的开关够不到它们，它们要的是一个开关不会创建的
#: 窗口或监督进程。写在这里，新的旅程就无法靠「不 import coreTarget.mjs」躲开那条
#: 打包规矩——admin.e2e.mjs 与 desktopWindows.e2e.mjs 此前都在这个洞里。
EXTERNALLY_DRIVEN: dict[str, str] = {
    "admin.e2e.mjs": (
        "connects to an already-running Core (ADMIN_URL); core/scripts/e2e_admin.py"
        " starts a supervised Core and serves the built admin page, so"
        " SORA_E2E_CORE_EXE has nothing to point at"
    ),
    "desktopWindows.e2e.mjs": (
        "needs a real WebView2 window; core/scripts/e2e_desktop_windows.py launches"
        " the packaged app and drives it over CDP"
    ),
    "settings-form.e2e.mjs": (
        "connects to an already-running Core (ADMIN_URL) and reads its config file"
        " (ADMIN_DATA_ROOT); core/scripts/e2e_settings_form.py starts a supervised Core"
        " because saving a config restarts it; the supervisor honours"
        " SORA_E2E_CORE_EXE (core_exe_from_env), so the packaged member runs it"
        " against the artifact"
    ),
    "qq-pairing.e2e.mjs": (
        "connects to an already-running Core (ADMIN_URL); core/scripts/e2e_qq_pairing.py"
        " starts a supervised Core because adopting a QQ identity restarts it; the"
        " supervisor honours SORA_E2E_CORE_EXE (core_exe_from_env), so the packaged"
        " member runs it against the artifact"
    ),
}


#: 外驱但开关够得到的旅程：启动器经 core_supervisor 起 Core，监督器认
#: SORA_E2E_CORE_EXE。这张表让「受监督」也成为打包规矩的一条机械入口：
#: 列在这里的旅程必须出现在 JOURNEYS 里，且启动器源码必须真的读那个开关。
SUPERVISED_PACKAGABLE: dict[str, str] = {
    "settings-form.e2e.mjs": "e2e_settings_form.py",
    "qq-pairing.e2e.mjs": "e2e_qq_pairing.py",
}


#: 起 Core 但今天验不了的旅程。它们不是因为打包成员够不到，而是验证机制已经不成立。
#: 目前是空的：settings-form.e2e.mjs 曾在这里（断言挂壳的记录桥，而表单住在管理端
#: 那一页），改写后它读回 Core 自己写下的配置文件，并且由受监督的启动器提供 Core。
#: 保留这张表，是为了让「验不了」仍然有一个必须写理由的位置。
CANNOT_RUN_TODAY: dict[str, str] = {}


def _key(name: str) -> str:
    """Compare a wrapper (e2e_inner_space.py) with its journey (inner-space.e2e.mjs).

    Strip the prefixes, then treat - and _ as the same: the two sides name the same
    thing in two conventions (P-351).
    """

    stem = name.removeprefix("e2e_").removesuffix(".py")
    stem = stem.removesuffix(".e2e.mjs")
    return stem.replace("-", "_").lower()


def _packaged_journeys() -> dict[str, str]:
    """journey name -> script name, read from the member itself."""

    import importlib.util
    import sys

    path = ROOT / "core" / "scripts" / "e2e_ui_packaged.py"
    name = "_sora_e2e_ui_packaged_test"
    spec_def = importlib.util.spec_from_file_location(name, path)
    assert spec_def is not None and spec_def.loader is not None
    module = importlib.util.module_from_spec(spec_def)
    sys.modules[name] = module
    spec_def.loader.exec_module(module)
    return {journey: script.name for journey, script in module.JOURNEYS}


def test_every_journey_that_launches_core_is_run_against_the_artifact() -> None:
    """P-351: the packaged member coverage is a rule now, not a hand-written list.

    Twice in a row the answer to "which journeys are missing?" was produced by hand and
    was wrong: P-346 said three when it was five, and its replacement said "every" when
    four were absent. The mechanical rule has two entries: a journey is packagable if it
    imports coreTarget.mjs (the helper reads SORA_E2E_CORE_EXE), OR if its supervised
    launcher reads the same switch through core_exe_from_env (SUPERVISED_PACKAGABLE).
    A journey with neither would run against the source tree while the member said
    otherwise. Measured by pointing the switch at a nonexistent path: every such journey
    fails except _skills-panel, which never starts Core at all.
    """

    packaged = _packaged_journeys()
    packaged_scripts = set(packaged.values())
    packaged_keys = {_key(name) for name in packaged_scripts}

    launched: dict[str, str] = {}
    for e2e in sorted((ROOT / "shell" / "e2e").glob("*.e2e.mjs")):
        text = e2e.read_text(encoding="utf-8")
        if "coreTarget.mjs" in text:
            launched[e2e.name] = e2e.name
        elif e2e.name in FRONT_END_ONLY:
            assert e2e.name not in packaged_scripts, (
                f"{e2e.name} does not launch Core, so running it against the artifact"
                " would prove nothing -- it must not be in JOURNEYS"
            )

    # 受监督的入口：启动器必须真的读开关，旅程必须真的在 JOURNEYS 里。
    for name, launcher in SUPERVISED_PACKAGABLE.items():
        source = (ROOT / "core" / "scripts" / launcher).read_text(encoding="utf-8")
        assert "core_exe_from_env()" in source, (
            f"{launcher} must read SORA_E2E_CORE_EXE through core_exe_from_env;"
            " a supervised journey that ignores the switch would measure the source"
            " tree while the member said otherwise"
        )
        assert (ROOT / "shell" / "e2e" / name).is_file(), f"{name} 已经不存在了"
        launched[name] = name


    missing = sorted(
        name
        for name in launched
        if _key(name) not in packaged_keys and name not in CANNOT_RUN_TODAY
    )
    assert not missing, (
        "these journeys launch Core but are NOT run against the packaged artifact:"
        f" {missing}. Add them to JOURNEYS in core/scripts/e2e_ui_packaged.py, or"
        " record why they are excluded."
    )

    launched_keys = {_key(name) for name in launched}
    unknown = sorted(
        name
        for name in packaged_scripts
        if _key(name) not in launched_keys and name not in FRONT_END_ONLY
    )
    assert not unknown, f"JOURNEYS names scripts with no matching journey file: {unknown}"
    assert FRONT_END_ONLY, "the front-end-only list must stay non-empty or say why"

    stale = sorted(
        name
        for name in CANNOT_RUN_TODAY
        if (ROOT / "shell" / "e2e" / name).exists() is False
    )
    assert not stale, f"these journeys are gone, drop them from the list: {stale}"

def test_every_journey_file_has_a_disposition() -> None:
    """不 import coreTarget.mjs 的旅程，也要写明谁给它 Core。

    P-351 的机械规则只覆盖「用 coreTarget.mjs 起 Core」的旅程；不 import 的会静默
    豁免，admin.e2e.mjs 与 desktopWindows.e2e.mjs 此前正是如此。这一条把洞补上：
    每一份 *.e2e.mjs 要么走那条规则，要么在前端替身表里，要么在外驱表里。
    """

    unclassified = []
    for e2e in sorted((ROOT / "shell" / "e2e").glob("*.e2e.mjs")):
        if "coreTarget.mjs" in e2e.read_text(encoding="utf-8"):
            continue
        if e2e.name in FRONT_END_ONLY or e2e.name in EXTERNALLY_DRIVEN:
            continue
        unclassified.append(e2e.name)
    assert not unclassified, (
        "these journeys are in no category: they do not launch Core through"
        f" coreTarget.mjs and nobody wrote down who provides it: {unclassified}"
    )
    for name, reason in EXTERNALLY_DRIVEN.items():
        assert (ROOT / "shell" / "e2e" / name).is_file(), f"{name} 已经不存在了"
        assert reason.strip(), f"{name} 的排除要写明理由"


#: Every `shell`-component member that is NOT run against the artifact, with the reason.
#: P-352: the same trap as the journeys, one level up -- "should this member also run on
#: the artifact?" was answered by hand every time, and an unanswered member reads exactly
#: like an answered one. A reason here is a decision; a missing entry is now a red test.
SHELL_MEMBERS_NOT_ON_THE_ARTIFACT: dict[str, str] = {
    "shell-lint": "static ESLint over shell sources; nothing runs, so nothing to measure",
    "shell-build": (
        "builds the web bundle; it produces input for the app rather than talking to Core"
    ),
    "shell-cargo-test": (
        "the Rust whitelist/DPAPI gates; the packaged Core is not involved"
    ),
    "shell-face-shape": (
        "transpiles one TS function and asserts on it; no Core, no window"
    ),
    "shell-skills-e2e": (
        "front-end only: vite + a stubbed bridge, measured still OK with a bogus"
        " SORA_E2E_CORE_EXE, so pointing it at the artifact would prove nothing"
    ),
    "shell-admin-e2e": (
        "its launcher starts Core from the source tree (python -m sora) and hands the"
        " journey ADMIN_URL; SORA_E2E_CORE_EXE only reaches journeys that launch Core"
        " themselves through coreTarget.mjs, so pointing it at the artifact is not wired"
    ),

    "shell-visibility": (
        "measures the native float window, and pins the SOURCE Core on purpose"
        " (verify_shell_visibility.py sets SORA_CORE_CMD); the Core is not its subject"
    ),
}


def test_every_shell_member_is_classified_for_the_artifact() -> None:
    """P-352: a new shell member must decide whether the artifact is its subject.

    The packaged member answers "does the artifact serve the shell?" for every journey
    that launches Core. The rest are lint/build/cargo/one-function checks or the native
    window, and none of them say whether they belong on the artifact -- so the answer
    lives in the dict above, and a member missing from it fails here.
    """

    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    specs = {
        spec.id: spec.script
        for spec in DEFAULT_PERFORMANCE_REGISTRY.specs
        if spec.component == "shell"
    }
    # A member is classified if its journey script is one the packaged member runs, or
    # if that journey is listed in CANNOT_RUN_TODAY. That list is keyed by file name and
    # this one by member id; both point at the same fact, and the reason has one home.
    cannot_run_keys = {_key(name) for name in CANNOT_RUN_TODAY}
    on_the_artifact = set(_packaged_journeys().values()) | {"e2e_ui_packaged.py"}
    classified = {
        member
        for member, script in specs.items()
        if script in on_the_artifact
        or member in SHELL_MEMBERS_NOT_ON_THE_ARTIFACT
        or _key(script) in cannot_run_keys
    }

    unclassified = sorted(set(specs) - classified)
    assert not unclassified, (
        f"these shell members are not classified for the artifact: {unclassified}."
        " Either run them against it, or add them to"
        " SHELL_MEMBERS_NOT_ON_THE_ARTIFACT with the reason they cannot be."
    )

    gone = sorted(set(SHELL_MEMBERS_NOT_ON_THE_ARTIFACT) - set(specs))
    assert not gone, f"these members no longer exist, drop them: {gone}"

    empty = sorted(
        name for name, reason in SHELL_MEMBERS_NOT_ON_THE_ARTIFACT.items() if not reason.strip()
    )
    assert not empty, f"an exclusion needs a stated reason: {empty}"
