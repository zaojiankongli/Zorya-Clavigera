from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime, list_tool_manifest
from sora.ipc.server import CoreContext, handle_command
from sora.ports.model import OfflineModel, build_model
from sora.ports.model_profiles import list_profiles
from sora.protocol.messages import Envelope
from sora.runtime.runs import RunController, assemble_system_prompt
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def test_tool_approval_and_reject(store, events, tmp_path: Path) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=60)
    cid = await store.create_conversation()
    run = await store.create_run(conversation_id=cid, provider_profile="test")
    prop = await tools.propose(
        name="save_note", args={"text": "hi", "idempotency_key": "k1"},
        idempotency_key="k1", run_id=run,
    )
    assert prop["requires_approval"] is True
    assert prop["state"] == "proposed"
    # reject does not write note, and the rejection is remembered
    rej = await tools.reject(prop["operation_id"])
    assert rej["state"] == "cancelled"
    ev = await store.recent_tool_evidence()
    assert any(e["kind"] == "tool_proposal" and "save_note" in e["content"] for e in ev)
    assert any(e["kind"] == "tool_result" and "cancelled" in e["content"] for e in ev)
    notes = list((tmp_path / "notes").glob("*.json")) if (tmp_path / "notes").exists() else []
    assert notes == []
    # duplicate idempotency after reject should not re-execute silently
    dup = await tools.propose(
        name="save_note", args={"text": "hi", "idempotency_key": "k1"}, idempotency_key="k1"
    )
    assert dup["duplicate"] is True
    # 重放要指回真正执行过的那一条：给新 uuid 会让 approve 打空。
    assert dup["operation_id"] == prop["operation_id"], (
        "duplicate 返回了一个没有落库的 operation_id"
    )


async def test_tool_approve_executes_once(store, events, tmp_path: Path) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    prop = await tools.propose(
        name="save_note", args={"text": "note", "idempotency_key": "k2"}, idempotency_key="k2"
    )
    r1 = await tools.approve(prop["operation_id"])
    assert r1["state"] == "succeeded"
    r2 = await tools.approve(prop["operation_id"])
    assert "error" in r2 or r2.get("state") in {"unknown", "failed"}
    files = list((tmp_path / "notes").glob("*.json"))
    assert len(files) == 1


async def test_pending_approvals_lists_only_what_still_waits(store, events, tmp_path: Path) -> None:
    """待批准清单是运行时事实：提案进、回答后出，过期的条目不算。"""

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=60)
    assert tools.pending_approvals() == []
    prop = await tools.propose(
        name="save_note",
        args={"text": "p", "idempotency_key": "k-pending"},
        idempotency_key="k-pending",
    )
    rows = tools.pending_approvals()
    assert [row["operation_id"] for row in rows] == [prop["operation_id"]]
    assert rows[0]["name"] == "save_note"
    assert rows[0]["args"]["text"] == "p"
    assert rows[0]["expires_in_s"] > 0
    await tools.reject(prop["operation_id"])
    assert tools.pending_approvals() == []


async def test_a_pending_approval_expires_out_of_the_list(store, events, tmp_path: Path) -> None:
    """过期条目不再出现在清单里：回答它也只会得到 expired。"""

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=0.01)
    await tools.propose(
        name="save_note", args={"text": "e", "idempotency_key": "k-exp"}, idempotency_key="k-exp"
    )
    await asyncio.sleep(0.05)
    assert tools.pending_approvals() == []


