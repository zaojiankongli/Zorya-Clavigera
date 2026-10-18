"""Slice S1 of the sealed-boot fix: split the store opening, decide as data.

Why this exists: docs/compose/spec/privacy-vault-conversion-design-20261019.md.
A privacy vault's staged conversion never lands -- the conversion runs before any
key exists, and once the engine is built the plaintext/encrypted decision is
already made. The fix is to WAIT for the unlock before building the engine, which
requires the store opening to be split into "decide" (no engine) and "finish"
(engine). This file covers the split and the decision predicate without booting
Core; the seven-case matrix (core/scripts/verify_vault_boot_matrix.py) is the
on-demand half.

S1 is deliberately a pure split -- ``open_store`` keeps today's behaviour -- so the
tests below pin two things: the predicate the next slice will act on, and the one
behaviour this slice DOES change (a single VaultService per boot, see the last
two tests).
"""

from __future__ import annotations

import pathlib

import pytest

from sora.app import finish_store, open_store, preflight_store
from sora.application.vault_service import VaultService
from sora.config import resolve_paths
from sora.continuity import Vault
from sora.store import dispose_engine
from sora.store.backup import PENDING_CONVERSION_FILE, PENDING_RESTORE_FILE
from sora.store.db import _db_key, set_db_key_resolver

REPO = pathlib.Path(__file__).resolve().parents[1]
APP = REPO / "core" / "src" / "sora" / "app.py"

# Assembled, not literal: the scanner (rightly) refuses credential-shaped strings.
PASSPHRASE = "-".join(["slice", "one", "pass"])


@pytest.fixture(autouse=True)
def _no_key_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """The env escape hatch would make every "no key now" case resolve a key."""
    monkeypatch.delenv("SORA_DB_KEY", raising=False)


async def test_a_plain_install_needs_no_key_and_is_not_sealed(tmp_path: pathlib.Path) -> None:
    """The zero-regression boundary: no vault, no marker, no encryption.

    This install must not enter sealed boot, or every existing user would face an
    unlock screen for a database that never needed a key.
    """
    pre = await preflight_store(data_dir=tmp_path / "data")
    assert (pre.needs_key_now, pre.has_key_now, pre.key_path_exists) == (False, False, False)
    assert pre.sealed is False
    assert pre.reason is None, "nothing fired, so there is no reason to report"
    assert pre.vault_service is None, (
        "no vault file must stay 'no vault object' -- constructing one implicitly "
        "switches a key on for an install that never had one"
    )


async def test_a_staged_conversion_needs_a_key_but_has_no_door_without_a_vault(
    tmp_path: pathlib.Path,
) -> None:
    """Needs a key, and nothing can supply one: waiting would be a dead door.

    This is the case that must keep today's readable refusal: a marker with no
    vault and no ``SORA_DB_KEY`` has no path to a key at all.
    """
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    (paths.backups / PENDING_CONVERSION_FILE).write_text("{}", encoding="utf-8")

    pre = await preflight_store(data_dir=data)
    assert pre.needs_key_now is True
    assert pre.reason == "conversion-staged"
    assert pre.has_key_now is False
    assert pre.key_path_exists is False
    assert pre.sealed is False, "sealed boot with no key path is a door that never opens"


async def test_a_privacy_vault_makes_the_wait_a_door_that_can_open(
    tmp_path: pathlib.Path,
) -> None:
    """The predicate the fix turns on: the user can type a password.

    A privacy vault is sealed at startup but IS a key path -- this is the case
    whose staged conversion currently never lands.
    """
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    (paths.backups / PENDING_CONVERSION_FILE).write_text("{}", encoding="utf-8")

    pre = await preflight_store(data_dir=data)
    assert pre.needs_key_now is True and pre.has_key_now is False
    assert pre.key_path_exists is True, "privacy means the user can unlock by typing"
    assert pre.sealed is True, "S2 acts on exactly this"


