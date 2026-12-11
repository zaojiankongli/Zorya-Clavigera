"""Reply pacing (2026-10-15): a hold is a tendency, not a switch.

The hold says when she is not around -- it was never a promise about every
single message. While the busy override runs she may still find a moment and
answer anyway; while she is around the answer may still take a beat before it
comes. Both halves are ONE coin per message, flipped from that message's own
inputs (``_coin``), and both are numbers on a policy object -- no global
random, and no hidden coin in tests.

The deterministic reading is the dataclass default (``ReplyPacing()``: holds
park, both probabilities zero), so any caller who says nothing keeps the
byte-identical behavior of the earlier slices. The app builds the product
policy explicitly from ``SORA_PACING`` (default ``human``); the e2e harness sets
``off`` -- no hold gate, no coin -- so a night run behaves like a day run.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass

from sora.presence.companion_life import HOLD_BUSY

# The park reason that says "she is around, the answer just takes a beat".
# It rides the same ack field as HOLD_BUSY / HOLD_RESTING; the shell renders
# parked rows like any other sent message, so no label is needed.
DAWDLE_REASON = "dawdle"
# The park reason a live text window carries (human pacing §3.5): the row is
# visible like any other sent message, so no label is rendered either.
TEXT_WINDOW_REASON = "text_window"

#: Default length of the bare-text window (seconds). A user decision
#: (2026-11-17): "等待窗口得缩小一点。例如 2-3秒", mid-value chosen.
DEFAULT_TEXT_WINDOW_S = 2.5
#: Longest accepted window; larger values are treated as misconfiguration and
#: close the window rather than stalling every text message for minutes.
TEXT_WINDOW_MAX_S = 30.0

_PEEK_SALT = b"peek"
_DAWDLE_SALT = b"dawdle"
_BEAT_SALT = b"beat"

#: 先停一拍的时长范围（秒）。停在原处等下一次 30 秒的补投，等于让 QQ 版面
#: 静默；一拍必须是几秒内自己回来的延迟，而不是无限期挂着。
DAWDLE_BEAT_MIN_S = 1.0
DAWDLE_BEAT_MAX_S = 4.0


def _coin(seed: str, *, salt: bytes) -> float:
    """A stable value in [0, 1) for one decision about one message.

    Same seed and salt give the same number: a reading is reproducible from
    the inputs that produced it (conversation, text, local day). Different
    salts are independent, so "may she look up" and "does the answer wait"
    never share a verdict.
    """
    digest = hashlib.blake2b(salt + b"\x00" + seed.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") / float(1 << 64)


@dataclass(frozen=True, slots=True)
class ReplyPacing:
    """The numbers behind "usually, but not always".

    ``holds`` gates the whole schedule machinery: with it off no message ever
    parks (the e2e instant mode). ``peek_busy`` is the chance that, while the
    busy override runs, she takes a moment and answers anyway -- off-hours
    holds stay a real boundary, because the user asked for the busy break, not
    for her to be around at 03:00. ``dawdle`` is the chance that, while she is
    around, the answer waits for the next beat instead of starting now.
    """

    holds: bool = True
    peek_busy: float = 0.0
    dawdle: float = 0.0

    def __post_init__(self) -> None:
        for name in ("peek_busy", "dawdle"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be within [0, 1]")

    @classmethod
    def human(cls) -> ReplyPacing:
        """The product floor: about a third of busy messages still find a
        moment, and about one free message in seven takes a beat first."""
        return cls(holds=True, peek_busy=0.35, dawdle=0.15)

    @classmethod
    def off(cls) -> ReplyPacing:
        """"秒回": the hold gate and the coin are both gone."""
        return cls(holds=False, peek_busy=0.0, dawdle=0.0)

    @classmethod
    def park(cls) -> ReplyPacing:
        """Holds are real and the coin always parks while one runs.

        This is the DETERMINISTIC test profile (P-139): with ``human`` about a
        third of busy messages still find a moment, so a journey that needs to
        observe a park would be a coin flip -- and one that retries until the
        coin lands costs a page of retry logic and minutes of CI time. It
        changes no production behaviour: the app only reaches it through the
        explicit ``SORA_PACING=park`` switch.
        """

        return cls(holds=True, peek_busy=0.0, dawdle=0.0)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ReplyPacing:
        raw = (os.environ if env is None else env).get("SORA_PACING", "").strip().lower()
        if raw in {"off", "0", "false", "instant"}:
            return cls.off()
        if raw in {"park", "always", "deterministic"}:
            return cls.park()
        # Unset, "human", "on" -- and anything unrecognized: the product
        # behavior. A typo must not silently turn a person into a switchboard.
        return cls.human()

    def beat_s(self, seed: str) -> float:
        """这一条先停一拍停多久：几秒之间，由消息自身决定，可复现。

        与 :meth:`parks` 用不同的 salt：停不停与停多久是两件事，同一枚硬币
        会让「停得久」总是落在「停得多」那一半上。
        """

        spread = DAWDLE_BEAT_MAX_S - DAWDLE_BEAT_MIN_S
        return DAWDLE_BEAT_MIN_S + spread * _coin(seed, salt=_BEAT_SALT)

    def parks(self, *, hold: tuple[str, str | None] | None, seed: str) -> bool:
        """True when this message waits instead of starting a turn right now.

        ``hold`` is the ``reply_hold`` reading for the moment the message
        arrived (None while she is around). While the busy hold runs the coin
        decides whether she finds a moment; off-hours holds always park.
        """
        if not self.holds:
            return False
        if hold is None:
            return _coin(seed, salt=_DAWDLE_SALT) < self.dawdle
        reason, _until = hold
        if reason != HOLD_BUSY:
            return True
        return _coin(seed, salt=_PEEK_SALT) >= self.peek_busy


def text_window_s(*, gateway_enabled: bool, env: Mapping[str, str] | None = None) -> float:
    """Length of the bare-text reply window in seconds (0 = closed).

    The app wires the product default through ``RunController``: while she is
    free a pure text turn parks for this long so a following attachment can fold
    into ONE turn with it. Open by default when the gateway runs (QQ channels,
    where "先问一句、图到了再描述" is what the window removes); the desktop shell
    keeps its gateway off and gets no window unless it asks for one explicitly.

    An unset or unparsable value, zero, zero-ish spellings and anything above
    :data:`TEXT_WINDOW_MAX_S` all read as CLOSED: a typo must not stall every
    text message, and neither must an absurd number.
    """
    raw = (os.environ if env is None else env).get("SORA_TEXT_WINDOW_S", "").strip()
    if not raw:
        return DEFAULT_TEXT_WINDOW_S if gateway_enabled else 0.0
    try:
        value = float(raw)
    except ValueError:
        return 0.0
    if not 0.0 <= value <= TEXT_WINDOW_MAX_S:
        return 0.0
    return value
