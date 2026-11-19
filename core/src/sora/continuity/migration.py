from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sora import __version__
from sora.config import AppPaths, resolve_paths
from sora.continuity.lineage import (
    INSTANCE_STATES,
    LineageRegistry,
    digest_db_file,
)
from sora.store.backup import ALL_MIGRATIONS, _connect, _reserve_timestamped_dir

PACKAGE_MANIFEST = "migration.manifest.json"
PACKAGE_STATE_DB = "state.db"
PACKAGE_OBJECTS = "objects"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hash_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = _sha256_file(p)
    return out


def _open_live_query_only(paths: AppPaths) -> sqlite3.Connection:
    """query_only instead of mode=ro: a read-only URI cannot open a live WAL db.

    Opens through ``sora.store.backup._connect`` so an encrypted database is
    read with its page key: a keyless open answers "file is not a database" and
    would break migration packaging for vault users.
    """
    conn = _connect(paths.db_path)
    conn.execute("PRAGMA query_only=ON")
    return conn


async def prepare_migration(
    paths: AppPaths,
    lineage: LineageRegistry,
    *,
    note: str = "",
) -> dict[str, Any]:
    """Old-device side of the Migrate flow (spec §4 steps 1-4, v1 local).

    Builds a migration package (consistent state.db + objects + signed-off
    manifest with root hash) and a one-time handoff token whose plaintext is
    returned exactly once; only its hash is stored. The local instance moves
    to ``quiescing``; it becomes ``transferred``/``retired`` when the user
    retires it after the new device accepts.

    The package is unencrypted in v1: transport encryption is the user's
    responsibility (documented, not hidden).
    """
    manifest_live = await lineage.manifest()
    if manifest_live is None:
        return {"prepared": False, "error": "lineage not initialized"}
    state = manifest_live.get("instance_state", "active")
    if state != "active":
        return {
            "prepared": False,
            "error": f"instance state is {state!r}; only 'active' instances can migrate",
        }

    # Two prepares in the same second must not share a package directory; the
    # second would overwrite the first package's database and manifest.
    package_dir = _reserve_timestamped_dir(paths, "migration", datetime.now(UTC))

    # Everything below is blocking I/O or hashing: the SQLite backup API, a tree
    # copy and a SHA-256 pass over every packaged file. Run inline, that stalled the
    # event loop for the whole duration - measured max loop lag 437 ms on a 64 MiB
    # objects tree, during which no WS read, streamed delta or background task could
    # run. It is moved to a worker thread so the loop stays responsive.
    def _build_package() -> None:
        # Source opens with the page key (encrypted vaults); the package copy is
        # deliberately plaintext -- v1 states the package is unencrypted and
        # transport protection is the user's, so encrypting it here would change
        # a documented contract rather than fix this connection.
        src = _connect(paths.db_path)
        try:
            out = sqlite3.connect(str(package_dir / PACKAGE_STATE_DB))
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            src.close()

        objects_src = paths.objects
        if objects_src.exists() and any(objects_src.iterdir()):
            shutil.copytree(objects_src, package_dir / PACKAGE_OBJECTS, dirs_exist_ok=True)

    await asyncio.to_thread(_build_package)

    # Keep the one-time token safe to pass as a separate argparse value:
    # token_urlsafe may begin with "-" and argparse would treat that as an
    # option instead of the value for --migrate-token.
    token = "sora_" + secrets.token_urlsafe(32)
    files = await asyncio.to_thread(_hash_tree, package_dir)
    manifest = {
        "kind": "migration_package",
        "created_at": _utc_now(),
        "core_version": __version__,
        "note": "package is unencrypted in v1; protect it in transit",
        "encryption": "none",
        "lineage": {
            "character_id": manifest_live.get("character_id"),
            "lineage_id": manifest_live.get("lineage_id"),
            "instance_id": manifest_live.get("instance_id"),
            "branch_id": manifest_live.get("branch_id"),
            "writer_epoch": int(manifest_live.get("writer_epoch", 0)),
            "instance_state": state,
        },
        "migrations_expected": ALL_MIGRATIONS,
        "state_root_hash": digest_db_file(package_dir / PACKAGE_STATE_DB),
        "files": files,
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
    }
    (package_dir / PACKAGE_MANIFEST).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    reason = "migration prepared" + (f": {note}" if note else "")
    marked = await lineage.set_instance_state("quiescing", reason=reason)
    return {
        "prepared": True,
        "package_dir": str(package_dir),
        "manifest": manifest,
        # plaintext token is shown once; never persisted
        "handoff_token": token,
        "instance_state": marked.get("instance_state"),
    }


def verify_migration_package(package_dir: Path, token: str) -> dict[str, Any]:
    """New-device side, step 5: validate package before anything is installed.

    Checks the one-time token, every file hash, and the state root hash.
    Read-only; installs nothing.
    """
    man_path = package_dir / PACKAGE_MANIFEST
    if not man_path.exists():
        return {"ok": False, "errors": ["manifest missing"]}
    try:
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"ok": False, "errors": [f"manifest unreadable: {exc}"]}
    if manifest.get("kind") != "migration_package":
        return {"ok": False, "errors": ["not a migration package"]}
    errors: list[str] = []
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    if token_hash != manifest.get("token_hash"):
        errors.append("handoff token mismatch")
    files = manifest.get("files", {})
    for rel, expected in files.items():
        p = package_dir / rel
        if not p.exists():
            errors.append(f"missing file: {rel}")
            continue
        if _sha256_file(p) != expected:
            errors.append(f"hash mismatch: {rel}")
    state_db = package_dir / PACKAGE_STATE_DB
    if state_db.exists() and manifest.get("state_root_hash"):
        # 被改坏的包可能连 schema 都读不出来：这同样是拒绝的理由，不是异常。
        try:
            actual_root = digest_db_file(state_db)
        except sqlite3.DatabaseError:
            errors.append("state root hash unreadable")
        else:
            if actual_root != manifest.get("state_root_hash"):
                errors.append("state root hash mismatch")
    return {
        "ok": not errors,
        "errors": errors,
        "lineage": manifest.get("lineage"),
        "state_root_hash": manifest.get("state_root_hash"),
        "created_at": manifest.get("created_at"),
        "encryption": manifest.get("encryption"),
    }


