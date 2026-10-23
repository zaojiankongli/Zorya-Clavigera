"""屏幕在场：窗口连续可见了多久，够不够说一句「你盯很久了」（P-134）。

标尺里 `presence.continuous_work`（「你盯这个屏幕很久了」）一直没有信号源 ✗——
审计把它记成「无信号、未接线」✓。这一片只加**一个诚实的观测口** ✓：窗口**可见**的
连续分钟数 ✓。它不监听键盘鼠标 ✗、不截图 ✗、不判断「你在工作」✗。

本文件钉住：

- 连续两次可见报告 → 分钟数按两次报告的间隔长 ✓；
- **隐藏就清零** ✓（窗口不在屏幕上了 ✓）；
- **心跳断太久**（> 5 分钟）→ 不算连续 ✓（关窗/被杀走这条 ✓）、恢复后重新起算 ✓；
- **多窗口取最大** ✓（浮窗常驻时，主窗隐藏不该清零 ✓）；
- **未声明的窗口名** → False ✓（不悄悄长出一个 key ✓）；
- 说话侧：90 分钟 → `work.overlong`（signal=minutes）✓；30 分钟 → 不说 ✓；
- 180+ 那个 band **故意不接** ✓（语料承诺「每十分钟一次」，与 45 分钟冷却自相矛盾 ✓）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import (
    CONTINUOUS_WORK_MAX_MINUTES,
    CONTINUOUS_WORK_MIN_MINUTES,
    InitiativeSpeaker,
)
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.screen import STALE_AFTER, ScreenPresenceStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine

SHELL = Path(__file__).resolve().parents[1] / "shell" / "src"


def at(minutes: int) -> datetime:
    return datetime(2026, 10, 23, 20, 0).astimezone(UTC) + timedelta(minutes=minutes)


def _stretch(store: ScreenPresenceStore, window: str, *, minutes: int, end: datetime) -> None:
    """One heartbeat per minute, like the shell actually sends."""

    for minute in range(minutes, -1, -1):
        store.report(window, visible=True, now=end - timedelta(minutes=minute))


def test_a_stretch_grows_with_the_heartbeats() -> None:
    store = ScreenPresenceStore()
    _stretch(store, "main", minutes=95, end=at(95))
    assert store.continuous_minutes(at(95)) == 95


def test_hiding_the_window_ends_the_stretch() -> None:
    """The window is not on screen any more -- that is not presence."""

    store = ScreenPresenceStore()
    _stretch(store, "main", minutes=100, end=at(100))
    assert store.continuous_minutes(at(100)) == 100
    store.report("main", visible=False, now=at(101))
    assert store.continuous_minutes(at(101)) == 0


def test_a_stale_heartbeat_does_not_count_through_the_gap() -> None:
    store = ScreenPresenceStore()
    store.report("main", visible=True, now=at(0))
    # No report for longer than the staleness window: the stretch is over.
    later = at(0) + STALE_AFTER + timedelta(minutes=1)
    assert store.continuous_minutes(later) == 0
    # A resumed heartbeat starts a NEW stretch instead of counting the gap.
    store.report("main", visible=True, now=later)
    assert store.continuous_minutes(later) == 0
    _stretch(store, "main", minutes=20, end=later + timedelta(minutes=20))
    assert store.continuous_minutes(later + timedelta(minutes=20)) == 20


def test_two_windows_take_the_longest_stretch() -> None:
    """The float window sits on the desktop; the main window may be hidden."""

    store = ScreenPresenceStore()
    _stretch(store, "main", minutes=60, end=at(60))
    _stretch(store, "float", minutes=10, end=at(60))
    store.report("main", visible=False, now=at(60))
    # main was hidden, but the float window has been visible for 10 minutes.
    assert store.continuous_minutes(at(60)) == 10
    assert store.windows_seen(at(60)) == ("float",)


def test_an_unknown_window_is_refused() -> None:
    store = ScreenPresenceStore()
    assert store.report("telepathy", visible=True, now=at(0)) is False
    assert store.continuous_minutes(at(0)) == 0


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "presence.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    clock = FakeClock(datetime(2026, 10, 23, 20, 0).astimezone(UTC))
    presence = ScreenPresenceStore()
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        presence=presence,
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "conversations": conversations,
        "speaker": speaker,
        "clock": clock,
        "presence": presence,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


async def _speak(rig, *, silence_minutes: int = 60):
    now = rig["clock"].now()
    at_ = now - timedelta(minutes=silence_minutes)
    await rig["conversations"].insert_message(
        conversation_id=rig["conversation_id"],
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    return await rig["speaker"].maybe_speak_on_tick(last_user_message_at=at_.isoformat())


async def test_a_long_stretch_earns_the_reminder(rig) -> None:
    now = rig["clock"].now()
    _stretch(rig["presence"], "main", minutes=95, end=now)
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "work.overlong"
    assert spoken["initiative_expires_at"]


async def test_a_short_stretch_says_nothing(rig) -> None:
    now = rig["clock"].now()
    _stretch(rig["presence"], "main", minutes=30, end=now)
    spoken = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] != "work.overlong"


def test_the_wired_band_is_declared_and_the_next_one_is_not() -> None:
    assert CONTINUOUS_WORK_MIN_MINUTES == 90
    assert CONTINUOUS_WORK_MAX_MINUTES == 180


def test_the_shell_reports_its_own_window() -> None:
    companion = (SHELL / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    assert "presence.report" in companion
    assert "surface: \"main\" | \"float\"" in companion
    assert "document.visibilityState" in companion
    app = (SHELL / "App.vue").read_text(encoding="utf-8")
    assert 'useCompanion("main")' in app
    float_app = (SHELL / "FloatApp.vue").read_text(encoding="utf-8")
    assert 'useCompanion("float")' in float_app

def test_the_read_command_answers_what_core_measures() -> None:
    """Write-only would be a signal no surface or journey could prove."""

    import asyncio

    from sora.ipc.handlers.life import presence_report, presence_status
    from sora.protocol import Envelope

    class _Ctx:
        presence = ScreenPresenceStore()

    ctx = _Ctx()
    report = asyncio.run(
        presence_report(
            ctx,
            Envelope(type="presence.report", payload={"window": "main", "visible": True}),
        )
    )
    assert report.type == "presence.state"
    assert report.payload["window"] == "main"

    status = asyncio.run(presence_status(ctx, Envelope(type="presence.status", payload={})))
    assert status.type == "presence.state"
    assert status.payload["windows"] == ["main"]
    assert isinstance(status.payload["continuous_minutes"], int)


def test_the_browser_journey_reads_the_presence_back() -> None:
    """The e2e must prove the shell really reported, not just that a unit did."""

    root = Path(__file__).resolve().parents[1]
    ui_journey = (root / "shell" / "e2e" / "ui.e2e.mjs").read_text(encoding="utf-8")
    float_journey = (root / "shell" / "e2e" / "float.e2e.mjs").read_text(encoding="utf-8")
    for name, journey in (("ui", ui_journey), ("float", float_journey)):
        assert "presence.status" in journey, f"{name} journey never reads presence back"
        assert "windows" in journey, f"{name} journey does not inspect the window list"
    # The two journeys prove different windows: one surface alone would miss a
    # window that silently never reports.
    assert '"main"' in ui_journey
    assert '"float"' in float_journey