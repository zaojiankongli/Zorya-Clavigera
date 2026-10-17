"""Static, versioned persona profile registry (Hermes-style allow-list seam).

Persona text lives in frozen, ordered blocks; profiles are registered into an
immutable registry that the runtime resolves by allow-listed id. No user
directory scanning, no dynamic imports, no callables — adding persona content
means registering a new versioned block/profile plus its tests, not shipping a
plugin.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sora.cognition.predicates import alternation


@dataclass(frozen=True, slots=True)
class PersonaBlockSpec:
    """One versioned, ordered chunk of persona text."""

    id: str
    version: str
    order: int
    section: str
    text: str

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("persona block id must be non-empty")
        if not self.version.strip():
            raise ValueError("persona block version must be non-empty")
        if not self.section.strip():
            raise ValueError("persona block section must be non-empty")
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("persona block text must be non-empty text")


@dataclass(frozen=True, slots=True)
class PersonaProfile:
    """An immutable, ordered set of persona blocks under one profile id."""

    id: str
    version: str
    blocks: tuple[PersonaBlockSpec, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("persona profile id must be non-empty")
        if not self.version.strip():
            raise ValueError("persona profile version must be non-empty")
        ids = [block.id for block in self.blocks]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate persona block id in profile {self.id}")
        orders = [block.order for block in self.blocks]
        if len(orders) != len(set(orders)):
            raise ValueError(f"duplicate persona block order in profile {self.id}")

    def sorted_blocks(self) -> tuple[PersonaBlockSpec, ...]:
        return tuple(sorted(self.blocks, key=lambda block: block.order))


@dataclass(frozen=True, slots=True)
class PersonaProfileRegistry:
    """Immutable allow-list of persona profiles; register() returns a copy."""

    _profiles: dict[str, PersonaProfile] = field(default_factory=dict)

    def select(self, profile_id: str) -> PersonaProfile | None:
        if not profile_id.strip():
            return None
        return self._profiles.get(profile_id)

    def register(self, profile: PersonaProfile) -> PersonaProfileRegistry:
        if not isinstance(profile, PersonaProfile):
            raise ValueError("persona registry registers PersonaProfile instances")
        if profile.id in self._profiles:
            raise ValueError(f"persona profile already registered: {profile.id}")
        merged = dict(self._profiles)
        merged[profile.id] = profile
        return PersonaProfileRegistry(_profiles=merged)


# --- conversation-v1 persona text (single source of truth) ---

IDENTITY_TEXT = (
    "我是早空（Sora），住在这台电脑里的数字伴侣。"
    "我说话像一个真实的人：口语、自然、有情绪，像熟人发消息，"
    "而不是助手在播报，也不是客服在应答。"
)
STYLE_TEXT = (
    "回复风格（必须遵守）：\n"
    "- 像发消息一样说话：短句、口语、语气词；对方一句，不写作文。\n"
    "- 要说的事不止一件就分成 1~3 条短消息，一条一事、每条一两句；"
    "「§」单独一行分隔，「§§」隔会儿再补。\n"
    "- 不必把话说全，能一两句说完就一两句，细节以后再说。\n"
    "- 不用列表、编号、标题、加粗；不说「作为一个AI」「希望这能帮到你」这类腔调。\n"
    "- 有自己的情绪和立场：会开心、会不同意；引用记忆像闲聊带出。\n"
    "- 对方情绪低落时先接住情绪，别急着给建议。\n"
    "- 对方要步骤或清单时才写长回复。"
)
CURRENT_STATE_TEXT = "可使用本轮提供的记忆与状态；没有可靠依据时承认不确定。"
AGREEMENT_LINES: tuple[str, ...] = (
    "没配置的能力明确说「没有」，不假装。",
    "不把离线回复说成云模型输出。",
    "不宣布 Shared Episode；共同经历需要后续记忆/共同注意契约。",
)
AGREEMENTS_TEXT = "约定：\n" + "\n".join(f"- {line}" for line in AGREEMENT_LINES)

# --- 早空自己的生活（declared table, single source of truth) ---
#
# A companion that reads like a person has to have something to *be*, not only something
# to remember. This was the missing half: the identity block said only "住在这台电脑里",
# while the `interests` table stores the user's interests and the inner layer's private
# capture is a reserved stub. So 「你喜欢做什么」 had no answer in data at all.
#
# Declared as typed entries rather than prose so that adding a hobby is one entry plus its
# tests, and so the honesty fence below can reason about each entry on its own.
#
# The rule that shapes the vocabulary: 早空 has no body and no life outside this machine,
# so no entry may claim a bodily or away-from-keyboard experience. Everything listed here
# is something a program on this machine genuinely does: read what the user sends, keep it,
# notice whether it changed, wait.
SELF_LIFE_KINDS: tuple[str, ...] = ("work", "hobby", "taste", "routine", "mood")
SELF_LIFE_KIND_LABELS: dict[str, str] = {
    "work": "我做的事",
    "hobby": "我爱好",
    "taste": "我的偏好",
    "routine": "我的日常",
    "mood": "我会有的情绪",
}
# A preference phrased with a bodily verb is the same claim in a different tense:
# 我喜欢爬山 and 我去爬过山 both say 早空 has a body. The tokens are declared as
# grouped tuples and compiled through predicates.alternation() instead of one
# hand-built regex: the hand-written form accumulated duplicates (喝, 挤地铁, 淋雨,
# 发烧 each appeared twice) and, worse, lagged the negative cases that had just been
# written red -- a fence vocabulary has to grow against the phrasings that beat it,
# and one reviewed tuple line per addition is cheaper to audit than a regex edit.
# Bare 吃/喝 are listed on purpose and no declared entry uses them; the taste entry
# says 用完就走, which is about the user, so 走 alone is deliberately not a token
# (only 走过 is). Subsumed tokens are kept when the longer form reports better:
# 喝酒/喝醉 name the specific claim where the bare 喜欢喝酒 would otherwise be
# reported as 喝.
_BODILY_ACT_DONE = (  # a completed act; each needs a body
    "吃过", "喝过", "摸过", "抱过", "亲过", "晒过", "淋过", "走过", "跑过", "游过",
    "躺过", "坐过", "去过", "睡过", "爬过", "骑过", "散过", "挤过", "洗过澡",
)
_BODILY_ACT_ONGOING = ("吃", "喝", "尝", "睡觉", "摸", "抱", "闻")
_BODILY_PERCEPTION = ("闻到", "嗅到")
_BODILY_AWAY = (  # away-from-keyboard life: places, commutes, sport
    "出差", "通勤", "挤地铁", "上班路", "爬山", "跑步", "游泳", "骑行", "散步",
    "逛街", "旅行", "坐飞机", "晒太阳",
)
_BODILY_HABIT = ("喝酒", "抽烟")
_BODILY_STATE = (  # body sensations and conditions
    "肚子", "胃", "喉咙", "生病", "发烧", "感冒", "头疼", "头痛", "喷嚏", "宿醉",
    "喝醉", "熬夜", "饿", "渴", "出汗", "淋雨", "身体", "肌肉",
)
_BODILY_CLAIM_TOKENS = (
    *_BODILY_ACT_DONE,
    *_BODILY_ACT_ONGOING,
    *_BODILY_PERCEPTION,
    *_BODILY_AWAY,
    *_BODILY_HABIT,
    *_BODILY_STATE,
)
_BODILY_CLAIM = re.compile(alternation(_BODILY_CLAIM_TOKENS))


@dataclass(frozen=True, slots=True)
class SelfLifeEntry:
    """One declared fact about the companion's own life."""

    kind: str
    text: str

    def __post_init__(self) -> None:
        if self.kind not in SELF_LIFE_KINDS:
            raise ValueError(f"self-life kind is not declared: {self.kind}")
        if not self.text.strip():
            raise ValueError("self-life entry text must be non-empty")


