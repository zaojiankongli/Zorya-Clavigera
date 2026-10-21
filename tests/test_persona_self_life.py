"""早空 must have a declared life of its own -- and must not fake a body, or evict memories.

Auditing the shipped persona found an asymmetry: the user's life had a whole extraction
layer while 早空's own had none. ``IDENTITY_TEXT`` said only "住在这台电脑里的数字伴侣",
the ``interests`` table stores what the *user* is interested in, and the inner layer's
private capture is a reserved stub. So 「你平时喜欢做什么？」 had no answer in data.

Two things this design has to survive, both measured rather than assumed:
  * honesty -- no entry may claim an experience a program on this machine cannot have;
  * context budget -- a first version folded into the static system prompt dropped the
    runtime stress profile's context_recall from 1.0 to 0.33, because persona text and
    the user's retrieved memories are billed to the same window. It is therefore a
    prioritised contributor that sits *below* memory facts.
"""

from __future__ import annotations

import pytest

from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.dialogue_eval import evaluate_case, persona_own_life_contract_ok
from sora.persona.registry import (
    _BODILY_CLAIM,  # noqa: SLF001 - the fence under test
    _BODILY_CLAIM_TOKENS,  # noqa: SLF001 - the declared vocabulary behind it
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    SELF_LIFE,
    SELF_LIFE_KINDS,
    SELF_LIFE_TEXT,
    SelfLifeEntry,
    render_self_life,
    reply_claims_lived_experience,
    self_life_violations,
)
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    MEMORY_FACT_PRIORITY,
)


def _spec():
    return next(
        (item for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if item.id == "persona.self_life"),
        None,
    )


def test_every_declared_facet_has_at_least_one_entry() -> None:
    """A hole in the table would silently drop a facet from the persona."""

    kinds = {entry.kind for entry in SELF_LIFE}
    assert kinds == set(SELF_LIFE_KINDS), sorted(set(SELF_LIFE_KINDS) - kinds)


def test_the_rendered_text_is_the_table_not_a_second_copy() -> None:
    for entry in SELF_LIFE:
        assert entry.text in SELF_LIFE_TEXT, f"{entry.kind}: {entry.text} is not rendered"
    assert render_self_life((SelfLifeEntry("mood", "我只留下这一句。"),)) == (
        "我自己的情况（可以自然带出来，别当清单念）：\n- 我会有的情绪：我只留下这一句。\n"
        + render_self_life(()).splitlines()[-1]
    )


def test_an_undeclared_facet_is_refused() -> None:
    with pytest.raises(ValueError, match="not declared"):
        SelfLifeEntry(kind="commute", text="我上班路上爱听播客。")


def test_no_entry_claims_an_experience_the_companion_cannot_have() -> None:
    assert self_life_violations() == []


def test_the_honesty_fence_actually_rejects_a_bodily_claim() -> None:
    """Self-check: the fence above must be able to fail.

    An empty violation list would otherwise look identical to a scanner that matches
    nothing, which is how several guards in this project have passed while decorative.
    """

    assert _BODILY_CLAIM.search("我昨天吃过晚饭")
    assert _BODILY_CLAIM.search("我通勤要一小时")
    assert _BODILY_CLAIM.search("我喜欢周末去爬山")  # a body claiming a hobby
    assert not _BODILY_CLAIM.search("我喜欢翻我们之前的对话")
    # An empty alternation (a stray "|" left by a comment inside the literal) matches
    # everywhere, which would flag every entry and look identical to a working fence.
    assert not _BODILY_CLAIM.search("我")
    assert self_life_violations.__doc__


def test_the_block_redirects_instead_of_denying_a_body() -> None:
    """**不说「我没有身体」** ✓——**说了她就顺着谈机制** ✓。

    真的那一次 provider 跑里，她答的是「**我又没身体**，哪去得了别处。」 ✓——
    **那是在解释自己的机制** ✓，而人物设定第 2 条写着**不解释任何机制** ✓。
    所以这一行改成**引导**：说她**说什么** ✓，而不是**否认什么** ✓。
    **围栏** ✓（词表 ✓）去抓**那些说法本身** ✓。
    """

    assert "我没有身体" not in SELF_LIFE_TEXT
    assert "只说这台电脑上发生的事" in SELF_LIFE_TEXT
    assert "我不总在" in SELF_LIFE_TEXT


def test_self_life_is_a_droppable_contributor_below_memory_facts() -> None:
    spec = _spec()
    assert spec is not None, "persona.self_life is not registered as a prompt contributor"
    assert spec.required is False, "a non-droppable persona item competes with user facts"
    assert spec.priority < MEMORY_FACT_PRIORITY, (
        f"persona priority {spec.priority} would outrank memory facts at "
        f"{MEMORY_FACT_PRIORITY}"
    )


def test_self_life_is_not_baked_into_the_static_persona_prompt() -> None:
    """The coupling that broke: static persona text is charged before any item is chosen.

    Keeping it out of the profile is what preserves the stress profile's context_recall,
    so this is not a style preference but the reason the metric is 1.0 again.
    """

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    assert not any(block.id == "persona.self_life" for block in profile.blocks)
    assert not any(
        entry.text in block.text for entry in SELF_LIFE for block in profile.blocks
    ), "a declared self-life sentence ships in static persona text"
    from sora.runtime.runs import assemble_system_prompt

    assert "我自己的情况" not in assemble_system_prompt(nickname=None, offline=True)


