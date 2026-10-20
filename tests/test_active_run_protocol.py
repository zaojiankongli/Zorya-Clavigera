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
* the shell half - terminal events update message status before deriving activeRunId.
  Real browser failure/recovery coverage lives in shell/e2e/model-failure.e2e.mjs.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore, MessageStatus, RunStatus
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

SHELL_COMPANION = (
    Path(__file__).resolve().parents[1] / "shell" / "src" / "composables" / "useCompanion.ts"
)


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "protocol.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


async def test_successful_turn_has_no_terminal_run_state(store) -> None:
    """The exact fact the shell got wrong, measured on a real turn."""
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    runs = RunController(store, OfflineModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="你好")
    # COMPLETE is persisted just before the terminal delta is emitted. Await the
    # run task so this protocol assertion cannot race that final event.
    await runs._active[started["run_id"]].task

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
    # Pin the SIGNAL, not the shape of the scan. The contract is that activeRunId is
    # derived from the message's own status -- the only terminal signal a successful
    # turn sends -- and never from run_state. The first version derived it with
    # `[...messages].reverse().find(...)`; the frontend perf slice (2026-10-19) walks
    # the array backwards in place, which is the same answer (last streaming message)
    # with no per-token copy, and turned this assertion red without changing behaviour.
    sync_body = _branch(source, "function syncActiveRun()")
    assert 'status === "streaming"' in sync_body, (
        "activeRunId must come from the message's streaming status"
    )
    assert "run_state" not in sync_body, (
        "activeRunId must never wait on conversation.run_state; a successful turn "
        "does not emit a terminal one"
    )

    # Both terminal events must resync, and the success path must be one of them:
    # the done=true delta is the only terminal signal a successful turn sends.
    delta_branch = _branch(source, 'reply.type === "conversation.delta"')
    assert "syncActiveRun();" in delta_branch
    assert 'if (p.done)' in delta_branch and 'message.status = "complete"' in delta_branch

    message_branch = _branch(source, 'reply.type === "conversation.message"')
    assert "syncActiveRun();" in message_branch

    # Legacy error events may omit message_id. Clearing only activeRunId is
    # insufficient: syncActiveRun would immediately revive a streaming message.
    # The browser fault suite exercises this fallback against a real Core/WS.
    run_state_branch = _branch(source, 'reply.type === "conversation.run_state"')
    assert "activeRunId.value =" not in run_state_branch
    assert run_state_branch.index("message.status = state;") < run_state_branch.index(
        "syncActiveRun();"
    ), "terminal state must update its message before deriving activeRunId"


def _branch(source: str, marker: str) -> str:
    """Return the text of the else-if branch introduced by *marker*.

    The branch's end is found by MATCHING BRACES, not by looking for the next
    literal "} else if (". The old heuristic cut the slice at the first
    else-if **anywhere inside** the branch -- so a braced inner if/else-if
    truncated it, and a real call further down (P-57: the branch's
    syncActiveRun()) fell outside the slice and the gate went blind to it.

    The property this test checks ("this branch calls syncActiveRun()") does not
    depend on the file's formatting, and now the slice does not either.
    """
    start = source.index(marker)
    rest = source[start + len(marker):]
    depth = 0
    for index, char in enumerate(rest):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return rest[:index]
    return rest
