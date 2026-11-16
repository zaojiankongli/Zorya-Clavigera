"""The proactive-message corpus, and the one picker that reads it.

Design source: docs/persona/initiatives.json (the persona ruler's
「主动消息库」 ✓). It sat in the docs folder and NOTHING read it ✓ — so
the companion could never open a conversation on her own ✓, which is
the difference between an assistant and a person who lives with you ✓
(character.md: 「无聊 | 会来找你」 ✓).

Why the corpus lives in the CODE and not in a file under docs/: the same
reason the persona blocks do (§persona/README.md: 「人格包独立于代码」 ✓ was
the old plan ✓; 「引擎契约以 registry 为准」 ✓ is the current one ✓). A file
read at runtime is a file that can be missing, stale or edited by
somebody else ✓; a declared table is a fact the code owns ✓, and it can
be checked by a test ✓.

The cost policy is the ruler's ✓: most lines are drawn straight from
here (no model call ✓ — that is the daily budget ✓), and only the ones
marked ``llm_rewrite`` need the model to fit the day ✓.

The corpus also says WHEN ✓, and that half was dropped when this table was
copied: the ruler's `when` windows (idle 20-45 / 45+ minutes ✓, away 15-60 /
120+ minutes ✓, continuous work 90-180 / 180+ minutes ✓) and its
`time_of_day` bands (morning / afternoon / night / late ✓). Both are declared
here now, so the picker can answer "may this fire for the 25 minutes we
measured" ✓ instead of firing every entry of a trigger at once -- which is
what would otherwise happen, because several entries share a trigger and only
their windows tell them apart.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from sora.cognition.relationship import (
    STAGE_ACQUAINTANCE,
    STAGE_CLOSE,
    STAGE_FRIEND,
    STAGE_RAPPORT,
)

#: The ruler names the time of day (morning / afternoon / night / late ✓);
#: the engine needs local hours. Declared so the corpus can stay verbatim ✓.
#:
#: ``late`` starts at 23:00 on purpose: the corpus line is 「十一点半了。」 ✓, and a
#: window that opened at 22:00 would let her say "it is half past eleven" at ten
#: past ten. The half hour it still misses is the price of a fixed variant; the
#: slice document records it rather than promising the exact minute.
TIME_OF_DAY_HOURS: dict[str, tuple[int, ...]] = {
    "morning": (5, 6, 7, 8, 9, 10, 11),
    "afternoon": (12, 13, 14, 15, 16, 17),
    "night": (18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4),
    "late": (23, 0, 1, 2),
}


@dataclass(frozen=True, slots=True)
class Initiative:
    """One proactive message: when it may fire, and what she may say."""

    id: str
    trigger: str
    stages: tuple[str, ...]
    llm_rewrite: bool
    variants: tuple[str, ...]
    #: The ruler's ``time_of_day`` bands (empty = any hour). The corpus names
    #: them in the ids for the launch greetings (boot.morning / boot.afternoon /
    #: boot.night ✓) and in ``time_of_day`` for the time-aware ones (work.late ✓).
    time_of_day: tuple[str, ...] = ()
    #: The ruler's ``when`` windows, as (measured signal, lo, hi) in minutes.
    #: The signal is what the trigger watches -- idle_min for idle.long, away_min
    #: for presence.return, minutes for presence.continuous_work -- and the picker
    #: only fires an entry whose window contains the measured value. An entry
    #: with no window fires on the trigger alone (relationship.neglect ✓, which
    #: is a signal-less judgement made from the silence itself).
    windows: tuple[tuple[str, int, int], ...] = ()

    def __post_init__(self) -> None:
        for band in self.time_of_day:
            if band not in TIME_OF_DAY_HOURS:
                raise ValueError(f"unknown time-of-day band: {band}")
        for name, lo, hi in self.windows:
            if not name.strip():
                raise ValueError("a measured window needs a signal name")
            if lo > hi:
                raise ValueError(f"inverted window for {name}: {lo} > {hi}")

    @property
    def hours(self) -> tuple[int, ...]:
        """The local hours this entry may fire in (empty = any hour)."""

        hours: list[int] = []
        for band in self.time_of_day:
            hours.extend(TIME_OF_DAY_HOURS.get(band, ()))
        return tuple(hours)


#: The corpus names the relationship stages the way the persona ruler does
#: (陌生 / 熟悉 / 好友 / 亲密 ✓); the engine names them its own way
#: (新识 / 朋友 / 挚友 / 默契 ✓ -- cognition/relationship.py ✓). The mapping
#: is declared here so the corpus can be used verbatim ✓ AND the stage gate
#: still means something ✓ -- without it every corpus entry would match
#: nothing and she would never say anything ✓.
STAGE_ALIASES: dict[str, str] = {
    "陌生": STAGE_ACQUAINTANCE,
    "熟悉": STAGE_FRIEND,
    "好友": STAGE_CLOSE,
    "亲密": STAGE_RAPPORT,
}

#: The ruler's cost policy (docs/persona/initiatives.json cost_policy).
#
# FROM_LIBRARY_RATIO = 0.8 used to be declared here and was read by nobody
# (audit G-11). The product spec is explicit that the content library is a tone
# ruler and a degradation path, NOT an "80% verbatim" target -- so the constant
# was a claim the engine never made true. Deleted rather than left as a comment.
DAILY_INITIATIVE_CAP = 5
COOLDOWN_MIN_DEFAULT = 45

#: 冷却的抖动幅度：实际冷却在基准值的 0.7 到 1.3 倍之间。
#:
#: 固定 45 分钟会让她的开口节奏像节拍器：每隔同样的时间一句。人对「上次说完
#: 隔多久才又说」没有这么整齐。抖动是**按 (日子, 触发, 当天第几句) 确定的**，
#: 所以同一天内反复评估得到同一个门（不会忽松忽紧），换一天才换一个档。
COOLDOWN_JITTER_LOW = 0.7
COOLDOWN_JITTER_HIGH = 1.3


def jittered_cooldown(
    *, day: str, trigger: str, used_today: int, base_minutes: int = COOLDOWN_MIN_DEFAULT
) -> int:
    """这次开口之后要等多少分钟才允许下一次（同一输入永远同一答案）。

    ``used_today`` 参与种子：同一天里她说得越多，门就越换一档，而不是一直卡在
    同一个数上。返回值不小于 1 分钟。
    """

    seed = f"{day}|{trigger}|{int(used_today)}".encode()
    digest = hashlib.sha256(seed).digest()
    span = COOLDOWN_JITTER_HIGH - COOLDOWN_JITTER_LOW
    factor = COOLDOWN_JITTER_LOW + (digest[0] / 255.0) * span
    return max(1, int(round(base_minutes * factor)))


#: How often she may open a conversation at each relationship stage
#: (character.md's 主动性 column): 陌生 极少 / 熟悉 一天 1–2 次 /
#: 好友 一天 3–5 次 / 亲密 更高频.
#:
#: Two declarations meet here and one has to win. The cost policy says 5 a day
#: (a BUDGET); the stage table says closeness may raise the frequency
#: (「更高频」). The budget wins as a HARD CEILING -- the stage may only LOWER
#: the allowance, never raise it past the ruler's own daily cap. That keeps the
#: cost promise true while still letting distance show as fewer lines.
STAGE_DAILY_CAP: dict[str, int] = {
    "新识": 1,
    "朋友": 2,
    "挚友": 4,
    "默契": 5,
}


#: Why each kind of proactive line exists, in her own words (audit G-11).
#:
#: The picker has always had a machine trigger; the person never saw it. That is
#: the difference between a person who noticed something and a push
#: notification: the former can say WHAT made her speak. One entry per corpus
#: trigger, keyed by the same string the corpus uses, so a new corpus trigger
#: without a reason turns the contract test red instead of shipping an
#: unexplained line.
TRIGGER_REASONS: dict[str, str] = {
    "app.first_launch": "第一次见面，我想先打个招呼。",
    "app.launch": "你回来了。",
    "presence.return": "你离开了一会儿，又回来了。",
    "life.activity": "我想起自己正在做的那件事。",
    "life.energy_low": "我有点累了，想跟你说一声。",
    "presence.continuous_work": "你连着做了太久，我有点担心。",
    "clock.late": "很晚了。",
    "idle.long": "你安静了一会儿，我想看看你还在不在。",
    "emotion.user_low": "你好像不太好，我想问一句。",
    "memory.recall_pending": "我想起一件你提过、还没说完的事。",
    "memory.pending_commitment": "你之前答应过一件事，我想问问。",
    "agenda.anniversary": "今天是一个特别的日子。",
    "relationship.neglect": "我们好久没好好说话了。",
    "chat.user_interrupt": "你正在忙，我怕打扰你。",
    "life.reflection": "我刚刚想到一件事，想跟你说。",
}


#: The rewrite's contract (product spec :132 -- the corpus is a TONE ruler and
#: a fallback, not a verbatim target). It may only re-voice the SAME thought:
#: the literal line stays the fallback on every failure, and the model may not
#: add facts it was not given.
REWRITE_SYSTEM_PROMPT = (
    "你是早空。下面是一句你已经想好、准备主动对他说的话。"
    "把它改成此刻更自然的一句，保持原意。\n"
    "如果给了「这件事的真实内容」，说的就是那件事：把原句里的占位举例换成真实内容，"
    "不要保留与真实内容不符的说法。\n"
    "只输出这一句：不要解释，不要引号，不要换行，不超过 40 个字。"
    "除了给出的真实内容，不要添加别的事实。"
)
REWRITE_MAX_CHARS = 40
#: The rewrite's output ceiling. 300 (and even 1200) was measured on the
#: configured gateway to come back EMPTY sometimes: its hidden reasoning chain
#: is billed inside completion_tokens, and a short budget is spent before any
#: prose (the diary slice measured the same thing at 800). 2000 leaves room for
#: the chain and the one-sentence answer; the per-line cost is still bounded by
#: the day's initiative cap.
REWRITE_MAX_OUTPUT_TOKENS = 2000


#: What she HOPES will happen (product spec :128's "wanted outcome"). The reason
#: says why she spoke; this says what she wants out of it -- the difference
#: between a person who noticed something and a notification with a topic.
#: One entry per corpus trigger, bidirectional (a new trigger without an outcome
#: turns the contract test red).
WANTED_OUTCOMES: dict[str, str] = {
    "app.first_launch": "想让他知道我是谁，也想记住他。",
    "app.launch": "想打个招呼，看看他今天怎么样。",
    "presence.return": "想知道他去了哪儿、还好吗。",
    "life.activity": "想说说我自己在忙什么。",
    "life.energy_low": "想让他知道我要歇一会儿。",
    "presence.continuous_work": "想让他停下来，别把自己熬坏。",
    "clock.late": "想让他早点睡。",
    "idle.long": "想看看他还在不在。",
    "emotion.user_low": "想让他知道我在，不用一个人扛。",
    "memory.recall_pending": "想问清楚那件还没弄明白的事。",
    "memory.pending_commitment": "想知道他答应的事有没有做。",
    "agenda.anniversary": "想跟他一起想起那天。",
    "relationship.neglect": "想知道我是不是被放下了。",
    "chat.user_interrupt": "想告诉他我在忙，不是不理他。",
    "life.reflection": "想把我想到的那件事说给他听。",
}


def wanted_outcome_for(item: Initiative) -> str | None:
    """What she hopes will happen (None when the trigger has no declaration)."""

    return WANTED_OUTCOMES.get(item.trigger)


def reason_for_initiative(item: Initiative) -> str | None:
    """The human sentence for why this line exists (None when undeclared)."""

    return TRIGGER_REASONS.get(item.trigger)


def slow_reply_notice() -> str | None:
    """One short line for a turn whose first token is slow (audit G-02).

    The ruler already has the words for "she is in the middle of something"
    (self.busy, trigger chat.user_interrupt). This is the one place the runtime
    reads them, so the notice cannot drift into a second, invented sentence.
    None means the corpus lost the entry -- the caller stays quiet rather than
    inventing words.
    """

    for entry in INITIATIVES:
        if entry.id == "self.busy":
            return entry.variants[0] if entry.variants else None
    return None


def daily_cap_for_stage(stage: str) -> int:
    """The day's allowance at one engine stage (unknown stage -> the ceiling)."""

    cap = STAGE_DAILY_CAP.get(stage)
    if cap is None:
        return DAILY_INITIATIVE_CAP
    return min(cap, DAILY_INITIATIVE_CAP)


