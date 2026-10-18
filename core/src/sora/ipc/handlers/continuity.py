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
            if status.state == "unlocked" and ctx.on_vault_unlocked is not None:
                # Sealed boot (S2b): the page key exists only NOW, so this is the
                # moment the staged conversion can run and the runtime can be
                # assembled. Awaited BEFORE the status payload is built so the reply
                # the panel receives already reports the finished state
                # (conversion_pending False) instead of the one that was true a
                # moment ago.
                #
                # A failure here propagates: the unlock itself succeeded, but the
                # user's action did not produce a usable Core, and reporting
                # "unlocked" while the runtime never came up would leave the shell
                # showing a healthy vault over a dead app. complete() is resumable,
                # so retrying the unlock is a real recovery path.
                await ctx.on_vault_unlocked()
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
    payload = status.to_payload()
    # Surface the staged-conversion state with the status it belongs to: the shell
    # keeps its own click in a component ref, which a refresh loses, so the marker
    # -- the one file the boot path consumes -- is the only source both can agree
    # on. Reading it here means the panel cannot re-offer a conversion that is
    # already queued, and cannot miss one either.
    if ctx.paths is not None:
        from sora.store.backup import conversion_pending, last_conversion_outcome

        payload["conversion_pending"] = await asyncio.to_thread(
            conversion_pending, ctx.paths
        )
        # And the last attempt's outcome: the boot log scrolls away, so without
        # this a failed conversion looks like "I clicked, restarted, nothing
        # happened" -- the button returns with no explanation.
        payload["last_conversion"] = await asyncio.to_thread(
            last_conversion_outcome, ctx.paths
        )
        # Whether a conversion staged NOW could actually run at the next start.
        #
        # UPDATED 2026-10-18 after the ordering fix (handoff §6.178). BEFORE the fix
        # this was `bool(SORA_DB_KEY)` alone, because the vault was constructed after
        # the conversion step, so no vault-derived key could exist in time. The fix
        # builds the vault FIRST, and the seven-case boot matrix confirms a staged
        # conversion now lands with NO environment variable at all -- as long as the
        # vault can unlock by itself.
        #
        # So the question is "will a key exist at the next startup?", and the answer
        # is: an explicit SORA_DB_KEY, or a CONVENIENCE vault (which unlocks without
        # a password via DPAPI). A PRIVACY vault is sealed at startup and stays
        # sealed, so its request would defer on every start -- the button must stay
        # hidden there, and the panel says why.
        #
        # Leaving this as `bool(SORA_DB_KEY)` would have hidden the entrance from
        # exactly the installs the fix just made work: the feature would work while
        # the UI still claimed it could not.
        import os as _os

        vault_mode = payload.get("mode") if payload.get("exists") else None
        payload["conversion_supported"] = (
            bool(_os.environ.get("SORA_DB_KEY")) or vault_mode == "convenience"
        )
    return make_conversation_event("vault.state", payload)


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


async def vault_stage_conversion(ctx: Any, envelope: Envelope) -> Envelope:
    """Queue the plaintext -> encrypted conversion for the next start (11.6).

    There is no "convert now" path on purpose. Measured 2026-10-18: an engine that
    merely exists -- no connection checked out, which is the ordinary state of a
    running Core -- lets the file swap succeed and then can never open the database
    again, because ``create_engine`` decides plaintext-vs-encrypted when it is built
    and does not re-read the header. The boot path performs the conversion instead,
    before any engine exists.

    The acknowledgement is explicit and required. A convenience-mode vault derives
    its key from the OS account, so the converted file can still be opened without a
    password the user knows: it stops casual file copying, not a determined local
    attacker. Saying "your data is encrypted now" without that caveat would be the
    reassuring half-truth §11.6 has been removing.
    """
    fn = ctx.backup_fns.get("stage_conversion")
    if fn is None:
        return make_error("unavailable", "conversion not initialized")
    confirm = bool(envelope.payload.get("confirm_plaintext_expiry"))
    result = await asyncio.to_thread(fn, confirm)
    if result.get("staged") is False and result.get("requires_confirmation"):
        # A refusal the shell must surface as a question, not a failure: the user
        # has to opt in to what convenience-mode encryption does not protect.
        return make_error("confirmation_required", str(result.get("error", "")))
    return make_conversation_event("vault.conversion", result)


HANDLERS = {
    CommandType.VAULT_STATUS: vault,
    CommandType.VAULT_UNLOCK: vault,
    CommandType.VAULT_LOCK: vault,
    CommandType.VAULT_REKEY: vault,
    CommandType.VAULT_STAGE_CONVERSION: vault_stage_conversion,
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