async def test_memory_boundary_cancels_pending_and_writes_it_down(
    store, events, tmp_path: Path
) -> None:
    """记忆被遗忘时，还没回答的提案要一起取消，并且取消要写进存储。

    只从内存表里弹掉是不够的：重启恢复按存储里的状态决定哪些操作算「没做完」，
    一条留在进行中的幽灵操作会让恢复把它当成需要善后的事。
    """

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=60)
    first = await tools.propose(
        name="save_note", args={"text": "a", "idempotency_key": "k-a"}, idempotency_key="k-a"
    )
    second = await tools.propose(
        name="save_note", args={"text": "b", "idempotency_key": "k-b"}, idempotency_key="k-b"
    )

    async with tools.memory_boundary():
        assert tools.pending_approvals() == [], "边界里还有待批准的提案"
        async with store._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT operation_id, state, last_error FROM tool_operations")
                )
            ).all()
        by_id = {row[0]: (row[1], row[2]) for row in rows}
        for prop in (first, second):
            state, error = by_id[prop["operation_id"]]
            assert state == "cancelled", f"存储里还是 {state}"
            assert "memory context reset" in (error or "")

    cancelled = [
        p for kind, p in out if kind == "tool.result" and p.get("state") == "cancelled"
    ]
    assert {p["operation_id"] for p in cancelled} == {
        first["operation_id"],
        second["operation_id"],
    }
    assert all(p.get("reason") == "memory_context_reset" for p in cancelled)

    # 边界之后新的提案照常进表、照常可回答。
    third = await tools.propose(
        name="save_note", args={"text": "c", "idempotency_key": "k-c"}, idempotency_key="k-c"
    )
    assert [row["operation_id"] for row in tools.pending_approvals()] == [
        third["operation_id"]
    ]


async def test_tool_approvals_replies_in_the_shape_the_admin_reads(
    store, events, tmp_path: Path
) -> None:
    """tool.approvals 的回包是 tool.result 加一个 approvals 列表，每行带
    operation_id / name / args / expires_in_s——管理端数据层正是按这几个键读的。
    这条门把跨层约定钉在产生它的那一侧。
    """

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=60)

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health, tools=tools)

    empty = await handle_command(ctx, Envelope(type="tool.approvals", payload={}))
    assert empty.type == "tool.result", "回包沿用共享的 tool.result"
    assert empty.payload == {"approvals": []}

    prop = await tools.propose(
        name="save_note",
        args={"text": "s", "idempotency_key": "k-shape"},
        idempotency_key="k-shape",
    )
    reply = await handle_command(ctx, Envelope(type="tool.approvals", payload={}))
    rows = reply.payload["approvals"]
    assert [row["operation_id"] for row in rows] == [prop["operation_id"]]
    assert set(rows[0]) == {"operation_id", "name", "args", "expires_in_s"}
    assert rows[0]["name"] == "save_note"
    assert rows[0]["args"]["text"] == "s"
    assert rows[0]["expires_in_s"] > 0


async def test_concurrent_proposals_with_one_key_claim_once(
    store, events, tmp_path: Path
) -> None:
    """同一个幂等键并发提交时只落一条操作，其余的重放都指回它。

    propose 的锁与存储层的幂等判定合起来保证这一点；少了任何一半，「一次请求执行
    两次」或「重放指向不存在的 id」都会从这条测试红出来。
    """

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=60)
    results = await asyncio.gather(
        *[
            tools.propose(
                name="save_note",
                args={"text": "same", "idempotency_key": "k-race"},
                idempotency_key="k-race",
            )
            for _ in range(6)
        ]
    )
    fresh = [row for row in results if not row["duplicate"]]
    assert len(fresh) == 1, f"同一次请求被认领了 {len(fresh)} 次"
    assert {row["operation_id"] for row in results} == {fresh[0]["operation_id"]}, (
        "重放没有指回认领成功的那一条"
    )
    assert await tools.approve(fresh[0]["operation_id"]) is not None


async def test_an_expired_approval_is_retired_by_the_read(
    store, events, tmp_path: Path
) -> None:
    """过期条目要在读的时候收走：每一条都攥着提案的参数，长会话里会一直涨。"""

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=0.01)
    await tools.propose(
        name="save_note",
        args={"text": "r", "idempotency_key": "k-retire"},
        idempotency_key="k-retire",
    )
    await asyncio.sleep(0.05)
    assert tools.pending_approvals() == []
    assert tools._pending == {}, "过期条目还留在待批准表里"


async def test_a_new_proposal_retires_the_expired_ones(store, events, tmp_path: Path) -> None:
    """没人读清单的会话也要收：新提案进来时先清一遍过期的。"""

    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path, approval_ttl_s=0.01)
    first = await tools.propose(
        name="save_note",
        args={"text": "1", "idempotency_key": "k-first"},
        idempotency_key="k-first",
    )
    await asyncio.sleep(0.05)
    await tools.propose(
        name="save_note",
        args={"text": "2", "idempotency_key": "k-second"},
        idempotency_key="k-second",
    )
    assert first["operation_id"] not in tools._pending


