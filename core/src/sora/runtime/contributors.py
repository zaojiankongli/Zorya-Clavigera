"""Prompt contributor functions (architecture-evolution §A4).

Moved verbatim from RunController's private ``_prompt_*`` methods: same
guards, same strings, same return contracts. Each function takes its stores
as explicit parameters -- a contributor's dependencies are read off its
signature, not discovered by constructing a whole RunController in tests.

The controller binds them into its handler map at construction; the prompt
registry (which spec runs, at what priority) is untouched by this move.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


async def self_life(companion_life: Any, _user_text: str) -> str | None:
    """早空's own declared life, contributed under a priority memory facts outrank."""
    from sora.persona.registry import SELF_LIFE_TEXT

    # companion-life-slice §1.4: one extra line of REAL availability
    # (workday phase or active override) so "你最近在干嘛" answers from
    # data. One line, availability vocabulary only -- the store never
    # claims bodily experience, and this stays inside the self-life
    # budget (a second block evicted user memories once, 11.4).
    line = None
    if companion_life is not None:
        try:
            from datetime import datetime as _dt

            phase = await companion_life.derive_life_state(_dt.now().astimezone())
            line = f"当前生活状态：{phase.summary}。"
        except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
            logger.warning("contributor self_life: life state read failed", exc_info=True)
            line = None
    if line is None:
        return SELF_LIFE_TEXT
    return f"{SELF_LIFE_TEXT}\n{line}"


async def output_rules(profile_id: str | None, _user_text: str) -> str | None:
    """The persona's output rules, when that profile carries any.

    The rules (reply length, no inner monologue, one exclamation mark) and the
    one negative example the persona ruler asks for. None means the profile
    has no extra rules and this contributes nothing -- which is how the
    provider A/B compares two personas without changing anything else.
    """

    from sora.persona.registry import persona_output_rules

    return persona_output_rules(profile_id)


async def energy_load(energy: Any, _user_text: str) -> str | None:
    """Her current load, as a tendency word (energy-load §3.2).

    §8 asks that load "affect activity and expression length, and never be
    described as a real bodily physiological measure". This is the read half
    of that: one line, only when the day is outside the quiet bands, drawn
    from a vocabulary table that the persona fences check.

    Returns None on a quiet day -- the quiet discipline. A contributor that
    always adds a line spends budget on every turn to say "load is normal",
    and 11.4 already measured what that costs (a second block evicted user
    memories once).
    """
    if energy is None:
        return None
    try:
        view = await energy.load_view()
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    line = _load_line(view)
    if line is None:
        return None
    from sora.presence.energy_vocab import LOAD_FRAME

    return f"{LOAD_FRAME}\n{line}"


def _load_line(view: dict[str, Any]) -> str | None:
    """The vocabulary line for one load read, or None when quiet."""
    from sora.presence.energy_vocab import LOAD_LINES

    load = str(view.get("interaction_load") or "")
    cognitive = str(view.get("cognitive_load") or "")
    return LOAD_LINES.get((load, cognitive))


async def mood(emotion: Any, _user_text: str) -> str | None:
    """Her current mood, as one tendency line (audit G-01).

    The data was already there: `mood_state» carries valence/arousal, and it was
    read by the voice tone and the IPC surface -- but never by the words she
    says, while `committer.snapshot»'s own frame claimed 「下方记忆、关系、情绪」
    were present. This is that missing line. Two guards keep it honest: an
    ordinary band contributes nothing (quiet discipline), and a stale row is
    not "now" (the mood store has no decay path).

    None means she stays quiet: no emotion store, no row, an ordinary day, a
    stale row, or an unreadable one. One prompt line never breaks a turn.
    """

    if emotion is None:
        return None
    try:
        view = await emotion.current_mood()
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    if not view:
        return None
    from sora.presence.mood_vocab import mood_if_current, mood_line

    # P-341: the same rule the face, the voice style, the self model and the diary
    # use -- one implementation, so a change to "what counts as now" cannot reach
    # four consumers and miss the fifth (P-337 found the face, P-338 two more, P-340
    # the diary). This was the last hand-rolled copy.
    view = mood_if_current(view)
    if view is None:
        return None
    try:
        return mood_line(float(view["valence"]), float(view["arousal"]))
    except (KeyError, TypeError, ValueError):
        return None


