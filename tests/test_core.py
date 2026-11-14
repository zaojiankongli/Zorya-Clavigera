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
    make_health_state,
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
        assert first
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
    """拼错的类型在信封边界就被 ValidationError 拒绝（Envelope.type 收紧）。

    线上路径：parse_envelope 抛 ValidationError、ipc/server 映射成
    bad_request。handle_command 的 unknown_command 兜底分支对程序化调用方
    仍然成立——用一个合法的 EventType（health.state 不在命令表）绕过边界。
    """
    from pydantic import ValidationError

    from sora.protocol import parse_envelope

    async def health() -> bool:
        return True

    ctx = CoreContext(token="secret", data_dir="x", health_fn=health)
    with pytest.raises(ValidationError):
        parse_envelope({"v": 1, "revision": 0, "type": "nope", "payload": {}})
    with pytest.raises(ValidationError):
        Envelope(type="nope", payload={})
    health_state = make_health_state(
        core_version="x", db_ok=True, providers={}, uptime_ms=0
    )
    reply = await handle_command(ctx, health_state)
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
