"""IPC payload numbers must be validated, not cast.

Ten handlers used to read a `limit` with a bare `int(envelope.payload[...])`.
Measured 2026-10-18 against `metacog.claims`:

    {"limit": "abc"}         -> ValueError escaped the handler; the dispatcher
                                caught it and the client got `internal_error:
                                command failed`, logged at exception level, for
                                what is a malformed request
    {"limit": 1000000000}    -> accepted, passed straight to `LIMIT :lim`
    {"limit": -5}            -> accepted (SQLite tolerates it)

All three should be `invalid_request`, and the value that reaches a query should
be bounded. These tests pin the helper and the two highest-value call sites.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.ipc.handlers.payload import DEFAULT_LIMIT, MAX_LIMIT, bounded_int


def test_the_helper_accepts_a_plain_integer() -> None:
    value, error = bounded_int({"limit": 25}, "limit", default=10)
    assert error is None
    assert value == 25


def test_a_missing_key_yields_the_default() -> None:
    value, error = bounded_int({}, "limit", default=7)
    assert error is None
    assert value == 7


def test_an_explicit_null_yields_the_default() -> None:
    """Clients serialise absent fields as null; rejecting that is a worse contract."""
    value, error = bounded_int({"limit": None}, "limit", default=7)
    assert error is None
    assert value == 7


@pytest.mark.parametrize("bad", ["abc", "", "12.5", [], {}, object()])
def test_non_integers_are_invalid_requests(bad: object) -> None:
    value, error = bounded_int({"limit": bad}, "limit", default=10)
    assert value is None
    assert error is not None
    assert error.type == "error"
    # The reason a client can act on, not "command failed".
    assert error.payload["code"] == "invalid_request"


def test_a_value_above_the_ceiling_is_refused() -> None:
    """`{"limit": 10**9}` used to reach `LIMIT :lim` and scan everything."""
    value, error = bounded_int({"limit": 10**9}, "limit", default=10)
    assert value is None
    assert error is not None
    assert error.payload["code"] == "invalid_request"

    at_ceiling, ok = bounded_int({"limit": MAX_LIMIT}, "limit", default=10)
    assert ok is None and at_ceiling == MAX_LIMIT


def test_a_value_below_the_floor_is_refused() -> None:
    value, error = bounded_int({"limit": -5}, "limit", default=10)
    assert value is None
    assert error is not None
    assert error.payload["code"] == "invalid_request"


def test_the_default_is_within_the_ceiling() -> None:
    """A default larger than the ceiling would be refused by its own rule."""
    assert 1 <= DEFAULT_LIMIT <= MAX_LIMIT


async def test_metacog_claims_answers_a_bad_limit_instead_of_raising() -> None:
    """The handler, not just the helper: a malformed limit must be an answer.

    Before this, `{"limit": "abc"}` raised out of `metacog_claims`; the session
    survived only because the dispatcher catches everything, and the log line said
    "ipc handler failed" for a request the caller could have fixed.
    """
    from pathlib import Path

    from sora.cognition.world import Metacognition
    from sora.ipc.handlers.memory import metacog_claims
    from sora.store import apply_migrations, create_engine, dispose_engine

    class _Envelope:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

    class _Ctx:
        def __init__(self, metacog) -> None:
            self.metacog = metacog

    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="sora-payload-"))
    engine = await create_engine(tmp / "m.db")
    await apply_migrations(engine)
    try:
        ctx = _Ctx(Metacognition(engine))

        for bad in ({"limit": "abc"}, {"limit": 10**9}, {"limit": -5}):
            reply = await metacog_claims(ctx, _Envelope(bad))
            assert reply.type == "error", (bad, reply.type)
            assert reply.payload["code"] == "invalid_request", (bad, reply.payload)

        ok = await metacog_claims(ctx, _Envelope({}))
        assert ok.type == "cognition.state", ok.type
    finally:
        await dispose_engine(engine)


async def test_identity_history_answers_a_bad_limit_instead_of_identity_error(
    tmp_path: Path,
) -> None:
    """The `identity.history` site, over the real dispatch path.

    Its bare `int()` sat inside a `try/except ValueError` that answered
    `identity_error: invalid literal for int() with base 10: 'abc'` -- so the
    session never crashed, but the client got an exception message where a
    request-shaped error belonged, and no bound stopped `limit=10**9`.
    """
    from starlette.testclient import TestClient

    from sora.cognition.care_identity import IdentityEvolutionStore
    from sora.ipc import CoreContext, create_ipc_app
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "identity.db")
    await apply_migrations(engine)
    store = IdentityEvolutionStore(engine)
    await store.snapshot_identity("稳重 倾听 陪伴")
    ctx = CoreContext(
        token="payload-token",
        data_dir=str(tmp_path),
        health_fn=lambda: {"status": "ok"},
        identity=store,
    )
    client = TestClient(create_ipc_app(ctx))
    try:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(
                {"v": 1, "revision": 0, "type": "auth",
                 "payload": {"token": "payload-token"}}
            )
            assert ws.receive_json()["type"] == "hello.ack"

            for bad in ({"limit": "abc"}, {"limit": 10**9}, {"limit": -5}):
                ws.send_json(
                    {"v": 1, "revision": 0, "type": "identity.history",
                     "payload": bad}
                )
                reply = ws.receive_json()
                assert reply["type"] == "error", (bad, reply["type"])
                assert reply["payload"]["code"] == "invalid_request", (
                    bad,
                    reply["payload"],
                )

            ws.send_json(
                {"v": 1, "revision": 0, "type": "identity.history", "payload": {}}
            )
            ok = ws.receive_json()
            assert ok["type"] == "identity.state", ok["type"]
    finally:
        await dispose_engine(engine)


def test_conversation_history_zero_is_invalid_not_silent_100(tmp_path: Path) -> None:
    """The old `int(payload.get("limit", 100) or 100)` made 0 mean 100.

    A client asking for zero rows got a hundred, silently. The helper treats 0 as
    below the floor, so the request is refused instead of second-guessed.

    **Asserted over the wire, not against the helper.** A helper-only assertion
    cannot see the handler at all -- the first control for this test restored the
    old `or 100` shape in the handler and stayed GREEN, because the helper was
    never involved. So the wire run below is the real assertion, and the
    helper-level row under it only pins the rule the handler is expected to use.
    """
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    class _Conversations:
        """Records the limit each call got; returns one canned row."""

        def __init__(self) -> None:
            self.limits: list[int] = []

        async def history(self, cid: str, limit: int):
            self.limits.append(limit)
            return []

    conversations = _Conversations()
    ctx = CoreContext(
        token="payload-token",
        data_dir=str(tmp_path),
        health_fn=lambda: {"status": "ok"},
        conversations=conversations,  # type: ignore[arg-type]
    )
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {"v": 1, "revision": 0, "type": "auth",
             "payload": {"token": "payload-token"}}
        )
        assert ws.receive_json()["type"] == "hello.ack"

        for bad in ({"limit": 0}, {"limit": "abc"}, {"limit": 10**9}):
            ws.send_json(
                {"v": 1, "revision": 0, "type": "conversation.history",
                 "payload": bad}
            )
            reply = ws.receive_json()
            assert reply["type"] == "error", (bad, reply["type"])
            assert reply["payload"]["code"] == "invalid_request", (bad, reply["payload"])

        ws.send_json(
            {"v": 1, "revision": 0, "type": "conversation.history",
             "payload": {"limit": 5}}
        )
        ok = ws.receive_json()
        assert ok["type"] == "conversation.history_state", ok["type"]

    # The handler passed the *bounded* value through, and 0 never reached the
    # service as 100.
    assert conversations.limits == [5], conversations.limits
    assert 100 not in conversations.limits, conversations.limits

    # Helper-level pin of the rule the handler is expected to use.
    value, error = bounded_int({"limit": 0}, "limit", default=100)
    assert value is None
    assert error is not None
    assert error.payload["code"] == "invalid_request"
