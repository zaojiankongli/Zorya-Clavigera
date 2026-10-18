"""Every perf member must be able to FAIL -- or be on an explicit allowlist.

Measured 2026-10-18: `db_growth.py` had no check on its own reading at all. It
printed rows/turn, bytes/turn and a one-year projection, then unconditionally
returned 0. A ten-fold growth regression would have printed a larger number and
the gate would have stayed green.

Finding that required care, because two obvious ways to count checks are both
wrong and give OPPOSITE errors:

* grepping ``^\\s*assert `` misses ``ok = (...)`` + ``return 0 if ok else 1``,
  which is how ``session_stability`` and ``cancel_latency`` gate -- so a grep
  "audit" reports a real gate as absent;
* an AST walk for ``ast.Raise`` misses ``ast.Assert`` entirely -- so an AST
  "audit" reports ``loop_lag`` (4 asserts) and ``startup_time`` (5) as unable to
  fail.

Both mistakes were made in this session and both ended up in a commit message
that had to be amended. This test encodes the correct count so the next reader
does not have to re-derive it.

Note the weaker trap underneath: nearly every script ends with the single line
``raise SystemExit(asyncio.run(main()))``. Counting that as "can fail" is
technically true and practically meaningless -- it is the entry point. A member
that only has it cannot reject a bad *reading*.
"""

from __future__ import annotations

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "core"
SCRIPTS = CORE / "scripts"

#: Members that deliberately cannot fail, each with the reason AND the exit
#: condition -- an exemption without a stated way out is how a gap becomes
#: permanent.
CANNOT_FAIL_BY_DESIGN = {
    "frozen_staleness": (
        "staleness is a local condition; a non-zero exit would fail every"
        " developer who has not re-frozen. perf_all surfaces it as a warning."
    ),
    "first_token": (
        "pure latency breakdown (wait-first vs total). AGENTS.md bans absolute"
        " millisecond assertions because they flake. Exit: pin a same-process"
        " ratio after measuring its variance with a negative control."
    ),
    "turn_cost": (
        "pure latency split (local work vs provider wait). Same ban as"
        " first_token; in offline mode provider wait is ~0, so a ratio here would"
        " be measuring the offline profile, not the product. Exit: define a"
        " provider-configured comparison."
    ),
}

#: The three ways a script can judge its own RESULT (rather than its setup).
#: A precondition assert ("did it start") counts as able-to-fail for the purpose
#: of this gate -- it proves the member is not a pure printer -- but see
#: `test_db_growth_actually_judges_its_reading` for the stricter claim.
def _can_fail(src: str) -> bool:
    """True if this script can end non-zero for a reason of its own.

    ``raise SystemExit(asyncio.run(main()))`` at the bottom does NOT count. Every
    one of these scripts ends with that exact line, so counting it makes the gate
    vacuous -- measured: with it counted, stripping `db_growth`'s budget branch
    left this test GREEN. The trap was written into this module's docstring and
    then implemented anyway; the control caught it.
    """
    tree = ast.parse(src)
    if any(isinstance(n, ast.Assert) for n in ast.walk(tree)):
        return True
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise):
            # Skip the entry-point wrapper; any other raise is a real decision.
            exc = node.exc
            if isinstance(exc, ast.Call) and (
                getattr(exc.func, "id", None) == "SystemExit"
            ):
                continue
            return True
        if isinstance(node, ast.Return) and node.value is not None:
            if isinstance(node.value, ast.Constant):
                if node.value.value not in (0, None):
                    return True
            elif isinstance(node.value, ast.IfExp):
                return True
    return False


def _perf_member_scripts() -> list[Path]:
    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    paths = []
    for spec in DEFAULT_PERFORMANCE_REGISTRY.specs:
        candidate = (SCRIPTS / spec.script).resolve()
        if candidate.is_file() and candidate.suffix == ".py":
            paths.append(candidate)
    return sorted(paths)


def test_the_catalog_is_non_trivial() -> None:
    """Guard the guard: an empty or tiny list would make everything below pass."""
    members = _perf_member_scripts()
    assert len(members) >= 20, f"only found {len(members)} member scripts"


