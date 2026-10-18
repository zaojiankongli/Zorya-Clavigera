"""Staged plaintext -> encrypted conversion, applied on the next start.

Conversion cannot run while Core is up. Measured 2026-10-18: with an engine that
merely exists (nothing checked out) the swap SUCCEEDS and then that engine is
permanently broken, because create_engine decides plaintext-vs-encrypted when it
is built and never re-reads the header. So the only correct wiring is the
apply_pending_restore shape: record the request, perform it before the engine
opens.

These tests cover that lifecycle: the marker is written only for a real request,
survives when no key is available yet (deferred is not lost), converts when a key
is, and does not fire again afterwards.

skipped when sqlcipher3 is absent (optional extra), rather than passing vacuously.
"""

from __future__ import annotations

import json
import pathlib

import pytest
import pytest_asyncio

from sora.store.backup import (
    PENDING_CONVERSION_FILE,
    apply_pending_conversion,
    stage_conversion,
)
from sora.store.sqlcipher_driver import driver_available, header_is_plaintext_sqlite

pytestmark = pytest.mark.skipif(
    not driver_available(),
    reason="sqlcipher3 is an optional extra; conversion cannot run without it",
)

KEY = "staged-conversion-key-0123"


@pytest_asyncio.fixture
async def paths(tmp_path: pathlib.Path):
    from sora.config import resolve_paths
    from sora.store import apply_migrations, create_engine, dispose_engine

    resolved = resolve_paths(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    resolved.root.mkdir(parents=True, exist_ok=True)
    resolved.backups.mkdir(parents=True, exist_ok=True)
    engine = await create_engine(resolved.db_path)
    await apply_migrations(engine)
    await dispose_engine(engine)
    return resolved


def marker_of(paths) -> pathlib.Path:
    return paths.backups / PENDING_CONVERSION_FILE


def test_the_marker_lives_in_the_backups_dir_not_under_data(tmp_path: pathlib.Path) -> None:
    """Pin WHERE the marker goes, because guessing it wasted a whole boot probe.

    `paths.backups` is a SIBLING of the data directory, not `<data>/backups`:
    resolved <root>/backups vs <root>/data. A boot probe that wrote the marker to
    `<data>/backups` found the app never noticed it -- and for a few minutes that
    looked like the wiring was broken, when in fact the probe was.

    This test asserts the relationship, so anyone writing a marker by hand (an
    operator, a script, a future test) can be told unambiguously where it belongs.
    """
    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    marker = marker_of(paths)

    assert marker.parent == paths.backups
    assert paths.backups != paths.data, (
        "if backups ever moves INSIDE data, the on-disk layout changed and every "
        "hand-written marker path (and this test's documentation) is stale"
    )
    assert paths.data not in marker.parents, (
        f"the marker must NOT sit under {paths.data}; it lives in {paths.backups}"
    )


@pytest.mark.asyncio
async def test_staging_requires_an_explicit_acknowledgement(paths) -> None:
    """A convenience vault's key comes from DPAPI, so "encrypted" is weaker than it sounds.

    The conversion stops casual file reading, not a determined local attacker, and
    saying otherwise would be the reassuring half-truth this line of work exists to
    remove. So staging refuses unless the caller accepts that explicitly.
    """
    result = stage_conversion(paths)

    assert result["staged"] is False, result
    assert result.get("requires_confirmation") is True
    assert "convenience" in str(result["error"]).lower()
    assert not marker_of(paths).exists(), "a refused request must not leave a marker"


@pytest.mark.asyncio
async def test_staging_writes_a_marker_for_a_real_request(paths) -> None:
    result = stage_conversion(paths, confirm_plaintext_expiry=True)

    assert result["staged"] is True
    assert result.get("restart_required") is True, (
        "the caller must be told this happens on the next start, not now"
    )
    marker = marker_of(paths)
    assert marker.exists()
    payload = json.loads(marker.read_text(encoding="utf-8"))
    assert payload["confirm_plaintext_expiry"] is True
    assert "staged_at" in payload


@pytest.mark.asyncio
async def test_staging_refuses_when_the_database_is_already_encrypted(paths) -> None:
    """Otherwise the marker would fire on every start forever, converting nothing."""
    first = apply_pending_conversion(paths, KEY) if marker_of(paths).exists() else None
    assert first is None  # nothing staged yet

    stage_conversion(paths, confirm_plaintext_expiry=True)
    applied = apply_pending_conversion(paths, KEY)
    assert applied is not None and applied["result"]["converted"] is True
    assert not header_is_plaintext_sqlite(paths.db_path)

    again = stage_conversion(paths, confirm_plaintext_expiry=True)
    assert again["staged"] is False
    assert "already encrypted" in str(again["error"])


@pytest.mark.asyncio
async def test_a_staged_request_without_a_key_is_kept_not_lost(paths) -> None:
    """Deferred is not cancelled.

    A sealed privacy vault at startup has no page key yet. Consuming the marker
    there would silently discard a request the user made deliberately, while they
    had been told a restart was all it takes. Same rule apply_pending_restore uses.
    """
    stage_conversion(paths, confirm_plaintext_expiry=True)

    result = apply_pending_conversion(paths, None)

    assert result is not None
    assert result.get("deferred") is True
    assert result["result"]["converted"] is False
    assert marker_of(paths).exists(), "the request must survive until a key exists"
    assert header_is_plaintext_sqlite(paths.db_path), "nothing should have changed"


@pytest.mark.asyncio
async def test_the_staged_conversion_lands_with_a_key_and_keeps_the_tables(paths) -> None:
    """The actual promise: the database becomes encrypted and stays usable.

    Asserting only "converted: True" would pass even if the schema were lost, so
    read the table count back through the key.
    """
    stage_conversion(paths, confirm_plaintext_expiry=True)

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is True, result
    assert not marker_of(paths).exists(), "a completed request must be consumed"
    assert not header_is_plaintext_sqlite(paths.db_path)

    import sqlcipher3

    con = sqlcipher3.connect(str(paths.db_path))
    try:
        con.execute(f"PRAGMA key = '{KEY}'")
        tables = con.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
    finally:
        con.close()
    assert tables > 0, "the converted database must still contain the schema"


@pytest.mark.asyncio
async def test_a_completed_conversion_does_not_fire_again(paths) -> None:
    """A sticky marker would re-run a destructive swap on every start."""
    stage_conversion(paths, confirm_plaintext_expiry=True)
    apply_pending_conversion(paths, KEY)

    second = apply_pending_conversion(paths, KEY)

    assert second is None, f"nothing should be pending after a completed conversion: {second}"
    assert not header_is_plaintext_sqlite(paths.db_path)


@pytest.mark.asyncio
async def test_a_corrupt_marker_does_not_block_the_start(paths) -> None:
    """Boot must survive a damaged marker: this runs before the engine opens.

    An exception here would take down every start with no way for the user to
    recover through the UI, so a bad file is treated as "no request" -- and the
    database is left exactly as it was.

    The MESSAGE is asserted, not just the outcome. Measured 2026-10-18: a corrupt
    marker and a well-formed-but-unacknowledged one both end in converted=False
    with the live file untouched, so an outcome-only assertion cannot tell the two
    branches apart (a mutation that removed the corrupt-marker return survived).
    What distinguishes "this file was unreadable" from "this file did not authorise
    anything" is precisely the diagnostic, so that is what gets pinned.
    """
    marker_of(paths).write_text("{not json", encoding="utf-8")
    before = paths.db_path.read_bytes()

    result = apply_pending_conversion(paths, KEY)

    assert result is not None, "the bad marker should be reported, not silently ignored"
    assert result["result"]["converted"] is False
    assert "unreadable" in str(result["result"]["error"]), (
        "a damaged marker must be reported as unreadable; reporting it as a "
        f"missing acknowledgement sends the reader to the wrong cause: {result}"
    )
    assert paths.db_path.read_bytes() == before, "the live database must be untouched"
    assert header_is_plaintext_sqlite(paths.db_path)
    assert not marker_of(paths).exists(), "a bad marker must be dropped, not retried forever"


@pytest.mark.asyncio
async def test_a_marker_without_the_acknowledgement_is_refused(paths) -> None:
    """Well-formed but unauthorised is a different refusal from a corrupt file.

    Someone (or an older build) can leave a marker that never accepted what
    convenience-mode encryption does not protect. That must not convert, and it
    must say which problem it found.
    """
    marker_of(paths).write_text('{"staged_at": "2026-01-01T00:00:00+00:00"}', encoding="utf-8")
    before = paths.db_path.read_bytes()

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is False
    assert "confirm_plaintext_expiry" in str(result["result"]["error"]), (
        f"the refusal must name the missing authorisation: {result}"
    )
    assert paths.db_path.read_bytes() == before
    assert not marker_of(paths).exists()


@pytest.mark.asyncio
async def test_a_failed_attempt_is_recorded_where_the_shell_can_see_it(paths) -> None:
    """A failure must be visible BEFORE the button is offered again.

    The boot log scrolls away and users never see it. Without a record, a failed
    conversion looks exactly like "I clicked, restarted, nothing happened" -- and
    the button returning with no explanation invites a silent retry loop. The
    outcome file is what vault.status reads.
    """
    from sora.store.backup import (
        CONVERSION_OUTCOME_FILE,
        apply_pending_conversion,
        last_conversion_outcome,
    )

    # An encrypted database makes adopt fail AFTER the export: a genuine
    # mid-attempt failure, not a guard refusal.
    target = paths.data / "state.db.enc-candidate"
    from sora.store.sqlcipher_driver import convert_plaintext_to_encrypted

    stage_conversion_ok = stage_conversion(paths, confirm_plaintext_expiry=True)
    assert stage_conversion_ok["staged"] is True

    # Corrupt the live database's header so conversion fails honestly.
    paths.db_path.write_bytes(b"garbage-header" * 512)
    marker_of(paths).write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}),
        encoding="utf-8",
    )
    _ = target, convert_plaintext_to_encrypted

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is False
    assert result["result"].get("error"), "the failure must carry its reason"
    # The record exists, is readable, and says failed.
    recorded = last_conversion_outcome(paths)
    assert recorded is not None, (
        "the outcome must be recorded on disk; without it the failure is "
        "invisible outside the boot log"
    )
    assert recorded["converted"] is False
    assert recorded.get("error")
    assert "at" in recorded, "the record must say when the attempt happened"
    assert (paths.backups / CONVERSION_OUTCOME_FILE).exists()
    # A real failure must NOT be flagged deferred. The panel treats a deferral as
    # "nothing was attempted yet" and shows that notice INSTEAD of the failure notice
    # (found by rendering: shell/e2e/vault-privacy.e2e.mjs). So a failure mislabelled
    # deferred would be silently hidden behind "已记录，但上次启动时无法完成" -- the user
    # would never learn that their conversion actually broke.
    assert recorded["deferred"] is False, (
        "a conversion that FAILED must be recorded as failed, not as a deferral; "
        f"the panel keys on this to decide which notice to show: {recorded}"
    )


