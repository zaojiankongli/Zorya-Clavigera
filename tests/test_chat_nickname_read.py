"""发消息时把昵称带到那一次回合：来源读坏了要失败，不要静默换一种叫法。"""

from __future__ import annotations

from types import SimpleNamespace

from sora.ipc.handlers.conversation import conversation_send
from sora.ipc.server import handle_command
from sora.protocol import CommandType, Envelope


class _Onboarding:
    def __init__(self, nickname: str | None = None, *, broken: bool = False) -> None:
        self._nickname = nickname
        self._broken = broken

    async def snapshot(self) -> SimpleNamespace:
        if self._broken:
            raise RuntimeError("onboarding snapshot unreadable")
        return SimpleNamespace(nickname=self._nickname)


class _Runs:
    def __init__(self) -> None:
        self.nicknames: list[str | None] = []

    async def send(self, *, conversation_id, text, nickname):  # noqa: ANN001, ANN201
        self.nicknames.append(nickname)
        return {"run_id": "r1", "conversation_id": conversation_id or "c1"}


def _ctx(onboarding) -> SimpleNamespace:  # noqa: ANN001
    return SimpleNamespace(
        _realtime=None, runs=_Runs(), conversations=object(), onboarding=onboarding
    )


def _envelope() -> Envelope:
    return Envelope(type=CommandType.CONVERSATION_SEND, payload={"text": "在吗"})


async def test_the_nickname_reaches_the_run() -> None:
    ctx = _ctx(_Onboarding("阿策"))
    reply = await conversation_send(ctx, _envelope())
    assert reply.type == "conversation.ack"
    assert ctx.runs.nicknames == ["阿策"]


async def test_a_broken_nickname_read_fails_the_send() -> None:
    """读坏了不能照常发送：那会让她这一句静默改用别的称呼。"""

    ctx = _ctx(_Onboarding(broken=True))
    reply = await handle_command(ctx, _envelope())
    assert reply.type == "error"
    assert reply.payload["code"] == "internal_error"
    assert ctx.runs.nicknames == [], "读坏了还照常发送了"
