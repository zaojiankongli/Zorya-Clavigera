"""`agreement.add` / `.list` / `.supersede` -- the untested command cluster.

Four rounds in a row the round notes said "`agreement.add` 仍然无测试". This file
closes that. The commands are live in production (`app.py` wires `activity=`, the
table is `relationship_agreements`, and the shell's agreement card reads the
`.state` event), so the gap was coverage, not dead code.

What the three actually do, read from the handlers before writing any of this:

* `agreement.add` inserts one active row and returns it; `text` is required and
  blank is an `agreement_error`, not a crash;
* `agreement.list` returns only the *active* ones -- superseded rows drop out;
* `agreement.supersede` retires one row in favour of another.

Asserted over the real dispatch path with a real store, because the interesting
properties (persistence across commands, the active-only filter) live in the
store and cannot be seen by testing the handler with a stub.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "agreement-token"


@pytest.fixture
async def activity_ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "agreements.db")
    await apply_migrations(engine)
    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(tmp_path),
        health_fn=lambda: {"status": "ok"},
        activity=ActivityStore(engine),
    )
    yield ctx
    await dispose_engine(engine)


def _client(ctx: CoreContext) -> TestClient:
    return TestClient(create_ipc_app(ctx))


def _send(ws: Any, type_: str, payload: dict) -> dict:
    ws.send_json({"v": 1, "revision": 0, "type": type_, "payload": payload})
    return ws.receive_json()


def _auth(ws: Any) -> None:
    ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": TOKEN}})
    assert ws.receive_json()["type"] == "hello.ack"


def test_add_then_list_roundtrips(activity_ctx: CoreContext) -> None:
    """Add one agreement, read it back through the list command.

    The store write and the read path are separate commands; a handler that
    answered from an in-memory cache would pass a handler-level test and still
    lose the row.
    """
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)

        added = _send(
            ws, "agreement.add",
            {"text": "每周一起整理一次照片", "source": "user", "actor": "user"},
        )
        assert added["type"] == "agreement.state", added["type"]
        agreement = added["payload"]["agreement"]
        assert agreement["text"] == "每周一起整理一次照片"
        assert agreement["status"] == "active"
        assert agreement["agreement_id"], agreement

        listed = _send(ws, "agreement.list", {})
        assert listed["type"] == "agreement.state", listed["type"]
        ids = [a["agreement_id"] for a in listed["payload"]["agreements"]]
        assert agreement["agreement_id"] in ids, ids


def test_blank_text_is_an_agreement_error_not_a_crash(activity_ctx: CoreContext) -> None:
    """{"text": ""} must be an answer the client can act on.

    The sibling commands answered malformed numbers with internal_error before
    the payload helper existed; this one had no test at all, so nothing pinned
    blank text to a domain error.
    """
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)
        for bad in ({}, {"text": ""}, {"text": "   "}):
            reply = _send(ws, "agreement.add", bad)
            assert reply["type"] == "error", (bad, reply["type"])
            assert reply["payload"]["code"] == "agreement_error", (
                bad,
                reply["payload"],
            )


def test_supersede_removes_the_old_row_from_the_active_list(
    activity_ctx: CoreContext,
) -> None:
    """Supersede, then confirm the old row no longer lists as active.

    Also the negative control for the filter: without this arm, a `list` that
    returned every row would pass the add/list journey above.
    """
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)

        def add(text: str) -> str:
            reply = _send(ws, "agreement.add", {"text": text, "actor": "user"})
            assert reply["type"] == "agreement.state", reply["type"]
            return reply["payload"]["agreement"]["agreement_id"]

        first = add("旧约定：睡前不看手机")
        second = add("新约定：十一点后静音")

        reply = _send(
            ws, "agreement.supersede",
            {"agreement_id": first, "superseded_by": second},
        )
        assert reply["type"] == "agreement.state", reply["type"]

        listed = _send(ws, "agreement.list", {})
        ids = [a["agreement_id"] for a in listed["payload"]["agreements"]]
        assert second in ids, ids
        assert first not in ids, (
            f"a superseded agreement is still listed as active: {ids}"
        )
