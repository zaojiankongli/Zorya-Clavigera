"""A reloaded history must still say WHY a turn failed (P-17, continued).

Measured 2026-10-19: a failed turn persists its assistant message EMPTY (the shell
renders the reason separately), and the reason itself lives on the RUN. The shell reads
history through `core.snapshot`, so without a join the reason was lost on reload: a
turn that had just explained itself in the session came back as a bare「未完成」.

These tests pin the store half:
  1. a failed assistant message carries the run's error in the snapshot;
  2. a successful one carries none (no invented field, no extra query per message);
  3. a failed message WITHOUT a run id does not break the snapshot.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore, MessageStatus, RunStatus
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "protocol.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


async def _failed_turn(store, *, with_run: bool = True) -> str:
    """A conversation whose last assistant turn failed, and returned its message id."""
    conversation = await store.create_conversation(title="t")
    run_id = "run-failed-1"
    if with_run:
        run_id = await store.create_run(
            conversation_id=conversation, provider_profile="openai-compatible-default"
        )
        await store.set_run_status(
            run_id, RunStatus.ERROR.value, error="model_provider_timeout", ended=True
        )
    message_id = await store.insert_message(
        conversation_id=conversation,
        role="assistant",
        content="",
        run_id=run_id if with_run else None,
        status=MessageStatus.ERROR.value,
    )
    return message_id


async def test_a_failed_message_carries_its_reason(store) -> None:
    await _failed_turn(store)
    snapshot = await store.snapshot()
    failed = [m for m in snapshot["messages"] if m["status"] == MessageStatus.ERROR.value]
    assert failed, "the failed turn must be in the snapshot at all"
    assert failed[0].get("error") == "model_provider_timeout"


async def test_a_successful_message_carries_no_error_field(store) -> None:
    """No invented field: a healthy conversation must not grow one."""
    conversation = await store.create_conversation(title="t")
    await store.insert_message(
        conversation_id=conversation,
        role="user",
        content="你好",
        status=MessageStatus.COMPLETE.value,
    )
    snapshot = await store.snapshot()
    assert all("error" not in m for m in snapshot["messages"])


async def test_a_failed_message_without_a_run_does_not_break_the_snapshot(store) -> None:
    """The lookup is best-effort by construction: no run, no reason, no crash."""
    await _failed_turn(store, with_run=False)
    snapshot = await store.snapshot()
    failed = [m for m in snapshot["messages"] if m["status"] == MessageStatus.ERROR.value]
    assert failed
    assert "error" not in failed[0]