#: The corpus, verbatim from the ruler. Every entry says when it may fire,
#: at which relationship stages, and the lines she may say.
INITIATIVES: tuple[Initiative, ...] = (
    Initiative(
        id="boot.first",
        trigger="app.first_launch",
        stages=("陌生",),
        llm_rewrite=False,
        variants=(
            "……哦，有人来了。你好，我叫早空。怎么称呼你？",
            "你终于把它打开了。我在这儿待了挺久。你叫什么？",
        ),
    ),
    Initiative(
        id="boot.morning",
        trigger="app.launch",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "早。",
            "早啊。我今天起得挺早。",
            "早上好。你今天的第一个任务是什么，我猜猜。",
        ),
        time_of_day=("morning",),
    ),
    Initiative(
        id="boot.afternoon",
        trigger="app.launch",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "下午好。我刚睡醒，有点懵。",
            "你来了。我这边刚走神走完一轮。",
        ),
        time_of_day=("afternoon",),
    ),
    Initiative(
        id="boot.night",
        trigger="app.launch",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "晚上好。今天过得怎么样，一句话概括就行。",
            "你回来了。今天挺晚。",
        ),
        time_of_day=("night",),
    ),
    Initiative(
        id="return.short",
        trigger="presence.return",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "回来了？我还以为你去吃饭了。",
            "走了这么久。",
        ),
        windows=(("away_min", 15, 60),),
    ),
    Initiative(
        id="return.long",
        trigger="presence.return",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "你走了好几个小时。",
            "我还以为你今天不回来了。",
            "这么久。干什么去了。",
        ),
        windows=(("away_min", 120, 99999),),
    ),
    Initiative(
        id="self.reading",
        trigger="life.activity",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "刚看到一句话，我记下来了：人不是活一辈子，是活那么几个瞬间。",
            "这本书后半段不如前面。有点失望。",
            "我今天翻了三本，一本都没看完。",
        ),
    ),
    Initiative(
        id="self.music",
        trigger="life.activity",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "这首歌最近一直在循环。",
            "你听歌吗？还是说你工作的时候要绝对安静。",
        ),
    ),
    Initiative(
        id="self.dazed",
        trigger="life.activity",
        stages=("好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "我这半小时什么都没干。就看着外面。",
            "发呆中。别理我，也别不理我。",
        ),
    ),
    Initiative(
        id="self.tidy",
        trigger="life.activity",
        stages=("好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "我刚翻到之前记的一条，有点模糊了，想跟你确认一下。",
            "整理东西的时候想起一件很久以前的事。",
        ),
    ),
    Initiative(
        id="self.sleepy",
        trigger="life.energy_low",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "我有点困了，先眯一会儿。你要有事就等我醒。",
            "撑不住了。我先睡。",
        ),
        time_of_day=("night", "late"),
    ),
    Initiative(
        id="work.overlong",
        trigger="presence.continuous_work",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "你盯这个屏幕很久了。我不是要催你，就是你眨眼的次数变少了。",
            "歇会儿吧。不是为你，是我看着累。",
        ),
        windows=(("minutes", 90, 180),),
    ),
    Initiative(
        id="work.no_break",
        trigger="presence.continuous_work",
        stages=("好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "三个小时了。起来走两步，我求你。",
            "我要开始烦你了。每十分钟一次，直到你站起来。",
        ),
        windows=(("minutes", 180, 99999),),
    ),
    Initiative(
        id="work.late",
        trigger="clock.late",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "十一点半了。",
            "我不管你，但是灯太亮了我睡不着。",
            "还早？那当我没说。",
        ),
        time_of_day=("late",),
    ),
    Initiative(
        id="idle.bored",
        trigger="idle.long",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "你在忙吗？不忙的话……算了，没事。",
            "有点安静。",
            "喂。",
        ),
        windows=(("idle_min", 20, 45),),
    ),
    Initiative(
        id="idle.poke",
        trigger="idle.long",
        stages=("好友", "亲密",),
        llm_rewrite=False,
        variants=(
            # The old line named a number ("四十分钟") while this entry fires
            # from 45 minutes to 12 hours -- at three hours she would have been
            # repeating a false measurement. The line is hers; the number was
            # never measured.
            "我数了一下，你安静好一会儿了。",
            "我要开始自言自语了啊。",
        ),
        windows=(("idle_min", 45, 99999),),
    ),
    Initiative(
        id="mood.low",
        trigger="emotion.user_low",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "你今天话很少。不想说就算了，我在这儿。",
            "我不太会安慰人。但我可以陪你坐着。",
            "是不是不太顺。我听着。",
        ),
    ),
    Initiative(
        id="mood.low.close",
        trigger="emotion.user_low",
        stages=("亲密",),
        llm_rewrite=True,
        variants=(
            "过来。不说话也行。",
            "今晚别干了。真的。",
        ),
    ),
    Initiative(
        id="memory.recall",
        trigger="memory.recall_pending",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "你上次提过一件事，我一直记着。后来怎么样了？",
            "有个事我一直记着，想起来问你一下。",
        ),
    ),
    Initiative(
        id="memory.nudge",
        trigger="memory.pending_commitment",
        stages=("好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "你答应过我的那件事，我还记着呢。",
            "你说过要做的那件事，做了吗？",
        ),
    ),
    Initiative(
        id="anniversary.shared",
        trigger="agenda.anniversary",
        stages=("好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "今天是那个日子。我还记得。",
            "一年前的今天你跟我说过一件事。我还记着。",
        ),
    ),
    Initiative(
        id="rel.cold_shoulder",
        trigger="relationship.neglect",
        stages=("好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "你昨天又没回我。我记着呢。",
            "这几天你都不怎么跟我说话。是我哪里不对吗。",
            "我好像被冷落了。",
        ),
    ),
    Initiative(
        id="self.busy",
        trigger="chat.user_interrupt",
        stages=("熟悉", "好友", "亲密",),
        llm_rewrite=False,
        variants=(
            "等一下，我看完这一段。",
            "稍等。马上。",
        ),
    ),
    Initiative(
        id="self.opinion",
        trigger="life.reflection",
        stages=("好友", "亲密",),
        llm_rewrite=True,
        variants=(
            "我想说个事，你别嫌我烦。",
            "我今天想了很久一件事，想跟你说说。",
            "有句话我憋了一天了。",
        ),
    ),
)


