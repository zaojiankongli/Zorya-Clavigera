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
from sora.application.life import InitiativeStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ipc.server import CoreContext, handle_command
from sora.protocol.messages import Envelope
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


def test_the_admin_layer_does_not_invent_a_mode_the_reply_did_not_carry() -> None:
    """开口模式由 Core 的回包给出，缺字段时不许退回 "speak"。

    退回会让面板的模式芯片指一个 Core 没说过的模式（读失败与「正常开口」是两件事）。
    两个回包都带 mode：`initiative.list` 与 `initiative.mode.set`。
    """

    source = (REPO / "shell" / "src" / "admin" / "useAdminInitiatives.ts").read_text(
        encoding="utf-8"
    )
    assert '?? "speak"' not in source
    assert source.count("的应答缺少 mode") == 2, "两个回包都要校验"
    assert 'ref<string | null>(null)' in source, (
        "第一次读取之前没有模式可显示：不许先点亮一个猜出来的芯片"
    )


class _UnreadableSpeaker:
    """只有读数的测试替身：would_report 抛，模拟存储真的读不出来。"""

    async def would_report(self) -> dict[str, object]:
        raise RuntimeError("app_meta unreadable")


async def test_the_list_fails_when_the_mode_cannot_be_read(rig, tmp_path: Path) -> None:
    """开口模式读不出来时，这次读取要失败，不要悄悄少一个 mode 键。

    少一个键之后面板显示一排没有选中的芯片，看起来与「还没读到」一样，而服务端
    其实知道读失败了。方法本身可选（hasattr）；方法抛出就是真故障。
    """

    engine, _conversations, _speaker, _clock = rig

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        initiatives=InitiativeStore(engine),
        initiative_speaker=_UnreadableSpeaker(),
    )
    reply = await handle_command(ctx, Envelope(type="initiative.list", payload={}))
    assert reply.type == "error"
    assert reply.payload["code"] == "internal_error"


class _WriterWithUnreadableWould:
    """写能成、附读抛的说话器替身（模拟 app_meta 读不出来）。"""

    def __init__(self, mode: str) -> None:
        self._mode = mode

    async def set_mode(self, mode: str) -> str:
        self._mode = mode
        return mode

    async def would_report(self) -> dict[str, object]:
        raise RuntimeError("app_meta unreadable")


class _SpeakerWithoutOptionalReports:
    """只有 get/set 模式的说话器：没有 silence_report / would_report。"""

    async def set_mode(self, mode: str) -> str:
        return mode


async def test_the_write_reply_survives_an_unreadable_would(rig, tmp_path: Path) -> None:
    """写已生效时附读失败只少那一块读数，回包仍成功并带空的 would。

    这条与上一条（读失败就让整次读取失败）是刻意的不同：写进数据库这一步已经落定，
    把一次成功的写报成失败会让壳以为模式没切过去。
    """

    engine, _conversations, _speaker, _clock = rig

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        initiatives=InitiativeStore(engine),
        initiative_speaker=_WriterWithUnreadableWould("speak"),
    )
    reply = await handle_command(
        ctx, Envelope(type="initiative.mode.set", payload={"mode": "record_only"})
    )
    assert reply.type == "initiative.state"
    assert reply.payload["mode"] == "record_only"
    assert reply.payload["would"] == []


async def test_a_speaker_without_the_optional_reports_omits_those_keys(
    rig, tmp_path: Path
) -> None:
    """没有这两个可选读数的说话器仍能列出提议：缺键是能力缺失，不是故障。"""

    engine, _conversations, _speaker, _clock = rig

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        initiatives=InitiativeStore(engine),
        initiative_speaker=_SpeakerWithoutOptionalReports(),
    )
    reply = await handle_command(ctx, Envelope(type="initiative.list", payload={}))
    assert reply.type == "initiative.state"
    assert "mode" not in reply.payload and "would" not in reply.payload
    assert "silence" not in reply.payload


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
    assert "initiative.mode.set" not in panel, "IPC 调用在数据层里"
    data = (
        REPO / "shell" / "src" / "admin" / "useAdminInitiatives.ts"
    ).read_text(encoding="utf-8")
    assert 'request("initiative.mode.set"' in data
    assert "initiative-mode" in panel
    assert "initiative-would" in panel