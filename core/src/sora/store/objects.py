from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.config import AppPaths
from sora.continuity.vault import Vault, VaultLockedError, decrypt_aead, encrypt_aead

OBJECT_MAGIC = b"SORAOBJ1"
PLAIN_PREFIX = "sha256:"
ENC_PREFIX = "sha256e:"


class ObjectOpState(StrEnum):
    STAGED = "staged"
    OBJECT_COMMITTED = "object_committed"
    METADATA_COMMITTED = "metadata_committed"
    FAILED = "failed"


class Sensitivity(StrEnum):
    PUBLIC = "public"
    SENSITIVE = "sensitive"


class ObjectStoreError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AssetRef:
    asset_id: str
    object_key: str
    media_type: str
    byte_size: int
    content_hash: str
    sensitivity: str
    encryption_state: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def object_path_for(objects_root: Path, object_key: str) -> Path:
    if object_key.startswith(ENC_PREFIX):
        content_hash = object_key[len(ENC_PREFIX) :]
        return objects_root / "enc" / "sha256" / content_hash[:2] / content_hash
    if object_key.startswith(PLAIN_PREFIX):
        content_hash = object_key[len(PLAIN_PREFIX) :]
        return objects_root / "plain" / "sha256" / content_hash[:2] / content_hash
    raise ObjectStoreError(f"unsupported object key {object_key}")


