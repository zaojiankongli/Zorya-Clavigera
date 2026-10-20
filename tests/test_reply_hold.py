"""Reply holds (human pacing, slice A): she is not around every hour.

A hold is a fact about her schedule, not a choice to ignore anyone: while one
is in force a message that arrives is kept as a ``deferred`` row and handed
over later (``RunController.flush_deferred``). Two holds exist:

- ``busy``   -- the explicit override already covered by test_deferred_reply;
- ``resting`` -- any local hour outside her workday window (incl. its tail),
               e.g. late night, before the workday starts, weekend nights.

These tests go through the production entries: ``derive_life_state`` for the
matrix, ``RunController.send`` / ``flush_deferred`` for the behaviour.
Vocabulary discipline is fenced too: presence words only, no bodily states.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ports.model import OfflineModel
from sora.presence.companion_life import (
    HOLD_BUSY,
    HOLD_RESTING,
    CompanionLifeStore,
    reply_hold,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

DEFERRED = MessageStatus.DEFERRED.value
COMPLETE = MessageStatus.COMPLETE.value

SHELL_COMPANION = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "composables" / "useCompanion.ts"
)
SHELL_CHAT_PANE = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "components" / "ChatPane.vue"
)
LIFE_SOURCE = (
    Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "presence" / "companion_life.py"
)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    yield conversations, life, engine
    await dispose_engine(engine)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def _settle(runs, run_id: str) -> None:
    active = runs._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)


async def _rows(engine) -> list[tuple[str, str, str | None]]:
    # ``rowid`` is the insertion order; ``id`` is a random UUID4 and ties on
    # the microsecond-resolution created_at, which read messages backwards.
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT role, status, run_id FROM messages ORDER BY created_at, rowid")
        )
        return [(row[0], row[1], row[2]) for row in result.all()]


async def _evidence(engine) -> list[str]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT content FROM interaction_evidence ORDER BY created_at, rowid")
        )
        return [row[0] for row in result.all()]


def _window_outside(now: datetime) -> tuple[str, str]:
    """A workday window that cannot contain *now* (=> a resting hold exists).

    Shifted ten hours away from the wall clock so no run time can fall inside
    it; the exact position does not matter, only that the hold is in force.
    """

    minute = now.hour * 60 + now.minute
    start = (minute + 600) % 1440
    end = (start + 30) % 1440
    return f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}"


# ---------------------------------------------------------------------------
# The matrix (pure, explicit clocks)
# ---------------------------------------------------------------------------


async def test_night_hours_hold_messages_until_the_next_workday(rig) -> None:
    _, life, _ = rig
    phase = await life.derive_life_state(datetime(2026, 10, 15, 3, 0))
    assert phase.phase == "resting"
    assert reply_hold(phase) == (HOLD_RESTING, "2026-10-15T09:00:00")
    # Just before the window and just after the tail are the same statement.
    late = await life.derive_life_state(datetime(2026, 10, 15, 23, 30))
    assert reply_hold(late) == (HOLD_RESTING, "2026-10-16T09:00:00")


async def test_workday_and_overtime_do_not_hold(rig) -> None:
    _, life, _ = rig
    assert reply_hold(await life.derive_life_state(datetime(2026, 10, 15, 10, 0))) is None
    assert reply_hold(await life.derive_life_state(datetime(2026, 10, 15, 20, 0))) is None


async def test_weekend_keeps_its_own_hours(rig) -> None:
    _, life, _ = rig
    saturday_night = await life.derive_life_state(datetime(2026, 10, 17, 3, 0))
    assert saturday_night.phase == "off_duty"
    assert reply_hold(saturday_night) == (HOLD_RESTING, "2026-10-17T09:00:00")
    saturday_noon = await life.derive_life_state(datetime(2026, 10, 17, 12, 0))
    assert saturday_noon.phase == "off_duty"
    assert reply_hold(saturday_noon) is None


async def test_busy_override_holds_without_inventing_an_end(rig) -> None:
    _, life, _ = rig
    await life.set_override(kind="busy", note="见客户")
    phase = await life.derive_life_state(datetime(2026, 10, 15, 10, 0))
    assert reply_hold(phase) == (HOLD_BUSY, None)
    await life.set_override(kind="busy", until=datetime(2026, 10, 15, 11, 0))
    phase = await life.derive_life_state(datetime(2026, 10, 15, 10, 30))
    assert reply_hold(phase) == (HOLD_BUSY, "2026-10-15T11:00:00")


async def test_other_overrides_are_not_holds(rig) -> None:
    _, life, _ = rig
    await life.set_override(kind="vacation", note="今天休息一天")
    # 03:00 would normally hold; a day off is not an absence at night.
    phase = await life.derive_life_state(datetime(2026, 10, 15, 3, 0))
    assert phase.phase == "vacation"
    assert reply_hold(phase) is None


# ---------------------------------------------------------------------------
# The behaviour (real wall clock, window shifted by the test)
# ---------------------------------------------------------------------------


async def test_night_message_waits_then_lands_in_the_morning_turn(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    start, end = _window_outside(datetime.now().astimezone())
    await life.set_workday(start=start, end=end)
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)

    parked = await runs.send(conversation_id=None, text="夜里发的")
    assert parked["deferred"] is True
    assert parked["reason"] == HOLD_RESTING
    assert parked["until"]  # the schedule promises a next workday start
    conversation_id = parked["conversation_id"]
    assert await _rows(engine) == [("user", DEFERRED, None)]
    # Nothing was said behind the scenes: a flush during the hold refuses.
    assert await runs.flush_deferred() == []
    assert await _rows(engine) == [("user", DEFERRED, None)]

    # The window moves in (the morning): the parked message is handed over
    # in one turn, anchored on the row that was actually sent.
    await life.set_workday(start="00:00", end="23:59")
    delivered = await runs.flush_deferred(conversation_id=conversation_id)
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])

    rows = await _rows(engine)
    assert rows[0][0] == "user" and rows[0][1] == COMPLETE
    assert delivered[0]["user_message_id"] == parked["user_message_id"]
    evidence = " ".join(await _evidence(engine))
    assert "夜里发的" in evidence
    assert any(
        type_ == "conversation.message"
        and payload.get("status") == DEFERRED
        and payload.get("reason") == HOLD_RESTING
        for type_, payload in out
    )


async def test_free_send_while_held_still_parks(rig, events) -> None:
    conversations, life, _ = rig
    _, emit = events
    start, end = _window_outside(datetime.now().astimezone())
    await life.set_workday(start=start, end=end)
    runs = RunController(conversations, OfflineModel(), emit=emit, companion_life=life)

    parked = await runs.send(conversation_id=None, text="还醒着吗")
    assert parked.get("deferred") is True
    assert parked["reason"] == HOLD_RESTING


# ---------------------------------------------------------------------------
# Vocabulary fence: presence facts, never a body
# ---------------------------------------------------------------------------


async def test_hold_vocabulary_stays_about_presence() -> None:
    source = LIFE_SOURCE.read_text(encoding="utf-8")
    assert "睡" not in source
    assert "醒着" not in source
    # The reasons the core can send are the two declared holds; the shell
    # never renders them -- waiting is invisible in a normal chat.
    assert HOLD_BUSY == "busy" and HOLD_RESTING == "resting"
    pane = SHELL_CHAT_PANE.read_text(encoding="utf-8")
    assert "已收好" not in pane
    # Status text only belongs to her side of the conversation. The rows now come
    # from the date/time wrapper, so the message is reached as row.message
    # (2026-07-20).
    assert re.search(
        r"row\.message\.role === 'assistant' && row\.message\.status", pane
    ) is not None
    companion = SHELL_COMPANION.read_text(encoding="utf-8")
    # A hold's reason is a fact about HER schedule, so it must never become an
    # optional field a MESSAGE carries into the shell.
    #
    # This fence has been narrowed twice, and both times for the same reason: it
    # was scanning the WHOLE file, so it kept catching fields that have nothing
    # to do with holds.
    #
    #   1. it used to be a raw substring ("reason?: string" not in companion),
    #      which also matched PREFIXED names: the sealed-window slice (W1,
    #      2026-10-19) added `startup_block_reason?: string | null` -- Core's own
    #      closed-set vocabulary -- and the fence tripped on it.
    #   2. P-62 (2026-07-21) added a goal's recorded why
    #      (`reason?: string | null` on the goal row, and the reason a goal is
    #      abandoned with) -- a DIFFERENT fact, in a different type.
    #
    # So the fence is now scoped to the type it always meant: the MESSAGE type.
    # A goal's recorded why is allowed (P-62 needs it to say WHY a goal was
    # given up on); a message may not carry a bare optional reason.
    start = companion.index("export type ChatMessage = {")
    message_type = companion[start : companion.index("\n};", start)]
    assert not re.search(r"(?<![A-Za-z0-9_])reason\?:", message_type), (
        "a message must not carry an optional bare `reason` field: holds are "
        "presence facts, not something the surface renders"
    )
    # The fence must still bite -- otherwise "narrowed" would just mean "off".
    assert re.search(r"(?<![A-Za-z0-9_])reason\?:", "  reason?: string;"), (
        "the fence's own pattern no longer matches the field it forbids"
    )
