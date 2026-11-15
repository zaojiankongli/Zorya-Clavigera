from __future__ import annotations

import ctypes
import json
import logging
import os
import secrets
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

logger = logging.getLogger(__name__)

VAULT_SCHEMA_VERSION = 1
VMK_BYTES = 32
NONCE_BYTES = 12
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
OBJECT_DEK_INFO = b"sora-object-store-v1"
DATABASE_DEK_INFO = b"sora-database-v1"


class VaultState(StrEnum):
    SEALED = "sealed"
    UNLOCKING = "unlocking"
    UNLOCKED = "unlocked"
    LOCKING = "locking"


class VaultError(Exception):
    """Base vault error."""


class VaultNotFoundError(VaultError):
    pass


class VaultAlreadyExistsError(VaultError):
    pass


class VaultLockedError(VaultError):
    pass


class VaultUnlockError(VaultError):
    pass


class UnsupportedPlatformError(VaultError):
    pass


# --- Windows DPAPI (current user) ---


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise UnsupportedPlatformError("DPAPI convenience mode requires Windows")
    crypt32 = ctypes.windll.crypt32
    in_buf = ctypes.create_string_buffer(data)
    in_blob = _DATA_BLOB(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "sora-vault-vmk",
        None,
        None,
        None,
        0,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    ):
        raise VaultError(f"CryptProtectData failed: {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise UnsupportedPlatformError("DPAPI convenience mode requires Windows")
    crypt32 = ctypes.windll.crypt32
    in_buf = ctypes.create_string_buffer(data)
    in_blob = _DATA_BLOB(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise VaultUnlockError("DPAPI unwrap failed (wrong user or corrupted blob)")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)


def derive_kek(
    password: str, *, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P
) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(password.encode("utf-8"))


def encrypt_aead(key: bytes, plaintext: bytes, *, aad: bytes = b"") -> bytes:
    nonce = secrets.token_bytes(NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext, aad if aad else None)
    return nonce + ct


def dpapi_protect_current_user(data: bytes) -> bytes:
    """DPAPI current-user seam shared beyond the vault (provider config file).

    Same raw CryptProtectData call the vault uses in convenience mode; the
    description string is a label, not entropy, so blobs interoperate with the
    shell's Rust implementation regardless of caller.
    """
    return _dpapi_protect(data)


def dpapi_unprotect_current_user(data: bytes) -> bytes:
    return _dpapi_unprotect(data)


def decrypt_aead(key: bytes, blob: bytes, *, aad: bytes = b"") -> bytes:
    if len(blob) < NONCE_BYTES + 16:
        raise VaultUnlockError("ciphertext too short")
    nonce, ct = blob[:NONCE_BYTES], blob[NONCE_BYTES:]
    try:
        return AESGCM(key).decrypt(nonce, ct, aad if aad else None)
    except InvalidTag as exc:
        raise VaultUnlockError("authentication failed") from exc


@dataclass
class VaultMeta:
    schema_version: int
    mode: str  # convenience | privacy
    key_version: int
    wrapped_vmk_dpapi: str | None
    wrapped_vmk_password: str | None
    kdf: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "mode": self.mode,
            "key_version": self.key_version,
            "wrapped_vmk_dpapi": self.wrapped_vmk_dpapi,
            "wrapped_vmk_password": self.wrapped_vmk_password,
            "kdf": self.kdf,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> VaultMeta:
        return cls(
            schema_version=int(raw["schema_version"]),
            mode=str(raw["mode"]),
            key_version=int(raw["key_version"]),
            wrapped_vmk_dpapi=raw.get("wrapped_vmk_dpapi"),
            wrapped_vmk_password=raw.get("wrapped_vmk_password"),
            kdf=raw.get("kdf"),
        )


class Vault:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._state = VaultState.SEALED
        self._vmk: bytes | None = None
        self._meta: VaultMeta | None = None

    @property
    def state(self) -> VaultState:
        return self._state

    @property
    def path(self) -> Path:
        return self._path

    def exists(self) -> bool:
        return self._path.exists()

    def create_convenience(self) -> None:
        self._require_absent()
        vmk = secrets.token_bytes(VMK_BYTES)
        wrapped = _dpapi_protect(vmk)
        meta = VaultMeta(
            schema_version=VAULT_SCHEMA_VERSION,
            mode="convenience",
            key_version=1,
            wrapped_vmk_dpapi=wrapped.hex(),
            wrapped_vmk_password=None,
            kdf=None,
        )
        self._write_meta(meta)
        self._meta = meta
        self._vmk = vmk
        self._state = VaultState.UNLOCKED

    def create_privacy(self, password: str) -> None:
        if not password:
            raise VaultError("password required")
        self._require_absent()
        vmk = secrets.token_bytes(VMK_BYTES)
        salt = secrets.token_bytes(16)
        kek = derive_kek(password, salt=salt)
        wrapped_pw = encrypt_aead(kek, vmk, aad=b"vmk")
        # Architecture: privacy mode also keeps a DPAPI wrap when available
        # (does not auto-unlock; password remains required).
        wrapped_dpapi: str | None = None
        if os.name == "nt":
            try:
                wrapped_dpapi = _dpapi_protect(vmk).hex()
            except VaultError:
                # 隐私模式按理也留一份 DPAPI 包装（不自动解锁）。这里失败时，
                # 元数据看起来会像「本机不支持 DPAPI」，所以要留一条痕。
                logger.warning(
                    "vault: dpapi wrap unavailable at creation; password only", exc_info=True
                )
                wrapped_dpapi = None
        meta = VaultMeta(
            schema_version=VAULT_SCHEMA_VERSION,
            mode="privacy",
            key_version=1,
            wrapped_vmk_dpapi=wrapped_dpapi,
            wrapped_vmk_password=wrapped_pw.hex(),
            kdf={
                "alg": "scrypt",
                "salt": salt.hex(),
                "n": SCRYPT_N,
                "r": SCRYPT_R,
                "p": SCRYPT_P,
            },
        )
        self._write_meta(meta)
        self._meta = meta
        self._vmk = vmk
        self._state = VaultState.UNLOCKED

    def unlock(self, password: str | None = None) -> None:
        if self._state == VaultState.UNLOCKED:
            return
        meta = self._read_meta()
        self._state = VaultState.UNLOCKING
        try:
            if meta.mode == "convenience":
                if not meta.wrapped_vmk_dpapi:
                    raise VaultUnlockError("missing DPAPI wrap")
                self._vmk = _dpapi_unprotect(bytes.fromhex(meta.wrapped_vmk_dpapi))
            elif meta.mode == "privacy":
                if password is None:
                    raise VaultUnlockError("password required")
                if not meta.wrapped_vmk_password or not meta.kdf:
                    raise VaultUnlockError("missing password wrap")
                kek = derive_kek(
                    password,
                    salt=bytes.fromhex(meta.kdf["salt"]),
                    n=int(meta.kdf["n"]),
                    r=int(meta.kdf["r"]),
                    p=int(meta.kdf["p"]),
                )
                self._vmk = decrypt_aead(kek, bytes.fromhex(meta.wrapped_vmk_password), aad=b"vmk")
            else:
                raise VaultUnlockError(f"unknown mode {meta.mode}")
        except Exception:
            self._vmk = None
            self._state = VaultState.SEALED
            raise
        self._meta = meta
        self._state = VaultState.UNLOCKED

    def lock(self) -> None:
        self._state = VaultState.LOCKING
        self._vmk = None
        self._state = VaultState.SEALED

    def rekey_password(self, *, new_password: str) -> VaultMeta:
        """Re-wrap the SAME VMK under a new password (spec section 9: mode
        switches and rotation re-wrap, they do not re-encrypt objects).

        The vault must be unlocked (the VMK in memory is the source). Writes
        a new meta with bumped key_version; the previous wraps are replaced
        atomically via the tmp-file rename in _write_meta. Fail-closed: any
        error before the rename leaves the old meta untouched.
        """
        if self._state != VaultState.UNLOCKED:
            raise VaultLockedError("unlock the vault before rekeying")
        if self._vmk is None:
            raise VaultLockedError("no VMK loaded")
        if not new_password:
            raise VaultError("new password required")
        meta = self._read_meta()
        salt = secrets.token_bytes(16)
        kek = derive_kek(new_password, salt=salt)
        wrapped_pw = encrypt_aead(kek, self._vmk, aad=b"vmk")
        wrapped_dpapi: str | None = meta.wrapped_vmk_dpapi
        if os.name == "nt":
            try:
                wrapped_dpapi = _dpapi_protect(self._vmk).hex()
            except VaultError:
                # DPAPI 包装绑的是当前账户、保护的是同一个 VMK：重新包装失败时
                # 保留旧包装，比把它弄丢（此后只能手输密码才能打开）更接近事实。
                logger.warning(
                    "vault rekey: dpapi re-protect failed; keeping the previous wrap"
                )
        new_meta = VaultMeta(
            schema_version=VAULT_SCHEMA_VERSION,
            mode="privacy",
            key_version=meta.key_version + 1,
            wrapped_vmk_dpapi=wrapped_dpapi,
            wrapped_vmk_password=wrapped_pw.hex(),
            kdf={
                "alg": "scrypt",
                "salt": salt.hex(),
                "n": SCRYPT_N,
                "r": SCRYPT_R,
                "p": SCRYPT_P,
            },
        )
        self._write_meta(new_meta)
        self._meta = new_meta
        return new_meta

    @property
    def vmk(self) -> bytes:
        if self._state != VaultState.UNLOCKED or self._vmk is None:
            raise VaultLockedError("vault is sealed")
        return self._vmk

    @property
    def object_dek(self) -> bytes:
        return HKDF(
            algorithm=SHA256(),
            length=32,
            salt=None,
            info=OBJECT_DEK_INFO,
        ).derive(self.vmk)

    @property
    def database_dek(self) -> bytes:
        """HKDF-derived database DEK (11.6): the SQLCipher page key. Distinct
        info domain from the object DEK so one wrap never serves both."""
        return HKDF(
            algorithm=SHA256(),
            length=32,
            salt=None,
            info=DATABASE_DEK_INFO,
        ).derive(self.vmk)

    @property
    def mode(self) -> str | None:
        return (
            self._meta.mode if self._meta else (self._read_meta().mode if self.exists() else None)
        )

    def _require_absent(self) -> None:
        # Path.exists() 会把「读不出来」也报成不存在（它内部吞掉 OSError），而创建
        # 会覆盖元数据——覆盖掉的就是打开这个库的唯一凭据。所以创建前用 stat 再确认，
        # 读不动的路径按故障处理，不按「可以创建」处理。
        try:
            self._path.stat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise VaultError(
                f"cannot read the vault path: {type(exc).__name__}"
            ) from exc
        raise VaultAlreadyExistsError(f"vault already exists: {self._path}")

    def _write_meta(self, meta: VaultMeta) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(meta.to_dict(), indent=2) + "\n", encoding="utf-8")
        tmp.replace(self._path)

    def _read_meta(self) -> VaultMeta:
        if not self.exists():
            raise VaultNotFoundError(f"vault not found: {self._path}")
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        meta = VaultMeta.from_dict(raw)
        if meta.schema_version != VAULT_SCHEMA_VERSION:
            raise VaultError(f"unsupported vault schema {meta.schema_version}")
        return meta
