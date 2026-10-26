"""「谁的主意」是数据事实，不是字符串比较（P-240）。

P-239 让队列说出「你提的／她想到的」，但那条判断靠 "'"source == 'person'"'" 这种字符串比较——
把 "person" 写成别的词，界面就会静默地说成「她想到的」。

这一片照 P-211 的同一做法把它变成列 + CHECK：

- companion_curiosity.origin_kind（her / person），带 CHECK；
- 迁移 0062 按旧 source 文本回填（不是按「列是空的」——加列会给默认值，P-211 的教训）；
- CuriosityStore.add(origin_kind=...) 默认 her，非法值在写入前就报错；
- curiosity.add 的入口把来自人的问题记成 person；
- 读面优先用列，source 只在旧行上兜底。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from sora.ipc.handlers.life import _curiosity_origin
from sora.presence.curiosity import CURIOSITY_ORIGINS, CuriosityStore
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import CURIOSITY_ORIGIN_MIGRATION_ID


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "origin.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    return store, engine


def test_there_are_exactly_two_origins() -> None:
    assert CURIOSITY_ORIGINS == ("her", "person")


async def test_a_question_defaults_to_hers(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    row = await store.add(text_="要不要换个话题？", origin_kind="her")
    assert row["origin_kind"] == "her"
    await dispose_engine(engine)


async def test_a_question_from_the_person_says_so(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    row = await store.add(
        text_="你还没问过我周末的安排", source="person", origin_kind="person"
    )
    assert row["origin_kind"] == "person"
    open_rows = await store.list_open(limit=5)
    assert open_rows[0]["origin_kind"] == "person"
    await dispose_engine(engine)


async def test_the_store_refuses_a_third_origin(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    with pytest.raises(ValueError):
        await store.add(text_="谁的？", origin_kind="nobody")
    await dispose_engine(engine)


async def test_the_schema_refuses_a_third_origin(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    with pytest.raises(Exception) as caught:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO companion_curiosity
                        (id, text, source, origin_kind, status, created_at)
                    VALUES (:id, :text, :source, :kind, :status, :ts)
                    """
                ),
                {
                    "id": "x",
                    "text": "谁的？",
                    "source": "",
                    "kind": "nobody",
                    "status": "open",
                    "ts": datetime(2026, 10, 27, tzinfo=UTC).isoformat(),
                },
            )
    message = str(caught.value).lower()
    assert "check" in message or "origin_kind" in message
    await dispose_engine(engine)


async def test_the_migration_labels_history_from_the_old_text(tmp_path) -> None:
    engine = await create_engine(tmp_path / "legacy.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO companion_curiosity
                    (id, text, source, origin_kind, status, created_at)
                VALUES (:id, :text, :source, 'her', 'open', :ts)
                """
            ),
            {
                "id": "old",
                "text": "旧的问题",
                "source": "person",
                "ts": "2026-10-01T00:00:00+00:00",
            },
        )
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": CURIOSITY_ORIGIN_MIGRATION_ID},
        )
    applied = await apply_migrations(engine)
    assert CURIOSITY_ORIGIN_MIGRATION_ID in applied
    async with engine.connect() as conn:
        kind = (
            await conn.execute(
                text("SELECT origin_kind FROM companion_curiosity WHERE id = 'old'")
            )
        ).scalar_one()
    assert kind == "person", "a historical row that said person must not become hers"
    await dispose_engine(engine)


def test_the_read_prefers_the_column() -> None:
    assert _curiosity_origin({"origin_kind": "person", "source": "derived:goal_paused"}) == "person"
    assert _curiosity_origin({"origin_kind": "her", "source": "person"}) == "her"
    # Rows written before the column: the old text is the only evidence left.
    assert _curiosity_origin({"source": "person"}) == "person"
    assert _curiosity_origin({"source": "derived:ritual_missed"}) == "her"
    assert _curiosity_origin({}) == "her"


def test_the_origin_cannot_be_forgotten() -> None:
    """P-241: the parameter has no default, so a caller cannot omit it.

    The default used to be her, which is the one direction a wrong default must
    not take: forgetting it would attribute the person's own question to her.
    """

    import inspect

    params = inspect.signature(CuriosityStore.add).parameters
    assert "origin_kind" in params
    assert params["origin_kind"].default is inspect.Parameter.empty, (
        "a default here means a caller can silently answer the wrong question"
    )