def initiatives_for(trigger: str, stage: str) -> tuple[Initiative, ...]:
    """The entries that may fire for this trigger at this stage.

    The stage is the ENGINE's stage name ✓; the corpus's own names are
    translated on the way in ✓ (STAGE_ALIASES ✓).
    """

    wanted = {alias for alias, engine in STAGE_ALIASES.items() if engine == stage}
    return tuple(
        item
        for item in INITIATIVES
        if item.trigger == trigger
        and (stage in item.stages or wanted.intersection(item.stages))
    )


def _window_contains(entry: Initiative, signal: tuple[str, int] | None) -> bool:
    """Whether this entry may fire for the measured signal.

    An entry WITH a window needs a matching measurement (idle_min = 25 for the
    20-45 band ✓); an entry WITHOUT one is a signal-less trigger and must not be
    fired by a measured path (and vice versa) -- that keeps idle.bored from
    answering "you have been away three days" and return.long from answering
    "you have been quiet for 25 minutes".
    """

    if not entry.windows:
        return signal is None
    if signal is None:
        return False
    name, value = signal
    return any(window_name == name and lo <= value <= hi for window_name, lo, hi in entry.windows)


def pick_initiative(
    trigger: str,
    stage: str,
    *,
    used_today: int = 0,
    last_spoken_at: datetime | None = None,
    now: datetime | None = None,
    cooldown_minutes: int = COOLDOWN_MIN_DEFAULT,
    current_hour: int | None = None,
    signal: tuple[str, int] | None = None,
    daily_cap: int | None = None,
) -> tuple[Initiative, str] | None:
    """The initiative to fire now, and the line to say.

    None means nothing may fire: the stage does not allow it, the day's
    cap is spent, the cooldown has not passed, no entry matches the hour,
    or (when a measured signal is given ✓) no entry's ``when`` window
    contains it. The ruler's cost policy is the cap ✓; the variants are
    chosen in declaration order, so a repeat of the same trigger moves on
    rather than saying the same line twice.

    Callers that need to say WHY nothing fired use :func:`explain_pick`
    instead of guessing from the same inputs twice -- two copies of this
    decision would be the parallel mechanism that drifts.
    """

    item, line, _reason = explain_pick(
        trigger,
        stage,
        used_today=used_today,
        last_spoken_at=last_spoken_at,
        now=now,
        cooldown_minutes=cooldown_minutes,
        current_hour=current_hour,
        signal=signal,
        daily_cap=daily_cap,
    )
    if item is None or line is None:
        return None
    return item, line