class LocalObjectStore:
    def __init__(self, paths: AppPaths, engine: AsyncEngine, vault: Vault) -> None:
        self._paths = paths
        self._engine = engine
        self._vault = vault

    def _object_dek(self) -> bytes:
        try:
            return self._vault.object_dek
        except VaultLockedError as exc:
            raise ObjectStoreError("vault sealed; cannot access object store") from exc

    async def put_bytes(
        self,
        data: bytes,
        *,
        media_type: str,
        sensitivity: str = Sensitivity.SENSITIVE.value,
        owner_type: str = "test",
        owner_id: str = "test-owner",
        purpose: str = "default",
    ) -> AssetRef:
        if not media_type:
            raise ObjectStoreError("media_type required")
        op_id = str(uuid.uuid4())
        self._paths.staging.mkdir(parents=True, exist_ok=True)
        self._paths.objects.mkdir(parents=True, exist_ok=True)
        staging = self._paths.staging / f"{op_id}.tmp"

        content_hash = hashlib.sha256(data).hexdigest()
        plain_size = len(data)
        encrypt = sensitivity != Sensitivity.PUBLIC.value
        if encrypt:
            payload = encrypt_aead(self._object_dek(), data, aad=content_hash.encode())
            disk_bytes = OBJECT_MAGIC + payload
            object_key = f"{ENC_PREFIX}{content_hash}"
            encryption_state = "aes_gcm"
        else:
            disk_bytes = data
            object_key = f"{PLAIN_PREFIX}{content_hash}"
            encryption_state = "none"

        try:
            staging.write_bytes(disk_bytes)
        except OSError:
            # A full disk leaves a PARTIAL file behind. The bytes are not
            # there, so the file must not be either: a half-written object
            # in the staging directory is litter that looks like data, and
            # nothing ever comes back for it (retention §15: capacity must not
            # turn into missing references).
            staging.unlink(missing_ok=True)
            raise
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO object_operations
                        (operation_id, object_key, operation_type, state, attempt, last_error)
                    VALUES (:id, :key, 'put', :state, 1, NULL)
                    """
                ),
                {"id": op_id, "key": object_key, "state": ObjectOpState.STAGED.value},
            )

        dest = object_path_for(self._paths.objects, object_key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Reuse only when the same encryption class already committed this key.
        if dest.exists():
            staging.unlink(missing_ok=True)
        else:
            staging.replace(dest)

        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE object_operations
                    SET state = :state
                    WHERE operation_id = :id
                    """
                ),
                {"id": op_id, "state": ObjectOpState.OBJECT_COMMITTED.value},
            )

        asset_id = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO assets
                        (asset_id, object_key, storage_profile, media_type, byte_size,
                         content_hash, created_at, source_kind, source_ref, sensitivity,
                         encryption_state, retention_policy, status)
                    VALUES
                        (:asset_id, :object_key, 'local', :media_type, :byte_size,
                         :content_hash, :created_at, 'put_bytes', NULL, :sensitivity,
                         :encryption_state, 'default', 'active')
                    """
                ),
                {
                    "asset_id": asset_id,
                    "object_key": object_key,
                    "media_type": media_type,
                    "byte_size": plain_size,
                    "content_hash": content_hash,
                    "created_at": now,
                    "sensitivity": sensitivity,
                    "encryption_state": encryption_state,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO asset_references
                        (asset_id, owner_type, owner_id, purpose, created_at, deleted_at)
                    VALUES (:asset_id, :owner_type, :owner_id, :purpose, :created_at, NULL)
                    """
                ),
                {
                    "asset_id": asset_id,
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "purpose": purpose,
                    "created_at": now,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE object_operations
                    SET state = :state
                    WHERE operation_id = :id
                    """
                ),
                {"id": op_id, "state": ObjectOpState.METADATA_COMMITTED.value},
            )

        return AssetRef(
            asset_id=asset_id,
            object_key=object_key,
            media_type=media_type,
            byte_size=plain_size,
            content_hash=content_hash,
            sensitivity=sensitivity,
            encryption_state=encryption_state,
        )

    def open_bytes(self, object_key: str) -> bytes:
        path = object_path_for(self._paths.objects, object_key)
        if not path.exists():
            raise ObjectStoreError(f"object missing: {object_key}")
        raw = path.read_bytes()
        if object_key.startswith(ENC_PREFIX):
            if not raw.startswith(OBJECT_MAGIC):
                raise ObjectStoreError(f"corrupt encrypted object: {object_key}")
            content_hash = object_key[len(ENC_PREFIX) :]
            payload = raw[len(OBJECT_MAGIC) :]
            return decrypt_aead(self._object_dek(), payload, aad=content_hash.encode())
        return raw

    async def delete_reference(self, asset_id: str, owner_type: str, owner_id: str) -> int:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    UPDATE asset_references
                    SET deleted_at = :ts
                    WHERE asset_id = :asset_id
                      AND owner_type = :owner_type
                      AND owner_id = :owner_id
                      AND deleted_at IS NULL
                    """
                ),
                {
                    "asset_id": asset_id,
                    "owner_type": owner_type,
                    "owner_id": owner_id,
                    "ts": _utc_now(),
                },
            )
            return int(result.rowcount or 0)

    async def try_collect_garbage(self) -> list[str]:
        removed: list[str] = []
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.asset_id, a.object_key
                        FROM assets a
                        WHERE a.status = 'active'
                          AND NOT EXISTS (
                            SELECT 1 FROM asset_references r
                            WHERE r.asset_id = a.asset_id AND r.deleted_at IS NULL
                          )
                        """
                    )
                )
            ).all()

        for asset_id, object_key in rows:
            async with self._engine.begin() as conn:
                # Keep bytes if another still-active asset shares the same object_key
                # (content-addressed dedup: references are per-asset, object is shared).
                sibling = (
                    await conn.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM assets
                            WHERE object_key = :key
                              AND asset_id != :asset_id
                              AND status = 'active'
                            """
                        ),
                        {"key": object_key, "asset_id": asset_id},
                    )
                ).scalar_one()
                await conn.execute(
                    text("UPDATE assets SET status = 'collected' WHERE asset_id = :id"),
                    {"id": asset_id},
                )
            if int(sibling) > 0:
                continue
            path = object_path_for(self._paths.objects, object_key)
            if path.exists():
                path.unlink()
            removed.append(object_key)
        return removed

    async def operation_state(self, operation_id: str) -> str | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT state FROM object_operations WHERE operation_id = :id"),
                    {"id": operation_id},
                )
            ).first()
            return None if row is None else str(row[0])
