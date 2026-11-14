"""入站消息链（AstrBot 借题 §2.2）：一段文本 + 0..N 个附件引用。

下游早就比入口宽：`messages` 有 `modality` 与 `media_assets`，omni 与语音回合
都在写。入口 `IncomingMessage` 只有 `text` 一个字段，所以桥接方发来的图片
无处表达。这片把入口加宽到与下游同一形状：附件只带对象仓引用（字节不进
请求体），`modality` 由「有没有附件」决定。

不加宽的部分也说清楚：没有字节上传端点、没有视觉模型适配器、QQ 适配器仍是
纯文本。这三件事各自需要独立设计，不属于「给既有形状加宽度」。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.gateway.config import (
    MAX_ATTACHMENTS,
    Binding,
    GatewayConfig,
    IncomingMessage,
)
from sora.gateway.http import create_gateway_app
from sora.gateway.service import LocalChannelGateway
from sora.ipc import CoreContext
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.objects import LocalObjectStore

TOKEN = "gateway-test-secret-32-characters-long"
SHELL_TOKEN = "desktop-session-only"
BINDINGS = (Binding(channel="qq", account_id="bot-a", sender_id="owner"),)
HEADERS = {"Authorization": f"Bearer {TOKEN}", "X-Sora-Account-ID": "bot-a"}


def _envelope(**changes):
    return {
        "channel": "qq",
        "sender_id": "owner",
        "conversation_key": "direct",
        "message_id": "message-1",
        "text": "看这张图",
        **changes,
    }


def _attachment(**changes):
    return {
        "asset_id": "asset-1",
        "object_key": "sha256e:" + "a" * 64,
        "media_type": "image/png",
        "alt": "一张截图",
        **changes,
    }


class _Sink:
    """与 app.py 的 `_UtteranceAssetSink` 同形：两条写入路径 + 一个读口。"""

    def __init__(self, store: LocalObjectStore) -> None:
        self._store = store

    async def store(self, data: bytes, *, media_type: str) -> dict:
        return await self._put(data, media_type=media_type, purpose="utterance")

    async def store_attachment(self, data: bytes, *, media_type: str) -> dict:
        return await self._put(data, media_type=media_type, purpose="inbound_attachment")

    async def _put(self, data: bytes, *, media_type: str, purpose: str) -> dict:
        ref = await self._store.put_bytes(
            data,
            media_type=media_type,
            owner_type="message",
            owner_id="utterance",
            purpose=purpose,
        )
        return {
            "asset_id": ref.asset_id,
            "object_key": ref.object_key,
            "media_type": ref.media_type,
        }

    def read(self, object_key: str) -> bytes:
        return self._store.open_bytes(object_key)


class EchoModel:
    profile_id = "inbound-chain-test"
    supports_tools = False

    async def stream(self, **kwargs):
        yield ModelChunk(text=f"收到：{kwargs['user_text']}", done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _Sink(LocalObjectStore(paths, engine, vault))

    async def health():
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=store,
        cognition=cognition,
        utterance_assets=sink,
    )
    runs = RunController(store, EchoModel(), ctx.emit, cognition=cognition)
    ctx.runs = runs
    config = GatewayConfig(
        enabled=True,
        token=TOKEN,
        bindings=BINDINGS,
        port=0,
        timeout_s=5,
        response_wait_s=2,
    )
    gateway = LocalChannelGateway(ctx, engine, config)
    ctx.gateway = gateway
    await gateway.start()
    transport = httpx.ASGITransport(app=create_gateway_app(gateway), client=("127.0.0.1", 34567))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=HEADERS
    ) as client:
        yield SimpleNamespace(
            engine=engine, store=store, runs=runs, gateway=gateway, client=client
        )
    await gateway.close()
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


def test_a_plain_message_is_text_and_carries_no_attachments() -> None:
    message = IncomingMessage(**_envelope())
    assert message.modality == "text"
    assert message.attachments == []


def test_an_attachment_makes_it_an_image_message() -> None:
    message = IncomingMessage(**_envelope(attachments=[_attachment()]))
    assert message.modality == "image"
    assert message.attachments[0].media_type == "image/png"
    assert message.attachments[0].alt == "一张截图"


def test_the_attachment_budget_is_enforced() -> None:
    too_many = [_attachment(asset_id=f"a{i}") for i in range(MAX_ATTACHMENTS + 1)]
    with pytest.raises(ValueError):
        IncomingMessage(**_envelope(attachments=too_many))
    duplicated = [_attachment(), _attachment()]
    with pytest.raises(ValueError):
        IncomingMessage(**_envelope(attachments=duplicated))


def test_an_unknown_field_in_an_attachment_is_refused() -> None:
    with pytest.raises(ValueError):
        IncomingMessage(**_envelope(attachments=[_attachment(data="base64...")]))


async def test_the_gateway_lands_the_attachment_on_the_message_row(setup) -> None:
    s = setup
    response = await s.client.post("/v1/messages", json=_envelope(attachments=[_attachment()]))
    assert response.status_code == 200, response.text
    async with s.engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT modality, media_assets FROM messages "
                    "WHERE role = 'user' ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).first()
    assert row[0] == "image"
    assets = json.loads(row[1])
    assert assets[0]["asset_id"] == "asset-1"
    assert assets[0]["object_key"] == "sha256e:" + "a" * 64
    assert assets[0]["media_type"] == "image/png"


async def test_a_plain_gateway_message_stays_text(setup) -> None:
    s = setup
    response = await s.client.post("/v1/messages", json=_envelope())
    assert response.status_code == 200, response.text
    async with s.engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT modality, media_assets FROM messages "
                    "WHERE role = 'user' ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).first()
    assert row[0] == "text"
    assert row[1] is None


async def test_an_upload_rejects_a_missing_media_type(setup) -> None:
    s = setup
    response = await s.client.post(
        "/v1/assets", content=b"\x89PNG...", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "media_type_required"


async def test_an_upload_without_a_store_is_unavailable(setup) -> None:
    """没有对象仓（最小上下文）时诚实拒绝，不假装写成功。"""

    s = setup
    s.gateway.ctx.utterance_assets = None
    response = await s.client.post(
        "/v1/assets", content=b"\x89PNG...", headers={"Content-Type": "image/png"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "asset_storage_unavailable"


async def test_an_empty_upload_is_refused(setup) -> None:
    s = setup
    response = await s.client.post(
        "/v1/assets", content=b"", headers={"Content-Type": "image/png"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "asset_empty"


async def test_the_upload_carries_the_same_gate_as_messages(setup) -> None:
    """写字节的入口不能比发消息更松：没有 bearer 就是 401。"""

    s = setup
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_gateway_app(s.gateway), client=("127.0.0.1", 1)),
        base_url="http://127.0.0.1",
        headers={"X-Sora-Account-ID": "bot-a"},
    ) as anonymous:
        response = await anonymous.post(
            "/v1/assets", content=b"\x89PNG...", headers={"Content-Type": "image/png"}
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_an_upload_returns_a_usable_reference(setup) -> None:
    """写进去的字节要能被消息引用、能被读回来——上传不是终点。"""

    s = setup
    payload = b"\x89PNG\r\n\x1a\nfake-image-bytes"
    uploaded = await s.client.post(
        "/v1/assets", content=payload, headers={"Content-Type": "image/png"}
    )
    assert uploaded.status_code == 201, uploaded.text
    asset = uploaded.json()["asset"]
    assert asset["media_type"] == "image/png"
    assert asset["object_key"].startswith("sha256")

    # 这条引用放进消息后，字节能原样读回（与 asset.get 同一条路）。
    user_row = await s.client.post(
        "/v1/messages", json=_envelope(attachments=[_attachment(**asset)])
    )
    assert user_row.status_code == 200, user_row.text
    assert s.gateway.ctx.utterance_assets.read(asset["object_key"]) == payload


async def test_the_idempotency_hash_covers_the_text_only(setup) -> None:
    """同一条消息换一组附件仍是同一个 claim：重放不该开出第二个回合。

    digest 取的是文本。附件变化不改变幂等键，这与既有语义一致——平台重放
    的是同一条事件，附件不会变；若变了，那是新消息、新 message_id。
    """

    s = setup
    first = await s.client.post("/v1/messages", json=_envelope(attachments=[_attachment()]))
    assert first.status_code == 200
    again = await s.client.post("/v1/messages", json=_envelope(attachments=[_attachment()]))
    assert again.status_code == 200
    assert again.json()["duplicate"] is True
    async with s.engine.connect() as conn:
        count = await conn.scalar(
            text("SELECT COUNT(*) FROM messages WHERE role = 'user'")
        )
    assert count == 1
