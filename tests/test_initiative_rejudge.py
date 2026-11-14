# 送出前模型复核（Starlit「到期不等于授权发送」）：确定性门都过了之后，
# 再由模型按当前上下文判一次；只有明确回答「不合适」才拦下。
# 离线、无模型、超时、调用失败一律放行（fail-open）：坏掉的复核不该让她变哑。

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.model import ModelChunk
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


class _JudgeModel:
    profile_id = "fake-provider"

    def __init__(self, verdict: str) -> None:
        self.verdict = verdict
        self.calls = 0

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        yield ModelChunk(text=self.verdict, done=True)


class _BrokenModel:
    profile_id = "fake-provider"

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("gateway down")
        yield ModelChunk(text="", done=True)  # pragma: no cover


class _OfflineModel:
    profile_id = "offline-v1"

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("offline must never be called")
        yield ModelChunk(text="", done=True)  # pragma: no cover


class _Clock:
    def __init__(self) -> None:
        self._now = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "rejudge.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = _Clock()
    yield engine, conversations, relationship, clock
    await dispose_engine(engine)


def _speaker(conversations, relationship, engine, clock, model):
    return InitiativeSpeaker(
        conversations, relationship, engine, clock=clock, model=model
    )


async def _state(speaker: InitiativeSpeaker) -> dict:
    import json

    async with speaker._engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT value FROM app_meta WHERE key = :k"), {"k": speaker.STATE_KEY}
            )
        ).first()
    return json.loads(str(row[0])) if row else {}


async def test_a_veto_keeps_the_line_unsent(rig) -> None:
    engine, conversations, relationship, clock = rig
    model = _JudgeModel("不合适")
    speaker = _speaker(conversations, relationship, engine, clock, model)
    assert await speaker.maybe_speak() is None
    assert model.calls == 1
    # _write 会先建会话行；被拦下的判据是没有任何消息写进去。
    async with engine.connect() as conn:
        messages = (
            await conn.execute(text("SELECT COUNT(*) FROM messages"))
        ).scalar_one()
    assert messages == 0
    state = await _state(speaker)
    assert state["silence_last"]["reason"] == "rejudged_out"
    assert state.get("count") in (None, 0)


async def test_an_approval_sends_the_line(rig) -> None:
    engine, conversations, relationship, clock = rig
    model = _JudgeModel("合适")
    speaker = _speaker(conversations, relationship, engine, clock, model)
    spoken = await speaker.maybe_speak()
    assert spoken is not None
    assert model.calls == 1
    history = await conversations.history(spoken["conversation_id"])
    assert [m.content for m in history] == [spoken["content"]]


async def test_a_broken_judge_fails_open(rig) -> None:
    engine, conversations, relationship, clock = rig
    speaker = _speaker(
        conversations, relationship, engine, clock, _BrokenModel()
    )
    assert await speaker.maybe_speak() is not None, "坏掉的复核不该让她变哑"


async def test_the_offline_profile_never_calls_the_judge(rig) -> None:
    engine, conversations, relationship, clock = rig
    speaker = _speaker(
        conversations, relationship, engine, clock, _OfflineModel()
    )
    assert await speaker.maybe_speak() is not None


async def test_no_model_means_no_judge_call(rig) -> None:
    engine, conversations, relationship, clock = rig
    speaker = _speaker(conversations, relationship, engine, clock, None)
    assert await speaker.maybe_speak() is not None


def test_the_shell_has_words_for_the_veto() -> None:
    companion = (
        REPO / "shell" / "src" / "composables" / "useCompanion.ts"
    ).read_text(encoding="utf-8")
    assert "rejudged_out:" in companion