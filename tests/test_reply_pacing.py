"""Reply pacing (2026-10-15): a hold is a tendency, not a switch.

Two sentences from the user: while she is busy she may still find a moment to
answer; while she is around the answer may still take a beat. Both are one
coin per message, flipped from that message's own inputs (conversation, text,
local day) -- see ``sora.presence.reply_pacing``. There is no global random,
so every reading is reproducible from its seed.

The deterministic default parks exactly like the earlier slices; ``human()``
is the product behavior; ``off()`` is the e2e instant mode -- a night run must
behave like a day run, which is why every launcher pins it.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ports.model import OfflineModel
from sora.presence import reply_pacing as reply_pacing_module
from sora.presence.companion_life import HOLD_BUSY, HOLD_RESTING, CompanionLifeStore
from sora.presence.reply_pacing import DAWDLE_REASON, ReplyPacing
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

DEFERRED = MessageStatus.DEFERRED.value
COMPLETE = MessageStatus.COMPLETE.value

E2E_DIR = Path(__file__).resolve().parents[1] / "shell" / "e2e"
E2E_INSTANT = (
    "memory.e2e.mjs",
    "ui.e2e.mjs",
    "appearance.e2e.mjs",
    "copresence-shared.e2e.mjs",
    "life-project.e2e.mjs",
    "model-failure.e2e.mjs",
    "_diag.mjs",
    "_diag-mobile.mjs",
)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    # A window that contains any wall clock keeps the free cases free on any
    # day; the busy cases come from the override and ignore the clock.
    await life.set_workday(start="00:00", end="23:59")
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
    # ``rowid``, not ``id``: created_at is microsecond resolution and ``id`` is
    # a random UUID4, so ORDER BY created_at, id reads insertion order at
    # random whenever two rows share a microsecond (7/10 flaky on burst).
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT role, status, run_id FROM messages ORDER BY created_at, rowid")
        )
        return [(row[0], row[1], row[2]) for row in result.all()]


def _window_outside(now: datetime) -> tuple[str, str]:
    """A workday window that cannot contain *now* (=> a resting hold exists)."""

    minute = now.hour * 60 + now.minute
    start = (minute + 600) % 1440
    end = (start + 30) % 1440
    return f"{start // 60:02d}:{start % 60:02d}", f"{end // 60:02d}:{end % 60:02d}"


# ---------------------------------------------------------------------------
# The policy (pure, no wall clock)
# ---------------------------------------------------------------------------


def test_default_policy_parks_exactly_like_before() -> None:
    policy = ReplyPacing()
    assert policy.parks(hold=None, seed="m1") is False
    assert policy.parks(hold=(HOLD_BUSY, None), seed="m1") is True
    assert policy.parks(hold=(HOLD_RESTING, "2026-10-16T09:00:00"), seed="m1") is True


def test_probabilities_are_validated() -> None:
    with pytest.raises(ValueError):
        ReplyPacing(peek_busy=1.5)
    with pytest.raises(ValueError):
        ReplyPacing(dawdle=-0.1)


def test_coin_is_stable_and_salted() -> None:
    module = reply_pacing_module
    first = module._coin("conv|文本|2026-10-15", salt=module._PEEK_SALT)
    # Same inputs, same answer -- a reading can be explained afterwards.
    assert first == module._coin("conv|文本|2026-10-15", salt=module._PEEK_SALT)
    assert 0.0 <= first < 1.0
    # Different salts are independent decisions, not one verdict reused.
    assert module._coin("conv|文本|2026-10-15", salt=module._DAWDLE_SALT) != first
    assert module._coin("other", salt=module._PEEK_SALT) != first


def test_boundary_probabilities_are_deterministic() -> None:
    always = ReplyPacing(peek_busy=1.0, dawdle=1.0)
    never = ReplyPacing(peek_busy=0.0, dawdle=0.0)
    for index in range(8):
        seed = f"m{index}"
        assert always.parks(hold=(HOLD_BUSY, None), seed=seed) is False
        # A busy stretch with an end is still the same busy stretch.
        assert always.parks(hold=(HOLD_BUSY, "2026-10-15T11:00:00"), seed=seed) is False
        assert always.parks(hold=None, seed=seed) is True
        assert never.parks(hold=(HOLD_BUSY, None), seed=seed) is True
        assert never.parks(hold=None, seed=seed) is False
        # Off-hours is a boundary, not a tendency: no coin opens it.
        assert always.parks(hold=(HOLD_RESTING, None), seed=seed) is True


def test_human_policy_leaves_room_on_both_sides() -> None:
    policy = ReplyPacing.human()
    seeds = [f"msg-{index}" for index in range(40)]
    busy_parks = [policy.parks(hold=(HOLD_BUSY, None), seed=seed) for seed in seeds]
    free_parks = [policy.parks(hold=None, seed=seed) for seed in seeds]
    # Both sentences are real: a busy message is usually parked but some find
    # a moment; a free message usually starts at once but some take a beat.
    assert 0 < sum(busy_parks) < len(seeds)
    assert 0 < sum(free_parks) < len(seeds)


def test_from_env_reads_the_switch() -> None:
    assert ReplyPacing.from_env({}) == ReplyPacing.human()
    assert ReplyPacing.from_env({"SORA_PACING": "off"}) == ReplyPacing.off()
    assert ReplyPacing.from_env({"SORA_PACING": "instant"}) == ReplyPacing.off()
    # Unrecognized values keep the product behavior: a typo is not a switch.
    assert ReplyPacing.from_env({"SORA_PACING": "human"}) == ReplyPacing.human()
    assert ReplyPacing.from_env({"SORA_PACING": "banana"}) == ReplyPacing.human()


# ---------------------------------------------------------------------------
# The behaviour (through the production entries)
# ---------------------------------------------------------------------------


async def test_busy_message_may_find_a_moment(rig, events) -> None:
    conversations, life, engine = rig
    _, emit = events
    await life.set_override(kind="busy", note="见客户")
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing(peek_busy=1.0),
    )

    started = await runs.send(conversation_id=None, text="在吗")
    assert not started.get("deferred")
    assert started["run_id"]
    await _settle(runs, started["run_id"])
    roles = [(role, status) for role, status, _ in await _rows(engine)]
    assert roles == [("user", COMPLETE), ("assistant", COMPLETE)]


async def test_free_message_may_take_a_beat(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing(dawdle=1.0),
    )

    parked = await runs.send(conversation_id=None, text="早")
    assert parked["deferred"] is True
    assert parked["reason"] == DAWDLE_REASON
    # Taking a beat promises no particular moment, so no end is invented.
    assert parked["until"] is None
    assert "run_id" not in parked
    conversation_id = parked["conversation_id"]
    assert await _rows(engine) == [("user", DEFERRED, None)]
    assert any(
        type_ == "conversation.message"
        and payload.get("status") == DEFERRED
        and payload.get("reason") == DAWDLE_REASON
        for type_, payload in out
    )

    # The pump (or the next free send) hands it over; the flip is the same
    # path the schedule holds use.
    delivered = await runs.flush_deferred(conversation_id=conversation_id)
    assert len(delivered) == 1
    await _settle(runs, delivered[0]["run_id"])
    rows = await _rows(engine)
    assert rows[0][0] == "user" and rows[0][1] == COMPLETE
    assert delivered[0]["user_message_id"] == parked["user_message_id"]


async def test_a_dawdle_beat_comes_back_on_its_own(rig, events) -> None:
    """停一拍要自己回来：停在原地等 30 秒补投，在 QQ 版面上等于没回复。"""

    conversations, life, engine = rig
    _, emit = events
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing(dawdle=1.0),
    )

    parked = await runs.send(conversation_id=None, text="早")
    assert parked["deferred"] is True
    assert parked["reason"] == DAWDLE_REASON
    # 一拍是几秒，不是无限期：先确认时长落在范围内。
    beat = runs._pacing.beat_s(f"{parked['conversation_id']}|早")
    assert 1.0 <= beat <= 4.0

    # 不调用补投：等这一拍自己过去，消息应当被接回来并答完。
    deadline = asyncio.get_running_loop().time() + 8.0
    while asyncio.get_running_loop().time() < deadline:
        rows = await _rows(engine)
        if len(rows) == 2 and rows[1][1] == COMPLETE:
            break
        await asyncio.sleep(0.1)
    rows = await _rows(engine)
    assert [(role, status) for role, status, _ in rows] == [
        ("user", COMPLETE),
        ("assistant", COMPLETE),
    ]


async def test_peek_never_opens_the_off_hours_boundary(rig, events) -> None:
    conversations, life, _ = rig
    _, emit = events
    start, end = _window_outside(datetime.now().astimezone())
    await life.set_workday(start=start, end=end)
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing(peek_busy=1.0),
    )

    parked = await runs.send(conversation_id=None, text="这会儿在吗")
    assert parked["deferred"] is True
    assert parked["reason"] == HOLD_RESTING


async def test_off_policy_makes_the_night_live(rig, events) -> None:
    conversations, life, engine = rig
    _, emit = events
    start, end = _window_outside(datetime.now().astimezone())
    await life.set_workday(start=start, end=end)
    runs = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        companion_life=life,
        pacing=ReplyPacing.off(),
    )

    started = await runs.send(conversation_id=None, text="夜里发的")
    assert not started.get("deferred")
    await _settle(runs, started["run_id"])
    roles = [(role, status) for role, status, _ in await _rows(engine)]
    assert roles == [("user", COMPLETE), ("assistant", COMPLETE)]


# ---------------------------------------------------------------------------
# The wiring (source pins)
# ---------------------------------------------------------------------------


def test_e2e_launchers_pin_the_instant_mode() -> None:
    for name in E2E_INSTANT:
        source = (E2E_DIR / name).read_text(encoding="utf-8")
        assert 'SORA_PACING: "off"' in source, name


def test_app_builds_the_policy_from_env() -> None:
    app_source = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    assert "ReplyPacing.from_env()" in app_source
    assert "pacing=reply_pacing," in app_source

def test_the_park_profile_always_parks_while_busy() -> None:
    """P-139: journeys need a park that is not a coin flip."""

    from sora.presence.companion_life import HOLD_BUSY
    from sora.presence.reply_pacing import ReplyPacing

    park = ReplyPacing.from_env({"SORA_PACING": "park"})
    assert park.holds is True
    assert park.peek_busy == 0.0
    for index in range(50):
        assert park.parks(hold=(HOLD_BUSY, None), seed=f"seed-{index}") is True


def test_the_product_profile_still_peeks_sometimes() -> None:
    """Negative control: the deterministic profile must not leak into production."""

    from sora.presence.companion_life import HOLD_BUSY
    from sora.presence.reply_pacing import ReplyPacing

    human = ReplyPacing.from_env({})
    verdicts = {
        human.parks(hold=(HOLD_BUSY, None), seed=f"seed-{index}")
        for index in range(200)
    }
    assert verdicts == {True, False}, (
        "the human profile lost its \"about a third find a moment\" half"
    )