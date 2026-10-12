"""Inner life, culture, world learning, skills, simulation, rituals, reflection.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def culture_meme_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.culture is None:
        return make_error("unavailable", "culture not initialized")
    items = await ctx.culture.list_memes()
    return make_conversation_event("culture.state", {"memes": items})


async def culture_meme_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.culture is None:
        return make_error("unavailable", "culture not initialized")
    meme = await ctx.culture.remember_meme(text_content=str(envelope.payload.get("text", "")))
    return make_conversation_event("culture.state", {"meme": meme})


async def inner_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    items = await ctx.inner.list_private()
    return make_conversation_event("inner.state", {"thoughts": items})


async def inner_share(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    res = await ctx.inner.decide_share(str(envelope.payload.get("thought_id", "")), share=True)
    return make_conversation_event("inner.state", res)


async def inner_hide(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    res = await ctx.inner.decide_share(str(envelope.payload.get("thought_id", "")), share=False)
    return make_conversation_event("inner.state", res)


async def world_interest_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.world is None:
        return make_error("unavailable", "world not initialized")
    return make_conversation_event("world.state", {"interests": await ctx.world.list_interests()})


async def world_claim_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.world is None:
        return make_error("unavailable", "world not initialized")
    await ctx.world.expire_old_claims()
    return make_conversation_event("world.state", {"claims": await ctx.world.active_claims()})


async def skill_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.skills is None:
        return make_error("unavailable", "skills not initialized")
    return make_conversation_event(
        "skill.state", {"capabilities": await ctx.skills.list_capabilities()}
    )


async def sim_plan(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.simulation is None or ctx.goals is None:
        return make_error("unavailable", "simulation not initialized")
    gid = str(envelope.payload.get("goal_id", ""))
    goal = await ctx.goals.get_goal(gid)
    if goal is None:
        return make_error("sim_error", "goal not found")
    pending = [s["text"] for s in goal["steps"] if s["status"] == "pending"]
    sim = await ctx.simulation.plan_goal(goal_title=goal["title"], pending_steps=pending)
    return make_conversation_event("sim.state", {"simulation": sim})


async def sim_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.simulation is None:
        return make_error("unavailable", "simulation not initialized")
    return make_conversation_event(
        "sim.state", {"simulations": await ctx.simulation.list_simulations()}
    )


async def temporal_landmark_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    return make_conversation_event(
        "temporal.state", {"landmarks": await ctx.temporal.list_landmarks()}
    )


async def temporal_landmark_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    lm = await ctx.temporal.record_landmark(
        label=str(envelope.payload.get("label", "")),
        kind=str(envelope.payload.get("kind", "milestone")),
    )
    return make_conversation_event("temporal.state", {"landmark": lm})


async def reflection_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.reflection is None:
        return make_error("unavailable", "reflection not initialized")
    return make_conversation_event(
        "reflection.state", {"reflections": await ctx.reflection.list_active()}
    )


async def reflection_induct(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.reflection is None:
        return make_error("unavailable", "reflection not initialized")
    created = await ctx.reflection.maybe_induct_from_assertions()
    return make_conversation_event(
        "reflection.state",
        {"created": created, "reflections": await ctx.reflection.list_active()},
    )


async def reflection_candidates(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.reflection is None:
        return make_error("unavailable", "reflection not initialized")
    # The review surface: observations that exist but nobody has agreed are
    # hers. They are never in `reflection.list`'s default answer.
    # Reply type is the command name, like every other command read: the shell
    # matches `expect` against it, and an event name here reads as a mismatch.
    return make_conversation_event(
        "reflection.candidates",
        {"candidates": await ctx.reflection.list_provisional()},
    )


async def reflection_promote(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.reflection is None:
        return make_error("unavailable", "reflection not initialized")
    res = await ctx.reflection.promote(reflection_id=str(envelope.payload.get("reflection_id", "")))
    if res is None:
        return make_error("reflection_error", "no provisional reflection with that id")
    return make_conversation_event(
        "reflection.promote",
        {"promoted": res, "reflections": await ctx.reflection.list_active()},
    )


async def reflection_reject(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.reflection is None:
        return make_error("unavailable", "reflection not initialized")
    # The other half of the review surface (C3-c): a person declines the
    # observation, and it leaves the queue without ever reaching the prompt.
    # Reply type is the command name, same contract as promote.
    res = await ctx.reflection.reject(reflection_id=str(envelope.payload.get("reflection_id", "")))
    if res is None:
        return make_error("reflection_error", "no provisional reflection with that id")
    return make_conversation_event(
        "reflection.reject",
        {"rejected": res, "reflections": await ctx.reflection.list_active()},
    )


HANDLERS = {
    CommandType.CULTURE_MEME_LIST: culture_meme_list,
    CommandType.CULTURE_MEME_ADD: culture_meme_add,
    CommandType.INNER_LIST: inner_list,
    CommandType.INNER_SHARE: inner_share,
    CommandType.INNER_HIDE: inner_hide,
    CommandType.WORLD_INTEREST_LIST: world_interest_list,
    CommandType.WORLD_CLAIM_LIST: world_claim_list,
    CommandType.SKILL_LIST: skill_list,
    CommandType.SIM_PLAN: sim_plan,
    CommandType.SIM_LIST: sim_list,
    CommandType.TEMPORAL_LANDMARK_LIST: temporal_landmark_list,
    CommandType.TEMPORAL_LANDMARK_ADD: temporal_landmark_add,
    CommandType.REFLECTION_LIST: reflection_list,
    CommandType.REFLECTION_INDUCT: reflection_induct,
    CommandType.REFLECTION_CANDIDATES: reflection_candidates,
    CommandType.REFLECTION_PROMOTE: reflection_promote,
    CommandType.REFLECTION_REJECT: reflection_reject,
}
