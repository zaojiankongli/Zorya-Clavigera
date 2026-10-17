from __future__ import annotations

import contextlib
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe
from sora.store.backup import _connect, create_backup, verify_backup


def _integrity_check(db_path: Path) -> str:
    """PRAGMA integrity_check via a short-lived connection; raises when not ok.

    ``_connect`` (not a bare ``sqlite3.connect``) so the check opens an
    encrypted database with its key: the upgrade drill runs on every start,
    including for vault users.
    """
    conn = _connect(db_path)
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        result = "; ".join(str(r[0]) for r in rows) or "no result"
    finally:
        conn.close()
    if result != "ok":
        raise RuntimeError(f"integrity_check: {result}")
    return result


async def run_upgrade_drill(data_dir: Path) -> dict[str, Any]:
    """M5 upgrade drill: snapshot before update, then idempotent migration replay.

    Steps: init-or-reuse db (seed one message when fresh) -> PRAGMA integrity_check
    -> create_backup snapshot -> re-run apply_migrations (replay; with the current
    idempotent migrations applied should be [], recorded as-is) -> health_probe
    -> verify_backup. Each step is recorded as {step, ok, detail}; a failing step
    records its error, skips the remaining steps and flips overall to False.
    All engines created here are always disposed.
    """
    steps: list[dict[str, Any]] = []
    engines: list[AsyncEngine] = []
    paths = resolve_paths(data_dir=data_dir)
    backup_id: str | None = None
    replay_engine: AsyncEngine | None = None
    failed = False

    def record(step: str, ok: bool, detail: Any) -> None:
        steps.append({"step": step, "ok": ok, "detail": detail})

    async def run_step(name: str, fn: Callable[[], Awaitable[Any]]) -> bool:
        nonlocal failed
        if failed:
            return False
        try:
            record(name, True, await fn())
            return True
        except Exception as exc:  # 演练自行上报失败详情，错误不向外传播
            failed = True
            record(name, False, f"{type(exc).__name__}: {exc}")
            return False

    async def init_db() -> dict[str, Any]:
        if paths.db_path.exists():
            return {"initialized": False, "db_path": str(paths.db_path)}
        engine = await create_engine(paths.db_path)
        engines.append(engine)
        await apply_migrations(engine)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO messages (id, role, content, created_at) "
                    "VALUES (:id, 'user', :content, :ts)"
                ),
                {
                    "id": f"upgrade-drill-{uuid.uuid4().hex}",
                    "content": "升级演练种子消息",
                    "ts": datetime.now(UTC).isoformat(),
                },
            )
        return {"initialized": True, "db_path": str(paths.db_path), "seeded_messages": 1}

    async def check_integrity() -> dict[str, Any]:
        return {"result": _integrity_check(paths.db_path)}

    async def snapshot() -> dict[str, Any]:
        nonlocal backup_id
        res = create_backup(paths)
        backup_id = str(res["backup_id"])
        return {"backup_id": backup_id, "database_hash": res["database_hash"]}

    async def replay_migrations() -> dict[str, Any]:
        nonlocal replay_engine
        engine = await create_engine(paths.db_path)
        engines.append(engine)
        replay_engine = engine
        applied = await apply_migrations(engine)
        # 如实记录重放结果：迁移幂等时 applied 为空列表，出现条目即说明有新迁移
        return {"applied": applied, "idempotent_replay": applied == []}

    async def probe() -> dict[str, Any]:
        if replay_engine is None:
            raise RuntimeError("no engine available for health probe")
        if not await health_probe(replay_engine):
            raise RuntimeError("health_probe returned False")
        return {"healthy": True}

    async def verify() -> dict[str, Any]:
        if backup_id is None:
            raise RuntimeError("no backup snapshot to verify")
        v = verify_backup(paths, backup_id)
        if not v.get("ok"):
            raise RuntimeError(f"verify_backup failed: {v}")
        return v

    try:
        await run_step("init_db", init_db)
        await run_step("integrity_check", check_integrity)
        await run_step("create_backup", snapshot)
        await run_step("replay_migrations", replay_migrations)
        await run_step("health_probe", probe)
        await run_step("verify_backup", verify)
    finally:
        for engine in engines:
            with contextlib.suppress(Exception):
                await dispose_engine(engine)

    return {
        "data_dir": str(paths.data),
        "steps": steps,
        "overall": not failed and all(s["ok"] for s in steps),
        "backup_id": backup_id,
    }
