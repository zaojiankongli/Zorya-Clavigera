from __future__ import annotations

import logging
from pathlib import Path

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora import __version__
from sora.application.onboarding import OnboardingService
from sora.config import PROTOCOL_V, PROVIDER_STATUS, AppPaths, resolve_paths
from sora.continuity.vault import Vault
from sora.ipc import CoreContext, create_ipc_app, generate_token, redact_token
from sora.store import (
    apply_migrations,
    create_engine,
    dispose_engine,
    health_probe,
    write_app_meta,
)

logger = logging.getLogger("sora")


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


async def run_forever(
    *,
    data_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
    enable_sqlite_vec: bool = False,
) -> None:
    import socket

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

    # Reserve a concrete port so the shell can read it from READY before accept loop.
    if port == 0:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, 0))
            port = int(probe.getsockname()[1])

    sqlite_vec_status: str | None = None
    from sora.store.vector import ensure_vec, is_enabled_from_env

    if enable_sqlite_vec or is_enabled_from_env():
        ok, version = await ensure_vec(engine)
        sqlite_vec_status = f"enabled:{version}" if ok else "unavailable"
    else:
        sqlite_vec_status = "disabled"

    async def _health() -> bool:
        return await health_probe(engine)

    vault = Vault(paths.vault_path)
    onboarding = OnboardingService(
        engine=engine,
        paths=paths,
        vault=vault,
        sqlite_vec=sqlite_vec_status,
    )
    await onboarding.ensure_schema()

    ctx = CoreContext(
        token=auth_token,
        data_dir=str(paths.data),
        health_fn=_health,
        sqlite_vec=sqlite_vec_status,
        onboarding=onboarding,
    )
    app = create_ipc_app(ctx)
    config = uvicorn.Config(app, host=host, port=port, log_level="info", ws="websockets")
    server = uvicorn.Server(config)

    print(
        f"SORA_CORE_READY version={__version__} protocol_v={PROTOCOL_V} "
        f"token={auth_token} host={host} port={port} data_dir={paths.data} "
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
