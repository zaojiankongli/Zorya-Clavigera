"""她的日记：一天一篇，从已经发生的事写（审计 G-09）。

Design sources: docs/persona/diary-samples.md（三条硬要求与格式）、
docs/persona/system-prompt.md（「日记 | 1 篇/天」）、
docs/spec/desktop-companion-revival.md（主窗口包含日记）。

引擎此前**零实现**：没有表、没有写入器、没有命令、没有界面。这一片是 Core 那一半：

- **一条一天，按本地日唯一**（UNIQUE(day) 就是日预算，不是调用方的承诺）；
- **只从已经存在的行取材**（她的一天、情绪读数、关系阶段）；
- **不发明一天**：今天没有任何记录、或没有配置 Provider，就不写——
  **空日如实为空**，零 Provider 的安装一个字也不写（硬约束）。

本文件钉住：

- 存储按天往返、第二天才允许第二条；
- 离线 profile 不写、也不调模型；
- 没有素材时**不调模型**；
- 有素材时**只写一次**，第二次不再调模型；
- 日记头部的 stage / mood / activity / anchors 来自真实读数；
- 模型失败不写、也不抛；
- IPC 读得到今天与最近几条。

Nothing here runs a Provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.application.diary import (
    DIARY_RULES,
    DiaryStore,
    DiaryWriter,
    mood_label,
)
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ipc.handlers.diary import diary_recent, diary_today
from sora.ports.model import ModelChunk
from sora.presence.life_day import LifeDayStore
from sora.protocol import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


class _DiaryModel:
    profile_id = "fake-provider"
    supports_tools = False

    def __init__(self, body: str = "第一段：他哼了一句歌。\n\n第二段：我没问他。") -> None:
        self._text = body
        self.calls = 0
        self.prompts: list[dict[str, object]] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        self.prompts.append(dict(kwargs))
        yield ModelChunk(text=self._text, done=True)


class _OfflineModel:
    profile_id = "offline-v1"

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("the offline profile must never be called for a diary")


class _FailingModel:
    profile_id = "fake-provider"

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("gateway down")
        yield ModelChunk(text="", done=True)  # pragma: no cover


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[dict]:
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    life_day = LifeDayStore(engine)
    await life_day.ensure_schema()
    emotion = AppraisalEmotionStore(engine)
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    yield {
        "engine": engine,
        "store": store,
        "life_day": life_day,
        "emotion": emotion,
        "relationship": relationship,
    }
    await dispose_engine(engine)


def _writer(rig: dict, model: object) -> DiaryWriter:
    return DiaryWriter(
        rig["store"],
        model,
        life_day=rig["life_day"],
        emotion=rig["emotion"],
        relationship=rig["relationship"],
        deadline_s=5.0,
    )


async def test_the_store_keeps_one_entry_per_local_day(rig) -> None:
    """**一天一条**：第二次写同一天是 no-op（日预算在 schema 里）。"""

    store: DiaryStore = rig["store"]
    now = datetime(2026, 10, 22, 12, 0, tzinfo=UTC)
    assert await store.today(now) is None
    first = await store.write_once(
        content="第一段。\n\n第二段。",
        stage="朋友",
        mood="平常",
        activity="做事",
        anchors=["一句话"],
        source="fake-provider",
        now=now,
    )
    assert first is not None
    assert first["day"] == store.day_of(now)
    assert first["content"].startswith("第一段")
    assert first["anchors"] == ["一句话"]
    second = await store.write_once(
        content="另一篇。",
        stage="朋友",
        mood="平常",
        activity="做事",
        anchors=[],
        source="fake-provider",
        now=now,
    )
    assert second is None, "the same day got a second entry"
    assert len(await store.recent()) == 1
    # Tomorrow is a new page.
    tomorrow = now + timedelta(days=1)
    assert (
        await store.write_once(
            content="明天。",
            stage="朋友",
            mood="平常",
            activity="做事",
            anchors=[],
            source="fake-provider",
            now=tomorrow,
        )
        is not None
    )
    assert len(await store.recent()) == 2


async def test_the_offline_profile_writes_nothing_and_calls_nothing(rig) -> None:
    """**零 Provider 的安装一个字也不写**（也不调模型）。"""

    writer = _writer(rig, _OfflineModel())
    assert writer.available() is False
    assert await writer.maybe_write() is None
    assert await rig["store"].recent() == []


async def test_an_empty_day_writes_nothing_and_does_not_call_the_model(rig) -> None:
    """**空日如实为空**：没有素材时连请求都不发。"""

    model = _DiaryModel()
    writer = _writer(rig, model)
    assert await writer.maybe_write() is None
    assert model.calls == 0


async def test_a_day_with_material_is_written_once(rig) -> None:
    """**有素材 → 写一次**：第二次不再调模型。"""

    now = datetime.now(UTC)
    await rig["life_day"].append(
        kind="step_completed",
        summary="我把「桌边短篇」往前推了一步。",
        at=now,
    )
    await rig["emotion"].update_mood(valence=0.55, arousal=0.6, alpha=1.0)
    model = _DiaryModel()
    writer = _writer(rig, model)

    entry = await writer.maybe_write(now)
    assert entry is not None, "a day with material produced no diary"
    assert entry["stage"] == "朋友"
    assert entry["mood"] == mood_label(await rig["emotion"].current_mood())
    assert entry["anchors"], "the entry lost its anchors"
    assert "第二段" in entry["content"]
    assert model.calls == 1
    prompt = model.prompts[0]
    assert DIARY_RULES in str(prompt["system"])
    material = str(prompt["user_text"])
    assert "桌边短篇" in material, "the material did not carry today's fact"
    assert "关系阶段" in material
    assert prompt["tools"] is None, "a background diary must not get tools"

    assert await writer.maybe_write(now) is None
    assert model.calls == 1, "the second tick called the model again"


async def test_a_failed_generation_writes_nothing(rig) -> None:
    """**模型失败不写、也不抛**（没有日记不是坏应用）。"""

    now = datetime.now(UTC)
    await rig["life_day"].append(kind="step_completed", summary="推进了一步。", at=now)
    writer = _writer(rig, _FailingModel())
    assert await writer.maybe_write(now) is None
    assert await rig["store"].recent() == []


class _Ctx:
    def __init__(self, store: DiaryStore | None) -> None:
        self.diary = store


async def test_the_ipc_surface_reads_today_and_recent(rig) -> None:
    """**IPC 读得到**：今天那条与最近几条（没有就 null / 空）。"""

    ctx = _Ctx(rig["store"])
    empty = await diary_today(ctx, Envelope(type=CommandType.DIARY_TODAY))
    assert empty.type == "diary.state"
    assert empty.payload["entry"] is None
    recent_empty = await diary_recent(ctx, Envelope(type=CommandType.DIARY_RECENT))
    assert recent_empty.payload["entries"] == []

    await rig["store"].write_once(
        content="今天的日记。",
        stage="朋友",
        mood="平常",
        activity="做事",
        anchors=["一句话"],
        source="fake-provider",
    )
    today = await diary_today(ctx, Envelope(type=CommandType.DIARY_TODAY))
    assert today.payload["entry"]["content"] == "今天的日记。"
    recent = await diary_recent(ctx, Envelope(type=CommandType.DIARY_RECENT))
    assert len(recent.payload["entries"]) == 1

    unavailable = await diary_today(_Ctx(None), Envelope(type=CommandType.DIARY_TODAY))
    assert unavailable.payload["code"] == "unavailable"
