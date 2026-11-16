"""One command for the whole tree (P-280, P-285, P-286).

Why this exists: P-244 turned `e2e_ui` red and it stayed red for thirty slices,
because "is the whole tree still green?" was something a person had to remember.

What it is NOT: a replacement for `perf_all.py`. It covers the cheap half (lint, the
full pytest run, the document ledgers, the shell lint/build, the browser journeys) and
optionally the perf group.

Three lessons are built in, each measured rather than assumed:

- A gate that SKIPPED work did not pass. Any skip whose reason is not "(quick profile)"
  is PARTIAL and the run exits non-zero (P-284).
- `--quick` skips long scenarios on purpose, so those are not "unmeasured work" (P-285)
  -- but they ARE work this run did not do. P-286 made that visible instead of silent:
  the run names how many selected steps it skipped and how many of them gate.
- A STALE frozen artifact is a failing gate even though the member reports PASS: the
  phrase `STALE ARTIFACTS` on stdout is treated as failure (P-285).

P-286 also measured a hole that no amount of watching the output would show: the
staleness rung sat AFTER the return-code rung in a `continue` chain, so a gate that
both ran against a stale artifact and exited non-zero was reported as a plain failure
-- the artifact was never named, and the reader could not tell "the check found a
defect" from "the check checked the wrong bytes". The verdict is now a pure function
of (return code, stdout), staleness first, pinned by `tests/test_verify_tree_gate.py`.

Flags: --light (lint only), --fast (no journeys), --perf (add perf_all --quick),
--allow-skips (accept skipped work).
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[1]

#: Per-step deadline (P-377). Every OTHER gate script in this repository already runs its
#: children through `run_bounded` -- this one, the gate that runs all of them, did not,
#: so "never returns" was a failure mode of the tree itself: `subprocess.run` without
#: `timeout=` waits forever, and `capture_output=True` adds the pipe trap the subproc
#: docstring measured (a descendant inherits the read end, so `communicate()` can be held
#: open for the descendant's whole lifetime). A step that reaches it is reported as
#: `<name>:timeout`, not as a plain failure. The default is the same one `perf_all` uses.
STEP_TIMEOUT_S = 1800

#: Steps whose own measured time outgrew that default. Measured 2026-11-16 on this
#: machine: the full suite alone took 1452 s and 1719 s in two runs and **1806 s inside
#: the tree**, so the shared 1800 s cut it off exactly once -- a deadline that fires on
#: healthy work teaches the operator to ignore timeouts. pytest is the only step that
#: ever reaches this; the others stay on the tighter default so a genuinely hung gate is
#: still reported within half an hour.
STEP_TIMEOUT_OVERRIDES: dict[str, int] = {"pytest": 2700}

#: Python-script gates run through sys.executable: a bare `python` once landed on a
#: different interpreter without `sora`, so three gates failed for the wrong reason.
GATES: list[tuple[str, list[str]]] = [
    ("ruff", ["ruff", "check", "src", "../tests", "scripts", "../scripts"]),
    ("pytest", ["pytest", "-q"]),
    ("doc_claims", [sys.executable, "scripts/doc_claims.py"]),
    ("shell_lint", [sys.executable, "scripts/shell_lint.py"]),
    ("shell_build", [sys.executable, "scripts/shell_build.py"]),
    # P-328: these two were only ever run by hand (or by `perf_all`), and both are
    # cheap. `acceptance_smoke` is the only gate that BUILDS THE REAL APP and talks
    # to it (READY / HEALTH / AUTH / BAD_AUTH / stdio isolation) -- exactly the
    # assembly `app.py` performs, the file P-315 changed while this gate list had no
    # boot gate at all. Measured 2026-10-28: 2 s each.
    #
    # `verify_qq_channel` drives an inbound message through the real gateway router
    # to a reply; P-315 also touched that path (`gateway/store.py`). It is the cheap
    # half of the gateway surface -- the expensive vault/boot matrix stays in
    # `perf_all`, where a 160 s component belongs.
    ("acceptance_smoke", [sys.executable, "scripts/acceptance_smoke.py"]),
    ("gateway_qq_channel", [sys.executable, "scripts/verify_qq_channel.py"]),
    # P-397 follow-up: a real Core process (env -> GatewayConfig -> uvicorn WS)
    # with a OneBot client of SnowLuma's shape. In-process tests cannot see this
    # wiring; measured ~6 s.
    ("gateway_onebot_channel", [sys.executable, "scripts/verify_onebot_channel.py"]),
    # P-329: the sealed-boot path, for 3 s. This is `app.py`'s MINIMAL context --
    # paths + vault, no stores -- served until the unlock lands, and it is the other
    # half of the assembly P-315 touched. Measured 2026-10-28: 3 s.
    ("sealed_boot", [sys.executable, "scripts/verify_sealed_boot.py"]),
    # 12 s, and it really produces `db=ENCRYPTED` (so it needs sqlcipher3, which the
    # shell-build/host already carries here). Covers the staged-conversion crash
    # windows -- the file swap is the riskiest moment of the privacy path and it is
    # driven by the same boot assembly.
    (
        "vault_conversion_crash_windows",
        [sys.executable, "scripts/verify_vault_conversion_crash_windows.py"],
    ),
    # P-353: 152 s, and until this line the 835 quality cases it runs had NO gate at
    # all -- `eval_all.py` appeared in neither `verify_tree` nor `perf_all`, so the
    # whole offline quality axis (C0 Chinese, C1 retrieval/memory quality, C2-C5
    # contracts, M1 persona dialogue) was measured only when somebody remembered.
    # Measured 2026-10-29: 17 evaluations, 13 pass, 4 skipped for provider opt-in,
    # 835 cases passed, 0 failed, 152.3 s.
    #
    # The provider evaluations stay skipped here on purpose: they need real keys, and
    # a gate that silently needs a secret is a gate that reddens every machine that
    # does not have one. `EVAL_ALL_NOTHING_RAN` (exit 1) is what keeps "all skipped"
    # from reading as a pass.
    ("eval_all", [sys.executable, "scripts/eval_all.py"]),
]

#: The journeys that run on EVERY tree, and the ones that do not. The second table is the
#: point: "five journeys" used to be an implicit choice, so a journey could be outside the
#: tree for no stated reason -- `e2e_model_failure` was (P-366 added assertions to it that
#: only `perf_all` ran), and nothing anywhere explained why. Every journey member in the
#: perf catalogue must now be in exactly one of these two places:
#: `tests/test_verify_tree_gate.py::test_every_journey_is_either_in_the_tree_or_explained`.
JOURNEYS: list[tuple[str, list[str]]] = [
    ("e2e_inner_space", [sys.executable, "scripts/e2e_inner_space.py"]),
    ("e2e_memory", [sys.executable, "scripts/e2e_memory.py"]),
    ("e2e_ui", [sys.executable, "scripts/e2e_ui.py"]),
    ("e2e_life_project", [sys.executable, "scripts/e2e_life_project.py"]),
    ("e2e_appearance", [sys.executable, "scripts/e2e_appearance.py"]),
    # P-367: the failure journey grades the sentence a user reads when a run fails, against
    # a local fault server (no paid requests, ~40 s). P-366 proved the shell was telling a
    # rate-limited person to check their API key, and the assertion that catches it lived
    # only in `perf_all` -- i.e. in the opt-in group nobody runs on a normal round.
    ("e2e_model_failure", [sys.executable, "scripts/e2e_model_failure.py"]),
    # P-367: 6 s, no browser, and the ONLY integration test of `skill.list` /
    # `skill.explain` / `skill.competence` / enable+disable against a running Core (the
    # skills PANEL journey stubs the bridge, so it never reaches the handlers).
    # P-369: these five were kept out of the tree for COST, and the cost was a guess.
    # Measured 2026-10-29 with `perf_all --component shell`: busy 8.3 s, float 5.1 s,
    # copresence 4.3 s, goal 6.3 s, skills 4.6 s -- 28.6 s in total, i.e. cheaper than the
    # 40 s failure journey added in P-367 that was never in question.
    ("e2e_busy", [sys.executable, "scripts/e2e_busy.py"]),
    ("e2e_float", [sys.executable, "scripts/e2e_float.py"]),
    ("e2e_goal", [sys.executable, "scripts/e2e_goal.py"]),
    ("e2e_copresence_shared", [sys.executable, "scripts/e2e_copresence_shared.py"]),
    ("e2e_skills", [sys.executable, "scripts/e2e_skills.py"]),
    ("e2e_qq_pairing", [sys.executable, "scripts/e2e_qq_pairing.py"]),
    ("e2e_core_skills", [sys.executable, "scripts/e2e_core_skills.py"]),
    # B1: the Provider settings form is GENERATED from core/src/sora/provider_env.py.
    # 分离之后管理端是单独的一页，由 Core 自己托管（/admin），所以这条旅程不需要
    # Vite：Core 起好就能读。两次实测 8.0 s 与 8.3 s（21 条读数，含一次配置保存
    # 触发的 Core 重启与页面重连），与 busy（8.3 s）同一量级，因此放进常规树验收
    # 不进 opt-in 组。管理端面板那一批断言此前只在 perf 目录里，是分离改造最
    # 容易悄悄坏掉的一面。
    ("e2e_admin", [sys.executable, "scripts/e2e_admin.py"]),
    # B1 的生成式表单：断言改成读回 Core 真正写下的 config/provider-env.json，
    # 于是它不再依赖壳的桥。保存会让 Core 重启，所以由 e2e_settings_form.py 里那份
    # 受监督的启动器提供 Core。实测 18 步、约 40 s。
    ("e2e_settings_form", [sys.executable, "scripts/e2e_settings_form.py"]),
]

#: Journey members that stay out of the tree, each with the reason. A journey that is not
#: here and not in JOURNEYS fails the gate test above, so this list cannot rot into a
#: silent omission -- which is exactly what "five journeys" was.
JOURNEYS_PERF_ONLY: dict[str, str] = {
    "shell-packaged-journey": (
        "measures the packaged artifact, not the source tree, and the artifact is not"
        " rebuilt every round; it belongs to the perf group where a stale run is readable"
        " as stale instead of as a defect (209 s, the most expensive member here)"
    ),
}

#: The perf report is written fresh on every run (P-286): the "how much did this run
#: actually exercise" line is only worth printing if it describes THIS run.
REPORT = ROOT / "dist" / "perf-suite-quick.json"
#: Where a failing gate's full output is kept (P-349).
FAILURE_DIR = ROOT / "dist" / "verify-failures"

PERF: list[tuple[str, list[str]]] = [
    (
        "perf_all_quick",
        [
            sys.executable,
            "scripts/perf_all.py",
            "--quick",
            "--json-out",
            "dist/perf-suite-quick.json",
        ],
    ),
]

LIGHT: list[tuple[str, list[str]]] = [GATES[0]]


def perf_steps(argv: list[str]) -> list[tuple[str, list[str]]]:
    """The steps `--perf` appends, SEPARATE from the tier's own steps (P-373).

    `--perf` used to be appended to `selected` before the marker was printed, so
    `--fast --perf` printed `VERIFY_TREE_GATES_OK 11 gate(s)` for ten gates plus one
    perf step: the perf step was counted as a gate. Which steps a tier runs is the
    tier's business; the perf group is the operator's addition, so it is counted --
    and named -- on its own line.
    """

    return list(PERF) if "--perf" in argv else []


def last_line(stdout: str) -> str:
    """The line a verdict is read from: the member's own last word."""

    tail = (stdout or "").strip().splitlines()[-1:]
    return tail[0] if tail else ""