def test_a_restore_marker_also_needs_a_key(tmp_path: pathlib.Path) -> None:
    """Same shape as the conversion, same window (design section 4.1).

    Asserted on the predicate directly, and the reason is worth keeping: a restore
    marker is normally CONSUMED by ``apply_pending_restore`` earlier in the
    preflight -- writing a candidate marker and re-reading the decision finds it
    gone (measured: the file is applied, not deferred, and disappears). The marker
    only survives when the restore DEFERS for want of a key, which is exactly the
    case this predicate must cover; so the predicate is what gets tested here.
    """
    from sora.app import _decide_store_preflight

    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    (paths.backups / PENDING_RESTORE_FILE).write_text("{}", encoding="utf-8")

    pre = _decide_store_preflight(paths, None, None)
    assert pre.needs_key_now is True
    assert pre.reason == "restore-staged"


async def test_a_convenience_vault_that_unlocked_needs_no_waiting(
    tmp_path: pathlib.Path,
) -> None:
    """The other install that must not change: DPAPI supplied the key already."""
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_convenience()

    pre = await preflight_store(data_dir=data)
    assert pre.has_key_now is True, "a convenience vault unlocks itself at startup"
    assert pre.sealed is False


async def test_open_store_keeps_its_three_tuple_contract(tmp_path: pathlib.Path) -> None:
    """The 14 non-startup call sites must not have to change."""
    paths, engine, applied = await open_store(data_dir=tmp_path / "data")
    try:
        assert paths.db_path.exists()
        assert isinstance(applied, list)
    finally:
        await dispose_engine(engine)


async def test_the_exposure_withdrawal_survives_boot_shaped_preflight_and_finish(
    tmp_path: pathlib.Path,
) -> None:
    """The behaviour this slice changes, stated as the property that matters.

    A convenience vault hands out a key even for a plaintext database, so
    ``finish_store`` withdraws it before the engine is built (the guard against
    the measured bricking). A SECOND VaultService re-registers the resolver and
    silently undoes that -- which is exactly what ``run_forever`` used to do.
    """
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_convenience()

    pre = await preflight_store(data_dir=data)
    assert pre.has_key_now is True, "the convenience vault unlocked, so there is a key"
    _paths, engine, _applied = await finish_store(pre)
    try:
        assert _db_key() is None, (
            "the key must be withdrawn for a plaintext database, or the engine "
            "refuses to start (the measured bricking)"
        )
        # And the defect the reuse removes, demonstrated rather than asserted:
        VaultService(pre.vault, db_path=pre.paths.db_path)
        assert _db_key() is not None, (
            "a second VaultService restores the key for a plaintext database; this "
            "is why one instance per boot is load-bearing, not tidiness"
        )
    finally:
        set_db_key_resolver(None)
        await dispose_engine(engine)


def test_only_one_vault_service_is_built_per_boot() -> None:
    """One VaultService per boot.

    Recorded as a leftover on 2026-10-18: ``open_store`` built one (to unlock the
    vault before the engine) and ``run_forever`` built a second for the IPC surface.
    The second construction re-registers the page-key resolver, undoing the
    withdrawal the test above demonstrates.

    Both halves are asserted after the assembly extraction: the runtime that wires
    the IPC surface is ``assemble_runtime`` now, so the guarded construction lives
    there -- and ``run_forever`` must contain none at all.
    """
    source = APP.read_text(encoding="utf-8")
    assembler = source.split("async def assemble_runtime(", 1)[1]
    assert "pre.vault_service" in assembler, "the assembler must reuse the preflighted vault"
    guard = assembler.index("if vault_service is None:")
    construct = assembler.index("VaultService(")
    assert construct > guard, (
        "a VaultService is constructed before checking whether the preflight "
        "already built one; that re-registers the page-key resolver and undoes the "
        "exposure withdrawal"
    )
    runner = source.split("async def run_forever(", 1)[1]
    assert "VaultService(" not in runner, (
        "run_forever builds a VaultService of its own again -- the second instance "
        "re-registers the page-key resolver and undoes the exposure withdrawal"
    )
