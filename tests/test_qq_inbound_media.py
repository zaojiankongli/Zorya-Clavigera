"""QQ 图片入站：取字节的那道门 + 从事件到消息行的接线。

平台的图片地址由**事件**给出，也就是由对端控制。直接去取就是一个服务端请求
伪造入口：事件里写 ``https://10.0.0.5/…`` 或 ``http://127.0.0.1/…`` 就能让 Core
去敲内网。这里的测试分两层：

- 门本身：只允许 https + 全局可路由地址，体量与期限都有上限（不发任何网络）；
- 接线：未授权的 openid 连一次下载都不该触发；取不回来的图片只计数，不吞掉
  整条消息；只带图片没有配文是一条合法消息。
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from sora.gateway.adapters.media_fetch import AttachmentFetcher, MediaFetchError
from sora.gateway.adapters.qq_bot import QqBotAdapter
from sora.gateway.adapters.qq_protocol import (
    event_media_sources,
    event_sender,
    event_to_message,
)
from sora.gateway.config import QqBotConfig
from sora.gateway.http import GatewayError

APP_ID = "102000001"
APP_SECRET = "secret-value"
OPENID = "A1B2C3"

IMAGE_URL = "https://cdn.example.com/pic.png"


def qq_config(**changes) -> QqBotConfig:
    values = {
        "enabled": True,
        "app_id": APP_ID,
        "app_secret": APP_SECRET,
        "allowed_senders": (OPENID,),
    }
    values.update(changes)
    return QqBotConfig(**values)


def image_event(*, content: str = "", sender: str = OPENID, attachments=None) -> dict:
    return {
        "t": "C2C_MESSAGE_CREATE",
        "d": {
            "id": "msg-1",
            "content": content,
            "author": {"user_openid": sender},
            "attachments": attachments
            if attachments is not None
            else [{"url": IMAGE_URL, "content_type": "image/png", "filename": "a.png"}],
        },
    }


# --- 门 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "url,code",
    [
        ("http://cdn.example.com/pic.png", "https_required"),
        ("file:///etc/passwd", "https_required"),
        # 本机明文 http 过了 scheme 判定，仍要被全局地址门拒绝：允许本地
        # 转存资源不等于给事件里的内网探测开口。
        ("http://127.0.0.1/pic.png", "host_not_global"),
        ("http://localhost/pic.png", "host_not_global"),
        ("https://127.0.0.1/pic.png", "host_not_global"),
        ("https://10.1.2.3/pic.png", "host_not_global"),
        ("https://192.168.1.5/pic.png", "host_not_global"),
        ("https://169.254.169.254/latest/meta-data", "host_not_global"),
        # RFC 6598 共享地址空间：is_private / is_global 都不覆盖它，只有显式
        # 那一条网段判断能挡住（部分云厂商的元数据服务就在这一段里）。
        ("https://100.64.0.1/pic.png", "host_not_global"),
        ("https://[::1]/pic.png", "host_not_global"),
        ("https://no-such-host.invalid/pic.png", "host_not_global"),
        ("https:///pic.png", "invalid_url"),
        ("https://[::1/pic.png", "invalid_url"),
        ("https://host:abc/pic.png", "invalid_url"),
    ],
)
async def test_the_guard_refuses_before_any_network(url: str, code: str) -> None:
    fetcher = AttachmentFetcher()
    with pytest.raises(MediaFetchError) as excinfo:
        await fetcher.fetch(url)
    assert excinfo.value.code == code


def test_the_limits_must_be_positive() -> None:
    with pytest.raises(ValueError):
        AttachmentFetcher(max_bytes=0)
    with pytest.raises(ValueError):
        AttachmentFetcher(timeout_s=0)


def _fetcher(**kwargs) -> AttachmentFetcher:
    return AttachmentFetcher(allow_private_hosts=True, **kwargs)


async def test_the_bytes_come_back_unchanged() -> None:
    payload = b"\x89PNG-fake-image"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=payload))
    assert await _fetcher(transport=transport).fetch("https://local/pic.png") == payload


async def test_a_declared_length_over_the_ceiling_is_refused() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, content=b"x" * 64, headers={"content-length": "64"}
        )
    )
    with pytest.raises(MediaFetchError) as excinfo:
        await _fetcher(max_bytes=16, transport=transport).fetch("https://local/pic.png")
    assert excinfo.value.code == "too_large"


async def test_a_body_that_grows_past_the_ceiling_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"y" * 4096)

    with pytest.raises(MediaFetchError) as excinfo:
        await _fetcher(max_bytes=32, transport=httpx.MockTransport(handler)).fetch(
            "https://local/pic.png"
        )
    assert excinfo.value.code == "too_large"


async def test_an_error_status_is_refused() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(403))
    with pytest.raises(MediaFetchError) as excinfo:
        await _fetcher(transport=transport).fetch("https://local/pic.png")
    assert excinfo.value.code == "http_error"


async def test_an_empty_body_is_refused() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b""))
    with pytest.raises(MediaFetchError) as excinfo:
        await _fetcher(transport=transport).fetch("https://local/pic.png")
    assert excinfo.value.code == "empty_body"


def test_rfc6598_and_mapped_v6_are_not_global() -> None:
    """两个只靠显式规则才挡得住的形状：共享地址空间与映射回 IPv4 的 IPv6。"""

    from sora.gateway.adapters.media_fetch import _addresses_are_global

    assert _addresses_are_global([(2, ("100.64.0.1", 443))]) is False
    assert _addresses_are_global([(10, ("::ffff:10.0.0.5", 443, 0, 0))]) is False
    assert _addresses_are_global([(2, ("93.184.216.34", 443))]) is True


async def test_a_redirect_is_not_followed() -> None:
    """3xx 不是内容：不跟随，也不把重定向页当成图片字节存下来。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://10.0.0.5/pic.png"})

    with pytest.raises(MediaFetchError) as excinfo:
        await _fetcher(transport=httpx.MockTransport(handler)).fetch(
            "https://local/pic.png"
        )
    assert excinfo.value.code == "http_error"


