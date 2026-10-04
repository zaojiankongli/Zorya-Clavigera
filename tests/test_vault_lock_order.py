"""Sealing the vault has an order, and the order is the safety property.

Design §6.2: invalidate, then cancel, then unload the key. The code once did the
opposite -- it locked (unloading the VMK) and only then closed the dispatch gate
-- which left a window where the key was already gone but a stamp with a
matching generation was still honoured. A step dispatched in that window was
authorised against a key that no longer existed, and surfaced as a confusing
provider error rather than a clean refusal.

Asserting only the end state would not catch this: after both calls the vault is
locked and the gate is shut either way. So these tests record the *sequence*.

The second property is fail-closed behaviour: if the unlock never happens, the
gate must not reopen by itself.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity_execution import AuthorityStamp, StepCoordinator
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "lock-order-token"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "lockorder.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


def _ctx(engine, coordinator: StepCoordinator) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        step_coordinator=coordinator,
    )


def _call(client: TestClient, type_: str, payload: dict) -> dict:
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
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload}
        )
        return ws.receive_json()


@pytest.mark.asyncio
async def test_the_gate_closes_before_the_key_is_unloaded(engine) -> None:
    """The ordering, observed rather than assumed.

    A recording coordinator and a recording vault service let the two effects be
    compared. If the lock ever runs first again, this fails.
    """

    calls: list[str] = []
    coordinator = StepCoordinator()

    async def spy_invalidate(*, reason: str, close: bool = False) -> None:
        calls.append("invalidate")

    coordinator.invalidate = spy_invalidate  # type: ignore[method-assign]

    ctx = _ctx(engine, coordinator)

    async def fake_lock(*, reason: str = "manual"):
        # Stands in for the real lock, whose job at this point in the sequence
        # is exactly this: drop the VMK.
        calls.append("unload")
        from sora.application.vault_service import VaultStatus

        return VaultStatus(True, "sealed", None, None)

    ctx.vault_service = type("FakeVaultService", (), {"lock": staticmethod(fake_lock)})()  # type: ignore[attr-defined]

    client = TestClient(create_ipc_app(ctx))
    with client:
        reply = _call(client, "vault.lock", {"reason": "manual"})

    assert reply["type"] == "vault.state", reply
    assert calls == ["invalidate", "unload"], f"顺序错了：{calls}"


@pytest.mark.asyncio
async def test_locking_closes_the_gate_for_a_matching_stamp(engine) -> None:
    """End state: after a seal, nothing that was authorised may proceed.

    The stamp is built from the current generation on purpose -- a plain bump
    would let it through, and the point of ``close=True`` is that a coincidental
    match is not permission.
    """

    coordinator = StepCoordinator()
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    assert coordinator.permits(stamp) is True

    await coordinator.invalidate(reason="vault_lock", close=True)
    assert coordinator.permits(stamp) is False
    assert coordinator.closing is True


@pytest.mark.asyncio
async def test_a_failed_lock_leaves_the_gate_shut(engine) -> None:
    """Fail-closed: a lock that raises must not leave dispatch open."""

    from sora.application.vault_service import VaultServiceError

    coordinator = StepCoordinator()
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    ctx = _ctx(engine, coordinator)

    class FailingVault:
        @staticmethod
        def status():  # type: ignore[no-untyped-def]
            raise VaultServiceError("no vault here")

        @staticmethod
        async def lock(*, reason: str = "manual"):  # type: ignore[no-untyped-def]
            raise VaultServiceError("vault not found")

    ctx.vault_service = FailingVault()  # type: ignore[attr-defined]

    client = TestClient(create_ipc_app(ctx))
    with client:
        reply = _call(client, "vault.lock", {"reason": "manual"})

    assert reply["type"] == "error", reply
    # The gate was closed before the failure, and stays closed.
    assert coordinator.permits(stamp) is False
    assert coordinator.closing is True
    assert coordinator.last_reason == "vault_lock"


@pytest.mark.asyncio
async def test_the_gate_does_not_reopen_by_itself(engine) -> None:
    """Only a deliberate new generation may reopen dispatch.

    If closing were a flag the heartbeat could clear, "locked" would be a
    suggestion. Nothing clears it here but ``invalidate`` with ``close=False``.
    """

    import asyncio

    coordinator = StepCoordinator()
    await coordinator.invalidate(reason="vault_lock", close=True)
    stamp = AuthorityStamp("c1", "r1", 1, coordinator.generation)
    for _ in range(5):
        # Interleave other activity: a bystander must not be able to reopen it.
        await coordinator.invalidate(reason="unrelated")
        await asyncio.sleep(0)
        assert coordinator.permits(stamp) is False, "无关的失效不能重开闸门"
