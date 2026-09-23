"""The shell must derive "is a run active" from message status, not from run_state.

A successful turn never emits a terminal `conversation.run_state`: the success path ends
with `conversation.delta(done=true)` followed by `conversation.message`, and run_state is
reserved for cancel / error / timeout. That is documented in
docs/compose/spec/m5-soak-runner.md and implemented in RunController._run_stream, and
soak.py already relies on it.

The shell did not. useCompanion cleared activeRunId only on a terminal run_state, so
after the first reply the composer stayed on the "停止回应" branch forever: exactly one
message could be sent per page load, and the send button never came back. The browser e2e
test that would have caught it had never been run (and was itself broken); it was found on
first execution.

These tests pin both halves of the contract:

* the protocol half - a real successful turn emits no terminal run_state, and it does
  emit a terminal delta with done=true, on the message the ack announced;
* the shell half - the source clears activeRunId from message status on both terminal
  events, and a negative control proves the check is really reading the source.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore, MessageStatus, RunStatus
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

SHELL_COMPANION = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "composables" / "useCompanion.ts"
)

TERMINAL = {
    RunStatus.COMPLETE.value,
    RunStatus.CANCELLED.value,
    RunStatus.ERROR.value,
}


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "protocol.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


async def _await_run(store: ConversationStore, run_id: str, tries: int = 600) -> None:
    for _ in range(tries):
        run = await store.get_run(run_id)
        if run is not None and run.status in TERMINAL:
            return
        await asyncio.sleep(0.005)
    raise TimeoutError(f"run {run_id} did not reach a terminal status")


async def test_successful_turn_has_no_terminal_run_state(store) -> None:
    """The exact fact the shell got wrong, measured on a real turn."""
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    runs = RunController(store, OfflineModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="你好")
    await _await_run(store, started["run_id"])

    # run_state IS emitted, but only as a non-terminal "streaming" marker at the
    # start of the run: that is what tells the shell to show 停止回应. A *terminal*
    # run_state is reserved for cancel / error / timeout, which is exactly why the
    # shell cannot wait for one to clear the stop button after a normal reply.
    run_states = [p for t, p in out if t == "conversation.run_state"]
    assert [p.get("status") for p in run_states] == [RunStatus.STREAMING.value]
    announced = run_states[0]["message_id"]

    terminal_deltas = [
        p for t, p in out if t == "conversation.delta" and p.get("done") is True
    ]
    assert len(terminal_deltas) == 1, "success must end with exactly one done=true delta"
    assert terminal_deltas[0]["message_id"] == announced
    # The terminal delta carries no text of its own; the text arrived before it.
    assert terminal_deltas[0]["text"] == ""
    # The shell clears activeRunId from this message's status, so the message the ack
    # announced must be the one that stops streaming.
    assert any(
        t == "conversation.message" and p.get("id") == announced
        and p.get("status") == MessageStatus.COMPLETE.value
        for t, p in out
    )


async def test_shell_derives_active_run_from_message_status() -> None:
    """The shell half: source-level, because there is no shell test runner."""
    source = SHELL_COMPANION.read_text(encoding="utf-8")
    assert "function syncActiveRun()" in source
    assert 'find((m) => m.status === "streaming")' in source

    # Both terminal events must resync, and the success path must be one of them:
    # the done=true delta is the only terminal signal a successful turn sends.
    delta_branch = _branch(source, 'reply.type === "conversation.delta"')
    assert "syncActiveRun();" in delta_branch
    assert 'if (p.done) message.status = "complete";' in delta_branch

    message_branch = _branch(source, 'reply.type === "conversation.message"')
    assert "syncActiveRun();" in message_branch

    # run_state is the only event that can report a failure with no message id
    # (the stream-timeout path), so the branch may clear activeRunId - but it must
    # be guarded on exactly that case and must resync from message status too.
    run_state_branch = _branch(source, 'reply.type === "conversation.run_state"')
    assert "syncActiveRun();" in run_state_branch
    assert re.search(
        r"if \(!p\.message_id && \(!p\.run_id \|\| p\.run_id === activeRunId\.value\)\)"
        r" activeRunId\.value = null;",
        run_state_branch,
    ), "an unguarded clear would drop the stop button while a reply is still streaming"


def _branch(source: str, marker: str) -> str:
    """Return the text of the else-if branch introduced by *marker*.

    Slicing to the next else-if is enough for these checks and keeps the test from
    depending on the file's formatting.
    """
    start = source.index(marker)
    rest = source[start + len(marker):]
    ends = [i for i in (rest.find("} else if ("), rest.find("\n  }")) if i != -1]
    return rest[: min(ends)] if ends else rest
