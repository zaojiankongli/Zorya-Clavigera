"""The vault status must tell the truth about the DATABASE, not just the vault.

Measured 2026-10-17: with a privacy vault created and unlocked, the status
payload reported state="unlocked", mode="privacy" -- and state.db still began
with the plaintext SQLite header. Cause: the engine is built at app.py:216 while
the vault is constructed at :287 and unlocked at :292, so no key exists when
create_engine asks, and nothing converts an existing database afterwards.

That is a reassuring half-truth. "已解锁 / 隐私锁定" says nothing about whether the
data on disk is readable, and locking the vault does not make a plaintext file
unreadable.

These tests pin the reporting, NOT a conversion. Converting an existing plaintext
database is a product decision -- round 23 measured that a naive reorder bricks
installs with "file is not a database" -- so the honest, low-risk step is to make
the real state visible.
"""

from __future__ import annotations

import pathlib

import pytest
import pytest_asyncio

from sora.application.vault_service import VaultService
from sora.continuity.vault import Vault
from sora.scratch import pin_scratch_root
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture(autouse=True)
async def _no_resolver_leak():
    """Keep the process-global resolver from leaking between tests.

    VaultService.__init__ registers a page-key resolver in a module-level list
    that outlives the object. Without cleanup, a service built by one test kept
    handing its (still-unlocked) vault's DEK to the NEXT test's create_engine,
    which then wrote an encrypted database where a plaintext one was expected --
    so this test file passed alone and failed in the suite. Clearing on both
    sides makes each test independent of ordering.
    """
    from sora.store.db import set_db_key_resolver

    set_db_key_resolver(None)
    yield
    set_db_key_resolver(None)


@pytest_asyncio.fixture
async def booted(tmp_path: pathlib.Path):
    """An install booted the way the app does: engine first, vault second."""
    pin_scratch_root()
    db_path = tmp_path / "data" / "state.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    vault_path = tmp_path / "config" / "vault.json"
    vault_path.parent.mkdir(parents=True, exist_ok=True)

    engine = await create_engine(db_path)
    await apply_migrations(engine)
    yield db_path, vault_path, engine
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_a_plaintext_database_is_reported_as_not_encrypted(booted) -> None:
    """The exact misleading combination, reported honestly.

    A privacy vault that is unlocked, over a database that is still plaintext,
    must report db_encrypted=False. Without this, the payload's "unlocked" was
    the only thing a user could see.
    """
    db_path, vault_path, _engine = booted
    vault = Vault(vault_path)
    vault.create_privacy("correct horse battery staple")
    service = VaultService(vault, db_path=db_path)

    status = await service.startup_unlock()
    status = await service.unlock(password="correct horse battery staple")

    assert status.state == "unlocked", "precondition: the vault really is unlocked"
    assert status.mode == "privacy"
    assert status.db_encrypted is False, (
        "the database is plaintext, so the status must say so; reporting only "
        "'unlocked' lets the user believe the data is protected"
    )
    payload = status.to_payload()
    assert payload["db_encrypted"] is False
    # The file really is plaintext -- assert the witness, not just the claim.
    assert db_path.read_bytes()[:15] == b"SQLite format 3"


@pytest.mark.asyncio
async def test_an_unknown_encryption_state_is_not_reported_as_safe(booted) -> None:
    """No path wired in -> None ("cannot tell"), never a reassuring False/True.

    Every existing caller constructs VaultService(vault) without a db_path, so
    this is the common case and it must not silently claim an answer.
    """
    _db_path, vault_path, _engine = booted
    vault = Vault(vault_path)
    vault.create_privacy("correct horse battery staple")
    service = VaultService(vault)  # no db_path

    status = await service.unlock(password="correct horse battery staple")
    assert status.state == "unlocked"
    assert status.db_encrypted is None, (
        "without a database path the answer is unknown; returning False would "
        "cry wolf and returning True would be actively dishonest"
    )


