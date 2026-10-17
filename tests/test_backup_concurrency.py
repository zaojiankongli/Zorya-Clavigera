"""Backups running in a worker thread must stay consistent with concurrent writes.

Moving backup.create to asyncio.to_thread (round 22) removed the event-loop stall,
but it also removed an implicit guarantee: previously the synchronous call blocked the
loop, so no database write could interleave with the copy. Now aiosqlite writes proceed
concurrently with the SQLite backup API.

SQLite's backup API takes a read lock and the live database is in WAL mode, so this
should be safe. These tests check that it is, rather than assuming it: they run
backups while a conversation turn is writing, and assert there are no lock errors and
that every produced backup is a complete, readable database.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import create_backup, verify_backup


class Chatty:
    """Streams enough deltas that writes overlap with a backup."""

    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        for i in range(30):
            await asyncio.sleep(0.002)
            yield ModelChunk(text=f"片段{i}。", done=False)
        yield ModelChunk(text="", done=True)


@pytest_asyncio.fixture
async def busy_core(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    store = ConversationStore(engine)
    controller = RunController(
        store,
        Chatty(),
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=CognitionStore(engine),
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
    )
    cid = await store.create_conversation()
    yield paths, engine, store, controller, cid
    await dispose_engine(engine)


async def _run_turn(store: ConversationStore, controller: RunController, cid: str, n: int) -> None:
    result = await controller.send(conversation_id=cid, text=f"第 {n} 轮")
    run_id = result["run_id"]
    while True:
        run = await store.get_run(run_id)
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            return
        await asyncio.sleep(0.001)


async def test_backups_during_writes_are_consistent_and_error_free(busy_core) -> None:
    paths, _engine, store, controller, cid = busy_core
    errors: list[str] = []
    verified = 0
    created = 0

    async def do_backups() -> None:
        nonlocal verified, created
        for _ in range(6):
            try:
                result = await asyncio.to_thread(create_backup, paths)
                created += 1
                check = await asyncio.to_thread(verify_backup, paths, result["backup_id"])
                if check.get("ok"):
                    verified += 1
                else:
                    errors.append(f"verify failed: {check}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
            await asyncio.sleep(0.005)

    async def do_turns() -> None:
        for i in range(4):
            await _run_turn(store, controller, cid, i)

    await asyncio.gather(do_backups(), do_turns())

    assert created >= 1, "no backup was produced"
    assert errors == [], errors
    assert verified == created, f"{verified} of {created} backups verified"

    # Every backup must be a readable, complete SQLite database. ``complete``
    # means schema + integrity, NOT "contains messages": ``create_backup`` runs
    # in a worker thread in parallel with the turns, so a backup can legitimately
    # finish before the first turn commits anything -- its ``messages`` table is
    # then honestly empty (measured: 97 tables, PRAGMA integrity_check = ok,
    # verify ok, 0 rows), and asserting >0 on every file made this test fail
    # about half the time. That a backup taken *after* the writes holds them is
    # asserted deterministically below instead, which is the stronger claim.
    #
    # ``has_messages`` keeps the schema half of the old claim: a backup whose
    # sqlite_master has tables but no ``messages`` table at all would previously
    # have failed on the SELECT, and must still fail. It is a schema assertion,
    # so it holds no matter which turn the snapshot caught.
    for db_file in sorted(paths.backups.glob("state-*.db")):
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            has_messages = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master"
                " WHERE type='table' AND name='messages'"
            ).fetchone()[0]
        finally:
            conn.close()
        assert integrity == "ok", f"{db_file.name}: integrity {integrity}"
        assert int(has_messages) == 1, f"{db_file.name}: no messages table"

    # Deterministic counterweight: once the turns are done, a backup must hold
    # their committed rows. This is the property the parallel section above was
    # really trying to prove, and it does not depend on thread timing.
    final = await asyncio.to_thread(create_backup, paths)
    final_check = await asyncio.to_thread(verify_backup, paths, final["backup_id"])
    assert final_check.get("ok"), final_check
    final_name = final["database_path"].split("\\")[-1].split("/")[-1]
    conn = sqlite3.connect(f"file:{(paths.backups / final_name).as_posix()}?mode=ro", uri=True)
    try:
        final_count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    finally:
        conn.close()
    assert int(final_count) > 0, "a backup taken after the turns must hold their rows"


async def test_a_backup_taken_while_idle_holds_all_committed_rows(busy_core) -> None:
    """A quiescent backup must contain everything committed before it started."""
    paths, engine, _store, _controller, _cid = busy_core
    async with engine.begin() as conn:
        for i in range(200):
            await conn.execute(
                text(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at,"
                    " status, seq, memory_revision) VALUES (:id,'c','user','x',:ts,"
                    "'complete',0,0)"
                ),
                {"id": f"m{i}", "ts": "2026-09-22T00:00:00+00:00"},
            )
    result = await asyncio.to_thread(create_backup, paths)
    conn = sqlite3.connect(
        f"file:{(paths.backups / result['database_path'].split(chr(92))[-1]).as_posix()}?mode=ro",
        uri=True,
    )
    try:
        count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    finally:
        conn.close()
    assert int(count) == 200
