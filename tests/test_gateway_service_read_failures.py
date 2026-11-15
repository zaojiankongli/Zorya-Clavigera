# 网关的失败码只说「不可用」：原因（受损、被占、没权限）必须留在日志里。

from __future__ import annotations

import logging
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest_asyncio

from sora.gateway.config import GatewayConfig
from sora.gateway.service import LocalChannelGateway
from sora.store import create_engine, dispose_engine


class _BrokenStore:
    async def ensure_schema(self) -> None:
        raise RuntimeError("claim tables unreadable")

    async def recover(self) -> None:
        raise AssertionError("recover must not run when ensure_schema failed")


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "gateway-reading.db")
    yield eng
    await dispose_engine(eng)


def _gateway(engine, *, port: int = 0) -> LocalChannelGateway:
    ctx = SimpleNamespace(runs=object(), conversations=object())
    return LocalChannelGateway(ctx, engine, GatewayConfig(enabled=True, port=port))


async def test_unreadable_storage_is_logged(engine, caplog) -> None:
    """存储准备失败仍然报 storage_unavailable，但日志里要看得出原因。"""

    gateway = _gateway(engine)
    gateway.store = _BrokenStore()
    with caplog.at_level(logging.WARNING):
        error = await gateway._prepare_storage()

    assert error == "storage_unavailable"
    assert "storage preparation failed" in caplog.text


async def test_a_bind_conflict_is_logged(engine, caplog) -> None:
    """端口被占时状态是 bind_failed，日志里带端口号。"""

    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    port = holder.getsockname()[1]
    try:
        gateway = _gateway(engine, port=port)
        with caplog.at_level(logging.WARNING):
            await gateway._start_listener()
    finally:
        holder.close()

    assert gateway.error == "bind_failed"
    assert f"port {port}" in caplog.text
