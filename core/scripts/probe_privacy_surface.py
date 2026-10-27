"""P-302 probe: what does a privacy vault actually protect on disk?

privacy-vault-does-not-encrypt-20261017.md §8 point 2 asked three questions and only
answered the first (the -wal file). The open ones were the OBJECT STORE and the
BACKUP PACKAGE: does a privacy vault leave those in plaintext too?

This runs offline (no Core, no WS) because both questions are about files: it writes
one sensitive object through LocalObjectStore and one backup, then looks for the
secret bytes on disk.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_p302"
PASSWORD = "correct horse battery staple"
SECRET = "我的秘密是豆豆三岁了"


def contains(path: pathlib.Path, needle: bytes) -> bool:
    if not path.exists():
        return False
    return needle in path.read_bytes()


async def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "src"))
    from sora.config import resolve_paths
    from sora.continuity.vault import Vault
    from sora.store.objects import LocalObjectStore

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    paths.ensure()

    vault = Vault(paths.vault_path)
    vault.create_privacy(PASSWORD)
    print(f"vault mode=privacy created; db={paths.db_path.exists()}")

    findings: dict = {"objects": None, "backup": None}

    from sora.store import apply_migrations, create_engine

    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    store = LocalObjectStore(paths=paths, engine=engine, vault=vault)
    try:
        ref = await store.put_bytes(
            SECRET.encode("utf-8"), media_type="text/plain"
        )
        from sora.store.objects import object_path_for

        obj_path = object_path_for(paths.objects, ref.object_key)
        leak = contains(obj_path, SECRET.encode("utf-8"))
        findings["objects"] = {
            "key_prefix": ref.object_key.split(":")[0],
            "sensitivity": ref.sensitivity,
            "encryption_state": ref.encryption_state,
            "path": str(obj_path.relative_to(paths.root)),
            "plaintext_on_disk": leak,
        }
        print(f"objects: {json.dumps(findings['objects'], ensure_ascii=False)}")
    except Exception as exc:  # noqa: BLE001
        findings["objects"] = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"objects: ERROR {findings['objects']}")

    # Backups: make one and look for the secret inside the archive/database copy.
    try:
        from sora.store.backup import create_backup
        from sora.store.db import dispose_engine
        async with engine.begin() as conn:
            from sqlalchemy import text as sql_text

            await conn.execute(
                sql_text(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                    "VALUES ('m1', 'c1', 'user', :c, '2026-10-28T00:00:00+00:00')"
                ),
                {"c": SECRET},
            )
        await dispose_engine(engine)
        info = create_backup(paths)
        bid = str(info.get("backup_id") or info.get("id") or "")
        db_copy = paths.backups / f"state-{bid}.db"
        if not db_copy.exists():
            candidates = sorted(paths.backups.glob("*.db"))
            db_copy = candidates[-1] if candidates else db_copy
        leak = contains(db_copy, SECRET.encode("utf-8"))
        findings["backup"] = {
            "backup_id": bid,
            "file": db_copy.name,
            "plaintext_on_disk": leak,
            "is_plaintext_sqlite": (
                db_copy.read_bytes()[:15] == b"SQLite format 3" if db_copy.exists() else None
            ),
        }
        print(f"backup: {json.dumps(findings['backup'], ensure_ascii=False)}")
    except Exception as exc:  # noqa: BLE001
        findings["backup"] = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"backup: ERROR {findings['backup']}")

    print(f"PROBE_RESULT {json.dumps(findings, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))