from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora import __version__
from sora.config import PROVIDER_STATUS, PROTOCOL_V, AppPaths, resolve_paths
from sora.ipc import CoreContext, create_ipc_app, generate_token, redact_token
from sora.store import (
    apply_migrations,
    create_engine,
    dispose_engine,
    health_probe,
    write_app_meta,
)

logger = logging.getLogger("sora")


@dataclass(slots=True)
class CoreHandle:
    paths: AppPaths
    token: str
    host: str
    port: int
    engine: AsyncEngine
    server: uvicorn.Server


async def open_store(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
) -> tuple[AppPaths, AsyncEngine, list[str]]:
    paths = resolve_paths(data_dir, cache_dir, log_dir).ensure()
    engine = await create_engine(paths.db_path)
    applied = await apply_migrations(engine)
    await write_app_meta(engine, core_version=__version__, protocol_v=PROTOCOL_V)
    return paths, engine, applied


def build_app(ctx: CoreContext) -> object:
    return create_ipc_app(ctx)


async def run_forever(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    paths, engine, applied = await open_store(
        data_dir=data_dir,
        cache_dir=cache_dir,
        log_dir=log_dir,
    )
    auth_token = token or generate_token()

    async def _health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(token=auth_token, data_dir=str(paths.data), health_fn=_health)
    app = create_ipc_app(ctx)
    config = uvicorn.Config(app, host=host, port=port, log_level="info", ws="websockets")
    server = uvicorn.Server(config)

    print(
        f"SORA_CORE_READY version={__version__} protocol_v={PROTOCOL_V} "
        f"token={auth_token} data_dir={paths.data} "
        f"migrations={','.join(applied) or 'none'}",
        flush=True,
    )
    logger.info(
        "starting core providers=%s redacted_token=%s",
        PROVIDER_STATUS,
        redact_token(auth_token),
    )
    try:
        await server.serve()
    finally:
        await dispose_engine(engine)


def stop(handle: CoreHandle) -> None:
    handle.server.should_exit = True


async def wait_closed(server: uvicorn.Server) -> None:
    while not server.should_exit:
        await asyncio.sleep(0.05)