def quick_skips(stdout: str) -> bool:
    """Did this gate skip work *because the quick profile says so*?

    The answer has to come from the gate's OWN decision, on the line it ends with:
    `perf_all.py` appends "(quick profile)" to its "(partial: N step(s) skipped)"
    line only when every skipped step was skipped by the profile (P-286). Reading
    "did any line mention the profile" instead would call a mixed run (3 by design,
    1 because node was missing) a by-design run -- the exact false green this file
    exists to prevent.

    P-285: those skips are by design and must not be read as "work nobody did".
    P-286: that is true about the RUN and false about the TREE -- measured on a real
    run, 13 steps ran and 26 were skipped, 21 of the 26 gating members. `count_unverified`
    is what keeps the second half of that from going unsaid.
    """

    return "(quick profile)" in last_line(stdout)


#: The same marker shape `perf_all.py` recognises (P-321): an ALL-CAPS token ending in
#: _SKIPPED at the start of a line. 22 gate scripts print their own; only the one
#: spelled PERF_MEMBER_SKIPPED used to be understood, so the other 21 skipped into a
#: green verdict.
SKIP_MARKER = re.compile(r"^[A-Z][A-Z0-9_]*_SKIPPED\b", re.MULTILINE)

#: A gate that could not run at all says so on its own line and exits 2 (no node, no
#: artifact). That is not a failure of the tree, and it is not a pass either: the gate
#: did no work. The marker is only honoured with that exit code, so a gate that exits
#: 1 while claiming it stays a plain failure.
NOT_MEASURED_MARKER = re.compile(r"^[A-Z][A-Z0-9_]*_NOT_MEASURED\b", re.MULTILINE)

