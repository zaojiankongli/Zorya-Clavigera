# 话语台账读数：`modality` 与 `media_assets` 已经落库（0041），但历史 IPC 与实时
# 事件都不带它们。结果是重载后的历史把「通话里说的话」「带语音的回合」显示成
# 和打字一样的纯文字气泡——同一句话的到达方式在界面上丢了。

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore, MessageStatus
from sora.ipc.handlers.conversation import conversation_history
from sora.ipc.server import CoreContext
from sora.protocol import Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CHAT_PANE = REPO / "shell" / "src" / "components" / "ChatPane.vue"
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "modality.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _ctx(engine: AsyncEngine) -> CoreContext:
    store = ConversationStore(engine)
    await store.ensure_schema()

    async def healthy() -> bool:
        return True

    return CoreContext(token="t", data_dir=".", health_fn=healthy, conversations=store)


async def test_history_carries_modality_and_assets(engine) -> None:
    ctx = await _ctx(engine)
    cid = await ctx.conversations.create_conversation()
    await ctx.conversations.insert_message(
        conversation_id=cid,
        role="assistant",
        content="这句话是说出来的",
        status=MessageStatus.COMPLETE.value,
        modality="voice",
        media_assets=[{"asset_id": "a1", "object_key": "sha256e:abc", "media_type": "audio/wav"}],
    )
    await ctx.conversations.insert_message(
        conversation_id=cid,
        role="user",
        content="打电话时说的",
        status=MessageStatus.COMPLETE.value,
        modality="call",
    )
    reply = await conversation_history(
        ctx, Envelope(type="conversation.history", payload={"conversation_id": cid})
    )
    rows = {m["content"]: m for m in reply.payload["messages"]}
    assert rows["这句话是说出来的"]["modality"] == "voice"
    assert rows["这句话是说出来的"]["media_assets"][0]["asset_id"] == "a1"
    assert rows["打电话时说的"]["modality"] == "call"


async def test_a_text_turn_marks_its_own_modality_live(engine) -> None:
    """实时事件也要带：气泡在重载前后必须说同一件事。"""

    store = ConversationStore(engine)
    await store.ensure_schema()
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    from sora.ports.model import OfflineModel

    runs = RunController(store, OfflineModel(), emit=emit)
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task

    messages = [p for t, p in out if t == "conversation.message"]
    user_rows = [p for p in messages if p["role"] == "user"]
    assistant_rows = [p for p in messages if p["role"] == "assistant"]
    assert user_rows and all(p.get("modality") == "text" for p in user_rows)
    assert assistant_rows and all(p.get("modality") == "text" for p in assistant_rows)


async def test_the_call_exchange_marks_call_modality_live(engine) -> None:
    store = ConversationStore(engine)
    await store.ensure_schema()
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    from sora.ports.model import OfflineModel

    runs = RunController(store, OfflineModel(), emit=emit)
    await runs.commit_external_exchange(
        conversation_id=None, user_text="通话里说的", assistant_text="通话里回的"
    )
    emitted = [p for t, p in out if t == "conversation.message"]
    assert emitted and all(p.get("modality") == "call" for p in emitted)


def test_the_shell_renders_the_modality_it_receives() -> None:
    pane = CHAT_PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-modality"' in pane
    assert "modalityLabel(row.message)" in pane
    # text 是常态：不画任何东西。
    assert 'if (message.modality === "voice") return "语音"' in pane
    assert 'if (message.modality === "call") return "通话"' in pane
    companion = COMPANION.read_text(encoding="utf-8")
    assert "modality?: string | null;" in companion
    assert "media_assets?:" in companion


def test_a_voice_bubble_can_play_its_own_asset() -> None:
    """引用在壳手上、字节在 Core 手上：没有读口，语音气泡永远播不出来。"""

    pane = CHAT_PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-asset-play"' in pane
    # 只挑音频资产：图片不该被当成语音播。
    assert 'startsWith("audio/")' in pane
    companion = COMPANION.read_text(encoding="utf-8")
    assert 'send("asset.get", { object_key: objectKey }, ["asset.state"])' in companion
    # 两个窗口都要拿到读口，否则浮窗里的历史气泡没有播放按钮。
    app = (REPO / "shell" / "src" / "App.vue").read_text(encoding="utf-8")
    assert 'readAsset,' in app and ":read-asset=\"readAsset\"" in app
    float_app = (REPO / "shell" / "src" / "FloatApp.vue").read_text(encoding="utf-8")
    assert "readAsset" in float_app and ":read-asset=\"readAsset\"" in float_app


def test_an_image_bubble_can_open_its_own_asset() -> None:
    """图片同样按需取回：引用在壳手上、字节在 Core 手上（asset.get）。"""

    pane = CHAT_PANE.read_text(encoding="utf-8")
    assert 'data-testid="chat-image-open"' in pane
    assert 'startsWith("image/")' in pane
    # 取不回来时说实话，并留下一个可复现的失败钩子。
    assert 'data-testid="chat-image-error"' in pane
    assert "这张图打不开了" in pane
    # 按需加载：不点击就不在历史里自动拉整张图。
    assert "shownImage[row.message.id]" in pane
