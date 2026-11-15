"""Session/system commands: handshake, health, snapshot, diagnostics.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from sora import __version__
from sora.gateway.config import disabled_status
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
    make_health_state,
    make_hello_ack,
)

logger = logging.getLogger(__name__)


async def hello(ctx: Any, envelope: Envelope) -> Envelope:
    return make_hello_ack(
        core_version=__version__,
        data_dir=ctx.data_dir,
        boot_id=ctx.boot_id,
        event_seq=ctx.event_seq,
    )


async def health_get(ctx: Any, envelope: Envelope) -> Envelope:
    db_ok = await ctx.db_ok()
    return make_health_state(
        core_version=__version__,
        db_ok=db_ok,
        providers=dict(ctx.providers),
        uptime_ms=ctx.uptime_ms,
        sqlite_vec=ctx.sqlite_vec,
        model_profile=ctx.model_profile,
    )


async def auth(ctx: Any, envelope: Envelope) -> Envelope:
    # The websocket handshake doubles as the hello: this is where a window
    # learns which process it is talking to and how far that process has got,
    # which is what makes a later gap answerable.
    return make_hello_ack(
        core_version=__version__,
        data_dir=ctx.data_dir,
        boot_id=ctx.boot_id,
        event_seq=ctx.event_seq,
    )


async def gateway_status(ctx: Any, envelope: Envelope) -> Envelope:
    state = ctx.gateway.status() if ctx.gateway is not None else disabled_status()
    return make_conversation_event("gateway.state", state)


async def core_snapshot(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.conversations is None:
        return make_error("unavailable", "conversation not initialized")
    cid = envelope.payload.get("conversation_id")
    snap = (
        await ctx.gateway.desktop_snapshot()
        if not cid and ctx.gateway is not None
        else await ctx.conversations.snapshot(str(cid) if cid else None)
    )
    snap["presentation"] = ctx.presentation.to_payload()
    snap["meta"] = {
        "core_version": __version__,
        "model_profile": ctx.model_profile,
        "voice_profile": ctx.voice_profile,
        "providers": dict(ctx.providers),
    }
    if ctx.committer is not None:
        try:
            cognitive = await ctx.committer.snapshot()
            snap["cognitive"] = {
                "revision": cognitive.revision,
                "memory_revision": cognitive.memory_revision,
                "updated_at": cognitive.current_time,
            }
        except Exception:
            logger.warning("core snapshot: cognitive read failed", exc_info=True)
            snap["cognitive"] = None
    if ctx.onboarding is not None:
        try:
            snap["onboarding"] = asdict(await ctx.onboarding.snapshot())
        except Exception:
            logger.warning("core snapshot: onboarding read failed", exc_info=True)
            snap["onboarding"] = None
    if ctx.cognition is not None:
        try:
            snap["user_facts"] = await ctx.cognition.user_model_facts()
            snap["working_memory"] = await ctx.cognition.load_working_memory()
        except Exception:
            logger.warning("core snapshot: user facts or working memory read failed", exc_info=True)
            snap["user_facts"] = None
    if ctx.emotion is not None:
        try:
            snap["mood"] = await ctx.emotion.current_mood()
            snap["emotions"] = await ctx.emotion.recent_emotions(limit=3)
        except Exception:
            logger.warning("core snapshot: mood read failed", exc_info=True)
            snap["mood"] = None
    if ctx.relationship is not None:
        try:
            snap["relationship"] = await ctx.relationship.relationship()
            snap["identity"] = await ctx.relationship.identity()
        except Exception:
            logger.warning("core snapshot: relationship read failed", exc_info=True)
            snap["relationship"] = None
    if ctx.goals is not None:
        try:
            snap["goals"] = await ctx.goals.list_goals(status="active")
        except Exception:
            logger.warning("core snapshot: goals read failed", exc_info=True)
            snap["goals"] = None
    if ctx.culture is not None:
        try:
            snap["memes"] = await ctx.culture.list_memes()
        except Exception:
            logger.warning("core snapshot: memes read failed", exc_info=True)
            snap["memes"] = None
    if ctx.reflection is not None:
        try:
            snap["reflections"] = await ctx.reflection.list_active(limit=3)
        except Exception:
            logger.warning("core snapshot: reflections read failed", exc_info=True)
            snap["reflections"] = None
    return make_conversation_event("core.snapshot_state", snap)


async def model_profiles(ctx: Any, envelope: Envelope) -> Envelope:
    from sora.ports.model_profiles import list_profiles

    return make_conversation_event("model.profiles_state", {"profiles": list_profiles()})


async def diag_get(ctx: Any, envelope: Envelope) -> Envelope:
    db_ok = await ctx.db_ok()
    # The machine's own clock and timezone (clock-change slice, temporal-rituals
    # §5 step 2). A read, and a fail-soft one: a broken read must not turn the
    # whole diagnostic into an error -- the other fields are still true.
    clock_state = None
    watch = getattr(ctx, "clock_watch", None)
    if watch is not None:
        try:
            clock_state = await watch.state()
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: clock state read failed", exc_info=True)
            clock_state = None
    # Screen presence (P-145): the signal P-134 added is live-only, and until now
    # nothing in the product READ it -- a read face nobody surfaces is still
    # write-only from the user's side. The diagnostic page is the honest minimum:
    # it is where a person goes to ask "is the app actually seeing this?".
    presence = None
    store = getattr(ctx, "presence", None)
    if store is not None:
        try:
            from sora.ipc.handlers import now_local

            now = now_local()
            presence = {
                "windows": list(store.windows_seen(now)),
                "continuous_minutes": store.continuous_minutes(now),
            }
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: presence read failed", exc_info=True)
            presence = None
    # Turns seen by the observation bus. Fail-soft like every other read here:
    # a broken window must not turn the whole diagnostic into an error.
    turn_state = None
    window = getattr(ctx, "turn_diagnostics", None)
    if window is not None:
        try:
            turn_state = window.snapshot()
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: turn window read failed", exc_info=True)
            turn_state = None
    # B4: what the packs directory mounted, and what it refused. Both halves
    # matter: "0 packs" and "3 packs, 1 refused" are different facts, and only
    # the second tells a person why the pack they dropped in did nothing.
    packs_state = None
    packs = getattr(ctx, "content_packs", None)
    if packs is not None:
        try:
            packs_state = {
                "installed": [
                    {
                        "id": item.manifest.pack_id,
                        "kind": item.manifest.kind,
                        "name": item.manifest.name,
                    }
                    for item in packs.installed
                ],
                "refused": [
                    {
                        "directory": name,
                        "reasons": [
                            {"code": refusal.code, "detail": refusal.detail}
                            for refusal in refusals
                        ],
                    }
                    for name, refusals in packs.refused
                ],
                # 通过校验但转换失败的人格包：installed 里有它，人格注册表
                # 里没有它，只有这一栏说出第二件事。
                "unusable": [
                    {"id": pack_id, "reason": reason}
                    for pack_id, reason in (getattr(ctx, "persona_pack_failures", None) or [])
                ],
            }
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: packs read failed", exc_info=True)
            packs_state = None
    # B4 收口：哪个人格在说话、请求的人格为什么没有生效。
    persona_state = None
    selection = getattr(ctx, "persona_selection", None)
    if selection is not None:
        try:
            persona_state = {
                "profile_id": selection.selected.id,
                "fallback_reason": selection.fallback_reason,
            }
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: persona selection read failed", exc_info=True)
            persona_state = None
    # 健康看板（Super-agent 借题）：非健康部件逐条列出，健康部件只有名字。
    health_state = None
    board = getattr(ctx, "health", None)
    if board is not None:
        try:
            health_state = board.snapshot()
        except Exception:  # noqa: BLE001 - a diagnostic read never fails the page
            logger.warning("diag: health board read failed", exc_info=True)
            health_state = None
    return make_conversation_event(
        "diag.state",
        {
            "core_version": __version__,
            "db_ok": db_ok,
            "providers": dict(ctx.providers),
            "model_profile": ctx.model_profile,
            "voice_profile": ctx.voice_profile,
            "sqlite_vec": ctx.sqlite_vec,
            "data_dir": ctx.data_dir,
            "uptime_ms": ctx.uptime_ms,
            "clock": clock_state,
            "presence": presence,
            # B3: the last few turns as the observation bus saw them. Before
            # this, "what did the last turn do?" was answerable only by reading
            # runs.py -- the bus existed and nothing consumed it.
            "turns": turn_state,
            "packs": packs_state,
            "persona": persona_state,
            "health": health_state,
        },
    )


async def capacity_get(ctx: Any, envelope: Envelope) -> Envelope:
    """What the machine is storing, how fast that grows, what could be cleaned.

    retention §4/§13: the settings page shows the real numbers -- the bytes
    by category, the growth measured over a window, and the forecast BAND
    (§4: 预测不是承诺 ✓). It is a READ ✓: the preview says what a retention
    policy would shed and **sheds nothing** ✓.
    """

    if ctx.capacity is None:
        return make_error("unavailable", "capacity not initialized")
    try:
        report = await ctx.capacity.report()
    except Exception:  # noqa: BLE001 - a failed measurement is "unknown", not a crash
        return make_error("unavailable", "capacity read failed")
    return make_conversation_event("capacity.state", report)


async def retention_get(ctx: Any, envelope: Envelope) -> Envelope:
    """Every retention policy, what it says now, and what it would shed.

    retention §10: the person sets the categories. The preview rides along
    so the effect of a choice is visible BEFORE the choice (retention §11).
    """

    if ctx.capacity is None:
        return make_error("unavailable", "capacity not initialized")
    try:
        policies = await ctx.capacity.retention_policies()
    except Exception:  # noqa: BLE001 - a failed read is "unknown", not a crash
        return make_error("unavailable", "retention read failed")
    return make_conversation_event("retention.state", {"policies": policies})


async def retention_set(ctx: Any, envelope: Envelope) -> Envelope:
    """Change one retention policy.

    The row it writes is the row the retention run reads, so the next run
    honours it -- there is no second copy of the answer.
    """

    if ctx.capacity is None:
        return make_error("unavailable", "capacity not initialized")
    payload = envelope.payload
    name = str(payload.get("policy", "")).strip()
    if not name:
        return make_error("invalid_request", "a policy name is required")

    def _int_or_none(key: str) -> int | None:
        raw = payload.get(key)
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be a whole number") from exc

    enabled_raw = payload.get("enabled")
    try:
        enabled = None if enabled_raw is None else bool(enabled_raw)
        await ctx.capacity.set_retention_policy(
            name,
            keep_days=_int_or_none("keep_days"),
            max_rows=_int_or_none("max_rows"),
            enabled=enabled,
        )
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    except Exception:  # noqa: BLE001 - a failed write is "not done", not a crash
        return make_error("unavailable", "retention write failed")
    return make_conversation_event(
        "retention.state", {"policies": await ctx.capacity.retention_policies()}
    )


HANDLERS = {
    CommandType.HELLO: hello,
    CommandType.HEALTH_GET: health_get,
    CommandType.AUTH: auth,
    CommandType.GATEWAY_STATUS: gateway_status,
    CommandType.CORE_SNAPSHOT: core_snapshot,
    CommandType.MODEL_PROFILES: model_profiles,
    CommandType.DIAG_GET: diag_get,
    CommandType.CAPACITY_GET: capacity_get,
    CommandType.RETENTION_GET: retention_get,
    CommandType.RETENTION_SET: retention_set,
}
