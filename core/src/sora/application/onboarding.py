from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.config import PROVIDER_STATUS, AppPaths
from sora.continuity.vault import (
    Vault,
    VaultAlreadyExistsError,
    VaultError,
    VaultUnlockError,
)


class OnboardingState(StrEnum):
    INSTALL_READY = "install_ready"
    VAULT_READY = "vault_ready"
    CAPABILITY_SELECTED = "capability_selected"
    COMPLETED = "completed"


class OnboardingError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class OnboardingSnapshot:
    state: str
    vault_mode: str | None
    vault_exists: bool
    nickname: str | None
    providers: dict[str, str]
    sqlite_vec: str | None
    data_dir: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


_UNSET = object()


class OnboardingService:
    def __init__(
        self,
        *,
        engine: AsyncEngine,
        paths: AppPaths,
        vault: Vault,
        sqlite_vec: str | None = None,
        providers: dict[str, str] | None = None,
    ) -> None:
        self._engine = engine
        self._paths = paths
        self._vault = vault
        self._sqlite_vec = sqlite_vec
        self._providers = dict(providers if providers is not None else PROVIDER_STATUS)

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS onboarding_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        state TEXT NOT NULL,
                        vault_mode TEXT,
                        nickname TEXT,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
            )
            row = (
                await conn.execute(text("SELECT state FROM onboarding_state WHERE id = 1"))
            ).first()
            if row is None:
                await conn.execute(
                    text(
                        """
                        INSERT INTO onboarding_state (id, state, vault_mode, nickname, updated_at)
                        VALUES (1, :state, NULL, NULL, :ts)
                        """
                    ),
                    {"state": OnboardingState.INSTALL_READY.value, "ts": _utc_now()},
                )

    async def _load(self) -> tuple[str, str | None, str | None]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT state, vault_mode, nickname FROM onboarding_state WHERE id = 1")
                )
            ).first()
        if row is None:
            raise OnboardingError("onboarding row missing")
        return str(row[0]), (str(row[1]) if row[1] else None), (str(row[2]) if row[2] else None)

    async def _save(
        self,
        *,
        state: str | None = None,
        vault_mode: str | None = None,
        nickname: str | None | object = _UNSET,
    ) -> None:
        cur_state, cur_vault, cur_nick = await self._load()
        new_state = state if state is not None else cur_state
        new_vault = vault_mode if vault_mode is not None else cur_vault
        if nickname is _UNSET:
            new_nick = cur_nick
        else:
            new_nick = None if nickname is None else str(nickname)
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE onboarding_state
                    SET state = :state, vault_mode = :vault_mode, nickname = :nickname,
                        updated_at = :ts
                    WHERE id = 1
                    """
                ),
                {
                    "state": new_state,
                    "vault_mode": new_vault,
                    "nickname": new_nick,
                    "ts": _utc_now(),
                },
            )

    async def snapshot(self) -> OnboardingSnapshot:
        state, vault_mode, nickname = await self._load()
        vault_exists = self._vault.exists()
        if vault_exists and state == OnboardingState.INSTALL_READY.value:
            # Recover from vault created outside wizard.
            await self._save(state=OnboardingState.VAULT_READY.value, vault_mode=vault_mode)
            state, vault_mode, nickname = await self._load()
        return OnboardingSnapshot(
            state=state,
            vault_mode=vault_mode if vault_mode else (self._vault.mode if vault_exists else None),
            vault_exists=vault_exists,
            nickname=nickname,
            providers=dict(self._providers),
            sqlite_vec=self._sqlite_vec,
            data_dir=str(self._paths.data),
        )

    async def set_vault(self, *, mode: str, password: str | None = None) -> OnboardingSnapshot:
        if mode not in {"convenience", "privacy"}:
            raise OnboardingError(f"unknown vault mode {mode}")
        if self._vault.exists():
            raise OnboardingError("vault already exists")
        if mode == "privacy" and not password:
            raise OnboardingError("password required for privacy mode")
        try:
            if mode == "convenience":
                self._vault.create_convenience()
            else:
                assert password is not None
                self._vault.create_privacy(password)
        except (VaultAlreadyExistsError, VaultUnlockError, VaultError) as exc:
            raise OnboardingError(str(exc)) from exc
        await self._save(state=OnboardingState.VAULT_READY.value, vault_mode=mode)
        return await self.snapshot()

    async def set_nickname(self, *, nickname: str) -> OnboardingSnapshot:
        name = nickname.strip()
        if not name:
            raise OnboardingError("nickname empty")
        if len(name) > 64:
            raise OnboardingError("nickname too long")
        await self._save(nickname=name)
        return await self.snapshot()

    async def skip_nickname(self) -> OnboardingSnapshot:
        await self._save(nickname=None)
        return await self.snapshot()

    async def ack_capabilities(self) -> OnboardingSnapshot:
        state, vault_mode, _ = await self._load()
        if state == OnboardingState.INSTALL_READY.value:
            raise OnboardingError("create vault first")
        if state == OnboardingState.COMPLETED.value:
            return await self.snapshot()
        await self._save(state=OnboardingState.CAPABILITY_SELECTED.value)
        return await self.snapshot()

    async def complete(self) -> OnboardingSnapshot:
        state, _, _ = await self._load()
        if state in {OnboardingState.INSTALL_READY.value, OnboardingState.VAULT_READY.value}:
            # Allow complete only after capability ack (or vault + ack).
            if state == OnboardingState.VAULT_READY.value:
                raise OnboardingError("ack capabilities first")
            raise OnboardingError("create vault first")
        await self._save(state=OnboardingState.COMPLETED.value)
        return await self.snapshot()
