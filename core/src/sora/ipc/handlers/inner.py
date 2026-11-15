"""Inner life, culture, world learning, skills, simulation, rituals, reflection.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    EventType,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def culture_meme_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.culture is None:
        return make_error("unavailable", "culture not initialized")
    items = await ctx.culture.list_memes()
    return make_conversation_event("culture.state", {"memes": items})


async def culture_meme_retire(ctx: Any, envelope: Envelope) -> Envelope:
    """Take one of our memes back (shared-culture §4: the use of a meme is
    bounded by the situation and the cooling-off, and the person can refuse
    one -- a refused meme must not come back on its own).

    The store's retire is what moves the row out of the active list; the
    surface then shows what is left.
    """
    if ctx.culture is None:
        return make_error("unavailable", "culture not initialized")
    retired = await ctx.culture.retire(str(envelope.payload.get("item_id", "")))
    return make_conversation_event(
        "culture.state", {"memes": await ctx.culture.list_memes(), "retired": retired}
    )


async def culture_meme_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.culture is None:
        return make_error("unavailable", "culture not initialized")
    meme = await ctx.culture.remember_meme(text_content=str(envelope.payload.get("text", "")))
    return make_conversation_event("culture.state", {"meme": meme})


async def _inner_state(ctx: Any) -> dict[str, Any]:
    """Both lists in one read.

    "What she is holding back" and "what she chose to let out" are two halves
    of the same answer, and a surface that has to ask twice can show the two
    halves out of step (a thought shared in one window and still listed as
    private in the next).
    """
    if ctx.inner is None:
        return {"thoughts": [], "shared": [], "enabled": False}
    return {
        "thoughts": await ctx.inner.list_private(),
        "shared": await ctx.inner.list_shared(),
        # Whether she keeps her private thoughts at all (inner-life §11). The
        # surface needs it: a switch the user cannot see the state of is not a
        # switch.
        "enabled": await ctx.inner.private_space_enabled(),
    }


async def inner_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    return make_conversation_event("inner.state", await _inner_state(ctx))


async def inner_forget(ctx: Any, envelope: Envelope) -> Envelope:
    """Forget one thing of hers (inner-life §10: 用户查看/删除入口).

    Only the private half: what she already let out was SAID, and the copy in
    the conversation is not ours to erase. The words themselves go -- a delete
    that only hides the row would make "I asked you to forget it" a fiction.
    """
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    forgotten = await ctx.inner.forget_private_item(
        str(envelope.payload.get("thought_id", ""))
    )
    state = await _inner_state(ctx)
    # P-313: broadcast like its two siblings (share/hide above) do. This handler
    # was the ONLY one of the three that never emitted, so deleting a thought in
    # window A left window B still listing it -- the card showed a thought that
    # no longer exists. Same reason as the comments up there: her private space is
    # not visible to only one window. The broadcast carries the two LISTS, never
    # the text (the text only leaves through the gate).
    try:
        await ctx.emit("inner.state", state)
    except Exception:  # noqa: BLE001 - a broadcast never fails the decision
        logger.warning("inner.state broadcast skipped", exc_info=True)
    return make_conversation_event("inner.state", {**state, "forgotten": forgotten})


async def inner_space_set(ctx: Any, envelope: Envelope) -> Envelope:
    """Turn her private space on or off (inner-life §11).

    The spec's acceptance criterion: 「用户关闭私密内容后，后续主动和普通对话
    不再使用它」. Closing it stops the keeping (the capture) and the using
    (the proactive path); it does NOT erase what she already kept -- looking
    at her private self is not the right to rewrite its history (§4).
    """
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    raw = envelope.payload.get("enabled")
    enabled = raw if isinstance(raw, bool) else str(raw).strip().casefold() in {
        "1",
        "true",
        "on",
        "yes",
    }
    await ctx.inner.set_private_space_enabled(enabled)
    return make_conversation_event("inner.state", await _inner_state(ctx))


async def _speak_the_line(ctx: Any, envelope: Envelope, thought_id: str) -> None:
    """She says it now.

    The gesture 「读给我听」 has to have a consequence where the user reads her
    words -- the conversation, not only a card. So the line she let out becomes
    ONE assistant message in that conversation, and the shell sees it through
    the same broadcast every other message arrives with.

    The content comes from the ONE gate the inner layer owns (reached through
    the store's shared_thought reader), so a sealed thought never reaches the
    conversation. Best-effort: if the conversation is missing or the write
    fails, the decision still stands and the card still shows it.

    Note the indirection is deliberate: the truth-boundary guard
    (tests/test_inner_privacy.py) forbids any file outside the inner layer
    from even NAMING the export gate, so this module asks the inner layer for
    the line instead of reaching for it.
    """
    conversation_id = str(envelope.payload.get("conversation_id") or "").strip()
    if not conversation_id or getattr(ctx, "conversations", None) is None:
        return
    try:
        thought = await ctx.inner.shared_thought(thought_id)
        if not thought:
            return
        if thought.get("kind") == "draft":
            # 一段没写完的稿子不进对话：规格 §4.2 说被拒的贡献与超时截断的半截草稿
            # 「不当作成品喂回模型」。用户仍然能在卡片里读到它——只是它不冒充她
            # 说出口的一句话。
            return
        line = str(thought.get("content") or "")
        if not line:
            return
        # P-235: the row stamp rides along, so the live bubble and the reloaded
        # history read the same minute (P-57/P-234 class).
        stamp: dict[str, str] = {}
        message_id = await ctx.conversations.insert_message(
            conversation_id=conversation_id,
            role="assistant",
            content=line,
            status="complete",
            produced_by="inner",
            stamp=stamp,
        )
        await ctx.emit(
            "conversation.message",
            {
                "id": message_id,
                "conversation_id": conversation_id,
                "role": "assistant",
                "content": line,
                "status": "complete",
                "created_at": stamp.get("created_at"),
            },
        )
    except Exception:  # noqa: BLE001 - a gesture must not fail on the speech
        logger.warning("inner line not spoken", exc_info=True)


async def inner_share(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    thought_id = str(envelope.payload.get("thought_id", ""))
    res = await ctx.inner.decide_share(thought_id, share=True)
    await _speak_the_line(ctx, envelope, thought_id)
    state = await _inner_state(ctx)
    # 她决定说与不说，别的窗口也得知道：私密空间不是只有这一个窗口看得见。
    # 广播的是**两份名单**，不是正文——正文仍旧只能从那道闸出来。
    try:
        await ctx.emit("inner.state", state)
    except Exception:  # noqa: BLE001 - a broadcast never fails the decision
        logger.warning("inner.state broadcast skipped", exc_info=True)
    return make_conversation_event("inner.state", {**res, **state})


async def inner_hide(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.inner is None:
        return make_error("unavailable", "inner not initialized")
    thought_id = str(envelope.payload.get("thought_id", ""))
    res = await ctx.inner.decide_share(thought_id, share=False)
    state = await _inner_state(ctx)
    # 收回也一样要告诉别的窗口：否则 A 窗口收回了，B 窗口还显示着「她已经说过」。
    try:
        await ctx.emit("inner.state", state)
    except Exception:  # noqa: BLE001 - a broadcast never fails the decision
        logger.warning("inner.state broadcast skipped", exc_info=True)
    return make_conversation_event("inner.state", {**res, **state})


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


async def skill_set_enabled(ctx: Any, envelope: Envelope, *, enabled: bool) -> Envelope:
    """Admit or withdraw one learned skill (§6 step 7, §15).

    Shared by ``skill.enable`` and ``skill.disable``: they are the same
    transition in opposite directions, and giving each its own body would let
    the two drift until the pair stopped being symmetrical.

    Enabling is *not* the same as being able to claim the skill. The reply
    carries ``can_claim`` and ``needs_practice`` so a surface can show "she has
    this procedure but has not shown she can do it" instead of a toggle that
    looks like it did nothing.
    """
    if ctx.skills is None:
        return make_error("unavailable", "skills not initialized")
    skill_id = str(envelope.payload.get("skill_id", "")).strip()
    if not skill_id:
        return make_error("invalid_request", "skill_id is required")
    from sora.capability.skill_files import valid_skill_id

    if not valid_skill_id(skill_id):
        return make_error("invalid_request", "invalid skill id")
    result = await ctx.skills.set_skill_enabled(skill_id, enabled=enabled)
    return make_conversation_event(
        "skill.state",
        {**result, "capabilities": await ctx.skills.list_capabilities()},
    )


async def skill_enable(ctx: Any, envelope: Envelope) -> Envelope:
    return await skill_set_enabled(ctx, envelope, enabled=True)


async def skill_disable(ctx: Any, envelope: Envelope) -> Envelope:
    return await skill_set_enabled(ctx, envelope, enabled=False)


async def skill_explain(ctx: Any, envelope: Envelope) -> Envelope:
    """Why she may not claim one skill (spec §12 ``explain_skill_limit``).

    §13's first failure mode is "模型知道 API 就宣称有能力", and the defence is
    an answer the user can check. A bare ``can_claim: false`` cannot be told
    apart from "no such skill", "never tried", "tried and failed", or "you
    switched it off" -- so the honest "I have the steps but nothing proves I can
    do them" reads exactly like the wrong "I can't do that".

    Read-only: the verdict comes from the ledger's own gates, so this cannot
    disagree with what ``claim_can_do`` actually decides. An unknown skill is
    answered, not rejected -- "没有登记过" is the most useful thing to say and
    is not an input error.
    """
    if ctx.skills is None:
        return make_error("unavailable", "skills not initialized")
    skill_id = str(envelope.payload.get("skill_id", "")).strip()
    if not skill_id:
        return make_error("invalid_request", "skill_id is required")
    from sora.capability.skill_files import valid_skill_id

    if not valid_skill_id(skill_id):
        return make_error("invalid_request", "invalid skill id")
    explanation = await ctx.skills.explain_skill_limit(skill_id)
    return make_conversation_event(EventType.SKILL_LIMIT, explanation)


async def skill_competence(ctx: Any, envelope: Envelope) -> Envelope:
    """The evidence behind one skill's verdict (spec §12 ``get_competence``).

    ``skill.explain`` returns a *reason* ("never measured", "suspended after
    failures"); this returns the numbers that reason was drawn from. They are
    separate commands because they answer different questions -- a surface that
    wants to render a profile ("3 successes, 1 failure, last checked Tuesday")
    should not have to parse prose, and the sentence is not a substitute for the
    record.

    The reply may contain ``unavailable_fields``: the spec's §7
    ``CompetenceProfile`` lists ten fields and the schema can represent seven.
    ``environment_profile``, ``calibration_error`` and ``known_limits`` have no
    column, so they are **named** rather than returned as zeros -- a
    ``calibration_error`` of ``0.0`` would read as "measured, and perfectly
    calibrated". A surface must show them as unavailable, not as good news.

    Read-only. An unknown skill is answered, like ``skill.explain``: "没有登记过"
    is a useful answer and not an input error.
    """
    if ctx.skills is None:
        return make_error("unavailable", "skills not initialized")
    skill_id = str(envelope.payload.get("skill_id", "")).strip()
    if not skill_id:
        return make_error("invalid_request", "skill_id is required")
    from sora.capability.skill_files import valid_skill_id

    if not valid_skill_id(skill_id):
        return make_error("invalid_request", "invalid skill id")
    environment = envelope.payload.get("environment")
    competence = await ctx.skills.get_competence(
        skill_id,
        None if environment is None else str(environment),
    )
    return make_conversation_event(EventType.SKILL_COMPETENCE_STATE, competence)


async def skill_delete(ctx: Any, envelope: Envelope) -> Envelope:
    """Remove one learned skill entirely (§12 retire_skill; §15 "delete").

    Both halves must go together. Deleting only the file would leave a ledger
    row asserting an ability whose operational knowledge is gone; deleting only
    the row would leave a directory that ``index()`` still lists. So this
    removes the body and then the capability, and reports each half separately
    so a partial outcome is visible instead of being rounded to "ok".
    """
    if ctx.skills is None:
        return make_error("unavailable", "skills not initialized")
    skill_id = str(envelope.payload.get("skill_id", "")).strip()
    if not skill_id:
        return make_error("invalid_request", "skill_id is required")
    from sora.capability.skill_files import valid_skill_id

    if not valid_skill_id(skill_id):
        return make_error("invalid_request", "invalid skill id")
    file_removed = False
    if ctx.skill_store is not None:
        file_removed = await ctx.skill_store.delete(skill_id)
    ledger = await ctx.skills.retire_skill_capability(skill_id)
    return make_conversation_event(
        "skill.state",
        {
            "skill_id": skill_id,
            "file_removed": file_removed,
            "capability_removed": ledger["removed"],
            # "nothing to delete" is a legitimate answer and must not be
            # presented as a successful deletion of something that existed.
            "deleted": file_removed or ledger["found"],
            "capabilities": await ctx.skills.list_capabilities(),
        },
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


async def temporal_landmark_remove(ctx: Any, envelope: Envelope) -> Envelope:
    """Take one back (temporal-rituals §7).

    The row goes away, so the prompt stops carrying it too -- she can no
    longer bring up something the person took back.
    """
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    removed = await ctx.temporal.remove_landmark(
        str(envelope.payload.get("landmark_id", ""))
    )
    return make_conversation_event(
        "temporal.state",
        {"landmarks": await ctx.temporal.list_landmarks(), "removed": removed},
    )


async def temporal_ritual_list(ctx: Any, envelope: Envelope) -> Envelope:
    """The rituals the two of you agreed on, and where each one stands."""
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    return make_conversation_event(
        "temporal.state",
        {
            "rituals": await ctx.temporal.ritual_overview(),
            # 搁置的仪式不在上面那份里：她不再问它，但人得能看见它、把它捡回来。
            "paused": await ctx.temporal.paused_ritual_overview(),
        },
    )


async def temporal_ritual_create(ctx: Any, envelope: Envelope) -> Envelope:
    """Agree on one (temporal-rituals §8: a user-confirmed ritual).

    A ritual is something the person agreed to -- so it is created only when
    the person asks for it, and it starts as an agreement, not as a debt.
    """
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    title = str(envelope.payload.get("title", "")).strip()
    if not title:
        # The one vocabulary for "that request does not make sense" --
        # invalid_request already exists (and the shell already has a Chinese
        # sentence for it). A second code for the same fact would make the
        # shell fall back to its generic sentence.
        return make_error("invalid_request", "a ritual needs a title")
    try:
        ritual = await ctx.temporal.create_ritual(
            title=title,
            schedule_hint=str(envelope.payload.get("schedule_hint", "daily")),
            first_at=str(envelope.payload.get("first_at", "")) or None,
        )
    except ValueError as exc:
        # A cadence we do not know is not one we may quietly turn into "daily".
        return make_error("invalid_request", str(exc))
    return make_conversation_event(
        "temporal.state",
        {"ritual": ritual, "rituals": await ctx.temporal.ritual_overview()},
    )


async def temporal_ritual_confirm(ctx: Any, envelope: Envelope) -> Envelope:
    """Say it happened. Confirming is the person's own word, not a click."""
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    note = str(envelope.payload.get("note", ""))
    occurrence_id = str(envelope.payload.get("occurrence_id", ""))
    ritual_id = str(envelope.payload.get("ritual_id", ""))
    if occurrence_id:
        confirmed = await ctx.temporal.confirm_occurrence(occurrence_id, note=note)
    elif ritual_id:
        # The person says "it happened" -- they should not have to name which
        # occurrence, because they mean the one in front of them.
        confirmed = await ctx.temporal.confirm_current(ritual_id, note=note)
    else:
        return make_error("invalid_request", "a ritual confirmation needs a ritual")
    return make_conversation_event(
        "temporal.state",
        {"confirmed": confirmed, "rituals": await ctx.temporal.ritual_overview()},
    )


async def temporal_ritual_update(ctx: Any, envelope: Envelope) -> Envelope:
    """Change it (temporal-rituals §8: a ritual must be modifiable)."""
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    payload = envelope.payload
    updated = await ctx.temporal.update_ritual(
        str(payload.get("ritual_id", "")),
        title=str(payload.get("title", "")) or None,
        schedule_hint=str(payload.get("schedule_hint", "")) or None,
        next_at=str(payload.get("next_at", "")) or None,
    )
    if updated is None:
        return make_error("invalid_request", "no such ritual, or it needs a name")
    return make_conversation_event(
        "temporal.state",
        {"ritual": updated, "rituals": await ctx.temporal.ritual_overview()},
    )


async def temporal_ritual_skip(ctx: Any, envelope: Envelope) -> Envelope:
    """Skip this one (temporal-rituals §8: a ritual must be skippable).

    Skipping is not failing. It closes the occurrence, the chain continues,
    and nobody is asked about it again.
    """
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    occurrence_id = str(envelope.payload.get("occurrence_id", ""))
    ritual_id = str(envelope.payload.get("ritual_id", ""))
    if occurrence_id:
        skipped = await ctx.temporal.skip_occurrence(occurrence_id)
    elif ritual_id:
        skipped = await ctx.temporal.skip_current(ritual_id)
    else:
        return make_error("invalid_request", "a skip needs a ritual")
    return make_conversation_event(
        "temporal.state",
        {"skipped": skipped, "rituals": await ctx.temporal.ritual_overview()},
    )


async def temporal_ritual_pause(ctx: Any, envelope: Envelope) -> Envelope:
    """Set it down for now (temporal-rituals §8: pausable)."""
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    paused = await ctx.temporal.set_ritual_paused(
        str(envelope.payload.get("ritual_id", "")), True
    )
    if not paused:
        # 没有这一行：一声不响地什么也不做，卡片会以为按下了。
        return make_error("invalid_request", "这个仪式已经不在清单里了")
    return make_conversation_event(
        "temporal.state",
        {"paused": True, "rituals": await ctx.temporal.ritual_overview()},
    )


async def temporal_ritual_resume(ctx: Any, envelope: Envelope) -> Envelope:
    """Pick it up again."""
    if ctx.temporal is None:
        return make_error("unavailable", "temporal not initialized")
    resumed = await ctx.temporal.set_ritual_paused(
        str(envelope.payload.get("ritual_id", "")), False
    )
    if not resumed:
        # 同上：拿起来的是一行不存在的仪式，要告诉人，不要静默。
        return make_error("invalid_request", "这个仪式已经不在清单里了")
    return make_conversation_event(
        "temporal.state",
        {"resumed": True, "rituals": await ctx.temporal.ritual_overview()},
    )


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
    CommandType.CULTURE_MEME_RETIRE: culture_meme_retire,
    CommandType.INNER_LIST: inner_list,
    CommandType.INNER_SHARE: inner_share,
    CommandType.INNER_HIDE: inner_hide,
    CommandType.INNER_SPACE_SET: inner_space_set,
    CommandType.INNER_FORGET: inner_forget,
    CommandType.WORLD_INTEREST_LIST: world_interest_list,
    CommandType.WORLD_CLAIM_LIST: world_claim_list,
    CommandType.SKILL_LIST: skill_list,
    CommandType.SKILL_ENABLE: skill_enable,
    CommandType.SKILL_DISABLE: skill_disable,
    CommandType.SKILL_DELETE: skill_delete,
    CommandType.SKILL_EXPLAIN: skill_explain,
    CommandType.SKILL_COMPETENCE: skill_competence,
    CommandType.SIM_PLAN: sim_plan,
    CommandType.SIM_LIST: sim_list,
    CommandType.TEMPORAL_LANDMARK_LIST: temporal_landmark_list,
    CommandType.TEMPORAL_LANDMARK_ADD: temporal_landmark_add,
    CommandType.TEMPORAL_LANDMARK_REMOVE: temporal_landmark_remove,
    CommandType.TEMPORAL_RITUAL_LIST: temporal_ritual_list,
    CommandType.TEMPORAL_RITUAL_CREATE: temporal_ritual_create,
    CommandType.TEMPORAL_RITUAL_CONFIRM: temporal_ritual_confirm,
    CommandType.TEMPORAL_RITUAL_SKIP: temporal_ritual_skip,
    CommandType.TEMPORAL_RITUAL_PAUSE: temporal_ritual_pause,
    CommandType.TEMPORAL_RITUAL_RESUME: temporal_ritual_resume,
    CommandType.TEMPORAL_RITUAL_UPDATE: temporal_ritual_update,
    CommandType.REFLECTION_LIST: reflection_list,
    CommandType.REFLECTION_INDUCT: reflection_induct,
    CommandType.REFLECTION_CANDIDATES: reflection_candidates,
    CommandType.REFLECTION_PROMOTE: reflection_promote,
    CommandType.REFLECTION_REJECT: reflection_reject,
}
