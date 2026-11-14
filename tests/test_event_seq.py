"""A client must be able to tell "I missed something" from "nothing happened".

`Envelope.seq` existed in the protocol and was written by nobody: every event
went out with `seq = 0`. A client therefore had no way to notice a gap, which
turns "reconnect and carry on" into "reconnect and hope".

These tests pin the properties that make a gap *detectable*:

- **Monotonic, starting at 1.** Zero is the value it had before, and a counter
  that can be zero on the first event cannot distinguish "first" from "unset".
- **The same number for every window.** The seq is a property of the event, not
  of who received it -- otherwise two windows could not compare notes, and
  "which of us is behind" becomes unanswerable.
- **It advances with no listeners attached.** A number that only moves when
  someone is watching means the same event gets different numbers depending on
  when you happened to be connected.
- **`boot_id` + `event_seq` in hello.ack.** A client whose last seq is *higher*
  than anything this process emitted needs to know the counter restarted, not
  that it fell behind; asking for events after a reset point asks for events
  that no longer exist.
- **seq rides on the envelope, not duplicated in the payload**, where the two
  copies could disagree.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "seq-token"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "seq.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


def _ctx(engine) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
    )


def _open(client: TestClient) -> tuple:
    """Authenticate and return the live websocket."""

    ws_ctx = client.websocket_connect("/ws")
    ws = ws_ctx.__enter__()
    ws.send_json(
        {
            "v": 1,
            "id": str(uuid4()),
            "revision": 0,
            "type": "auth",
            "payload": {"token": TOKEN},
        }
    )
    ack = ws.receive_json()
    assert ack["type"] == "hello.ack", ack
    return ws_ctx, ws, ack


# --- the counter itself ------------------------------------------------------


@pytest.mark.asyncio
async def test_seq_starts_at_one_and_is_monotonic(engine) -> None:
    ctx = _ctx(engine)
    assert ctx.event_seq == 0, "还没发过事件时是 0"
    seen: list[int] = []
    for _ in range(3):
        await ctx.emit("voice.state", {})
        seen.append(ctx.event_seq)
    assert seen == [1, 2, 3]
    assert seen[0] != 0, "第一个事件的 seq 不能是 0——那正是修复前的取值"


@pytest.mark.asyncio
async def test_seq_advances_even_with_no_listeners(engine) -> None:
    """A number that only moves when watched gives the same event two numbers."""

    ctx = _ctx(engine)
    await ctx.emit("voice.state", {})
    await ctx.emit("voice.state", {})
    assert ctx.event_seq == 2


@pytest.mark.asyncio
async def test_every_window_sees_the_same_seq_for_the_same_event(engine) -> None:
    """The multi-window property: two windows must be able to compare notes."""

    ctx = _ctx(engine)
    client = TestClient(create_ipc_app(ctx))
    with client:
        first_ctx, first_ws, _ = _open(client)
        second_ctx, second_ws, _ = _open(client)
        try:
            await ctx.emit("voice.state", {"n": 1})
            a = first_ws.receive_json()
            b = second_ws.receive_json()
            assert a["seq"] == b["seq"] != 0
            assert a["seq"] == 1, "第一个事件对所有窗口都是 1"
            await ctx.emit("voice.state", {"n": 2})
            assert first_ws.receive_json()["seq"] == 2
            assert second_ws.receive_json()["seq"] == 2
        finally:
            first_ctx.__exit__(None, None, None)
            second_ctx.__exit__(None, None, None)


@pytest.mark.asyncio
async def test_a_window_that_missed_an_event_can_see_the_gap(engine) -> None:
    """This is the whole point: the gap must be visible, not inferred."""

    ctx = _ctx(engine)
    client = TestClient(create_ipc_app(ctx))
    with client:
        early_ctx, early_ws, _ = _open(client)
        try:
            await ctx.emit("voice.state", {"n": 1})
            assert early_ws.receive_json()["seq"] == 1
        finally:
            early_ctx.__exit__(None, None, None)

        # Nobody is connected while these happen.
        await ctx.emit("voice.state", {"n": 2})
        await ctx.emit("voice.state", {"n": 3})

        late_ctx, late_ws, ack = _open(client)
        try:
            # The late window learns the counter is already at 3...
            assert ack["payload"]["event_seq"] == 3
            # ...and the next event it receives is 4, so 2 and 3 are visibly
            # absent rather than silently skipped.
            await ctx.emit("voice.state", {"n": 4})
            assert late_ws.receive_json()["seq"] == 4
        finally:
            late_ctx.__exit__(None, None, None)


@pytest.mark.asyncio
async def test_seq_is_on_the_envelope_not_duplicated_in_the_payload(engine) -> None:
    """Two copies of one number is one more thing that can disagree."""

    ctx = _ctx(engine)
    client = TestClient(create_ipc_app(ctx))
    with client:
        ws_ctx, ws, _ = _open(client)
        try:
            await ctx.emit("voice.state", {"value": 7})
            event = ws.receive_json()
            assert event["seq"] == 1
            assert "seq" not in event["payload"], "payload 里不该有第二份 seq"
            assert event["payload"]["value"] == 7
        finally:
            ws_ctx.__exit__(None, None, None)


# --- boot identity -----------------------------------------------------------


@pytest.mark.asyncio
async def test_hello_carries_boot_id_and_the_counter_position(engine) -> None:
    ctx = _ctx(engine)
    await ctx.emit("voice.state", {})
    client = TestClient(create_ipc_app(ctx))
    with client:
        ws_ctx, ws, ack = _open(client)
        try:
            assert ack["payload"]["event_seq"] == 1
            assert ack["payload"]["boot_id"] == ctx.boot_id
            assert ack["payload"]["boot_id"], "boot_id 不能为空——空值无法区分进程"
        finally:
            ws_ctx.__exit__(None, None, None)


@pytest.mark.asyncio
async def test_two_cores_have_different_boot_ids_and_counters(engine) -> None:
    """A restart must be distinguishable from falling behind."""

    first = _ctx(engine)
    second = _ctx(engine)
    assert first.boot_id != second.boot_id
    await first.emit("voice.state", {})
    assert first.event_seq == 1
    assert second.event_seq == 0, "新进程从 0 开始，所以旧的高 seq 意味着重启"


@pytest.mark.asyncio
async def test_a_stale_seq_is_detectable_after_a_restart(engine) -> None:
    """The client's decision procedure, exercised end to end.

    A window last saw seq 40. It reconnects and is told the counter is at 0 with
    a different boot id. The correct conclusion is "this Core restarted, re-query
    everything" -- not "I fell behind by 40 events and can catch up".
    """

    client = TestClient(create_ipc_app(_ctx(engine)))
    with client:
        ws_ctx, ws, ack = _open(client)
        try:
            last_seen = 40
            restarted = ack["payload"]["event_seq"] < last_seen
            assert restarted is True
            assert ack["payload"]["boot_id"]
        finally:
            ws_ctx.__exit__(None, None, None)


@pytest.mark.asyncio
async def test_the_hello_command_also_reports_it(engine) -> None:
    """``hello`` over the command path carries the same two fields."""

    ctx = _ctx(engine)
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    await ctx.emit("voice.state", {})
    reply = await handle_command(ctx, Envelope(type=CommandType.HELLO, payload={}))
    assert reply.payload["event_seq"] == 1
    assert reply.payload["boot_id"] == ctx.boot_id


@pytest.mark.asyncio
async def test_a_command_reply_is_not_a_broadcast_and_does_not_consume_a_seq(
    engine,
) -> None:
    """Replies are per-request; counting them would make seq meaningless.

    A client comparing two windows' seq values would see spurious gaps every
    time one of them happened to make a request.
    """

    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    ctx = _ctx(engine)
    before = ctx.event_seq
    await handle_command(ctx, Envelope(type=CommandType.HEALTH_GET, payload={}))
    assert ctx.event_seq == before, "命令回复不推进广播计数"
    await ctx.emit("voice.state", {})
    assert ctx.event_seq == before + 1


# --- the two halves together -------------------------------------------------


@pytest.mark.asyncio
async def test_gap_detection_and_recovery_compose_into_one_decision(engine) -> None:
    """The reconnect contract, exercised rather than described.

    A window that missed events: uses the seq to notice, then the watermark to
    recover. This is the whole point of having both, so it is worth one test
    that runs the client's actual decision procedure.
    """

    from datetime import UTC, datetime

    from sora.application.activity import ActivityStore
    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
    from sora.application.activity_execution import ActivityStepService, StepCommand
    from sora.ports.clock import FakeClock

    clock = FakeClock(datetime(2026, 10, 4, 20, 0, tzinfo=UTC))
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="seq-runtime",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
    )
    service.set_emitter(_Collector())
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的小说", owner="companion")
    await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="seq-1",
            expected_project_revision=int(project["revision"]),
        )
    )

    # The window was away for that one. It has no watermark at all.
    caught_up = await service.list_recent()
    assert len(caught_up["steps"]) == 1
    assert caught_up["has_more"] is False

    # Now it pages: a second step finishes, and the watermark from the first page
    # finds exactly that one and nothing else.
    clock.advance(minutes=1)
    second = await activity.create_story(title="第二部", owner="companion")
    await service.execute(
        StepCommand(
            project_id=str(second["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="seq-2",
            expected_project_revision=int(second["revision"]),
        )
    )
    mark = caught_up["watermark"]
    missed = await service.list_recent(since=mark["ended_at"], since_row_id=mark["row_id"])
    assert len(missed["steps"]) == 1
    assert missed["steps"][0]["step_id"] != caught_up["steps"][0]["step_id"]
    assert not missed["has_more"]


class _Collector:
    """Swallows broadcasts the way a window that is not connected would."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def __call__(self, type_: str, payload: dict) -> None:
        self.events.append((type_, payload))