def classify(
    name: str, returncode: int, stdout: str, timed_out: bool = False
) -> tuple[str, str]:
    """Decide what one finished gate means. Returns (verdict, detail).

    Verdicts: "pass", "fail", "partial".

    The ORDER is load-bearing and was measured (P-286). Staleness used to be checked
    only after the return code had already sent the gate down the failure path, so
    "stale artifact that also exited non-zero" lost the word "stale" entirely. A
    failing gate that ran against an older artifact is two facts, not one, and the
    artifact fact is the one that invalidates the reading.

    P-377 puts the deadline first, for the same reason: a gate that never finished was
    killed mid-sentence, so nothing in its truncated stdout can be read as evidence
    either way. It is not a plain failure -- "it hung" is the fact that invalidates it.
    """

    if timed_out:
        return ("fail", name + ":timeout")
    # 放在失败分支之前：没量到的门没有需要作废的读数，「缺工具」也不是产品失败。
    # 退出码是记号的一部分：2 表示「没量到」，这一行配别的退出码是自相矛盾，仍然
    # 记失败（生产者那道门把「return 2」钉住了）。
    if NOT_MEASURED_MARKER.search(stdout or "") is not None:
        if returncode == 2:
            return ("partial", name + ":not-measured")
        return ("fail", name + ":not-measured-without-code")
    stale = "STALE ARTIFACTS" in stdout
    if returncode != 0:
        return ("fail", name + ":stale-artifact" if stale else name)
    if stale:
        return ("fail", name + ":stale-artifact")
    # The skip summary is near the end, not reliably THE end (a member may print a
    # trailing marker after it), so the last few lines are scanned. What must NOT be
    # widened is `quick_skips`: that one reads the last line only, because that is
    # where perf_all states its decision (see quick_skips' docstring).
    tail = (stdout or "").strip().splitlines()[-4:]
    skipped_work = any("partial:" in line for line in tail) or any(
        "step(s) skipped" in line for line in tail
    )
    if skipped_work and not quick_skips(stdout):
        return ("partial", name)
    # P-321: a gate that printed its own skip marker did no work, whatever its exit
    # code says. Measured 2026-10-28: with pnpm off PATH, `shell_build.py` printed
    # SHELL_BUILD_SKIPPED and exited 0, and this function answered "pass" -- the gate
    # whose whole job is "the shell still compiles" passed having compiled nothing.
    # The docstring above already promised this ("A gate that SKIPPED work did not
    # pass"); only perf_all's summary line was ever consulted, so a gate that skipped
    # without going through perf_all was invisible here. Scanned over the whole stdout,
    # not the tail: the marker is printed where the skip decision is made.
    marker = SKIP_MARKER.search(stdout or "")
    if marker is not None:
        return ("partial", name)
    return ("pass", name)


