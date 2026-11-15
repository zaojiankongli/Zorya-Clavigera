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

#: Directory (under <root>/backups) holding the conversion rollback archive.
ROLLBACK_ARCHIVE_DIR = "conversion-rollback"


def conversion_rollback_status(paths: Any) -> dict[str, Any]:
    """Describe the plaintext rollback archive a successful conversion leaves behind.

    P-02 (measured 2026-10-19): after a conversion the disk used to still hold a
    **plaintext whole-database copy** at `backups/conversion-rollback/<db name>` --
    1,015,808 B and 237 tables readable WITHOUT the key in the sample. The decision
    taken (docs/compose/spec/conversion-rollback-archive-decision-20261019.md) is that
    the copy lives only as long as the swap needs it: it is deleted right after a
    successful swap, and a crash leftover is swept on the next start (see
    `sweep_conversion_rollback_archive`). This status therefore normally reports
    `exists: False`; when it reports True the copy is a leftover whose removal has not
    happened yet, and telling the user is still better than silence.

    The relative path is built from the known directory + file name rather than from
    `relative_to(paths.root)`: an absolute user path does not belong in a payload that
    is rendered (and screenshotted), and the two constants are the whole truth here.
    """
    if paths is None:
        return {"exists": False, "bytes": None, "relative_path": None}
    archive = paths.backups / ROLLBACK_ARCHIVE_DIR / paths.db_path.name
    try:
        size = archive.stat().st_size
    except FileNotFoundError:
        return {"exists": False, "bytes": None, "relative_path": None}
    except OSError:
        # 「文件不存在」以外的读失败（目录不可读、路径被同名文件占住）也会让面板
        # 显示「没有残留」，那与事实相反。答案照旧不报错，但这一条要留痕。
        logger.warning("vault: rollback archive could not be stat'ed", exc_info=True)
        return {"exists": False, "bytes": None, "relative_path": None}
    return {
        "exists": True,
        "bytes": int(size),
        "relative_path": f"{ROLLBACK_ARCHIVE_DIR}/{archive.name}",
    }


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
        except Exception:  # noqa: BLE001 - 上锁本身不能被这一步拖垮
            # 顺序已经保证了 fail-closed（先关门再上锁），所以这次不否决上锁；
            # 但协调器在这一刻抛了异常，一句日志都不留会让它以后无声地复发。
            logger.warning("上锁时步骤闸门没能作废", exc_info=True)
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
                # assembled.
                #
                # A failure here propagates: the unlock itself succeeded, but the
                # user's action did not produce a usable Core, and reporting
                # "unlocked" while the runtime never came up would leave the shell
                # showing a healthy vault over a dead app. complete() is resumable,
                # so retrying the unlock is a real recovery path.
                await ctx.on_vault_unlocked()
                # W3 (measured 2026-10-19, U1): the reply used to carry the status
                # object built BEFORE the completion ran, so the panel printed
                # "数据库 未加密（明文文件）" immediately after a successful unlock --
                # the one moment the user is looking for a truthful answer. The file
                # was already ENCRYPTED by then; only the reading was stale. Re-read
                # AFTER the completion instead of reordering the completion before
                # the unlock (impossible: the key comes from the unlock).
                status = ctx.vault_service.status()
                # The window is over, so stop reporting a blocked Core. Without this
                # the unlock reply -- the very frame that ends the block -- would
                # still say "startup_blocked: true", and the shell would keep the
                # unlock screen up over a Core that is fully assembled.
                ctx.startup_blocked = False
                ctx.startup_block_reason = None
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
    # Sealed boot (S4): whether this Core is WAITING for an unlock rather than
    # broken. Measured 2026-10-19 (U1): the shell had no way to know, so it rendered
    # the sealed window as an app-level error banner. Reported on the status the
    # shell already polls, because that is the one frame it is guaranteed to read
    # before it decides how to render startup -- a separate command would arrive
    # after the decision had been made.
    #
    # Both keys are always present (not only when true): a field that disappears
    # when it is false cannot be distinguished from a field Core forgot to send,
    # which is how "no data" reads as "no problem" (the same rule
    # `db_encrypted: null` follows).
    payload["startup_blocked"] = bool(ctx.startup_blocked)
    payload["startup_block_reason"] = ctx.startup_block_reason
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
        # Always present (an object even when absent), same rule as startup_blocked:
        # a field that disappears cannot be told apart from a field Core forgot.
        payload["conversion_rollback"] = conversion_rollback_status(ctx.paths)
        # WHICH key opened the live database (P-16, 2026-07-20): "vault" | "env" |
        # null. A database opened with the environment key is NOT held by the
        # vault, and the panel has to be able to say that -- otherwise "已加密"
        # is true and "保险库握着它" is a claim the file does not support.
        from sora.store.db import db_key_source

        payload["db_key_source"] = db_key_source()
        # Whether a conversion staged NOW could actually run at the next start.
        #
        # The question is "will a key exist at the next startup?". Three sources can
        # answer yes, and they are NOT interchangeable -- the shell has to tell the
        # user what will happen, so the answer travels as two keys:
        #
        #   SORA_DB_KEY                 -> runs with no interaction at all
        #   convenience vault, unlocked -> DPAPI unlocks it at startup, same
        #   privacy vault               -> the key arrives only after the user types
        #                                  the password, so the NEXT START WILL ASK
        #                                  (that is `conversion_needs_unlock`)
        #
        # UPDATED 2026-10-19 (S3). The old answer was
        # `bool(SORA_DB_KEY) or mode == "convenience"`, which was true when it was
        # written: a privacy vault was sealed at startup, the sealed window did not
        # exist, and its staged conversion deferred forever. S2b changed that -- the
        # boot now WAITS for the unlock and then converts in the same start -- so
        # the old answer became a "the feature works while the UI says it cannot"
        # report, the exact reverse-defect §6.180 was written about.
        #
        # Two honest refinements, both from measured failures:
        #
        # * A convenience vault counts only if it REALLY unlocked. `mode ==
        #   "convenience"` assumes DPAPI can open it, which is false after a Windows
        #   user change or a machine move (`continuity/vault.py` "DPAPI unwrap
        #   failed"). Reporting supported there would promise a conversion that
        #   refuses to start instead. §6.180 recorded this optimism as a known gap;
        #   this closes it by asking the live state instead of the mode name.
        # * A privacy vault counts, but says the unlock will be asked for --
        #   otherwise the panel would offer "下次启动时加密" with no warning that the
        #   next launch stops at a password prompt.
        import os as _os

        vault_mode = payload.get("mode") if payload.get("exists") else None
        vault_state = payload.get("state") if payload.get("exists") else None
        has_env_key = bool(_os.environ.get("SORA_DB_KEY"))
        # "Really unlocked now" is the witness for a convenience vault, the same way
        # the file header is the witness for db_encrypted: a mode name is an
        # intention, the live state is a fact.
        convenience_ready = vault_mode == "convenience" and vault_state == "unlocked"
        privacy_ready = vault_mode == "privacy"
        needs_unlock = privacy_ready and not has_env_key
        payload["conversion_supported"] = bool(
            has_env_key or convenience_ready or privacy_ready
        )
        # Said separately from "supported": supported answers "can it land", this
        # answers "what will it cost me at the next start". A privacy vault can land
        # AND will stop at a password prompt; collapsing the two would either hide
        # the entrance or fail to warn.
        payload["conversion_needs_unlock"] = needs_unlock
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
