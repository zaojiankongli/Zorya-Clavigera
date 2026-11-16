# G7：观众识别的生产接线。登记表住在 ctx 上，适配器经网关读它；
# 只有真的被接纳的消息才记一次出现。这里全部用真网关、真观众池、真登记表
# 与真 Core 回合（离线模型），钉住「写了哪一行、什么时候不写」。

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import text
from websockets.asyncio.client import connect

from sora.app import _UtteranceAssetSink
from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.gateway.adapters.twitch_chat import TwitchChatAdapter, TwitchChatConfig
from sora.gateway.config import GatewayConfig, OneBotConfig
from sora.gateway.service import LocalChannelGateway
from sora.gateway.viewers import ViewerRegistry
from sora.ipc.server import CoreContext
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "test-onebot-token"
SHELL_TOKEN = "test-shell-token"


def _event(**changes):
    return {
        "post_type": "message",
        "message_type": "private",
        "user_id": 12345,
        "message_id": 77,
        "message": [{"type": "text", "data": {"text": "你好"}}],
        **changes,
    }


class EchoModel:
    profile_id = "viewer-wiring-test"
    supports_tools = False

    async def stream(self, **kwargs):
        yield ModelChunk(text=kwargs["user_text"], done=True)


@pytest_asyncio.fixture
async def rig(tmp_path: Path, request):
    param = getattr(request, "param", {})
    enabled = bool(param.get("enabled", True))
    allowed = tuple(param.get("allowed_senders", ()))
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    cognition = CognitionStore(engine)
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _UtteranceAssetSink(paths, engine, vault)

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=conversations,
        cognition=cognition,
        utterance_assets=sink,
    )
    model = EchoModel()
    runs = RunController(conversations, model, ctx.emit, cognition=cognition)
    ctx.runs = runs
    viewers = ViewerRegistry(engine, enabled=enabled)
    await viewers.ensure_schema()
    ctx.viewers = viewers
    gateway = LocalChannelGateway(
        ctx,
        engine,
        GatewayConfig(enabled=True, token=TOKEN, port=0, response_wait_s=1),
        onebot_config=OneBotConfig(enabled=True, token=TOKEN, allowed_senders=allowed),
    )
    ctx.gateway = gateway
    await gateway.start()
    assert gateway.state == "listening"
    try:
        yield SimpleNamespace(
            engine=engine,
            gateway=gateway,
            adapter=gateway.adapters["onebot"],
            ctx=ctx,
            viewers=viewers,
            model=model,
        )
    finally:
        await gateway.close()
        for rid in list(runs._active):
            await runs.cancel(rid)
        await dispose_engine(engine)


async def _settle(adapter) -> None:
    """等写识别的后台任务完成，再读表。"""

    pending = list(adapter._viewer_tasks)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def _wait_for(predicate, what: str, timeout_s: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"未在期限内等到：{what}")


async def _rows(engine) -> list[dict]:
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT * FROM audience_identities"))
        return [dict(row) for row in result.mappings().all()]


@pytest.mark.asyncio
async def test_the_gateway_exposes_the_registry_from_ctx(rig) -> None:
    assert rig.gateway.viewers is rig.viewers
    bare = LocalChannelGateway(
        SimpleNamespace(token="another-token"), rig.engine, GatewayConfig(enabled=False)
    )
    assert bare.viewers is None


@pytest.mark.asyncio
async def test_a_private_message_records_the_viewer_with_the_name(rig) -> None:
    url = f"ws://127.0.0.1:{rig.gateway.port}/onebot/ws"
    event = _event(sender={"user_id": 12345, "nickname": "小明"})
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
    assert action["action"] == "send_private_msg"
    await _settle(rig.adapter)
    viewer = await rig.viewers.known(platform="onebot", sender="12345")
    assert viewer is not None
    assert viewer.display_name == "小明"
    assert viewer.seen_count == 1
    # 留言内容不进这张表：整行的任何一列都不许装下那句话。
    for row in await _rows(rig.engine):
        assert all("你好" not in str(value) for value in row.values())


@pytest.mark.asyncio
async def test_a_redelivered_message_does_not_bump_the_count(rig) -> None:
    url = f"ws://127.0.0.1:{rig.gateway.port}/onebot/ws"
    event = _event(sender={"user_id": 12345, "nickname": "小明"})
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)
        await _settle(rig.adapter)
        await ws.send(json.dumps(event, ensure_ascii=False))
        await _wait_for(
            lambda: rig.adapter.duplicate_messages == 1, "重推被认成重复"
        )
    await _settle(rig.adapter)
    viewer = await rig.viewers.known(platform="onebot", sender="12345")
    assert viewer is not None
    assert viewer.seen_count == 1


