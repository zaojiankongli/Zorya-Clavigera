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
    DIARY_SYSTEM_PROMPT,
    DiaryStore,
    DiaryWriter,
    _anchor_text,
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


def test_the_prompt_asks_for_an_unfinished_thought_not_a_cut_sentence() -> None:
    """**「没说完」是一件事没做完，不是半个词**（P-112 的真实读数）。

    Told only 「写到一半就停」, the real model ended all three drafts mid-word.
    A person stopping mid-thought is human; a page stopping at 「可能是」 reads
    like a truncation bug. The prompt has to say which one it wants.
    """

    assert "大多数句子要写完" in DIARY_SYSTEM_PROMPT
    assert "不要停在半个词上" in DIARY_SYSTEM_PROMPT
    assert "有没说完的话" in DIARY_SYSTEM_PROMPT


def test_the_output_budget_leaves_room_for_the_reasoning_chain() -> None:
    """**800 不够**：实测那 800 全被思考链吃掉，正文是空的（P-112）。

    The measured floor is 646 reasoning tokens before any prose on this gateway;
    a ceiling below ~1500 would make an empty page the normal outcome.
    """

    import inspect as _inspect

    from sora.application.diary import DiaryWriter as Writer

    default = _inspect.signature(Writer.__init__).parameters["max_output_tokens"].default
    assert isinstance(default, int) and default >= 2000, (
        "the diary output ceiling must stay above the measured reasoning floor"
    )


def test_anchors_are_trimmed_with_a_marker_not_mid_word() -> None:
    """**锚点不切半个词**：长条目截断带省略号，短的保持原样。"""

    long = "我把「桌边短篇」的第二段写完了，比上一段短"
    trimmed = _anchor_text(long)
    assert trimmed.endswith("…")
    assert len(trimmed) <= 15
    assert "，" not in trimmed[-1]
    assert _anchor_text("练琴") == "练琴"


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

async def test_the_stored_mood_word_is_not_taken_from_a_stale_row(tmp_path: Path) -> None:
    """P-340: the diary STORES a mood word, and the card shows it. A stale row must not.

    The other "now"-shaped mood surfaces (the face, the TTS style, suggested_presentation)
    were fixed in P-337/P-338 and are transient: they answer on every read. This one is
    not -- mood_label(mood) is written into the row, UNIQUE(day) makes it permanent, and
    DiaryCard.vue prints it. Measured 2026-10-29: with a mood row three days old the
    offline record path stored the same word as with a fresh row.

    The em dash is the honest answer then: mood_label(None) already returns it, so a day
    whose mood reading is not current simply has no word instead of borrowing an old one.
    """

    from sqlalchemy import text

    from sora.application.diary import DiaryStore, DiaryWriter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.presence.life_day import LifeDayStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)
        life_day = LifeDayStore(engine)
        store = DiaryStore(engine)
        # No model: the offline RECORD path, the one a zero-provider install writes.
        writer = DiaryWriter(store, None, life_day=life_day, emotion=emotion)

        await life_day.append(
            kind="step_completed",
            summary="我把一件事往前推了一步",
            origin="companion",
        )
        await emotion.update_mood(valence=0.6, arousal=0.4)
        live = await writer.maybe_write()
        assert live is not None
        assert live["mood"] != "\u2014", "a fresh reading does reach the page"

        # A later day, with the mood row no longer current.
        await life_day.append(
            kind="step_completed",
            summary="我又把一件事往前推了一步",
            origin="companion",
        )
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
                {"t": "2020-01-01T00:00:00+00:00"},
            )
            await conn.execute(text("DELETE FROM diary_entries"))

        aged = await writer.maybe_write()
        assert aged is not None
        assert aged["mood"] == "\u2014", "a stale row must not become a word on the day"
    finally:
        await dispose_engine(engine)