def accept_migration(
    paths: AppPaths,
    package_dir: Path,
    token: str,
    *,
    device_note: str = "",
) -> dict[str, Any]:
    """New-device side, steps 5-6: verify then install as the new active writer.

    Boot-time/library operation for a FRESH data dir (the running core must not
    be pointed at this dir yet). Refuses any target that already has a live db:
    replacing an existing instance is Restore's job, not migration's.
    """
    if paths.db_path.exists():
        return {
            "accepted": False,
            "error": (
                "target data dir already has a database; "
                "migration accepts into a fresh install only"
            ),
        }
    check = verify_migration_package(package_dir, token)
    if not check.get("ok"):
        return {"accepted": False, "error": "package verification failed", "verify": check}

    # 包里有没有 lineage 身份，先在包上只读地确认：没有就什么都不装——
    # 装了再发现，目标位置就多出一个库，「只接受全新安装」的守卫会把重试挡掉。
    if not _packaged_has_lineage(package_dir / PACKAGE_STATE_DB):
        return {"accepted": False, "error": "packaged db has no lineage identity"}

    # step 6: new device becomes the active writer (epoch rotation) and records
    # the handoff receipt in the lineage history it inherited.
    receipt = {
        "kind": "handoff_receipt",
        "at": _utc_now(),
        "device_note": device_note,
        "package_root_hash": check.get("state_root_hash"),
    }
    # 先装到同目录的暂存名，epoch 改完才换到正式位置：中途出错（写 epoch 失败、
    # 磁盘满）不能在目标位置留下半装好的数据库。
    staging = paths.db_path.with_name(paths.db_path.name + ".accepting")
    staging.unlink(missing_ok=True)
    shutil.copy2(package_dir / PACKAGE_STATE_DB, staging)
    try:
        epoch = _activate_accepted_db(staging, receipt)
        os.replace(staging, paths.db_path)
    finally:
        staging.unlink(missing_ok=True)
    objects_src = package_dir / PACKAGE_OBJECTS
    if objects_src.exists():
        shutil.copytree(objects_src, paths.objects, dirs_exist_ok=True)

    return {
        "accepted": True,
        "new_writer_epoch": epoch,
        "lineage": check.get("lineage"),
        "receipt": receipt,
    }


def _packaged_has_lineage(db_path: Path) -> bool:
    """包里到底有没有 lineage 身份：读一下就关，什么都不改。"""

    try:
        conn = _connect(db_path)
    except sqlite3.Error:
        return False
    try:
        try:
            row = conn.execute(
                "SELECT value FROM app_meta WHERE key = 'lineage.writer_epoch'"
            ).fetchone()
        except sqlite3.Error:
            return False
    finally:
        conn.close()
    return row is not None


def _activate_accepted_db(db_path: Path, receipt: dict[str, Any]) -> int:
    """把这台机器变成活跃写入者（epoch 轮换）并记下交接回执。"""

    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'lineage.writer_epoch'"
        ).fetchone()
        if row is None:
            raise RuntimeError("packaged db has no lineage identity")
        epoch = int(row[0] or "0") + 1
        conn.execute(
            "UPDATE app_meta SET value = :v WHERE key = 'lineage.writer_epoch'",
            {"v": str(epoch)},
        )
        conn.execute(
            "UPDATE app_meta SET value = :v WHERE key = 'lineage.instance_state'",
            {"v": "active"},
        )
        history_row = conn.execute(
            "SELECT value FROM app_meta WHERE key = 'lineage.history'"
        ).fetchone()
        history: list[dict[str, Any]] = []
        if history_row is not None:
            try:
                history = json.loads(history_row[0])
            except json.JSONDecodeError:
                history = []
        history.append(receipt)
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES ('lineage.history', :v) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            {"v": json.dumps(history, ensure_ascii=False)},
        )
        conn.commit()
        return epoch
    finally:
        conn.close()


def migration_states() -> tuple[str, ...]:
    return INSTANCE_STATES


# --- frozen-exe CLI helpers (no-Python machines run these via sora-core.exe) ---


def run_accept_cli(
    data_dir: Path, package_dir: Path, token: str, *, note: str = ""
) -> dict[str, Any]:
    """`sora-core --migrate-accept`: receive a package on a fresh machine."""
    paths = resolve_paths(data_dir=data_dir)
    paths.ensure()
    return accept_migration(paths, package_dir, token, device_note=note or "cli")


async def run_prepare_cli(data_dir: Path, *, note: str = "") -> dict[str, Any]:
    """`sora-core --migrate-prepare`: build a package from an existing install."""
    from sora.store import apply_migrations, create_engine, dispose_engine

    paths = resolve_paths(data_dir=data_dir)
    paths.ensure()
    engine = await create_engine(paths.db_path)
    try:
        await apply_migrations(engine)
        lineage = LineageRegistry(engine)
        await lineage.ensure()
        return await prepare_migration(paths, lineage, note=note)
    finally:
        await dispose_engine(engine)