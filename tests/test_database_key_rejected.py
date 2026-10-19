"""U9: a configured page key that does not open the file is a NAMED refusal.

11.6 has two page-key sources since the sealed-boot work: the vault resolver
(sora.store.db.set_db_key_resolver, registered by VaultService) and the documented
SORA_DB_KEY override. _db_key() returns the resolver key first and only then the
environment variable -- i.e. the vault wins -- and until this slice nothing said so
anywhere. probe_key_source_conflict.py measured the two shapes that mattered:

* both sources present and different -> the vault key is used, the environment key
  is ignored with no log line at all;
* a key that does not open the file  -> 36 stack frames from a worker thread ending
  in "file is not a database", naming neither the cause nor which source supplied
  the key.

The second shape is reachable by following the docs (convert with SORA_DB_KEY, later
create a convenience vault, restart). The two sibling conditions already refuse with
a sentence, so this one does too: verify_page_key() costs one page read at
engine-build time and create_engine raises DatabaseKeyRejectedError, which app.py
logs and exits from WITHOUT a traceback.

No SQL strings and no credential-shaped literals (Mimosa gate).
"""

from __future__ import annotations

import pathlib

import pytest
import pytest_asyncio

from sora.store import (
    DatabaseKeyRejectedError,
    apply_migrations,
    create_engine,
    dispose_engine,
)
from sora.store.db import set_db_key_resolver
from sora.store.sqlcipher_driver import (
    driver_available,
    verify_page_key,
    wrong_key_is_rejected,
)

pytestmark = pytest.mark.skipif(
    not driver_available(), reason="sqlcipher3 driver not installed"
)

APP = pathlib.Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"

GOOD_KEY = "-".join(["database", "key", "rejected", "good"])
WRONG_KEY = "-".join(["database", "key", "rejected", "wrong"])


