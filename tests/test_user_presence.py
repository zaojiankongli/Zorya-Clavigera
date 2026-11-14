# 手动在场状态（Starlit 借题）：用户显式声明 available/busy/away，主动性据此
# 退让。不猜测用户在不在电脑前——只读用户自己的声明。持久化在 app_meta。

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.initiative_speaker import InitiativeSpeaker
from sora.ipc.handlers.life import user_presence_get, user_presence_set
from sora.presence.user_presence import (
    DEFAULT_STATE,
    UserPresenceStore,
    blocks_initiative,
)
from sora.protocol import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "user-presence.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_default_is_available_and_set_persists(engine) -> None:
    store = UserPresenceStore(engine)
    assert await store.get() == DEFAULT_STATE == "available"
    assert await store.set("busy") == "busy"
    # 另一个实例（模拟重启）读到同一个声明。
    assert await UserPresenceStore(engine).get() == "busy"
    await store.set("away")
    assert await store.get() == "away"
    await store.set("available")
    assert await store.get() == "available"


async def test_an_unknown_status_is_refused(engine) -> None:
    store = UserPresenceStore(engine)
    with pytest.raises(ValueError):
        await store.set("telepathy")
    assert await store.get() == "available"


@pytest.mark.parametrize(
    ("status", "blocked"),
    [("available", False), ("busy", True), ("away", True)],
)
def test_blocks_initiative_mapping(status: str, blocked: bool) -> None:
    assert blocks_initiative(status) is blocked


async def test_ipc_roundtrip(engine) -> None:
    class _Ctx:
        user_presence = UserPresenceStore(engine)

    ctx = _Ctx()
    got = await user_presence_get(ctx, Envelope(type="user_presence.get", payload={}))
    assert got.payload["status"] == "available"
    set_reply = await user_presence_set(
        ctx, Envelope(type="user_presence.set", payload={"status": "busy"})
    )
    assert set_reply.payload["status"] == "busy"
    bad = await user_presence_set(
        ctx, Envelope(type="user_presence.set", payload={"status": "nope"})
    )
    assert bad.type == "error"
    assert bad.payload["code"] == "invalid_request"


async def test_the_speaker_yields_to_a_busy_user(engine) -> None:
    from datetime import UTC, datetime

    from sora.application.conversation import ConversationStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.ports.clock import FakeClock

    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(datetime(2026, 10, 23, 14, 0, tzinfo=UTC))
    presence = UserPresenceStore(engine)
    await presence.set("busy")
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, user_presence=presence
    )
    assert (
        await speaker.maybe_speak_on_tick(last_user_message_at=clock.now().isoformat())
        is None
    )
    from sqlalchemy import text

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT value FROM app_meta WHERE key = 'initiative_state'")
            )
        ).scalar_one()
    import json

    assert json.loads(row)["silence_last"]["reason"] == "user_busy"


def test_the_runtime_wires_user_presence() -> None:
    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    assert "user_presence = UserPresenceStore(engine)" in source
    construction = source.split("speaker = InitiativeSpeaker(", 1)[1].split("\n    )", 1)[0]
    assert "user_presence=user_presence" in construction
    card = (REPO / "shell" / "src" / "components" / "CompanionLifeCard.vue").read_text(
        encoding="utf-8"
    )
    assert "user_presence.set" in card
    assert 'data-testid="user-presence"' in card