async def test_notify_auto_and_open_link_requires_approval(store, events, tmp_path: Path) -> None:
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    n = await tools.propose(name="notify", args={"title": "t", "body": "b"})
    assert n["requires_approval"] is False
    assert n["state"] == "succeeded"
    link = await tools.propose(name="open_link", args={"url": "https://example.com"})
    assert link["requires_approval"] is True
    # bad scheme after approve
    bad = await tools.propose(
        name="open_link", args={"url": "file:///etc/passwd"}, idempotency_key="bad"
    )
    if bad.get("requires_approval"):
        res = await tools.approve(bad["operation_id"])
        assert res["state"] == "failed"


async def test_evidence_and_snapshot(store, events) -> None:
    import asyncio

    out, emit = events
    runs = RunController(store, OfflineModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="hello evidence")
    # Poll the run status instead of sleeping a fixed 0.2 s in the fallback branch:
    # the sleep raced the stream task and would fail confusingly under load.
    for _ in range(600):
        run = await store.get_run(started["run_id"])
        if run is not None and run.status in {"complete", "cancelled", "error"}:
            break
        await asyncio.sleep(0.005)
    else:
        raise TimeoutError("run did not finish")
    snap = await store.snapshot(started["conversation_id"])
    assert snap["conversation_id"] == started["conversation_id"]
    assert any(m["role"] == "user" for m in snap["messages"])
    # evidence rows exist via insert in send/complete path
    from sqlalchemy import text

    async with store._engine.connect() as conn:
        n = (
            await conn.execute(
                text("SELECT COUNT(*) FROM interaction_evidence WHERE conversation_id = :c"),
                {"c": started["conversation_id"]},
            )
        ).scalar_one()
    assert int(n) >= 1


def test_persona_prompt_slots() -> None:
    p = assemble_system_prompt(nickname="阿策", offline=True)
    assert "阿策" in p
    assert "离线" in p
    assert "Shared Episode" in p or "共同经历" in p


def test_model_profiles_and_build() -> None:
    profiles = list_profiles()
    ids = {p["id"] for p in profiles}
    assert "offline-v1" in ids
    assert build_model("offline-v1").profile_id == "offline-v1"
    # no key => openai profile not available
    oa = next(p for p in profiles if p["id"] == "openai-compatible-default")
    assert oa["requires_key"] is True


async def test_tool_propose_records_proposed_state(store, events, tmp_path: Path) -> None:
    """Approval-required tools must land in proposed, not running (M1 contract)."""
    out, emit = events
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    prop = await tools.propose(
        name="open_link",
        args={"url": "https://example.com"},
        idempotency_key="prop-state",
    )
    assert prop["state"] == "proposed"
    from sqlalchemy import text

    async with store._engine.connect() as conn:
        st = (
            await conn.execute(
                text("SELECT state FROM tool_operations WHERE idempotency_key = :k"),
                {"k": "prop-state"},
            )
        ).scalar_one()
    assert st == "proposed"
    await tools.approve(prop["operation_id"])


async def test_multi_emitter_broadcast() -> None:
    """CoreContext.emit must fan out to all windows."""
    from sora.ipc.server import CoreContext

    a: list[tuple[str, dict]] = []
    b: list[tuple[str, dict]] = []

    async def ea(t: str, p: dict, seq: int = 0) -> None:
        # `seq` is accepted and ignored: this asserts fan-out to every
        # registered window, not the sequence numbering (see test_event_seq.py).
        a.append((t, p))

    async def eb(t: str, p: dict, seq: int = 0) -> None:
        b.append((t, p))

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir="d", health_fn=health)
    ctx.add_emitter(ea)
    ctx.add_emitter(eb)
    await ctx.emit("conversation.delta", {"x": 1})
    assert len(a) == 1 and len(b) == 1
    ctx.remove_emitter(ea)
    await ctx.emit("conversation.delta", {"x": 2})
    assert len(a) == 1 and len(b) == 2


def test_tool_manifest() -> None:
    m = list_tool_manifest()
    names = {t["name"] for t in m}
    assert names >= {"notify", "open_link", "save_note"}
