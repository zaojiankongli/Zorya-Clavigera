"""Pin the structural reason a privacy-vault conversion cannot land at boot.

Measured 2026-10-18 with a REAL double boot: after staging a conversion on a
privacy-vault install, the database stays PLAINTEXT across two starts. The marker
survives, `conversion_pending` stays true, and the deferral is re-recorded each
boot -- the request never lands.

Cause, verified at unit level: `_db_key()` returns a vault-derived key only through
the resolver that `VaultService.__init__` registers, and `app.py` constructs
VaultService AFTER `apply_pending_conversion`. So at the moment the conversion runs
there is no key, and for a sealed privacy vault there never will be.

This is a KNOWN LIMITATION, not a bug I can fix by reordering without care: after
conversion the engine needs the same key, so the vault must be unlocked before
`create_engine` -- which conflicts with privacy mode deliberately staying sealed at
startup (and round 23 measured that a careless reorder bricks existing installs).

The tests below pin (a) the ordering that causes it and (b) that the deferral is
recorded honestly, so the UI can stop promising "next start". If someone does
restructure the boot order, these tests tell them what to re-examine rather than
silently leaving a false promise in the panel.
"""

from __future__ import annotations

import pathlib
import re

APP = pathlib.Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"


def _line_of(source: str, needle: str) -> int:
    idx = source.find(needle)
    assert idx != -1, f"{needle!r} not found in app.py -- did the boot order change?"
    return source.count("\n", 0, idx)


def test_the_vault_is_built_before_the_conversion_and_the_engine() -> None:
    """The ordering that makes a vault-supplied key usable at all.

    This test previously asserted the OPPOSITE (conversion before VaultService), and
    its docstring said: "If this ever flips, the privacy limitation may be solvable --
    re-measure before changing the docs." That is what happened. Measured 2026-10-18
    with a five-case real boot matrix:

      * with the vault built LATER, an encrypted database could not be opened at all,
        even by a convenience vault that unlocks itself via DPAPI -- a machine
        holding the key was locked out of its own data; and
      * a staged conversion never landed (its marker re-deferred on every start).

    With the vault first, both work, and the plaintext cases are unchanged because
    the key is withheld unless the database on disk is actually encrypted (see
    test_the_exposure_rule_has_exactly_one_authority).

    Kept as a test rather than a comment so flipping it back requires deleting an
    explicit statement, not just moving a line.
    """
    source = APP.read_text(encoding="utf-8")
    vault_at = _line_of(source, "vault_service = VaultService(")
    conversion_at = _line_of(source, "apply_pending_conversion(")
    engine_at = _line_of(source, "engine = await create_engine(")
    assert vault_at < conversion_at, (
        "the vault must exist before the conversion, or the conversion has no key to "
        "use when the vault is the only key source"
    )
    assert vault_at < engine_at, (
        "the vault must exist before the engine, or an encrypted database cannot be "
        "opened with the key it derives -- measured lockout"
    )


def test_the_engine_is_built_after_the_conversion_too() -> None:
    """The conversion must precede create_engine: replacing a file under an open
    engine is the failure mode measured in round 56 (it succeeds, then the engine
    can never open the database again)."""
    source = APP.read_text(encoding="utf-8")
    conversion_at = _line_of(source, "apply_pending_conversion(")
    engine_at = _line_of(source, "engine = await create_engine(")
    assert conversion_at < engine_at


def test_the_exposure_rule_has_exactly_one_authority() -> None:
    """Withdrawing the key twice hid a redundant guard from mutation testing.

    Measured 2026-10-18: an earlier version withdrew the vault key both before the
    conversion and again before the engine. A mutation removing the FIRST one
    survived, because the second still guarded the engine -- so the survivor told us
    nothing about whether the rule was load-bearing. Single-sourcing it made each
    half provably necessary (both mutants then died, the second by refusing to start
    a plaintext install).

    One authority keeps that property: a re-added second copy would again mask a
    broken first one.
    """
    source = APP.read_text(encoding="utf-8")
    withdrawals = source.count("set_db_key_resolver(None)")
    assert withdrawals == 1, (
        f"found {withdrawals} calls to set_db_key_resolver(None) in app.py; the vault "
        "exposure rule must have a single authority, or removing one copy silently "
        "leaves another in charge and mutation testing stops telling the truth"
    )
    # And it must sit before the engine, or it cannot affect what the engine sees.
    withdrawal_at = _line_of(source, "set_db_key_resolver(None)")
    engine_at = _line_of(source, "engine = await create_engine(")
    assert withdrawal_at < engine_at


def test_the_deferral_reason_is_specific_about_the_missing_key() -> None:
    """The recorded error must name the cause, not just say "deferred".

    A generic message would leave the operator unable to tell "the vault is sealed
    at startup" (structural, needs a design change) from "the key file is missing"
    (a configuration fix).
    """
    backup = (
        pathlib.Path(__file__).resolve().parents[1]
        / "core" / "src" / "sora" / "store" / "backup.py"
    )
    source = backup.read_text(encoding="utf-8")
    match = re.search(
        r'deferred_result = \{(.*?)\n        \}', source, flags=re.S
    )
    assert match is not None, "the deferred result block is gone; did the flow change?"
    block = match.group(1)
    assert "no database key available at startup" in block, (
        "the deferral must say the key was unavailable AT STARTUP, which is what "
        f"makes it structural for a sealed vault: {block!r}"
    )
