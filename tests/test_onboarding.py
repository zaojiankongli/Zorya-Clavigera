from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio

from sora.application.onboarding import OnboardingError, OnboardingService, OnboardingState
from sora.config import resolve_paths
from sora.continuity.vault import Vault, VaultLockedError
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


@pytest_asyncio.fixture
async def service(app_paths):
    engine = await create_engine(app_paths.db_path)
    await apply_migrations(engine)
    vault = Vault(app_paths.vault_path)
    svc = OnboardingService(engine=engine, paths=app_paths, vault=vault, sqlite_vec="disabled")
    await svc.ensure_schema()
    yield svc, vault, engine
    await dispose_engine(engine)


async def test_initial_state(service) -> None:
    svc, vault, _ = service
    snap = await svc.snapshot()
    assert snap.state == OnboardingState.INSTALL_READY.value
    assert snap.vault_exists is False
    assert snap.providers["chat"] == "disabled"
    assert snap.nickname is None


async def test_set_vault_privacy_and_nickname(service) -> None:
    svc, vault, _ = service
    snap = await svc.set_vault(mode="privacy", password="pw-123")
    assert snap.state == OnboardingState.VAULT_READY.value
    assert snap.vault_exists is True
    assert snap.vault_mode == "privacy"
    snap = await svc.set_nickname(nickname="  小空  ")
    assert snap.nickname == "小空"
    snap = await svc.skip_nickname()
    assert snap.nickname is None


async def test_cannot_duplicate_vault(service) -> None:
    svc, _, _ = service
    await svc.set_vault(mode="privacy", password="pw")
    with pytest.raises(OnboardingError):
        await svc.set_vault(mode="privacy", password="pw2")


async def test_privacy_requires_password(service) -> None:
    svc, _, _ = service
    with pytest.raises(OnboardingError):
        await svc.set_vault(mode="privacy", password=None)
    with pytest.raises(OnboardingError):
        await svc.set_vault(mode="privacy", password="")


async def test_complete_requires_capabilities_ack(service) -> None:
    svc, _, _ = service
    await svc.set_vault(mode="privacy", password="pw")
    with pytest.raises(OnboardingError):
        await svc.complete()
    snap = await svc.ack_capabilities()
    assert snap.state == OnboardingState.CAPABILITY_SELECTED.value
    snap = await svc.complete()
    assert snap.state == OnboardingState.COMPLETED.value


async def test_ack_requires_vault(service) -> None:
    svc, _, _ = service
    with pytest.raises(OnboardingError):
        await svc.ack_capabilities()


@pytest.mark.skipif(os.name != "nt", reason="convenience DPAPI is Windows-only")
async def test_convenience_mode_windows(service) -> None:
    svc, vault, _ = service
    snap = await svc.set_vault(mode="convenience")
    assert snap.vault_mode == "convenience"
    assert vault.state.value == "unlocked"
    vault.lock()
    with pytest.raises(VaultLockedError):
        _ = vault.vmk


async def test_ws_onboarding_flow(service) -> None:
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app
    from sora.store import health_probe

    svc, _vault, engine = service

    async def health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(
        token="tok",
        data_dir=str(svc._paths.data),
        health_fn=health,
        onboarding=svc,
    )
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "tok"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json({"v": 1, "revision": 0, "type": "onboarding.status", "payload": {}})
        st = ws.receive_json()
        assert st["type"] == "onboarding.state"
        assert st["payload"]["state"] == "install_ready"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "onboarding.set_vault",
                "payload": {"mode": "privacy", "password": "pw"},
            }
        )
        st = ws.receive_json()
        assert st["payload"]["state"] == "vault_ready"
        ws.send_json({"v": 1, "revision": 0, "type": "onboarding.ack_capabilities", "payload": {}})
        st = ws.receive_json()
        assert st["payload"]["state"] == "capability_selected"
        ws.send_json({"v": 1, "revision": 0, "type": "onboarding.complete", "payload": {}})
        st = ws.receive_json()
        assert st["payload"]["state"] == "completed"

        # Same-type responses and command errors must resolve only their caller.
        first, second, invalid = (str(uuid4()) for _ in range(3))
        for request_id, command in (
            (first, "onboarding.status"),
            (second, "onboarding.status"),
            (invalid, "not.a.command"),
        ):
            ws.send_json({"v": 1, "id": request_id, "type": command, "payload": {}})
        for request_id, reply_type in (
            (first, "onboarding.state"),
            (second, "onboarding.state"),
            (invalid, "error"),
        ):
            reply = ws.receive_json()
            assert reply["reply_to"] == request_id
            assert reply["type"] == reply_type

async def test_a_vault_created_outside_the_wizard_recovers_to_vault_ready(service) -> None:
    """保险柜在向导之外建好（转换、旧版本）时，读快照要把状态补成 vault_ready。

    这一条只补状态，不替人挑模式：vault_mode 仍来自保险柜自己的读数。
    """

    svc, vault, _ = service
    vault.create_convenience()
    snap = await svc.snapshot()
    assert snap.state == OnboardingState.VAULT_READY.value
    assert snap.vault_exists is True
    assert snap.vault_mode == "convenience"
    # 已写回：再读一次仍是 vault_ready，不需要再补。
    assert (await svc.snapshot()).state == OnboardingState.VAULT_READY.value