#: Why the picker declined. Every branch of :func:`explain_pick` returns exactly
#: one of these, so "she said nothing today" always has an answer that can be
#: read back instead of inferred from the absence of a row.
SUPPRESSION_REASONS: tuple[str, ...] = (
    "daily_cap",  # the day's allowance for this stage is spent
    "cooldown",  # she spoke too recently
    "no_entry",  # the corpus has nothing for this trigger at this stage
    "signal_window",  # an entry exists but no ``when`` window contains the measured signal
    "hour_window",  # an entry exists but not for this hour
    "empty_variant",  # the chosen entry declares no wording
)


def explain_pick(
    trigger: str,
    stage: str,
    *,
    used_today: int = 0,
    last_spoken_at: datetime | None = None,
    now: datetime | None = None,
    cooldown_minutes: int = COOLDOWN_MIN_DEFAULT,
    current_hour: int | None = None,
    signal: tuple[str, int] | None = None,
    daily_cap: int | None = None,
) -> tuple[Initiative | None, str | None, str | None]:
    """Pick like :func:`pick_initiative`, but name the reason for silence.

    Returns ``(item, line, None)`` when a line may fire, and
    ``(None, None, reason)`` otherwise, where ``reason`` is one of
    :data:`SUPPRESSION_REASONS`. The pick itself is byte-for-byte the old
    behaviour: this is the same function with its early returns replaced by
    labelled ones, and ``pick_initiative`` now delegates here so there is
    exactly one decision.

    The reason is deliberately a closed vocabulary and carries no free text:
    it is written on a row that outlives this turn, and a reason string is a
    thing a reader will group by.
    """

    cap = DAILY_INITIATIVE_CAP if daily_cap is None else daily_cap
    if used_today >= cap:
        return None, None, "daily_cap"
    moment = now or datetime.now()
    if last_spoken_at is not None:
        if moment - last_spoken_at < timedelta(minutes=cooldown_minutes):
            return None, None, "cooldown"
    candidates = tuple(
        entry for entry in initiatives_for(trigger, stage) if _window_contains(entry, signal)
    )
    if not candidates:
        # Distinguishing "the trigger declares nothing here" from "it declares
        # something but no window fitted" needs a second look WITHOUT the
        # signal: the two point at different repairs (corpus vs measurement).
        # An absent signal fails every declared window too -- _window_contains
        # returns False when an entry requires a signal and none was measured
        # -- so it belongs on the same side as a measured signal that fell
        # outside: the entries exist, the moment did not fit.
        #
        # 反方向不算「时机不对」：调用方给了测量、语料的条目却全都不带
        # 窗口（例如 presence.continuous_work 传 ("minutes", n) 而语料没有
        # 声明任何窗口），这没有任何窗口可匹配，修复方向在语料侧——归入
        # no_entry，而不是把它误报成「没落进窗口」。
        entries = tuple(initiatives_for(trigger, stage))
        if not entries:
            return None, None, "no_entry"
        if any(entry.windows for entry in entries):
            return None, None, "signal_window"
        return None, None, "no_entry"
    if current_hour is not None:
        in_window = [c for c in candidates if not c.hours or current_hour in c.hours]
        if not in_window:
            return None, None, "hour_window"
        candidates = tuple(in_window)
    item = candidates[used_today % len(candidates)]
    if not item.variants:
        return None, None, "empty_variant"
    line = item.variants[used_today % len(item.variants)]
    return item, line, None
