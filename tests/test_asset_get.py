"""`asset.get`：历史里的一条语音/图片要打得开。

消息行只带引用（`media_assets`），字节在对象仓。壳拿到引用之后没有任何读口，
所以重载历史里的语音永远播不出来。这条命令补上那一半，并且只服务
**消息行真实引用过的** object_key——它是读口，不是任意文件读取。
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore, MessageStatus
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.ipc.handlers.conversation import asset_get
from sora.ipc.server import CoreContext
from sora.protocol import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.objects import LocalObjectStore


class _Sink:
    """与 app.py 的 `_UtteranceAssetSink` 同形：store 返回引用，read 取回字节。"""

    def __init__(self, store: LocalObjectStore) -> None:
        self._store = store

    async def store(self, data: bytes, *, media_type: str) -> dict:
        ref = await self._store.put_bytes(
            data, media_type=media_type, owner_type="message", owner_id="utterance"
        )
        return {
            "asset_id": ref.asset_id,
            "object_key": ref.object_key,
            "media_type": ref.media_type,
        }

    def read(self, object_key: str) -> bytes:
        return self._store.open_bytes(object_key)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "assets.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _ctx(tmp_path: Path, engine: AsyncEngine, *, with_sink: bool = True) -> CoreContext:
    store = ConversationStore(engine)
    await store.ensure_schema()
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _Sink(LocalObjectStore(paths, engine, vault))

    async def healthy() -> bool:
        return True

    return CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=healthy,
        conversations=store,
        utterance_assets=sink if with_sink else None,
    )


async def _message_with_asset(ctx: CoreContext, data: bytes, media_type: str) -> str:
    ref = await ctx.utterance_assets.store(data, media_type=media_type)
    cid = await ctx.conversations.create_conversation()
    await ctx.conversations.insert_message(
        conversation_id=cid,
        role="assistant",
        content="这句话是说出来的",
        status=MessageStatus.COMPLETE.value,
        modality="voice",
        media_assets=[ref],
    )
    return ref["object_key"]


async def test_a_referenced_object_reads_back_byte_identical(tmp_path) -> None:
    engine = await create_engine(tmp_path / "a.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine)
    payload = b"RIFF\x00\x01fake-wav-bytes"
    key = await _message_with_asset(ctx, payload, "audio/wav")
    reply = await asset_get(ctx, Envelope(type="asset.get", payload={"object_key": key}))
    assert reply.type == "asset.state"
    assert base64.b64decode(reply.payload["data_base64"]) == payload
    assert reply.payload["bytes"] == len(payload)
    await dispose_engine(engine)


async def test_an_unreferenced_key_is_refused(tmp_path) -> None:
    """读口不是文件浏览器：没有消息引用过的键一律 not_found。"""

    engine = await create_engine(tmp_path / "b.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine)
    reply = await asset_get(
        ctx,
        Envelope(
            type="asset.get",
            payload={"object_key": "sha256e:" + "0" * 64},
        ),
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "not_found"
    await dispose_engine(engine)


async def test_a_malformed_object_key_is_a_request_error(tmp_path) -> None:
    """形状门：键必须是「前缀 + 64 位内容哈希」。

    消息行里的引用可能来自对端；穿越形状（`sha256:../..`、缺前缀、哈希
    非十六进制）在读取前就地拒绝，到不了文件路径。
    """

    engine = await create_engine(tmp_path / "b2.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine)
    for bad in (
        "sha256:../../../../etc/passwd",
        "sha256:" + "../" * 20,
        "deadbeef",
        "sha256e:zzzz",
    ):
        reply = await asset_get(ctx, Envelope(type="asset.get", payload={"object_key": bad}))
        assert reply.type == "error", bad
        assert reply.payload["code"] == "invalid_request", bad
    await dispose_engine(engine)


async def test_a_missing_sink_is_unavailable(tmp_path) -> None:
    engine = await create_engine(tmp_path / "c.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine, with_sink=False)
    reply = await asset_get(
        ctx,
        Envelope(type="asset.get", payload={"object_key": "sha256e:" + "0" * 64}),
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "unavailable"
    await dispose_engine(engine)


async def test_an_empty_key_is_a_request_error(tmp_path) -> None:
    engine = await create_engine(tmp_path / "d.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine)
    reply = await asset_get(ctx, Envelope(type="asset.get", payload={}))
    assert reply.type == "error"
    assert reply.payload["code"] == "invalid_request"
    await dispose_engine(engine)


async def test_an_image_above_the_message_body_limit_still_reads(tmp_path) -> None:
    """读口的上限是附件上限（8 MiB），不是消息体上限（32768）。

    一张普通截图就有几十 KB 到几 MB；沿用消息体上限会把绝大多数图片挡在门外。
    """

    engine = await create_engine(tmp_path / "e.db")
    await apply_migrations(engine)
    ctx = await _ctx(tmp_path, engine)
    payload = b"\x89PNG" + b"x" * (64 * 1024)
    key = await _message_with_asset(ctx, payload, "image/png")
    reply = await asset_get(ctx, Envelope(type="asset.get", payload={"object_key": key}))
    assert reply.type == "asset.state"
    assert reply.payload["bytes"] == len(payload)
    assert reply.payload["media_type"] == "image/png"
    await dispose_engine(engine)
