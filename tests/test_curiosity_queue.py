"""她想知道的事（P-203）：一张小表、四个动作、一个读面。

产品规格 §2 从第一天就写着「她想知道的事」这张队列，
而**从来没有地方存过一条**。这一片把它落成真实的：

- **表**：`companion_curiosity`（id / text / source / status / created_at / decided_at），
  DDL 只写一次（迁移 0060 与 `CuriosityStore.ensure_schema` 共用 `ensure_curiosity_tables`）；
- **三种状态**：`open` / `asked` / `dropped`——只有 `open` 会被列出来；
- **IPC**：`curiosity.list`（带**真总数**，不数切片）、`curiosity.add`（空问题被拒）、
  `curiosity.decide`（只有 `open` 行能被决定，第二次回 `not_found`）；
- **生产者**：她自己的步进路径。这一片**不编造**任何问题——测试与旅程都通过 IPC 写。
"""

from __future__ import annotations

import pytest

from sora.ipc.handlers.life import HANDLERS, curiosity_add, curiosity_decide, curiosity_list
from sora.presence.curiosity import CuriosityStore
from sora.protocol.messages import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    return store, engine


class _Ctx:
    def __init__(self, store: CuriosityStore) -> None:
        self.curiosity = store


async def test_a_question_is_queued_and_listed(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    row = await store.add(text_="窗台上的薄荷要不要换盆？", source="life_day", origin_kind="her")
    assert row["status"] == "open"
    listed = await store.list_open()
    assert [item["id"] for item in listed] == [row["id"]]
    assert await store.count_open() == 1
    await dispose_engine(engine)


async def test_a_blank_question_is_refused(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    with pytest.raises(ValueError):
        await store.add(text_="   ", origin_kind="her")
    reply = await curiosity_add(
        _Ctx(store), Envelope(type="curiosity.add", payload={"text": "  "})
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "invalid_request"
    await dispose_engine(engine)


async def test_a_decided_question_leaves_the_list_and_cannot_decide_again(
    tmp_path,
) -> None:
    store, engine = await _store(tmp_path)
    row = await store.add(text_="要不要问问他周末的安排？", origin_kind="her")
    asked = await store.decide(row["id"], ask=True)
    assert asked is not None and asked["status"] == "asked"
    assert await store.list_open() == []
    assert await store.count_open() == 0
    assert await store.decide(row["id"], ask=False) is None, (
        "an already-decided question must not change again"
    )
    await dispose_engine(engine)


async def test_the_list_carries_the_true_total_not_the_slice(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    for index in range(5):
        await store.add(text_=f"第 {index} 个问题", origin_kind="her")
    reply = await curiosity_list(
        _Ctx(store), Envelope(type="curiosity.list", payload={"limit": 2})
    )
    assert len(reply.payload["questions"]) == 2
    assert reply.payload["total"] == 5, (
        "the count must come from the store, never from the slice (P-187/P-188)"
    )
    await dispose_engine(engine)


async def test_the_commands_are_declared_and_dispatched() -> None:
    assert CommandType.CURIOSITY_LIST.value == "curiosity.list"
    assert CommandType.CURIOSITY_ADD.value == "curiosity.add"
    assert CommandType.CURIOSITY_DECIDE.value == "curiosity.decide"
    assert HANDLERS[CommandType.CURIOSITY_LIST] is curiosity_list
    assert HANDLERS[CommandType.CURIOSITY_ADD] is curiosity_add
    assert HANDLERS[CommandType.CURIOSITY_DECIDE] is curiosity_decide


async def test_deciding_a_missing_question_is_an_error(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    reply = await curiosity_decide(
        _Ctx(store), Envelope(type="curiosity.decide", payload={"curiosity_id": "nope"})
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "not_found"
    await dispose_engine(engine)