def failure_detail(stdout: str, limit: int = 6) -> list[str]:
    """The lines a reader needs after a FAILED verdict.

    P-286 measured the gap on itself: pytest exited non-zero and the run printed
    "1 failed, 3963 passed, 9 skipped" -- a count with no name. The detail was in
    `stdout` the whole time; this script printed exactly one line of it and threw the
    rest away. Reproducing which test failed then costs another 16-minute run, which
    is how a red gate teaches people to stop reading it.

    pytest's short summary lines start with "FAILED"; ruff's with the file path; every
    member of this repo ends with a marker. Anything that is not the verdict line and
    looks like a diagnosis is taken, up to `limit`, in order.
    """

    picked: list[str] = []
    for line in (stdout or "").splitlines():
        text = line.strip()
        if not text:
            continue
        if text.startswith(("FAILED", "ERROR", "E   ", "AssertionError")):
            picked.append(text)
            if len(picked) == limit:
                break
    return picked


#: Which marker each tier may print. A dict, not an if-chain, because the if-chain is how
#: three tiers borrowed the full-green words one after another (P-330/P-353/P-370/P-371):
#: every branch defaulted to the full marker, so a tier added later inherited "the tree is
#: green" silently. A lookup cannot default -- an unknown tier raises KeyError instead of
#: claiming the tree is green.
TIER_MARKERS: dict[str, str] = {
    "light": "VERIFY_TREE_LINT_OK {count} gate(s)",
    "gates": "VERIFY_TREE_GATES_OK {count} gate(s)",
    "structure": "VERIFY_TREE_STRUCTURE_OK {count} gate(s)",
    "full": "VERIFY_TREE_OK {count} gate(s)",
}