@pytest.mark.asyncio
async def test_a_successful_attempt_is_also_recorded(paths) -> None:
    """The record must discriminate, not only ever say failed.

    A record that always said "failed" would make a successful conversion look
    broken in the UI. Positive control for the failed-case above.
    """
    from sora.store.backup import last_conversion_outcome

    stage_conversion(paths, confirm_plaintext_expiry=True)
    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is True
    recorded = last_conversion_outcome(paths)
    assert recorded is not None
    assert recorded["converted"] is True
    assert recorded.get("error") is None


@pytest.mark.asyncio
async def test_a_crash_after_the_swap_is_not_reported_as_a_failure(paths) -> None:
    """Power lost between the swap and the marker unlink must not read as failure.

    `apply_pending_conversion` does: convert -> adopt (swap) -> unlink marker. A
    crash in that window leaves the database ENCRYPTED with the marker still on
    disk. Re-running the normal path then hits
    convert_plaintext_to_encrypted's own guard ("source is not a plaintext
    database") and reported the whole thing as FAILED -- while the file was
    already encrypted and fully readable (measured 2026-10-18).

    That is misinformation in the dangerous direction: a user following the
    failure message retries a conversion that already succeeded. The retry must
    report the request as satisfied.
    """
    import json

    from sora.store.backup import (
        PENDING_CONVERSION_FILE,
        apply_pending_conversion,
        last_conversion_outcome,
    )
    from sora.store.sqlcipher_driver import convert_plaintext_to_encrypted

    # Recreate the window: swap done, marker never consumed.
    candidate = paths.data / (paths.db_path.name + ".enc-candidate")
    convert_plaintext_to_encrypted(paths.db_path, candidate, KEY)
    candidate.replace(paths.db_path)
    marker = paths.backups / PENDING_CONVERSION_FILE
    marker.write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}),
        encoding="utf-8",
    )
    assert not header_is_plaintext_sqlite(paths.db_path), "precondition: already encrypted"

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is True, (
        "the database IS encrypted, so reporting failure would send the user to "
        f"retry a finished conversion: {result['result']}"
    )
    assert result["result"].get("already_encrypted") is True, (
        "the retry should say it found the work already done, not pretend to redo it"
    )
    assert not marker.exists(), "the marker must be consumed so it stops re-firing"
    # The data must still be intact and readable through the key.
    import sqlcipher3

    con = sqlcipher3.connect(str(paths.db_path))
    try:
        con.execute(f"PRAGMA key = '{KEY}'")
        tables = con.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()[0]
    finally:
        con.close()
    assert tables > 0
    recorded = last_conversion_outcome(paths)
    assert recorded is not None and recorded["converted"] is True


