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


def test_supersede_an_unknown_id_is_an_agreement_error(activity_ctx: CoreContext) -> None:
    """A missing or already-retired id must be a domain answer, not a crash.

    The store raises ValueError("active agreement not found") when the UPDATE
    matched zero rows -- which covers both "never existed" and "already
    superseded". The handler maps that to `agreement_error`; this is what keeps
    a stale card in the shell from producing internal_error.
    """
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)

        def add(text: str) -> str:
            reply = _send(ws, "agreement.add", {"text": text, "actor": "user"})
            assert reply["type"] == "agreement.state", reply["type"]
            return reply["payload"]["agreement"]["agreement_id"]

        real = add("真实约定")

        for unknown in ("no-such-agreement", "", real + "-suffix"):
            reply = _send(ws, "agreement.supersede", {"agreement_id": unknown})
            assert reply["type"] == "error", (unknown, reply["type"])
            assert reply["payload"]["code"] == "agreement_error", (
                unknown,
                reply["payload"],
            )

        # Negative control: the real id still works, so the three refusals above
        # are about the id and not about the command having been broken.
        reply = _send(ws, "agreement.supersede", {"agreement_id": real})
        assert reply["type"] == "agreement.state", reply["type"]
        assert reply["payload"]["status"] == "superseded", reply["payload"]


def test_supersede_with_new_text_appends_a_replacement_row(
    activity_ctx: CoreContext,
) -> None:
    """The other half of supersede: `new_text` inserts a replacement.

    The store links old.superseded_by -> the new row's id, so the audit trail
    ("what replaced this?") survives even though the old row left the active
    list. This is asserted directly because `agreement.list` cannot see it --
    the old row is exactly the one the list now hides.
    """
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)

        added = _send(ws, "agreement.add", {"text": "旧版：每天记一笔"})
        old_id = added["payload"]["agreement"]["agreement_id"]

        NEW_TEXT = "新版：每天记一笔，睡前确认"
        reply = _send(
            ws, "agreement.supersede",
            {"agreement_id": old_id, "text": NEW_TEXT},
        )
        assert reply["type"] == "agreement.state", reply["type"]
        assert reply["payload"]["status"] == "superseded", reply["payload"]
        new_id = reply["payload"]["new_id"]
        assert new_id, f"no replacement row was created: {reply['payload']}"

        # The replacement is active and carries the new text.
        listed = _send(ws, "agreement.list", {})
        ids = {a["agreement_id"]: a["text"] for a in listed["payload"]["agreements"]}
        assert ids.get(new_id) == NEW_TEXT, ids
        assert old_id not in ids, ids


def test_the_actor_field_is_normalized_and_fail_closed(activity_ctx: CoreContext) -> None:
    """`actor` has a closed vocabulary, an alias, and a reject path.

    `normalize_actor` (shared_project.py:60) strips, casefolds, aliases
    {"assistant", "sora"} -> "companion", and raises ValueError for anything
    outside {user, companion, system}. 22 call sites feed it, including
    `propose_agreement` and `supersede_agreement`, and nothing tested it.

    Three properties matter and are easy to get wrong independently:

    * the alias is what keeps "Sora said so" from being recorded as a *third
      party* -- her own action must land as `companion`;
    * casefolding means "User" and "USER" are the same actor, so a query that
      filters by actor cannot miss rows because of case;
    * the reject path is what fail-closed looks like: an unknown actor is an
      error, not a row with a garbage actor column.
    """
    from sora.application.shared_project import normalize_actor

    assert normalize_actor("user") == "user"
    assert normalize_actor("User") == "user"
    assert normalize_actor("  USER  ") == "user"
    assert normalize_actor("Sora") == "companion"
    assert normalize_actor("assistant") == "companion"
    assert normalize_actor("system") == "system"

    # Rejected: unknown names. The strip happens BEFORE the check, so
    # "companion " is accepted -- measured; the first version of this test
    # expected it to raise and was wrong about that.
    for bad in ("、", "sora\tfriend", "donald"):
        with pytest.raises(ValueError):
            normalize_actor(bad)

    # And through the agreement path: the alias lands in the stored row, and an
    # invalid actor is a domain error rather than a stored garbage value.
    client = _client(activity_ctx)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)
        added = _send(
            ws, "agreement.add",
            {"text": "她提出的约定", "actor": "Sora"},
        )
        assert added["type"] == "agreement.state", added["type"]
        assert added["payload"]["agreement"]["actor"] == "companion", (
            added["payload"]
        )

        bad = _send(ws, "agreement.add", {"text": "测试", "actor": "donald"})
        assert bad["type"] == "error", bad["type"]
        assert bad["payload"]["code"] == "agreement_error", bad["payload"]
