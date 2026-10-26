"""`diary.write` 真的被调用过一次（P-245）。

P-244 把命令与按钮都接上了，但**没有一条测试真的调用它**——那是我在那一轮里自己写下的洞。

这一片补上：离线（没有模型）时它写的是**记录页**，一天只写一次，没有 writer 时返回 unavailable。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.application.diary import DIARY_KIND_RECORD, DiaryStore, DiaryWriter
from sora.ipc.handlers.diary import diary_write
from sora.presence.life_day import LifeDayStore
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _rig(tmp_path):
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    day = LifeDayStore(engine)
    await day.ensure_schema()
    store = DiaryStore(engine)
    await store.ensure_schema()
    now = datetime.now(UTC)
    await day.append(kind="step_completed", summary="把阳台的薄荷换了盆", origin="user", at=now)
    return engine, DiaryWriter(store, None, life_day=day)


async def test_the_command_writes_the_record_page(tmp_path) -> None:
    engine, writer = await _rig(tmp_path)

    class _Ctx:
        diary_writer = writer

    reply = await diary_write(_Ctx(), Envelope(type="diary.write", payload={}))
    assert reply.type == "diary.state"
    payload = reply.payload
    assert payload["written"] is True, "offline there is still a day to record"
    assert payload["kind"] == DIARY_KIND_RECORD
    assert payload["entry"]["content"].startswith("今天记下的事：")
    await dispose_engine(engine)


async def test_a_second_call_does_not_write_twice(tmp_path) -> None:
    engine, writer = await _rig(tmp_path)

    class _Ctx:
        diary_writer = writer

    await diary_write(_Ctx(), Envelope(type="diary.write", payload={}))
    again = await diary_write(_Ctx(), Envelope(type="diary.write", payload={}))
    assert again.payload["written"] is False, "one page per day is the schema budget"
    await dispose_engine(engine)


async def test_without_a_writer_it_says_unavailable() -> None:
    class _Ctx:
        diary_writer = None

    reply = await diary_write(_Ctx(), Envelope(type="diary.write", payload={}))
    assert reply.type == "error"
    assert reply.payload["code"] == "unavailable"