def verdict_marker(*, count: int, tier: str = "full") -> str:
    """The line that names what this run established (P-330, P-370, P-372).

    Pure on purpose, and pinned by `tests/test_verify_tree_gate.py`: a tier that did
    not run pytest must not print the full-green marker. Making it a lookup in
    `TIER_MARKERS` keeps the guarantee out of "somebody remembers the branch" -- and out
    of "somebody remembers to ADD a branch".

    Measured 2026-10-29: `--light` printed `VERIFY_TREE_OK 1 gate(s)` and `--fast` printed
    `VERIFY_TREE_OK 10 gate(s)`. Both had been written as if-chains whose last line was
    the full marker, so each new tier silently inherited it. Measured twice more, fixed
    twice more, and this is the shape that stops the third time: an unknown tier raises.
    """

    try:
        template = TIER_MARKERS[tier]
    except KeyError:
        raise KeyError(
            f"unknown tier {tier!r}: add it to TIER_MARKERS with a marker that names what"
            " it actually ran. A missing entry must not fall through to the full marker."
        ) from None
    return template.format(count=count)


def verdict_lines(*, tier: str, steps: int, perf_ran: int) -> list[str]:
    """Every line a green run ends with, in order (P-373).

    Pure so the notes can be driven from a test instead of only read off a real run --
    the same reason `classify` and `verdict_marker` are pure.

    `steps` is the TIER's own step count. The `--perf` group is appended by the operator,
    not by the tier, so it is never added into that number: measured 2026-10-30,
    `--fast --perf` printed `VERIFY_TREE_GATES_OK 11 gate(s)` for ten gates plus one perf
    step, and nothing anywhere said the perf group had run. A number that counts a perf
    step as a gate is the same defect as P-286's `VERIFY_TREE_OK 31 gate(s)` over 26
    skipped members: true about the commands, false about what was established.
    """

    lines = [verdict_marker(count=steps, tier=tier)]
    if tier == "gates":
        lines.append(
            f"NOT a full green: the {len(JOURNEYS)} journeys were NOT run -- this"
            " run is the gates half only."
        )
    if tier == "light":
        # P-374: this sentence used to name four things by hand ("pytest, the shell build,
        # the boot/gateway/vault gates and every journey") and carry no number at all, so
        # nothing could go stale and nothing could be checked. The count is derived from
        # the two lists now: add a gate and this line changes by itself.
        skipped = [step for step in GATES if step not in LIGHT]
        lines.append(
            f"NOT a green: this tier runs ruff ONLY -- the other {len(skipped)} gate(s)"
            f" and the {len(JOURNEYS)} journeys were NOT run."
        )
    if tier == "structure":
        # P-374: this one said only what it CHECKED ("lint, docs, the shell build, and the
        # boot/gateway/vault paths") and never said that two gates and all 13 journeys were
        # not run -- the structure tier's marker plus that sentence was the last place a
        # reader could mistake "the structure half passed" for "the tree is green".
        excluded = [step for step in GATES if step[0] in STRUCTURE_EXCLUDED]
        names = ", ".join(name for name, _ in excluded)
        lines.append(
            f"NOT a full green: {len(excluded)} gate(s) ({names}) and the"
            f" {len(JOURNEYS)} journeys were NOT run; lint, docs, the shell build and the"
            " boot/gateway/vault paths were checked."
        )
    if perf_ran:
        lines.append(
            f"plus the perf group: {perf_ran} step(s) -- perf steps are NOT part of the"
            f" {steps} counted above"
        )
    return lines


