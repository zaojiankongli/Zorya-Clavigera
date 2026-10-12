"""First-run onboarding flow.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from sora.application.onboarding import OnboardingError
from sora.protocol import (
    CommandType,
    Envelope,
    make_error,
    make_onboarding_state,
)

logger = logging.getLogger(__name__)


async def _onboarding_reply(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.onboarding is None:
        return make_error("unavailable", "onboarding not initialized")
    try:
        svc = ctx.onboarding
        if envelope.type == CommandType.ONBOARDING_STATUS:
            snap = await svc.snapshot()
        elif envelope.type == CommandType.ONBOARDING_SET_VAULT:
            snap = await svc.set_vault(
                mode=str(envelope.payload.get("mode", "")),
                password=envelope.payload.get("password"),
            )
        elif envelope.type == CommandType.ONBOARDING_SET_NICKNAME:
            snap = await svc.set_nickname(nickname=str(envelope.payload.get("nickname", "")))
        elif envelope.type == CommandType.ONBOARDING_SKIP_NICKNAME:
            snap = await svc.skip_nickname()
        elif envelope.type == CommandType.ONBOARDING_ACK_CAPABILITIES:
            snap = await svc.ack_capabilities()
        elif envelope.type == CommandType.ONBOARDING_COMPLETE:
            snap = await svc.complete()
        else:
            return make_error("unknown_command", f"unknown command type {envelope.type}")
    except OnboardingError as exc:
        return make_error("onboarding_error", str(exc))
    return make_onboarding_state(asdict(snap))


HANDLERS = {
    **{
        member: _onboarding_reply for member in CommandType if str(member).startswith("onboarding.")
    },
}
