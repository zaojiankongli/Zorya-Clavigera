from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.conversation import ConversationStore
from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe
from sora.store.backup import create_backup, list_backups, verify_backup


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

    async def health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(
        token="wire-token",
        data_dir=str(paths.data),
        health_fn=health,
        care=care,
        identity=identity,
        backup_fns={
            "create": lambda: create_backup(paths),
            "list": lambda: list_backups(paths),
            "verify": lambda bid: verify_backup(paths, bid),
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


async def test_care_sensitive_ingest(setup) -> None:
    ctx, _ = setup
    started = await ctx.runs.send(conversation_id=None, text="我对熬夜比较敏感")
    task = ctx.runs._active.get(started["run_id"])
    if task:
        await task.task
    prefs = await ctx.care.list_preferences()
    assert any("熬夜" in p["topic"] for p in prefs)
