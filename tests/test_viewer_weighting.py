# G7：观众识别的入站写入与候选提权。
#
# 两件事是同一件事：识别只有被「谁先被回应」用到才有意义。这里钉住写入时机（只有
# 真的进池才记）与提权的幅度（压过新面孔、不越过结构化事件）。

from __future__ import annotations

import asyncio

from sora.gateway.audience import AudiencePool


class _Viewers:
    """记录被记了哪些人。enabled 可关，用来验证关着时一次都不写。"""

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self.noted: list[tuple[str, str]] = []

    async def note(self, *, platform: str, sender: str, now: str) -> bool:
        self.noted.append((platform, sender))
        return True


class _Gateway:
    def __init__(self, *, viewers: _Viewers | None = None) -> None:
        self.audience = AudiencePool(clock=lambda: 0.0)
        self.viewers = viewers


class _Writer:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def write(self, data: bytes) -> None:
        self.sent.append(data.decode())

    async def drain(self) -> None:
        return None


class _Reader:
    def __init__(self, lines: list[str]) -> None:
        self._lines = [line.encode() + b"\r\n" for line in lines] + [b""]

    async def readline(self) -> bytes:
        if not self._lines:
            return b""
        return self._lines.pop(0)


def _adapter(gateway: _Gateway):
    from sora.gateway.adapters.twitch_chat import TwitchChatAdapter, TwitchChatConfig

    return TwitchChatAdapter(gateway, TwitchChatConfig(channel="sora"))


async def test_an_accepted_message_records_the_viewer() -> None:
    viewers = _Viewers()
    gateway = _Gateway(viewers=viewers)
    adapter = _adapter(gateway)
    lines = [":alice!alice@alice PRIVMSG #sora :这个游戏怎么玩？"]
    await asyncio.wait_for(adapter._serve(_Reader(lines), _Writer()), timeout=5)
    await asyncio.gather(*adapter._viewer_tasks, return_exceptions=True)
    assert viewers.noted == [("twitch", "alice")]


async def test_a_rejected_message_does_not_record_the_viewer() -> None:
    viewers = _Viewers()
    gateway = _Gateway(viewers=viewers)
    adapter = _adapter(gateway)
    # 噪声被池拒绝：那个人没有「出现过」在池里，计数不该往上走。
    lines = [":spammer!spammer@spammer PRIVMSG #sora :加微信看主页"]
    await asyncio.wait_for(adapter._serve(_Reader(lines), _Writer()), timeout=5)
    await asyncio.gather(*adapter._viewer_tasks, return_exceptions=True)
    assert viewers.noted == []


async def test_a_disabled_registry_is_never_called() -> None:
    viewers = _Viewers(enabled=False)
    gateway = _Gateway(viewers=viewers)
    adapter = _adapter(gateway)
    lines = [":alice!alice@alice PRIVMSG #sora :这个游戏怎么玩？"]
    await asyncio.wait_for(adapter._serve(_Reader(lines), _Writer()), timeout=5)
    await asyncio.gather(*adapter._viewer_tasks, return_exceptions=True)
    assert viewers.noted == [], "关着识别时一次都不该写"


# --- 候选提权 ---


def test_a_returning_viewer_outranks_a_newcomer() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(platform="twitch", room="s", sender="new", text="这个怎么玩？", now=1.0)
    pool.ingest(platform="twitch", room="s", sender="old", text="这个怎么玩？", now=0.0)

    def returning(platform: str, sender: str) -> bool:
        return sender == "old"

    candidate = pool.candidate(now=2.0, returning=returning)
    assert candidate is not None
    assert candidate.sender == "old", "来过的人先被回应，即使他的问题更旧"
    assert candidate.reason.endswith(".returning")


def test_without_a_recogniser_the_newest_still_wins() -> None:
    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(platform="twitch", room="s", sender="new", text="这个怎么玩？", now=1.0)
    pool.ingest(platform="twitch", room="s", sender="old", text="这个怎么玩？", now=0.0)
    candidate = pool.candidate(now=2.0)
    assert candidate is not None
    assert candidate.sender == "new"
    assert not candidate.reason.endswith(".returning")


def test_a_returning_viewer_does_not_outrank_an_event() -> None:
    """提权是 +0.5，事件的基准分是 2.0：事件仍然优先。"""

    pool = AudiencePool(clock=lambda: 0.0)
    pool.ingest(platform="twitch", room="s", sender="old", text="这个怎么玩？", now=0.0)
    pool.ingest(
        platform="twitch", room="s", sender="fan", text="订阅了", event="subscription", now=1.0
    )

    def returning(platform: str, sender: str) -> bool:
        return sender == "old"

    candidate = pool.candidate(now=2.0, returning=returning)
    assert candidate is not None
    assert candidate.reason == "audience.event.subscription"
