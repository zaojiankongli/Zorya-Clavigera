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
    assert encrypted == ("ENCRYPTED", False), (
        "a sealed privacy vault has no key at startup, so an encrypted database must "
        "REFUSE to start rather than pretend -- measured 2026-10-18; if this changed, "
        f"re-measure and update the docs: {encrypted}"
    )
    staged = matrix.EXPECT.get("privacy / conversion staged")
    assert staged == ("PLAINTEXT", True), (
        "a staged conversion under a sealed vault must defer AND still boot in "
        f"plaintext (the marker must not block the start): {staged}"
    )


def test_the_refused_case_is_the_one_that_expects_no_ready(module_name="privacy") -> None:
    """Negative control for the readiness column.

    If every row expected ready=True, the column would assert nothing. Exactly the
    privacy+encrypted row expects a refusal, and it is the row whose whole point is
    that Core declines.
    """
    spec = importlib.util.spec_from_file_location("_vault_matrix2", SCRIPT)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    not_ready = [label for label, (_s, ready) in module.EXPECT.items() if not ready]
    assert not_ready == ["privacy / already encrypted"], (
        "exactly one case should be expected to refuse; the readiness column is "
        f"otherwise vacuous: {not_ready}"
    )
