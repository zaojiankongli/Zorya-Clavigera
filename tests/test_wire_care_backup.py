from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.conversation import ConversationStore
from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity.lineage import LineageRegistry
from sora.continuity.migration import prepare_migration, verify_migration_package
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe
from sora.store.backup import (
    create_backup,
    list_backups,
    open_backup_read_only,
    stage_restore,
    verify_backup,
)


@pytest_asyncio.fixture
async def setup(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    care = CareStore(engine)
    identity = IdentityEvolutionStore(engine)
    reflection = ReflectionStore(engine)
    cognition = CognitionStore(engine)
    store = ConversationStore(engine)
    lineage = LineageRegistry(engine)
    await lineage.ensure()

    async def health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(
        token="wire-token",
        data_dir=str(paths.data),
        health_fn=health,
        care=care,
        identity=identity,
        lineage=lineage,
        migration_fns={
            "prepare": lambda note="": prepare_migration(paths, lineage, note=note),
            "verify": lambda package_dir, token: verify_migration_package(package_dir, token),
        },
        backup_fns={
            "create": lambda: create_backup(paths),
            "list": lambda: list_backups(paths),
            "verify": lambda bid: verify_backup(paths, bid),
            "restore": lambda bid, confirm_overwrite=False: stage_restore(
                paths, bid, confirm_overwrite=confirm_overwrite
            ),
            "inspect": lambda bid: open_backup_read_only(paths, bid),
        },
        paths=paths,
        voice_profile="disabled",
    )
    ctx.runs = RunController(
        store,
        OfflineModel(),
        emit=ctx.emit,
        cognition=cognition,
        care=care,
        reflection=reflection,
    )
    yield ctx, paths
    await dispose_engine(engine)


def test_diag_and_backup_ws(setup) -> None:
    ctx, _ = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wire-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json({"v": 1, "revision": 0, "type": "diag.get", "payload": {}})
        diag = ws.receive_json()
        assert diag["type"] == "diag.state"
        assert diag["payload"]["db_ok"] is True
        assert diag["payload"]["voice_profile"] == "disabled"
        ws.send_json({"v": 1, "revision": 0, "type": "backup.create", "payload": {}})
        b = ws.receive_json()
        assert b["type"] == "backup.state"
        assert b["payload"]["backup"]["database_hash"]
        bid = b["payload"]["backup"]["backup_id"]
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "backup.verify",
                "payload": {"backup_id": bid},
            }
        )
        v = ws.receive_json()
        assert v["payload"]["verify"]["ok"] is True
        ws.send_json({"v": 1, "revision": 0, "type": "care.pref.list", "payload": {}})
        care = ws.receive_json()
        assert care["type"] == "care.state"
        assert "不替代" in care["payload"]["boundary"]


def test_lineage_restore_inspect_ws(setup) -> None:
    ctx, _ = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wire-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json({"v": 1, "revision": 0, "type": "lineage.get", "payload": {}})
        lg = ws.receive_json()
        assert lg["type"] == "lineage.state"
        man = lg["payload"]["manifest"]
        for key in ("lineage_id", "instance_id", "device_id", "branch_id"):
            assert man[key]
        assert lg["payload"]["state_digest"]
        ws.send_json({"v": 1, "revision": 0, "type": "backup.create", "payload": {}})
        b = ws.receive_json()
        bid = b["payload"]["backup"]["backup_id"]
        ws.send_json(
            {"v": 1, "revision": 0, "type": "backup.inspect", "payload": {"backup_id": bid}}
        )
        insp = ws.receive_json()
        assert insp["payload"]["inspect"]["ok"] is True
        assert insp["payload"]["inspect"]["read_only"] is True
        assert insp["payload"]["inspect"]["lineage"]["lineage_id"] == man["lineage_id"]
        ws.send_json({"v": 1, "revision": 0, "type": "fork.detect", "payload": {"backup_id": bid}})
        fk = ws.receive_json()
        assert fk["type"] == "lineage.state"
        check = fk["payload"]["fork_check"]
        assert check["relation"] == "identical"
        assert check["fork"] is False
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "backup.restore",
                "payload": {"backup_id": bid},
            }
        )
        rs = ws.receive_json()
        assert rs["payload"]["restore"]["staged"] is True
        assert rs["payload"]["restore"]["restart_required"] is True


def test_lineage_fork_ws(setup) -> None:
    ctx, _ = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wire-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "lineage.fork",
                "payload": {"reason": "两台电脑各自生活"},
            }
        )
        fk = ws.receive_json()
        assert fk["type"] == "lineage.state"
        assert fk["payload"]["manifest"]["writer_epoch"] == 2
        history = fk["payload"]["manifest"]["history"]
        assert any(h["kind"] == "fork" and h["reason"] == "两台电脑各自生活" for h in history)


async def test_care_sensitive_ingest(setup) -> None:
    ctx, _ = setup
    started = await ctx.runs.send(conversation_id=None, text="我对熬夜比较敏感")
    task = ctx.runs._active.get(started["run_id"])
    if task:
        await task.task
    prefs = await ctx.care.list_preferences()
    assert any("熬夜" in p["topic"] for p in prefs)

def test_migration_prepare_verify_retire_ws(setup) -> None:
    ctx, _ = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wire-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {"v": 1, "revision": 0, "type": "migration.prepare", "payload": {"note": "换新电脑"}}
        )
        prep = ws.receive_json()
        assert prep["type"] == "migration.state"
        assert prep["payload"]["prepared"] is True
        token = prep["payload"]["handoff_token"]
        assert token
        assert prep["payload"]["instance_state"] == "quiescing"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "migration.verify",
                "payload": {"package_dir": prep["payload"]["package_dir"], "token": token},
            }
        )
        ver = ws.receive_json()
        assert ver["payload"]["verify"]["ok"] is True
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "lineage.retire",
                "payload": {"reason": "新设备已确认接收"},
            }
        )
        ret = ws.receive_json()
        assert ret["type"] == "lineage.state"
        assert ret["payload"]["manifest"]["instance_state"] == "retired"


def test_identity_snapshot_is_read_only_ws(setup) -> None:
    """identity.snapshot reads the current version; only identity.drift writes one."""
    ctx, _ = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "wire-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        snap = {"v": 1, "revision": 0, "type": "identity.snapshot", "payload": {}}
        ws.send_json(snap)
        empty = ws.receive_json()
        assert empty["type"] == "identity.state"
        assert empty["payload"]["snapshot"] is None
        ws.send_json(
            {"v": 1, "revision": 0, "type": "identity.drift", "payload": {"stance": "稳重 倾听"}}
        )
        assert ws.receive_json()["payload"]["version"] == 1
        ws.send_json(snap)
        ws.send_json(snap)
        first, second = ws.receive_json(), ws.receive_json()
        assert first["payload"]["snapshot"]["stance"] == "稳重 倾听"
        assert first["payload"]["snapshot"]["version"] == 1
        assert second["payload"]["snapshot"]["version"] == 1  # reading never appends
