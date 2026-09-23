from __future__ import annotations

import asyncio
import json

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime
from sora.cognition.care_identity import CareStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.ipc.server import CoreContext, handle_command
from sora.ports.model import ModelChunk
from sora.protocol import Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self):
        self.calls = []

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = CapturingModel()
    runs = RunController(store, model, emit, cognition=cog, tools=tools)
    yield engine, store, cog, tools, model, runs, events, emit
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


async def finish(runs, started):
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=5)


async def test_ipc_send_search_explain_and_forget_are_connected(setup):
    engine, store, cog, tools, model, runs, events, _ = setup

    async def health():
        return True

    ctx = CoreContext(
        token="test",
        data_dir="test",
        health_fn=health,
        cognition=cog,
        conversations=store,
        runs=runs,
        tools=tools,
    )

    async def command(kind, **payload):
        return await handle_command(ctx, Envelope(type=kind, payload=payload))

    started = await command("conversation.send", text="我叫阿策，我喜欢咖啡。")
    await finish(runs, started.payload)
    assert "通过用户配置的模型网关" in model.calls[0]["system"]
    assert "运行模式：离线" not in model.calls[0]["system"]
    found = await command("memory.search", query="我叫什么名字")
    aid = found.payload["hits"][0]["id"]
    detail = await command("memory.explain", assertion_id=aid)
    source = detail.payload["explanation"]["sources"][0]
    assert source["message_id"] == started.payload["user_message_id"]
    assert source["content"] == "我叫阿策，我喜欢咖啡。"
    forgotten = await command("memory.forget", assertion_id=aid)
    assert forgotten.payload["forgotten"] is True
    assert any(t == "memory.updated" and p.get("forgotten") for t, p in events)
    assert (await command("memory.explain", assertion_id=aid)).payload["explanation"] is None
    assert (await command("memory.search", query="我喜欢什么")).payload["hits"] == []
    assert await store.history(started.payload["conversation_id"])
    assert await store.history(started.payload["conversation_id"], for_model=True) == []


async def test_forget_stops_stream_and_revokes_pending_tools(setup, tmp_path):
    _, store, cog, tools, _, _, events, emit = setup
    ready = asyncio.Event()
    release = asyncio.Event()

    class BlockedModel(CapturingModel):
        async def stream(self, **kwargs):
            ready.set()
            await release.wait()
            yield ModelChunk(text="不应出现的迟到回复", done=True)

    runs = RunController(store, BlockedModel(), emit, cognition=cog, tools=tools)
    started = await runs.send(conversation_id=None, text="我喜欢咖啡。")
    await asyncio.wait_for(ready.wait(), 5)
    pending = await tools.propose(name="save_note", args={"text": "咖啡"}, run_id=started["run_id"])
    aid = (await cog.search_active("咖啡"))[0].id
    assert await runs.forget_memory(aid)
    before = len(events)
    release.set()
    await asyncio.sleep(0)
    assert len(events) == before
    assert (await store.get_run(started["run_id"])).status == "cancelled"
    assert (await tools.approve(pending["operation_id"]))["state"] == "unknown"
    assert not (tmp_path / "notes").exists()
    assert await store.recent_tool_evidence() == []
    assert any(t == "tool.result" and p.get("reason") == "memory_context_reset" for t, p in events)


