"""Vault lifecycle service for the 11.6 lock vertical.

Owns the runtime vault lifecycle the spec's VaultState describes: startup
auto-unlock (convenience), explicit unlock/lock (privacy), and a status
snapshot for IPC. Deliberately thin over the existing ``Vault``: this service
never touches key material itself and never rewrites vault metadata on a
failed unlock — a wrong credential leaves the on-disk vault byte-identical
(fail-closed: no empty-db overwrite, no meta rewrite).

Database wiring (page-level encryption): when the vault unlocks, the service
derives the SQLCipher page key from the VMK (distinct HKDF info domain) and
registers a resolver with ``sora.store.db``; when it locks, the resolver
starts returning None, so pooled connections opened afterwards fail to decrypt
— the database is sealed along with the vault. The plaintext mode stays
available: no vault, no resolver.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sora.continuity.vault import (
    Vault,
    VaultError,
    VaultState,
    VaultUnlockError,
)

# Reasons a vault may be locked at runtime; closed vocabulary for diagnostics.
LOCK_REASONS = frozenset({"manual", "lock_screen", "sleep", "idle_timeout", "startup"})


@dataclass(frozen=True, slots=True)
class VaultStatus:
    """Content-free vault status for IPC and diagnostics."""

    exists: bool
    state: str  # sealed | unlocking | unlocked | locking | missing
    mode: str | None  # convenience | privacy | None
    last_error: str | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "exists": self.exists,
            "state": self.state,
            "mode": self.mode,
            "locked": self.state != "unlocked",
            "last_error": self.last_error,
        }


class VaultServiceError(Exception):
    """Typed error surfaced through IPC; message is content-free."""


class VaultService:
    def __init__(self, vault: Vault) -> None:
        self._vault = vault
        self._last_error: str | None = None
        self._register_db_key_resolver()

    def _register_db_key_resolver(self) -> None:
        """Wire the page-key resolver to the vault lifecycle (11.6).

        While the vault is unlocked the resolver hands out the HKDF-derived
        database DEK (hex for the URI channel); while sealed — or when the
        vault holds no VMK — it returns None so ``create_engine`` either runs
        plaintext (no vault) or fails closed on an encrypted file.
        """
        from sora.store.db import set_db_key_resolver

        def _resolve() -> str | None:
            try:
                return self._vault.database_dek.hex()
            except VaultError:
                return None

        set_db_key_resolver(_resolve)

    def _unregister_db_key_resolver(self) -> None:
        from sora.store.db import set_db_key_resolver

        set_db_key_resolver(None)

    async def startup_unlock(self) -> VaultStatus:
        """Auto-unlock at Core start: convenience unlocks via DPAPI; privacy
        stays sealed until the user supplies the password. Never raises for a
        locked vault — a sealed vault is a valid startup state."""
        if not self._vault.exists():
            return self._status()
        try:
            self._vault.unlock()
            self._last_error = None
        except VaultUnlockError as exc:
            self._last_error = str(exc)
        except VaultError as exc:  # corrupt meta, unsupported schema, non-Windows DPAPI
            self._last_error = str(exc)
        return self._status()

    async def unlock(self, *, password: str | None = None) -> VaultStatus:
        if not self._vault.exists():
            raise VaultServiceError("vault not found")
        try:
            self._vault.unlock(password)
            self._last_error = None
        except VaultUnlockError as exc:
            self._last_error = str(exc)
            raise VaultServiceError(str(exc)) from exc
        except VaultError as exc:
            self._last_error = str(exc)
            raise VaultServiceError(str(exc)) from exc
        return self._status()

    async def lock(self, reason: str = "manual") -> VaultStatus:
        if reason not in LOCK_REASONS:
            raise VaultServiceError(f"unknown lock reason {reason}")
        if not self._vault.exists():
            raise VaultServiceError("vault not found")
        self._vault.lock()
        return self._status()

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def _status(self) -> VaultStatus:
        exists = self._vault.exists()
        if not exists:
            return VaultStatus(False, "missing", None, self._last_error)
        state = self._vault.state
        try:
            mode = self._vault.mode
        except (VaultError, ValueError, KeyError):
            mode = None
        state_value = str(state.value if isinstance(state, VaultState) else state)
        return VaultStatus(True, state_value, mode, self._last_error)

    def status(self) -> VaultStatus:
        return self._status()


__all__ = ["LOCK_REASONS", "VaultService", "VaultServiceError", "VaultStatus"]
