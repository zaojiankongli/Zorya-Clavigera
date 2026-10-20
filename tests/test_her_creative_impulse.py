"""「她还没写完的」：创作冲动只从她自己的半截稿里长出来（P-56）。

规格（inner-life-private-self-v1 §2）给她的内在状态列了六样。**最后一样**到这一片
才建起来：当前关注（P-49）、好奇心队列（P-50/P-51）、未完成的想法（P-38）都有了，
就差「她自己写了一半的东西」。

来源不是这一片发明的——her-world §4 早就写死了：**创作冲动必须来自她自己的半成品**
（她写了一半的东西）。所以这一片**不发明任何新内容**：它把 P-38 写进她私密空间的那条
半截稿**读出来**，让它在界面上有一处位置。规格 §11 的验收因此成立：「早空可以有一个
未完成的个人创作，不必立即通知用户」。

本文件钉住：

- 她写的半截稿出现，正文是**她的原话**；
- 她心里话（kind=thought）**不是**创作冲动——那是她压着没说的一句；
- 已经被她放出去的（visibility=shared）**不是**私下的创作冲动；
- **用户**写的东西永远不是她的创作冲动（私密空间不能成为隐藏用户事实的后门）；
- 来源被忘掉的稿子**读不出来**（fail-closed），而且界面要**说出**这一点（P-43：
  读不出来的那句不能只是一行空白）；
- 卡片不发明内容：Core 读什么，它就显示什么。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore, add_unfinished_draft_on
from sora.ipc.handlers.life import life_status
from sora.presence.companion_life import CompanionLifeStore
from sora.protocol import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "HerFocusCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"
LIFE_HANDLER = REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "life.py"
APP = REPO / "core" / "src" / "sora" / "app.py"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "impulse.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _step(engine, step_id: str = "step-56") -> None:
    """A step that is really there, so the draft's source can be checked.

    The redaction (P-42) asks the step for its evidence; a step that cannot
    be read leaves the draft unreadable. So the readable cases need a real row.
    """
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO activity_steps
                    (step_id, project_id, owner, actor, activity_kind, trigger,
                     idempotency_key, request_digest, expected_project_revision,
                     input_refs_json, created_at)
                VALUES (:sid, 'project-56', 'companion', 'companion', 'read',
                        'manual', :key, 'digest', 0, '[]', '2026-07-21T00:00:00')
                """
            ),
            {"sid": step_id, "key": f"key-{step_id}"},
        )


class _Ctx:
    """Minimal context: life.status reads the life store and the inner space."""

    def __init__(self, life: CompanionLifeStore, inner: InnerLifeStore | None = None):
        self.companion_life = life
        self.inner = inner
        self.life_day = None


async def test_a_draft_of_hers_is_the_impulse(engine) -> None:
    """The impulse IS her half-written work -- read back, not composed."""
    store = InnerLifeStore(engine)
    await _step(engine)
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写到一半的那句",
            kind="partial_output",
            source_step_id="step-56",
        )
    impulses = await store.creative_impulses()
    assert len(impulses) == 1
    item = impulses[0]
    assert "她写到一半的那句" in item["content"], "her own words, not a summary of them"
    assert item["source_step_id"] == "step-56", "it points back at the step it came from"
    assert item["readable"] is True


async def test_a_private_thought_is_not_an_impulse(engine) -> None:
    """Her held-back sentence is not a half-written creation.

    Both live in her private space, but only the draft is "something she was
    writing". Listing the thought here would claim she is working on a line she
    merely kept to herself.
    """
    store = InnerLifeStore(engine)
    async with engine.begin():
        await store.add_thought(content="我先记一下这周的事", kind="thought")
    assert await store.creative_impulses() == []


async def test_what_she_already_let_out_is_not_a_private_impulse(engine) -> None:
    """Once it is out of the drawer it is not a thing she is still writing."""
    store = InnerLifeStore(engine)
    async with engine.begin() as conn:
        thought_id = await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写到一半的那句",
            kind="partial_output",
            source_step_id="step-56",
        )
    await store.decide_share(thought_id, share=True)
    assert await store.creative_impulses() == []


async def test_something_the_user_wrote_is_never_her_impulse(engine) -> None:
    """The private space must not become a back door for user facts (§9)."""
    store = InnerLifeStore(engine)
    async with engine.begin() as conn:
        wrote = await add_unfinished_draft_on(
            conn,
            actor="user",
            content="用户自己写的东西",
            kind="partial_output",
            source_step_id="step-56",
        )
    assert wrote == "", "a user's own words are not written into her private space"
    assert await store.creative_impulses() == []


async def test_a_draft_without_a_source_is_not_listed_at_all(engine) -> None:
    """It cannot point back to anything, so it is not written (her-world §4).

    A draft with no source link cannot be checked, and listing it would claim
    she is working on something we cannot trace -- which is how a forgotten
    fact keeps living in her private space (P-42's own wording).
    """
    store = InnerLifeStore(engine)
    async with engine.begin():
        await store.add_thought(content="她写到一半的那句", kind="draft")
    assert await store.creative_impulses() == []


async def test_a_draft_whose_step_is_gone_is_not_readable(engine) -> None:
    """Fail-closed, and say so: a blank line would read as "she wrote nothing"."""
    store = InnerLifeStore(engine)
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写到一半的那句",
            kind="partial_output",
            source_step_id="step-that-is-not-there",
        )
    impulses = await store.creative_impulses()
    assert len(impulses) == 1
    assert impulses[0]["content"] == ""
    assert impulses[0]["readable"] is False


async def test_the_life_payload_carries_them(engine) -> None:
    """The card reads them off the life payload, like the questions."""
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    store = InnerLifeStore(engine)
    await _step(engine)
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写到一半的那句",
            kind="partial_output",
            source_step_id="step-56",
        )
    envelope = await life_status(
        _Ctx(life, store), Envelope(type=CommandType.LIFE_STATUS, payload={})
    )
    assert envelope.type == "life.state"
    impulses = envelope.payload["life"]["impulses"]
    assert len(impulses) == 1
    assert "她写到一半的那句" in impulses[0]["content"]


def test_the_core_reads_them_from_her_own_drafts() -> None:
    """The source is fixed: only her drafts, never a composed line."""
    source = (REPO / "core" / "src" / "sora" / "inner" / "inner_life.py").read_text(
        encoding="utf-8"
    )
    assert "async def creative_impulses" in source
    assert "kind = :kind" in source, "the reader filters on the draft kind"
    assert 'DRAFT_KIND = "draft"' in source
    # The payload carries them, in both places the card can read them.
    handler = LIFE_HANDLER.read_text(encoding="utf-8")
    assert "creative_impulses" in handler
    assert 'status["impulses"]' in handler
    app = APP.read_text(encoding="utf-8")
    assert 'snapshot["life"]["impulses"]' in app


def test_the_card_shows_her_own_drafts() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert "impulses" in card
    assert "item.content" in card, "her own words, not a summary of them"
    assert "那句已经不能看了" in card, (
        "a draft that cannot be read says so -- a blank line would read as"
        "'she wrote nothing' (P-43)"
    )
    assert "没写完" in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "herImpulses" in composable
    assert "impulses" in composable, "the composable reads them off the life payload"


@pytest.mark.parametrize("needle", ["impulses", "herImpulses"])
def test_the_shell_wires_them_end_to_end(needle: str) -> None:
    assert needle in COMPOSABLE.read_text(encoding="utf-8")