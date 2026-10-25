"""历史消息要有位置（P-195）。

`messages.seq` 一直是个**默认 0 且没人设置**的列：P-194 跑了真浏览器才发现，
于是「看更早的」永远找不到页、

「看上下文」也定位不到命中行的邻居。插入侧已经修好
（新消息取 `MAX(seq)+1`），但**老数据仍然是 0**。

这一片补一次**回填迁移** `0059_message_seq`：把每个对话里 `seq = 0` 的行
按写入顺序（`created_at`、`rowid`）重新编号；
重新编号；**已经有正数 `seq` 的行不动**，所以已经跑过插入侧修复的库保留现状。
"""

from __future__ import annotations

from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import MESSAGE_SEQ_MIGRATION_ID


async def _legacy_db(tmp_path):
    """A database that looks like one written BEFORE the insert-side fix."""

    engine = await create_engine(tmp_path / "legacy.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    first = await store.create_conversation(title="第一段")
    second = await store.create_conversation(title="第二段")
    rows = [
        (first, "user", "要换盆了", "2026-10-20T09:00:00+00:00"),
        (first, "assistant", "周末一起弄", "2026-10-20T09:00:01+00:00"),
        (first, "user", "好", "2026-10-20T09:00:02+00:00"),
        (second, "user", "另一段第一句", "2026-10-21T09:00:00+00:00"),
    ]
    async with engine.begin() as conn:
        for index, (cid, role, content, created) in enumerate(rows):
            # Write the shape a pre-fix database has: seq left at 0.
            await conn.execute(
                text(
                    """
                    INSERT INTO messages (id, conversation_id, role, content, created_at,
                                          state_revision, status, modality, seq)
                    VALUES (:id, :cid, :role, :content, :ts, 0, 'complete', 'text', 0)
                    """
                ),
                {"id": f"m{index}", "cid": cid, "role": role, "content": content, "ts": created},
            )
    return engine, store, first, second


async def test_the_backfill_numbers_each_conversation(tmp_path) -> None:
    engine, store, first, second = await _legacy_db(tmp_path)

    # Drop the migration marker so the backfill runs on this database.
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": MESSAGE_SEQ_MIGRATION_ID},
        )
    applied = await apply_migrations(engine)
    assert MESSAGE_SEQ_MIGRATION_ID in applied, (
        "the migration must be pending on a database that never ran it"
    )

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT conversation_id, seq FROM messages ORDER BY conversation_id, created_at"
                )
            )
        ).all()
    by_conversation: dict[str, list[int]] = {}
    for cid, seq in rows:
        by_conversation.setdefault(cid, []).append(int(seq))
    assert by_conversation[first] == [1, 2, 3]
    assert by_conversation[second] == [1], "each conversation numbers from one"
    await dispose_engine(engine)


async def test_paging_works_on_the_backfilled_rows(tmp_path) -> None:
    engine, store, first, _second = await _legacy_db(tmp_path)
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": MESSAGE_SEQ_MIGRATION_ID},
        )
    await apply_migrations(engine)

    page = await store.history(first, limit=2)
    older = await store.history(first, limit=2, before_seq=page[0].seq)
    assert [m.content for m in page] == ["周末一起弄", "好"]
    assert [m.content for m in older] == ["要换盆了"]
    await dispose_engine(engine)


async def test_rows_that_already_carry_a_seq_are_left_alone(tmp_path) -> None:
    engine, _store, first, _second = await _legacy_db(tmp_path)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE messages SET seq = 7 WHERE id = 'm2'"))
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": MESSAGE_SEQ_MIGRATION_ID},
        )
    await apply_migrations(engine)
    async with engine.connect() as conn:
        seq = (
            await conn.execute(text("SELECT seq FROM messages WHERE id = 'm2'"))
        ).scalar_one()
    assert int(seq) == 7, "a database that already numbers its rows keeps its numbers"
    await dispose_engine(engine)