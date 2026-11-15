from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.config import AppPaths
from sora.continuity.vault import NONCE_BYTES, Vault, VaultLockedError, decrypt_aead, encrypt_aead

logger = logging.getLogger(__name__)

OBJECT_MAGIC = b"SORAOBJ1"
PLAIN_PREFIX = "sha256:"
ENC_PREFIX = "sha256e:"
#: 加密对象在磁盘上的固定开销：magic + nonce + 认证标签。`size_of` 把它扣掉，
#: 报的是明文长度——唯一调用方拿它与 `MAX_ASSET_BYTES` 比，而那个数是上传口按
#: 明文 content-length 判的上限，两者必须是同一个口径。
ENCRYPTED_ENVELOPE_BYTES = len(OBJECT_MAGIC) + NONCE_BYTES + 16
#: 对象键的完整形状：前缀 + 64 位十六进制内容哈希。消息行里的引用（入站
#: 附件、media_assets）都可能是对端给的字符串，路径由这个键拼接——形状
#: 不合法的键在这里就地拒绝，穿越与任意读取在存储边界关住。
OBJECT_KEY_RE = re.compile(r"sha256e?:[0-9a-f]{64}")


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
    if not OBJECT_KEY_RE.fullmatch(object_key):
        raise ObjectStoreError(f"unsupported object key {object_key}")
    if object_key.startswith(ENC_PREFIX):
        content_hash = object_key[len(ENC_PREFIX) :]
        return objects_root / "enc" / "sha256" / content_hash[:2] / content_hash
    content_hash = object_key[len(PLAIN_PREFIX) :]
    return objects_root / "plain" / "sha256" / content_hash[:2] / content_hash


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
            # 内容去重：同一内容哈希 + 同一媒体类型 + 同一加密档位的活跃资产
            # 只保留一行，重复落仓（平台重推、多窗粘贴同图）复用已有行。
            # 对象字节本就按内容寻址（dest.exists() 已跳过重写），这里补齐
            # 元数据层：不新增 assets 行，只登记新 owner 的引用。引用簿记
            # 保持真实——新 owner 确实引用这份内容；GC 与「按引用计数回收」
            # 的语义不因去重而改变。
            #
            # 这是一次「先查再插」，两次并发的落仓可以在各自的事务里都读到空结果，
            # 于是同一份内容出现两行活跃元数据。数据库层面没有唯一约束兜住它，
            # 所以这里只承诺尽力去重：重复行不影响字节与引用（GC 按 object_key
            # 判兄弟），只是多一行元数据。
            existing = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT asset_id, object_key, byte_size, content_hash,
                                   sensitivity, encryption_state
                            FROM assets
                            WHERE content_hash = :content_hash
                              AND media_type = :media_type
                              AND sensitivity = :sensitivity
                              AND encryption_state = :encryption_state
                              AND status = 'active'
                            ORDER BY created_at DESC
                            LIMIT 1
                            """
                        ),
                        {
                            "content_hash": content_hash,
                            "media_type": media_type,
                            "sensitivity": sensitivity,
                            "encryption_state": encryption_state,
                        },
                    )
                )
                .mappings()
                .first()
            )
            if existing is not None and existing["object_key"] == object_key:
                # 不变式：同一 content_hash + 同一加密档位导出的 object_key
                # 必然相同——但那只在加密参数（OBJECT_MAGIC 版本、DEK）不
                # 变的前提下成立。显式校验一次：将来加密参数版本化后，
                # 旧行可能指向另一份字节，复用它会把新 owner 的引用挂到
                # 旧字节上；不一致就走下面的新行分支。
                asset_id = str(existing["asset_id"])
            else:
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

    def size_of(self, object_key: str) -> int:
        """这段对象的明文字节数；文件缺失按缺失报。

        加密对象的磁盘文件比明文长一个固定外皮，调用方拿这个数与上传口的上限比，
        所以报明文长度：报磁盘字节会把明文刚好在上限内的对象判成超限。
        """

        path = object_path_for(self._paths.objects, object_key)
        if not path.exists():
            raise ObjectStoreError(f"object missing: {object_key}")
        stored = path.stat().st_size
        return stored - ENCRYPTED_ENVELOPE_BYTES if object_key.startswith(ENC_PREFIX) else stored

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

    def sweep_staging(self) -> list[str]:
        """删掉启动时还留在暂存目录的半成品，返回被删掉的文件名。

        一个 `.tmp` 只存在于一次落仓的过程中；启动时还在，说明那次落仓在替换或
        提交之前就断了。它既没有资产行认领（回收看不见），又一直被容量读数算进
        「暂存占用」里。
        """

        removed: list[str] = []
        if not self._paths.staging.exists():
            return removed
        for entry in self._paths.staging.glob("*.tmp"):
            try:
                entry.unlink()
            except OSError:
                # 删不掉的暂存文件会一直留在容量读数里；名字要留下来才追得到。
                logger.warning(
                    "object staging sweep could not remove %s", entry.name, exc_info=True
                )
                continue
            removed.append(entry.name)
        return removed

    async def recover_stale_operations(self) -> list[str]:
        """收尾上次没走到元数据提交的落仓，返回被删掉的对象键。

        `staged` 是「字节还没落到对象目录」（进程在替换之前退出）：没有文件要删。
        `object_committed` 是「字节已经就位、元数据没提交」——那是一份没有资产行
        认领的字节，`try_collect_garbage` 永远看不见它。两者都标成 failed，
        没人认领的字节一并删掉。
        """

        removed: list[str] = []
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT operation_id, object_key, state
                        FROM object_operations
                        WHERE state IN (:staged, :committed)
                        """
                    ),
                    {
                        "staged": ObjectOpState.STAGED.value,
                        "committed": ObjectOpState.OBJECT_COMMITTED.value,
                    },
                )
            ).all()
            for operation_id, object_key, state in rows:
                key = str(object_key)
                if state == ObjectOpState.OBJECT_COMMITTED.value and OBJECT_KEY_RE.fullmatch(
                    key
                ):
                    claimed = await conn.scalar(
                        text("SELECT 1 FROM assets WHERE object_key = :key LIMIT 1"),
                        {"key": key},
                    )
                    if claimed is None:
                        object_path_for(self._paths.objects, key).unlink(missing_ok=True)
                        removed.append(key)
                await conn.execute(
                    text(
                        "UPDATE object_operations SET state = :state "
                        "WHERE operation_id = :id"
                    ),
                    {"state": ObjectOpState.FAILED.value, "id": operation_id},
                )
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
