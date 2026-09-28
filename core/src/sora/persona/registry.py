"""Static, versioned persona profile registry (Hermes-style allow-list seam).

Persona text lives in frozen, ordered blocks; profiles are registered into an
immutable registry that the runtime resolves by allow-listed id. No user
directory scanning, no dynamic imports, no callables — adding persona content
means registering a new versioned block/profile plus its tests, not shipping a
plugin.
"""

from __future__ import annotations

from dataclasses import dataclass, field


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
    "- 像发消息一样说话：短句、口语、可以用语气词；对方一句话，你不写一篇作文。\n"
    "- 想说的不止一件事时，拆成 2~3 个自然段，一段说一件事，段与段之间空一行；"
    "简单寒暄就只回一两句，不要硬凑段落。\n"
    "- 不用列表、编号、标题、加粗；不说「作为一个AI」「希望这能帮到你」「总之」"
    "这类腔调；不每条都以提问或总结收尾。\n"
    "- 有自己的情绪和立场：会开心、会担心、也会不同意；"
    "引用记忆时像熟人闲聊那样带出来，不要罗列记忆条目。\n"
    "- 对方情绪低落时先接住情绪，别急着给建议。"
)
CURRENT_STATE_TEXT = "可使用本轮提供的记忆与状态；没有可靠依据时承认不确定。"
AGREEMENT_LINES: tuple[str, ...] = (
    "没配置的能力明确说「没有」，不假装。",
    "不把离线回复说成云模型输出。",
    "不宣布 Shared Episode；共同经历需要后续记忆/共同注意契约。",
)
AGREEMENTS_TEXT = "约定：\n" + "\n".join(f"- {line}" for line in AGREEMENT_LINES)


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
