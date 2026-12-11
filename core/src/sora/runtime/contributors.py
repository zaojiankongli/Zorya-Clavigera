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
from datetime import datetime
from typing import Any

from sora.runtime.turn_scope import current_turn_scope

logger = logging.getLogger(__name__)


#: 代词与虚词组合不算话题。单个「我们」或「什么」不该把一条无关材料带进提示词。
_TOPIC_STOP_BIGRAMS = frozenset(
    {
        "我们",
        "你们",
        "他们",
        "她们",
        "咱们",
        "这个",
        "那个",
        "什么",
        "怎么",
        "这样",
        "那样",
        "现在",
        "今天",
        "因为",
        "所以",
        "但是",
        "如果",
        "可以",
        "没有",
        "就是",
        "还是",
        "一个",
        "觉得",
        "知道",
        "时候",
        "一下",
    }
)


def shares_topic(user_text: str, material: str, *, minimum: int = 2) -> bool:
    """对方这句话与这条材料是否在聊同一件事。

    每轮无条件摆在提示词里的旧事会变成播报；人类只在话题沾边时想起旧事。
    判定用中文 bigram 重合：去掉代词与虚词之后至少重 ``minimum`` 个组合；
    材料本身短于这个数时按它全部的组合算（「面试」这样的短标签重上一个组合
    就算同题）。``material`` 里没有可对照的内容时返回 False。
    """

    from sora.memory.text import chinese_bigrams

    said = chinese_bigrams(user_text) - _TOPIC_STOP_BIGRAMS
    material_bigrams = chinese_bigrams(material) - _TOPIC_STOP_BIGRAMS
    if not said or not material_bigrams:
        return False
    return len(said & material_bigrams) >= min(minimum, len(material_bigrams))


#: 计数词。只出现「多久」不算在问关系（「你回来多久了」问的是别的事）。
_RELATION_COUNT_WORDS = ("多久", "多少", "几天", "几次", "几回", "几件", "第几")
#: 关系词。计数词要与它同时出现，这一行才是这段关系的答案。
_RELATION_WORDS = ("我们", "咱们", "认识", "相处", "聊过", "说过")


def asks_about_us(user_text: str) -> bool:
    """对方是不是在问这段关系本身（认识多久、聊过多少、一起做成过几件）。"""

    return any(word in user_text for word in _RELATION_COUNT_WORDS) and any(
        word in user_text for word in _RELATION_WORDS
    )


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


async def exemplars(profile_id: str | None, _user_text: str) -> str | None:
    """她说话的样子：三段真实语气的片段（只有 conversation-v2 有）。"""

    from sora.persona.registry import persona_exemplars

    return persona_exemplars(profile_id)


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


#: 会话现场的时间分档。同 clock_vocab 的理由：说出「隔了几个小时」就够她
#: 判断语气，报出精确时刻只会被模型念出来。
_SESSION_GAP_BANDS: tuple[tuple[float, str], ...] = (
    (120.0, "刚刚"),
    (1800.0, "刚才那一会儿"),
    (21600.0, "几个小时前"),
    (43200.0, "半天前"),
)


def _gap_phrase(seconds: float) -> str:
    for limit, label in _SESSION_GAP_BANDS:
        if seconds < limit:
            return label
    return "隔了一阵"


def _gap_seconds(stamp: str, now: datetime) -> float | None:
    """上一条消息到现在隔了多久；时刻读不出来时返回 None，不编一个距离。"""

    try:
        moment = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo)
    return max(0.0, (now - moment).total_seconds())


async def session_context(
    conversations: Any, clock: Any, _user_text: str
) -> str | None:
    """这一段对话处在什么位置：对方连着发了几条、上一条隔了多久。

    逐字历史模型自己看得到，它看不到的是「这已经是第几条还没人接」和「隔了
    多久才又开口」。没有这两样，她要么把连发的三条当成一句，要么把三小时前
    的停顿当成正在聊，接着上一句继续。
    """

    if conversations is None or clock is None:
        return None
    scope = current_turn_scope()
    if scope is None:
        return None
    rows = await conversations.history(scope.conversation_id, limit=8)
    prior = [row for row in rows if row.id not in scope.message_ids]
    if not prior:
        return "这一段对话：这是你们这个会话的第一句。"
    from sora.gateway.config import (
        GROUP_CHATTER_MARKER,
        GROUP_OBSERVED_MARKER,
        GROUP_TURN_MARKER,
    )

    group_origins = {GROUP_CHATTER_MARKER, GROUP_OBSERVED_MARKER, GROUP_TURN_MARKER}
    if any(row.turn_origin in group_origins for row in prior):
        # 群里「连着好几条没人接」是常态，不是在等她：那些话多半是群友之间说的。
        others = 0
        for row in prior:
            if row.role != "user":
                break
            others += 1
        if others == 0:
            return "这一段群聊：上一条是你说的。接着聊就行。"
        amount = "一大串" if others >= 6 else f" {others} 条"
        return (
            f"这一段群聊：你上次说完之后，群里又有{amount}别人的话。"
            "接叫到你的那一条就行，前面的话当背景看，不用每条都回。"
        )
    waiting = 0
    for row in prior:
        if row.role != "user":
            break
        waiting += 1
    now = clock.now()
    gap = _gap_seconds(prior[0].created_at, now)
    if waiting >= 2:
        head = f"对方连着发了 {waiting} 条还没等到回复"
        hint = "先接住最后那条。"
    elif gap is None:
        head = "上一条是" + ("对方说的" if waiting else "你说的")
        hint = "接着聊就行，不用重新开场。"
    else:
        speaker = "对方说的" if waiting else "你说的"
        head = f"上一条是{speaker}，{_gap_phrase(gap)}"
        hint = "接着聊就行，不用重新开场。"
    return f"这一段对话：{head}。{hint}"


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


