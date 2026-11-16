"""The one-command gate must not lie about what it just checked (P-286).

`scripts/verify_tree.py` is the answer to "is the whole tree still green?" -- which
means it is the one script whose own mistakes are unobserved: when it is wrong, everything
below it looks fine. Two of those mistakes were found by reading it, not by running it:

1. **A failing gate that ran against a stale artifact lost the word "stale".** The
   staleness rung sat after `if result.returncode != 0: failed.append(name); continue` in a
   `continue` chain, so `STALE ARTIFACTS` was only consulted when the member had
   already exited zero. The reader then saw a plain failure and could not tell "the check
   found a defect" from "the check checked bytes that are not the source".
2. **Green overstated the tree.** A measured `--perf` run printed
   `VERIFY_TREE_OK 11 gate(s)` while 26 of the perf group's 39 selected steps were
   skipped; 21 of those 26 are catalog members with `gates=True`. "31 gate(s) green"
   was true about the commands and false about the tree, and nothing said so.

The verdict is now a pure function of (return code, stdout) precisely so the first bug can
be driven here with real captured output instead of a hand-written expectation.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "verify_tree.py"


def _module():
    spec = importlib.util.spec_from_file_location("_verify_tree_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_stale_artifact_is_named_even_when_the_gate_also_failed() -> None:
    """The measured hole: both rungs fire, and the artifact fact must survive.

    Negative control: with the pre-P-286 ordering this input returns ("fail",
    "perf_all_quick") -- the artifact is silently dropped.
    """

    module = _module()
    stdout = "\n".join(
        [
            "[  ok  ] frozen_staleness.py ...",
            "WARNING frozen exe is older than core/src/sora by 3h",
            "STALE ARTIFACTS: frozen-staleness -- a member passed against an"
            " artifact older than the source it packages",
            "PERF_ALL_OK",
        ]
    )
    assert module.classify("perf_all_quick", 1, stdout) == (
        "fail",
        "perf_all_quick:stale-artifact",
    )


def test_a_stale_artifact_fails_a_member_that_exited_zero() -> None:
    """P-285's rule, kept: the member says OK and the run is still red."""

    module = _module()
    stdout = "STALE ARTIFACTS: frozen-staleness\nPERF_ALL_OK\n"
    assert module.classify("perf_all_quick", 0, stdout) == (
        "fail",
        "perf_all_quick:stale-artifact",
    )


def test_quick_profile_skips_are_not_partial_work() -> None:
    """P-285's other half: by-design skips must not be called unfinished work.

    The input is the real tail of a measured run, copied verbatim -- including the
    "(quick profile)" suffix that perf_all now puts on its last line (P-286).
    """

    module = _module()
    stdout = (
        "ran 13 step(s) in 74.9s\n"
        "skipped: shell-lint (quick profile), shell-build (quick profile)\n"
        "PERF_ALL_OK\n"
        "(partial: 2 step(s) skipped)(quick profile)\n"
    )
    assert module.classify("perf_all_quick", 0, stdout) == ("pass", "perf_all_quick")


def test_a_skip_for_another_reason_is_still_partial() -> None:
    """The suffix is a decision, not decoration: without it the gate must go red.

    This is the pair that makes the previous test mean something. Same shape, same
    last line, one difference: the reasons are not the profile's.
    """

    module = _module()
    stdout = (
        "ran 13 step(s) in 74.9s\n"
        "PERF_ALL_OK\n"
        "(partial: 2 step(s) skipped)\n"
        "         skipped for a reason that is not the profile: shell-lint (no node)\n"
    )
    assert module.classify("perf_all_quick", 0, stdout) == ("partial", "perf_all_quick")


def test_any_other_skip_is_partial() -> None:
    """The P-284 rule: skipped work that is not the quick profile is not a pass."""

    module = _module()
    stdout = "ran 4 step(s)\nSOMETHING_OK\n(partial: 2 step(s) skipped)\n"
    assert module.classify("e2e_ui", 0, stdout) == ("partial", "e2e_ui")


def test_a_plain_failure_is_not_dressed_up() -> None:
    module = _module()
    assert module.classify("pytest", 1, "1 failed, 3951 passed\n") == ("fail", "pytest")


def test_a_green_gate_is_green() -> None:
    module = _module()
    assert module.classify("ruff", 0, "All checks passed!\n") == ("pass", "ruff")


