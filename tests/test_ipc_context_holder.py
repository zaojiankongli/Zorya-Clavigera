"""The IPC layer must serve whatever context the runtime currently has.

Slice S2 needs this. During a sealed boot Core serves a MINIMAL context (a privacy
vault has no key at startup), and when the user unlocks, the fully assembled
runtime replaces it IN THE SAME PROCESS. Two properties have to hold, and both are
asserted here because neither is visible from a static reading:

* every request and every command reads the CURRENT context -- a context captured
  when the app was built would keep answering from the sealed one forever; and
* a WebSocket opened during the sealed window survives the swap: its push emitter
  moves to the new context, or the client keeps getting replies while silently
  receiving no events at all.
"""

from __future__ import annotations

import pathlib
from uuid import uuid4

from starlette.testclient import TestClient

from sora.ipc import CoreContext, create_ipc_app
from sora.ipc.server import CoreContextHolder, create_ipc_app_over

TOKEN = "holder-test-token"


def _ctx(tmp_path: pathlib.Path, provider: str) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        providers={"chat": provider},
    )


def test_create_ipc_app_still_takes_a_plain_context(tmp_path: pathlib.Path) -> None:
    """The long-standing entry point must keep working.

    Every existing call site passes a plain CoreContext; a holder-only signature
    would have rewritten ~95 of them for no behavioural gain.
    """
    client = TestClient(create_ipc_app(_ctx(tmp_path, "offline")))
    assert client.get("/health").json()["providers"] == {"chat": "offline"}


def test_a_holder_swap_is_visible_to_http_requests(tmp_path: pathlib.Path) -> None:
    holder = CoreContextHolder(_ctx(tmp_path, "offline"))
    client = TestClient(create_ipc_app_over(holder))
    assert client.get("/health").json()["providers"] == {"chat": "offline"}
    holder.current = _ctx(tmp_path, "configured")
    assert client.get("/health").json()["providers"] == {"chat": "configured"}, (
        "the handler captured the context when the app was built"
    )


def test_a_swap_under_an_open_socket_moves_the_target_and_the_emitter(
    tmp_path: pathlib.Path,
) -> None:
    """The property a sealed boot depends on: the socket survives the swap."""
    before = _ctx(tmp_path, "offline")
    after = _ctx(tmp_path, "configured")
    holder = CoreContextHolder(before)
    client = TestClient(create_ipc_app_over(holder))

    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json({"v": 1, "revision": 0, "type": "health.get", "payload": {}})
        assert ws.receive_json()["payload"]["providers"] == {"chat": "offline"}

        # What complete() does once the vault is unlocked: install the assembled
        # runtime. The connection is NOT reopened.
        holder.current = after

        ws.send_json({"v": 1, "revision": 0, "type": "health.get", "payload": {}})
        assert ws.receive_json()["payload"]["providers"] == {"chat": "configured"}, (
            "a command sent after the swap must run against the NEW context"
        )

        # White-box on purpose, and INSIDE the connection: moving the emitter IS
        # the mechanism under test, and closing the socket removes it again (the
        # finally clause), so asserting after the block would prove nothing.
        assert len(before._emitters) == 0, "the emitter stayed on the replaced context"
        assert len(after._emitters) == 1, "the emitter was not moved to the new context"


def test_swap_moves_live_emitters_and_is_idempotent(tmp_path: pathlib.Path) -> None:
    """U3: the API a sealed boot actually calls is `holder.swap()`, not `.current =`.

    The earlier test in this file assigns `holder.current` directly, which exercises
    the per-message re-attach in the read loop. Production uses `swap()`, whose whole
    job is to carry live push emitters over BEFORE the next message arrives -- the
    vault.state that reports a finished conversion could otherwise be appended to a
    context nobody reads. Nothing asserted `swap()` itself; this does.
    """
    before = _ctx(tmp_path, "offline")
    after = _ctx(tmp_path, "configured")
    pushed: list[tuple[str, dict]] = []

    async def hook(type_: str, payload: dict, seq: int) -> None:
        pushed.append((type_, payload))

    before.add_emitter(hook)
    holder = CoreContextHolder(before)

    holder.swap(after)
    assert before._emitters == [], "swap left the emitter on the replaced context"
    assert after._emitters == [hook], "swap did not carry the live emitter over"

    # The read loop may run swap again defensively; add_emitter de-duplicates.
    holder.swap(after)
    assert after._emitters == [hook], "a repeated swap duplicated the emitter"

    # Swapping back moves it with the current context again.
    holder.swap(before)
    assert after._emitters == []
    assert before._emitters == [hook]


def test_swap_under_an_open_socket_keeps_commands_and_the_emitter(
    tmp_path: pathlib.Path,
) -> None:
    """The production path: `swap()` while a sealed-window socket is open."""
    before = _ctx(tmp_path, "offline")
    after = _ctx(tmp_path, "configured")
    holder = CoreContextHolder(before)
    client = TestClient(create_ipc_app_over(holder))

    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json({"v": 1, "revision": 0, "type": "health.get", "payload": {}})
        assert ws.receive_json()["payload"]["providers"] == {"chat": "offline"}

        holder.swap(after)

        ws.send_json({"v": 1, "revision": 0, "type": "health.get", "payload": {}})
        assert ws.receive_json()["payload"]["providers"] == {"chat": "configured"}
        assert len(before._emitters) == 0
        assert len(after._emitters) == 1