@pytest_asyncio.fixture
async def encrypted_db(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> pathlib.Path:
    """A real encrypted database, created through the env-key path."""
    path = tmp_path / "state.db"
    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    return path


def test_verify_page_key_distinguishes_the_two_keys(encrypted_db: pathlib.Path) -> None:
    """The helper is the whole mechanism: one read, no writes, binary answer."""
    assert verify_page_key(encrypted_db, GOOD_KEY) is True
    assert verify_page_key(encrypted_db, WRONG_KEY) is False
    assert wrong_key_is_rejected(encrypted_db, WRONG_KEY) is True
    assert wrong_key_is_rejected(encrypted_db, GOOD_KEY) is False


async def test_a_wrong_key_is_refused_before_the_engine_is_built(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal must appear at create_engine, not from a worker thread later.

    Measured before this slice: the failure arrived on the first statement, so a
    caller that only builds the engine saw no error at all -- the traceback then
    surfaced two layers away from the key that caused it.
    """
    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    with pytest.raises(DatabaseKeyRejectedError):
        await create_engine(encrypted_db)


async def test_the_refusal_names_both_key_sources_and_the_remedy(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A user who cannot tell which source was used cannot act on the refusal."""
    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    with pytest.raises(DatabaseKeyRejectedError) as caught:
        await create_engine(encrypted_db)
    message = str(caught.value)
    assert "encrypted" in message, "must name the actual condition"
    assert "SORA_DB_KEY" in message, "must name the environment override"
    assert "none of the configured page keys" in message, (
        "the refusal now says that NO configured key opens the file -- which is the "
        "fact after the P-16 decision (the one that opens it wins)"
    )
    assert "Nothing was modified" in message, "must say the data is intact"
    assert "damaged" in message, (
        "a wrong key and a damaged page 1 are indistinguishable at this layer, "
        "so claiming certainty would be false"
    )


async def test_the_refusal_does_not_touch_the_file(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refusing must leave the database byte-identical."""
    before = encrypted_db.read_bytes()
    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    with pytest.raises(DatabaseKeyRejectedError):
        await create_engine(encrypted_db)
    assert encrypted_db.read_bytes() == before


async def test_the_right_key_is_unaffected(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Negative control: a good key still opens, so the check is not a behaviour change."""
    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    engine = await create_engine(encrypted_db)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)


def test_the_vault_key_keeps_precedence_over_the_environment(
    encrypted_db: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The ORDER of the candidates is unchanged; only its silence was the defect.

    Which source is PREFERRED is still vault-then-env (the order in which they are
    consulted). The P-16 decision (2026-07-20) changed the other half: which source
    is USED is decided by the file (the key that opens it wins) -- see
    test_the_key_that_actually_opens_the_file_wins below.
    """
    from sora.store import db as store_db

    monkeypatch.setattr(store_db, "_ENV_KEY_SHADOWED_WARNED", False)
    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    set_db_key_resolver(lambda: GOOD_KEY)
    try:
        with caplog.at_level("WARNING"):
            assert store_db._db_key() == GOOD_KEY
            assert store_db._db_key() == GOOD_KEY  # second call must not re-warn
    finally:
        set_db_key_resolver(None)
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1, f"expected exactly one warning, got {len(warnings)}"
    text = warnings[0].getMessage()
    assert "SORA_DB_KEY" in text and "ignored" in text
    assert "precedence" in text, "the message must state which source won"


async def test_the_key_that_actually_opens_the_file_wins(
    encrypted_db: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """P-16 decision (2026-07-20): the key that OPENS the file wins.

    The old rule was "the vault wins", and the ordinary sequence -- convert with
    SORA_DB_KEY, later create a convenience vault, restart -- turned into a refusal
    to start, with the reason two layers away from the cause. A preference is not a
    fact about the file; the file is.

    Here the database was encrypted with SORA_DB_KEY and the vault holds a
    different key, so the engine must come up on the environment key.
    """
    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    set_db_key_resolver(lambda: WRONG_KEY)
    try:
        with caplog.at_level("WARNING"):
            engine = await create_engine(encrypted_db)
            try:
                await apply_migrations(engine)
            finally:
                await dispose_engine(engine)
    finally:
        set_db_key_resolver(None)
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert any("does not open" in w.getMessage() for w in warnings), (
        "the losing source must be named, or the user cannot tell which key is in use"
    )
    assert any("does not protect it" in w.getMessage() for w in warnings), (
        "the consequence must be said: the vault does not hold this database"
    )


async def test_the_conflict_is_only_resolved_when_a_key_really_opens_the_file(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither key opening it is still a refusal -- the fallback is not a bypass."""
    monkeypatch.setenv("SORA_DB_KEY", WRONG_KEY)
    set_db_key_resolver(lambda: "-".join(["database", "key", "rejected", "also", "wrong"]))
    try:
        with pytest.raises(DatabaseKeyRejectedError) as caught:
            await create_engine(encrypted_db)
    finally:
        set_db_key_resolver(None)
    message = str(caught.value)
    assert "SORA_DB_KEY" in message, "both configured sources must be named"
    assert "vault" in message, "both configured sources must be named"


async def test_the_source_that_opened_the_file_is_recorded(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Which key holds the database has to be knowable, not guessable.

    P-16 (2026-07-20): a database opened with the ENVIRONMENT key is not held by
    the vault, and the surface has to be able to say so -- "已加密" is true and
    "保险库握着它" is a claim the file does not support.
    """
    from sora.store.db import db_key_source, set_db_key_resolver

    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    set_db_key_resolver(lambda: WRONG_KEY)
    try:
        engine = await create_engine(encrypted_db)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)
        assert db_key_source() == "env", (
            "the environment key opened the file, so that is who holds it"
        )
    finally:
        set_db_key_resolver(None)


async def test_the_vault_source_is_recorded_when_the_vault_wins(
    encrypted_db: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sora.store.db import db_key_source, set_db_key_resolver

    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    set_db_key_resolver(lambda: GOOD_KEY)
    try:
        engine = await create_engine(encrypted_db)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)
        assert db_key_source() == "vault"
    finally:
        set_db_key_resolver(None)


async def test_a_plaintext_database_has_no_key_source(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No key means nothing to attribute -- the field is null, not "vault"."""
    from sora.store.db import db_key_source, set_db_key_resolver

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    path = tmp_path / "plain.db"
    engine = await create_engine(path)
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)
    assert db_key_source() is None


def test_identical_sources_do_not_warn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """No warning noise when the two sources agree -- that is the normal case."""
    from sora.store import db as store_db

    monkeypatch.setattr(store_db, "_ENV_KEY_SHADOWED_WARNED", False)
    monkeypatch.setenv("SORA_DB_KEY", GOOD_KEY)
    set_db_key_resolver(lambda: GOOD_KEY)
    try:
        with caplog.at_level("WARNING"):
            assert store_db._db_key() == GOOD_KEY
    finally:
        set_db_key_resolver(None)
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_app_exits_without_a_traceback() -> None:
    """The shell sees the last 12 lines of output; the sentence has to be there.

    Same reasoning as the sibling refusals (see
    tests/test_startup_refusals_reach_the_operator.py): a bare raise fills the
    window with frames and pushes the explanation out of it.
    """
    source = APP.read_text(encoding="utf-8")
    assert "except DatabaseKeyRejectedError:" in source
    block = source.split("except DatabaseKeyRejectedError:", 1)[1].split("\n    try:", 1)[0]
    assert "logger.error(" in block
    assert "vault" in block and "SORA_DB_KEY" in block
    assert "raise SystemExit(1) from None" in block