def count_unverified(report_path: Path, started_at: float) -> tuple[int, int] | None:
    """(skipped, gating) for the perf group of THIS run; `None` when that is not known.

    Measured on a real `--quick` run (P-286): {PASS: 13, SKIP: 26}, and 21 of those 26
    are catalog members with `gates=True` -- the five that do not gate are pure
    measurements (first-token, turn-cost, db-growth, startup, turn-baseline). So the
    honest headline is "31 gate(s) green" *plus* "21 gating members not exercised".

    A report older than this run is not evidence about this run: the stale file from an
    earlier session would have printed a number that was true once. It is ignored.

    P-376: "ignored" used to mean `(0, 0)` -- the same answer as "the report says nothing
    was skipped". main() printed a line only for a non-zero first element, so a `--perf`
    run with no readable report from this run ended on the tier's green marker with no
    line at all, and a reader cannot tell "the perf group skipped nothing" from "nobody
    counted". `None` is the unknown, and it is now printed as unknown.
    """

    try:
        if report_path.stat().st_mtime < started_at:
            return None
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rows = report.get("results") or []
    skipped = [row for row in rows if row.get("status") == "SKIP"]
    gating = [row for row in skipped if row.get("gates")]
    return (len(skipped), len(gating))


#: Gates too slow to belong in the ~100 s structural tier. P-353: `eval_all` joined this
#: set the moment it became a gate (152 s) -- the tier promises ~100 s, and a gate added
#: to GATES must not silently break a promise printed in its own verdict.
STRUCTURE_EXCLUDED = frozenset({"pytest", "eval_all"})


def structure_gates() -> list[tuple[str, list[str]]]:
    """The gates the `--structure` tier runs: everything fast enough to be worth it."""

    return [gate for gate in GATES if gate[0] not in STRUCTURE_EXCLUDED]


