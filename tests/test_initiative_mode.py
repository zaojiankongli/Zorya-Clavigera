# 开口模式（DeepSeek Harness Super-agent 的 record-only 借题）：
# speak 正常开口；record_only 评估并记录「本会说什么」，不发送、不占额度、
# 不消耗 episode；off 不评估不开口。模式持久化在 app_meta。

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "mode.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = _Clock(datetime(2026, 11, 3, 9, 0, tzinfo=UTC))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    yield engine, conversations, speaker, clock
    await dispose_engine(engine)


async def _state(speaker: InitiativeSpeaker) -> dict:
    import json

    async with speaker._engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT value FROM app_meta WHERE key = :k"), {"k": speaker.STATE_KEY}
            )
        ).first()
    return json.loads(str(row[0])) if row else {}


async def test_default_mode_is_speak(rig) -> None:
    _engine, _conversations, speaker, _clock = rig
    assert await speaker.get_mode() == "speak"


async def test_set_mode_persists_across_instances(rig) -> None:
    engine, conversations, speaker, clock = rig
    assert await speaker.set_mode("record_only") == "record_only"
    other = InitiativeSpeaker(conversations, await _relationship(engine), engine, clock=clock)
    assert await other.get_mode() == "record_only"


async def _relationship(engine):
    from sora.cognition.relationship import SelfRelationshipStore

    return SelfRelationshipStore(engine)


async def test_an_unknown_mode_is_refused(rig) -> None:
    _engine, _conversations, speaker, _clock = rig
    with pytest.raises(ValueError):
        await speaker.set_mode("telepathy")
    assert await speaker.get_mode() == "speak"


async def test_off_does_not_evaluate_and_stays_quiet(rig) -> None:
    _engine, conversations, speaker, _clock = rig
    await speaker.set_mode("off")
    assert await speaker.maybe_speak() is None
    assert await conversations.history(await _cid(conversations)) == []
    state = await _state(speaker)
    assert state["silence_last"]["reason"] == "off"
    assert state.get("count") in (None, 0)


async def _cid(conversations) -> str:
    existing = await conversations.list_conversations(limit=1)
    return str(existing[0]["id"]) if existing else ""


async def test_record_only_records_the_line_without_sending(rig) -> None:
    _engine, conversations, speaker, _clock = rig
    await speaker.set_mode("record_only")
    assert await speaker.maybe_speak() is None, "record-only 模式不该发送"
    assert await conversations.list_conversations(limit=1) == []
    state = await _state(speaker)
    assert state["count"] in (None, 0), "未发送的句子不能占当日额度"
    assert state.get("episodes") in (None, {}), "未发送的句子不能消耗 episode"
    assert state["silence_last"]["reason"] == "record_only"
    would = state.get("would") or []
    assert len(would) == 1
    assert would[0]["initiative_id"] == "boot.first"
    assert would[0]["line"]


async def test_would_report_carries_mode_and_lines(rig) -> None:
    _engine, _conversations, speaker, _clock = rig
    await speaker.set_mode("record_only")
    await speaker.maybe_speak()
    report = await speaker.would_report()
    assert report["mode"] == "record_only"
    assert len(report["would"]) == 1


async def test_the_would_list_is_bounded(rig) -> None:
    import json

    _engine, _conversations, speaker, _clock = rig
    await speaker.set_mode("record_only")
    # 直接注入超过上限的历史条目，再记录一次。
    async with speaker._engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            ),
            {
                "k": speaker.STATE_KEY,
                "v": json.dumps(
                    {
                        "day": "",
                        "count": 0,
                        "last": None,
                        "episodes": {},
                        "would": [
                            {
                                "at": f"2026-11-01T00:0{i}:00+00:00",
                                "initiative_id": "x",
                                "line": "旧",
                            }
                            for i in range(10)
                        ],
                    },
                    ensure_ascii=False,
                ),
            },
        )
    await speaker.maybe_speak()
    state = await _state(speaker)
    assert len(state["would"]) == speaker.WOULD_KEEP


def test_the_shell_wires_the_mode_control() -> None:
    panel = (
        REPO / "shell" / "src" / "components" / "InitiativesPanel.vue"
    ).read_text(encoding="utf-8")
    assert "initiative.mode.set" not in panel, "IPC 调用在 composable 里"
    companion = (
        REPO / "shell" / "src" / "composables" / "useCompanion.ts"
    ).read_text(encoding="utf-8")
    assert 'send("initiative.mode.set"' in companion
    assert "initiative-mode" in panel
    assert "initiative-would" in panel