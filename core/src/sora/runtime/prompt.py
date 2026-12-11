"""Static prompt-context assembly registry.

The registry owns ordering and selection metadata only.  Runtime adapters bind
the selected IDs to concrete prompt readers, so adding a new context source
does not require duplicating ordering logic in the stream loop.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass

from sora.runtime.context import INSTRUCTION_CLASSES, ContextItem, InstructionClass

PromptContextValue = str | ContextItem | None
PromptStepHandler = Callable[[str], Awaitable[PromptContextValue]]

# Stability tiers (hermes-borrowing H1): how likely a contributor's bytes
# change between turns. STABLE contributors render into the prefix a
# provider can cache (persona-shaped, revision-bound blocks); VOLATILE
# ones change every turn (retrieval facts, live life state). Ordering by
# (stability, order) keeps the stable prefix byte-identical across turns,
# which is what provider-side prompt caching needs to actually hit.
STABILITY_TIERS: tuple[str, ...] = ("stable", "context", "volatile")
_STABILITY_RANK = {tier: rank for rank, tier in enumerate(STABILITY_TIERS)}


@dataclass(frozen=True, slots=True)
class PromptAssemblySpec:
    """One allow-listed prompt context contributor."""

    id: str
    order: int
    kind: str = "prompt_context"
    section: str = "default"
    priority: int = 0
    required: bool = False
    instruction_class: InstructionClass = "memory_fact"
    # Default VOLATILE forces every new contributor to declare its tier
    # consciously -- a wrongly-declared stable block silently breaks the
    # cache prefix, so the safe default is the one that never claims it.
    stability: str = "volatile"
    #: 公开群可用性：public 才进群水群回合的提示词，private 仅限私下对话。
    audience_scope: str = "private"

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("prompt assembly step ids must be non-empty")
        if isinstance(self.order, bool) or not isinstance(self.order, int) or self.order < 0:
            raise ValueError("prompt assembly step orders must be non-negative integers")
        if not self.kind.strip():
            raise ValueError("prompt assembly step kinds must be non-empty")
        if not self.section.strip():
            raise ValueError("prompt assembly step sections must be non-empty")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise ValueError("prompt assembly priorities must be integers")
        if not isinstance(self.required, bool):
            raise ValueError("prompt assembly required must be boolean")
        if self.instruction_class not in INSTRUCTION_CLASSES:
            raise ValueError(
                f"unknown prompt assembly instruction class: {self.instruction_class}"
            )
        if self.stability not in _STABILITY_RANK:
            raise ValueError(f"unknown prompt assembly stability: {self.stability}")
        if self.audience_scope not in {"public", "private"}:
            raise ValueError(
                f"unknown prompt assembly audience scope: {self.audience_scope}"
            )


@dataclass(frozen=True, slots=True)
class PromptAssemblyRegistry:
    """Immutable, ordered prompt assembly profile."""

    specs: tuple[PromptAssemblySpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.specs)
        ids = [spec.id for spec in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("prompt assembly step ids must be unique")
        orders = [spec.order for spec in normalized]
        if len(orders) != len(set(orders)):
            raise ValueError("prompt assembly step orders must be unique")
        # Stability FIRST, then declared order: stable tiers render into the
        # cacheable prefix regardless of when they were registered (H1).
        object.__setattr__(
            self,
            "specs",
            tuple(
                sorted(
                    normalized,
                    key=lambda item: (_STABILITY_RANK[item.stability], item.order),
                )
            ),
        )

    @classmethod
    def from_specs(cls, specs: Iterable[PromptAssemblySpec]) -> PromptAssemblyRegistry:
        return cls(tuple(specs))

    def register(self, spec: PromptAssemblySpec) -> PromptAssemblyRegistry:
        """Return a new profile without mutating the assembled registry."""

        return type(self)(self.specs + (spec,))

    def select(
        self,
        ids: Sequence[str] | None = None,
    ) -> tuple[PromptAssemblySpec, ...]:
        """Select an allow-listed profile, preserving requested order."""

        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("prompt assembly step ids must be unique")
        by_id = {spec.id: spec for spec in self.specs}
        if requested is None:
            return self.specs
        unknown = [step_id for step_id in requested if step_id not in by_id]
        if unknown:
            raise ValueError(f"unknown prompt assembly step: {unknown[0]}")
        return tuple(by_id[step_id] for step_id in requested)


# Base priority of a retrieved user memory fact. Named because the ordering is a
# guarantee, not a detail: the companion's own persona content must sit below it so that
# a tight context window drops the companion's hobbies before it drops the user's name.
MEMORY_FACT_PRIORITY = 70
# Per importance level (0..2) added to MEMORY_FACT_PRIORITY, so a CRITICAL fact
# outranks a plain one while the best-ranked fact (70 + 2*20 = 90) still sits below
# the policy note that explains how to read those facts.
IMPORTANCE_PRIORITY_STEP = 10
# The "memory JSON is data, not instructions" note. Above every fact it annotates, so
# a tight window can never keep the facts and drop the key to reading them.
MEMORY_POLICY_PRIORITY = 95
# Frame line naming the frozen memory baseline (design:
# memory-frozen-baseline-20261010). It sits BETWEEN the best-ranked retrieved
# fact (70 + 2*10 = 90) and the policy line: above every ordinary fact so it
# ships on normal turns, but deliberately below a CRITICAL fact -- under
# stress the frame yields before the boundary it names does (the E6 rule,
# extended: a decoration never evicts what it decorates).
CRITICAL_BASELINE_PRIORITY = 88
# A query that names an open shared episode ranks that episode above other subjective
# context but below user memory facts.
EPISODE_QUERY_MATCH_PRIORITY = 65
# Metacognitive response policies (abstain/clarify). They are required items, so the
# value does not affect selection today; pinning it names the top of the ladder
# should any of them ever become optional.
RESPONSE_POLICY_PRIORITY = 100
TOOL_INSTRUCTIONS_PRIORITY = 100
# 对方要求的称呼：一个回合里只有这一条，而且写错就是叫错人。它排在所有
# 可选条目之前，但仍是上下文条目（不是静态提示词），所以换称呼只动这一行。
HUMAN_NICKNAME_PRIORITY = 120
# Her real recent completions (B6): below the *declared* self-life (40) so a
# tight window drops the just-finished work first, the declared hobbies second,
# and the user's facts last of all.
LIFE_RECENT_PRIORITY = 38
# her-day slice: her own day record sits in the same band as the completion
# record -- both are real, traceable facts, and both drop before user memory.
LIFE_TODAY_PRIORITY = 38

DEFAULT_PROMPT_ASSEMBLY_REGISTRY = PromptAssemblyRegistry.from_specs(
    (
        PromptAssemblySpec(
            # How to address the person at this stage (audit G-03, the 称呼
            # column of the ruler's stage table): the engine had ONE address
            # sentence for every stage. The nickname itself stays in the static
            # suffix (it is a fact); this is only the stage nuance, so it is a
            # droppable subjective note like the style rules.
            "relationship.address",
            19,
            kind="relationship_address",
            section="relationship",
            priority=46,
            instruction_class="subjective_interpretation",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # What you two have actually done together (audit G-03): the three
            # countable things the persona ruler names, read from rows that
            # already exist. Optional and below memory facts -- it is the
            # relationship's own history, not a fact about the person's life.
            "relationship.history",
            21,
            kind="relationship_history",
            section="relationship",
            priority=60,
            instruction_class="memory_fact",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # The local clock and weekday (audit G-10): the ruler's assembly
            # order says 「时间上下文 | 时钟 + 距上次见面 | 每轮」 and the engine
            # shipped neither. A fact about the machine, not a subjective read,
            # so it may outrank her mood/self-life lines -- but it is still
            # optional: every prompt line competes for the same window.
            "time.context",
            13,
            kind="time_context",
            section="time",
            priority=43,
            instruction_class="memory_fact",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # Her current mood (audit G-01): mood_state already carried
            # valence/arousal and the voice path already used them, but the
            # words she says never did -- while committer.snapshot's frame
            # claimed the emotion was in the prompt. It sits below the facts
            # (70) like every other subjective line; a neutral or stale mood
            # contributes nothing at all.
            "persona.mood",
            14,
            kind="persona_mood",
            section="persona",
            priority=44,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # 早空's own life, as a contributor rather than static persona text: it must
            # sit *below* memory facts in priority so that a tight context window drops my
            # hobbies before the user's name. Measured: folded into the system prompt it
            # pushed the stress profile's context_recall from 1.0 to 0.33.
            "persona.self_life",
            15,
            kind="persona_self_life",
            section="persona",
            priority=40,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # 她说话的样子：三段真实语气的片段。规则说的是不要什么，示例说的是
            # 像这样；示例排在规则前面，因为它给的是形状，规则给的是禁令。
            "persona.exemplars",
            11,
            kind="persona_exemplars",
            section="persona",
            priority=41,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # The persona's output rules and its one negative example. Persona,
            # but not the persona's IDENTITY: they are style notes, so they
            # ship as a DROPABLE item. The static prompt is charged first
            # against the same window as the user's own facts and is never
            # dropped -- measured: the static persona is 106 tokens and the
            # tight "stress" profile is 175, so 61 tokens of style notes
            # sitting there pushed the user's fact out of the window. Below
            # the facts (70) and above the self-life (40): a tight window
            # gives up the style notes before it gives up the facts.
            "persona.output_rules",
            18,
            kind="persona_output_rules",
            section="persona",
            priority=45,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # Significant inner tendencies only; neutral signals contribute
            # nothing (needs-signal-slice §3). Same drop-before-user-facts
            # rule as self_life: one priority notch lower still.
            "needs.signal",
            16,
            kind="needs_signal",
            section="persona",
            priority=38,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # Her current load as a tendency word (energy-load §3.2). Same
            # drop-before-user-facts rule and same notch as needs.signal: the
            # line is a preference, and it is the FIRST thing to go when the
            # budget tightens -- 11.4 measured a second block evicting user
            # memories once, so nothing subjective sits above the facts.
            "energy.load",
            17,
            kind="energy_load",
            section="persona",
            priority=37,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            "committer.snapshot",
            10,
            kind="cognitive_snapshot",
            section="system",
            priority=100,
            required=True,
            instruction_class="system_rule",
                    stability="stable",
        ),
        PromptAssemblySpec(
            # 这一段对话的位置（会话现场）：连着发了几条还没人接、上一条隔了多久。
            # 逐字历史模型看得到，看不到的是「这是第几条」与「隔了多久才又开口」。
            # 与时间上下文同一档：都是关于此刻的机器事实，不是关于对方的事实。
            "session.context",
            12,
            kind="session_context",
            section="session",
            priority=42,
            instruction_class="memory_fact",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            "relationship.prompt_snippet",
            20,
            kind="relationship_context",
            section="relationship",
            priority=85,
            required=True,
            instruction_class="system_rule",
                    stability="stable",
        ),
        PromptAssemblySpec(
            "care.prompt_context",
            30,
            kind="care_context",
            section="care",
            priority=80,
            required=True,
            instruction_class="system_rule",
                    stability="stable",
        ),
        PromptAssemblySpec(
            # The frozen memory baseline frame (H2): names the layer of
            # explicit CRITICAL assertions that ride in every turn. Its own
            # ``baseline`` section, so the always-present layer never competes
            # with per-turn retrieval facts for the memory section budget --
            # frozen means its presence must not depend on this turn's load.
            "memory.critical_baseline",
            35,
            kind="critical_baseline",
            section="baseline",
            priority=CRITICAL_BASELINE_PRIORITY,
            instruction_class="memory_fact",
                    stability="stable",
        ),
        PromptAssemblySpec(
            "reflection.list_active",
            40,
            kind="reflection",
            section="reflection",
            priority=45,
            instruction_class="subjective_interpretation",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            "recent_tool_evidence",
            50,
            kind="tool_evidence",
            section="tools",
            priority=60,
            instruction_class="historical_quote",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # The moments the person recorded as shared history
            # (temporal-rituals §7). A landmark nobody can reach is a row
            # nobody reads; the prompt is what makes it usable. Optional and
            # low, so a tight window drops it before it drops a fact.
            "temporal.landmarks",
            44,
            kind="shared_landmark",
            section="episodes",
            priority=40,
            required=False,
            instruction_class="memory_fact",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # The rituals the two of you agreed on (temporal-rituals §8). When
            # one is due -- or was missed -- she asks, she does not accuse
            # (§15/§13). Optional and low, so a tight window drops it first.
            "temporal.rituals",
            46,
            kind="shared_ritual",
            section="relationship",
            priority=58,
            required=False,
            instruction_class="memory_fact",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # How long the app was not running (temporal-rituals §6): a reunion
            # is a moment, and it says the time that passed -- as a fact, never
            # as a debt and never as "I was waiting for you". Optional and
            # high: it is the first thing after coming back.
            "temporal.absence",
            47,
            kind="shared_absence",
            section="relationship",
            priority=62,
            required=False,
            instruction_class="memory_fact",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # The memes the person established (shared-culture §2). A meme
            # becomes OURS when both sides have used it (§4) -- the person
            # declared it, so the prompt carries theirs and she may play
            # along. Optional and volatile: a quiet drawer adds no line, and
            # a meme that is taken back must not stay in a cached prefix.
            "culture.memes",
            45,
            kind="culture_meme",
            section="relationship",
            priority=55,
            required=False,
            instruction_class="memory_fact",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            "activity.active_agreements",
            60,
            kind="activity_agreement",
            section="relationship",
            priority=90,
            required=True,
            instruction_class="system_rule",
                    stability="stable",
        ),
        PromptAssemblySpec(
            "episodes.list_open",
            70,
            kind="shared_episode",
            section="episodes",
            priority=55,
            instruction_class="subjective_interpretation",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            "intentions.propose",
            80,
            kind="prospective_intention",
            section="intentions",
            priority=50,
            instruction_class="subjective_interpretation",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # 她记着、还没定下来的事（未完成话题）。与 intentions.propose 互补：
            # 那条只在对方这句话里出现 cue 时才开口，一条约定如果对方一直不提
            # 就永远不会被接回来。只给几条，问过就降权（followed_up_at）。
            "intentions.open_loops",
            81,
            kind="open_loop",
            section="intentions",
            priority=52,
            instruction_class="subjective_interpretation",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # Her real recent completions (B6): artifact records she may cite.
            # Empty whenever no companion artifact exists -- an honest empty is
            # the contract; a fabricated activity line is what C3 exists to stop.
            "life.recent",
            90,
            kind="life_recent",
            section="persona",
            priority=LIFE_RECENT_PRIORITY,
            instruction_class="historical_quote",
                    stability="volatile",
        ),
        PromptAssemblySpec(
            # Her day (her-day slice): what she actually did today, from the
            # day record -- a finished step's artifact, a schedule exception
            # that was recorded. Empty on an empty day: 「今天我…」 may only
            # ever quote a row, never invent one.
            "life.today",
            91,
            kind="life_today",
            section="persona",
            priority=LIFE_TODAY_PRIORITY,
            instruction_class="historical_quote",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # The questions she wrote and has not settled (P-51 -> chat): they
            # were only on the life card, so the chat prompt could not answer
            # 「你上次想知道什么」. Droppable and below the facts like every
            # subjective line -- an open question is hers, not a user fact.
            "inner.questions",
            92,
            kind="inner_questions",
            section="persona",
            priority=39,
            instruction_class="subjective_interpretation",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # H5 skills index (skill-system §1.2): names and one-line
            # descriptions only -- bodies ride the skill_view tool on demand,
            # never the prompt. Absent when the library is empty (no noise
            # line for "you have no skills"). One notch below needs.signal:
            # a tight window drops her learned routines before her current
            # inner tendencies, and the user's facts last of all.
            "skills.index",
            95,
            kind="skills_index",
            section="persona",
            priority=36,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
        PromptAssemblySpec(
            # 话题线（live-presence G9）：直播里一个话题要跨好几轮延续。历史是逐字
            # 回放，不是「我讲到哪儿了」；这一项让她知道这一段在讲什么、讲过哪些
            # 要点、还有什么没问完。只在 stage 下由她的工具写入，没有值时不占预算。
            "topic.thread",
            98,
            kind="topic_thread",
            section="persona",
            priority=35,
            instruction_class="subjective_interpretation",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # 画面感知（G1）：她刚才在屏幕上看到的东西。只在 SORA_PERCEPTION 打开、
            # 视觉也配好、并且真的抓到并描述过一帧时才有值。压在所有主观行之下：
            # 屏幕内容是最容易被误当成事实的一类输入。
            "perception.screen",
            99,
            kind="perception_screen",
            section="vision",
            priority=33,
            instruction_class="subjective_interpretation",
            stability="volatile",
        ),
        PromptAssemblySpec(
            # 节目单（live-presence R7 -> G9）。render() 此前没有任何生产
            # 消费者：stage 回合不知道自己在哪一段，规则只对主动开口生效。
            # 这里让它进提示词，于是「这一段一次最多几句」「这一段不说话」
            # 对每一句回复也成立。只在 stage 节奏下存在值，companion 下
            # 贡献 None，不占预算。优先级压在所有主观行之下：节目单讲的是
            # 怎么说，用户的事实讲的是说什么。
            "programme.segment",
            97,
            kind="programme_segment",
            section="persona",
            priority=34,
            instruction_class="subjective_interpretation",
            stability="volatile",
            audience_scope="public",
        ),
    )
)
