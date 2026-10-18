"""An encrypted database with no key must fail with a NAME, not a codec traceback.

Measured 2026-10-18 with real boots: after a conversion, a keyless start died inside
the codec with ``file is not a database`` and exit code 1 -- a message that names
neither the cause nor the fix, for a user whose vault is perfectly healthy.

The cause is structural (open_store builds the engine before the vault exists), and
this round did NOT change that. What it changes is the report: the condition is now
a named exception with an explanation, raised before the engine is built, exactly
like PlaintextDatabaseWithKeyError on the opposite side.

These tests pin all three neighbouring states, because a guard that fires in the
wrong place would be worse than the traceback it replaces:
  * encrypted + no key   -> EncryptedDatabaseWithoutKeyError
  * plaintext + no key   -> opens normally (the historical path)
  * encrypted + key      -> opens normally
  * empty file + no key  -> adopted as plaintext, not refused

NOTE on laziness: `create_async_engine` does not touch the file until a connection
is made, so a test that only calls create_engine sees no header. The tests below
issue one statement for that reason -- an earlier version asserted the header right
after create_engine and failed with FileNotFoundError, which was the test's mistake,
not the guard's.
"""

from __future__ import annotations

import pathlib

import pytest

from sora.store import EncryptedDatabaseWithoutKeyError, create_engine, dispose_engine
from sora.store.db import set_db_key_resolver
from sora.store.sqlcipher_driver import driver_available, header_is_plaintext_sqlite

KEY = "encrypted-without-key-test-0123456789"

pytestmark = pytest.mark.skipif(
    not driver_available(),
    reason="sqlcipher3 is an optional extra; encryption cannot be exercised without it",
)


def _make_encrypted(path: pathlib.Path) -> None:
    """Write a real encrypted database at ``path``."""
    import sqlite3

    from sora.store.sqlcipher_driver import convert_plaintext_to_encrypted

    plain = path.parent / "_plain_seed.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(plain))
    con.execute("CREATE TABLE seed (id TEXT PRIMARY KEY)")
    con.execute("INSERT INTO seed (id) VALUES ('x')")
    con.commit()
    con.close()
    convert_plaintext_to_encrypted(plain, path, KEY)
    plain.unlink(missing_ok=True)
    assert not header_is_plaintext_sqlite(path), "precondition: the file is encrypted"


async def _touch(engine, statement: str = "SELECT 1") -> object:
    """Force one round trip so the file actually materialises."""
    from sqlalchemy import text

    async with engine.connect() as conn:
        return (await conn.execute(text(statement))).scalar_one()


