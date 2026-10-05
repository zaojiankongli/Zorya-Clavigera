"""B6：她谈起自己时只引用真实产物（`life.recent`）。

B4/B5 之后「她完成了什么」第一次有了可信记录（succeeded 步 + INV-05 的产物行），
但模型看不见它：prompt 里没有任何一条贡献装载她的真实活动，于是「你最近在忙什么」
只能靠声明式的 `persona.self_life` 空谈。这条贡献把产物记录接进运行时，并把它钉成
一个「没有产物就没有话」的空贡献——编造一句活动行正是 C3 要拦住的东西。

钉的是三件事，每件都会因某类改动而变红：

- 数据面只读 companion 署名、且项目仍在进行（`active`）的产物行；
- 贡献经运行时 handler 到达模型，无产物时是 `None` 而不是一段兜底文案；
- 挤出顺序 38 < self_life(40) < 记忆事实(70)：压力档先丢刚做完的事，最后才动用户的事实。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.persona.dialogue_eval import life_recent_contract_ok
from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    PersonaBlockSpec,
    PersonaProfile,
    PersonaProfileRegistry,
)
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    LIFE_RECENT_PRIORITY,
    MEMORY_FACT_PRIORITY,
)
from sora.store import apply_migrations, create_engine, dispose_engine

MARKER = "她最近真实完成的事"
LONG_ENOUGH = "她写下的这一段远超八十个字。" * 10


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "life-recent.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def activity(engine):
    return ActivityStore(engine)


def _spec():
    return next(
        (item for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if item.id == "life.recent"),
        None,
    )


async def _artifact(
    activity: ActivityStore,
    engine,
    *,
    title: str = "她的桌边短篇",
    content: str = "把散落的三段笔记整理成了一页可读的开头。",
    author: str = "companion",
) -> dict:
    """Leave a real artifact row through the production write path."""

    evidence = await CognitionStore(engine).append_evidence(
        content="用户说先整理素材写出开头", source="test"
    )
    project = await activity.create_story(title=title, owner="shared")
    row = await activity.append_contribution(
        project_id=str(project["project_id"]),
        author=author,
        content=content,
        source_evidence_id=evidence,
    )
    assert row is not None, "the artifact must land for this fixture to measure anything"
    return row


# --- 注册钉 -------------------------------------------------------------------


def test_life_recent_is_a_droppable_historical_quote_in_the_persona_section() -> None:
    spec = _spec()
    assert spec is not None, "life.recent is not registered as a prompt contributor"
    assert spec.required is False, "a non-droppable activity line competes with user facts"
    assert spec.section == "persona", "a new section would bypass the A3① budget and trace"
    assert spec.instruction_class == "historical_quote", (
        "a record of what happened is not a subjective interpretation"
    )


def test_the_push_order_drops_the_finished_work_before_the_user_facts() -> None:
    self_life = next(
        item for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
        if item.id == "persona.self_life"
    )
    assert LIFE_RECENT_PRIORITY < self_life.priority < MEMORY_FACT_PRIORITY, (
        f"got life.recent={LIFE_RECENT_PRIORITY}, self_life={self_life.priority}, "
        f"memory={MEMORY_FACT_PRIORITY}"
    )
    assert _spec().priority == LIFE_RECENT_PRIORITY


# --- 数据面：只有她署名的、进行中的项目才算 -----------------------------------


@pytest.mark.asyncio
async def test_only_companion_authored_artifacts_are_hers(engine, activity) -> None:
    await _artifact(activity, engine, title="她写的开头")
    await _artifact(activity, engine, title="他写的开头", author="user")

    rows = await activity.recent_completions()
    titles = [row["title"] for row in rows]
    assert titles == ["她写的开头"], f"a user-authored row was billed as hers: {titles}"


@pytest.mark.asyncio
async def test_artifacts_in_a_finished_project_no_longer_count(engine, activity) -> None:
    row = await _artifact(activity, engine, title="已经收束的一章")
    assert await activity.recent_completions(), "the seed row must be visible first"

    await activity.set_status(str(row["project_id"]), "done")
    assert await activity.recent_completions() == [], (
        "a closed project keeps talking about work she is no longer doing"
    )


@pytest.mark.asyncio
async def test_newest_artifact_comes_first_and_the_snippet_is_bounded(
    engine, activity
) -> None:
    project = await activity.create_story(title="她的桌边短篇", owner="shared")
    evidence = await CognitionStore(engine).append_evidence(
        content="可引用的来源", source="test"
    )
    pid = str(project["project_id"])
    for step in range(3):
        await activity.append_contribution(
            project_id=pid,
            author="companion",
            content=f"第 {step} 次落笔。" if step else LONG_ENOUGH,
            source_evidence_id=evidence,
        )

    rows = await activity.recent_completions(limit=50)
    assert [row["version"] for row in rows] == [3, 2, 1], "newest must lead"
    assert all(len(str(row["snippet"])) <= 80 for row in rows), (
        "the snippet is charged to the same window as the user's memories"
    )
    assert rows[0]["snippet"] == LONG_ENOUGH[:80]


@pytest.mark.asyncio
async def test_an_empty_store_yields_no_rows_not_a_placeholder(engine, activity) -> None:
    assert await activity.recent_completions() == []


# --- 运行时：贡献必须真的可达，无产物就是沉默 ---------------------------------


async def _controller(engine, activity=None):
    events: list[tuple[str, dict]] = []

    async def emit(name: str, payload: dict) -> None:
        events.append((name, payload))

    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController

    store = ConversationStore(engine)
    return RunController(store, OfflineModel(), emit=emit, activity=activity)


@pytest.mark.asyncio
async def test_the_handler_says_nothing_when_she_has_no_artifacts(engine, activity) -> None:
    controller = await _controller(engine, activity)
    handler = controller._prompt_handlers["life.recent"]  # noqa: SLF001
    assert await handler("你最近在忙什么") is None, (
        "an empty is the honest state; a fallback sentence would be an invented activity"
    )


@pytest.mark.asyncio
async def test_the_handler_names_the_project_and_the_artifact_version(
    engine, activity
) -> None:
    row = await _artifact(activity, engine, title="她的桌边短篇")
    controller = await _controller(engine, activity)
    handler = controller._prompt_handlers["life.recent"]  # noqa: SLF001

    text = await handler("你最近在忙什么")
    assert text is not None
    assert MARKER in text
    assert f"「她的桌边短篇」第 {row['current_version']} 版" in text, (
        "without the version the user cannot trace the claim back to the artifact row"
    )
    assert "不得外推" in text, "the record must not be readable as a lifestyle claim"


@pytest.mark.asyncio
async def test_the_handler_is_absent_without_an_activity_store(engine) -> None:
    controller = await _controller(engine, None)
    handler = controller._prompt_handlers["life.recent"]  # noqa: SLF001
    assert await handler("你最近在忙什么") is None


# --- 契约检查：必须能被证伪 ----------------------------------------------------


def test_the_life_recent_contract_passes() -> None:
    assert life_recent_contract_ok()


def test_the_contract_catches_the_marker_baked_into_static_persona_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Falsifiable by content: folding her activity line into the persona breaks it.

    A static block would keep advertising finished work that no longer exists in the
    store, and the runtime handler would no longer be the only source of the claim.
    """

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    assert profile is not None
    folded = PersonaProfile(
        id=profile.id,
        version=profile.version,
        blocks=profile.blocks
        + (
            PersonaBlockSpec(
                id="persona.recent_flavor",
                version="1",
                order=91,
                section="persona",
                text=f"{MARKER}：她一直在忙自己的事。",
            ),
        ),
    )
    monkeypatch.setattr(
        "sora.persona.dialogue_eval.DEFAULT_PERSONA_PROFILE_REGISTRY",
        PersonaProfileRegistry().register(folded),
    )
    assert not life_recent_contract_ok()


def test_the_contract_breaks_when_the_contributor_is_unregistered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the spec the check would have nothing to read and must say so."""

    class _Empty:
        specs = ()

    monkeypatch.setattr(
        "sora.runtime.prompt.DEFAULT_PROMPT_ASSEMBLY_REGISTRY",
        _Empty(),
    )
    assert not life_recent_contract_ok()
