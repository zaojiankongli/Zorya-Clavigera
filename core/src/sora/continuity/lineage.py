from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

META_PREFIX = "lineage."

# Spec: docs/spec/instance-continuity-migration-v1.md §13 首版
LINEAGE_TABLES_FOR_DIGEST = (
    "messages",
    "events",
    "evidence_events",
    "episodes",
    "assertions",
)

# Identifiers cannot be bound parameters, so each digest count is a full literal
# statement instead of a table name formatted into a template. The table set above
# stays the declaration; indexing this dict raises KeyError for an undeclared table
# rather than silently interpolating one.
_DIGEST_COUNT_SQL = {
    "messages": "SELECT COUNT(*) FROM messages",
    "events": "SELECT COUNT(*) FROM events",
    "evidence_events": "SELECT COUNT(*) FROM evidence_events",
    "episodes": "SELECT COUNT(*) FROM episodes",
    "assertions": "SELECT COUNT(*) FROM assertions",
}

# Spec §10 退役状态机
INSTANCE_STATES = (
    "active",
    "quiescing",
    "transferred",
    "read_only",
    "forked",
    "retired",
    "destroyed",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _read_meta_rows(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute(
        "SELECT key, value FROM app_meta WHERE key LIKE :p",
        {"p": META_PREFIX + "%"},
    ).fetchall()
    return {str(k).removeprefix(META_PREFIX): str(v) for k, v in rows}


def open_db_read_only(path: Path) -> sqlite3.Connection:
    """Read-only URI connection; any write attempt fails at SQLite level.

    The key is attached through the URI exactly as the engine does it, because
    with a vault open the file is SQLCipher-encrypted: a keyless read-only open
    answers "file is not a database", which would break digesting and
    backup inspection for precisely the users who enabled encryption.

    The key is attached only when the file is actually encrypted. A page key can
    resolve while the file is still plaintext -- creating a vault does not
    re-encrypt an existing database, but the vault's resolver starts handing out
    a key the moment it unlocks. Handing that key to a plaintext file made
    SQLCipher answer "file is not a database", so ``backup.inspect`` failed with
    an ``internal_error`` for every user who had just created a vault, on a file
    the engine was reading happily. This is the same disagreement
    ``sora.store.backup._connect`` fixes, in the second place that asked the
    resolver instead of the file; the header decides here too.
    """
    base = f"file:{quote(path.resolve().as_posix())}?mode=ro"
    from sora.store.db import _db_key

    key = _db_key()
    from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

    if key is None or (path.exists() and header_is_plaintext_sqlite(path)):
        # No key, or an existing plaintext file: the historical plaintext path.
        return sqlite3.connect(base, uri=True)
    from sora.store.sqlcipher_driver import driver_available

    if not driver_available():
        raise RuntimeError(
            "the database key is set but the sqlcipher3 driver is not installed"
        )
    import sqlcipher3

    return sqlcipher3.connect(f"{base}&key={key}", uri=True)


def digest_db_file(path: Path) -> str:
    """State digest for an offline db file (same formula as state_digest)."""
    conn = open_db_read_only(path)
    try:
        counts = {
            table: int(conn.execute(statement).fetchone()[0])
            for table, statement in _DIGEST_COUNT_SQL.items()
        }
        last = conn.execute("SELECT MAX(created_at) FROM messages").fetchone()[0]
    finally:
        conn.close()
    return _digest_from_parts(counts, last)


def _digest_from_parts(counts: dict[str, int], last_message_at: str | None) -> str:
    payload = json.dumps({"counts": counts, "last_message_at": last_message_at}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compare_states(current: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Fork detection rules per spec §6; pure function over two state descriptions.

    Both dicts carry lineage identity fields (lineage_id/branch_id/writer_epoch)
    plus a state_digest over canonical content counts.
    """
    cur_lineage = current.get("lineage_id")
    cand_lineage = candidate.get("lineage_id")
    if not cur_lineage or not cand_lineage:
        return {
            "fork": False,
            "relation": "unknown",
            "reasons": ["missing lineage id"],
            "resolution_required": False,
        }
    if cur_lineage != cand_lineage:
        return {
            "fork": False,
            "relation": "unrelated",
            "reasons": [],
            "resolution_required": False,
        }
    reasons: list[str] = []
    if current.get("branch_id") != candidate.get("branch_id"):
        reasons.append("same lineage but different branch ids")
    else:
        if int(current.get("writer_epoch") or 0) != int(candidate.get("writer_epoch") or 0):
            reasons.append("writer epoch mismatch on same branch")
        if current.get("state_digest") != candidate.get("state_digest"):
            reasons.append("same branch, different state content")
    fork = bool(reasons)
    return {
        "fork": fork,
        "relation": "potential_fork" if fork else "identical",
        "reasons": reasons,
        "resolution_required": fork,
    }


class LineageRegistry:
    """character/lineage/instance/device/branch identity persisted in app_meta.

    No dedicated migration: the 0001_initial app_meta table is the single home,
    keys are prefixed with ``lineage.`` so backups carry identity with them.
    """

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def ensure(self, character_id: str = "sora") -> dict[str, Any]:
        existing = await self.manifest()
        if existing is not None:
            return existing
        values = {
            "character_id": character_id,
            "lineage_id": str(uuid4()),
            "instance_id": str(uuid4()),
            "device_id": str(uuid4()),
            "branch_id": str(uuid4()),
            "writer_epoch": "1",
            "instance_state": "active",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "history": "[]",
        }
        async with self._engine.begin() as conn:
            for key, value in values.items():
                await conn.execute(
                    text(
                        "INSERT INTO app_meta (key, value) VALUES (:key, :value) "
                        "ON CONFLICT(key) DO NOTHING"
                    ),
                    {"key": META_PREFIX + key, "value": value},
                )
        manifest = await self.manifest()
        assert manifest is not None
        return manifest

    async def manifest(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT key, value FROM app_meta WHERE key LIKE :p"),
                    {"p": META_PREFIX + "%"},
                )
            ).all()
        if not rows:
            return None
        raw = {str(k).removeprefix(META_PREFIX): str(v) for k, v in rows}
        manifest = dict(raw)
        manifest["writer_epoch"] = int(raw.get("writer_epoch", "0") or 0)
        try:
            manifest["history"] = json.loads(raw.get("history", "[]"))
        except json.JSONDecodeError:
            # a corrupt history must not take identity queries down with it
            manifest["history"] = []
        return manifest

    async def state_digest(self) -> str:
        async with self._engine.connect() as conn:
            counts: dict[str, int] = {}
            for table in LINEAGE_TABLES_FOR_DIGEST:
                row = await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))
                counts[table] = int(row.scalar_one())
            last = (
                await conn.execute(text("SELECT MAX(created_at) FROM messages"))
            ).scalar_one()
        return _digest_from_parts(counts, last)

    async def fork(self, reason: str) -> dict[str, Any]:
        """Explicit fork: new branch + new instance under the same lineage (spec §4)."""
        manifest = await self.manifest()
        if manifest is None:
            raise RuntimeError("lineage not initialized")
        history = list(manifest.get("history", []))
        new_branch = str(uuid4())
        new_instance = str(uuid4())
        # single transaction: identity rotation and the history entry commit
        # together, so a crash cannot split them (review 2026-09-19)
        fork_entry = {
            "kind": "fork",
            "at": _utc_now(),
            "reason": reason,
            "from_branch_id": manifest["branch_id"],
            "from_instance_id": manifest["instance_id"],
            "new_branch_id": new_branch,
        }
        history.append(fork_entry)
        updates = {
            "branch_id": new_branch,
            "instance_id": new_instance,
            "writer_epoch": str(int(manifest["writer_epoch"]) + 1),
            "updated_at": _utc_now(),
            "history": json.dumps(history, ensure_ascii=False),
        }
        async with self._engine.begin() as conn:
            for key, value in updates.items():
                await conn.execute(
                    text("UPDATE app_meta SET value = :v WHERE key = :k"),
                    {"k": META_PREFIX + key, "v": value},
                )
        return await self.manifest() or {}

    async def mark_restored(self, backup_id: str) -> dict[str, Any]:
        """Rotate writer epoch after a restore so a stale copy is detectable (spec §5)."""
        manifest = await self.manifest()
        if manifest is None:
            return {}
        history = list(manifest.get("history", []))
        history.append(
            {
                "kind": "restore",
                "at": _utc_now(),
                "backup_id": backup_id,
                "new_writer_epoch": int(manifest["writer_epoch"]) + 1,
            }
        )
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE app_meta SET value = :v WHERE key = :k"),
                {"k": META_PREFIX + "writer_epoch", "v": str(int(manifest["writer_epoch"]) + 1)},
            )
            await conn.execute(
                text("UPDATE app_meta SET value = :v WHERE key = :k"),
                {"k": META_PREFIX + "updated_at", "v": _utc_now()},
            )
        await self._write_meta("history", json.dumps(history, ensure_ascii=False))
        return await self.manifest() or {}

    async def set_instance_state(self, state: str, *, reason: str = "") -> dict[str, Any]:
        """Move the local instance through the §10 state machine (no fake enforcement).

        Per spec §5, offline copies cannot be technically stopped; the state is a
        declared contract that gates our own prepare/retire flows and travels in
        manifests so the other side can see it.
        """
        if state not in INSTANCE_STATES:
            raise ValueError(f"unknown instance state: {state}")
        manifest = await self.manifest()
        if manifest is None:
            raise RuntimeError("lineage not initialized")
        history = list(manifest.get("history", []))
        history.append(
            {
                "kind": "instance_state",
                "at": _utc_now(),
                "from": manifest.get("instance_state", "active"),
                "to": state,
                "reason": reason,
            }
        )
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE app_meta SET value = :v WHERE key = :k"),
                {"k": META_PREFIX + "instance_state", "v": state},
            )
            await conn.execute(
                text("UPDATE app_meta SET value = :v WHERE key = :k"),
                {"k": META_PREFIX + "updated_at", "v": _utc_now()},
            )
        await self._write_meta("history", json.dumps(history, ensure_ascii=False))
        return await self.manifest() or {}

    async def _write_meta(self, key: str, value: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO app_meta (key, value) VALUES (:key, :value) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
                ),
                {"key": META_PREFIX + key, "value": value},
            )

    async def detect(
        self,
        candidate: dict[str, Any],
        current_digest: str | None = None,
    ) -> dict[str, Any]:
        """Compare the live state against a candidate state description."""
        current = await self.manifest()
        if current is None:
            return {
                "fork": False,
                "relation": "unknown",
                "reasons": ["lineage not initialized"],
                "resolution_required": False,
            }
        current = dict(current)
        current["state_digest"] = current_digest or await self.state_digest()
        return compare_states(current, candidate)


def read_backup_state(backup_db_path: Path) -> dict[str, Any]:
    """Lineage identity + digest of an offline db file, for fork detection."""
    conn = open_db_read_only(backup_db_path)
    try:
        meta = _read_meta_rows(conn)
    finally:
        conn.close()
    return {
        "lineage_id": meta.get("lineage_id"),
        "character_id": meta.get("character_id"),
        "branch_id": meta.get("branch_id"),
        "instance_id": meta.get("instance_id"),
        "writer_epoch": int(meta.get("writer_epoch", "0") or 0),
        "state_digest": digest_db_file(backup_db_path),
    }
