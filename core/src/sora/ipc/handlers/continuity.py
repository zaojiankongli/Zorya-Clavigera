"""Vault, backup, lineage, migration and retention.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from sora.continuity.lineage import read_backup_state
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def vault(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.vault_service is None:
        return make_error("unavailable", "vault service not initialized")
    from sora.application.vault_service import VaultServiceError

    # Design §6.2 fixes the order: invalidate, then cancel, then unload the
    # key. The previous code did the opposite -- it locked first and closed
    # the gate afterwards -- which left a window where the VMK was already
    # gone but a stamp with a matching generation was still honoured, so a
    # step dispatched in that window was authorised against a key that no
    # longer existed and failed as a confusing provider error.
    #
    # Invalidating first is also fail-closed: if lock() then raises, the gate
    # stays shut and the next unlock is a deliberate act rather than a
    # side effect of a failed call.
    if envelope.type == CommandType.VAULT_LOCK and ctx.step_coordinator is not None:
        # `close=True` rather than a plain bump: a generation can happen to
        # match, but the keys are going away, so no further dispatch may be
        # accepted at all. A bump would only refuse *results*.
        try:
            await ctx.step_coordinator.invalidate(reason="vault_lock", close=True)
        except Exception:  # noqa: BLE001 - locking must not fail on this
            pass
    try:
        if envelope.type == CommandType.VAULT_STATUS:
            status = ctx.vault_service.status()
        elif envelope.type == CommandType.VAULT_UNLOCK:
            password = envelope.payload.get("password")
            status = await ctx.vault_service.unlock(
                password=str(password) if password is not None else None
            )
        elif envelope.type == CommandType.VAULT_REKEY:
            # Rotation is the one vault command that changes key material, so it
            # demands the new password explicitly and refuses an empty one here
            # rather than deep inside the vault: an empty string is a caller
            # bug, not a credential.
            new_password = envelope.payload.get("new_password")
            if not new_password:
                return make_error("invalid_request", "new_password is required")
            current = envelope.payload.get("current_password")
            rekeyed = await ctx.vault_service.rekey(
                new_password=str(new_password),
                current_password=str(current) if current is not None else None,
            )
            return make_conversation_event("vault.state", rekeyed.to_payload())
        else:
            status = await ctx.vault_service.lock(
                reason=str(envelope.payload.get("reason", "manual"))
            )
    except VaultServiceError as exc:
        return make_error("vault_error", str(exc))
    return make_conversation_event("vault.state", status.to_payload())


async def retention_apply(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.retention is None:
        return make_error("unavailable", "retention not initialized")
    actions = await ctx.retention.apply_retention()
    return make_conversation_event("reflection.state", {"retention": actions})


# The backup functions are synchronous: they run the SQLite backup API,
# SHA-256 whole files and copy trees. Calling them inline stalled the event loop
# for the whole operation (measured 0 sampler ticks during backup.create, i.e.
# a full stall of up to ~106 ms on an 8 MiB database, and more as it grows).
# They run in a worker thread so the WS keeps reading and streaming continues.
async def backup_create(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.backup_fns.get("create")
    if fn is None:
        return make_error("unavailable", "backup not initialized")
    return make_conversation_event("backup.state", {"backup": await asyncio.to_thread(fn)})


async def backup_list(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.backup_fns.get("list")
    if fn is None:
        return make_error("unavailable", "backup not initialized")
    return make_conversation_event("backup.state", {"backups": await asyncio.to_thread(fn)})


async def backup_verify(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.backup_fns.get("verify")
    if fn is None:
        return make_error("unavailable", "backup not initialized")
    bid = str(envelope.payload.get("backup_id", ""))
    return make_conversation_event("backup.state", {"verify": await asyncio.to_thread(fn, bid)})


async def backup_restore(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.backup_fns.get("restore")
    if fn is None:
        return make_error("unavailable", "backup not initialized")
    bid = str(envelope.payload.get("backup_id", ""))
    confirm = bool(envelope.payload.get("confirm_overwrite", False))
    res = await asyncio.to_thread(fn, bid, confirm_overwrite=confirm)
    return make_conversation_event("backup.state", {"restore": res})


async def backup_inspect(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.backup_fns.get("inspect")
    if fn is None:
        return make_error("unavailable", "backup not initialized")
    bid = str(envelope.payload.get("backup_id", ""))
    return make_conversation_event("backup.state", {"inspect": await asyncio.to_thread(fn, bid)})


async def lineage_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.lineage is None:
        return make_error("unavailable", "lineage not initialized")
    manifest = await ctx.lineage.ensure()
    return make_conversation_event(
        "lineage.state",
        {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
    )


async def lineage_fork(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.lineage is None:
        return make_error("unavailable", "lineage not initialized")
    reason = str(envelope.payload.get("reason", ""))
    if not reason:
        return make_error("lineage_error", "reason required")
    manifest = await ctx.lineage.fork(reason)
    return make_conversation_event(
        "lineage.state",
        {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
    )


async def fork_detect(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.lineage is None:
        return make_error("unavailable", "lineage not initialized")
    bid = str(envelope.payload.get("backup_id", ""))
    man_path = Path(ctx.paths.backups) / f"state-{bid}.manifest.json" if ctx.paths else None
    if man_path is None or not man_path.exists():
        return make_error("lineage_error", "backup manifest missing")
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    db_path = Path(ctx.paths.backups) / str(manifest.get("database_file", ""))
    if not db_path.exists():
        return make_error("lineage_error", "backup database missing")
    candidate = read_backup_state(db_path)
    check = await ctx.lineage.detect(candidate)
    return make_conversation_event("lineage.state", {"fork_check": check, "backup_id": bid})


async def lineage_retire(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.lineage is None:
        return make_error("unavailable", "lineage not initialized")
    reason = str(envelope.payload.get("reason", ""))
    if not reason:
        return make_error("lineage_error", "reason required")
    manifest = await ctx.lineage.set_instance_state("retired", reason=reason)
    return make_conversation_event(
        "lineage.state",
        {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
    )


async def migration_prepare(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.migration_fns.get("prepare")
    if fn is None:
        return make_error("unavailable", "migration not initialized")
    note = str(envelope.payload.get("note", ""))
    return make_conversation_event("migration.state", await fn(note))


async def migration_verify(ctx: Any, envelope: Envelope) -> Envelope:
    fn = ctx.migration_fns.get("verify")
    if fn is None:
        return make_error("unavailable", "migration not initialized")
    package_dir = str(envelope.payload.get("package_dir", ""))
    token = str(envelope.payload.get("token", ""))
    if not package_dir or not token:
        return make_error("migration_error", "package_dir and token required")
    return make_conversation_event("migration.state", {"verify": fn(Path(package_dir), token)})


HANDLERS = {
    CommandType.VAULT_STATUS: vault,
    CommandType.VAULT_UNLOCK: vault,
    CommandType.VAULT_LOCK: vault,
    CommandType.VAULT_REKEY: vault,
    CommandType.RETENTION_APPLY: retention_apply,
    CommandType.BACKUP_CREATE: backup_create,
    CommandType.BACKUP_LIST: backup_list,
    CommandType.BACKUP_VERIFY: backup_verify,
    CommandType.BACKUP_RESTORE: backup_restore,
    CommandType.BACKUP_INSPECT: backup_inspect,
    CommandType.LINEAGE_GET: lineage_get,
    CommandType.LINEAGE_FORK: lineage_fork,
    CommandType.FORK_DETECT: fork_detect,
    CommandType.LINEAGE_RETIRE: lineage_retire,
    CommandType.MIGRATION_PREPARE: migration_prepare,
    CommandType.MIGRATION_VERIFY: migration_verify,
}