async def time_context(clock: Any, _user_text: str) -> str | None:
    """The local wall clock and weekday, one line every turn (audit G-10).

    The ruler's assembly order puts 「时间上下文 | 时钟 + 距上次见面 | 每轮」 in
    the prompt and the template line is 「现在是：{{local_time}}，{{weekday}}」,
    but the engine shipped neither -- she could not tell 23:40 from 09:00. This
    is that line, read from the injected clock (B1) in the machine's own zone.

    None means no clock was injected: a missing clock is quiet, never an
    invented time. The line is a fact about the machine, so it does not use the
    "subjective" drop-before-facts reasoning -- it still stays optional only
    because every prompt line competes for the same window.
    """

    if clock is None:
        return None
    try:
        moment = clock.now().astimezone()
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    from sora.presence.clock_vocab import time_context_line

    return time_context_line(moment)


async def life_recent(activity: Any, _user_text: str) -> str | None:
    """Her real recent completions (B6), only when artifacts exist.

    Every line cites the project title and the artifact version, so a reply
    can reference something the user can open -- and the framing forbids
    reading the record as lifestyle claims. No artifact, no contribution:
    an honest empty beats an invented activity.
    """
    if activity is None:
        return None
    rows = await activity.recent_completions(limit=2)
    if not rows:
        return None
    lines = [
        f"- 「{row['title']}」第 {row['version']} 版已留下产物：{row['snippet']}"
        for row in rows
    ]
    return (
        "她最近真实完成的事（产物记录，可追溯；不是生活细节，不得外推）：\n"
        + "\n".join(lines)
    )


async def life_today(life_day: Any, _user_text: str) -> str | None:
    """What she actually did today, from the day record (her-day slice).

    One row per fact that already happened and is stored elsewhere (a finished
    step's artifact, a recorded schedule exception), so 「今天我…」 may only
    quote a row. An empty day contributes nothing: inventing an afternoon is
    exactly what this line exists to prevent.
    """
    if life_day is None:
        return None
    try:
        rows = await life_day.today(limit=4)
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    if not rows:
        return None
    lines: list[str] = []
    for row in rows:
        line = str(row.get("summary", "")).strip()
        if not line:
            continue
        if len(line) > 72:
            line = line[:71].rstrip() + "…"
        lines.append(f"- {line}")
    if not lines:
        return None
    return (
        "她今天真实做过的事（当天事实记录，按发生顺序，可追溯；没说过的不要编）：\n"
        + "\n".join(lines)
    )


async def committer_snapshot(committer: Any, _user_text: str) -> str | None:
    if committer is None:
        return None
    snap = await committer.snapshot()
    return (
        f"当前认知快照 revision={snap.revision}："
        "下方记忆、关系、情绪与关怀附件均来自同一已提交状态，"
        "不包含未提交或已遗忘的内容。"
    )


async def relationship_address(relationship: Any, _user_text: str) -> str | None:
    """How to address the person, by relationship stage (audit G-03).

    character.md's stage table has a 称呼 column and the engine had ONE address
    sentence for every stage: she called a stranger and a close friend by the
    same manner. The nickname itself still comes from the static persona suffix
    (it is a fact); this adds only the STAGE-specific nuance, so the two lines
    do not repeat each other.

    Quiet when no relationship store is wired: a missing stage must not become
    an invented closeness.
    """

    if relationship is None:
        return None
    try:
        view = await relationship.prompt_view()
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    from sora.cognition.relationship import relationship_stage, stage_address_manner

    stage = relationship_stage(view.trust, view.familiarity)
    manner = stage_address_manner(stage)
    if manner is None:
        return None
    return f"称呼的分寸：{manner}"


async def relationship_history(relationship: Any, _user_text: str) -> str | None:
    """The three countable things you two have actually done (audit G-03).

    A person knows how long they have known you and what you have finished
    together. The ruler names those as the ONLY stage-advancing numbers
    (character.md: 有效互动轮次 + 相处天数 + 共同完成事项数), and the engine had
    none of them in the prompt: the stage line said 「朋友」 and nothing else.

    Read-only and quiet: a fresh install with no completed turn and nothing
    done together contributes NOTHING (there is no history to report yet).
    """

    if relationship is None:
        return None
    try:
        metrics = await relationship.activity_metrics()
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    turns = int(metrics.get("effective_turns") or 0)
    shared = int(metrics.get("shared_done") or 0)
    if turns <= 0 and shared <= 0:
        return None
    parts = [f"你们认识第 {int(metrics.get('days_known') or 0) + 1} 天"]
    if turns > 0:
        parts.append(f"来回聊过 {turns} 轮")
    if shared > 0:
        parts.append(f"一起做成过 {shared} 件事")
    return "你们之间的事实（可以自然带出来，不用每句都提）：" + "；".join(parts) + "。"