async def test_context_boundary_survives_restart_and_clock_rollback(setup, tmp_path):
    engine, store, cog, tools, model, runs, _, emit = setup
    started = await runs.send(conversation_id=None, text="我喜欢咖啡。")
    await finish(runs, started)
    cid = started["conversation_id"]
    await tools.propose(
        name="notify", args={"title": "旧消息", "body": "咖啡"}, run_id=started["run_id"]
    )
    care = CareStore(engine)
    await care.add_preference(topic="咖啡", preference="咖啡会让我紧张")
    relation = SelfRelationshipStore(engine)
    await relation.ingest_user_signal("请不要再提咖啡")
    aid = (await cog.search_active("咖啡"))[0].id
    await runs.forget_memory(aid)
    await dispose_engine(engine)

    reopened = await create_engine(tmp_path / "state.db")
    try:
        assert await apply_migrations(reopened) == []
        fresh_store = ConversationStore(reopened)
        fresh_cog = CognitionStore(reopened)
        fresh_model = CapturingModel()
        fresh_runs = RunController(
            fresh_store,
            fresh_model,
            emit,
            cognition=fresh_cog,
            care=CareStore(reopened),
            relationship=SelfRelationshipStore(reopened),
            activity=ActivityStore(reopened),
        )
        mid = await fresh_store.insert_message(conversation_id=cid, role="user", content="新的话题")
        async with reopened.begin() as conn:
            await conn.execute(
                text("UPDATE messages SET created_at = '1900' WHERE id = :id"), {"id": mid}
            )
        assert [m.content for m in await fresh_store.history(cid, for_model=True)] == ["新的话题"]
        next_turn = await fresh_runs.send(conversation_id=cid, text="我们刚才谈了什么？")
        await finish(fresh_runs, next_turn)
        assert "咖啡" not in json.dumps(fresh_model.calls, ensure_ascii=False)
        assert len(await fresh_store.history(cid)) == 5
    finally:
        await dispose_engine(reopened)


async def test_recent_history_and_identical_user_turns_are_not_dropped(setup):
    _, store, _, _, model, runs, _, _ = setup
    cid = await store.create_conversation()
    for n in range(7):
        await store.insert_message(conversation_id=cid, role="user", content=str(n))
    assert [m.content for m in await store.history(cid, limit=3)] == ["4", "5", "6"]
    await store.insert_message(conversation_id=cid, role="user", content="重复问题")
    started = await runs.send(conversation_id=cid, text="重复问题")
    await finish(runs, started)
    call = model.calls[-1]
    assert call["user_text"] == "重复问题"
    assert sum(h["content"] == "重复问题" for h in call["history"]) == 1


async def test_name_correction_and_forget_override_saved_nickname(setup):
    _, _, cog, _, model, runs, _, _ = setup
    first = await runs.send(conversation_id=None, text="你好", nickname="阿策")
    await finish(runs, first)
    assert "用户称呼：阿策" in model.calls[-1]["system"]
    corrected = await runs.send(
        conversation_id=first["conversation_id"], text="以后叫我小策。", nickname="阿策"
    )
    await finish(runs, corrected)
    assert "用户称呼：小策" in model.calls[-1]["system"]
    assert "用户称呼：阿策" not in model.calls[-1]["system"]
    aid = (await cog.search_active("我叫什么名字"))[0].id
    assert await runs.forget_memory(aid)
    # A nickname fetched before the forget lock cannot reinstate the old name.
    next_turn = await runs.send(
        conversation_id=first["conversation_id"], text="你好", nickname="阿策"
    )
    await finish(runs, next_turn)
    assert "用户称呼：" not in model.calls[-1]["system"]
    assert "小策" not in json.dumps(model.calls[-1], ensure_ascii=False)


@pytest.mark.parametrize("predicate", ["name", "name_avoid"])
async def test_forgotten_unsourced_name_blocks_stale_fallback_until_new_evidence(setup, predicate):
    _, _, cog, _, model, runs, _, _ = setup
    inferred = await cog.upsert_assertion(
        subject="user", predicate=predicate, object="阿策", source_evidence_id=None
    )
    assert inferred is not None
    assert await runs.forget_memory(inferred.id)
    assert await cog.prompt_nickname("另一个称呼") == "另一个称呼"
    next_turn = await runs.send(conversation_id=None, text="你好", nickname="阿策")
    await finish(runs, next_turn)
    assert "阿策" not in json.dumps(model.calls[-1], ensure_ascii=False)
    fresh = await runs.send(
        conversation_id=next_turn["conversation_id"], text="我叫阿策。", nickname="阿策"
    )
    await finish(runs, fresh)
    assert "用户称呼：阿策" in model.calls[-1]["system"]