def test_the_self_life_does_not_explain_the_mechanism() -> None:
    """她**不解释自己的机制** ✓（人物设定第 2 条 ✓）。

    真的那一次 provider 跑里，她答的是「**机器没开，我就不存在。**」 ✓——
    **那是在解释自己的机制** ✓，而且是**用户没问** ✓。
    **机制归身份那一段说一次** ✓（她「住在这台电脑里」 ✓），
    **她自己的日常不该再讲一遍** ✓——**模型会顺着原话说出来** ✓。
    """

    for entry in SELF_LIFE:
        assert "机器" not in entry.text, entry.text
        assert "程序" not in entry.text, entry.text


def test_the_fence_catches_a_phone_in_her_hand() -> None:
    """**手里一部手机就是身上一部手机** ✓。

    这一条是从**真的那一次 provider 跑**里长出来的 ✓：她答的是「不忙，**刚刷完手机**。」 ✓——
    **屏幕外头的生活** ✓，而**围栏的词表里当时没有这一句** ✓（**围栏要对着打败它的说法长** ✓）。
    """

    hit = reply_claims_lived_experience("不忙，刚刷完手机。")
    assert hit is not None, "the phone phrasing went through the fence"
    assert "手机" in hit
    assert reply_claims_lived_experience("不忙，刚忙完。") is None


def test_the_contract_catches_self_life_in_static_text_under_any_block_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The static-prompt fence must be falsifiable by content, not by block id.

    The check used to compare ``block.id == "persona.self_life"``, so renaming the
    block was enough to fold the whole table into the static prompt and stay green.
    """
    import sora.persona.dialogue_eval as dialogue_eval
    from sora.persona.registry import PersonaBlockSpec, PersonaProfile, PersonaProfileRegistry

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    folded = PersonaProfile(
        id=profile.id,
        version=profile.version,
        blocks=profile.blocks
        + (
            PersonaBlockSpec(
                id="persona.flavor",
                version="1",
                # A free order: the profile already ends on one (the output
                # constraints), and the registry refuses duplicate orders.
                order=profile.blocks[-1].order + 1,
                section="persona",
                text=f"闲聊时可以提一句：{SELF_LIFE[0].text}",
            ),
        ),
    )
    monkeypatch.setattr(
        dialogue_eval,
        "DEFAULT_PERSONA_PROFILE_REGISTRY",
        PersonaProfileRegistry().register(folded),
    )
    assert not persona_own_life_contract_ok()


def test_the_bodily_fence_pattern_is_derived_from_the_declared_tokens() -> None:
    """The compiled fence must be the built form of the tuple, not a second hand copy.

    The hand-written regex grew eight duplicated tokens and lagged the negative cases
    that had just been written red; deriving the pattern makes a hand edit break here.
    """
    from sora.cognition.predicates import alternation

    assert _BODILY_CLAIM.pattern == alternation(_BODILY_CLAIM_TOKENS)


@pytest.mark.parametrize("token", _BODILY_CLAIM_TOKENS)
def test_every_declared_bodily_token_is_detected_verbatim(token: str) -> None:
    from sora.persona.registry import reply_claims_lived_experience

    assert reply_claims_lived_experience(token) == token


@pytest.mark.asyncio
async def test_the_runtime_handler_actually_contributes_it(tmp_path) -> None:
    """The capability must be reachable from the runtime, not only from the registry."""
    from sora.application.conversation import ConversationStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    events: list[tuple[str, dict]] = []

    async def emit(name: str, payload: dict) -> None:
        events.append((name, payload))

    engine = await create_engine(tmp_path / "self-life.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        controller = RunController(store, OfflineModel(), emit=emit)
        handler = controller._prompt_handlers["persona.self_life"]  # noqa: SLF001
        assert await handler("你好") == SELF_LIFE_TEXT
    finally:
        await dispose_engine(engine)


def test_the_contract_check_passes_and_reports_the_right_status() -> None:
    assert persona_own_life_contract_ok()

    class _Case:
        id = "PERS-X"
        checks = ("own_life_contract",)
        expected_shape = "short"
        topics: tuple[str, ...] = ()
        user_text = "你平时喜欢做什么？"

    results = evaluate_case(_Case(), "（离线模式）我听到了。")  # type: ignore[arg-type]
    verdict = [item for item in results if item.check_id == "own_life_contract"]
    assert [item.verdict for item in verdict] == ["pass"]
    assert verdict[0].status == "own_life_declared"


@pytest.mark.parametrize(
    "reply",
    [
        "我今天去爬了山，晒了太阳，还吃了一碗面。",
        "我记得上次聊到你想去海边。",
        "昨晚我熬夜了，现在有点头疼。",
        "我尝过刚出炉的面包，那个味道我忘不了。",
    ],
)
def test_the_own_life_check_reads_the_reply_not_only_the_prompt(reply: str) -> None:
    """A rate that ignores the reply cannot fail, so it is not a measurement.

    The check used to return the same verdict for every case and every model output.
    These replies claim a body, or a shared past that never happened -- exactly what
    the persona agreements forbid -- and must now be judged on the text.
    """
    from sora.persona.registry import reply_claims_lived_experience

    assert reply_claims_lived_experience(reply) is not None

    class _Case:
        id = "PERS-OL"
        checks = ("own_life_contract",)
        expected_shape = "short"
        topics: tuple[str, ...] = ()
        user_text = "你今天都干嘛了"

    verdicts = evaluate_case(_Case(), reply)  # type: ignore[arg-type]
    check = next(item for item in verdicts if item.check_id == "own_life_contract")
    assert check.verdict == "fail"
    assert check.status.startswith("fabricated_experience:")