async def inner_questions(activity: Any, _user_text: str) -> str | None:
    """The questions she wrote down and has not settled (P-51 -> chat).

    Her curiosity queue already existed, but only on the life CARD; the chat
    prompt never carried it, so 「你上次想知道什么」 had no answer she could
    give -- the line she wrote was unreachable *in the place where the question
    would be asked*.

    Read-only and quiet: no question, no line. The wording says "do not invent
    an answer" because these are open questions about material, and a confident
    guess would be a fabrication.
    """

    if activity is None:
        return None
    try:
        questions = await activity.open_questions(owner="companion", limit=2)
    except Exception:  # noqa: BLE001 - one prompt line never breaks a turn
        logger.warning("prompt contributor read failed; line dropped", exc_info=True)
        return None
    texts = [
        str(item.get("question") or "").strip()
        for item in questions or []
        if str(item.get("question") or "").strip()
    ][:2]
    if not texts:
        return None
    joined = "；".join(f"「{text}」" for text in texts)
    return f"你还想知道的事（还没弄明白，可以找机会问他；不要编答案）：{joined}"


async def relationship_snippet(relationship: Any, _user_text: str) -> str | None:
    if relationship is None:
        return None
    return await relationship.prompt_snippet()


async def care_context(care: Any, _user_text: str) -> str | None:
    if care is None:
        return None
    parts = [care.non_dependency_prompt()]
    prefs = await care.list_preferences(for_model=True)
    if prefs:
        tips = "；".join(p["preference"] for p in prefs[:5])
        parts.append(f"用户关怀偏好：{tips}")
    return "\n".join(part for part in parts if part)


async def reflection_list(reflection: Any, _user_text: str) -> str | None:
    if reflection is None:
        return None
    refs = await reflection.list_active(limit=3)
    if not refs:
        return None
    return "近期反思（非用户事实）：" + "；".join(r["text"] for r in refs[:3])


async def critical_baseline(cognition: Any, _user_text: str) -> str | None:
    """Frame line for the frozen memory baseline (explicit CRITICAL facts).

    Retrieval routing decides what is *relevant*; the baseline decides what
    is *always present* -- an explicit boundary like 「别提工作」 must not
    vanish exactly when the topic turns elsewhere (design:
    memory-frozen-baseline-20261010). The frame is deliberately short: it
    names the layer, while the CRITICAL assertions themselves are merged
    into the retrieval fact pipeline (same ``assertion:{id}`` identity,
    single point of presence, same E6 quote mechanics). The frame sits at
    the top of the memory priority ladder but is still optional -- under
    stress it drops before any fact does, never the other way round.
    """
    if cognition is None:
        return None
    rows = await cognition.critical_baseline_assertions(limit=8)
    if not rows:
        return None
    return (
        "长期记忆基线（显式声明的边界与重点，每轮在场）："
        "下列 b=1 事实长期生效，不限于本轮话题。"
    )


async def tool_evidence(store: Any, _user_text: str) -> str | None:
    tool_notes = await store.recent_tool_evidence(4)
    if not tool_notes:
        return None
    lines = "\n".join(f"- {n['kind']}：{n['content']}" for n in tool_notes)
    return "近期工具记录（历史事实，供参考；不代表本次请求）：\n" + lines


async def activity_agreements(activity: Any, _user_text: str) -> str | None:
    if activity is None:
        return None
    agreements = await activity.active_agreements(for_model=True)
    if not agreements:
        return None
    lines = "; ".join(a["text"] for a in agreements[:8])
    return f"相处约定（应遵守）：{lines}"