async def relationship_history(relationship: Any, user_text: str) -> str | None:
    """这三个数只在对方问起这段关系时进入提示词。

    数字是真的（完成过的用户消息、第一条消息以来的天数、status=done 的共同
    项目），但数字不是说话方式：一个人不会每轮汇报「认识第 N 天、聊过 X 轮」。
    平时的远近由 ``relationship.address`` 与 ``relationship.prompt_snippet``
    表达，这一行留给对方真的在问（``asks_about_us``）。

    没有历史也没有这一行：新装的机器没有可报的数。
    """

    if relationship is None or not asks_about_us(user_text):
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
    frame = "相处的事实（对方在问这段关系，用这几个数回答，不要主动报数）："
    return frame + "；".join(parts) + "。"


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


async def reflection_list(reflection: Any, user_text: str) -> str | None:
    """她自己的念头，只在与对方这句话沾边时进入提示词。

    反思是私下的想法。与当前话题无关的反思每轮摆在提示词里，除了让回复跑题
    没有别的用处；读最近 8 条，留下与对方这句话字面沾边的最多 3 条。
    """

    if reflection is None:
        return None
    refs = await reflection.list_active(limit=8)
    relevant = [
        str(row.get("text") or "").strip()
        for row in refs or []
        if shares_topic(user_text, str(row.get("text") or ""))
    ]
    if not relevant:
        return None
    return "近期反思（非用户事实）：" + "；".join(relevant[:3])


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


async def shared_landmarks(temporal: Any, user_text: str) -> str | None:
    """两个人一起经历过的日子，只在对方这句话碰上时进入提示词。

    temporal-rituals §7 的 landmark 是她能提得起的共同历史；每轮把五条摆进
    提示词就变成了纪念日播报。这里按 label 与对方这句话的字面重合筛选，最多
    给三条，并且仍然写明这不是庆祝（§7）。没有碰上的、没有名字的、没有 store
    的都不贡献（安静纪律）。
    """

    if temporal is None:
        return None
    landmarks = await temporal.list_landmarks(limit=20)
    parts = []
    for item in landmarks or []:
        label = str(item.get("label") or "").strip()
        # 没有名字的 landmark 是一行没人提得起的日期。
        if not label or not shares_topic(user_text, label):
            continue
        when = str(item.get("occurred_at") or "")[:10]
        parts.append(label + "（" + when + "）")
        if len(parts) >= 3:
            break
    if not parts:
        return None
    frame = "你们一起经历过的事（对方这句话碰上了，可以顺着说，别当成庆祝）："
    return frame + "；".join(parts)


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


async def open_episodes(episodes: Any, user_text: str) -> str | None:
    """还在进行的共同经历，只在对方这句话聊到时进入提示词。

    一段没有聊到的共同经历摆进提示词，只会把回复拉向「我们之前那个……」。
    按标题与已提交摘要的字面重合筛选，最多给两段。
    """

    if episodes is None:
        return None
    open_eps = await episodes.list_open(limit=5)
    parts = []
    for episode in open_eps or []:
        title = str(episode.get("title") or "")
        summary = str(episode.get("subjective_summary") or "")
        if not shares_topic(user_text, title + " " + summary):
            continue
        parts.append(f"{title}（{summary[:60]}）")
        if len(parts) >= 2:
            break
    if not parts:
        return None
    return "当前共同经历（对方这句话聊到了，可继续）：" + "；".join(parts)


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


def _age_phrase(created_at: str, now: datetime) -> str:
    """这条约定记下来多久了，按大概的说法给。"""

    try:
        moment = datetime.fromisoformat(str(created_at))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=now.tzinfo)
    days = max(0, int((now - moment).total_seconds() // 86400))
    if days <= 0:
        return "今天说的"
    if days == 1:
        return "昨天说的"
    if days < 7:
        return f"{days} 天前说的"
    if days < 30:
        return f"{days // 7} 周前说的"
    return "更早说的"


async def open_loops(intentions: Any, clock: Any, _user_text: str) -> str | None:
    """她记着、还没定下来的事（未完成话题）。

    与 intentions 那条互补：那条只在对方这句话里出现 cue 时才开口，一条约定
    如果对方一直不提就永远不会被接回来。这里让她自己记着，但只给几条，并且
    标明可以问、别追着问——主动提起与唠叨的区别就在这里。
    """

    if intentions is None or clock is None:
        return None
    rows = await intentions.open_intentions(limit=3)
    if not rows:
        return None
    now = clock.now()
    parts: list[str] = []
    for row in rows:
        action = str(row.get("action") or "").strip()
        if not action:
            continue
        age = _age_phrase(str(row.get("created_at") or ""), now)
        parts.append(f"「{action}」（{age}）" if age else f"「{action}」")
    if not parts:
        return None
    return (
        "她记着、还没定下来的事（可以自然地问一句，问过就算了，别追着问）：\n"
        + "\n".join(f"- {part}" for part in parts)
    )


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