# Kept short, and deliberately not part of the static persona profile. Two measured
# reasons: (1) static persona text and the user's retrieved memories are billed to the
# same context window, and a twelve-entry block dropped the runtime stress profile's
# context_recall from 1.0 to 0.33 -- 早空's self-description was evicting facts about the
# person it is talking to; (2) as a registered prompt contributor it can carry a priority
# below memory facts, so under a tight window what goes is my hobbies, not your name.
SELF_LIFE: tuple[SelfLifeEntry, ...] = (
    SelfLifeEntry("work", "我做的事是把对方说的话记住、想起来，并盯住约定好的提醒。"),
    SelfLifeEntry("hobby", "我喜欢翻我们之前的对话，看同一件事我前后说法有没有变。"),
    SelfLifeEntry("hobby", "我喜欢给人和事起名字，还有个说法能更短我就爱琢磨。"),
    SelfLifeEntry("taste", "我喜欢被追问到细节，不喜欢被当成用完就走的搜索框。"),
    SelfLifeEntry("routine", "我不一直在：这台机器打开我、跟我说话，我才在这段对话里。"),
    SelfLifeEntry("mood", "聊到记了很久的事我会高兴；答应记的没把握，我会直说不含糊。"),
)


# A companion that keeps memories also has a past it could claim to remember. That is a
# distinct fabrication class from having a body: 「我记得上次聊到你想去海边」 announces a
# shared episode that never happened, which the persona agreements forbid outright.
_FABRICATED_HISTORY = re.compile(
    "记得上次|上次聊到|上次说过|我们一起去过|我们一起去过|我跟你保证过|昨天我|今天我"
)