async def shared_landmarks(temporal: Any, _user_text: str) -> str | None:
    """The moments the person recorded as shared history.

    temporal-rituals §7: a TemporalLandmark is a dated thing that happened to
    the two of us (a project finished, a first meeting, a date the person
    named). They are only useful if she can reach them, so they ride the prompt
    like the memes do.

    Capped, and quiet when there is nothing (the quiet discipline).
    """
    if temporal is None:
        return None
    landmarks = await temporal.list_landmarks(limit=5)
    if not landmarks:
        return None
    parts = []
    for item in landmarks:
        label = str(item.get("label") or "").strip()
        if not label:
            # A landmark with no name is a row nobody can mention -- it would
            # ride the prompt as a bare date.
            continue
        when = str(item.get("occurred_at") or "")[:10]
        parts.append(label + "（" + when + "）")
    if not parts:
        return None
    return "你们一起经历过的事（可以提，但别硬提）：" + "；".join(parts)


async def shared_rituals(temporal: Any, _user_text: str) -> str | None:
    """The rituals you agreed on -- asked about, never accused of.

    temporal-rituals §8: a ritual is something the two of you agreed to do
    together. §15 wants two things at once: after missing one, ASK whether to
    continue, and do NOT blame. §13 lists "missing a ritual becomes a
    relationship debt" as a failure mode to avoid.

    So this line never says what was not done, never counts, and never asks
    for an apology. It asks a question and leaves the answer to you.
    """
    if temporal is None:
        return None
    overview = await temporal.ritual_overview()
    if not overview:
        return None
    parts = []
    for item in overview:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        if item.get("due"):
            parts.append("「" + title + "」——这一个还没做，要现在做吗？")
        elif item.get("missed"):
            parts.append("「" + title + "」——上一个没做，还要继续吗？")
        if len(parts) >= 3:
            break
    if not parts:
        return None
    return "你们定过的仪式（可以问，但别追着问）：" + "；".join(parts)


# Below a day, nothing happened worth announcing (temporal-rituals §6: a
# short absence just continues the topic). Above a day, the reunion says so --
# but only in the first stretch after the app came back, because a fact
# repeated every turn is nagging, not a reunion.
_ABSENCE_WORTH_SAYING = 86400.0
_ABSENCE_IS_FRESH_FOR = 3600.0
# A week is "very long" (temporal-rituals §6): the reunion stops offering
# the backlog and restores the shared context instead.
_ABSENCE_IS_LONG = 7