def test_the_unverified_count_reads_the_catalog_flags(tmp_path: Path) -> None:
    """21 of 26 skipped steps gate -- that number is the point of the line."""

    module = _module()
    report = tmp_path / "perf.json"
    report.write_text(
        json.dumps(
            {
                "results": [
                    {"id": "ruff", "status": "PASS", "gates": True},
                    {"id": "shell-lint", "status": "SKIP", "gates": True},
                    {"id": "shell-build", "status": "SKIP", "gates": True},
                    {"id": "first-token", "status": "SKIP", "gates": False},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert module.count_unverified(report, started_at=0.0) == (3, 2)


def test_a_report_from_a_previous_run_is_not_evidence(tmp_path: Path) -> None:
    """A stale file would print a number that was true once, next to a fresh run.

    P-376: "not evidence" is `None`, not `(0, 0)`. This assertion used to demand
    `(0, 0)` -- i.e. the test pinned the very conflation it is named after.
    """

    module = _module()
    report = tmp_path / "perf.json"
    report.write_text(
        json.dumps({"results": [{"id": "x", "status": "SKIP", "gates": True}]}),
        encoding="utf-8",
    )
    assert module.count_unverified(report, started_at=time.time() + 60) is None


def test_a_missing_report_is_unknown_rather_than_zero_skipped(tmp_path: Path) -> None:
    """P-376: the name said this all along; the body asserted `(0, 0)`.

    A test whose name and whose assertion disagree is worse than either alone: the name
    is what a reader trusts, and the assertion is what the code obeys. The body was the
    one that decided -- `count_unverified` returned the same value for "no report" and
    for "a report with no skips", so main() could not tell a reader which had happened.
    """

    module = _module()
    assert module.count_unverified(tmp_path / "nope.json", started_at=0.0) is None


def test_a_fresh_report_with_no_skips_is_a_zero_and_not_an_unknown(tmp_path: Path) -> None:
    """P-376, the other half: the two cases must stay distinguishable.

    Making the unknown `None` is only worth anything if the known zero is still a zero --
    otherwise every clean `--perf` run would print "unknown" as well.
    """

    module = _module()
    report = tmp_path / "perf.json"
    report.write_text(
        json.dumps({"results": [{"id": "x", "status": "PASS", "gates": True}]}),
        encoding="utf-8",
    )
    assert module.count_unverified(report, started_at=0.0) == (0, 0)


def test_the_perf_group_writes_the_report_it_reads() -> None:
    """The counting line is worthless if the command does not produce the file."""

    src = SCRIPT.read_text(encoding="utf-8")
    assert "--json-out" in src, "the perf group no longer writes a machine-readable report"
    assert '"dist/perf-suite-quick.json"' in src
    assert "count_unverified(REPORT" in src, "nothing reads the report"


def test_the_negative_control_would_have_caught_the_old_order() -> None:
    """Guard the guard: the old ordering must fail one of the tests above.

    Written against the module's own source so it cannot drift: if the staleness rung
    ever moves back below the return-code rung, the first test in this file cannot
    distinguish "both reasons" from "only the exit code".
    """

    src = SCRIPT.read_text(encoding="utf-8")
    body = src.split("def classify(")[1].split("\ndef ")[0]
    stale_at = body.index('stale = "STALE ARTIFACTS" in stdout')
    returncode_at = body.index("if returncode != 0:")
    assert stale_at < returncode_at, (
        "the staleness check moved back below the return-code check: a failing run"
        " against a stale artifact would again be reported as a plain failure"
    )

def test_a_failing_gate_prints_the_line_that_names_the_failure() -> None:
    """P-286 measured this on itself: "1 failed, 3963 passed" names nothing.

    The whole run had to be reproduced to learn which test it was (a timing ratio that
    passes 5/5 when run alone). A red gate that makes the reader pay 16 minutes to find
    out what is red is a gate people learn to stop reading.
    """

    module = _module()
    stdout = (
        "=========================== short test summary info ===========================\n"
        "FAILED ../tests/test_retrieval_scale.py::test_entity_exact_route_is_fast_on_"
        "a_large_table - AssertionError: 300 facts=0.31 ms\n"
        "1 failed, 3963 passed, 9 skipped, 2 warnings in 950.43s (0:15:50)\n"
    )
    picked = module.failure_detail(stdout)
    assert any(line.startswith("FAILED ../tests/test_retrieval_scale.py") for line in picked)
    assert picked[0].startswith("FAILED"), picked


def test_a_green_gate_has_no_detail_to_print() -> None:
    module = _module()
    assert module.failure_detail("All checks passed!\n") == []


def test_the_detail_does_not_flood_the_output() -> None:
    module = _module()
    stdout = "\n".join(f"FAILED tests/test_{i}.py::test_x" for i in range(40))
    assert len(module.failure_detail(stdout)) == 6

def test_a_mixed_skip_is_not_by_design() -> None:
    """Only perf_all's own verdict line may claim "all of these were the profile".

    Written because the obvious implementation (`"(quick profile)" in stdout`) passes
    every other test in this file and would still be wrong: a run that skipped three
    steps by profile and one because node was missing mentions the profile on its
    summary line AND says "(partial: 4 step(s) skipped)" on its last line -- so the
    phrase "quick profile" would be found somewhere and the missing-node step would be
    forgiven by association.
    """

    module = _module()
    stdout = (
        "ran 13 step(s) in 74.9s\n"
        "skipped: shell-lint (quick profile), shell-build (quick profile)\n"
        "PERF_ALL_OK\n"
        "(partial: 2 step(s) skipped)\n"
        "         skipped for a reason that is not the profile: e2e_ui (no node)\n"
    )
    assert module.quick_skips(stdout) is False
    assert module.classify("perf_all_quick", 0, stdout) == ("partial", "perf_all_quick")

def test_a_gate_that_printed_its_own_skip_marker_is_not_green() -> None:
    """P-321: 22 gate scripts print their own skip marker; only one was understood.

    Measured 2026-10-28: with pnpm off PATH, `shell_build.py` printed
    ``SHELL_BUILD_SKIPPED`` and exited 0, and `classify` answered "pass". The gate
    whose whole job is "the shell still compiles" passed having compiled nothing --
    and the docstring of this module already promised the opposite ("A gate that
    SKIPPED work did not pass"). Only perf_all's own summary line was ever consulted,
    so a gate that skipped without going through perf_all skipped into a green.
    """

    module = _module()

    for stdout in (
        "building...\nSHELL_BUILD_SKIPPED",
        "prep\nINNER_SPACE_E2E_SKIPPED",
        "SEALED_BOOT_VERIFY_SKIPPED: sqlcipher3 is not installed",
        "PERF_MEMBER_SKIPPED: no packaged Core at dist/sora-core.exe",
    ):
        verdict, detail = module.classify("g", 0, stdout)
        assert verdict == "partial", f"exit 0 + {stdout!r} was read as {verdict}"
        assert detail == "g"


def test_a_skip_marker_does_not_swallow_a_real_failure() -> None:
    """A non-zero exit stays a failure even when the gate also said it skipped."""

    module = _module()

    verdict, _ = module.classify("g", 3, "SHELL_BUILD_SKIPPED")

    assert verdict == "fail"


def test_a_green_marker_is_still_green() -> None:
    """The negative control for the test above: an OK line must not look like a skip.

    Without this, the regex in `SKIP_MARKER` could be wrong in the permissive
    direction and every gate would go partial -- which would be a different lie.
    """

    module = _module()

    for stdout in ("SHELL_BUILD_OK", "SHELL_LINT_OK", "INNER_SPACE_E2E_OK", "3 skipped"):
        verdict, _ = module.classify("g", 0, stdout)
        assert verdict == "pass", f"{stdout!r} was read as {verdict}"

def test_the_structure_tier_can_never_claim_a_full_green() -> None:
    """P-330: `--structure` skips pytest and the journeys, so its marker must differ.

    A marker that says `VERIFY_TREE_OK` after skipping 95% of the wall clock (measured
    2026-10-28: a full run is 1374-1791 s and pytest alone is nearly all of it) is the
    same fake-green shape this whole file exists to prevent. The verdict is a pure
    function so the guarantee lives in a test instead of in a branch somebody has to
    remember.
    """

    module = _module()

    full = module.verdict_marker(count=8, tier="full")
    partial_tier = module.verdict_marker(count=8, tier="structure")

    assert full == "VERIFY_TREE_OK 8 gate(s)"
    assert partial_tier == "VERIFY_TREE_STRUCTURE_OK 8 gate(s)"
    assert "VERIFY_TREE_OK" not in partial_tier, (
        "a tier that did not run pytest must not print the full-green marker"
    )

def test_the_quality_suite_is_a_gate_and_the_fast_tier_skips_it() -> None:
    """P-353: 835 quality cases had no gate at all until this one.

    Measured 2026-10-29: `eval_all.py` appeared in neither `verify_tree` nor `perf_all`,
    so the entire offline quality axis (C0 Chinese, C1 retrieval/memory quality, C2-C5
    contracts, M1 persona dialogue) ran only when somebody remembered. Running it takes
    152 s, which is why it is a full-tree gate and not part of the ~100 s tier -- but
    that exclusion has to be a named decision, not a side effect.
    """

    module = _module()

    names = [name for name, _argv in module.GATES]
    assert "eval_all" in names, "the quality suite must be a gate"
    assert "pytest" in names

    structure = [name for name, _argv in module.structure_gates()]
    assert "eval_all" not in structure, "the structural tier promises ~100 s"
    assert "pytest" not in structure
    assert len(structure) < len(module.GATES)
    # The exclusions are the ONLY difference: a gate added to GATES must arrive in the
    # cheap tier unless somebody says otherwise.
    assert set(names) - set(structure) == set(module.STRUCTURE_EXCLUDED)


def test_every_journey_is_either_in_the_tree_or_explained() -> None:
    """P-367: "five journeys" was an implicit choice, and one journey fell through it.

    `e2e_model_failure` sat outside `verify_tree` with no reason recorded anywhere. P-366
    added an assertion to it (the sentence a rate-limited user reads) and that assertion
    ran only under `perf_all` -- the opt-in group nobody runs on an ordinary round.

    So the set is enumerated now: every journey member of the perf catalogue is either in
    `JOURNEYS` (runs on every tree) or in `JOURNEYS_PERF_ONLY` with a reason. A new journey
    member cannot be outside both, and a reason cannot outlive its member.
    """

    module = _module()
    journey_scripts = {Path(argv[1]).name for _, argv in module.JOURNEYS}
    perf_only = set(module.JOURNEYS_PERF_ONLY)
    assert journey_scripts, "the tree must run at least one journey"

    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    journey_members = {
        spec.id: spec.script
        for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="shell")
        if spec.script.startswith("e2e_") and spec.script.endswith(".py")
    }
    assert journey_members, "the shell component must run some journeys"

    unexplained = [
        member
        for member, script in journey_members.items()
        if script not in journey_scripts and member not in perf_only
    ]
    assert not unexplained, (
        "these journey members are neither in verify_tree.JOURNEYS nor in"
        " JOURNEYS_PERF_ONLY with a reason: "
        f"{unexplained}. Pick one and say why -- that is how e2e_model_failure was graded"
        " only by the opt-in perf group for months."
    )

    double_booked = [
        member
        for member, script in journey_members.items()
        if script in journey_scripts and member in perf_only
    ]
    assert not double_booked, (
        f"these journeys run every round AND are explained away as perf-only: {double_booked}."
        " A member in both places means the reason is stale."
    )

    stale = [member for member in perf_only if member not in journey_members]
    assert not stale, (
        f"JOURNEYS_PERF_ONLY names members that are not journey members: {stale}."
        " A reason attached to nothing is worse than no reason."
    )
    thin = [
        member for member, reason in module.JOURNEYS_PERF_ONLY.items() if len(reason) < 40
    ]
    assert not thin, f"these perf-only journeys have no real reason: {thin}"

    in_tree_and_explained = journey_scripts & set()
    assert in_tree_and_explained == set(), "sanity"

def test_two_perf_only_reasons_are_checked_not_just_written() -> None:
    """P-368: the other reasons in JOURNEYS_PERF_ONLY are prose, and prose rots silently.

    Two of them name a fact that CAN be checked, so they are:

    1. `shell-packaged-journey` claims it "measures the packaged artifact, not the source
       tree" -- so its script must actually hand Core to the journey through
       SORA_E2E_CORE_EXE, the only channel that makes an artifact be measured.
    2. `shell-skills-e2e` claims it "stubs the Tauri bridge ... never the handlers" -- so
       its .mjs must NOT import coreTarget (the artifact/source switch) and must be listed
       by the packaging gate as front-end only. If it ever learns to launch a real Core,
       this reason is a lie and the journey belongs in the tree.

    The remaining five reasons stay prose, and that gap is written down rather than
    papered over: a reason that cannot be checked is a note, not a guard.
    """

    module = _module()
    perf_only = module.JOURNEYS_PERF_ONLY
    assert "shell-packaged-journey" in perf_only
    assert "shell-skills-e2e" not in perf_only, (
        "the panel journey is cheap (4.6 s) and grades a surface, so P-369 moved it INTO"
        " the tree; a cost reason for keeping it out would be a guess, not a measurement"
    )

    packaged = (ROOT / "core" / "scripts" / "e2e_ui_packaged.py").read_text(encoding="utf-8")
    assert "SORA_E2E_CORE_EXE" in packaged, (
        "the packaged member must pass the artifact to the journeys through"
        " SORA_E2E_CORE_EXE; without it it measures the source tree and the reason for"
        " keeping it out of the tree is false"
    )

    panel = ROOT / "shell" / "e2e" / "_skills-panel.e2e.mjs"
    assert panel.exists(), "the skills panel journey is the subject of the second reason"
    panel_src = panel.read_text(encoding="utf-8")
    assert "coreTarget.mjs" not in panel_src, (
        "the skills panel journey now launches a real Core, so \"it stubs the bridge\" is no"
        " longer true and it belongs in JOURNEYS"
    )

    packaging_gate = (ROOT / "tests" / "test_packaged_journey_member.py").read_text(
        encoding="utf-8"
    )
    assert "_skills-panel.e2e.mjs" in packaging_gate, (
        "the packaging gate must still classify the panel journey as front-end only;"
        " that classification is the other half of this reason"
    )

def test_the_tree_prices_itself() -> None:
    """P-370: every claim about the tree's cost used to be a memory.

    Measured 2026-10-29: the summary printed the verdict and nothing else, so "the full
    tree is ~25 min" and "this change adds ~29 s" were quotes from my own earlier notes --
    and the round that added six journeys ASSERTED "+29 s" by summing six numbers, not by
    timing the run. A gate that decides whether a change is affordable must say what it
    cost, or nobody can check the price.

    This pins the shape (a `tree time:` line above the verdict, with the slowest steps),
    not the numbers: seconds are machine-specific and must not be asserted.
    """

    module = _module()
    source = SCRIPT.read_text(encoding="utf-8")
    assert '"tree time: ' in source, "the tree must print how long it took"
    assert "gate_seconds.append" in source, (
        "per-gate seconds must be collected, or \"slowest\" is a guess"
    )
    assert "gate_seconds: {" in source, (
        "a failing gate's log should record its own duration; the log is"
        " evidence left when the run is red"
    )
    assert "tree_started = time.perf_counter()" in source
    # the verdict marker must NOT absorb the timing: scripts and tests match it exactly
    assert "VERIFY_TREE_OK {count} gate(s) in" not in source
    assert module.verdict_marker(count=3, tier="full") == "VERIFY_TREE_OK 3 gate(s)"


def test_the_light_tier_cannot_borrow_the_full_green_marker() -> None:
    """P-370: measured 2026-10-29 -- `--light` printed `VERIFY_TREE_OK 1 gate(s)`.

    One gate (ruff) had run, and the words were the words of a full green. The structure
    tier had already been given its own marker (P-330/P-353); the light tier had not, so
    `--light` was the last way to print a tree-is-green line without checking the tree.
    """

    module = _module()
    light = module.verdict_marker(count=1, tier="light")
    full = module.verdict_marker(count=1, tier="full")
    structure = module.verdict_marker(count=1, tier="structure")
    assert light != full, "a lint-only run must not print the full-green marker"
    assert structure != full
    assert "LINT" in light and "OK" in light
    # P-374: asserted on the RENDERED line, not on the source text. The old check was
    # `"NOT a green: this tier runs ruff ONLY" in source`, which is true of any sentence
    # that starts that way -- it could not see whether the sentence still counted
    # anything. Both numbers must be there, and both must come from the lists.
    notes = module.verdict_lines(tier="light", steps=1, perf_ran=0)
    assert notes[1].startswith("NOT a green: this tier runs ruff ONLY"), notes
    assert f"the other {len(module.GATES) - len(module.LIGHT)} gate(s)" in notes[1], notes[1]
    assert f"the {len(module.JOURNEYS)} journeys" in notes[1], notes[1]


def test_the_gates_tier_cannot_borrow_the_full_green_either() -> None:
    """P-371: `--fast` runs every GATE and no JOURNEY, and it printed the full-green mark.

    Measured 2026-10-29: after the light tier was fixed, `--fast` was the last tier that
    could say "the tree is green" without checking the tree -- it runs all 11 GATES and
    skips all 14 journeys, and it printed `VERIFY_TREE_OK 11 gate(s)`.

    (11, not 15: GATES holds eleven commands; the 15 of older runs was ten gates plus
    the five journeys the tree had then. Writing 15 here first was my own arithmetic
    slip, so the numbers are asserted below instead of remembered.)

    Four tiers now have four markers, and the two partial ones say in words what they did
    not run.
    """

    module = _module()
    markers = {
        tier: module.verdict_marker(count=11, tier=tier)
        for tier in ("light", "structure", "gates", "full")
    }
    assert len(set(markers.values())) == 4, f"each tier needs its own marker: {markers}"
    assert markers["full"] == "VERIFY_TREE_OK 11 gate(s)"
    assert "GATES_OK" in markers["gates"]
    assert "LINT_OK" in markers["light"]
    assert "STRUCTURE_OK" in markers["structure"]

    # P-374: rendered, not source text -- the sentence has to carry the number, and the
    # number has to be the one `JOURNEYS` has today.
    notes = module.verdict_lines(tier="gates", steps=len(module.GATES), perf_ran=0)
    assert any(f"the {len(module.JOURNEYS)} journeys were NOT run" in line for line in notes), (
        f"the gates tier must say how many journeys it skipped: {notes}"
    )
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'tier = "gates"' in source, "--fast must select the gates tier"
    assert len(module.GATES) == 11, (
        "the tier counts in this docstring must match the lists; a stale number here"
        " is how the 15/10 slip happened"
    )
    # 14 -> 15：+ e2e_admin.py，Core 托管在 /admin 的管理端那一页。它实测两次
    # 8.0 s 与 8.3 s，与 busy 同一量级，因此每一轮都跑。
    # 15 -> 14 -> 15：e2e_settings_form.py 曾因「表单住在那一页、记录桥对它无效」被
    # 移出树；断言改成读回 Core 真正写下的 config/provider-env.json 之后它重新进树，
    # 与 e2e_admin.py 同一档，同样由受监督的启动器提供 Core。
    assert len(module.JOURNEYS) == 15


def test_an_unknown_tier_cannot_fall_through_to_the_full_marker() -> None:
    """P-372: the if-chain is WHY four tiers borrowed the green, one after another.

    Each of `--light`, `--structure` and `--fast` was added as another `if` in front of a
    final `return f"VERIFY_TREE_OK …"`, so a new tier inherited the full-green words by
    defaulting rather than by deciding. The marker is a lookup table now: the third fix
    stops the third occurrence because a missing entry raises instead of defaulting.
    """

    module = _module()
    with pytest.raises(KeyError, match="unknown tier"):
        module.verdict_marker(count=3, tier="tier_nobody_declared")
    assert set(module.TIER_MARKERS) == {"light", "structure", "gates", "full"}, (
        f"every tier the script can select needs a marker: {sorted(module.TIER_MARKERS)}"
    )
    markers = {module.verdict_marker(count=1, tier=tier) for tier in module.TIER_MARKERS}
    assert len(markers) == len(module.TIER_MARKERS), "two tiers share a marker"
    # the tiers main() actually assigns must all be declared
    source = SCRIPT.read_text(encoding="utf-8")
    assigned = set(re.findall(r'tier = "([a-z]+)"', source))
    assert assigned, "main() must assign a tier explicitly"
    assert assigned <= set(module.TIER_MARKERS), (
        f"main() selects tiers with no marker: {sorted(assigned - set(module.TIER_MARKERS))}"
    )

def test_main_reports_the_perf_group_without_counting_it(monkeypatch, capsys) -> None:
    """The P-373 fix, driven through the REAL `main()` with both steps stubbed.

    The pure function is asserted above; this runs the actual wiring -- selection,
    `--perf` append, classification, the verdict lines -- because "main() calls the
    pure function" is not something a source-text assertion can prove. Both lists are
    replaced with a step that prints and exits 0, so this costs ~0.2 s and runs none of
    the tree's real gates.
    """

    module = _module()
    monkeypatch.setattr(
        module, "LIGHT", [("probe_gate", [sys.executable, "-c", "print('PROBE_GATE_OK')"])]
    )
    monkeypatch.setattr(
        module, "PERF", [("probe_perf", [sys.executable, "-c", "print('PROBE_PERF_OK')"])]
    )
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light", "--perf"])

    assert module.main() == 0
    out = capsys.readouterr().out
    assert "probe_perf" in out, "--perf must actually have been selected and run"
    assert "VERIFY_TREE_LINT_OK 1 gate(s)" in out, (
        "the marker counts the tier's own step, not the tier plus the perf group"
    )
    assert "VERIFY_TREE_LINT_OK 2 gate(s)" not in out, "the pre-P-373 lie"
    assert "plus the perf group: 1 step(s)" in out, (
        "the run must say that the perf group ran"
    )

def test_the_not_run_numbers_follow_the_lists(monkeypatch) -> None:
    """P-374: every partial tier's "what was NOT run" line must carry a derived number.

    The numbers used to be prose. `--light` named four things by hand and counted
    nothing, and `--structure` named only what it CHECKED -- so its marker plus that
    sentence was the last place "the structure half passed" could be read as "the tree is
    green". A hand-written number is a number that can go stale, so this test does not
    compare against a literal: it GROWS the lists and requires the rendered line to move.
    A hard-coded count cannot move.
    """

    module = _module()

    # --gates: the journey count follows JOURNEYS
    before = " ".join(module.verdict_lines(tier="gates", steps=1, perf_ran=0))
    monkeypatch.setattr(module, "JOURNEYS", [*module.JOURNEYS, ("probe_journey", ["x"])])
    after = " ".join(module.verdict_lines(tier="gates", steps=1, perf_ran=0))
    assert before != after, "a hard-coded journey count would not move when JOURNEYS grows"
    assert f"the {len(module.JOURNEYS)} journeys" in after

    # --light: the "other N gate(s)" count follows GATES
    monkeypatch.undo()
    before = " ".join(module.verdict_lines(tier="light", steps=1, perf_ran=0))
    monkeypatch.setattr(module, "GATES", [*module.GATES, ("probe_gate", ["x"])])
    after = " ".join(module.verdict_lines(tier="light", steps=1, perf_ran=0))
    assert before != after, "a hard-coded gate count would not move when GATES grows"
    assert f"the other {len(module.GATES) - len(module.LIGHT)} gate(s)" in after

    # --structure: names the excluded gates AND counts the journeys it did not run
    monkeypatch.undo()
    joined = " ".join(module.verdict_lines(tier="structure", steps=1, perf_ran=0))
    assert any(name in joined for name in module.STRUCTURE_EXCLUDED), joined
    assert f"the {len(module.JOURNEYS)} journeys were NOT run" in joined, joined
    assert "were checked" in joined, (
        "the structure note must say both what it ran and what it did not"
    )

def test_only_the_partial_tiers_print_a_disclaimer() -> None:
    """P-374, the other direction: a FULL green must not carry a "not a full green" line.

    Every existing assertion pushed toward "the partial tiers must say what they skipped".
    Nothing said the full tier is silent, so one generic note printed for every tier would
    have passed all of them.
    """

    module = _module()
    full = module.verdict_lines(
        tier="full", steps=len(module.GATES) + len(module.JOURNEYS), perf_ran=0
    )
    assert len(full) == 1, f"a full green says exactly one thing: {full}"
    for tier in ("light", "structure", "gates"):
        assert len(module.verdict_lines(tier=tier, steps=1, perf_ran=0)) > 1, (
            f"{tier} is partial and must say what it did not run"
        )

def test_allow_skips_says_what_it_accepted(monkeypatch, capsys) -> None:
    """P-375: `--allow-skips` dropped the partial verdict instead of recording it.

    `classify` already answers "partial" when a gate prints its own skip marker (P-321).
    main() then read `verdict == "partial" and "--allow-skips" not in sys.argv`, so with
    the flag the verdict went nowhere: no name, no count, no line. The run ended on
    `VERIFY_TREE_LINT_OK` and the skipped work was recorded only in the operator's
    memory of having typed the flag. Measured 2026-10-30 with a stub gate that prints
    `PROBE_GATE_SKIPPED` and exits 0.
    """

    module = _module()
    stub = [("probe_skipping_gate", [sys.executable, "-c", "print('PROBE_GATE_SKIPPED')"])]
    monkeypatch.setattr(module, "LIGHT", stub)

    # without the flag a partial gate is fatal, and says so -- no green marker
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light"])
    assert module.main() == 1
    out = capsys.readouterr().out
    assert "VERIFY_TREE_PARTIAL" in out, out
    assert "VERIFY_TREE_LINT_OK" not in out, "a partial run must not print the tier's green"

    # with the flag it is accepted -- but NAMED, counted, and printed above the verdict
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light", "--allow-skips"])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "accepted: 1 gate(s) skipped work under --allow-skips" in out, out
    assert "probe_skipping_gate" in out, "the accepted skip must name the gate"
    assert out.index("accepted:") < out.index("VERIFY_TREE_LINT_OK"), (
        "P-286's rule: a condition printed under the green reads as a footnote"
    )


def test_a_red_run_still_reports_the_unverified_perf_steps(monkeypatch, capsys) -> None:
    """P-375: the perf accounting was the THIRD rung of an elif chain, so it was skipped.

    With a `--perf` step that classified as "partial" and no `--allow-skips`, the second
    rung matched and `count_unverified` was never called -- the run went red without the
    "N perf step(s) skipped" line. P-286 moved that line ABOVE the verdict precisely
    because "when the run is red ... the most useful number in the output was conditional
    on the one thing that was not true". This is that condition, back again.

    Negative control: with the old chain, `counted` stays empty and the line is absent.
    """

    module = _module()
    counted: list[str] = []

    def fake_count_unverified(report_path, started_at):  # noqa: ANN001, ARG001
        counted.append("counted")
        return (2, 1)

    monkeypatch.setattr(module, "count_unverified", fake_count_unverified)
    monkeypatch.setattr(
        module, "LIGHT", [("probe_gate", [sys.executable, "-c", "print('PROBE_GATE_OK')"])]
    )
    monkeypatch.setattr(
        module,
        "PERF",
        [("perf_all_quick", [sys.executable, "-c", "print('PERF_MEMBER_SKIPPED')"])],
    )
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light", "--perf"])

    assert module.main() == 1, "a partial perf step without --allow-skips is fatal"
    out = capsys.readouterr().out
    assert counted, "the perf accounting must still be reached on a red run"
    assert "unverified: 2 perf step(s) skipped by the quick profile, 1 of them gating" in out, out
    assert "VERIFY_TREE_LINT_OK" not in out


def test_light_is_a_subset_of_gates() -> None:
    """P-374 §7 left this open: the `--light` note counts `GATES` minus `LIGHT`.

    That sentence is only true if `LIGHT` is a subset of `GATES`, and nothing asserted it.
    `LIGHT = [GATES[0]]` makes it true today by position -- but the note would keep
    printing a confident number if that stopped being the case (a step added to LIGHT that
    is not a gate is invisible to "the other N gate(s)").
    """

    module = _module()
    gate_names = {name for name, _argv in module.GATES}
    light_names = {name for name, _argv in module.LIGHT}
    assert light_names, "the light tier must run at least one step"
    assert light_names <= gate_names, (
        "LIGHT is not a subset of GATES, so 'the other N gate(s)' in the --light note"
        f" counts something that is not in GATES: {sorted(light_names - gate_names)}"
    )

def test_an_uncounted_perf_group_is_reported_as_unknown(monkeypatch, capsys, tmp_path) -> None:
    """P-376: a `--perf` run whose report could not be read printed NOTHING at all.

    `count_unverified` answered `(0, 0)` for "no report from this run", and main() printed
    its line only for a non-zero first element -- so the run ended on the tier's green
    marker with no indication that the perf group's coverage had never been counted. The
    only conclusion available to a reader was "nothing was skipped", which is the answer
    the code had invented.

    Measured 2026-10-30 with both steps stubbed and REPORT pointed at a path that does not
    exist.
    """

    module = _module()
    monkeypatch.setattr(module, "REPORT", tmp_path / "missing.json")
    monkeypatch.setattr(
        module, "LIGHT", [("probe_gate", [sys.executable, "-c", "print('PROBE_GATE_OK')"])]
    )
    monkeypatch.setattr(
        module, "PERF", [("perf_all_quick", [sys.executable, "-c", "print('PERF_ALL_OK')"])]
    )

    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light", "--perf"])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "unverified: unknown" in out, out
    assert "missing.json" in out, "the line must name the file it could not read"
    assert out.index("unverified:") < out.index("VERIFY_TREE_LINT_OK"), (
        "P-286's rule: above the verdict, not under it"
    )

    # without --perf nothing was claimed, so nothing is said
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light"])
    assert module.main() == 0
    assert "unverified" not in capsys.readouterr().out

def test_a_hung_gate_is_cut_off_and_named_a_timeout(monkeypatch, capsys) -> None:
    """P-377: the gate that runs every gate had no deadline of its own.

    Measured 2026-10-30: `verify_tree.py` was the ONE gate entry still calling
    `subprocess.run` without `timeout=` (twenty others go through `run_bounded`), so
    "never returns" was a failure mode of the tree itself -- and "still running" and
    "already over" look identical from outside. The stub sleeps far longer than the
    deadline, so the deadline has to be what ends the step.
    """

    module = _module()
    monkeypatch.setattr(module, "STEP_TIMEOUT_S", 2)
    monkeypatch.setattr(
        module,
        "LIGHT",
        [("probe_hanging_gate", [sys.executable, "-c", "import time; time.sleep(60)"])],
    )
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light"])

    started = time.perf_counter()
    assert module.main() == 1
    elapsed = time.perf_counter() - started
    out = capsys.readouterr().out
    assert "probe_hanging_gate:timeout" in out, out
    assert "no output for 2s" in out, out
    assert elapsed < 30, (
        f"the deadline must decide when the run ends, not the child: {elapsed:.1f}s"
    )


def test_a_grandchild_holding_stdout_cannot_hold_the_gate_open(monkeypatch, capsys) -> None:
    """P-377, the pipe half: output goes to a file, not to a pipe.

    `capture_output=True` gives the child a pipe whose read end is inherited by ITS
    children, so `subprocess.run` waits for EOF -- which belongs to the grandchild, not
    to the gate. `sora/subproc.py` measured this at 120 s for a 120 s grandchild while
    the code claimed a 20 s drain bound. Here the parent exits at once and the grandchild
    sleeps 8 s: with the old call this test takes 8 s; with the file redirect it takes
    about as long as spawning python.
    """

    module = _module()
    monkeypatch.setattr(module, "STEP_TIMEOUT_S", 30)
    grandchild = "import time; time.sleep(8)"
    # f-string, not %-formatting: the tree's own ruff gate caught the %-version as UP031
    # (and the P-349 failure log named this exact line -- see the slice doc).
    holder = (
        f"import subprocess, sys; subprocess.Popen([sys.executable, '-c', {grandchild!r}]);"
        " print('PARENT_DONE', flush=True)"
    )
    monkeypatch.setattr(
        module, "LIGHT", [("probe_pipe_holder", [sys.executable, "-c", holder])]
    )
    monkeypatch.setattr(sys, "argv", ["verify_tree.py", "--light"])

    started = time.perf_counter()
    assert module.main() == 0
    elapsed = time.perf_counter() - started
    assert "PARENT_DONE" in capsys.readouterr().out
    assert elapsed < 4, (
        f"the run waited for the grandchild that owned the pipe: {elapsed:.1f}s"
    )


def test_a_timeout_outranks_every_other_failure_reading() -> None:
    """P-377: same rule as staleness (P-286) -- the fact that invalidates the reading first.

    A killed gate was cut off mid-sentence, so its stdout cannot also be saying "the
    artifact was stale": the timeout is what makes the rest unreadable.
    """

    module = _module()
    assert module.classify("pytest", -1, "", timed_out=True) == ("fail", "pytest:timeout")
    assert module.classify("pytest", 1, "STALE ARTIFACTS: frozen-staleness", True) == (
        "fail",
        "pytest:timeout",
    )
    # and the default keeps every existing call site honest
    assert module.classify("ruff", 0, "All checks passed!\n") == ("pass", "ruff")


def test_the_tree_runs_its_children_with_a_deadline() -> None:
    """P-377: the source must not go back to an unbounded `subprocess.run`."""

    source = SCRIPT.read_text(encoding="utf-8")
    assert "import subprocess" not in source, (
        "the tree must run its children through sora.subproc.run_bounded"
    )
    assert "subprocess.run(" not in source
    assert "from sora.subproc import run_bounded" in source
    assert "run_bounded(argv, cwd=ROOT, timeout_s=deadline_s)" in source
    assert "STEP_TIMEOUT_OVERRIDES.get(name, STEP_TIMEOUT_S)" in source
    module = _module()
    assert isinstance(module.STEP_TIMEOUT_S, int) and module.STEP_TIMEOUT_S > 0
    # 只有 pytest 有自己的期限：测出来的事实是它跑到了 1806 s，而其余步骤离 1800 s 很远。
    # 全员放宽会让一个真的挂起的门半小时之后才开始报。
    assert set(module.STEP_TIMEOUT_OVERRIDES) == {"pytest"}, (
        "a per-step deadline needs a measurement; add it here with one in the comment"
    )
    assert module.STEP_TIMEOUT_OVERRIDES["pytest"] > module.STEP_TIMEOUT_S







def test_the_marker_counts_the_tier_and_the_perf_group_is_named_separately() -> None:
    """P-373: `--perf` was appended BEFORE the marker counted, so the number was wrong.

    Measured 2026-10-30 by reading the code path rather than a 20-minute run:
    `--fast --perf` printed `VERIFY_TREE_GATES_OK 11 gate(s)` for ten gates plus one
    perf step -- a perf step counted as a gate, and no line anywhere saying the perf
    group had run at all. That is the same defect the module docstring records as
    P-286's `VERIFY_TREE_OK 31 gate(s)` over 26 skipped members: true about the
    commands, false about what the run established.

    Both halves are asserted: the number equals the TIER's step count, and a run that
    did exercise the perf group says so on its own line.
    """

    module = _module()
    # --perf is the operator's addition, so it is a separate list, not a filter on the tier
    assert module.perf_steps(["--fast", "--perf"]) == module.PERF
    assert module.perf_steps(["--perf"]) == module.PERF
    assert module.perf_steps(["--fast"]) == []

    total_with_perf = len(module.GATES) + len(module.PERF)
    lines = module.verdict_lines(tier="gates", steps=len(module.GATES), perf_ran=1)
    assert lines[0] == f"VERIFY_TREE_GATES_OK {len(module.GATES)} gate(s)"
    assert lines[0] != module.verdict_marker(count=total_with_perf, tier="gates"), (
        "the perf step must not be counted as one of the tier's gates"
    )
    assert any("perf group" in line for line in lines), (
        "a run that exercised the perf group must say so"
    )

    # without --perf there is no perf line, and the marker is unchanged
    quiet = module.verdict_lines(tier="gates", steps=len(module.GATES), perf_ran=0)
    assert not any("perf group" in line for line in quiet)
    assert quiet[0] == lines[0]

    full = module.verdict_lines(
        tier="full", steps=len(module.GATES) + len(module.JOURNEYS), perf_ran=1
    )
    assert full[0] == f"VERIFY_TREE_OK {len(module.GATES) + len(module.JOURNEYS)} gate(s)"
    assert any("perf group" in line for line in full)

    # every partial tier still names what it did not run, now from the pure function
    for tier in ("light", "gates"):
        notes = module.verdict_lines(tier=tier, steps=1, perf_ran=0)
        assert len(notes) > 1, f"{tier} must say in words what it did not run"

    source = SCRIPT.read_text(encoding="utf-8")
    assert "verdict_marker(count=len(selected)" not in source, (
        "`selected` includes the --perf steps; counting them in the marker is the P-373 lie"
    )
    assert "tier_steps = len(selected)" in source, (
        "the tier's own step count must be taken before --perf is appended"
    )
    # the structure note is now tied to the TIER, not to the raw flag: with
    # `--light --structure` the old `if structure_only` printed a claim about the
    # structure tier at the end of a lint-only run.
    assert 'if tier == "structure":' in source

