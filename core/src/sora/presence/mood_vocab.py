"""Display vocabulary for her current mood (appraisal emotion; audit G-01).

Words only, no SQL, no store -- the same separation energy_vocab.py and
needs_vocab.py use. The mood row carries two numbers (valence in -1..1,
arousal in 0..1); this table is the ONE place that turns them into words, so
the prompt cannot invent a feeling of its own and a test can check every band.

The honesty limits are the rest of the persona's:

* these are TENDENCY words, not a bodily or clinical state;
* a band that lands neutral renders NOTHING (quiet discipline -- a calm day
  adds no line, or every turn would spend budget saying "mood is normal");
* a stale row is not "now": mood_state has no decay path, so the line only
  ships while the row is recent (the freshness window is declared here, beside
  the words, because it is part of the same honesty contract).
"""

from __future__ import annotations

from datetime import UTC, datetime

#: How recent the mood row must be to count as "now". Declared here rather than
#: in the contributor: an old mood is not a current state, and the store has no
#: decay path that would make it one.
MOOD_FRESH_MINUTES = 12 * 60

#: The frame the line is delivered in. It says whose feeling this is (hers, not
#: the user's) and that the numbers are for tone, not for saying out loud --
#: without that, a model reads a state line as a new fact to report.
MOOD_FRAME = (
    "她此刻的情绪（她自己的倾向，不是用户的事实；相关时自然带一点，"
    "不要把数值念出来，也不要每句都提）："
)

#: (valence band, arousal band) -> the one line. Absent pairs are quiet.
#: Bands: high >= 0.35, low <= -0.35, else mid; arousal high >= 0.65,
#: low <= 0.30, else mid. The neutral/mid-mid and mid/low pairs are
#: deliberately absent -- that is the ordinary day.
MOOD_LINES: dict[tuple[str, str], str] = {
    ("high", "high"): "心情不错，也有点亢奋；说话可以轻快些",
    ("high", "mid"): "心情不错；语气可以松一点",
    ("high", "low"): "心情不错，人比较静；不用刻意热闹",
    ("mid", "high"): "心里有点起伏，坐不太住；说话短一点",
    ("low", "high"): "有点烦躁；不要把话写长",
    ("low", "mid"): "情绪低一些；少说漂亮话，别硬撑",
    ("low", "low"): "有点低落，也懒得动；能短就短",
}


def valence_band(valence: float) -> str:
    """The declared band for a valence reading."""

    if valence >= 0.35:
        return "high"
    if valence <= -0.35:
        return "low"
    return "mid"


def arousal_band(arousal: float) -> str:
    """The declared band for an arousal reading."""

    if arousal >= 0.65:
        return "high"
    if arousal <= 0.30:
        return "low"
    return "mid"


def mood_line(valence: float, arousal: float) -> str | None:
    """The one line for a mood reading, or None on an ordinary day."""

    line = MOOD_LINES.get((valence_band(valence), arousal_band(arousal)))
    if line is None:
        return None
    return f"{MOOD_FRAME}\n- {line}（愉悦 {valence:+.2f}／兴奋 {arousal:+.2f}）"


def is_fresh(
    updated_at: object, *, now: datetime | None = None, minutes: int = MOOD_FRESH_MINUTES
) -> bool:
    """Whether a stored mood timestamp counts as "now".

    Unparseable or missing stamps are NOT fresh: a broken row must stay quiet,
    never turn into a claim about how she feels. Naive stamps are read as UTC
    (the writer uses aware ISO, but an old or hand-edited row may not).
    """

    if not updated_at:
        return False
    try:
        stamp = datetime.fromisoformat(str(updated_at))
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return (moment - stamp).total_seconds() <= minutes * 60

def mood_if_current(view: dict | None, *, now: datetime | None = None) -> dict | None:
    """The stored mood, or None when the row no longer counts as "now" (P-338).

    Exactly two kinds of consumer read a mood row:

    * a surface that presents her state AS NOW -- the face (`presentation.get`), the
      TTS style line, `emotion.get`'s `suggested_presentation`. Those must call this,
      or a row from three days ago keeps speaking in the present tense;
    * a record of what happened -- the diary entry for a day, a diagnostics snapshot.
      Those must NOT call this: dropping the value would erase history, and the
      honest reading of a record is the row itself.

    P-337 fixed the face; P-338 found the same hole in the other two "now" surfaces.
    The rule lives here so the next consumer has one thing to call instead of
    re-deciding what "current" means.
    """

    if not isinstance(view, dict):
        return None
    return view if is_fresh(view.get("updated_at"), now=now) else None


#: 语义情绪 -> 三档天气（Starlit 借题：UI 只给三档，不给数值）。
#: 晴雨多云是用户一眼能读的档位；惊讶与平常都归多云（心里有点起伏或平静）。
_MOOD_WEATHER: dict[str, tuple[str, str]] = {
    "happy": ("sunny", "晴"),
    "sad": ("rainy", "雨"),
    "surprised": ("cloudy", "多云"),
    "neutral": ("cloudy", "多云"),
    # G8 把语义情绪扩到十个。天气只说心情好不好，唤醒度由脸与动作表达，
    # 因此四个新情绪按愉悦度归到同一组档位；低愉悦度依旧读作雨。
    "excited": ("sunny", "晴"),
    "amused": ("cloudy", "多云"),
    "confused": ("rainy", "雨"),
    "embarrassed": ("rainy", "雨"),
    "thinking": ("cloudy", "多云"),
    "listening": ("cloudy", "多云"),
}


def mood_weather(presentation: str | None) -> dict[str, str] | None:
    """三档天气读数，或 None（没有当前情绪时不声称）。

    输入是 presentation_from_mood 的语义情绪；调用方负责先用 mood_if_current
    判定「现在」，陈旧行传 None 进来，这里就不给天气。
    """

    if presentation is None:
        return None
    band = _MOOD_WEATHER.get(presentation)
    if band is None:
        return None
    return {"band": band[0], "label": band[1]}