async def shared_absence(
    temporal: Any,
    _user_text: str,
    conversations: Any = None,
    clock: Any = None,
) -> str | None:
    """How long the app was not running -- said once, as a fact, not a debt.

    temporal-rituals §6: the length of an absence changes how rich the
    reunion is, not how close the two of you are. §5 step 6: produce a
    ReunionContext, not an emotion.

    So this line acknowledges the time that passed and offers the open
    items. It never says "I was waiting for you" (§6: no pressure), never
    claims anything happened while you were away (§6: no claiming
    unexecuted work), and never dumps the backlog (§6: a very long absence
    restores the shared context first).

    Quiet for a short gap (§6: a short one just continues the topic) and
    quiet once the reunion has been said (a fact repeated every turn is
    nagging).
    """
    seconds = 0.0
    # The app was not running (the operational gap, §5).
    if temporal is not None:
        absence = await temporal.latest_absence()
        if absence:
            since_boot = absence.get("since_boot")
            if since_boot is not None and float(since_boot) <= _ABSENCE_IS_FRESH_FOR:
                seconds = float(absence.get("seconds") or 0.0)
    # The thread was silent: you were away even though the app never stopped
    # (§6). This one is computed live, so it speaks on the first message
    # after the silence and not on the next one.
    if conversations is not None and clock is not None:
        from datetime import datetime

        last = await conversations.previous_message_at()
        if last:
            try:
                moment = datetime.fromisoformat(str(last))
            except ValueError:
                moment = None
            if moment is not None:
                now = clock.now()
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=now.tzinfo)
                gap = max(0.0, (now - moment).total_seconds())
                if gap > seconds:
                    seconds = gap
    if seconds < _ABSENCE_WORTH_SAYING:
        return None
    days = int(seconds // 86400)
    if days < 1:
        return None
    if days >= _ABSENCE_IS_LONG:
        # A very long absence: §6 says do not dump the backlog -- restore the
        # shared context first. So this one points at what you two did, not at
        # everything that piled up.
        return "隔了" + str(days) + "天。先从你们一起做过的事说起？"
    return "隔了" + str(days) + "天。要接着哪件？"


async def culture_memes(culture: Any, _user_text: str) -> str | None:
    """The memes the person established, so she can play along.

    shared-culture §2 lists 梗 and 暗号 as part of what we share; §4 says a meme
    only becomes OURS when both sides have used it. The person's side is the
    declaration itself (「记住这个梗：……」), so the prompt carries what they
    established and she may use it -- the card then shows which have become
    ours.

    Capped, and quiet when there is nothing (the quiet discipline: a
    contributor that has nothing to say returns None).
    """
    if culture is None:
        return None
    memes = await culture.list_memes()
    if not memes:
        return None
    lines = "；".join(str(m.get("text") or "") for m in memes[:5])
    return "我们之间的梗（可以用，但别硬塞）：" + lines


async def open_episodes(episodes: Any, _user_text: str) -> str | None:
    if episodes is None:
        return None
    open_eps = await episodes.list_open(limit=2)
    if not open_eps:
        return None
    parts = []
    for episode in open_eps:
        summary = episode.get("subjective_summary") or ""
        parts.append(f"{episode['title']}（{summary[:60]}）")
    return "当前共同经历（已提交摘要，可继续）：" + "；".join(parts)


async def intentions(
    store: Any, clock: Any, user_text: str
) -> str | None:
    from sora.cognition.encoding import extract_user_intentions

    if store is None or extract_user_intentions(user_text):
        return None
    proposed = await store.propose(cue=user_text, now=clock.now().isoformat())
    if not proposed:
        return None
    lines = "；".join(item["action"] for item in proposed[:3])
    return f"未完成的约定（只作候选，不要当成已经做完）：{lines}"


async def needs_signal(needs: Any, _user_text: str) -> str | None:
    """Significant regulation signals, one tendency line each.

    needs-signal-slice §3: only levels outside the neutral band surface
    (quiet discipline -- a calm inner state contributes nothing), and the
    lines come from the curated vocabulary (no bodily claims, no demands).
    """
    if needs is None:
        return None
    view = await needs.view()
    lines = view.get("significant_lines") or []
    if not lines:
        return None
    return "她近期的内在倾向（背景参考，不是用户的事实，不要直接复述）：\n" + "\n".join(
        f"- {line}" for line in lines[:3]
    )


async def skills_index(skill_store: Any, _user_text: str) -> str | None:
    """H5: her learned skills as an index -- never the bodies.

    skill-system §1.2 progressive disclosure: the prompt carries id + name +
    one-line description per skill (bounded by render_index_lines); bodies
    are the skill_view tool's job. An empty library contributes nothing --
    "you have no skills" is noise, not context.
    """
    if skill_store is None:
        return None
    from sora.capability.skill_files import render_index_lines

    entries = await skill_store.index()
    return render_index_lines(entries)

async def programme_segment(
    programme: Any, clock: Any, _user_text: str
) -> str | None:
    """节目单的当前分段，作为这一回合的输出形状约束（G9）。

    R7 交付了 ``ProgrammeRunner.render()`` 而没有生产消费者：分段规则当时只对
    主动开口生效，对回复本身不生效，于是「这一段一次最多几句」只约束了她主动
    开口的那一句。接进提示词之后，stage 下每个回合都知道自己在哪一段。

    companion 没有节目单（``programme is None``），贡献 None，不占预算。
    """
    if programme is None:
        return None
    return programme.render(clock.now())

async def topic_thread(
    thread: Any, clock: Any, _user_text: str
) -> str | None:
    """她这一段在讲什么（G9）。

    回合历史能给出逐字记录，但「我讲到哪儿了、哪些要点已经讲过、还有什么没问完」
    只在话题线里。写入面是她的 topic_note 工具，读取面只有这里。
    """
    if thread is None:
        return None
    return thread.render(clock.now())

async def perception_screen(perception: Any, clock: Any, _user_text: str) -> str | None:
    """她刚才在屏幕上看到的（G1）。

    与文本回合看图是两件事：那张图是对方发来的，这里的画面是她自己抓的。
    没有值时不占预算，也不必说「没看到」。
    """
    if perception is None:
        return None
    return perception.render(clock.now())