@pytest.mark.asyncio
async def test_a_corrupt_database_is_not_mistaken_for_already_encrypted(paths) -> None:
    """Negative control for the crash-window shortcut.

    "Not plaintext" is also true of a corrupt or foreign file. Calling that
    "already encrypted" would report SUCCESS over a database nobody can open --
    the opposite failure to the false-negative the shortcut fixes. The shortcut
    therefore requires the key to actually read the file; this test keeps that
    requirement from being relaxed into a header-only check.
    """
    import json

    from sora.store.backup import (
        PENDING_CONVERSION_FILE,
        apply_pending_conversion,
        last_conversion_outcome,
    )

    paths.db_path.write_bytes(b"garbage-header" * 512)
    (paths.backups / PENDING_CONVERSION_FILE).write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}),
        encoding="utf-8",
    )

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is False, (
        "an unreadable database must not be reported as a completed conversion: "
        f"{result['result']}"
    )
    assert not result["result"].get("already_encrypted")
    recorded = last_conversion_outcome(paths)
    assert recorded is not None and recorded["converted"] is False


@pytest.mark.asyncio
async def test_a_crash_before_the_swap_retries_cleanly(paths) -> None:
    """Power lost with a candidate on disk but no swap: the retry must succeed.

    A leftover candidate would make convert_plaintext_to_encrypted refuse
    ("refusing to export into an existing file"), so without the sweep the
    conversion would fail on every subsequent start -- a permanent failure for a
    transient crash. This pins that the sweep runs and the retry completes.
    """
    import json

    from sora.store.backup import (
        PENDING_CONVERSION_FILE,
        apply_pending_conversion,
    )
    from sora.store.sqlcipher_driver import convert_plaintext_to_encrypted

    candidate = paths.data / (paths.db_path.name + ".enc-candidate")
    convert_plaintext_to_encrypted(paths.db_path, candidate, KEY)  # crash point
    marker = paths.backups / PENDING_CONVERSION_FILE
    marker.write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}),
        encoding="utf-8",
    )
    assert candidate.exists() and header_is_plaintext_sqlite(paths.db_path)

    result = apply_pending_conversion(paths, KEY)

    assert result is not None
    assert result["result"]["converted"] is True, (
        f"a stale candidate must not block the retry: {result['result']}"
    )
    assert not header_is_plaintext_sqlite(paths.db_path)
    assert not marker.exists()
    assert not candidate.exists(), "the leftover must not survive the successful retry"