# --- 事件解析 --------------------------------------------------------------


def test_only_image_attachments_are_sources() -> None:
    """这里只挑形状：是不是合法地址由下载口的那道门判定。"""

    event = image_event(
        attachments=[
            {"url": IMAGE_URL, "content_type": "image/png"},
            {"url": "https://cdn.example.com/doc.pdf", "content_type": "application/pdf"},
            {"url": "https://cdn.example.com/clip.mp4", "content_type": "video/mp4"},
            {"content_type": "image/png"},
            {"url": IMAGE_URL},
            "not-an-object",
        ]
    )
    sources = event_media_sources(event)
    assert [s.media_type for s in sources] == ["image/png"]
    assert sources[0].url == IMAGE_URL


def test_the_source_list_is_bounded() -> None:
    many = [
        {"url": f"https://cdn.example.com/{i}.png", "content_type": "image/png"}
        for i in range(10)
    ]
    assert len(event_media_sources(image_event(attachments=many))) == 4


def test_an_overlong_url_is_skipped() -> None:
    event = image_event(
        attachments=[{"url": "https://cdn.example.com/" + "a" * 3000, "content_type": "image/png"}]
    )
    assert event_media_sources(event) == ()


def test_a_textless_message_with_an_image_is_valid() -> None:
    attachment = {
        "asset_id": "a1",
        "object_key": "sha256e:" + "a" * 64,
        "media_type": "image/png",
        "alt": "",
    }
    message = event_to_message(image_event(), account_id=APP_ID, attachments=[attachment])
    assert message is not None
    assert message.text == ""
    assert message.modality == "image"


def test_a_textless_message_without_images_is_still_dropped() -> None:
    assert event_to_message(image_event(), account_id=APP_ID) is None


def test_the_sender_is_readable_before_any_download() -> None:
    assert event_sender(image_event()) == OPENID
    assert event_sender({"t": "READY", "d": {}}) is None


# --- 适配器接线 ------------------------------------------------------------


class _RecordingFetcher:
    def __init__(self, *, fail: bool = False) -> None:
        self.urls: list[str] = []
        self._fail = fail

    async def fetch(self, url: str) -> bytes:
        self.urls.append(url)
        if self._fail:
            raise MediaFetchError("transport_error")
        return b"\x89PNG-fake"