def test_every_member_can_fail_or_is_allowlisted() -> None:
    """The load-bearing assertion.

    A member that only prints cannot protect anything: its green says "the
    script ran", never "the number is sane". Any new such member must be added
    to CANNOT_FAIL_BY_DESIGN with a reason, which makes the decision visible
    instead of silent.
    """
    silent = []
    for path in _perf_member_scripts():
        if path.stem in CANNOT_FAIL_BY_DESIGN:
            continue
        if not _can_fail(path.read_text(encoding="utf-8")):
            silent.append(path.name)
    assert not silent, (
        f"these perf members cannot fail, so their green is meaningless: {silent}."
        " Add a check, or add them to CANNOT_FAIL_BY_DESIGN with a reason."
    )


def test_the_designed_exception_is_real() -> None:
    """The allowlist must not name scripts that do not exist or have moved.

    An allowlist entry for a deleted file would silently widen the exemption to
    whatever lands in that path next.
    """
    names = {p.stem for p in _perf_member_scripts()}
    for stem, reason in CANNOT_FAIL_BY_DESIGN.items():
        assert stem in names, f"{stem} is allowlisted but is not a perf member"
        assert len(reason) > 40, f"{stem} needs a real reason, got: {reason!r}"


def test_db_growth_actually_judges_its_reading() -> None:
    """The stricter claim for the one member that was fixed here.

    `db_growth` must end non-zero on a bad READING, not merely crash on a broken
    environment. Before the budget existed its only `raise` was the entry point
    `raise SystemExit(asyncio.run(main()))`, which a coarse "can fail" count
    reads as protection.
    """
    src = (SCRIPTS / "db_growth.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    # A non-zero constant return invoked for an over-budget reading.
    nonzero_returns = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Return)
        and isinstance(n.value, ast.Constant)
        and n.value.value not in (0, None)
    ]
    assert nonzero_returns, (
        "db_growth has no non-zero return, so an over-budget reading cannot fail it"
    )

    # And it must be driven by the budget comparison, not something unrelated.
    assert "DB_GROWTH_OVER_BUDGET" in src, "the over-budget marker is gone"
    assert "annual > budget" in src, (
        "the check no longer compares the annual projection against the budget"
    )
    # The budget must be a named constant, not a literal buried in the branch.
    assert "MAX_PROJECTED_MIB_50_TURNS_PER_DAY" in src, "the budget constant is gone"


def test_hotpath_ab_enforces_its_exactness_claim(monkeypatch) -> None:
    """`perf_hotpath_ab` must FAIL when its A/B stops being behaviour-preserving.

    The module docstring's load-bearing claim is "statement counts and
    byte-equality are exact". Both checks were computed and only *printed*: a
    rewrite that changed `preprocess_chinese`'s output, or changed which facts
    are eligible, printed `False` and the member still exited 0.

    This drives the failure path directly by monkeypatching the subject
    functions -- `bench_pure_python` looks them up as module globals, so this is
    a real behaviour change, not a source-text assertion. The gate above only
    proves the member *can* fail; this proves it fails for the right reason.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "perf_hotpath_ab_probe", SCRIPTS / "perf_hotpath_ab.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # 1. Unbroken: no exactness failures.
    assert module.bench_pure_python() == []

    # 2. Break byte-equality: the "after" function no longer matches its
    #    predecessor on the sample shapes.
    monkeypatch.setattr(module, "preprocess_chinese", lambda text: "changed")
    failures = module.bench_pure_python()
    assert failures, "a changed byte-equality must be reported as a failure"
    assert any("changed bytes" in f for f in failures), failures
    monkeypatch.undo()

    # 3. Break eligibility: the after-function returns a different verdict.
    monkeypatch.setattr(
        module.R, "_fact_matches_parsed", lambda parsed, scope, fact: "changed"
    )
    failures = module.bench_pure_python()
    assert failures, "changed eligibility verdicts must be reported as a failure"
    assert any("eligibility changed" in f for f in failures), failures
    monkeypatch.undo()

    # 4. And unbroken again, so the arms above are about the change and not about
    #    the function being permanently upset.
    assert module.bench_pure_python() == []