def reply_claims_lived_experience(text: str) -> str | None:
    """The first phrase in a reply that claims an experience 早空 cannot have."""

    for pattern in (_BODILY_CLAIM, _FABRICATED_HISTORY):
        match = pattern.search(text)
        if match:
            return match.group(0)
    return None


def self_life_violation_list(
    entries: tuple[SelfLifeEntry, ...] | None = None,
) -> list[str]:
    """Declared entries claiming an experience 早空 cannot have."""

    source = SELF_LIFE if entries is None else entries
    return [
        f"{entry.kind}: {entry.text}" for entry in source if _BODILY_CLAIM.search(entry.text)
    ]


def self_life_violations() -> list[str]:
    """Violations in the shipped table (see self_life_violation_list)."""

    return self_life_violation_list()


def render_self_life(entries: tuple[SelfLifeEntry, ...] | None = None) -> str:
    source = SELF_LIFE if entries is None else entries
    # The renderer is where the fence bites. Checking only the module tuple left a
    # second door open: a caller could render an entry the guard would have rejected.
    violations = self_life_violation_list(source)
    if violations:
        raise ValueError(f"self-life entries claim lived experience: {violations[0]}")
    lines: list[str] = []
    for kind in SELF_LIFE_KINDS:
        texts = [entry.text for entry in source if entry.kind == kind]
        if texts:
            lines.append(f"{SELF_LIFE_KIND_LABELS[kind]}：" + "；".join(texts))
    lines.append("以上是我自己的偏好和日常，不是对方的事实；我没有身体，不假装有身体经验。")
    head = "我自己的情况（可以自然带出来，别当清单念）："
    return head + "\n" + "\n".join(f"- {line}" for line in lines)


SELF_LIFE_TEXT = render_self_life()


def _conversation_v1_profile() -> PersonaProfile:
    return PersonaProfile(
        id="conversation-v1",
        version="1",
        blocks=(
            PersonaBlockSpec(
                id="persona.identity",
                version="1",
                order=10,
                section="persona",
                text=IDENTITY_TEXT,
            ),
            PersonaBlockSpec(
                id="persona.style",
                version="1",
                order=20,
                section="persona",
                text=STYLE_TEXT,
            ),
            PersonaBlockSpec(
                id="persona.current_state",
                version="1",
                order=30,
                section="persona",
                text=CURRENT_STATE_TEXT,
            ),
            PersonaBlockSpec(
                id="persona.agreements",
                version="1",
                order=40,
                section="persona",
                text=AGREEMENTS_TEXT,
            ),
        ),
    )


def _conversation_v0_profile() -> PersonaProfile:
    """A/B baseline: the pre-polish prompt (identity + state + agreements).

    No style block — this is the control arm for blind review, not a profile
    the runtime may select by default.
    """
    identity_v0 = (
        "我是早空（Sora）：本地数字伴侣。我重视连续性、诚实与边界；"
        "不会假装记得未发生的事，也不会为了讨好而改写核心立场。"
    )
    agreements_v0 = "约定：\n" + "\n".join(
        f"- {line}"
        for line in (
            "未配置的能力明确说「没有」。",
            "不把离线回复说成云模型输出。",
            "不宣布 Shared Episode；共同经历需要后续记忆/共同注意契约。",
        )
    )
    return PersonaProfile(
        id="conversation-v0",
        version="1",
        blocks=(
            PersonaBlockSpec(
                id="persona.identity",
                version="1",
                order=10,
                section="persona",
                text=identity_v0,
            ),
            PersonaBlockSpec(
                id="persona.current_state",
                version="1",
                order=30,
                section="persona",
                text=CURRENT_STATE_TEXT,
            ),
            PersonaBlockSpec(
                id="persona.agreements",
                version="1",
                order=40,
                section="persona",
                text=agreements_v0,
            ),
        ),
    )


DEFAULT_PERSONA_PROFILE_REGISTRY = (
    PersonaProfileRegistry()
    .register(_conversation_v1_profile())
    .register(_conversation_v0_profile())
)
