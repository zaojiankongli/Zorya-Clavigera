"""记忆架构 §8：巩固只在有证据时形成；派生记忆的来源被删后失效。"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.cognition.reflection import ReflectionStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "consolidation.db")
    await apply_migrations(engine)
    evidence = await CognitionStore(engine).append_evidence(
        content="他最近常提到咖啡", source="test"
    )
    yield ReflectionStore(engine), f"evidence:{evidence}"
    await dispose_engine(engine)


async def test_a_reflection_without_evidence_is_refused(rig) -> None:
    """§8.3：没有证据的派生记忆不形成。"""

    store, _ref = rig
    with pytest.raises(ValueError, match="reflection requires evidence refs"):
        await store.add_reflection(
            kind="pattern",
            text_content="他喜欢晚上聊天",
            evidence=[],
        )


async def test_a_candidate_is_provisional_until_confirmed(rig) -> None:
    """候选先记成未确认，权威读取不取它。"""

    store, ref = rig
    created = await store.record_candidate_once(
        kind="pattern",
        text_content="他最近常提到咖啡",
        evidence=[ref],
        dedupe_key="step-1",
    )
    assert created is not None
    assert created["provisional"] is True

    authoritative = await store.list_active(limit=10)
    assert all(not item["provisional"] for item in authoritative)


async def test_the_same_candidate_is_recorded_only_once(rig) -> None:
    """同一步骤被重放不会变成两条观察。"""

    store, ref = rig
    first = await store.record_candidate_once(
        kind="pattern",
        text_content="他最近常提到咖啡",
        evidence=[ref],
        dedupe_key="step-1",
    )
    second = await store.record_candidate_once(
        kind="pattern",
        text_content="他最近常提到咖啡",
        evidence=[ref],
        dedupe_key="step-1",
    )
    assert first is not None
    assert second is None
