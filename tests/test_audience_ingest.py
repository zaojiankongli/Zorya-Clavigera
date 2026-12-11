# R4 的入口门禁：群聊里没有提到她的消息要进观众池。
#
# 这条链路的重点是「不做什么」：不开回合、不写记忆、不碰数据库。测试直接驱动
# 适配器的 _dispatch，用一个只带 audience 的假网关，断言池子里多了一条、而
# gateway 的其它入口一个都没被调用。

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sora.gateway.adapters.onebot_bot import OneBotAdapter
from sora.gateway.audience import AudiencePool


class _FakeWS:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, data: str) -> None:
        self.sent.append(data)


class _FakeGateway:
    def __init__(self) -> None:
        self.audience = AudiencePool(clock=lambda: 1000.0)
        self.submits: list[object] = []

    async def submit(self, *args, **kwargs):  # pragma: no cover - must NOT run
        self.submits.append((args, kwargs))
        raise AssertionError("an unmentioned group message must not open a turn")


def _config() -> SimpleNamespace:
    return SimpleNamespace(
        allowed_senders=frozenset(),
        group_require_at=True,
        group_enabled=True,
        group_allowlist=(),
        group_wake_words=(),
        token="",
        proactive=False,
        proactive_group_id="",
        account_id="",
    )


def _inbound(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        kind="group",
        sender_id="viewer-1",
        conversation_key="room-9",
        text=text,
        at_self=False,
        mentions=(),
        reply_to=None,
        sender_name="",
        message_id="m1",
        pending_image_files=(),
        pending_record_files=(),
    )


@pytest.mark.asyncio
async def test_an_unmentioned_group_message_lands_in_the_audience_pool() -> None:
    gateway = _FakeGateway()
    adapter = OneBotAdapter(gateway, _config())
    ws = _FakeWS()
    adapter._session_self[ws] = "self-1"

    await adapter._dispatch(ws, _inbound("你们今天在聊什么？"))

    assert adapter.group_unmentioned == 1
    assert gateway.submits == []
    stats = gateway.audience.stats(now=1000.0)
    assert stats["held"] == 1
    candidate = gateway.audience.candidate(now=1000.0)
    assert candidate is not None
    assert candidate.text == "你们今天在聊什么？"


@pytest.mark.asyncio
async def test_noise_from_the_group_does_not_land_in_the_pool() -> None:
    gateway = _FakeGateway()
    adapter = OneBotAdapter(gateway, _config())
    ws = _FakeWS()
    adapter._session_self[ws] = "self-1"

    await adapter._dispatch(ws, _inbound("1"))

    assert gateway.audience.stats(now=1000.0)["held"] == 0
    assert adapter.group_unmentioned == 1

@pytest.mark.asyncio
async def test_a_group_outside_the_allowlist_is_dropped() -> None:
    gateway = _FakeGateway()
    config = _config()
    config.group_allowlist = ("1072103618",)
    adapter = OneBotAdapter(gateway, config)
    ws = _FakeWS()
    adapter._session_self[ws] = "self-1"

    await adapter._dispatch(ws, _inbound("今天吃什么"))

    assert gateway.submits == []
    assert adapter.group_not_allowlisted_messages == 1
    assert adapter.group_unmentioned == 0
