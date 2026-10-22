"""Display vocabulary for the local clock (audit G-10).

Why this exists: the persona template says the prompt carries the time context
every turn (docs/persona/system-prompt.md, assembly row 5: 「时间上下文 | 时钟 +
距上次见面 | 每轮」, and the template line 「现在是：{{local_time}}，{{weekday}}」),
but the engine shipped NO local time or weekday to the model at all -- she could
not tell 23:40 from 09:00, while the proactive corpus already knew the hour
(boot.morning / work.late). A person who never knows what time it is is not
living in the same day you are.

Words only, no SQL, no store -- same separation energy_vocab.py, needs_vocab.py
and mood_vocab.py use. The line is a FACT about this machine's local clock, so
it is delivered as one and only says one thing: what time it is, and that it
may shape her tone. It never claims she slept, woke, ate or is "tired"; those
are bodily claims the persona fences reject.
"""

from __future__ import annotations

from datetime import datetime

#: `datetime.weekday()» order (Monday = 0).
WEEKDAY_LABELS: tuple[str, ...] = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def weekday_label(moment: datetime) -> str:
    """The Chinese weekday name for a local moment."""

    return WEEKDAY_LABELS[moment.weekday()]


#: Coarse bands of the local day. The line gives a BAND, never a clock time.
#:
#: Measured (P-122, 8-turn real run): handed the exact minute, a small model
#: recited it -- 「06:59 啊」, 「大周五清晨六点五十九」 -- even though the line
#: already said 「不要把时间念出来」. A person says 「挺晚了」, not 「现在 23:40」;
#: the tone is what the prompt needs, and the minute is what it cannot resist.
TIME_BANDS: tuple[tuple[int, int, str], ...] = (
    (0, 5, "深夜"),
    (5, 8, "清晨"),
    (8, 11, "上午"),
    (11, 13, "中午"),
    (13, 17, "下午"),
    (17, 19, "傍晚"),
    (19, 23, "晚上"),
    (23, 24, "深夜"),
)


def day_band(moment: datetime) -> str:
    """The coarse name of the local hour (always one of TIME_BANDS)."""

    for start, end, label in TIME_BANDS:
        if start <= moment.hour < end:
            return label
    return TIME_BANDS[-1][2]


def time_context_line(moment: datetime) -> str:
    """The one line the prompt carries (local wall clock, as a BAND).

    Wording rules, each from the ruler or the repository:

    * the time is a fact, not a score -- and not a clock reading: the band is
      for her tone, so the line says not to name the time (and does not offer a
      minute to name);
    * no bodily claim (「困」「睡」 are the persona fence's words), so the line
      says the hour may shape her tone instead of naming a state;
    * no guessing about the person either: the measured run also produced
      「先去洗把脸，别在床上了」 -- inferring where he is and what he is doing
      from the hour. The line explicitly forbids that inference.
    * the moment's timezone is the machine's local zone, resolved by the caller.
    """

    # Token discipline matters here: measured, 15 tokens of clock line evicted
    # the user's own quote under the 210-token stress profile (P-123). Ten
    # tokens keeps both the band and the two bans.
    return (
        f"现在是{day_band(moment)}（{weekday_label(moment)}）。"
        "时间只影响语气；不要报出具体时刻，也不要推测他的处境。"
    )
