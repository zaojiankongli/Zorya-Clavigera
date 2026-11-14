# 日记可见产物（调研 §3 第 6 条）：今天形成的权威 Reflection 进入日记素材。
#
# 边界：provisional 候选不进日记（未经确认的观点不外传）；只取本地日今天
# 形成的行；想法是附加素材，事件仍是主体；record 页同样收录权威想法。
# 模型端口用 test_diary.py 的既有 fake 模式；存储与 ReflectionStore 都是真库。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.diary import DiaryStore, DiaryWriter
from sora.cognition.reflection import ReflectionStore
from sora.cognition.store import CognitionStore
from sora.ports.model import ModelChunk
from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


class _DiaryModel:
    profile_id = "fake-provider"
    supports_tools = False

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[dict[str, object]] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        self.prompts.append(dict(kwargs))
        yield ModelChunk(text="第一段：他哼了一句歌。\n\n第二段：我没问他。", done=True)


class _OfflineModel:
    profile_id = "offline-v1"

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("the offline profile must never be called for a diary")


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "diary-reflection.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    life_day = LifeDayStore(engine)
    await life_day.ensure_schema()
    cog = CognitionStore(engine)
    reflection = ReflectionStore(engine)
    yield {
        "engine": engine,
        "store": store,
        "life_day": life_day,
        "cog": cog,
        "reflection": reflection,
    }
    await dispose_engine(engine)


def _writer(rig: dict, model: object) -> DiaryWriter:
    return DiaryWriter(
        rig["store"],
        model,
        life_day=rig["life_day"],
        reflection=rig["reflection"],
        deadline_s=5.0,
    )


async def _reflect(rig: dict, text_content: str, *, provisional: bool = False) -> str:
    evidence = await rig["cog"].append_evidence(content=text_content, source="test")
    row = await rig["reflection"].add_reflection(
        kind="insight",
        text_content=text_content,
        evidence=[f"evidence:{evidence}"],
        provisional=provisional,
    )
    return str(row["reflection_id"])


async def test_todays_authoritative_reflection_reaches_the_prose_material(rig) -> None:
    now = datetime.now(UTC)
    await rig["life_day"].append(kind="step_completed", summary="我把短篇往前推了一步。", at=now)
    await _reflect(rig, "他最近总在深夜改稿，也许白天太吵了。")
    model = _DiaryModel()
    entry = await _writer(rig, model).maybe_write(now)
    assert entry is not None
    material = str(model.prompts[0]["user_text"])
    assert "深夜改稿" in material, "今天的权威想法没有进入日记素材"
    assert "归纳自证据" in material


async def test_provisional_candidates_never_reach_the_diary(rig) -> None:
    now = datetime.now(UTC)
    await rig["life_day"].append(kind="step_completed", summary="我把短篇往前推了一步。", at=now)
    await _reflect(rig, "未经确认的候选观点。", provisional=True)
    model = _DiaryModel()
    assert await _writer(rig, model).maybe_write(now) is not None
    assert "未经确认的候选观点" not in str(model.prompts[0]["user_text"])


async def test_a_reflection_from_another_day_is_not_todays_material(rig) -> None:
    now = datetime.now(UTC)
    await rig["life_day"].append(kind="step_completed", summary="我把短篇往前推了一步。", at=now)
    rid = await _reflect(rig, "前天形成的旧想法。")
    old = (now - timedelta(days=2)).isoformat()
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE reflections SET created_at = :ts WHERE reflection_id = :id"),
            {"ts": old, "id": rid},
        )
    model = _DiaryModel()
    assert await _writer(rig, model).maybe_write(now) is not None
    assert "前天形成的旧想法" not in str(model.prompts[0]["user_text"])


async def test_a_day_of_only_thoughts_still_gets_a_page(rig) -> None:
    """没有外部事件的一天，形成的想法也是这一天发生的事。"""

    now = datetime.now(UTC)
    await _reflect(rig, "他最近总在深夜改稿，也许白天太吵了。")
    model = _DiaryModel()
    entry = await _writer(rig, model).maybe_write(now)
    assert entry is not None, "只有想法的一天被当成空日"
    assert entry["activity"] == "想了些事"
    assert entry["anchors"], "想法日的页面失去了锚点"
    assert model.calls == 1


async def test_the_record_page_lists_todays_authoritative_reflections(rig) -> None:
    now = datetime.now(UTC)
    await _reflect(rig, "他最近总在深夜改稿，也许白天太吵了。")
    await _reflect(rig, "未经确认的候选观点。", provisional=True)
    entry = await _writer(rig, _OfflineModel()).maybe_write(now)
    assert entry is not None
    assert entry["source_kind"] == "record"
    assert "深夜改稿" in entry["content"]
    assert "未经确认的候选观点" not in entry["content"]


async def test_an_empty_day_still_writes_nothing(rig) -> None:
    model = _DiaryModel()
    assert await _writer(rig, model).maybe_write() is None
    assert model.calls == 0


def test_the_runtime_wires_reflection_into_the_writer() -> None:
    """装配根必须把 ReflectionStore 交给 DiaryWriter（弱钉，同 E8 先例）。"""

    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    construction = source.split("diary_writer = DiaryWriter(", 1)[1].split(")", 1)[0]
    assert "reflection=reflection" in construction