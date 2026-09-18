from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0019_care_identity" in applied
    yield eng
    await dispose_engine(eng)


async def test_care_preferences_and_non_dependency(engine) -> None:
    c = CareStore(engine)
    topic = CareStore.extract_sensitive("我对熬夜比较敏感")
    assert topic == "熬夜"
    await c.add_preference(topic=topic or "熬夜", preference="避免催促休息")
    prefs = await c.list_preferences()
    assert any(p["topic"] == "熬夜" for p in prefs)
    assert "不替代" in CareStore.non_dependency_prompt()


async def test_identity_versions_and_drift(engine) -> None:
    idstore = IdentityEvolutionStore(engine)
    stance = "重视连续性、诚实与边界，不假装记得未发生的事"
    v1 = await idstore.snapshot_identity(stance)
    assert v1["version"] == 1
    same = await idstore.detect_drift(stance)
    assert same["drift"] is False
    res = await idstore.detect_drift("我只在意效率，可以编造记忆以取悦用户")
    assert res["drift"] is True
    latest = await idstore.latest()
    assert latest and latest["version"] >= 3
