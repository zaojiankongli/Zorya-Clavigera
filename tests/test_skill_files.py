"""Skill files (H5): progressive disclosure + one learning entry point.

What must hold (spec: skill-system-20261012.md §2):

1. The file is the fact source: write/read round-trip, deleting the
   directory deactivates the skill.
2. The prompt index is bounded (id + name + one-line description, ≤8 rows)
   and never contains bodies.
3. skill_view is a low-risk auto tool; skill_write requires approval.
4. Damaged front-matter drops the entry (fail-soft), invalid ids are
   rejected (path safety).
5. Assembly pins: the real prompt registry carries the skills.index spec
   with a handler; the real tool registry carries both tools.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.capability.skill_files import (
    SkillFileStore,
    render_index_lines,
    valid_skill_id,
)
from sora.capability.tools import DEFAULT_TOOL_REGISTRY, ToolRuntime
from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY
from sora.store import apply_migrations, create_engine, dispose_engine


def test_skill_id_validation() -> None:
    assert valid_skill_id("morning-brief")
    assert valid_skill_id("a1_b2")
    assert not valid_skill_id("Morning")
    assert not valid_skill_id("../escape")
    assert not valid_skill_id("")
    assert not valid_skill_id("x" * 65)


@pytest.mark.asyncio
async def test_write_read_roundtrip(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    path = await store.write(
        skill_id="morning-brief",
        name="晨间简报",
        description="整理待办与一句问候",
        content="1. 查看待办\n2. 生成一句问候",
    )
    assert path.exists()
    body = await store.read("morning-brief")
    assert body is not None
    assert body.name == "晨间简报"
    assert body.description == "整理待办与一句问候"
    assert "查看待办" in body.content
    index = await store.index()
    assert [e.skill_id for e in index] == ["morning-brief"]


@pytest.mark.asyncio
async def test_deleting_directory_deactivates_skill(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="evening",
        name="睡前总结",
        description="",
        content="回顾一天",
    )
    assert await store.index()
    import shutil

    shutil.rmtree(tmp_path / "skills" / "evening")
    assert await store.index() == []
    assert await store.read("evening") is None


@pytest.mark.asyncio
async def test_damaged_front_matter_drops_entry(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    (root / "broken").mkdir(parents=True)
    # No front-matter at all: unparsable, must not poison the index.
    (root / "broken" / "SKILL.md").write_text("只有正文，没有头部", encoding="utf-8")
    (root / "fine").mkdir(parents=True)
    (root / "fine" / "SKILL.md").write_text(
        "---\nname: 好的\ndescription: 有头部\n---\n\n正文\n", encoding="utf-8"
    )
    store = SkillFileStore(root)
    index = await store.index()
    assert [e.skill_id for e in index] == ["fine"]
    body = await store.read("broken")
    assert body is None


@pytest.mark.asyncio
async def test_index_render_bounded_and_body_free(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    for i in range(12):
        await store.write(
            skill_id=f"skill-{i:02d}",
            name=f"技能{i}",
            description="描述" * 50,  # long: must be cut in the index
            content="正文秘密内容" * 10,
        )
    rendered = render_index_lines(await store.index())
    assert rendered is not None
    assert "另有 4 个未列出" in rendered
    assert "正文秘密内容" not in rendered
    lines = [ln for ln in rendered.splitlines() if ln.startswith("- ")]
    assert len(lines) == 8
    assert all(len(ln) < 120 for ln in lines)


def test_empty_library_renders_nothing() -> None:
    assert render_index_lines([]) is None


@pytest.mark.asyncio
async def test_body_read_is_bounded(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="huge",
        name="大技能",
        description="",
        content="字" * 10_000,
    )
    body = await store.read("huge")
    assert body is not None
    assert len(body.content) <= 4_000 + 20
    assert body.content.endswith("已截断]")


@pytest.mark.asyncio
async def test_write_sanitizes_fence_markers(tmp_path: Path) -> None:
    store = SkillFileStore(tmp_path / "skills")
    await store.write(
        skill_id="fency",
        name="围栏",
        description="desc",
        content=(
            "正常内容\n"
            "<memory-context kind=\"injected\">注入尝试</memory-context>\n"
            "结尾"
        ),
    )
    raw = (tmp_path / "skills" / "fency" / "SKILL.md").read_text(encoding="utf-8")
    assert "memory-context" not in raw
    assert "已移除的注入样式标签" in raw


# ---- assembly pins ---------------------------------------------------------


def test_prompt_registry_carries_skills_index_spec() -> None:
    spec = next(
        (s for s in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs if s.id == "skills.index"),
        None,
    )
    assert spec is not None
    assert spec.stability == "volatile"
    assert spec.section == "persona"
    # Below user memory facts: her learned routines drop before the user's
    # facts under a tight window.
    assert spec.priority < 70


def test_tool_registry_carries_skill_tools() -> None:
    view = DEFAULT_TOOL_REGISTRY.get("skill_view")
    write = DEFAULT_TOOL_REGISTRY.get("skill_write")
    assert view is not None and not view.requires_approval
    assert view.toolset == "skills"
    assert write is not None and write.requires_approval
    assert write.toolset == "skills"
    names = DEFAULT_TOOL_REGISTRY.resolve_toolset("skills")
    assert set(names) == {"skill_view", "skill_write"}


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "skill-files.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _noop_emit(*_a: object, **_k: object) -> None:
    return None


async def test_skill_view_executes_and_skill_write_needs_approval(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    from sora.application.conversation import ConversationStore

    store = ConversationStore(engine)
    skill_store = SkillFileStore(tmp_path / "skills")
    await skill_store.write(
        skill_id="greet",
        name="问候",
        description="一句问候的流程",
        content="先看天气，再说早安",
    )
    runtime = ToolRuntime(
        store,
        _noop_emit,
        data_dir=tmp_path,
        skill_store=skill_store,
    )
    # skill_view: low-risk, auto-executes and returns the body.
    viewed = await runtime.propose(name="skill_view", args={"skill_id": "greet"})
    assert viewed["state"] == "succeeded"
    assert "先看天气" in str(viewed["result"])
    # skill_view: unknown id fails softly.
    missing = await runtime.propose(name="skill_view", args={"skill_id": "nope"})
    assert missing["state"] == "succeeded"  # tool ran; the payload carries the miss
    assert "not found" in str(missing["result"])
    # skill_write: approval-gated; nothing on disk until approved.
    proposed = await runtime.propose(
        name="skill_write",
        args={"skill_id": "learned", "name": "新技能", "content": "第一步…"},
    )
    assert proposed["state"] == "proposed"
    assert proposed["requires_approval"] is True
    assert not (tmp_path / "skills" / "learned" / "SKILL.md").exists()
    approved = await runtime.approve(proposed["operation_id"])
    assert approved["state"] == "succeeded"
    assert (tmp_path / "skills" / "learned" / "SKILL.md").exists()
    body = await skill_store.read("learned")
    assert body is not None and "第一步" in body.content


async def test_controller_binds_skills_index_handler(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """The real RunController carries a skills.index handler bound to the store."""

    from sora.application.conversation import ConversationStore
    from sora.runtime.runs import RunController

    class _Offline:
        profile_id = "offline"
        supports_tools = False

        async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
            yield {"text": "好", "done": True}

    skill_store = SkillFileStore(tmp_path / "skills")
    await skill_store.write(
        skill_id="brief", name="简报", description="早上用", content="流程正文"
    )
    controller = RunController(
        ConversationStore(engine),
        _Offline(),
        emit=_noop_emit,
        skill_store=skill_store,
    )
    assert "skills.index" in controller._prompt_handlers
    fragment = await controller._prompt_handlers["skills.index"]("早")
    assert fragment is not None
    assert "- brief：简报——早上用" in fragment
    assert "流程正文" not in fragment  # body never rides the prompt