@pytest.mark.asyncio
async def test_an_encrypted_database_without_a_key_is_named(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """The refusal must explain itself: a raw "file is not a database" is unactionable."""
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    db = tmp_path / "state.db"
    _make_encrypted(db)

    with pytest.raises(EncryptedDatabaseWithoutKeyError) as excinfo:
        await create_engine(db)

    message = str(excinfo.value)
    assert db.name in message, "the message must name the file"
    assert "encrypted" in message.lower()
    assert "no page key is available" in message, (
        f"the message must name the actual cause: {message}"
    )
    assert "Nothing was modified" in message, (
        "the user needs to know the file was not touched, or they will fear data loss"
    )


@pytest.mark.asyncio
async def test_a_plaintext_database_without_a_key_still_opens(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """Negative control: the guard must not fire on the historical plaintext path.

    Most installs are plaintext and must keep booting. A guard that refused here
    would break every one of them.
    """
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    db = tmp_path / "state.db"

    engine = await create_engine(db)
    try:
        await _touch(engine)
        assert header_is_plaintext_sqlite(db), "a fresh database must be plaintext"
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_encrypted_database_with_a_key_still_opens(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """Negative control: with the key present the guard must not interfere."""
    db = tmp_path / "state.db"
    _make_encrypted(db)
    monkeypatch.setenv("SORA_DB_KEY", KEY)
    set_db_key_resolver(None)

    engine = await create_engine(db)
    try:
        got = await _touch(engine, "SELECT count(*) FROM seed")
        assert got == 1, "the encrypted database must be readable through the key"
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_existing_plaintext_database_without_a_key_still_opens(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """The guard must key on ENCRYPTION, not merely on the file existing.

    Most installs already have a plaintext file on disk at boot. A guard that fired
    on "file exists" would refuse to start every one of them -- a far worse outcome
    than the traceback it replaces. This is the case that separates the two
    conditions, and it was missing from the first version of this file (a mutation
    that removed the encryption check survived because of it).

    Written so the file EXISTS with content before create_engine is called.
    """
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    db = tmp_path / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)

    # Materialise a real plaintext database first, using its own engine.
    seed_engine = await create_engine(db)
    try:
        await _touch(seed_engine)
    finally:
        await dispose_engine(seed_engine)
    assert db.exists() and db.stat().st_size > 0, "precondition: a plaintext file exists"
    assert header_is_plaintext_sqlite(db)

    engine = await create_engine(db)
    try:
        await _touch(engine)
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_an_empty_file_is_not_mistaken_for_an_encrypted_one(
    tmp_path: pathlib.Path, monkeypatch
) -> None:
    """A zero-length file carries nothing: it must be adopted, not refused.

    The guard checks size for this reason -- a fresh install can leave an empty file,
    and refusing it would block the first boot (the same reasoning the plaintext
    guard's zero-length test documents).
    """
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    db = tmp_path / "state.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.write_bytes(b"")

    engine = await create_engine(db)
    try:
        await _touch(engine)
        assert header_is_plaintext_sqlite(db), (
            "the empty file should have become a plaintext database"
        )
    finally:
        await dispose_engine(engine)


def test_the_startup_path_logs_the_condition_before_the_traceback() -> None:
    """The exception is only useful if the operator sees the sentence.

    Its sibling (PlaintextDatabaseWithKeyError) already gets this treatment: log one
    readable line, then re-raise so the exit code stays nonzero. Measured on a real
    keyless boot after a conversion: without the handler the operator got a 26-line
    traceback whose last line was the only clue. This pins the symmetry -- a future
    refactor that drops the except clause would silently take the explanation away.
    """
    import pathlib
    import re

    app = (
        pathlib.Path(__file__).resolve().parents[1]
        / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")

    assert "except EncryptedDatabaseWithoutKeyError:" in app, (
        "open_store must catch the condition to log it"
    )
    # The handler must log AND exit nonzero. It exits WITHOUT a traceback, which is
    # deliberate and measured: the Rust supervisor reports only the last 12 lines of
    # Core's output, so a re-raise put eleven stack frames in front of the
    # explanation and the shell's error banner was mostly frames (6/12 lines). After
    # the clean exit the window is 0/12 stack lines and the sentence is the whole
    # message. A later refactor that turns this back into a bare `raise` would
    # silently undo that.
    block = app.split("except EncryptedDatabaseWithoutKeyError:", 1)[1]
    block = block.split("except ", 1)[0]
    assert "logger.error(" in block, "the handler must say it in the log"
    assert re.search(r"raise SystemExit\(1\)", block), (
        "the handler must exit nonzero (and keep the log line as the last output, "
        "rather than burying it under a traceback)"
    )
    assert "Nothing was modified" in block, (
        "the user must be told their data was not touched"
    )


def test_the_supervisor_tail_is_what_makes_the_clean_exit_matter() -> None:
    """The clean exit is only justified BY the supervisor's tail window.

    Measured 2026-10-18: the Python output for this condition is 27 lines and the
    Rust supervisor reports only the last CORE_TAIL_LINES (=12). With a traceback,
    6 of those 12 lines were stack frames; with the clean exit they are 0.

    This records the dependency so the reasoning is not lost: if the tail ever
    becomes large enough to include a traceback without burying the message, the
    trade-off could be revisited -- and if someone shrinks it drastically, the
    margin shrinks too.
    """
    import pathlib
    import re

    rust = (
        pathlib.Path(__file__).resolve().parents[1]
        / "shell" / "src-tauri" / "src" / "core_process.rs"
    ).read_text(encoding="utf-8")
    match = re.search(r"CORE_TAIL_LINES:\s*usize\s*=\s*(\d+)", rust)
    assert match is not None, "CORE_TAIL_LINES is gone; the tail assumption is stale"
    tail = int(match.group(1))
    assert tail >= 4, (
        f"a {tail}-line tail cannot show the explanation at all; the clean-exit "
        "decision assumed a window that fits the sentence"
    )
    assert tail <= 40, (
        f"a {tail}-line tail is large enough to include stack frames again -- "
        "re-measure before keeping the clean exit (it exists to keep the message "
        "visible, not to hide diagnostics)"
    )


def test_the_message_does_not_prescribe_a_remedy_that_does_not_work() -> None:
    """Measured 2026-10-18: a CONVENIENCE vault cannot rescue this either.

    The message used to say "a privacy vault must be unlocked, and a convenience
    vault unlocks automatically" -- which reads as "unlock it and you are fine".
    Measured with a real convenience vault and a real encrypted database: the boot
    still fails, because the vault is constructed AFTER the engine is built. So the
    promise pointed at an action that changes nothing, which is the same class of
    wrong remedy fixed in the deferred-conversion text earlier.

    The wording now names the limitation instead. This pins that: the misleading
    phrase must not come back, and the message must still tell the user their data
    is intact, which is the part they actually need.
    """
    import pathlib

    app = (
        pathlib.Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    block = app.split("except EncryptedDatabaseWithoutKeyError:", 1)[1].split("except ", 1)[0]

    assert "convenience vault unlocks automatically" not in block, (
        "that remedy does not work: the vault is built after the engine, so even an "
        "auto-unlocking convenience vault is too late"
    )
    assert "known ordering limitation" in block, (
        "the message must name the situation as a known limitation rather than imply "
        f"the user did something wrong: {block[:200]!r}"
    )
    assert "either vault mode" in block, (
        "the message must say BOTH vault modes are affected, so nobody retries with "
        "the other one"
    )
    assert "Nothing was modified" in block, (
        "the user still needs the reassurance that their data was not touched"
    )


def test_the_exception_docstring_records_the_measured_fact() -> None:
    """The docstring is where a future reader learns why the wording changed.

    Without the measurement recorded, the 'either vault mode' phrasing looks like
    over-claiming and is a natural thing to "fix" back to the friendlier, wrong
    version.
    """
    import pathlib

    db = (
        pathlib.Path(__file__).resolve().parents[1]
        / "core" / "src" / "sora" / "store" / "db.py"
    ).read_text(encoding="utf-8")
    docstring = db.split("class EncryptedDatabaseWithoutKeyError", 1)[1].split('"""', 2)[1]

    assert "CONVENIENCE" in docstring, (
        "the docstring must record that a convenience vault was measured too"
    )
    assert "does not rescue it" in docstring or "does not work" in docstring, (
        "the docstring must state that the convenience vault does not help, which is "
        "the fact that justifies the message"
    )
