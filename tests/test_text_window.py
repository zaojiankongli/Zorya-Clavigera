"""Bare-text reply window (human pacing §3.5, 2026-11-17).

She is free and a pure text message arrives: instead of opening the turn
immediately it parks as a VISIBLE deferred row for a short beat -- so a
following attachment folds into ONE turn with it (the reply-hold queue is
the same queue), and with nothing following the on-time task delivers the
batch through ``flush_deferred`` itself.

Product default: 2.5 s (env ``SORA_TEXT_WINDOW_S``, 0 closes). The runtime
receives an explicit number; unset keeps every caller byte-identical.
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ports.model import OfflineModel
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.reply_pacing import (
    DEFAULT_TEXT_WINDOW_S,
    TEXT_WINDOW_MAX_S,
    TEXT_WINDOW_REASON,
    text_window_s,
)
from sora.runtime.runs import WINDOW_OCCUPANCY_MARKER, RunController
from sora.store import apply_migrations, create_engine, dispose_engine

DEFERRED = MessageStatus.DEFERRED.value
COMPLETE = MessageStatus.COMPLETE.value


@pytest_asyncio.fixture
async def rig(tmp_path):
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


class _Recorder(OfflineModel):
    """The offline model with one addition: the whole view each turn was given."""

    profile_id = "recorder-window"

    def __init__(self):
        self.calls: list[dict] = []

    async def stream(self, **kwargs):
        self.calls.append(
            {
                "user_text": str(kwargs.get("user_text")),
                "history": [m["content"] for m in kwargs.get("history") or ()],
            }
        )
        async for chunk in super().stream(**kwargs):
            yield chunk


async def _rows(engine) -> list[tuple[str, str]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text("SELECT role, status FROM messages ORDER BY created_at, rowid")
        )
        return [(row[0], row[1]) for row in result.all()]


async def _settle(runs, run_id: str) -> None:
    active = runs._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)


async def _assistant_rows(engine) -> list[dict]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT content, run_id FROM messages WHERE role = 'assistant' "
                "ORDER BY created_at, rowid"
            )
        )
        return [dict(row) for row in result.mappings().all()]


async def test_a_bare_text_turn_waits_its_window_then_delivers(rig, events):
    conversations, life, engine = rig
    out, emit = events
    # Whole-day workday: no schedule hold can interfere at any run time.
    await life.set_workday(start="00:00", end="23:59")
    runs = RunController(
        conversations,
        _Recorder(),
        emit=emit,
        companion_life=life,
        text_window_s=0.25,
    )

    started = await runs.send(conversation_id=None, text="发来看看")
    assert started["deferred"] is True
    assert started["reason"] == TEXT_WINDOW_REASON
    conversation_id = started["conversation_id"]
    # Occupancy is read before another await can hand the beat to the timer.
    assert runs.active_run_for(conversation_id) == WINDOW_OCCUPANCY_MARKER
    # The row reads like any sent message -- no receipt marker anywhere.
    assert any(
        type_ == "conversation.message"
        and payload.get("status") == DEFERRED
        and payload.get("reason") == TEXT_WINDOW_REASON
        for type_, payload in out
    )

    # ...and the on-time task delivers the batch by itself once the beat ends.
    for _ in range(600):
        if (await _rows(engine)) == [("user", COMPLETE), ("assistant", COMPLETE)]:
            break
        await asyncio.sleep(0.01)
    assistant = (await _assistant_rows(engine))[0]
    await _settle(runs, assistant["run_id"])
    assert runs.active_run_for(conversation_id) is None
    assert len(await _assistant_rows(engine)) == 1
    calls = runs._model.calls
    assert len(calls) == 1


async def test_a_later_attachment_folds_into_one_turn(rig, events):
    conversations, life, engine = rig
    out, emit = events
    await life.set_workday(start="00:00", end="23:59")
    recorder = _Recorder()
    runs = RunController(
        conversations,
        recorder,
        emit=emit,
        companion_life=life,
        text_window_s=0.4,
    )

    parked = await runs.send(conversation_id=None, text="发来看看")
    assert parked["deferred"] is True
    conversation_id = parked["conversation_id"]
    await asyncio.sleep(0.05)  # still inside the window

    # The attachment turn that follows folds the parked text into ONE answer.
    follow = await runs.send(
        conversation_id=conversation_id,
        text="看这张图",
        media_assets=[{"asset_id": "a1", "media_type": "image/png", "alt": ""}],
    )
    assert follow.get("deferred") is not True
    assert follow["run_id"]
    await _settle(runs, follow["run_id"])

    rows = await _rows(engine)
    assert rows == [
        ("user", COMPLETE),  # the parked text, answered by this turn
        ("user", COMPLETE),  # the attachment message
        ("assistant", COMPLETE),
    ]
    # ONE turn answered BOTH messages: the newest is the turn text, the parked
    # one reads as the message before it. Neither carries a prompt frame.
    assert len(recorder.calls) == 1
    call = recorder.calls[0]
    assert call["user_text"] == "看这张图"
    assert call["history"] == ["发来看看"]
    assert all(
        "下面几条是刚才发来的消息" not in spoken
        for spoken in [call["user_text"], *call["history"]]
    )
    assert len(await _assistant_rows(engine)) == 1

    # The window's own deadline passes with nothing left to deliver.
    await asyncio.sleep(0.5)
    assert await _rows(engine) == rows
    assert runs.active_run_for(conversation_id) is None


async def test_the_window_is_off_unless_wired(rig, events):
    conversations, _, _ = rig
    _, emit = events
    # An unwired controller keeps every caller byte-identical: a bare text
    # turn opens right away.
    runs = RunController(conversations, _Recorder(), emit=emit)
    started = await runs.send(conversation_id=None, text="你好")
    assert started.get("deferred") is not True
    assert started["run_id"]
    await _settle(runs, started["run_id"])

    # The env reader: default is open only while the gateway runs; zero and
    # every misconfiguration read closed.
    assert text_window_s(gateway_enabled=False, env={}) == 0.0
    assert text_window_s(gateway_enabled=True, env={}) == DEFAULT_TEXT_WINDOW_S
    # An empty value reads as unset (the default applies), not as closed.
    assert (
        text_window_s(gateway_enabled=True, env={"SORA_TEXT_WINDOW_S": ""})
        == DEFAULT_TEXT_WINDOW_S
    )
    for raw in ("0", "0.0", "-1", "abc", f"{TEXT_WINDOW_MAX_S + 1}", "1e9"):
        assert (
            text_window_s(gateway_enabled=True, env={"SORA_TEXT_WINDOW_S": raw})
            == 0.0
        )
    assert text_window_s(gateway_enabled=False, env={"SORA_TEXT_WINDOW_S": "1.5"}) == 1.5
