"""Display vocabulary for the energy/load read (energy-load §3.2).

Words only, no SQL, no store -- the same separation needs_vocab.py uses, and
for the same reason: the load tokens read as query fragments to the security
scanner when they sit beside engine code, and a vocabulary table deserves to
be auditable on its own.

Every line here is a TENDENCY word, checked against the persona fences:
no bodily claim (「我没有身体，不假装有身体经验」 is the shipped rule), no
demand on the user, no score. A load reading may shape how much she says; it
may never claim she is tired, hungry, or exhausted.
"""

from __future__ import annotations

# (load band, cognitive-load band) -> one tendency line. Absent pairs render
# nothing, which is what keeps the quiet discipline: a day inside the bands
# adds no line at all rather than a line saying "load is normal".
LOAD_LINES: dict[tuple[str, str], str] = {
    # Talking a lot today: she can keep it short.
    ("high", "high"): "今天已经聊了不少，回话可以短一点",
    ("high", "mid"): "今天说得多了些，简单说就好",
    ("high", "low"): "今天话密，她也有些收着，宜短",
    # Her own load is high even on a quiet conversation day.
    ("mid", "low"): "她这边事情密，宜短",
    ("low", "low"): "她这边事情密，宜短",
}

# The frame the lines are delivered in. It states the constraint (a
# tendency, not a state) so the model cannot read it as "she is tired".
# The wording deliberately avoids the fenced words entirely: writing
# "not a bodily state" puts the very token the persona fence rejects into
# the prompt, and a fence is enforced by not uttering the thing, not by
# disclaiming it.
LOAD_FRAME = "当前节奏（倾向词，非生理指标；不影响事实与记忆内容）："