class _GatewayStub:
    def __init__(self, *, store_ok: bool = True) -> None:
        self.stored: list[str] = []
        self._store_ok = store_ok

    async def store_asset(self, data: bytes, *, media_type: str) -> dict | None:
        if not self._store_ok:
            return None
        self.stored.append(media_type)
        return {
            "asset_id": f"asset-{len(self.stored)}",
            "object_key": f"sha256e:{len(self.stored):064x}",
            "media_type": media_type,
        }


async def test_an_unauthorized_sender_never_triggers_a_download() -> None:
    """顺序是安全要求：白名单先过，取字节在后。"""

    fetcher = _RecordingFetcher()
    adapter = QqBotAdapter(_GatewayStub(), qq_config(), media_fetcher=fetcher)
    await adapter._handle_event(image_event(sender="SOMEONE-ELSE"), token="t")
    assert fetcher.urls == []
    assert adapter.rejected_messages == 1
    assert adapter.accepted_messages == 0


async def test_collected_images_become_references() -> None:
    fetcher = _RecordingFetcher()
    gateway = _GatewayStub()
    adapter = QqBotAdapter(gateway, qq_config(), media_fetcher=fetcher)
    refs = await adapter._collect_attachments(image_event(content="看这个"))
    assert fetcher.urls == [IMAGE_URL]
    assert gateway.stored == ["image/png"]
    assert refs[0]["object_key"].startswith("sha256e:")
    assert adapter.dropped_attachments == 0


async def test_a_failed_download_is_counted_and_dropped() -> None:
    fetcher = _RecordingFetcher(fail=True)
    adapter = QqBotAdapter(_GatewayStub(), qq_config(), media_fetcher=fetcher)
    assert await adapter._collect_attachments(image_event()) == []
    assert adapter.dropped_attachments == 1


class _SubmitStub(_GatewayStub):
    """记录提交进来的消息，然后以终局错误收尾——本条测试只关心「交出去的是什么」。"""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[Any] = []

    async def submit(self, message: Any, account_id: str):
        self.seen.append(message)
        raise GatewayError("binding_not_allowed", 403)


async def test_the_message_handed_to_core_carries_the_reference() -> None:
    """事件 → 取字节 → 对象仓 → `gateway.submit`，附件要跟着消息过去。"""

    gateway = _SubmitStub()
    adapter = QqBotAdapter(gateway, qq_config(), media_fetcher=_RecordingFetcher())
    await adapter._handle_event(image_event(content="看这个"), token="t")

    assert len(gateway.seen) == 1
    submitted = gateway.seen[0]
    assert submitted.modality == "image"
    assert submitted.text == "看这个"
    assert submitted.attachments[0].object_key.startswith("sha256e:")
    assert submitted.attachments[0].media_type == "image/png"


async def test_an_image_only_message_reaches_core_with_empty_text() -> None:
    gateway = _SubmitStub()
    adapter = QqBotAdapter(gateway, qq_config(), media_fetcher=_RecordingFetcher())
    await adapter._handle_event(image_event(), token="t")

    assert len(gateway.seen) == 1
    assert gateway.seen[0].text == ""
    assert gateway.seen[0].modality == "image"


async def test_an_image_only_message_whose_download_failed_is_dropped() -> None:
    """既没文本也没取到图片：不产生一条空消息，如实计入拒绝。"""

    gateway = _SubmitStub()
    adapter = QqBotAdapter(
        gateway, qq_config(), media_fetcher=_RecordingFetcher(fail=True)
    )
    await adapter._handle_event(image_event(), token="t")

    assert gateway.seen == []
    assert adapter.rejected_messages == 1
    assert adapter.dropped_attachments == 1


async def test_a_failed_store_is_counted_and_dropped() -> None:
    adapter = QqBotAdapter(
        _GatewayStub(store_ok=False), qq_config(), media_fetcher=_RecordingFetcher()
    )
    assert await adapter._collect_attachments(image_event()) == []
    assert adapter.dropped_attachments == 1
