from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora import __version__
from sora.config import PROVIDER_STATUS
from sora.ipc import CoreContext
from sora.ipc.server import handle_command
from sora.protocol import (
    Envelope,
    make_error,
    make_health_get_command,
    make_hello_command,
    parse_envelope,
)
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def tmp_engine(tmp_path: Path):
    db = tmp_path / "state.db"
    engine = await create_engine(db)
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


async def test_migration_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    engine = await create_engine(db)
    try:
        first = await apply_migrations(engine)
        second = await apply_migrations(engine)
        assert first == [
            "0001_initial",
            "0002_assets",
            "0004_conversation",
            "0005_cognition",
            "0006_entity_attention",
            "0007_activity_agreements",
            "0008_embedding_outbox",
            "0009_appraisal_emotion",
            "0010_self_relationship",
            "0011_goals_decision",
            "0012_temporal_ritual",
            "0013_simulation",
            "0014_inner_life",
            "0015_shared_culture",
            "0016_world_learning",
            "0017_skill_growth",
            "0018_reflection_retention",
            "0019_care_identity",
        ]
        assert second == []
        assert await health_probe(engine)
    finally:
        await dispose_engine(engine)


async def test_hello_ack(tmp_engine) -> None:
    async def health() -> bool:
        return await health_probe(tmp_engine)

    ctx = CoreContext(token="secret", data_dir="C:/tmp/sora-data", health_fn=health)
    reply = await handle_command(ctx, make_hello_command())
    assert reply.type == "hello.ack"
    assert reply.payload["core_version"] == __version__
    assert reply.payload["protocol_v"] == 1


async def test_health_zero_providers(tmp_engine) -> None:
    async def health() -> bool:
        return await health_probe(tmp_engine)

    ctx = CoreContext(token="secret", data_dir="C:/tmp/sora-data", health_fn=health)
    reply = await handle_command(ctx, make_health_get_command())
    assert reply.type == "health.state"
    assert reply.payload["db_ok"] is True
    assert reply.payload["status"] == "ok"
    assert reply.payload["providers"] == PROVIDER_STATUS
    assert set(PROVIDER_STATUS.values()) == {"disabled"}


async def test_unknown_command(tmp_engine) -> None:
    async def health() -> bool:
        return True

    ctx = CoreContext(token="secret", data_dir="x", health_fn=health)
    reply = await handle_command(ctx, Envelope(type="nope", payload={}))
    assert reply.type == "error"
    assert reply.payload["code"] == "unknown_command"


def test_parse_envelope_json() -> None:
    raw = make_hello_command().model_dump_json()
    env = parse_envelope(raw)
    assert env.type == "hello"
    assert env.v == 1


def test_error_payload() -> None:
    err = make_error("bad_request", "invalid envelope")
    assert err.payload["code"] == "bad_request"


def test_protocol_fixtures_roundtrip() -> None:
    root = Path(__file__).resolve().parents[1]
    fixtures = root / "packages" / "protocol" / "fixtures"
    if not fixtures.exists():
        pytest.skip("fixtures not generated yet")
    for path in fixtures.glob("*.json"):
        env = parse_envelope(path.read_text(encoding="utf-8"))
        assert isinstance(env, Envelope)
        assert env.v == 1
