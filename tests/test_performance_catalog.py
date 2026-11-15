from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from sora.performance import (
    DEFAULT_PERFORMANCE_REGISTRY,
    DEFAULT_SQL_ATTRIBUTION_REGISTRY,
    PerformanceRegistry,
    PerformanceRunResult,
    PerformanceSpec,
    SqlAttributionComponentSpec,
    SqlAttributionRegistry,
    build_performance_metric_report,
    build_performance_run_report,
)


def test_default_performance_registry_is_complete_and_selectable() -> None:
    # 33 + the QQ channel drill (2026-07-20) + the float-window journey
    # (2026-07-20): the QQ channel had no end-to-end gate at all, and the float
    # window (a separate entry) had no journey -- which is how its send button came
    # to sit 19px below the viewport.
    # 36 + the shell lint contract (2026-10-23): the shell had a build gate but no
    # linter, so the Vue best practices it is written by had nothing checking them.
    # 37 + the busy-park journey (P-139): every other browser journey runs with
    # SORA_PACING=off, so the busy notice had no end-to-end proof at all.
    # 38 + the packaged-Core journey (P-167): the artifact a person installs
    # 41 + staged-conversion-boot (P-298): the design's FOURTH boot -- privacy vault
    # + password -- was promised and never written. The chain it covers (does the
    # staged conversion land AFTER the unlock?) had no measurement at all.
    # 40 + key-source-conflict (P-297): the U9 probe printed its findings and always
    # exited 0, so it was evidence that could not fail. Its measured rules (vault key
    # beats env, wrong key cannot boot, refusal stays readable) are asserted now.
    # 39 + the startup-refusal verifier (P-296): the script that proves a refusal's
    # sentence survives the shell's log window was written and then never
    # registered -- "nobody runs it" meant "nobody verifies it", which is exactly
    # the failure mode its own docstring describes.
    # had no member of its own -- only a hand-run script.
    # 44 + the goal-card journey and the vault/privacy journey (P-305): both existed
    # and neither was ever registered, so the "every browser journey is a member"
    # claim below was false for exactly two of fourteen.
    # 45 + acceptance_smoke.py (P-306): it appeared in the roadmap as evidence over and
    # over, and every one of those readings came from somebody remembering to run it.
    # 46 + privacy_restore_drill.py (P-307): it is the honest proof of a defect we have
    # not fixed, so it runs as a KNOWN FAILURE -- reported every run, never red.
    # 47 + e2e_core_skills.py (P-358): Core's skills contract had unit tests and nothing
    # else -- the only browser coverage of the skills panel stubs the bridge. It speaks
    # the protocol against a real Core with no page at all.
    # 48 + e2e_settings_form.py (B1): the Provider settings form became generated, and
    # build/lint cannot prove a field round-trips. The pre-B1 failure mode was silent.
    # 49 + first_audio.py (live-presence R0): the first-audio number did not
    # exist. first_token measures text only, so "she starts talking" had no
    # reading at all -- exactly the shape P-306 recorded for acceptance_smoke.
    # 50 + e2e_admin.py: the admin page became its own page (Core serves /admin) and
    # nothing in the catalogue read it. Two runs measured 8.0 s and 8.3 s, so it is
    # also in verify_tree.JOURNEYS rather than only here.
    assert len(DEFAULT_PERFORMANCE_REGISTRY.specs) == 51
    assert DEFAULT_PERFORMANCE_REGISTRY.specs[0].id == "lint-scripts"
    assert DEFAULT_PERFORMANCE_REGISTRY.specs[-1].id == "session-stability"
    # ui.e2e.mjs sat in the tree for weeks asserting on a heading the shell no longer
    # rendered, and nothing noticed because nothing ran it. Every browser journey and
    # the Rust crate are members now, so the component list is pinned, not remembered.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="shell")] == [
        # The ESLint contract (2026-10-23): `pnpm build` only type-checks, so
        # Options API in a <script setup> project, non-null assertions through a
        # nullable field and unscoped <style> blocks all stayed green.
        "shell-lint",
        "shell-build",
        "shell-e2e",
        # The busy-park journey: the one browser proof of the P-131 notice.
        "shell-busy-e2e",
        # The float window (桌面陪伴): a separate entry rendering the chat column in
        # 380x600. Its journey measured the send button 19px BELOW the viewport --
        # unreachable -- so the panel is now measured against the box, not the DOM.
        "shell-float-e2e",
        "shell-ui-e2e",
        # B1: the Provider settings form is GENERATED. Build and lint prove the
        # types line up; neither proves a field round-trips, and the pre-B1
        # failure mode was silent (a field missing from fill()/save() simply was
        # not there, or did not persist).
        "shell-settings-form-e2e",
        # The admin page: eight sections read over the real Core, and a config save
        # that restarts Core while the page reconnects. Core is supervised by its own
        # launcher because the journey kills it on purpose mid-run.
        "shell-admin-e2e",
        # The same journey against the PACKAGED Core (P-167). It skips honestly
        # (PERF_MEMBER_SKIPPED) when there is no artifact, and marks itself stale
        # when the artifact is older than the source.
        "shell-packaged-journey",
        # The QQ pairing journey: adopting an openid must restart Core, because
        # the allowlist is read once at boot. tests/test_qq_adapter.py stayed
        # green through the bug by restarting the adapter itself, so the shell
        # link needed a journey that drives the real button.
        "shell-qq-pairing-e2e",
        # The skills panel journey. It was written in round 9 and, exactly like
        # ui.e2e.mjs before it, was a script nothing ran; the panel is the only
        # place a person can see Core's two gates as two words, so its rotting
        # would be invisible from the Core side.
        "shell-skills-e2e",
        "shell-cargo-test",
        "shell-appearance-e2e",
        "shell-life-project-e2e",
        # Her private space: a step of hers preempted by the person speaking
        # leaves her unfinished writing in her drawer (P-38/P-47).
        "shell-inner-space-e2e",
        "shell-model-failure-e2e",
        "shell-copresence-shared-e2e",
        # P-319: both avatar renderers must draw the same feeling, so the rule lives
        # in one place (avatar/moodFace.ts) and this checks it with the shell's own
        # TypeScript. Cheap (1.6 s), so it stays out of long_running.
        # Core's skills half, spoken to a real Core with NO page (P-358): the skills
        # panel journey above stubs the bridge, so `skill.list` / `skill.explain` /
        # `skill.competence` had unit tests and nothing else.
        "shell-core-skills-e2e",
        "shell-face-shape",
        # The goal card journey (P-305): accept a proposal, set one, finish it, put
        # one aside. It has existed since the goal-surface slice and nothing ran it.
        "shell-goal-e2e",
        # The real-launch visibility probe: the ONLY check that would catch the shell
        # starting with no window at all, which every unit test and browser journey
        # misses. Skips honestly without a staged data root.
        "shell-visibility",
    ]
    # loop_lag.py used to be lint-only: nothing ran it, so the bulk-write failures
    # it hits stayed invisible for dozens of rounds.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="storage")] == [
        "db-growth",
        "loop-lag",
    ]
    # The sealed boot became the DEFAULT product path in S4; the two real-Core
    # verifiers were on-demand only (nothing ran them), so they are members now.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="vault")] == [
        "sealed-boot",
        "vault-boot-matrix",
        "conversion-crash-windows",
        # P-307: the only member that is EXPECTED to fail (see known_failure on the
        # spec). Its presence here is the point: an honest red proof now runs every
        # time instead of sitting unrun.
        "privacy-restore-drill",
        # The browser proof of the privacy-plaintext story (P-305): the warning
        # renders, the user stages a conversion, and the block disappears once the
        # database is encrypted. It existed and no gate ran it.
        "shell-vault-privacy-e2e",
        "staged-conversion-boot",
        "converted-db-serves",
    ]
    # The QQ channel drill: the channel is OUTBOUND (QQ pushes events onto our
    # websocket, we answer over REST), and until now every test drove the ADAPTER
    # in-process. The wiring between that adapter and a real Core was never
    # measured, so the channel had no end-to-end gate at all.
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(component="gateway")] == [
        "qq-channel",
    ]
    assert DEFAULT_PERFORMANCE_REGISTRY.select(("loop-lag",))[0].gates is True
    assert DEFAULT_PERFORMANCE_REGISTRY.select(
        ("hotpath-plans", "sql-attribution")
    ) == (
        DEFAULT_PERFORMANCE_REGISTRY.select(("hotpath-plans",))[0],
        DEFAULT_PERFORMANCE_REGISTRY.select(("sql-attribution",))[0],
    )
    assert [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.select(
        component="ai-runtime"
    )] == [
        "prompt-assembly",
        "turn-baseline",
        "first-token",
        "first-audio",
        "cancel-latency",
        "turn-cost",
        "startup",
        "session-stability",
    ]


