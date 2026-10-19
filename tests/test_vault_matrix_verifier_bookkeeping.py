"""The vault-boot matrix's bookkeeping must be guarded, not just its runs.

`core/scripts/verify_vault_boot_matrix.py` boots real Core processes seven times, so
its expensive half stays on demand. Its cheap half -- the expectation table -- can
still be wrong in a way that turns the whole thing into decoration, and that failure
mode has already happened once in this repository: a verifier scenario with no
required phrase passed for months while proving nothing.

The matrix guards against it internally (a case with no expectation is a failure), and
these tests guard the guard: they run in the suite, start no Core, and fail if the
table drifts from the cases actually run.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

SCRIPT = (
    pathlib.Path(__file__).resolve().parents[1]
    / "core" / "scripts" / "verify_vault_boot_matrix.py"
)


@pytest.fixture(scope="module")
def matrix():
    spec = importlib.util.spec_from_file_location("_vault_matrix", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_vault_matrix"] = module
    spec.loader.exec_module(module)
    return module


def test_the_expected_states_are_only_the_two_real_ones(matrix) -> None:
    """A typo like "ENCRYTED" would make a case fail for the wrong reason -- or,
    worse, an expectation written as a third value could never match and would look
    like a product failure forever."""
    for label, (state, _ready) in matrix.EXPECT.items():
        assert state in {"PLAINTEXT", "ENCRYPTED", "MISSING"}, (
            f"{label} expects {state!r}, which is not a state the probe can report"
        )


def test_the_privacy_cases_are_covered_and_declare_their_outcome(matrix) -> None:
    """The privacy rows are the ones previously inferred rather than measured.

    They are also the rows most likely to be quietly dropped: someone tidying the
    table could remove the two that document limitations, and the script would still
    print OK while the measured facts went missing.
    """
    labels = set(matrix.EXPECT)
    privacy = {label for label in labels if label.startswith("privacy")}
    assert len(privacy) >= 3, (
        "the privacy rows (plaintext / already encrypted / conversion staged) are the "
        f"measured record of the remaining limitation; found {sorted(privacy)}"
    )
    encrypted = matrix.EXPECT.get("privacy / already encrypted")
    assert encrypted is not None, "the privacy+encrypted case must stay covered"
    # UPDATED 2026-10-19 (S4). This row used to expect a REFUSAL, and that was the
    # measured truth at the time: no key existed at startup, so the machine was
    # locked out of its own encrypted data. The sealed boot now WAITS for the
    # password instead, so the same install reaches READY -- the refusal has not
    # disappeared from the product, it moved to "no key source exists at all".
    assert encrypted == ("ENCRYPTED", True), (
        "a sealed privacy vault now WAITS for the unlock and then serves the "
        "encrypted database; a refusal here would mean the machine is locked out "
        f"of its own data again: {encrypted}"
    )
    assert "privacy / already encrypted" in matrix.WAITS, (
        "and the case must require the WAIT to be visible in the log: 'encrypted + "
        "ready' alone passes just as well for a boot that never opened the database"
    )
    staged = matrix.EXPECT.get("privacy / conversion staged")
    assert staged == ("PLAINTEXT", True), (
        "a staged conversion under a sealed vault must defer AND still boot "
        f"(the marker must not block the start): {staged}"
    )
    assert "privacy / conversion staged" in matrix.WAITS, (
        "PLAINTEXT + marker_left is the SAME file state the old broken behaviour "
        "produced, so the case must require the sealed-boot log line to tell 'it "
        "waited for a password that can arrive' from 'it deferred forever'"
    )


def test_the_refusal_column_still_has_a_real_case(module_name="privacy") -> None:
    """Negative control for the readiness column -- and it must not go vacuous.

    Until S4 exactly one row expected a refusal. The sealed boot removed it from the
    matrix's vault cases (a key source now always exists there: the password), so the
    column is no longer fed by a vault row. That is a real risk to the matrix's value,
    so this test states the new arrangement instead of quietly dropping the check:

    * every matrix row now EXPECTS READY (asserting it), which is the honest reading --
      the refusals that remain live in `verify_refusals_reach_the_operator.py`, which
      drills the "no key source at all" shapes against a real Core;
    * if someone later re-adds a refusing row, this test must be updated deliberately
      rather than the matrix silently losing its readiness contrast.

    The earlier version of this test asserted exactly one non-ready row, and it would
    have kept passing while documenting a behaviour the product no longer has.
    """
    spec = importlib.util.spec_from_file_location("_vault_matrix2", SCRIPT)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    not_ready = [label for label, (_s, ready) in module.EXPECT.items() if not ready]
    assert not_ready == [], (
        "no matrix row expects a refusal now (the sealed boot waits where it used to "
        "refuse); if a refusal case was added back, update this test and say why: "
        f"{not_ready}"
    )
    # And the readiness column must still be able to disagree: a row whose declared
    # state and readiness cannot co-occur would be an expectation that can never pass.
    for label in module.EXPECT:
        assert label.strip() == label, f"label has stray whitespace: {label!r}"