@pytest.mark.asyncio
async def test_an_unmentioned_group_message_records_only_when_the_pool_accepts(
    rig,
) -> None:
    url = f"ws://127.0.0.1:{rig.gateway.port}/onebot/ws"
    group = _event(
        message_type="group",
        group_id=999,
        self_id=888,
        sender={"user_id": 12345, "card": "群里的小明", "nickname": "小明"},
        message=[{"type": "text", "data": {"text": "今天天气怎么样"}}],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(group, ensure_ascii=False))
        await _wait_for(
            lambda: rig.gateway.audience.counters["accepted"] == 1, "第一条进池"
        )
        await _settle(rig.adapter)
        viewer = await rig.viewers.known(platform="onebot", sender="12345")
        assert viewer is not None
        assert viewer.seen_count == 1
        assert viewer.display_name == "群里的小明"
        # 同一个人同一句话再来一条（新的 message_id）：池判重复，计数不上去。
        await ws.send(
            json.dumps({**group, "message_id": 78}, ensure_ascii=False)
        )
        await _wait_for(
            lambda: rig.gateway.audience.counters["duplicate"] == 1, "池判重复"
        )
        await _settle(rig.adapter)
        viewer = await rig.viewers.known(platform="onebot", sender="12345")
        assert viewer is not None
        assert viewer.seen_count == 1
        # 太短的话进不了池，也不记出现。
        short = _event(
            message_id=79,
            message_type="group",
            group_id=999,
            self_id=888,
            user_id=55555,
            sender={"user_id": 55555, "nickname": "路人"},
            message=[{"type": "text", "data": {"text": "1"}}],
        )
        await ws.send(json.dumps(short, ensure_ascii=False))
        await _wait_for(
            lambda: rig.gateway.audience.counters["too_short"] == 1, "短文本被拒"
        )
    await _settle(rig.adapter)
    assert await rig.viewers.known(platform="onebot", sender="55555") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [{"enabled": False}], indirect=True)
async def test_a_disabled_registry_writes_nothing(rig) -> None:
    url = f"ws://127.0.0.1:{rig.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
    assert action["action"] == "send_private_msg"
    await _settle(rig.adapter)
    assert await rig.viewers.count(platform="onebot") == 0
    assert await _rows(rig.engine) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [{"allowed_senders": ("999",)}], indirect=True)
async def test_an_allowlist_rejection_writes_nothing(rig) -> None:
    url = f"ws://127.0.0.1:{rig.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(), ensure_ascii=False))
        await _wait_for(
            lambda: rig.adapter.rejected_messages == 1, "白名单拒绝"
        )
    await _settle(rig.adapter)
    assert await _rows(rig.engine) == []


@pytest.mark.asyncio
async def test_close_lets_pending_viewer_notes_finish(rig) -> None:
    # 先记一条出现，紧接着关闭：收尾必须等它写完，取消会让这一条消失。
    rig.adapter._spawn_viewer_note(sender="12345", display_name="小明")
    await rig.adapter.close()
    viewer = await rig.viewers.known(platform="onebot", sender="12345")
    assert viewer is not None
    assert viewer.seen_count == 1
    assert rig.adapter._viewer_tasks == set()


@pytest.mark.asyncio
async def test_twitch_ingest_through_the_real_gateway_records_the_viewer(rig) -> None:
    adapter = TwitchChatAdapter(rig.gateway, TwitchChatConfig(channel="sora"))
    adapter._ingest(channel="sora", nick="alice", text="你好吗")
    await _settle(adapter)
    viewer = await rig.viewers.known(platform="twitch", sender="alice")
    assert viewer is not None
    assert viewer.seen_count == 1
    # 池判重复的弹幕不记；进不了池的短文本也不记。
    adapter._ingest(channel="sora", nick="alice", text="你好吗")
    adapter._ingest(channel="sora", nick="bob", text="1")
    await _settle(adapter)
    viewer = await rig.viewers.known(platform="twitch", sender="alice")
    assert viewer is not None
    assert viewer.seen_count == 1
    assert await rig.viewers.known(platform="twitch", sender="bob") is None
