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


def time_context_line(moment: datetime) -> str:
    """The one line the prompt carries (local wall clock).

    Wording rules, each from the ruler or the repository:

    * the time is a fact, not a score -- the numbers are for her tone, so the
      line says not to read them out loud (a model told "23:40" will otherwise
      answer 「现在 23:40 了」);
    * no bodily claim (「困」「睡」 are the persona fence's words), so the line
      says the hour may shape her tone instead of naming a state;
    * `strftime» here is only formatting; the moment's timezone is the
      machine's local zone, resolved by the caller.
    """

    return (
        f"现在是：{moment.hour:02d}:{moment.minute:02d}，{weekday_label(moment)}。"
        "时间会影响语气（清晨/深夜/周末说话可以不一样），但不要把时间念出来。"
    )