def main() -> int:
    """Run the selected gates and say plainly what happened."""

    structure_only = "--structure" in sys.argv
    tier = "full"
    if "--light" in sys.argv:
        selected = list(LIGHT)
        tier = "light"
    elif structure_only:
        # P-330: everything except pytest. Measured 2026-10-28: a full run is
        # ~1374-1791 s and pytest alone is ~95% of it, so the cheap tier is "the
        # structural half" rather than "the gate list minus the journeys" (`--fast`,
        # which still pays for pytest). The four boot/gateway/vault gates added in
        # P-328/P-329 cost ~19 s together -- they were never what made this slow.
        selected = structure_gates()
        tier = "structure"
    elif "--fast" in sys.argv:
        # P-371: `--fast` runs every GATE and no JOURNEY, and it used to print the
        # full-green marker -- the last tier able to say "the tree is green" without
        # checking any of the journeys.
        selected = list(GATES)
        tier = "gates"
    else:
        selected = GATES + JOURNEYS
    # P-373: the tier's own steps are counted BEFORE --perf is appended. The marker names
    # the tier, so a perf step must not be counted -- or named -- as one of its gates.
    tier_steps = len(selected)
    extra_perf = perf_steps(sys.argv)
    selected = list(selected) + extra_perf

    failed: list[str] = []
    partial: list[str] = []
    accepted: list[str] = []  # P-375: skipped work the operator's flag let through
    # P-376: None means "not counted" -- not "counted as zero". The two used to be the
    # same value, so an uncountable perf group printed nothing at all.
    unverified: tuple[int, int] | None = None
    perf_report_expected = False  # the perf step ran green: a report for THIS run was due
    # P-370: the tree never said how long it took, so every claim about its cost was a
    # memory ("~25 min", "this adds ~29 s"). A gate that decides whether a change is
    # affordable has to price itself: the total is printed above the verdict, and each
    # failing gate records its own seconds in the failure log header.
    tree_started = time.perf_counter()
    gate_seconds: list[tuple[str, float]] = []

    for name, argv in selected:
        print(f"== {name}", flush=True)
        started_at = time.time()  # wall clock: count_unverified compares it to an mtime
        gate_started = time.perf_counter()  # monotonic: never mix the two clocks
        # P-377: `run_bounded`, not `subprocess.run`. Two failure modes are gone with it:
        # there is a deadline, and the output goes to a file instead of a pipe (a
        # descendant that inherits the read end can hold `communicate()` open long past
        # the deadline -- measured in `sora/subproc.py`: 120 s for a 120 s grandchild).
        deadline_s = STEP_TIMEOUT_OVERRIDES.get(name, STEP_TIMEOUT_S)
        result = run_bounded(argv, cwd=ROOT, timeout_s=deadline_s)
        gate_seconds.append((name, time.perf_counter() - gate_started))
        stdout = result.stdout or ""
        if result.timed_out:
            print(
                f"   ! no output for {deadline_s}s -- the whole process tree was killed",
                flush=True,
            )
        print("   " + last_line(stdout or result.stderr or ""), flush=True)
        verdict, detail = classify(name, result.returncode, stdout, result.timed_out)
        if verdict == "fail":
            failed.append(detail)
            # P-349: keep the WHOLE output. Measured 2026-10-29: `e2e_inner_space` pass
            # 5/5 on its own and fail 2/5 inside this script, and every time the only
            # evidence left on screen was its final marker -- so the next run could only
            # be repeated blindly. A red gate that cannot be diagnosed is not worth
            # running twice.
            log = FAILURE_DIR / f"{name}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(
                f"gate: {name}\nargv: {argv}\nreturncode: {result.returncode}\n"
                f"timed_out: {result.timed_out}\n"
                f"gate_seconds: {gate_seconds[-1][1]:.1f}\n\n"
                f"--- stdout ---\n{stdout}\n--- stderr ---\n{result.stderr or ''}\n",
                encoding="utf-8",
            )
            print(f"   ! full output: {log}", flush=True)
            for line in failure_detail(stdout):
                print("   ! " + line, flush=True)
        elif verdict == "partial":
            # P-375: this was `verdict == "partial" and "--allow-skips" not in sys.argv`,
            # so the flag did not ACCEPT the skip -- it DROPPED the verdict. Nothing
            # recorded the gate, nothing counted it, and the run ended on the tier's
            # green marker: the only trace of work nobody did was the operator's
            # memory of passing the flag. The perf group has had a named line for this
            # since P-286 ("unverified: ... this run did not exercise them"); the
            # operator's own flag had none.
            (accepted if "--allow-skips" in sys.argv else partial).append(detail)

        # P-375: pulled out of the elif chain, where it was the third rung. With a
        # `--perf` step that came back "partial" and no --allow-skips, the second rung
        # matched and this one was never reached, so the run went red WITHOUT the
        # "N perf step(s) skipped" count -- the one line P-286 moved above the verdict
        # precisely because a red run needs it most.
        if name == "perf_all_quick" and verdict != "fail":
            unverified = count_unverified(REPORT, started_at)
            perf_report_expected = True

    print()
    slowest = sorted(gate_seconds, key=lambda row: row[1], reverse=True)[:5]
    print(
        f"tree time: {time.perf_counter() - tree_started:.1f}s for {len(selected)} step(s);"
        " slowest: " + ", ".join(f"{name} {seconds:.1f}s" for name, seconds in slowest)
    )
    if perf_report_expected and unverified is None:
        # P-376: the same placement rule (P-286). "Not counted" is a fact about this run
        # and belongs above the green, not nowhere. Only printed when the perf step
        # actually came back green: after a FAILED perf step the run is already red and
        # naming the file would be a claim about it that nobody checked.
        print(
            f"unverified: unknown -- {REPORT.name} carries nothing from THIS run, so the"
            " perf group's skipped steps were not counted"
        )
    elif unverified is not None and unverified[0]:
        # P-286: printed BEFORE the verdict, not after. A line under "OK" reads as a
        # footnote; the same line above the verdict reads as a condition of it. And
        # when the run is red (P-286's own run: pytest failed on a timing ratio that
        # passes 5/5 on its own), the footer never printed at all -- the most useful
        # number in the output was conditional on the one thing that was not true.
        gating = unverified[1]
        print(
            f"unverified: {unverified[0]} perf step(s) skipped by the quick profile,"
            f" {gating} of them gating -- this run did not exercise them"
        )
    if accepted:
        # P-375: same placement rule as the line above (P-286) -- above the verdict, so
        # it reads as a condition of the green rather than a footnote under it.
        print(
            f"accepted: {len(accepted)} gate(s) skipped work under --allow-skips"
            f" ({', '.join(accepted)}) -- this run did not exercise them"
        )
    if failed:
        print("VERIFY_TREE_FAIL " + ", ".join(failed))
    if partial:
        print("VERIFY_TREE_PARTIAL " + ", ".join(partial) + " (skipped work is not a pass)")
    if failed or partial:
        return 1
    # P-373: the marker counts the tier's steps, and the perf group -- which the tier did
    # not select -- is named on its own line instead of being folded into that number.
    for line in verdict_lines(tier=tier, steps=tier_steps, perf_ran=len(extra_perf)):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