@pytest.mark.asyncio
async def test_a_missing_or_corrupt_outcome_file_reads_as_none(paths) -> None:
    """No history yet (or a damaged file) must be "nothing to show", not a crash.

    This runs in the status handler before the engine opens; an exception there
    would be worse than an empty answer.
    """
    from sora.store.backup import CONVERSION_OUTCOME_FILE, last_conversion_outcome

    assert last_conversion_outcome(paths) is None, "no attempts yet"

    (paths.backups / CONVERSION_OUTCOME_FILE).write_text("{not json", encoding="utf-8")
    assert last_conversion_outcome(paths) is None, (
        "a damaged record must read as nothing rather than raising in a status path"
    )


@pytest.mark.asyncio
async def test_a_deferral_is_recorded_as_deferred_not_as_failed(paths) -> None:
    """The shell must be able to tell "still waiting" from "it broke".

    Without a key the conversion is deferred and the marker is kept -- nothing has
    been attempted yet. Recording that as a failure would tell the user their data
    could not be converted, which is not what happened.

    Measured 2026-10-18 with a real double boot: a privacy-vault install defers on
    EVERY start (the vault is constructed after the conversion step in app.py, so
    the page key never exists at that moment). The panel therefore needs this flag
    to stop repeating "next start" indefinitely.
    """
    from sora.store.backup import last_conversion_outcome

    stage_conversion(paths, confirm_plaintext_expiry=True)

    result = apply_pending_conversion(paths, None)  # no key at boot

    assert result is not None
    assert result["deferred"] is True
    assert result["result"]["converted"] is False
    recorded = last_conversion_outcome(paths)
    assert recorded is not None, (
        "the deferral must be recorded; otherwise the UI cannot distinguish "
        "'waiting' from 'never attempted'"
    )
    assert recorded["deferred"] is True, (
        "'deferred' and 'failed' are different answers and must not collapse: "
        f"{recorded}"
    )
    assert recorded["converted"] is False
    assert recorded.get("error"), "the record should say why it is waiting"
    # The request is not lost: the marker is still there for a later attempt.
    assert marker_of(paths).exists()