def test_performance_registry_is_immutable_and_rejects_duplicate_selection() -> None:
    extra = PerformanceSpec(
        "test-extra",
        "test_extra.py",
        "test-only performance entry",
        "test",
        False,
        False,
    )
    extended = DEFAULT_PERFORMANCE_REGISTRY.register(extra)

    assert all(spec.id != extra.id for spec in DEFAULT_PERFORMANCE_REGISTRY.specs)
    assert extended.specs[-1] is extra
    with pytest.raises(ValueError, match="performance spec ids must be unique"):
        extended.select(("test-extra", "test-extra"))
    with pytest.raises(ValueError, match="unknown performance spec"):
        extended.select(("not-registered",))


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"id": "", "script": "x.py", "description": "x", "component": "x"}, "ids"),
        (
            {
                "id": "x",
                "script": "../x.py",
                "description": "x",
                "component": "x",
            },
            "escape",
        ),
        (
            {
                "id": "x",
                "script": "C:\\x.py",
                "description": "x",
                "component": "x",
            },
            "relative",
        ),
        (
            {"id": "x", "script": "x.py", "description": "", "component": "x"},
            "descriptions",
        ),
    ],
)
def test_performance_spec_rejects_invalid_metadata(
    kwargs: dict[str, str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        PerformanceSpec(gates=False, long_running=False, **kwargs)


def test_performance_registry_rejects_duplicate_ids() -> None:
    spec = PerformanceSpec("duplicate", "a.py", "a", "test", False, False)
    with pytest.raises(ValueError, match="performance spec ids must be unique"):
        PerformanceRegistry.from_specs((spec, spec))


def test_sql_attribution_registry_prefers_specific_prefix_and_has_other_bucket() -> None:
    registry = SqlAttributionRegistry.from_components(
        (
            SqlAttributionComponentSpec("broad", ("sora.cognition",)),
            SqlAttributionComponentSpec("specific", ("sora.cognition.retrieval",)),
        )
    )

    assert registry.component_for("sora.cognition.retrieval") == "specific"
    assert registry.component_for("sora.cognition.store") == "broad"
    assert registry.component_for("sora.cognition.retrieval_extra") == "broad"
    assert registry.component_for("sora.runtime.runs") == "OTHER"
    assert DEFAULT_SQL_ATTRIBUTION_REGISTRY.component_for("sora.runtime.runs") == "M1"


def test_sql_attribution_registry_rejects_duplicate_prefixes() -> None:
    with pytest.raises(ValueError, match="module prefixes must be unique"):
        SqlAttributionRegistry.from_components(
            (
                SqlAttributionComponentSpec("one", ("sora.one",)),
                SqlAttributionComponentSpec("two", ("sora.one",)),
            )
        )


def test_performance_run_report_preserves_quick_skip_and_gate_summary() -> None:
    specs = DEFAULT_PERFORMANCE_REGISTRY.select(
        ("prompt-assembly", "first-token", "cancel-latency")
    )
    report = build_performance_run_report(
        specs,
        (
            PerformanceRunResult("prompt-assembly", "PASS", return_code=0),
            PerformanceRunResult("first-token", "SKIP", skip_reason="quick profile"),
            PerformanceRunResult("cancel-latency", "FAIL", return_code=1),
        ),
        quick=True,
    )

    assert report["report_type"] == "performance-suite"
    assert report["profile"] == {
        "quick": True,
        "selected_ids": ["prompt-assembly", "first-token", "cancel-latency"],
    }
    assert report["summary"] == {
        "selected": 3,
        "passed": 1,
        "failed": 1,
        "skipped": 1,
        "missing": 0,
        "gating_failures": 1,
        # P-308: counted, and reported zero here -- no member in this selection is a
        # known failure. The key must still exist so a machine reader can tell
        # "none" from "this report predates the distinction".
        "known_failures": 0,
        # P-354: same rule for "was this verdict measured on the current source".
        "stale_artifacts": 0,
    }
    assert report["gating_failures"] == ["cancel-latency"]
    assert report["known_failures"] == []


def test_a_known_failure_reports_red_without_breaking_the_suite() -> None:
    """P-308: the JSON report must carry the debt, not just stdout.

    privacy-restore-drill is a real FAIL row: the drill honestly reports that a
    privacy vault does not encrypt the database. If a machine reader counted it as a
    gating failure, every consumer of this report would see a broken suite; if the
    report dropped it, the debt would only exist in a human scrollback.
    """

    specs = DEFAULT_PERFORMANCE_REGISTRY.select(
        ("privacy-restore-drill", "cancel-latency")
    )
    report = build_performance_run_report(
        specs,
        (
            PerformanceRunResult("privacy-restore-drill", "FAIL", return_code=1),
            PerformanceRunResult("cancel-latency", "PASS", return_code=0),
        ),
        quick=False,
        # P-332: pinned inside the contract window -- a test that reads today() would
        # turn red on a calendar date, which is a time bomb, not a check.
        today=date(2026, 10, 28),
    )

    # The row stays red and keeps its reason ...
    row = next(r for r in report["results"] if r["id"] == "privacy-restore-drill")
    assert row["status"] == "FAIL"
    assert row["known_failure_active"] is True
    assert "does not encrypt" in row["known_failure"]
    # ... the suite is not reported as broken ...
    assert report["summary"]["failed"] == 1
    assert report["summary"]["gating_failures"] == 0
    assert report["gating_failures"] == []
    # ... and the debt is named, with its reason, in the report itself.
    assert report["summary"]["known_failures"] == 1
    assert report["known_failures"] == [
        {
            "id": "privacy-restore-drill",
            "reason": row["known_failure"],
        }
    ]


def test_performance_run_result_rejects_inconsistent_status_codes() -> None:
    with pytest.raises(ValueError, match="non-zero return code"):
        PerformanceRunResult("prompt-assembly", "FAIL", return_code=0)
    with pytest.raises(ValueError, match="return code 0"):
        PerformanceRunResult("prompt-assembly", "PASS", return_code=1)


def test_ai_runtime_metric_report_is_registered_and_composable() -> None:
    report = build_performance_metric_report(
        "first-token",
        {"cases": [{"id": "instant", "total_first_ms": 1.0}]},
    )

    assert report["report_type"] == "performance-metric"
    assert report["measurement"] == {
        "id": "first-token",
        "performance_component": "ai-runtime",
        "provider": "disabled",
        "basis": "offline-stand-in",
    }
    cognition_report = build_performance_metric_report("hotpath-ab", {})
    assert cognition_report["measurement"]["performance_component"] == "cognition"


def test_every_registered_member_carries_a_hard_deadline() -> None:
    """No gate may be able to run forever.

    ``perf_all.py`` used to call ``subprocess.run`` with no ``timeout``, so a single
    hanging check left the whole suite running -- and "still running" reads the same as
    "passed" to anything watching the gate. The deadline is catalog metadata (this
    module owns validated metadata; perf_all owns execution), so it is pinned here.
    """

    for spec in DEFAULT_PERFORMANCE_REGISTRY.specs:
        assert spec.timeout_s > 0, f"{spec.id} has no deadline"
        # 1800s is the ceiling: long enough for the slowest member today (session
        # stability, ~35s) with orders of margin, short enough that a wedged browser
        # cannot hold the gate for an hour.
        assert spec.timeout_s <= 1800, f"{spec.id} allows {spec.timeout_s}s"

    with pytest.raises(ValueError, match="positive"):
        PerformanceSpec(
            id="x",
            script="x.py",
            description="x",
            component="x",
            gates=False,
            long_running=False,
            timeout_s=0,
        )


def test_a_hanging_component_is_cut_off_and_reported_red(tmp_path) -> None:
    """The enforcement itself: a deadline expiry becomes a failure, not a hang."""

    import importlib.util
    import sys
    import time
    from pathlib import Path

    script = tmp_path / "hanger.py"
    script.write_text("import time\n\ntime.sleep(30)\n", encoding="utf-8")

    perf_all_path = Path(__file__).resolve().parents[1] / "core" / "scripts" / "perf_all.py"
    module_name = "_sora_perf_all_deadline_test"
    spec_def = importlib.util.spec_from_file_location(module_name, perf_all_path)
    assert spec_def is not None and spec_def.loader is not None
    module = importlib.util.module_from_spec(spec_def)
    sys.modules[module_name] = module
    spec_def.loader.exec_module(module)

    started = time.perf_counter()
    result = module.run_script(script, Path(sys.executable), tmp_path, 2)
    elapsed = time.perf_counter() - started

    assert result.timed_out is True, "a 30s sleeper must not finish inside a 2s deadline"
    assert result.returncode != 0, "a cut-off run cannot look like a pass"
    assert elapsed < 15, f"the deadline was not enforced, took {elapsed:.1f}s"
    assert isinstance(result.stdout, str) and isinstance(result.stderr, str)

    quick = module.run_script(
        tmp_path / "quick.py", Path(sys.executable), tmp_path, 30
    )
    assert quick.timed_out is False, "a missing script must not be reported as a timeout"
    assert quick.returncode != 0


def test_a_run_that_executes_nothing_does_not_report_ok() -> None:
    """A gate that skipped everything has checked nothing and must not say OK.

    ``--quick --component storage`` is exactly this shape: every storage spec is
    ``long_running``, so the run selects the whole storage group, executes 0, and
    used to print the same ``PERF_ALL_OK`` as a full pass, exiting 0. (This used
    the ``shell`` group until P-319 added ``shell-face-shape``, a 1.6 s member that
    ``--quick`` should run -- marking it ``long_running`` to keep this test's old
    shape would have been a lie about its cost, so the test moved to the group
    that is genuinely all-long.) Reading
    that as a green shell gate is how round 9's shell work went ungated for a
    whole round.

    The JSON report was always honest about it (``skipped`` vs ``passed``); only
    the terminal marker lied, which is the one a person actually reads.
    """

    import subprocess
    import sys
    from pathlib import Path

    core = Path(__file__).resolve().parents[1] / "core"
    perf_all = core / "scripts" / "perf_all.py"

    vacuous = subprocess.run(
        [sys.executable, str(perf_all), "--quick", "--component", "storage"],
        cwd=core,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert vacuous.returncode != 0, (
        "a run that executed 0 of 9 selected steps exited 0 and claimed success"
    )
    assert "PERF_ALL_OK" not in vacuous.stdout, (
        "a run that executed nothing printed the success marker"
    )
    assert "PERF_ALL_NOTHING_RAN" in vacuous.stdout

    # The opposite direction, so the guard cannot be satisfied by always failing:
    # a component whose steps all execute must still report OK.
    real = subprocess.run(
        [sys.executable, str(perf_all), "--component", "protocol"],
        cwd=core,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    assert real.returncode == 0, f"a real run failed:\n{real.stdout[-800:]}"
    assert "PERF_ALL_OK" in real.stdout


def test_repeating_component_selects_every_group_named() -> None:
    """``--component a --component b`` must run both, not silently keep the last.

    ``--only`` already used ``action="append"``; ``--component`` did not, so the
    second flag overwrote the first and the run looked like "I covered both
    groups" while one group was never even selected. Same false-green shape as a
    run that executes nothing.
    """

    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY as R

    one = R.select(component="protocol")
    assert [s.id for s in one], "the single-component form must keep working"
    assert all(s.component == "protocol" for s in one)

    both = R.select(component=("protocol", "tooling"))
    assert {s.component for s in both} == {"protocol", "tooling"}
    # Superset, and catalog order preserved: the union is not just the last group.
    assert len(both) > len(one)
    assert {s.id for s in one} <= {s.id for s in both}

    # A repeated name is a mistake, not a way to run something twice.
    with pytest.raises(ValueError, match="unique"):
        R.select(component=("protocol", "protocol"))
    with pytest.raises(ValueError, match="non-empty"):
        R.select(component=("protocol", ""))

    # An empty sequence is "no component filter", not "select nothing".
    assert len(R.select(component=())) == len(R.select())


def test_a_passing_member_can_still_say_something_must_be_seen() -> None:
    """Member output must not be discarded just because the member passed.

    `perf_all.py` printed a member's stdout only when it FAILED. So a member
    could announce something a reader had to see and have it swallowed:
    `frozen_smoke.py` warns FROZEN_SMOKE_STALE when the frozen artifact is
    older than `core/src/sora`, and through the gate that warning was invisible
    -- `[  ok  ]` and nothing else. The reader concludes "the packaged Core was
    verified against this code", which is exactly what was not checked.

    Echo only lines the member prefixes with `WARNING`: echoing all output
    would bury the summary in measurement noise, and a noisy gate gets ignored.
    """
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "core" / "scripts" / "perf_all.py"
    assert source.is_file()
    text = source.read_text(encoding="utf-8")

    # The echo must be on the success branch and keyed on the WARNING prefix.
    passed_branch = text.split("        else:", 1)[1].split("total = time.perf_counter()", 1)[0]
    assert 'startswith("WARNING")' in passed_branch, (
        "a passing member's WARNING lines are still discarded"
    )
    assert "result.stdout" in passed_branch, "nothing from stdout is read on success"

    # And a stale artifact must be named in the summary, not only inline: the
    # summary is what gets quoted.
    assert "STALE ARTIFACTS" in text, "staleness never reaches the summary"
    assert "stale: list[str]" in text, "no accumulator for stale members"
    # The accumulator has to be FED. Without this the marker string and the
    # summary both still exist and the warning is still printed inline -- but
    # nothing reaches the summary, and a test that only greps for the two
    # strings above passes on that broken version.
    assert 'stale.append(spec.id)' in text, "the stale accumulator is never filled"
    assert "FROZEN_SMOKE_STALE" in passed_branch, (
        "nothing decides whether a passed member was stale"
    )

    # It must stay NON-fatal: a member that passed did prove something real,
    # and failing here would redden every developer who has not re-frozen --
    # an ignored gate is worse than no gate.
    summary = text.split("if stale:", 1)[1].split("if failures:", 1)[0]
    assert "return 1" not in summary, "staleness must not fail the run"


def test_the_stale_warning_reaches_stdout_not_just_the_member_line(tmp_path) -> None:
    """Behavioural: drive the real CLI and require the warning in the summary.

    The static assertions above were not enough -- replacing the stale check
    with `False` still left every marker string in the file, and the source-only
    version of this test passed on that broken code.

    This runs `perf_all.py --component distribution` for real against the
    on-disk artifact, forcing the stale condition by making a source file newer
    than the exe. If the exe is absent this is skipped rather than faked: the
    alternative is asserting on a synthetic run, which is how the weak version
    of this test came about in the first place.

    Note the JSON report does NOT carry this: `PerformanceRunResult` has no
    stdout field, so the human-readable line and the summary are the only
    places staleness can appear. That is precisely why it must appear there.
    """
    import os
    import subprocess
    import sys

    core = Path(__file__).resolve().parents[1] / "core"
    exe = core / "dist" / "sora-core" / "sora-core.exe"
    if not exe.exists() or not (exe.parent / "_internal").is_dir():
        pytest.skip("no frozen build present; nothing to be stale")

    victim = core / "src" / "sora" / "config.py"
    assert victim.is_file()
    original = victim.stat().st_mtime
    try:
        os.utime(victim, None)  # now: newer than the exe
        proc = subprocess.run(
            [sys.executable, "scripts/perf_all.py", "--component", "distribution"],
            cwd=core,
            capture_output=True,
            text=True,
            timeout=600,
        )
    finally:
        os.utime(victim, (original, original))

    assert proc.returncode == 0, f"staleness must not fail the run:\n{proc.stdout[-800:]}"
    assert "WARNING frozen exe is older" in proc.stdout, (
        "the member's warning was not echoed on the passing branch"
    )
    assert "STALE ARTIFACTS: frozen-smoke" in proc.stdout, (
        "staleness never reached the summary, which is the line people quote"
    )

def test_every_known_failure_names_the_wrong_behaviour() -> None:
    """P-307: a known failure is a debt, and a debt must say what would end it.

    The field deliberately does NOT expire on its own: if the defect is fixed and then
    regresses, the member stays "known" and the gate stays green -- which is exactly the
    reassuring half-truth this repository keeps removing. A test cannot read a calendar,
    so it checks the thing a reader actually needs: the reason must name the observable
    wrong behaviour, not a mood, so the next person can judge whether it still applies.
    """

    shape_words = ("does not", "is not", "never", "while", "cannot")
    for spec in DEFAULT_PERFORMANCE_REGISTRY.specs:
        if spec.known_failure is None:
            continue
        reason = spec.known_failure.lower()
        assert any(word in reason for word in shape_words), (
            f"{spec.id} declares a known failure without naming the wrong behaviour: "
            f"{spec.known_failure!r} -- say what the code does that it should not"
        )

def test_the_skip_marker_covers_every_member_that_prints_one() -> None:
    """P-321: `perf_all` used to recognise only PERF_MEMBER_SKIPPED.

    Measured 2026-10-28: 22 of the 47 members print their own marker
    (SHELL_BUILD_SKIPPED, INNER_SPACE_E2E_SKIPPED, SEALED_BOOT_VERIFY_SKIPPED: ...).
    With pnpm off PATH, `shell_build.py` printed SHELL_BUILD_SKIPPED and exited 0, and
    the run printed `[  ok  ] shell_build.py  the shell still compiles` plus
    PERF_ALL_OK -- the shell had not compiled. The markers are read from the real
    scripts below, so a new one that does not fit the shape fails here instead of
    turning into another green.
    """

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_perf_all_under_test",
        Path(__file__).resolve().parents[1] / "core" / "scripts" / "perf_all.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    marker = module.SKIP_MARKER

    # The exact lines the real scripts print (grep "_SKIPPED" core/scripts).
    printed = [
        "SHELL_BUILD_SKIPPED",
        "SHELL_LINT_SKIPPED",
        "CARGO_TEST_SKIPPED",
        "INNER_SPACE_E2E_SKIPPED",
        "APPEARANCE_E2E_SKIPPED",
        "GOAL_UI_E2E_SKIPPED",
        "FROZEN_SMOKE_SKIPPED",
        "PERF_MEMBER_SKIPPED no packaged Core at dist/sora-core.exe",
        "SHELL_VISIBILITY_SKIPPED: no debug binary at dist/sora.exe (run: cargo build)",
        "SEALED_BOOT_VERIFY_SKIPPED: sqlcipher3 is not installed",
    ]
    for line in printed:
        assert marker.match(line), f"a real skip line is not recognised: {line!r}"

    # Negative control: the green markers and pytest summaries must NOT match, or a
    # passing gate would be counted as skipped work.
    for line in (
        "SHELL_BUILD_OK",
        "SHELL_LINT_OK",
        "PERF_ALL_OK",
        "3 skipped",
        "3978 passed, 9 skipped",
    ):
        assert not marker.match(line), f"a green line looks like a skip: {line!r}"

def test_a_known_failure_contract_expires() -> None:
    """P-332: the suppression is a debt with a date, not a permanent green.

    Measured 2026-10-28 (the mechanism before this test): `known_failure_active` meant
    "a reason is written down", so a member that was fixed and then regressed would
    stay green for as long as the sentence survived in the catalog. The same date the
    member carries is applied here, one day past its contract.
    """

    specs = DEFAULT_PERFORMANCE_REGISTRY.select(("privacy-restore-drill",))
    until = next(iter(specs)).known_failure_until
    assert until is not None

    active = build_performance_run_report(
        specs,
        (PerformanceRunResult("privacy-restore-drill", "FAIL", return_code=1),),
        quick=False,
        today=until,
    )
    assert active["summary"]["gating_failures"] == 0
    assert active["expired_known_failures"] == []

    expired = build_performance_run_report(
        specs,
        (PerformanceRunResult("privacy-restore-drill", "FAIL", return_code=1),),
        quick=False,
        today=until.fromordinal(until.toordinal() + 1),
    )
    row = next(r for r in expired["results"] if r["id"] == "privacy-restore-drill")
    assert row["known_failure_active"] is False
    assert row["known_failure_expired"] is True
    assert expired["gating_failures"] == ["privacy-restore-drill"]
    assert expired["summary"]["failed"] == 1
    assert expired["summary"]["gating_failures"] == 1
    assert [item["id"] for item in expired["expired_known_failures"]] == [
        "privacy-restore-drill"
    ]


def test_a_known_failure_needs_a_reason_and_an_expiry() -> None:
    """The date is not optional: a suppression without one never gets re-examined."""

    with pytest.raises(ValueError, match="known_failure_until"):
        PerformanceSpec("x", "x.py", "d", "c", True, False, known_failure="it is broken")
    with pytest.raises(ValueError, match="only meaningful with known_failure"):
        PerformanceSpec("x", "x.py", "d", "c", True, False, known_failure_until=date(2027, 1, 1))

def _perf_all_module():
    import importlib.util
    import sys
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "core" / "scripts" / "perf_all.py"
    name = "_sora_perf_all_marker_test"
    spec_def = importlib.util.spec_from_file_location(name, path)
    assert spec_def is not None and spec_def.loader is not None
    module = importlib.util.module_from_spec(spec_def)
    sys.modules[name] = module
    spec_def.loader.exec_module(module)
    return module


def test_the_ok_marker_carries_every_caveat_the_run_earned() -> None:
    """P-342: the last line is the one readers see, so caveats must be ON it.

    Measured 2026-10-29 on a real full run: three members (frozen-smoke,
    frozen-staleness, shell-packaged-journey) passed against a frozen artifact 37.4 h
    older than the source it packages, and the last line was a bare `PERF_ALL_OK`. The
    warning existed -- four lines above it. This file already argued why that is not
    enough, for known failures, in the same block.
    """

    marker = _perf_all_module().marker_line

    assert marker(known_failures=0, stale=0) == "PERF_ALL_OK"

    only_known = marker(known_failures=1, stale=0)
    assert only_known == "PERF_ALL_OK (1 known failure(s), see above)"

    only_stale = marker(known_failures=0, stale=3)
    assert only_stale == "PERF_ALL_OK (3 stale-artifact member(s), see above)"
    assert "3 stale-artifact" in only_stale

    both = marker(known_failures=1, stale=2)
    assert "1 known failure(s)" in both and "2 stale-artifact member(s)" in both

    # The regression itself: a run with stale artifacts must never print the bare marker.
    assert marker(known_failures=0, stale=1) != "PERF_ALL_OK"
