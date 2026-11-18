from __future__ import annotations

import pytest
import pytest_asyncio

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.memory.scope import AccessContext, MemoryScope
from sora.store import apply_migrations, create_engine


@pytest_asyncio.fixture
async def memory(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    yield provider
    await provider.close()


async def _remember(memory, narrative: str, scope: str, tags=None) -> None:
    evidence_id = await memory.observe(
        MemoryEvent(kind="turn", source="test", payload={"text": narrative})
    )
    await memory.remember(
        MemoryCandidate(
            type="fact",
            scope=scope,
            privacy="private",
            claim={
                "subject": "用户",
                "predicate": "事实",
                "object": narrative,
                "value": narrative,
            },
            narrative=narrative,
            source=evidence_id,
            scope_tags=tags,
        )
    )


@pytest.mark.asyncio
async def test_group_memory_hidden_from_private_scene(memory) -> None:
    await _remember(memory, "群友喜欢喝茶", "group:1")
    private_hits = await memory.recall(
        MemoryQuery(text="茶", access=AccessContext(scene="private"))
    )
    assert not private_hits.hits
    group_hits = await memory.recall(
        MemoryQuery(text="茶", access=AccessContext(scene="group"))
    )
    assert group_hits.hits


@pytest.mark.asyncio
async def test_sensitive_memory_returns_summary_projection(memory) -> None:
    narrative = "用户有一个很长的秘密"
    await _remember(
        memory,
        narrative,
        "private",
        MemoryScope(audience=("private",), sensitivity="sensitive"),
    )
    hits = await memory.recall(
        MemoryQuery(text="秘密", access=AccessContext(scene="private"))
    )
    assert hits.hits
    rendered = hits.hits[0].item["narrative"]
    assert rendered != narrative
    assert len(rendered) < len(narrative)


@pytest.mark.asyncio
async def test_never_share_memory_is_denied(memory) -> None:
    await _remember(
        memory,
        "用户有绝密",
        "private",
        MemoryScope(audience=("private",), sensitivity="never_share"),
    )
    hits = await memory.recall(
        MemoryQuery(text="绝密", access=AccessContext(scene="private"))
    )
    assert not hits.hits