@pytest.mark.asyncio
async def test_both_vault_modes_report_the_same_plaintext_database(
    tmp_path: pathlib.Path,
) -> None:
    """The plaintext database is NOT privacy-specific -- convenience has it too.

    An earlier draft of this work described the plaintext database as "a privacy
    vault problem". Reviewing the e2e screenshot corrected that: the rendered
    panel showed 模式=便捷（本机账户） alongside 数据库=未加密, i.e. the ORDINARY
    install. Measuring both modes gives the same answer for each:

        convenience -> db_encrypted False, header PLAINTEXT
        privacy     -> db_encrypted False, header PLAINTEXT

    This matters for how the gap is described, not for the fix: the warning fires
    on the default install, so calling it a privacy edge case would understate
    how often a user sees it. The docstring on VaultStatus.db_encrypted says the
    same, and the spec's known-gap list already records "普通 SQLite 与备份库仍明文".

    Pinned as a test so the framing cannot quietly regress into "privacy only".
    """
    from sora.application.vault_service import VaultService
    from sora.continuity.vault import Vault
    from sora.scratch import pin_scratch_root
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.db import set_db_key_resolver

    results: dict[str, tuple[bool | None, str]] = {}
    for mode in ("convenience", "privacy"):
        set_db_key_resolver(None)
        base = tmp_path / mode
        db_path = base / "data" / "state.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        vault_path = base / "config" / "vault.json"
        vault_path.parent.mkdir(parents=True, exist_ok=True)

        pin_scratch_root()
        engine = await create_engine(db_path)
        await apply_migrations(engine)

        vault = Vault(vault_path)
        if mode == "privacy":
            vault.create_privacy("correct horse battery staple")
        else:
            vault.create_convenience()

        service = VaultService(vault, db_path=db_path)
        await service.startup_unlock()
        status = service.status()
        header = (
            "PLAINTEXT"
            if db_path.read_bytes()[:15] == b"SQLite format 3"
            else "ENCRYPTED"
        )
        results[mode] = (status.db_encrypted, header)
        service.close()
        await dispose_engine(engine)

    assert results["convenience"] == (False, "PLAINTEXT"), (
        "the DEFAULT install must report a plaintext database; if this ever "
        f"changes, the warning's reach shrinks: {results}"
    )
    assert results["privacy"] == (False, "PLAINTEXT"), (
        f"privacy mode reports plaintext too: {results}"
    )
    # Both modes agree -- the point of this test.
    assert (
        results["convenience"] == results["privacy"]
    ), f"the two modes differ, so 'privacy-only' framing might be right after all: {results}"


@pytest.mark.asyncio
async def test_a_missing_vault_still_reports_the_database_state(booted) -> None:
    """The db fact is independent of the vault, so it survives "no vault".

    The missing-vault early return is a separate branch; it must not drop the
    field (a missing vault over a plaintext database is still worth saying).
    """
    db_path, vault_path, _engine = booted
    service = VaultService(Vault(vault_path), db_path=db_path)
    status = service.status()
    assert status.exists is False
    assert status.state == "missing"
    assert status.db_encrypted is False, "the database is plaintext regardless"


@pytest.mark.asyncio
async def test_the_encrypted_case_reports_true(booted) -> None:
    """Positive control: the check must be able to say True.

    Without this, a predicate that always returns False would pass the tests
    above while being useless. An encrypted file is the case that proves the
    check discriminates rather than defaulting to one answer.
    """
    db_path, vault_path, engine = booted
    await dispose_engine(engine)

    # Replace the plaintext file with a non-SQLite header: encrypted databases
    # do not begin with the plaintext magic. This isolates the reporting logic
    # from whether sqlcipher3 happens to be installed on this machine.
    db_path.write_bytes(b"\x00\x01\x02encrypted-looking-header\x00" * 4)

    service = VaultService(Vault(vault_path), db_path=db_path)
    status = service.status()
    assert status.db_encrypted is True, (
        "a file without the plaintext header must report True; otherwise the "
        "check is stuck on one answer and the plaintext tests prove nothing"
    )
